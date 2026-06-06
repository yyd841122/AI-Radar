"""AI Hot Radar - DataSource 数据源模型"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import SourceType


class DataSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """系统可用的数据源"""

    __tablename__ = "data_sources"

    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(
        Enum(SourceType, name="source_type"),
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    trust_level: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    requires_api_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    configuration: Mapped[dict | None] = mapped_column(nullable=True)
    health_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # 关系
    raw_contents: Mapped[list["RawContent"]] = relationship(  # noqa: F821
        "RawContent", back_populates="data_source", lazy="selectin"
    )
