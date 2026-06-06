"""AI Hot Radar - NotificationRule 和 NotificationDelivery 模型"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import DeliveryType, NotificationChannel, NotificationDeliveryStatus


class NotificationRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """订阅的通知策略"""

    __tablename__ = "notification_rules"

    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[NotificationChannel] = mapped_column(
        Enum(NotificationChannel, name="notification_channel"),
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    delivery_type: Mapped[DeliveryType] = mapped_column(
        Enum(DeliveryType, name="delivery_type"),
        nullable=False,
        default=DeliveryType.SCHEDULED,
    )
    schedule_config: Mapped[dict | None] = mapped_column(nullable=True)
    minimum_relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    minimum_confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    minimum_priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    maximum_items: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    send_empty_report: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # 关系
    subscription: Mapped["Subscription"] = relationship(back_populates="notification_rules")  # noqa: F821
    deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        "NotificationDelivery",
        back_populates="notification_rule",
        lazy="selectin",
        passive_deletes=True,
    )


class NotificationDelivery(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """记录一次具体通知投递"""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        # idempotency_key 唯一，防重复通知
        UniqueConstraint("idempotency_key", name="uq_notification_deliveries_idempotency"),
        Index("ix_notification_deliveries_status", "status"),  # noqa: F821
        Index("ix_notification_deliveries_scheduled_at", "scheduled_at"),  # noqa: F821
    )

    notification_rule_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notification_rules.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    hotspot_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("hotspot_events.id", ondelete="SET NULL"), nullable=True
    )
    report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("reports.id", ondelete="SET NULL"), nullable=True)
    channel: Mapped[NotificationChannel] = mapped_column(
        Enum(NotificationChannel, name="notification_channel"),
        nullable=False,
    )
    status: Mapped[NotificationDeliveryStatus] = mapped_column(
        Enum(NotificationDeliveryStatus, name="notification_delivery_status"),
        nullable=False,
        default=NotificationDeliveryStatus.PENDING,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)

    # 关系
    notification_rule: Mapped["NotificationRule"] = relationship(back_populates="deliveries")
