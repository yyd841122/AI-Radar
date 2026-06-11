"""AI Hot Radar - Notification 仓储

提供 NotificationDelivery 的 CRUD 操作。
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import NotificationChannel, NotificationDeliveryStatus
from app.models.notification import NotificationDelivery


class NotificationRepository:
    """通知投递仓储。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_delivery(
        self,
        notification_rule_id: uuid.UUID,
        subscription_id: uuid.UUID,
        hotspot_event_id: uuid.UUID | None = None,
        report_id: uuid.UUID | None = None,
        channel: NotificationChannel = NotificationChannel.FEISHU_BOT,
        idempotency_key: str = "",
    ) -> NotificationDelivery:
        """创建通知投递记录。

        Args:
            notification_rule_id: 通知规则 ID
            subscription_id: 订阅 ID
            hotspot_event_id: 热点事件 ID（可选）
            report_id: 报告 ID（可选，用于日报通知）
            channel: 通知渠道
            idempotency_key: 幂等键

        Returns:
            创建的 NotificationDelivery
        """
        delivery = NotificationDelivery(
            notification_rule_id=notification_rule_id,
            subscription_id=subscription_id,
            hotspot_event_id=hotspot_event_id,
            report_id=report_id,
            channel=channel,
            status=NotificationDeliveryStatus.PENDING,
            attempt_count=0,
            idempotency_key=idempotency_key,
        )
        self.session.add(delivery)
        await self.session.flush()
        # 重新加载以获取默认值
        await self.session.refresh(delivery)
        return delivery

    async def mark_success(
        self,
        delivery_id: uuid.UUID,
        provider_message_id: str | None = None,
    ) -> None:
        """标记通知为成功。

        Args:
            delivery_id: 投递记录 ID
            provider_message_id: 提供商消息 ID（可选）
        """
        delivery = await self.session.get(NotificationDelivery, delivery_id)
        if delivery:
            delivery.status = NotificationDeliveryStatus.SENT
            delivery.sent_at = datetime.now(UTC)
            delivery.attempt_count += 1
            delivery.provider_message_id = provider_message_id

    async def mark_failed(
        self,
        delivery_id: uuid.UUID,
        error_code: str,
        error_message: str,
    ) -> None:
        """标记通知为失败。

        Args:
            delivery_id: 投递记录 ID
            error_code: 错误代码
            error_message: 错误消息
        """
        delivery = await self.session.get(NotificationDelivery, delivery_id)
        if delivery:
            delivery.status = NotificationDeliveryStatus.FAILED
            delivery.failed_at = datetime.now(UTC)
            delivery.attempt_count += 1
            delivery.error_code = error_code[:50]
            delivery.error_message = error_message[:1000]

    async def mark_skipped(
        self,
        delivery_id: uuid.UUID,
    ) -> None:
        """标记通知为跳过。

        Args:
            delivery_id: 投递记录 ID
        """
        delivery = await self.session.get(NotificationDelivery, delivery_id)
        if delivery:
            delivery.status = NotificationDeliveryStatus.SKIPPED

    async def get_by_id(
        self,
        delivery_id: uuid.UUID,
    ) -> NotificationDelivery | None:
        """根据 ID 获取投递记录。

        Args:
            delivery_id: 投递记录 ID

        Returns:
            NotificationDelivery 或 None
        """
        return await self.session.get(
            NotificationDelivery,
            delivery_id,
            options=[selectinload(NotificationDelivery.notification_rule)],
        )

    async def get_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> NotificationDelivery | None:
        """根据幂等键获取投递记录。

        Args:
            idempotency_key: 幂等键

        Returns:
            NotificationDelivery 或 None
        """
        stmt = select(NotificationDelivery).where(
            NotificationDelivery.idempotency_key == idempotency_key
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_by_subscription(
        self,
        subscription_id: uuid.UUID,
        status: NotificationDeliveryStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[NotificationDelivery], int]:
        """列出订阅的通知投递记录。

        Args:
            subscription_id: 订阅 ID
            status: 状态过滤（可选）
            limit: 返回数量限制
            offset: 偏移量

        Returns:
            (投递记录列表, 总数)
        """
        # 构建基础查询
        stmt = select(NotificationDelivery).where(
            NotificationDelivery.subscription_id == subscription_id
        )

        # 添加状态过滤
        if status:
            stmt = stmt.where(NotificationDelivery.status == status)

        # 获取总数
        count_stmt = select(NotificationDelivery.id).where(
            NotificationDelivery.subscription_id == subscription_id
        )
        if status:
            count_stmt = count_stmt.where(NotificationDelivery.status == status)

        count_result = await self.session.execute(count_stmt)
        total = len(count_result.all())

        # 添加排序和分页
        stmt = stmt.order_by(NotificationDelivery.created_at.desc()).limit(
            limit
        ).offset(offset)

        # 添加预加载
        stmt = stmt.options(selectinload(NotificationDelivery.notification_rule))

        # 执行查询
        result = await self.session.execute(stmt)
        deliveries = list(result.scalars().all())

        return deliveries, total

    async def list_all(
        self,
        status: NotificationDeliveryStatus | None = None,
        subscription_id: uuid.UUID | None = None,
        channel: NotificationChannel | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[NotificationDelivery], int]:
        """列出所有通知投递记录（支持多条件过滤）。

        Args:
            status: 状态过滤（可选）
            subscription_id: 订阅 ID 过滤（可选）
            channel: 渠道过滤（可选）
            limit: 返回数量限制
            offset: 偏移量

        Returns:
            (投递记录列表, 总数)
        """
        # 构建基础查询
        stmt = select(NotificationDelivery)

        # 添加过滤条件
        if status:
            stmt = stmt.where(NotificationDelivery.status == status)
        if subscription_id:
            stmt = stmt.where(NotificationDelivery.subscription_id == subscription_id)
        if channel:
            stmt = stmt.where(NotificationDelivery.channel == channel)

        # 获取总数
        count_stmt = select(NotificationDelivery.id)
        if status:
            count_stmt = count_stmt.where(NotificationDelivery.status == status)
        if subscription_id:
            count_stmt = count_stmt.where(NotificationDelivery.subscription_id == subscription_id)
        if channel:
            count_stmt = count_stmt.where(NotificationDelivery.channel == channel)

        count_result = await self.session.execute(count_stmt)
        total = len(count_result.all())

        # 添加排序和分页
        stmt = stmt.order_by(NotificationDelivery.created_at.desc()).limit(
            limit
        ).offset(offset)

        # 添加预加载
        stmt = stmt.options(selectinload(NotificationDelivery.notification_rule))

        # 执行查询
        result = await self.session.execute(stmt)
        deliveries = list(result.scalars().all())

        return deliveries, total
