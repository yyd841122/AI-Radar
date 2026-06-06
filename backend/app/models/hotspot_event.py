"""AI Hot Radar - HotspotEvent 热点事件模型"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Enum, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import TrendStatus, VerificationStatus


class HotspotEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """去重和聚类后的热点事件"""

    __tablename__ = "hotspot_events"
    __table_args__ = (
        CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="ck_hotspot_events_relevance",
        ),
        CheckConstraint(
            "confidence_score >= 0 AND confidence_score <= 100",
            name="ck_hotspot_events_confidence",
        ),
        CheckConstraint(
            "heat_score >= 0 AND heat_score <= 100",
            name="ck_hotspot_events_heat",
        ),
        CheckConstraint(
            "freshness_score >= 0 AND freshness_score <= 100",
            name="ck_hotspot_events_freshness",
        ),
        CheckConstraint(
            "priority_score >= 0 AND priority_score <= 100",
            name="ck_hotspot_events_priority",
        ),
        Index("ix_hotspot_events_first_published_at", "first_published_at"),
        Index("ix_hotspot_events_priority_score", "priority_score"),
        Index("ix_hotspot_events_verification_status", "verification_status"),
        Index("ix_hotspot_events_trend_status", "trend_status"),
    )

    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    event_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    entities: Mapped[dict | None] = mapped_column(nullable=True)
    tags: Mapped[dict | None] = mapped_column(nullable=True)
    first_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    official_source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    heat_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    freshness_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, name="verification_status"),
        nullable=False,
        default=VerificationStatus.NEEDS_VERIFICATION,
    )
    trend_status: Mapped[TrendStatus | None] = mapped_column(
        Enum(TrendStatus, name="trend_status"),
        nullable=True,
    )
    score_reasons: Mapped[dict | None] = mapped_column(nullable=True)
    positive_evidence: Mapped[dict | None] = mapped_column(nullable=True)
    negative_evidence: Mapped[dict | None] = mapped_column(nullable=True)
    suspicious_signals: Mapped[dict | None] = mapped_column(nullable=True)

    # 关系
    hotspot_sources: Mapped[list["HotspotSource"]] = relationship(  # noqa: F821
        "HotspotSource",
        back_populates="hotspot_event",
        lazy="selectin",
        passive_deletes=True,
    )
    subscription_matches: Mapped[list["SubscriptionMatch"]] = relationship(  # noqa: F821
        "SubscriptionMatch",
        back_populates="hotspot_event",
        lazy="selectin",
        passive_deletes=True,
    )
