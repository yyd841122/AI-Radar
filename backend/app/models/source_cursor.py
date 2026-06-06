"""AI Hot Radar - SourceCursor 增量扫描游标模型"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SourceCursor(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """记录每个数据源或订阅组合的增量扫描位置"""

    __tablename__ = "source_cursors"
    __table_args__ = (
        # 同一 source + subscription 组合唯一
        # 注意：subscription_id 允许 NULL 表示全局游标
        # SQLite 中 NULL 不参与 UNIQUE 约束比较，这是预期行为
        {"sqlite_autoincrement": True},
    )

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=True
    )
    cursor_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_item_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # 关系
    subscription: Mapped["Subscription | None"] = relationship(  # noqa: F821
        back_populates="source_cursors"
    )
