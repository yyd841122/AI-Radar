"""AI Hot Radar - LoginAttempt 登录失败与限流状态模型

用于在 SQLite 中持久化登录端点的失败计数与封禁状态，
支持多 worker / 多进程共享同一计数。

设计原则：
- key_hash 是不可逆哈希：原始用户名 / IP 不入库。
- dimension 区分 "ip" 与 "username" 两个限流维度。
- failure_count 仅在窗口内递增；超过窗口则逻辑上"重置"。
- blocked_until 设为绝对时间戳（UTC），到期自动放行。
- 唯一约束 (dimension, key_hash) 保证原子 upsert。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class LoginAttempt(Base, UUIDPrimaryKeyMixin):
    """登录失败与限流状态记录。"""

    __tablename__ = "login_attempts"

    # 限流维度：'ip' 或 'username'。原始值不入库。
    dimension: Mapped[str] = mapped_column(String(16), nullable=False)

    # 不可逆哈希后的键（IP 标准化后哈希 / 用户名规范化后哈希，使用服务端 salt）。
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # 当前窗口内的失败次数。
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 窗口起点（UTC）。超过 AUTH_LOGIN_WINDOW_SECONDS 时视为窗口过期。
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # 封禁到期时间（UTC，None 表示未封禁）。
    blocked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # 最近一次失败时间（UTC），便于排查。
    last_failure_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("dimension", "key_hash", name="uq_login_attempts_dimension_key"),
        Index("ix_login_attempts_blocked_until", "blocked_until"),
        Index("ix_login_attempts_last_failure_at", "last_failure_at"),
    )
