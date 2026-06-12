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
from app.services.notification_config_provider import NotificationConfigProvider

logger = logging.getLogger(__name__)

# 字段截断限制
MAX_TITLE_LENGTH = 100
MAX_SUMMARY_LENGTH = 200
MAX_URL_LENGTH = 500


class NotificationService:
    """通知服务。

    负责检查通知规则、构建消息、调用飞书/邮件客户端、记录发送结果。
    支持飞书机器人和邮件两种渠道。

    配置优先级：
    1. SystemSetting 中的配置
    2. 环境变量（回退）
    3. 敏感字段为空时不覆盖环境变量
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.notification_repo = NotificationRepository(session)
        self._config_provider: NotificationConfigProvider | None = None

    @property
    def config_provider(self) -> NotificationConfigProvider:
        """获取配置提供者（懒加载）。"""
        if self._config_provider is None:
            self._config_provider = NotificationConfigProvider(self.session)
        return self._config_provider

    async def _get_feishu_client(self):
        """获取飞书客户端（每次调用从数据库读取最新配置）。"""
        config = await self.config_provider.get_feishu_config()
        return self.config_provider.create_feishu_client(config)

    async def _get_email_client(self):
        """获取邮件客户端（每次调用从数据库读取最新配置）。"""
        config = await self.config_provider.get_email_config()
        return self.config_provider.create_email_client(config)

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

        # 3. 获取运行时配置和客户端
        feishu_config = await self.config_provider.get_feishu_config()
        email_config = await self.config_provider.get_email_config()
        feishu_client = self.config_provider.create_feishu_client(feishu_config)
        email_client = self.config_provider.create_email_client(email_config)
        feishu_enabled = feishu_config.enabled
        email_enabled = email_config.enabled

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
                        feishu_client=feishu_client,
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
                        email_client=email_client,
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
        event: HotspotEvent | None = None,
        report=None,
        rule: NotificationRule | None = None,
        idempotency_key: str = "",
        report_id: uuid.UUID | None = None,
        feishu_client=None,
        email_client=None,
    ) -> bool:
        """发送单个通知。

        Args:
            subscription: 订阅
            event: 热点事件（可选，用于即时通知）
            report: 报告对象（可选，用于日报通知）
            rule: 通知规则
            idempotency_key: 幂等键
            report_id: 报告 ID（用于日报通知）
            feishu_client: 飞书客户端（可选，从 config_provider 获取）
            email_client: 邮件客户端（可选，从 config_provider 获取）

        Returns:
            是否成功
        """
        # 如果没有传入客户端，从配置提供者获取
        if feishu_client is None and rule and rule.channel == NotificationChannel.FEISHU_BOT:
            feishu_config = await self.config_provider.get_feishu_config()
            feishu_client = self.config_provider.create_feishu_client(feishu_config)
        if email_client is None and rule and rule.channel == NotificationChannel.EMAIL:
            email_config = await self.config_provider.get_email_config()
            email_client = self.config_provider.create_email_client(email_config)

        # 1. 创建 NotificationDelivery 记录（PENDING）
        delivery = await self.notification_repo.create_delivery(
            notification_rule_id=rule.id,
            subscription_id=subscription.id,
            hotspot_event_id=event.id if event else None,
            channel=rule.channel,
            idempotency_key=idempotency_key,
            report_id=report_id,
        )
        await self.session.flush()

        # 2. 根据渠道发送
        send_result = None

        if rule.channel == NotificationChannel.FEISHU_BOT:
            if report:
                title, content, links = self._build_feishu_report_message(subscription, report)
            else:
                title, content, links = self._build_feishu_message(subscription, event)
            send_result = await feishu_client.send(
                title=title,
                content=content,
                links=links,
                use_rich_text=True,
            )

        elif rule.channel == NotificationChannel.EMAIL:
            if report:
                subject, text_content, html_content = self._build_email_report_message(
                    subscription, report
                )
                to_email = getattr(subscription, "email", None) or email_client.from_email
                send_result = await email_client.send(
                    to_email=to_email,
                    subject=subject,
                    text_content=text_content,
                    html_content=html_content,
                )
            else:
                subject, text_content, html_content = self._build_email_message(
                    subscription, event
                )
                to_email = getattr(subscription, "email", None) or email_client.from_email
                send_result = await email_client.send(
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
                "Notification sent successfully: delivery_id=%s, channel=%s, subscription=%s",
                delivery.id,
                rule.channel,
                subscription.id,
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
                "Notification failed: delivery_id=%s, channel=%s, subscription=%s, error=%s",
                delivery.id,
                rule.channel,
                subscription.id,
                error_code,
            )
            return False

    def _generate_report_idempotency_key(
        self,
        subscription_id: uuid.UUID,
        report_id: uuid.UUID,
        channel: NotificationChannel = NotificationChannel.FEISHU_BOT,
    ) -> str:
        """生成日报通知的幂等键。

        Args:
            subscription_id: 订阅 ID
            report_id: 报告 ID
            channel: 通知渠道

        Returns:
            幂等键字符串
        """
        channel_prefix = {
            NotificationChannel.FEISHU_BOT: "feishu_report",
            NotificationChannel.EMAIL: "email_report",
        }
        prefix = channel_prefix.get(channel, "report")
        return f"{prefix}:{subscription_id}:{report_id}"

    async def send_scheduled_report_notification(
        self,
        subscription_id: uuid.UUID,
        report_id: uuid.UUID,
    ) -> dict[str, Any]:
        """为日报发送通知。

        流程：
        1. 检查订阅是否存在并启用
        2. 查询所有启用的 SCHEDULED 通知规则（飞书和邮件）
        3. 检查空日报是否跳过（遵循 send_empty_report 配置）
        4. 对每个渠道发送通知
        5. 记录发送结果

        Args:
            subscription_id: 订阅 ID
            report_id: 报告 ID

        Returns:
            统计字典
        """
        from app.models.report import Report

        stats = {
            "notifications_sent": 0,
            "notifications_failed": 0,
            "notifications_skipped": 0,
        }

        # 1. 检查订阅
        subscription = await self.session.get(Subscription, subscription_id)
        if not subscription or not subscription.enabled:
            logger.debug("Subscription %s not found or disabled", subscription_id)
            return stats

        # 查询订阅的 SCHEDULED 通知规则
        from sqlalchemy import select
        stmt = select(NotificationRule).where(
            NotificationRule.subscription_id == subscription_id,
            NotificationRule.enabled == True,
            NotificationRule.delivery_type == DeliveryType.SCHEDULED,
        )
        result = await self.session.execute(stmt)
        scheduled_rules = list(result.scalars().all())

        # 2. 查询报告
        report = await self.session.get(Report, report_id)
        if not report:
            logger.warning("Report %s not found for notification", report_id)
            return stats

        # 3. 确定是否发送空日报（任一规则允许则发送）
        send_empty = any(rule.send_empty_report for rule in scheduled_rules) if scheduled_rules else True

        if not scheduled_rules:
            logger.debug(
                "No active scheduled notification rules for subscription %s",
                subscription_id,
            )
            return stats

        # 获取运行时配置和客户端
        feishu_config = await self.config_provider.get_feishu_config()
        email_config = await self.config_provider.get_email_config()
        feishu_client = self.config_provider.create_feishu_client(feishu_config)
        email_client = self.config_provider.create_email_client(email_config)
        feishu_enabled = feishu_config.enabled
        email_enabled = email_config.enabled

        feishu_rules = [r for r in scheduled_rules if r.channel == NotificationChannel.FEISHU_BOT]
        email_rules = [r for r in scheduled_rules if r.channel == NotificationChannel.EMAIL]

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
            stats["notifications_skipped"] = len(scheduled_rules)
            return stats

        # 4. 发送飞书通知（空日报遵循 feishu 规则的 send_empty_report）
        feishu_send_empty = any(r.send_empty_report for r in feishu_rules) if feishu_rules else True
        if report.item_count == 0 and not feishu_send_empty:
            logger.debug("Empty report %s skipped by feishu (send_empty_report=False)", report_id)
        elif feishu_rules:
            for rule in feishu_rules:
                idempotency_key = self._generate_report_idempotency_key(
                    subscription_id, report_id, NotificationChannel.FEISHU_BOT
                )

                existing = await self.notification_repo.get_by_idempotency_key(idempotency_key)
                if existing:
                    stats["notifications_skipped"] += 1
                    continue

                send_result = await self._send_single_notification(
                    subscription=subscription,
                    report=report,
                    rule=rule,
                    idempotency_key=idempotency_key,
                    report_id=report_id,
                    feishu_client=feishu_client,
                )

                if send_result:
                    stats["notifications_sent"] += 1
                else:
                    stats["notifications_failed"] += 1

        # 6. 发送邮件通知（空日报遵循邮件规则的 send_empty_report）
        email_send_empty = any(r.send_empty_report for r in email_rules) if email_rules else True
        if report.item_count == 0 and not email_send_empty:
            logger.debug(
                "Empty report %s skipped by email (send_empty_report=False)",
                report_id,
            )
            stats["notifications_skipped"] += len(email_rules)
        elif email_rules:
            for rule in email_rules:
                idempotency_key = self._generate_report_idempotency_key(
                    subscription_id, report_id, NotificationChannel.EMAIL
                )

                existing = await self.notification_repo.get_by_idempotency_key(idempotency_key)
                if existing:
                    stats["notifications_skipped"] += 1
                    continue

                send_result = await self._send_single_notification(
                    subscription=subscription,
                    report=report,
                    rule=rule,
                    idempotency_key=idempotency_key,
                    report_id=report_id,
                    email_client=email_client,
                )

                if send_result:
                    stats["notifications_sent"] += 1
                else:
                    stats["notifications_failed"] += 1

        # 提交事务，确保幂等键记录持久化
        try:
            await self.session.commit()
        except Exception as e:
            logger.exception("Failed to commit notification session: %s", e)

        return stats

    def _build_feishu_report_message(
        self,
        subscription: Subscription,
        report,
    ) -> tuple[str, str, list[dict[str, str]]]:
        """构建飞书日报消息内容（纯文本，不含 Markdown）。

        Feishu 不支持 Markdown，使用纯文本 + emoji。

        Args:
            subscription: 订阅
            report: 报告对象（包含 content JSON）

        Returns:
            (title, content, links)
        """
        import json

        title = report.title or "每日热点汇总"
        title = title[:MAX_TITLE_LENGTH]

        # 解析 content JSON
        content_data = None
        if report.content:
            try:
                content_data = json.loads(report.content)
            except Exception:
                pass

        # 构建正文（纯文本，无 Markdown 语法）
        parts = [f"【订阅】{subscription.name}", ""]

        if content_data:
            stats = content_data.get("statistics", {})
            window_start = content_data.get("window_start", "")
            window_end = content_data.get("window_end", "")

            parts.append(f"时间范围: {window_start} ~ {window_end}")
            parts.append("")
            parts.append("= 统计概览 =")
            parts.append(f"  热点总数: {stats.get('total_count', 0)}")
            parts.append(f"  高优先级(>=80): {stats.get('high_priority_count', 0)}")
            parts.append(f"  已确认: {stats.get('confirmed_count', 0)}")
            parts.append(f"  官方来源数: {stats.get('official_source_count', 0)}")
            parts.append("")

            # Top 热点
            top_hotspots = content_data.get("top_hotspots", [])
            if top_hotspots:
                parts.append("= Top 热点 =")
                parts.append("")
                for i, hs in enumerate(top_hotspots[:5], 1):
                    parts.append(
                        f"{i}. {hs.get('title', 'N/A')} "
                        f"[优先级:{hs.get('priority_score', 0):.1f}]"
                    )
            else:
                parts.append("本时段内无匹配热点")
        else:
            parts.append(f"热点总数: {report.item_count}")

        content = "\n".join(parts)

        # 从 content JSON 提取安全链接
        links = []
        if content_data:
            for hs in content_data.get("top_hotspots", [])[:5]:
                url = hs.get("primary_url")
                if url and self._is_safe_url(url):
                    links.append({
                        "name": self._truncate_url(url),
                        "url": url[:MAX_URL_LENGTH],
                    })

        return title, content, links

    def _build_email_report_message(
        self,
        subscription: Subscription,
        report,
    ) -> tuple[str, str, str]:
        """构建邮件日报消息内容。

        Args:
            subscription: 订阅
            report: 报告对象（包含 content JSON）

        Returns:
            (subject, text_content, html_content)
        """
        import json

        title = report.title or "每日热点汇总"
        title = title[:MAX_TITLE_LENGTH]
        subject = f"[{subscription.name}] {title}"

        # 解析 content JSON
        content_data = None
        if report.content:
            try:
                content_data = json.loads(report.content)
            except Exception:
                pass

        # 构建纯文本内容
        text_lines = [f"订阅: {subscription.name}", ""]

        if content_data:
            stats = content_data.get("statistics", {})
            window_start = content_data.get("window_start", "")
            window_end = content_data.get("window_end", "")

            text_lines.append(f"时间范围: {window_start} ~ {window_end}")
            text_lines.append("")
            text_lines.append("统计概览:")
            text_lines.append(f"  - 热点总数: {stats.get('total_count', 0)}")
            text_lines.append(f"  - 高优先级: {stats.get('high_priority_count', 0)}")
            text_lines.append(f"  - 已确认: {stats.get('confirmed_count', 0)}")
            text_lines.append(f"  - 官方来源: {stats.get('official_source_count', 0)}")
            text_lines.append("")

            # Top 热点
            top_hotspots = content_data.get("top_hotspots", [])
            if top_hotspots:
                text_lines.append("Top 热点:")
                for i, hs in enumerate(top_hotspots[:5], 1):
                    text_lines.append(
                        f"  {i}. {hs.get('title', 'N/A')} "
                        f"[优先级:{hs.get('priority_score', 0):.1f}]"
                    )
                    if hs.get("primary_url"):
                        text_lines.append(f"     {hs['primary_url']}")
            else:
                text_lines.append("本时段内无匹配热点")
        else:
            text_lines.append(f"热点总数: {report.item_count}")

        text_content = "\n".join(text_lines)

        # 构建 HTML 内容
        html_lines = [
            "<html><body>",
            f"<h2>{html.escape(title)}</h2>",
            f"<p><b>订阅:</b> {html.escape(subscription.name)}</p>",
        ]

        if content_data:
            stats = content_data.get("statistics", {})
            window_start = content_data.get("window_start", "")
            window_end = content_data.get("window_end", "")

            html_lines.extend([
                f"<p><b>时间范围:</b> {html.escape(window_start)} ~ {html.escape(window_end)}</p>",
                "<h3>统计概览</h3>",
                "<table border='0' cellpadding='3'>",
                f"<tr><td>热点总数:</td><td>{stats.get('total_count', 0)}</td></tr>",
                f"<tr><td>高优先级:</td><td>{stats.get('high_priority_count', 0)}</td></tr>",
                f"<tr><td>已确认:</td><td>{stats.get('confirmed_count', 0)}</td></tr>",
                f"<tr><td>官方来源:</td><td>{stats.get('official_source_count', 0)}</td></tr>",
                "</table>",
            ])

            top_hotspots = content_data.get("top_hotspots", [])
            if top_hotspots:
                html_lines.append("<h3>Top 热点</h3><ol>")
                for hs in top_hotspots[:5]:
                    hs_title = html.escape(hs.get("title", "N/A"))
                    hs_priority = hs.get("priority_score", 0)
                    hs_url = hs.get("primary_url", "")
                    if hs_url and self._is_safe_url(hs_url):
                        safe_url = html.escape(hs_url[:MAX_URL_LENGTH])
                        html_lines.append(
                            f"<li><b>{hs_title}</b> [优先级:{hs_priority:.1f}]<br/>"
                            f"<a href='{safe_url}'>{safe_url}</a></li>"
                        )
                    else:
                        html_lines.append(
                            f"<li><b>{hs_title}</b> [优先级:{hs_priority:.1f}]</li>"
                        )
                html_lines.append("</ol>")
            else:
                html_lines.append("<p>本时段内无匹配热点</p>")
        else:
            html_lines.append(f"<p>热点总数: {report.item_count}</p>")

        html_lines.append("</body></html>")
        html_content = "\n".join(html_lines)

        return subject, text_content, html_content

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
