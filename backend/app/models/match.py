"""AI Hot Radar - SubscriptionMatch 订阅-热点匹配模型"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SubscriptionMatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """表示一个热点对某条订阅的匹配结果"""

    __tablename__ = "subscription_matches"
    __table_args__ = (
        # 同一订阅与热点组合必须唯一
        UniqueConstraint(
            "subscription_id",
            "hotspot_event_id",
            name="uq_subscription_matches_sub_hotspot",
        ),
        # 索引：按订阅查询匹配
        {"sqlite_autoincrement": True},
    )

    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    hotspot_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hotspot_events.id", ondelete="CASCADE"), nullable=False
    )
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    match_reasons: Mapped[dict | None] = mapped_column(nullable=True)
    matched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_ignored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # 关系
    subscription: Mapped["Subscription"] = relationship(back_populates="subscription_matches")  # noqa: F821
    hotspot_event: Mapped["HotspotEvent"] = relationship(back_populates="subscription_matches")  # noqa: F821
