"""AI Hot Radar - 通知服务

协调通知规则、消息构建、飞书发送和持久化。
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, joinedload

from app.models.enums import (
    DeliveryType,
    NotificationChannel,
    NotificationDeliveryStatus,
    VerificationStatus,
)
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.raw_content import RawContent
from app.models.notification import NotificationDelivery, NotificationRule
from app.models.subscription import Subscription
from app.models.match import SubscriptionMatch
from app.repositories.notification import NotificationRepository
from app.services.feishu_notifier import FeishuClient

logger = logging.getLogger(__name__)

# 字段截断限制
MAX_TITLE_LENGTH = 100
MAX_SUMMARY_LENGTH = 200


class NotificationService:
    """通知服务。

    负责检查通知规则、构建消息、调用飞书客户端、记录发送结果。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.notification_repo = NotificationRepository(session)
        self.feishu_client = FeishuClient()

    async def send_immediate_notifications(
        self,
        subscription_id: uuid.UUID,
        event_ids: list[uuid.UUID],
    ) -> dict[str, Any]:
        """为订阅和事件列表发送即时通知。

        流程：
        1. 检查订阅是否存在并启用
        2. 检查是否存在有效的飞书通知规则
        3. 筛选符合阈值的事件
        4. 排除已通知的事件
        5. 逐个发送通知
        6. 记录发送结果

        Args:
            subscription_id: 订阅 ID
            event_ids: 本次扫描产生的事件 ID 列表

        Returns:
            统计字典 {
                "total_events": 总事件数,
                "eligible_events": 符合条件的事件数,
                "notifications_sent": 成功发送数,
                "notifications_failed": 失败数,
                "notifications_skipped": 跳过数（已通知或不符合阈值）,
            }
        """
        stats = {
            "total_events": len(event_ids),
            "eligible_events": 0,
            "notifications_sent": 0,
            "notifications_failed": 0,
            "notifications_skipped": 0,
        }

        # 1. 检查订阅
        subscription = await self.session.get(Subscription, subscription_id, options=[selectinload(Subscription.notification_rules)])
        if not subscription or not subscription.enabled:
            logger.debug("Subscription %s not found or disabled", subscription_id)
            stats["notifications_skipped"] = len(event_ids)
            return stats

        # 2. 检查飞书通知规则
        feishu_rule = None
        for rule in subscription.notification_rules:
            if (
                rule.enabled
                and rule.channel == NotificationChannel.FEISHU_BOT
                and rule.delivery_type == DeliveryType.IMMEDIATE
            ):
                feishu_rule = rule
                break

        if not feishu_rule:
            logger.debug("No active Feishu immediate notification rule for subscription %s", subscription_id)
            stats["notifications_skipped"] = len(event_ids)
            return stats

        # 3. 如果飞书客户端未启用，跳过
        if not self.feishu_client.enabled:
            logger.debug("Feishu client not enabled, skipping notifications")
            stats["notifications_skipped"] = len(event_ids)
            return stats

        # 4. 查询事件及其匹配
        stmt = (
            select(HotspotEvent)
            .where(HotspotEvent.id.in_(event_ids))
            .options(selectinload(HotspotEvent.subscription_matches))
            .options(selectinload(HotspotEvent.hotspot_sources).selectinload(HotspotSource.raw_content))
        )
        result = await self.session.execute(stmt)
        events = list(result.scalars().all())

        if not events:
            return stats

        # 5. 处理每个事件
        for event in events:
            try:
                # 检查是否已有本订阅的匹配
                match = None
                for m in event.subscription_matches:
                    if m.subscription_id == subscription_id:
                        match = m
                        break

                if not match:
                    stats["notifications_skipped"] += 1
                    continue

                # 检查是否已通知
                if match.notified_at:
                    stats["notifications_skipped"] += 1
                    continue

                # 检查阈值
                if not self._check_thresholds(event, feishu_rule):
                    stats["notifications_skipped"] += 1
                    continue

                stats["eligible_events"] += 1

                # 生成幂等键
                idempotency_key = self._generate_idempotency_key(
                    subscription_id, event.id
                )

                # 检查是否已发送过（通过幂等键）
                existing = await self.notification_repo.get_by_idempotency_key(
                    idempotency_key
                )
                if existing:
                    stats["notifications_skipped"] += 1
                    continue

                # 发送通知
                send_result = await self._send_single_notification(
                    subscription=subscription,
                    event=event,
                    rule=feishu_rule,
                    idempotency_key=idempotency_key,
                )

                if send_result:
                    stats["notifications_sent"] += 1
                    # 更新匹配的通知时间
                    match.notified_at = datetime.now(UTC)
                else:
                    stats["notifications_failed"] += 1

            except Exception as e:
                logger.exception(
                    "Failed to send notification for event %s (subscription %s)",
                    event.id,
                    subscription_id,
                )
                stats["notifications_failed"] += 1

        # 提交事务，确保幂等键记录持久化
        # 这样后续调用能查询到已存在的记录，避免重复发送
        try:
            await self.session.commit()
        except Exception as e:
            logger.exception("Failed to commit notification session: %s", e)
            # Commit 失败不影响统计返回，调用者可处理

        return stats

    def _check_thresholds(
        self,
        event: HotspotEvent,
        rule: NotificationRule,
    ) -> bool:
        """检查事件是否符合通知阈值。

        Args:
            event: 热点事件
            rule: 通知规则

        Returns:
            是否符合阈值
        """
        # 优先级分数检查
        if event.priority_score < rule.minimum_priority_score:
            return False

        # 可信度检查
        if event.confidence_score < rule.minimum_confidence_score:
            return False

        # 相关性检查（使用匹配的相关性分数，暂用事件的相关性）
        if event.relevance_score < rule.minimum_relevance_score:
            return False

        # 验证状态检查：只通知已确认或可能为真的热点
        if event.verification_status in (
            VerificationStatus.SUSPICIOUS,
            VerificationStatus.NEEDS_VERIFICATION,
        ):
            return False

        return True

    def _generate_idempotency_key(
        self,
        subscription_id: uuid.UUID,
        event_id: uuid.UUID,
    ) -> str:
        """生成幂等键。"""
        return f"feishu_immediate:{subscription_id}:{event_id}"

    async def _send_single_notification(
        self,
        subscription: Subscription,
        event: HotspotEvent,
        rule: NotificationRule,
        idempotency_key: str,
    ) -> bool:
        """发送单个通知。

        Args:
            subscription: 订阅
            event: 热点事件
            rule: 通知规则
            idempotency_key: 幂等键

        Returns:
            是否成功
        """
        # 1. 创建 NotificationDelivery 记录（PENDING）
        delivery = await self.notification_repo.create_delivery(
            notification_rule_id=rule.id,
            subscription_id=subscription.id,
            hotspot_event_id=event.id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key=idempotency_key,
        )
        await self.session.flush()

        # 2. 构建消息
        title, content, links = self._build_message_content(subscription, event)

        # 3. 调用飞书客户端
        send_result = await self.feishu_client.send(
            title=title,
            content=content,
            links=links,
            use_rich_text=True,
        )

        # 4. 更新发送结果
        if send_result:
            await self.notification_repo.mark_success(
                delivery_id=delivery.id,
                provider_message_id=send_result.provider_message_id,
            )
            logger.info(
                "Notification sent successfully: delivery_id=%s, subscription=%s, event=%s",
                delivery.id,
                subscription.id,
                event.id,
            )
            return True
        else:
            await self.notification_repo.mark_failed(
                delivery_id=delivery.id,
                error_code=send_result.error_code or "unknown",
                error_message=send_result.error_message or "Unknown error",
            )
            logger.warning(
                "Notification failed: delivery_id=%s, subscription=%s, event=%s, error=%s",
                delivery.id,
                subscription.id,
                event.id,
                send_result.error_code,
            )
            return False

    def _build_message_content(
        self,
        subscription: Subscription,
        event: HotspotEvent,
    ) -> tuple[str, str, list[dict[str, str]]]:
        """构建飞书消息内容。

        Args:
            subscription: 订阅
            event: 热点事件

        Returns:
            (title, content, links)
        """
        # 标题：截断
        title = event.title or event.original_title or "热点发现"
        title = title[:MAX_TITLE_LENGTH]

        # 构建正文
        parts = [
            f"【订阅】{subscription.name}",
            "",
            f"📊 状态: {self._get_verification_status_text(event.verification_status)}",
            f"⭐ 优先级: {event.priority_score:.1f}",
            f"🎯 相关性: {event.relevance_score:.1f}",
            f"🔔 可信度: {event.confidence_score:.1f}",
            f"🔥 热度: {event.heat_score:.1f}",
        ]

        # 摘要：截断
        if event.summary:
            parts.append("")
            parts.append(f"📝 摘要:")
            parts.append(event.summary[:MAX_SUMMARY_LENGTH])

        # 来源统计
        parts.append("")
        parts.append(f"📚 来源: {event.source_count} 个")
        if event.official_source_count > 0:
            parts.append(f"✅ 含 {event.official_source_count} 个官方来源")

        # 发现时间
        if event.first_published_at:
            time_str = event.first_published_at.strftime("%Y-%m-%d %H:%M UTC")
            parts.append(f"🕒 发现: {time_str}")

        content = "\n".join(parts)

        # 构建链接（来自 HotspotSource -> RawContent）
        links = []
        for source in event.hotspot_sources[:5]:  # 最多 5 个链接
            # 通过关联的 raw_content 获取 URL
            if source.raw_content and source.raw_content.source_url:
                links.append({
                    "name": source.raw_content.source_url or "来源",
                    "url": source.raw_content.source_url,
                })

        return title, content, links

    def _get_verification_status_text(
        self, status: VerificationStatus
    ) -> str:
        """获取验证状态文本。"""
        status_map = {
            VerificationStatus.CONFIRMED: "✅ 已确认",
            VerificationStatus.LIKELY_TRUE: "🔸 可能为真",
            VerificationStatus.NEEDS_VERIFICATION: "❓ 待验证",
            VerificationStatus.SUSPICIOUS: "⚠️ 存疑",
        }
        return status_map.get(status, str(status))
