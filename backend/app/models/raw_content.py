"""AI Hot Radar - RawContent 原始内容模型"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class RawContent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """从数据源获得的原始推文、文章、帖子等"""

    __tablename__ = "raw_contents"
    __table_args__ = (
        # 同一来源的 external_id 不重复
        Index("uq_raw_contents_source_external", "source_id", "external_id", unique=True),
        Index("ix_raw_contents_published_at", "published_at"),
        Index("ix_raw_contents_discovered_at", "discovered_at"),
        Index("ix_raw_contents_content_hash", "content_hash"),
        Index("ix_raw_contents_url_hash", "url_hash"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False)
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    author_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    author_external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    engagement_metrics: Mapped[dict | None] = mapped_column(nullable=True)
    raw_metadata: Mapped[dict | None] = mapped_column(nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    url_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_official: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # 关系
    data_source: Mapped["DataSource"] = relationship(  # noqa: F821
        back_populates="raw_contents"
    )
