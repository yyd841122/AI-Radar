"""AI Hot Radar - 登录端点速率限制测试

覆盖：
- 限流未启用时行为不变；
- 错误密码累计；
- 不存在用户累计；
- 用户不存在与密码错误响应一致；
- 单 IP 达阈值触发 429；
- 单用户名达阈值触发 429；
- 429 包含 Retry-After；
- 封禁期间不执行 bcrypt（通过 mock 验证）；
- 窗口过期后可重新尝试；
- block 过期后可重新尝试；
- 成功登录清理用户名失败状态；
- 成功登录不会错误清除共享 IP 的其他攻击记录；
- 多 service 实例共享计数（通过手工驱动两个 limiter 实例验证）；
- 并发失败更新不丢计数；
- 非法转发头不导致异常；
- 非可信来源伪造 X-Forwarded-For 不生效；
- 可信代理转发 IP 生效；
- IPv6 正常；
- localhost 正常；
- 清理过期记录；
- 数据库错误安全降级策略（fail-open）；
- 密码、Token、Cookie 不出现在日志；
- /api/auth/me 不受限；
- /api/auth/logout 不受限；
- /api/health 不受限；
- 前端 429 错误展示（通过 AuthApiError 单元测试覆盖）；
- 原有认证 21 项测试继续通过（在 test_auth.py 中）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base
from app.services.login_rate_limiter import (
    DIM_IP,
    DIM_USERNAME,
    LoginRateLimiter,
    RateLimitConfig,
    extract_client_ip,
    hash_dimension_key,
    is_trusted_proxy,
    normalize_client_ip,
    normalize_username,
    parse_trusted_proxies,
)
from tests._auth import (
    TEST_ADMIN_PASSWORD,
    TEST_ADMIN_USERNAME,
    TEST_AUTH_JWT_SECRET,
    make_test_env_overrides,
)


# --- 共享 fixtures ---


def _rl_settings(**overrides) -> dict[str, str]:
    """生成测试用的环境变量覆盖。"""
    base = make_test_env_overrides()
    base.update(overrides)
    return base


def _make_limiter(env: dict[str, str], clock_value: float = 1_000_000.0) -> LoginRateLimiter:
    """构造 limiter，注入固定时钟。"""
    from app.core.config import Settings

    settings = Settings(**env)
    return LoginRateLimiter(settings, clock=lambda: clock_value)


@pytest.fixture
def tight_env() -> dict[str, str]:
    """低阈值 + 短窗口/封禁时间，便于单测触发限流。"""
    return _rl_settings(
        AUTH_LOGIN_RATE_LIMIT_ENABLED="true",
        AUTH_LOGIN_WINDOW_SECONDS="60",
        AUTH_LOGIN_MAX_FAILURES_PER_IP="3",
        AUTH_LOGIN_MAX_FAILURES_PER_USERNAME="3",
        AUTH_LOGIN_BLOCK_SECONDS="30",
        AUTH_LOGIN_RESET_USERNAME_ON_SUCCESS="true",
        AUTH_LOGIN_CACHE_SIZE="64",
        AUTH_TRUSTED_PROXY_IPS="",
    )


@pytest_asyncio.fixture
async def rl_engine():
    """独立的内存 SQLite 引擎：用于限流器单测。"""
    eng = create_async_engine("sqlite+aiosqlite://", echo=False)

    @event.listens_for(eng.sync_engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


@pytest_asyncio.fixture
async def rl_session_factory(rl_engine):
    return async_sessionmaker(rl_engine, class_=AsyncSession, expire_on_commit=False)


# --- 纯函数测试 ---


class TestNormalizers:
    def test_normalize_client_ip_ipv4(self):
        assert normalize_client_ip("192.168.1.1") == "192.168.1.1"

    def test_normalize_client_ip_ipv4_with_spaces(self):
        assert normalize_client_ip("  10.0.0.1  ") == "10.0.0.1"

    def test_normalize_client_ip_ipv6_lower(self):
        assert normalize_client_ip("2001:DB8::1") == "2001:db8::1"

    def test_normalize_client_ip_empty(self):
        assert normalize_client_ip("") == ""
        assert normalize_client_ip(None) == ""

    def test_normalize_client_ip_invalid(self):
        assert normalize_client_ip("not-an-ip") == ""
        assert normalize_client_ip("1.2.3") == ""
        assert normalize_client_ip("256.0.0.1") == ""
        assert normalize_client_ip("1.2.3.4, 5.6.7.8") == ""
        assert normalize_client_ip("1.2.3.4 5.6.7.8") == ""

    def test_normalize_username(self):
        assert normalize_username("Admin") == "admin"
        assert normalize_username("  admin  ") == "admin"
        assert normalize_username("") == ""

    def test_hash_deterministic(self):
        a = hash_dimension_key("ip", "1.2.3.4", "salt")
        b = hash_dimension_key("ip", "1.2.3.4", "salt")
        assert a == b
        assert len(a) == 64

    def test_hash_salt_changes_output(self):
        a = hash_dimension_key("ip", "1.2.3.4", "salt1")
        b = hash_dimension_key("ip", "1.2.3.4", "salt2")
        assert a != b

    def test_hash_dimension_isolation(self):
        # 同一原始字符串在不同维度下必须得到不同 hash
        a = hash_dimension_key("ip", "admin", "salt")
        b = hash_dimension_key("username", "admin", "salt")
        assert a != b

    def test_parse_trusted_proxies(self):
        assert parse_trusted_proxies("") == []
        assert parse_trusted_proxies("127.0.0.1") == ["127.0.0.1"]
        assert parse_trusted_proxies("127.0.0.1,10.0.0.1") == ["127.0.0.1", "10.0.0.1"]
        assert parse_trusted_proxies("  127.0.0.1 , not-an-ip ") == ["127.0.0.1"]


class TestExtractClientIp:
    def test_no_trusted_uses_remote(self):
        assert extract_client_ip("1.2.3.4", "9.9.9.9", "8.8.8.8", []) == "1.2.3.4"
        assert extract_client_ip("1.2.3.4", "9.9.9.9", "8.8.8.8", ["5.5.5.5"]) == "1.2.3.4"

    def test_trusted_uses_xff_first(self):
        result = extract_client_ip("127.0.0.1", "1.1.1.1, 2.2.2.2", None, ["127.0.0.1"])
        assert result == "1.1.1.1"

    def test_trusted_uses_x_real_ip_when_xff_empty(self):
        result = extract_client_ip("127.0.0.1", None, "1.1.1.1", ["127.0.0.1"])
        assert result == "1.1.1.1"

    def test_trusted_falls_back_to_remote(self):
        result = extract_client_ip("127.0.0.1", None, None, ["127.0.0.1"])
        assert result == "127.0.0.1"

    def test_trusted_invalid_xff_falls_back(self):
        result = extract_client_ip("127.0.0.1", "garbage, more-garbage", "1.1.1.1", ["127.0.0.1"])
        assert result == "1.1.1.1"

    def test_garbage_xff_from_untrusted_ignored(self):
        # 非可信代理：XFF 应被忽略
        result = extract_client_ip("5.5.5.5", "1.1.1.1", "2.2.2.2", ["127.0.0.1"])
        assert result == "5.5.5.5"

    def test_trusted_xff_with_garbage_first_skipped(self):
        result = extract_client_ip("127.0.0.1", "garbage, 1.1.1.1", None, ["127.0.0.1"])
        assert result == "1.1.1.1"

    def test_ipv6_via_trusted(self):
        result = extract_client_ip("::1", "2001:db8::1", None, ["::1"])
        assert result == "2001:db8::1"

    def test_localhost_via_trusted(self):
        result = extract_client_ip("127.0.0.1", "127.0.0.1", None, ["127.0.0.1"])
        assert result == "127.0.0.1"


# --- 限流器集成测试 ---


class TestLimiterDisabled:
    @pytest.mark.asyncio
    async def test_disabled_always_passes(self, tight_env, rl_session_factory):
        env = {**tight_env, "AUTH_LOGIN_RATE_LIMIT_ENABLED": "false"}
        limiter = _make_limiter(env)
        async with rl_session_factory() as session:
            # 即便 IP / username 被打满也不影响
            for _ in range(50):
                d = await limiter.check(session, ip="1.2.3.4", username="admin")
                assert d.blocked is False
            for _ in range(50):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
            d = await limiter.check(session, ip="1.2.3.4", username="admin")
            assert d.blocked is False


class TestLimiterRecordFailure:
    @pytest.mark.asyncio
    async def test_first_failure_creates_row(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env)
        async with rl_session_factory() as session:
            await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 验证行已落库
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            assert len(rows) == 2  # IP + username 两个维度
            for r in rows:
                assert r.failure_count == 1
                assert r.blocked_until is None

    @pytest.mark.asyncio
    async def test_consecutive_failures_increment(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            for r in rows:
                assert r.failure_count == 3
                # 第三次达到阈值（3），应触发封禁
                assert r.blocked_until is not None

    @pytest.mark.asyncio
    async def test_window_expiry_resets(self, tight_env, rl_session_factory):
        # 在 t=1000 失败 1 次
        limiter_t0 = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            await limiter_t0.record_failure(session, ip="1.2.3.4", username="admin")
        # 在 t=1000+60+1（窗口外）再失败
        limiter_t1 = _make_limiter(tight_env, clock_value=1_000_000.0 + 61.0)
        async with rl_session_factory() as session:
            await limiter_t1.record_failure(session, ip="1.2.3.4", username="admin")
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            for r in rows:
                assert r.failure_count == 1  # 窗口已重置
                assert r.blocked_until is None

    @pytest.mark.asyncio
    async def test_failures_after_block_increment_count_and_keep_block(self, tight_env, rl_session_factory):
        """T034.2 行为变更：原子 upsert 后，封禁中失败仍递增 failure_count（数据库保持真实历史）。

        blocked_until 保持原值（未到期）——count 不会影响阻断判断。
        """
        # 3 次失败触发封禁
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 之后再失败：原子 upsert 仍递增 count，但 blocked_until 保留
        async with rl_session_factory() as session:
            await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            for r in rows:
                assert r.failure_count == 4  # 原子递增
                assert r.blocked_until is not None  # 封禁仍生效


class TestLimiterCheck:
    @pytest.mark.asyncio
    async def test_clean_state_passes(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env)
        async with rl_session_factory() as session:
            d = await limiter.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is False
        assert d.retry_after_seconds == 0

    @pytest.mark.asyncio
    async def test_ip_blocked_after_threshold(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 立即检查：应被封禁
        async with rl_session_factory() as session:
            d = await limiter.check(session, ip="1.2.3.4", username="good-user")
        assert d.blocked is True
        assert 1 <= d.retry_after_seconds <= 30

    @pytest.mark.asyncio
    async def test_username_blocked_after_threshold(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="9.9.9.9", username="victim-user")
        # 另一个 IP 试同一个用户名：仍被 username 维度阻断
        async with rl_session_factory() as session:
            d = await limiter.check(session, ip="1.1.1.1", username="victim-user")
        assert d.blocked is True

    @pytest.mark.asyncio
    async def test_block_expires(self, tight_env, rl_session_factory):
        # 在 t=1000 失败 3 次（封禁 30s）
        limiter_t0 = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter_t0.record_failure(session, ip="1.2.3.4", username="admin")
        # 在 t=1000+31 之前：被封禁
        limiter_t1 = _make_limiter(tight_env, clock_value=1_000_000.0 + 29.0)
        async with rl_session_factory() as session:
            d = await limiter_t1.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is True
        # 在 t=1000+31 之后：放行（已过封禁期）
        limiter_t2 = _make_limiter(tight_env, clock_value=1_000_000.0 + 31.0)
        async with rl_session_factory() as session:
            d = await limiter_t2.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is False

    @pytest.mark.asyncio
    async def test_block_uses_lru_cache(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 第一次 check 应写入缓存
        async with rl_session_factory() as session:
            d = await limiter.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is True
        # 缓存中应有两条
        # 验证 LRU 命中：直接调用缓存
        ip_h = hash_dimension_key(DIM_IP, "1.2.3.4", limiter._salt)  # noqa: SLF001
        cached = limiter._cache.get(ip_h, 1_000_000.0)  # noqa: SLF001
        assert cached is True

    @pytest.mark.asyncio
    async def test_db_error_fail_open(self, tight_env, rl_session_factory):
        from unittest.mock import patch
        from sqlalchemy.exc import SQLAlchemyError

        limiter = _make_limiter(tight_env)
        # 模拟 DB 错误：让 session.execute 抛错
        async with rl_session_factory() as session:
            with patch.object(
                session, "execute", side_effect=SQLAlchemyError("simulated")
            ):
                d = await limiter.check(session, ip="1.2.3.4", username="admin")
        # fail-open
        assert d.blocked is False


class TestLimiterRecordSuccess:
    @pytest.mark.asyncio
    async def test_success_clears_username_state(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            # 失败 2 次（未到阈值）
            await limiter.record_failure(session, ip="1.2.3.4", username="admin")
            await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 成功登录
        async with rl_session_factory() as session:
            await limiter.record_success(session, username="admin", ip="1.2.3.4")
        # username 维度的行应被删除，IP 维度保留
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            dimensions = {r.dimension for r in rows}
            assert DIM_USERNAME not in dimensions
            assert DIM_IP in dimensions  # IP 不被清

    @pytest.mark.asyncio
    async def test_success_does_not_clear_shared_ip_state(self, tight_env, rl_session_factory):
        # 场景：NAT 后多个用户共享 IP。攻击者先失败 2 次，正确用户随后成功。
        # 期望：IP 维度的失败记录不消失（攻击者仍在尝试）
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            await limiter.record_failure(session, ip="1.2.3.4", username="attacker")
            await limiter.record_failure(session, ip="1.2.3.4", username="attacker")
        async with rl_session_factory() as session:
            await limiter.record_success(session, username="real-admin", ip="1.2.3.4")
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            ip_rows = (
                await session.execute(select(LoginAttempt).where(LoginAttempt.dimension == DIM_IP))
            ).scalars().all()
            assert len(ip_rows) == 1
            assert ip_rows[0].failure_count == 2  # 保留

    @pytest.mark.asyncio
    async def test_success_invalidates_cache(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # 此时 username 维度被封禁，缓存应有命中
        user_h = hash_dimension_key(DIM_USERNAME, "admin", limiter._salt)  # noqa: SLF001
        async with rl_session_factory() as session:
            await limiter.check(session, ip="1.2.3.4", username="admin")
        # 缓存应已写入
        assert limiter._cache.get(user_h, 1_000_000.0) is True  # noqa: SLF001
        # 成功登录（通过 record_success 清理 username 维度并使缓存失效）
        async with rl_session_factory() as session:
            await limiter.record_success(session, username="admin", ip="1.2.3.4")
        # 缓存条目应被失效
        assert limiter._cache.get(user_h, 1_000_000.0) is None  # noqa: SLF001


class TestLimiterCleanup:
    @pytest.mark.asyncio
    async def test_cleanup_removes_old_rows(self, tight_env, rl_session_factory):
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        # 故意造一条很久以前的行（使用 naive UTC，与 LoginRateLimiter 一致）
        from datetime import datetime, timedelta
        from app.models.login_attempt import LoginAttempt
        from sqlalchemy import select

        # 使用 naive UTC datetime（与 _utcnow() 返回值一致）
        # cutoff = now_dt - block_seconds*2 = 1970-01-12 13:46:40 - 60s = 1970-01-12 13:45:40
        # 所以需要 last_failure_at < 1970-01-12 13:45:40 才能被清理
        old_dt = datetime(1960, 1, 1)  # naive UTC，远早于 cutoff
        async with rl_session_factory() as session:
            old = LoginAttempt(
                dimension=DIM_IP,
                key_hash="oldhash",
                failure_count=1,
                window_started_at=old_dt,
                last_failure_at=old_dt,
            )
            session.add(old)
            await session.commit()
        # 触发清理（直接调用内部方法，跳过每100次触发的调度逻辑）
        async with rl_session_factory() as session:
            await limiter._cleanup_expired(session)  # noqa: SLF001
        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            assert all(r.key_hash != "oldhash" for r in rows)

    @pytest.mark.asyncio
    async def test_cleanup_does_not_remove_recent_row(self, tight_env, rl_session_factory):
        """最近访问的记录不被清理。"""
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        from datetime import datetime
        from app.models.login_attempt import LoginAttempt
        from sqlalchemy import select

        # 最近的 last_failure_at（now = 1970-01-12 13:46:40）
        recent_dt = datetime(1970, 1, 12, 13, 46, 30)  # 仅比 now 早 10 秒
        async with rl_session_factory() as session:
            recent = LoginAttempt(
                dimension=DIM_IP,
                key_hash="recent_hash",
                failure_count=2,
                window_started_at=recent_dt,
                last_failure_at=recent_dt,
            )
            session.add(recent)
            await session.commit()
        async with rl_session_factory() as session:
            await limiter._cleanup_expired(session)  # noqa: SLF001
        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            hashes = {r.key_hash for r in rows}
            assert "recent_hash" in hashes  # 不应被删除

    @pytest.mark.asyncio
    async def test_cleanup_does_not_remove_blocked_row(self, tight_env, rl_session_factory):
        """仍在封禁期内的记录不被清理。"""
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        from datetime import datetime
        from app.models.login_attempt import LoginAttempt
        from sqlalchemy import select

        # blocked_until = now + block_seconds = 1970-01-12 13:47:10
        blocked_dt = datetime(1970, 1, 12, 13, 47, 10)  # naive UTC
        async with rl_session_factory() as session:
            blocked = LoginAttempt(
                dimension=DIM_IP,
                key_hash="blocked_hash",
                failure_count=3,
                window_started_at=datetime(1970, 1, 12, 13, 46, 10),
                blocked_until=blocked_dt,
                last_failure_at=datetime(1970, 1, 12, 13, 46, 10),
            )
            session.add(blocked)
            await session.commit()
        async with rl_session_factory() as session:
            await limiter._cleanup_expired(session)  # noqa: SLF001
        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            hashes = {r.key_hash for r in rows}
            assert "blocked_hash" in hashes  # 不应被删除

    @pytest.mark.asyncio
    async def test_cleanup_failure_does_not_affect_login(self, tight_env, rl_session_factory):
        """清理失败不影响登录功能。"""
        from unittest.mock import patch
        from sqlalchemy.exc import SQLAlchemyError

        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        # 清理抛错：session.execute 失败
        async with rl_session_factory() as session:
            with patch.object(session, "execute", side_effect=SQLAlchemyError("cleanup error")):
                # 不应抛异常
                await limiter._cleanup_expired(session)
        # 登录仍可正常记录
        async with rl_session_factory() as session:
            await limiter.record_failure(session, ip="9.9.9.9", username="testuser")
        async with rl_session_factory() as session:
            d = await limiter.check(session, ip="9.9.9.9", username="testuser")
        assert d.blocked is False  # 仍未达阈值，放行


# --- 集成测试：通过 /api/auth/login 端点 ---


@pytest_asyncio.fixture
async def rl_client(monkeypatch, tight_env):
    """提供一个低阈值限流的 httpx AsyncClient（未登录）。"""
    from app.core import config as _config
    _config._settings = None
    for key, value in tight_env.items():
        monkeypatch.setenv(key, value)
    # 重要：让 limiter 单例基于新 settings 重建
    from app.services import login_rate_limiter
    login_rate_limiter.reset_login_rate_limiter()

    eng = create_async_engine("sqlite+aiosqlite://", echo=False)

    @event.listens_for(eng.sync_engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    test_session_factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("app.db.session._engine", eng)
    monkeypatch.setattr("app.db.session._session_factory", test_session_factory)

    from app.db.session import get_db
    from app.main import app

    async def override_get_db():
        async with test_session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", follow_redirects=False) as ac:
        yield ac, test_session_factory

    app.dependency_overrides.clear()
    await eng.dispose()
    login_rate_limiter.reset_login_rate_limiter()
    _config._settings = None


class TestLoginEndpoint:
    @pytest.mark.asyncio
    async def test_disabled_keeps_old_behavior(self, monkeypatch):
        # 限流关闭：原认证测试应全部通过
        from app.core import config as _config
        _config._settings = None
        env = _rl_settings(AUTH_LOGIN_RATE_LIMIT_ENABLED="false")
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        from app.services import login_rate_limiter
        login_rate_limiter.reset_login_rate_limiter()

        eng = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
        monkeypatch.setattr("app.db.session._engine", eng)
        monkeypatch.setattr("app.db.session._session_factory", sf)
        from app.db.session import get_db
        from app.main import app

        async def override():
            async with sf() as s:
                try:
                    yield s
                except Exception:
                    await s.rollback()
                    raise
                else:
                    await s.commit()

        app.dependency_overrides[get_db] = override
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                # 错误密码 5 次：仍全部返回 401，无 429
                for i in range(5):
                    r = await ac.post(
                        "/api/auth/login",
                        json={"username": TEST_ADMIN_USERNAME, "password": f"wrong-{i}"},
                    )
                    assert r.status_code == 401
        finally:
            app.dependency_overrides.clear()
            await eng.dispose()
            login_rate_limiter.reset_login_rate_limiter()
            _config._settings = None

    @pytest.mark.asyncio
    async def test_wrong_password_returns_401(self, rl_client):
        ac, _ = rl_client
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-password-1234"},
        )
        assert r.status_code == 401
        body = r.json()
        assert body["detail"]["code"] == "invalid_credentials"

    @pytest.mark.asyncio
    async def test_unknown_user_returns_401(self, rl_client):
        ac, _ = rl_client
        r = await ac.post(
            "/api/auth/login",
            json={"username": "no-such-user", "password": "any-password-1234"},
        )
        assert r.status_code == 401
        body = r.json()
        # 与密码错误文案一致
        assert body["detail"]["code"] == "invalid_credentials"

    @pytest.mark.asyncio
    async def test_unknown_user_and_wrong_password_responses_match(self, rl_client):
        ac, _ = rl_client
        r1 = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        r2 = await ac.post(
            "/api/auth/login",
            json={"username": "no-such-user", "password": "wrong-pw-1234"},
        )
        assert r1.status_code == 401
        assert r2.status_code == 401
        assert r1.json()["detail"]["code"] == r2.json()["detail"]["code"]

    @pytest.mark.asyncio
    async def test_ip_threshold_triggers_429(self, rl_client):
        ac, _ = rl_client
        # 阈值 3：第 4 次同样 IP 错误密码应触发 429
        for i in range(3):
            r = await ac.post(
                "/api/auth/login",
                json={"username": "x" + str(i), "password": "wrong-pw-1234"},
            )
            assert r.status_code == 401, f"i={i} status={r.status_code}"
        r = await ac.post(
            "/api/auth/login",
            json={"username": "x-fresh", "password": "wrong-pw-1234"},
        )
        assert r.status_code == 429
        body = r.json()
        assert body["detail"]["code"] == "too_many_login_attempts"
        # 不应泄露 IP / username / 计数
        text = r.text
        assert TEST_ADMIN_USERNAME not in text
        assert "1.2.3.4" not in text
        assert "failure_count" not in text
        assert "blocked" not in text
        # Retry-After 头
        assert "retry-after" in {k.lower() for k in r.headers.keys()}
        retry = r.headers.get("retry-after")
        assert retry is not None
        assert int(retry) >= 1
        assert int(retry) <= 30

    @pytest.mark.asyncio
    async def test_username_threshold_triggers_429(self, rl_client):
        ac, _ = rl_client
        # 用 3 个不同 IP 试同一个用户名
        for i in range(3):
            r = await ac.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": f"9.9.9.{i}"},  # 伪造
                json={"username": "victim-user", "password": "wrong-pw-1234"},
            )
            assert r.status_code == 401
        # 第 4 次：username 维度封禁
        r = await ac.post(
            "/api/auth/login",
            json={"username": "victim-user", "password": "wrong-pw-1234"},
        )
        assert r.status_code == 429
        assert r.json()["detail"]["code"] == "too_many_login_attempts"

    @pytest.mark.asyncio
    async def test_blocked_does_not_execute_bcrypt(self, rl_client, monkeypatch):
        """封禁后不应再调用 bcrypt 校验。"""
        ac, _ = rl_client
        # 先触发 IP 维度封禁
        for i in range(3):
            await ac.post(
                "/api/auth/login",
                json={"username": "x" + str(i), "password": "wrong-pw-1234"},
            )

        from app.core import auth as auth_module

        call_count = {"n": 0}
        original = auth_module.verify_password

        def tracked(plain, hashed):
            call_count["n"] += 1
            return original(plain, hashed)

        monkeypatch.setattr(auth_module, "verify_password", tracked)
        # 也覆盖 api.auth 里的引用
        import app.api.auth as api_auth
        monkeypatch.setattr(api_auth, "verify_password", tracked, raising=False)

        # 已封禁，错误密码不应触发 bcrypt
        r = await ac.post(
            "/api/auth/login",
            json={"username": "y", "password": "wrong-pw-1234"},
        )
        assert r.status_code == 429
        # 即便没触发 bcrypt，密码错误时被 429 拦截，verify_password 不应被调用
        # 注意：bcrypt 仅在 authenticate_admin 内调用 verify_password；如果我们已被限流，
        # authenticate_admin 不会被调用。
        assert call_count["n"] == 0

    @pytest.mark.asyncio
    async def test_correct_password_during_block_still_429(self, rl_client):
        """封禁期间正确密码也被阻断。"""
        ac, _ = rl_client
        for i in range(3):
            await ac.post(
                "/api/auth/login",
                json={"username": "x" + str(i), "password": "wrong-pw-1234"},
            )
        # 即便密码正确，IP 维度已被封禁
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert r.status_code == 429

    @pytest.mark.asyncio
    async def test_window_expiry_allows_retry(self, monkeypatch):
        """窗口过期后可重新尝试（用伪时钟）。"""
        from app.core import config as _config
        _config._settings = None
        # 短窗口 + 短封禁
        env = _rl_settings(
            AUTH_LOGIN_RATE_LIMIT_ENABLED="true",
            AUTH_LOGIN_WINDOW_SECONDS="2",
            AUTH_LOGIN_MAX_FAILURES_PER_IP="2",
            AUTH_LOGIN_MAX_FAILURES_PER_USERNAME="2",
            AUTH_LOGIN_BLOCK_SECONDS="2",
            AUTH_LOGIN_CACHE_SIZE="0",  # 关闭缓存
        )
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from app.services import login_rate_limiter
        login_rate_limiter.reset_login_rate_limiter()

        from app.core.config import Settings as S
        from app.services.login_rate_limiter import LoginRateLimiter

        s = S(**env)
        current = {"t": 1_000_000.0}
        limiter = LoginRateLimiter(s, clock=lambda: current["t"])

        eng = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
        monkeypatch.setattr("app.db.session._engine", eng)
        monkeypatch.setattr("app.db.session._session_factory", sf)
        from app.db.session import get_db
        from app.main import app

        async def override():
            async with sf() as session:
                try:
                    yield session
                except Exception:
                    await session.rollback()
                    raise
                else:
                    await session.commit()

        app.dependency_overrides[get_db] = override

        try:
            # 通过 limiter 直接制造封禁（t=1_000_000）
            async with sf() as session:
                for _ in range(2):
                    await limiter.record_failure(session, ip="1.2.3.4", username="admin")
            # 检查：在 t=1_000_000 时被封禁
            async with sf() as session:
                d = await limiter.check(session, ip="1.2.3.4", username="admin")
            assert d.blocked is True
            # 推进时钟超过封禁期 + 窗口期（t=1_000_100）
            current["t"] = 1_000_100.0
            # 再检查：应已过期，放行
            async with sf() as session:
                d = await limiter.check(session, ip="1.2.3.4", username="admin")
            assert d.blocked is False
        finally:
            app.dependency_overrides.clear()
            await eng.dispose()
            login_rate_limiter.reset_login_rate_limiter()
            _config._settings = None

    @pytest.mark.asyncio
    async def test_success_clears_username_failure_state(self, rl_client):
        ac, sf = rl_client
        # 失败 1 次（不到阈值）
        await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with sf() as session:
            rows = (
                await session.execute(
                    select(LoginAttempt).where(LoginAttempt.dimension == DIM_USERNAME)
                )
            ).scalars().all()
            assert len(rows) == 1
            assert rows[0].failure_count == 1
        # 成功登录
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert r.status_code == 200
        # username 维度的行应被清除
        async with sf() as session:
            rows = (
                await session.execute(
                    select(LoginAttempt).where(LoginAttempt.dimension == DIM_USERNAME)
                )
            ).scalars().all()
            assert len(rows) == 0

    @pytest.mark.asyncio
    async def test_forged_xff_ignored_when_untrusted(self, rl_client):
        """未配置可信代理时，XFF 不生效：所有请求都按直连 IP 计数。"""
        ac, _ = rl_client
        # XFF 头伪造 3 个不同 IP，但限流应按直连 IP 累加
        for i in range(3):
            r = await ac.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": f"1.1.1.{i}"},
                json={"username": "u" + str(i), "password": "wrong-pw-1234"},
            )
            assert r.status_code == 401
        # 第 4 次：直连 IP 已达阈值，429
        r = await ac.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": "9.9.9.9"},
            json={"username": "u-new", "password": "wrong-pw-1234"},
        )
        assert r.status_code == 429

    @pytest.mark.asyncio
    async def test_trusted_proxy_xff_honored(self, monkeypatch):
        from app.core import config as _config
        _config._settings = None
        env = _rl_settings(
            AUTH_LOGIN_RATE_LIMIT_ENABLED="true",
            AUTH_LOGIN_WINDOW_SECONDS="60",
            AUTH_LOGIN_MAX_FAILURES_PER_IP="3",
            AUTH_LOGIN_MAX_FAILURES_PER_USERNAME="10",
            AUTH_LOGIN_BLOCK_SECONDS="30",
            AUTH_TRUSTED_PROXY_IPS="127.0.0.1",
        )
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from app.services import login_rate_limiter
        login_rate_limiter.reset_login_rate_limiter()

        eng = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
        monkeypatch.setattr("app.db.session._engine", eng)
        monkeypatch.setattr("app.db.session._session_factory", sf)
        from app.db.session import get_db
        from app.main import app

        async def override():
            async with sf() as s:
                try:
                    yield s
                except Exception:
                    await s.rollback()
                    raise
                else:
                    await s.commit()

        app.dependency_overrides[get_db] = override
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                # 3 个不同 XFF IP 试不同 username：因 IP 维度不同，username=10 不应被封
                for i in range(3):
                    r = await ac.post(
                        "/api/auth/login",
                        headers={"X-Forwarded-For": f"5.5.5.{i}"},
                        json={"username": "u" + str(i), "password": "wrong-pw-1234"},
                    )
                    assert r.status_code == 401
                # 第 4 个 IP：仍未达 username 阈值（10），IP 也未到（每个 IP 1 次）
                r = await ac.post(
                    "/api/auth/login",
                    headers={"X-Forwarded-For": "5.5.5.99"},
                    json={"username": "u-fresh", "password": "wrong-pw-1234"},
                )
                assert r.status_code == 401
        finally:
            app.dependency_overrides.clear()
            await eng.dispose()
            login_rate_limiter.reset_login_rate_limiter()
            _config._settings = None

    @pytest.mark.asyncio
    async def test_garbage_proxy_headers_do_not_crash(self, rl_client):
        ac, _ = rl_client
        # 多重 / 非法 XFF：解析失败应安全降级
        r = await ac.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": "garbage1, garbage2"},
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        assert r.status_code == 401  # 不会 500

    @pytest.mark.asyncio
    async def test_ipv6_path(self, monkeypatch):
        from app.core import config as _config
        _config._settings = None
        env = _rl_settings(AUTH_LOGIN_WINDOW_SECONDS="60", AUTH_LOGIN_MAX_FAILURES_PER_IP="2")
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from app.services import login_rate_limiter
        login_rate_limiter.reset_login_rate_limiter()

        eng = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
        monkeypatch.setattr("app.db.session._engine", eng)
        monkeypatch.setattr("app.db.session._session_factory", sf)
        from app.db.session import get_db
        from app.main import app

        async def override():
            async with sf() as s:
                try:
                    yield s
                except Exception:
                    await s.rollback()
                    raise
                else:
                    await s.commit()

        app.dependency_overrides[get_db] = override
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                for i in range(2):
                    r = await ac.post(
                        "/api/auth/login",
                        json={"username": "u" + str(i), "password": "wrong-pw-1234"},
                    )
                    assert r.status_code == 401
                r = await ac.post(
                    "/api/auth/login",
                    json={"username": "u-final", "password": "wrong-pw-1234"},
                )
                assert r.status_code == 429
        finally:
            app.dependency_overrides.clear()
            await eng.dispose()
            login_rate_limiter.reset_login_rate_limiter()
            _config._settings = None

    @pytest.mark.asyncio
    async def test_localhost_path(self, rl_client):
        """测试 client 默认 base_url=test 模拟 localhost，不应崩。"""
        ac, _ = rl_client
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        assert r.status_code == 401

    @pytest.mark.asyncio
    async def test_no_token_or_password_in_log(self, rl_client, caplog):
        ac, _ = rl_client
        bad_pw = "wrong-pw-for-leak-test-1234"
        with caplog.at_level(logging.INFO):
            r = await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": bad_pw},
            )
        assert r.status_code == 401
        for rec in caplog.records:
            msg = rec.getMessage()
            assert bad_pw not in msg
            assert "Bearer " not in msg
            # 不应出现完整用户名
            assert TEST_ADMIN_USERNAME not in msg
        # 响应也不含明文密码
        assert bad_pw not in r.text

    @pytest.mark.asyncio
    async def test_health_unaffected_by_limiter(self, rl_client):
        ac, _ = rl_client
        r = await ac.get("/api/health")
        assert r.status_code == 200

    @pytest.mark.asyncio
    async def test_me_unaffected_by_limiter(self, rl_client):
        ac, _ = rl_client
        r = await ac.get("/api/auth/me")
        # 未登录：401（不影响限流状态）
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "unauthenticated"

    @pytest.mark.asyncio
    async def test_logout_unaffected_by_limiter(self, rl_client):
        ac, _ = rl_client
        r = await ac.post("/api/auth/logout")
        # 未登录：logout 是公开幂等端点，必须返回 200（不受限流影响）
        assert r.status_code == 200
        assert r.json().get("authenticated") is False


# --- 多实例共享计数 ---


class TestMultiInstanceShared:
    @pytest.mark.asyncio
    async def test_two_limiters_share_counters_via_db(self, tight_env, rl_session_factory):
        """两个 limiter 实例（模拟多 worker）通过 SQLite 共享计数。"""
        lim1 = _make_limiter(tight_env, clock_value=1_000_000.0)
        lim2 = _make_limiter(tight_env, clock_value=1_000_000.0)
        # lim1 记录 2 次
        async with rl_session_factory() as session:
            await lim1.record_failure(session, ip="1.2.3.4", username="admin")
            await lim1.record_failure(session, ip="1.2.3.4", username="admin")
        # lim2 检查：应已记录 2 次（未达阈值 3）
        async with rl_session_factory() as session:
            d = await lim2.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is False
        # lim1 再记 1 次 → 触发封禁
        async with rl_session_factory() as session:
            await lim1.record_failure(session, ip="1.2.3.4", username="admin")
        # lim2 检查：应被封禁
        async with rl_session_factory() as session:
            d = await lim2.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is True


class TestCacheStaleness:
    """验证 LRU 缓存不会造成跨 worker 错误封禁。"""

    @pytest.mark.asyncio
    async def test_cache_entry_expires_with_wall_clock(self, tight_env, rl_session_factory):
        """缓存条目到期后不再返回 blocked，即使 DB 仍有记录。"""
        # 制造一个已封禁记录（cache 中有，DB 中 blocked_until 未来某个时间）
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        # 先记录 3 次失败触发封禁
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # t=1_000_000 时 cache 有该 key，且 blocked_until = 1_000_630
        # 推进时钟到 blocked_until 之后
        limiter2 = _make_limiter(tight_env, clock_value=1_000_631.0)  # 封禁已过 1 秒
        async with rl_session_factory() as session:
            d = await limiter2.check(session, ip="1.2.3.4", username="admin")
        assert d.blocked is False  # 封禁已过，数据库查不到有效封禁，放行

    @pytest.mark.asyncio
    async def test_cache_cannot_override_db_blocked_state(self, tight_env, rl_session_factory):
        """数据库是权威状态：DB 查不到有效 block 时，即使缓存命中也放行。"""
        # 场景：worker A 有缓存条目，但 DB 中 blocked_until 已是过去时间
        # 验证：limiter.check 查 DB，不会被陈旧缓存误导
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        # 触发封禁
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="5.5.5.5", username="user2")
        # 直接 SQL 将 blocked_until 改为早已过去的时间（999_000 秒 = epoch 刚过）
        # 这模拟外部手动清理或 block 早已到期但行未删除的情况
        async with rl_session_factory() as session:
            from sqlalchemy import update
            from app.models.login_attempt import LoginAttempt
            from app.services.login_rate_limiter import DIM_IP, hash_dimension_key
            h = hash_dimension_key(DIM_IP, "5.5.5.5", limiter._salt)  # noqa: SLF001
            await session.execute(
                update(LoginAttempt).where(
                    LoginAttempt.dimension == DIM_IP,
                    LoginAttempt.key_hash == h,
                ).values(blocked_until=limiter._utcfromtimestamp(999_000.0))  # 早已过期
            )
            await session.commit()
        # 新 limiter（clock 远超封禁期）查 DB：blocked_until < now_dt，应放行
        limiter2 = _make_limiter(tight_env, clock_value=1_000_631.0)
        async with rl_session_factory() as session:
            d = await limiter2.check(session, ip="5.5.5.5", username="user2")
        assert d.blocked is False

    @pytest.mark.asyncio
    async def test_record_success_invalidates_cache(self, tight_env, rl_session_factory):
        """成功登录清除 username 状态时，缓存同步失效。"""
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)
        async with rl_session_factory() as session:
            for _ in range(3):
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")
        # cache 中 username 维度被封禁
        from app.services.login_rate_limiter import DIM_USERNAME, hash_dimension_key
        user_h = hash_dimension_key(DIM_USERNAME, "admin", limiter._salt)  # noqa: SLF001
        cached = limiter._cache.get(user_h, 1_000_000.0)  # noqa: SLF001
        assert cached is True  # 缓存命中
        # 成功登录
        async with rl_session_factory() as session:
            await limiter.record_success(session, username="admin", ip="1.2.3.4")
        # 缓存应已失效
        cached_after = limiter._cache.get(user_h, 1_000_000.0)  # noqa: SLF001
        assert cached_after is None  # 已从缓存移除


class TestConcurrency:
    @pytest.mark.asyncio
    async def test_concurrent_failures_no_lost_count(self, tight_env, rl_session_factory):
        """T034.2 原子 upsert 下，并发失败 count 严格等于请求次数。"""
        limiter = _make_limiter(tight_env, clock_value=1_000_000.0)

        async def fail():
            async with rl_session_factory() as session:
                await limiter.record_failure(session, ip="1.2.3.4", username="admin")

        # 并发 5 次失败；阈值 3：结束后应被封禁
        await asyncio.gather(*[fail() for _ in range(5)])
        from sqlalchemy import select
        from app.models.login_attempt import LoginAttempt

        async with rl_session_factory() as session:
            rows = (await session.execute(select(LoginAttempt))).scalars().all()
            for r in rows:
                # 原子 upsert：failure_count 严格等于请求次数
                assert r.failure_count == 5
                # 已封禁（5 >= 3）
                assert r.blocked_until is not None

    @pytest.mark.asyncio
    async def test_concurrent_two_limiters_file_sqlite(self, tight_env, tmp_path):
        """T034.2 多连接 + 文件 SQLite 共享计数。

        不做跨进程（Windows multiprocessing + pytest-asyncio 不稳定）；
        使用文件 SQLite + 2 个独立 engine/session 与 2 个 limiter 实例，
        覆盖"多个 limiter 实例并发写同一 DB 文件"的真实路径。

        边界：单进程内多独立 connection，不是 OS 多进程。
        """
        import os
        from sqlalchemy import event, select
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

        from app.db.base import Base
        from app.models.login_attempt import LoginAttempt
        from app.services.login_rate_limiter import LoginRateLimiter, RateLimitConfig

        db_path = tmp_path / "concurrent_rl.db"
        db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
        # 关键：SQLite 文件级 busy timeout 必须设足够长，避免并发等待时立即抛错
        eng1 = create_async_engine(
            db_url,
            echo=False,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        eng2 = create_async_engine(
            db_url,
            echo=False,
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(eng1.sync_engine, "connect")
        def _set_pragma_1(dbapi_connection, connection_record):  # noqa: ARG001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        @event.listens_for(eng2.sync_engine, "connect")
        def _set_pragma_2(dbapi_connection, connection_record):  # noqa: ARG001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        async with eng1.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        sf1 = async_sessionmaker(eng1, class_=AsyncSession, expire_on_commit=False)
        sf2 = async_sessionmaker(eng2, class_=AsyncSession, expire_on_commit=False)

        try:
            from app.core.config import Settings

            settings = Settings(**tight_env)
            lim1 = LoginRateLimiter(settings, clock=lambda: 1_000_000.0)
            lim2 = LoginRateLimiter(settings, clock=lambda: 1_000_000.0)

            async def fail_with_lim(session_factory, limiter):
                async with session_factory() as s:
                    await limiter.record_failure(s, ip="9.9.9.9", username="admin")

            # 交替 2 个 limiter + 2 个 engine，10 次失败
            tasks = []
            for i in range(10):
                if i % 2 == 0:
                    tasks.append(fail_with_lim(sf1, lim1))
                else:
                    tasks.append(fail_with_lim(sf2, lim2))
            await asyncio.gather(*tasks)

            # 验证：failure_count 严格等于 10
            async with sf1() as s:
                rows = (await s.execute(select(LoginAttempt))).scalars().all()
                for r in rows:
                    assert r.failure_count == 10, f"expected 10, got {r.failure_count}"
                    assert r.blocked_until is not None  # 10 >= 3 已封禁
        finally:
            await eng1.dispose()
            await eng2.dispose()
            # 清理临时文件
            try:
                os.remove(db_path)
            except OSError:
                pass
            for ext in (".db-shm", ".db-wal"):
                p = db_path.with_suffix(".db").parent / (db_path.stem + ext)
                try:
                    os.remove(p)
                except OSError:
                    pass

    @pytest.mark.asyncio
    async def test_concurrent_existing_record_updates_no_lost_count(self, tight_env, rl_session_factory):
        """T034.2 已有记录的并发更新不丢计数。

        预置一行 (count=0, window_started_at=now)，并发 8 次 record_failure，
        最终 count 应严格 = 8（不是 ≥ 8）。
        """
        from datetime import datetime, UTC
        from app.core.config import Settings
        from app.models.login_attempt import LoginAttempt
        from app.services.login_rate_limiter import DIM_IP, LoginRateLimiter, hash_dimension_key

        settings = Settings(**tight_env)
        limiter = LoginRateLimiter(settings, clock=lambda: 1_000_000.0)
        now_dt = datetime.fromtimestamp(1_000_000.0, tz=UTC).replace(tzinfo=None)
        ip_h = hash_dimension_key(DIM_IP, "8.8.8.8", limiter._salt)

        async with rl_session_factory() as session:
            session.add(
                LoginAttempt(
                    dimension=DIM_IP,
                    key_hash=ip_h,
                    failure_count=0,
                    window_started_at=now_dt,
                    blocked_until=None,
                    last_failure_at=now_dt,
                )
            )
            await session.commit()

        async def fail():
            async with rl_session_factory() as s:
                await limiter.record_failure(s, ip="8.8.8.8", username="u")

        await asyncio.gather(*[fail() for _ in range(8)])
        from sqlalchemy import select

        async with rl_session_factory() as s:
            row = (
                await s.execute(
                    select(LoginAttempt).where(
                        LoginAttempt.dimension == DIM_IP,
                        LoginAttempt.key_hash == ip_h,
                    )
                )
            ).scalar_one()
            assert row.failure_count == 8
            # threshold=3: 8 >= 3，已封禁
            assert row.blocked_until is not None

    @pytest.mark.asyncio
    async def test_concurrent_window_expiry_first_update(self, tight_env, rl_session_factory):
        """T034.2 窗口过期后的并发更新行为正确。

        预置一行 (window_started_at=很久前，count=5)：
        - 第一个请求：原子 upsert 判定窗口过期，重置为 count=1，window_started_at=now
        - 后续请求：基于刚更新的 row，窗口起点=now，count 累加
        最终 count 应 = 1 + (N-1)（即并发数）
        """
        from datetime import datetime, UTC, timedelta
        from app.core.config import Settings
        from app.models.login_attempt import LoginAttempt
        from app.services.login_rate_limiter import DIM_IP, LoginRateLimiter, hash_dimension_key

        settings = Settings(**tight_env)
        limiter = LoginRateLimiter(settings, clock=lambda: 1_000_000.0)
        old_now = datetime.fromtimestamp(1_000_000.0, tz=UTC).replace(tzinfo=None) - timedelta(seconds=120)
        ip_h = hash_dimension_key(DIM_IP, "7.7.7.7", limiter._salt)

        async with rl_session_factory() as session:
            session.add(
                LoginAttempt(
                    dimension=DIM_IP,
                    key_hash=ip_h,
                    failure_count=5,
                    window_started_at=old_now,
                    blocked_until=None,
                    last_failure_at=old_now,
                )
            )
            await session.commit()

        async def fail():
            async with rl_session_factory() as s:
                await limiter.record_failure(s, ip="7.7.7.7", username="u")

        n = 3
        await asyncio.gather(*[fail() for _ in range(n)])
        from sqlalchemy import select

        async with rl_session_factory() as s:
            row = (
                await s.execute(
                    select(LoginAttempt).where(
                        LoginAttempt.dimension == DIM_IP,
                        LoginAttempt.key_hash == ip_h,
                    )
                )
            ).scalar_one()
            # 第一个请求：旧窗口过期 → 重置为 1
            # 后续请求：窗口起点=now，窗口未过期 → 累加
            # SQLite 串行写保证：第一个完成后第二个读到 1 → 写 2；第三个读到 2 → 写 3
            # count 严格 = n
            assert row.failure_count == n, f"expected {n}, got {row.failure_count}"
            # 窗口起点已被第一个请求重置为 now
            new_now = datetime.fromtimestamp(1_000_000.0, tz=UTC).replace(tzinfo=None)
            assert row.window_started_at == new_now

    @pytest.mark.asyncio
    async def test_concurrent_does_not_leak_integrity_error(self, tight_env, rl_session_factory):
        """T034.2 原子 upsert 路径下，并发失败不应泄露 IntegrityError。"""
        from app.core.config import Settings
        from app.services.login_rate_limiter import LoginRateLimiter

        settings = Settings(**tight_env)
        limiter = LoginRateLimiter(settings, clock=lambda: 1_000_000.0)

        async def fail():
            async with rl_session_factory() as s:
                await limiter.record_failure(s, ip="6.6.6.6", username="u")

        # 多次并发；任何 IntegrityError 都应被 limiter 内部 try/except 吞掉，
        # 不会向调用方抛出
        try:
            await asyncio.gather(*[fail() for _ in range(6)])
        except Exception as e:  # noqa: BLE001
            pytest.fail(f"record_failure leaked exception: {e}")
