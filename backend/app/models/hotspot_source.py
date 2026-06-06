"""AI Hot Radar - HotspotSource 热点-原始内容关联模型"""

import uuid

from sqlalchemy import Boolean, Enum, Float, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import RelationshipType


class HotspotSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """连接 HotspotEvent 和 RawContent 的多对多关联"""

    __tablename__ = "hotspot_sources"
    __table_args__ = (
        # 同一 Event 与 RawContent 组合必须唯一
        UniqueConstraint(
            "hotspot_event_id",
            "raw_content_id",
            name="uq_hotspot_sources_event_content",
        ),
    )

    hotspot_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hotspot_events.id", ondelete="CASCADE"), nullable=False
    )
    raw_content_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("raw_contents.id", ondelete="RESTRICT"), nullable=False
    )
    relationship_type: Mapped[RelationshipType | None] = mapped_column(
        Enum(RelationshipType, name="relationship_type"),
        nullable=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    # 关系
    hotspot_event: Mapped["HotspotEvent"] = relationship(  # noqa: F821
        back_populates="hotspot_sources"
    )
    raw_content: Mapped["RawContent"] = relationship(  # noqa: F821
        lazy="selectin"
    )
