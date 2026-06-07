"""AI Hot Radar - Subscription 订阅模型"""

from sqlalchemy import Boolean, Enum, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import MonitoringMode, SortMode


class Subscription(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """用户创建的监控订阅"""

    __tablename__ = "subscriptions"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    monitoring_mode: Mapped[MonitoringMode] = mapped_column(
        Enum(MonitoringMode, name="monitoring_mode"),
        nullable=False,
        default=MonitoringMode.EXACT_MONITORING,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    content_languages: Mapped[dict | None] = mapped_column(nullable=True)
    summary_language: Mapped[str] = mapped_column(String(30), nullable=False, default="original")
    regions: Mapped[dict | None] = mapped_column(nullable=True)
    include_keywords: Mapped[dict | None] = mapped_column(nullable=True)
    exclude_keywords: Mapped[dict | None] = mapped_column(nullable=True)
    scan_frequency: Mapped[str] = mapped_column(String(10), nullable=False, default="3h")
    delivery_schedule: Mapped[dict | None] = mapped_column(nullable=True)
    minimum_relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    minimum_confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    minimum_heat_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    maximum_report_items: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    sort_mode: Mapped[SortMode] = mapped_column(
        Enum(SortMode, name="sort_mode"),
        nullable=False,
        default=SortMode.PRIORITY,
    )
    immediate_alert_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # 关系（passive_deletes=True：让数据库 ON DELETE CASCADE 处理，避免 ORM 先 NULL FK）
    search_strategies: Mapped[list["SearchStrategy"]] = relationship(  # noqa: F821
        "SearchStrategy",
        back_populates="subscription",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    scan_runs: Mapped[list["ScanRun"]] = relationship(  # noqa: F821
        "ScanRun",
        back_populates="subscription",
        lazy="selectin",
        passive_deletes=True,
    )
    notification_rules: Mapped[list["NotificationRule"]] = relationship(  # noqa: F821
        "NotificationRule",
        back_populates="subscription",
        lazy="selectin",
        passive_deletes=True,
    )
    subscription_matches: Mapped[list["SubscriptionMatch"]] = relationship(  # noqa: F821
        "SubscriptionMatch",
        back_populates="subscription",
        lazy="selectin",
        passive_deletes=True,
    )
    source_cursors: Mapped[list["SourceCursor"]] = relationship(  # noqa: F821
        "SourceCursor",
        back_populates="subscription",
        lazy="selectin",
        passive_deletes=True,
    )
    reports: Mapped[list["Report"]] = relationship(  # noqa: F821
        "Report",
        back_populates="subscription",
        lazy="selectin",
        passive_deletes=True,
    )
