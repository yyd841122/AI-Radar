"""AI Hot Radar - SearchStrategy 搜索策略模型"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SearchStrategy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """AI 生成的结构化搜索策略"""

    __tablename__ = "search_strategies"

    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(nullable=False, default=1)
    detected_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    normalized_topic: Mapped[str | None] = mapped_column(Text, nullable=True)
    monitoring_intent: Mapped[str | None] = mapped_column(Text, nullable=True)
    entities: Mapped[dict | None] = mapped_column(nullable=True)
    subtopics: Mapped[dict | None] = mapped_column(nullable=True)
    synonyms: Mapped[dict | None] = mapped_column(nullable=True)
    aliases: Mapped[dict | None] = mapped_column(nullable=True)
    english_queries: Mapped[dict | None] = mapped_column(nullable=True)
    chinese_queries: Mapped[dict | None] = mapped_column(nullable=True)
    other_language_queries: Mapped[dict | None] = mapped_column(nullable=True)
    exact_queries: Mapped[dict | None] = mapped_column(nullable=True)
    broad_queries: Mapped[dict | None] = mapped_column(nullable=True)
    negative_keywords: Mapped[dict | None] = mapped_column(nullable=True)
    suggested_sources: Mapped[dict | None] = mapped_column(nullable=True)
    ambiguities: Mapped[dict | None] = mapped_column(nullable=True)
    split_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    split_suggestions: Mapped[dict | None] = mapped_column(nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    generated_by_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    # 关系
    subscription: Mapped["Subscription"] = relationship(back_populates="search_strategies")  # noqa: F821
