"""AI Hot Radar - 通知服务

协调通知规则、消息构建、渠道发送和持久化。
支持飞书机器人和邮件两种通知渠道。
"""

import html
import logging
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import (
    DeliveryType,
    NotificationChannel,
    VerificationStatus,
)
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.notification import NotificationRule
from app.models.subscription import Subscription
from app.repositories.notification import NotificationRepository
from app.services.email_notifier import EmailClient
from app.services.feishu_notifier import FeishuClient

logger = logging.getLogger(__name__)

# 字段截断限制
MAX_TITLE_LENGTH = 100
MAX_SUMMARY_LENGTH = 200
MAX_URL_LENGTH = 500


class NotificationService:
    """通知服务。

    负责检查通知规则、构建消息、调用飞书/邮件客户端、记录发送结果。
    支持飞书机器人和邮件两种渠道。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.notification_repo = NotificationRepository(session)
        self.feishu_client = FeishuClient()
        self.email_client = EmailClient()

    async def send_immediate_notifications(
        self,
        subscription_id: uuid.UUID,
        event_ids: list[uuid.UUID],
    ) -> dict[str, Any]:
        """为订阅和事件列表发送即时通知。

        流程：
        1. 检查订阅是否存在并启用
        2. 查询所有启用的即时通知规则（飞书和邮件）
        3. 筛选符合阈值的事件
        4. 排除已通知的事件
        5. 对每个渠道、每个事件发送通知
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
        subscription = await self.session.get(
            Subscription,
            subscription_id,
            options=[selectinload(Subscription.notification_rules)]
        )
        if not subscription or not subscription.enabled:
            logger.debug("Subscription %s not found or disabled", subscription_id)
            stats["notifications_skipped"] = len(event_ids)
            return stats

        # 2. 查找所有启用的即时通知规则
        immediate_rules = []
        for rule in subscription.notification_rules:
            if (
                rule.enabled
                and rule.delivery_type == DeliveryType.IMMEDIATE
                and rule.channel in (NotificationChannel.FEISHU_BOT, NotificationChannel.EMAIL)
            ):
                immediate_rules.append(rule)

        if not immediate_rules:
            logger.debug("No active immediate notification rules for subscription %s", subscription_id)
            stats["notifications_skipped"] = len(event_ids)
            return stats

        # 3. 检查客户端是否启用
        feishu_enabled = self.feishu_client.enabled
        email_enabled = self.email_client.enabled

        feishu_rules = [r for r in immediate_rules if r.channel == NotificationChannel.FEISHU_BOT]
        email_rules = [r for r in immediate_rules if r.channel == NotificationChannel.EMAIL]

        # 如果飞书规则存在但客户端未启用，跳过飞书
        if feishu_rules and not feishu_enabled:
            logger.debug("Feishu rules exist but client not enabled")
            feishu_rules = []

        # 如果邮件规则存在但客户端未启用，跳过邮件
        if email_rules and not email_enabled:
            logger.debug("Email rules exist but client not enabled")
            email_rules = []

        # 如果没有可用的渠道，全部跳过
        if not feishu_rules and not email_rules:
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

        # 5. 处理每个事件、每个渠道
        for event in events:
            try:
                # 检查是否已有本订阅的匹配
                match = None
                for m in event.subscription_matches:
                    if m.subscription_id == subscription_id:
                        match = m
                        break

                if not match:
                    stats["notifications_skipped"] += len(immediate_rules)
                    continue

                # 检查是否已通知
                if match.notified_at:
                    stats["notifications_skipped"] += len(immediate_rules)
                    continue

                # 对每个渠道尝试发送
                event_sent = 0
                event_failed = 0

                # 使用第一个规则来检查阈值（所有规则应该有相同的阈值配置）
                threshold_rule = immediate_rules[0]
                if not self._check_thresholds(event, threshold_rule):
                    stats["notifications_skipped"] += len(immediate_rules)
                    continue

                stats["eligible_events"] += 1

                # 发送飞书通知
                for rule in feishu_rules:
                    idempotency_key = self._generate_idempotency_key(
                        subscription_id, event.id, NotificationChannel.FEISHU_BOT
                    )

                    existing = await self.notification_repo.get_by_idempotency_key(
                        idempotency_key
                    )
                    if existing:
                        stats["notifications_skipped"] += 1
                        continue

                    send_result = await self._send_single_notification(
                        subscription=subscription,
                        event=event,
                        rule=rule,
                        idempotency_key=idempotency_key,
                    )

                    if send_result:
                        event_sent += 1
                    else:
                        event_failed += 1

                # 发送邮件通知
                for rule in email_rules:
                    idempotency_key = self._generate_idempotency_key(
                        subscription_id, event.id, NotificationChannel.EMAIL
                    )

                    existing = await self.notification_repo.get_by_idempotency_key(
                        idempotency_key
                    )
                    if existing:
                        stats["notifications_skipped"] += 1
                        continue

                    send_result = await self._send_single_notification(
                        subscription=subscription,
                        event=event,
                        rule=rule,
                        idempotency_key=idempotency_key,
                    )

                    if send_result:
                        event_sent += 1
                    else:
                        event_failed += 1

                stats["notifications_sent"] += event_sent
                stats["notifications_failed"] += event_failed

                # 如果至少有一个渠道成功，更新匹配的通知时间
                if event_sent > 0:
                    match.notified_at = datetime.now(UTC)

            except Exception:
                logger.exception(
                    "Failed to send notification for event %s (subscription %s)",
                    event.id,
                    subscription_id,
                )
                stats["notifications_failed"] += len(immediate_rules)

        # 提交事务，确保幂等键记录持久化
        try:
            await self.session.commit()
        except Exception as e:
            logger.exception("Failed to commit notification session: %s", e)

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
        channel: NotificationChannel = NotificationChannel.FEISHU_BOT,
    ) -> str:
        """生成幂等键。

        Args:
            subscription_id: 订阅 ID
            event_id: 事件 ID
            channel: 通知渠道

        Returns:
            幂等键字符串
        """
        channel_prefix = {
            NotificationChannel.FEISHU_BOT: "feishu_immediate",
            NotificationChannel.EMAIL: "email_immediate",
        }
        prefix = channel_prefix.get(channel, "notification")
        return f"{prefix}:{subscription_id}:{event_id}"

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
            channel=rule.channel,
            idempotency_key=idempotency_key,
        )
        await self.session.flush()

        # 2. 根据渠道发送
        send_result = None

        if rule.channel == NotificationChannel.FEISHU_BOT:
            # 构建飞书消息
            title, content, links = self._build_feishu_message(subscription, event)
            send_result = await self.feishu_client.send(
                title=title,
                content=content,
                links=links,
                use_rich_text=True,
            )

        elif rule.channel == NotificationChannel.EMAIL:
            # 构建邮件消息
            subject, text_content, html_content = self._build_email_message(
                subscription, event
            )
            # 使用订阅名称作为收件人（实际环境需要订阅包含 email 字段）
            # 这里暂时使用 from_email 作为收件人进行测试
            to_email = getattr(subscription, "email", None) or self.email_client.from_email
            send_result = await self.email_client.send(
                to_email=to_email,
                subject=subject,
                text_content=text_content,
                html_content=html_content,
            )

        # 3. 更新发送结果
        if send_result and send_result.success:
            await self.notification_repo.mark_success(
                delivery_id=delivery.id,
                provider_message_id=send_result.provider_message_id,
            )
            logger.info(
                "Notification sent successfully: delivery_id=%s, channel=%s, subscription=%s, event=%s",
                delivery.id,
                rule.channel,
                subscription.id,
                event.id,
            )
            return True
        else:
            error_code = "unknown"
            error_message = "Unknown error"
            if send_result:
                error_code = send_result.error_code or error_code
                error_message = send_result.error_message or error_message

            await self.notification_repo.mark_failed(
                delivery_id=delivery.id,
                error_code=error_code,
                error_message=error_message,
            )
            logger.warning(
                "Notification failed: delivery_id=%s, channel=%s, subscription=%s, event=%s, error=%s",
                delivery.id,
                rule.channel,
                subscription.id,
                event.id,
                error_code,
            )
            return False

    def _build_feishu_message(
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
            parts.append("📝 摘要:")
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
                url = source.raw_content.source_url
                # 安全过滤 URL
                if self._is_safe_url(url):
                    links.append({
                        "name": self._truncate_url(url),
                        "url": url[:MAX_URL_LENGTH],
                    })

        return title, content, links

    def _build_email_message(
        self,
        subscription: Subscription,
        event: HotspotEvent,
    ) -> tuple[str, str, str]:
        """构建邮件消息内容。

        Args:
            subscription: 订阅
            event: 热点事件

        Returns:
            (subject, text_content, html_content)
        """
        # 标题：截断
        title = event.title or event.original_title or "热点发现"
        title = title[:MAX_TITLE_LENGTH]
        subject = f"[{subscription.name}] {title}"

        # 构建纯文本内容
        text_lines = [
            f"订阅: {subscription.name}",
            f"状态: {self._get_verification_status_text(event.verification_status)}",
            f"优先级: {event.priority_score:.1f}",
            f"相关性: {event.relevance_score:.1f}",
            f"可信度: {event.confidence_score:.1f}",
            f"热度: {event.heat_score:.1f}",
            "",
        ]

        if event.summary:
            text_lines.append("摘要:")
            text_lines.append(event.summary[:MAX_SUMMARY_LENGTH])
            text_lines.append("")

        text_lines.append(f"来源: {event.source_count} 个")
        if event.official_source_count > 0:
            text_lines.append(f"官方来源: {event.official_source_count} 个")

        if event.first_published_at:
            time_str = event.first_published_at.strftime("%Y-%m-%d %H:%M UTC")
            text_lines.append(f"发现时间: {time_str}")

        text_lines.append("")
        text_lines.append("来源链接:")

        # 添加安全链接
        for source in event.hotspot_sources[:5]:
            if source.raw_content and source.raw_content.source_url:
                url = source.raw_content.source_url
                if self._is_safe_url(url):
                    text_lines.append(f"  - {url[:MAX_URL_LENGTH]}")

        text_content = "\n".join(text_lines)

        # 构建 HTML 内容
        html_lines = [
            "<html><body>",
            f"<h2>{html.escape(title)}</h2>",
            "<table border='0' cellpadding='5'>",
            f"<tr><td><b>订阅:</b></td><td>{html.escape(subscription.name)}</td></tr>",
            f"<tr><td><b>状态:</b></td><td>{html.escape(self._get_verification_status_text(event.verification_status))}</td></tr>",
            f"<tr><td><b>优先级:</b></td><td>{event.priority_score:.1f}</td></tr>",
            f"<tr><td><b>相关性:</b></td><td>{event.relevance_score:.1f}</td></tr>",
            f"<tr><td><b>可信度:</b></td><td>{event.confidence_score:.1f}</td></tr>",
            f"<tr><td><b>热度:</b></td><td>{event.heat_score:.1f}</td></tr>",
            "</table>",
        ]

        if event.summary:
            html_lines.append("<p><b>摘要:</b></p>")
            html_lines.append(f"<p>{html.escape(event.summary[:MAX_SUMMARY_LENGTH])}</p>")

        html_lines.append("<p>")
        html_lines.append(f"来源: {event.source_count} 个<br/>")
        if event.official_source_count > 0:
            html_lines.append(f"官方来源: {event.official_source_count} 个<br/>")
        if event.first_published_at:
            time_str = event.first_published_at.strftime("%Y-%m-%d %H:%M UTC")
            html_lines.append(f"发现时间: {html.escape(time_str)}")
        html_lines.append("</p>")

        html_lines.append("<p><b>来源链接:</b></p><ul>")
        for source in event.hotspot_sources[:5]:
            if source.raw_content and source.raw_content.source_url:
                url = source.raw_content.source_url
                if self._is_safe_url(url):
                    safe_url = html.escape(url[:MAX_URL_LENGTH])
                    html_lines.append(f"<li><a href='{safe_url}'>{safe_url}</a></li>")
        html_lines.append("</ul>")

        html_lines.append("</body></html>")
        html_content = "\n".join(html_lines)

        return subject, text_content, html_content

    def _is_safe_url(self, url: str) -> bool:
        """检查 URL 是否安全（仅允许 http/https）。"""
        if not url:
            return False
        try:
            parsed = urlparse(url)
            return parsed.scheme in ("http", "https")
        except Exception:
            return False

    def _truncate_url(self, url: str) -> str:
        """截断 URL 用于显示。"""
        if len(url) > 50:
            return url[:47] + "..."
        return url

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
