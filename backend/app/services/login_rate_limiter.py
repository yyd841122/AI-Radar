"""AI Hot Radar - 登录端点速率限制器

提供：
- 按 IP 与按 username（哈希后）两个维度的失败计数与封禁状态；
- SQLite 持久化（多 worker / 多进程共享）；
- 进程内 LRU 缓存以避免高频 SQLite 查询（仅缓存"已封禁"判定）；
- 可注入时钟，便于测试时冻结时间。

关键设计：
- 原始 IP 与 username 绝不入库；统一 SHA-256 + 服务端 salt 后写入。
- 限流触发时调用方应短路 bcrypt 校验，避免在高并发撞库下消耗 CPU。
- 数据库错误视为"放行"（fail-open），并记录告警日志，
  避免因限流子系统异常导致合法用户被错误阻断。
- 所有时间以 naive UTC 存储（SQLite CURRENT_TIMESTAMP 为 naive UTC）。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.login_attempt import LoginAttempt

logger = logging.getLogger(__name__)


# --- 维度常量 ---


DIM_IP = "ip"
DIM_USERNAME = "username"
_VALID_DIMENSIONS = (DIM_IP, DIM_USERNAME)


# --- 结果数据类 ---


@dataclass(frozen=True)
class RateLimitDecision:
    """一次 check 的结果。"""

    blocked: bool
    retry_after_seconds: int  # 被阻断时建议的 Retry-After（向上取整到 1 秒）


@dataclass(frozen=True)
class RateLimitConfig:
    """限流配置快照（不可变，便于测试时替换）。"""

    enabled: bool
    window_seconds: int
    max_failures_per_ip: int
    max_failures_per_username: int
    block_seconds: int
    reset_username_on_success: bool
    cache_size: int

    @classmethod
    def from_settings(cls, s: Settings) -> RateLimitConfig:
        return cls(
            enabled=s.AUTH_LOGIN_RATE_LIMIT_ENABLED,
            window_seconds=max(1, int(s.AUTH_LOGIN_WINDOW_SECONDS)),
            max_failures_per_ip=max(1, int(s.AUTH_LOGIN_MAX_FAILURES_PER_IP)),
            max_failures_per_username=max(1, int(s.AUTH_LOGIN_MAX_FAILURES_PER_USERNAME)),
            block_seconds=max(1, int(s.AUTH_LOGIN_BLOCK_SECONDS)),
            reset_username_on_success=bool(s.AUTH_LOGIN_RESET_USERNAME_ON_SUCCESS),
            cache_size=max(0, int(s.AUTH_LOGIN_CACHE_SIZE)),
        )


# --- 客户端 IP 解析 ---


def _normalize_ipv4(ip: str) -> str:
    """IPv4 字符串原样返回（去除空白）。"""
    return ip.strip()


def _normalize_ipv6(ip: str) -> str:
    """IPv6 字符串统一为小写并去除空白。"""
    return ip.strip().lower()


def normalize_client_ip(ip: str | None) -> str:
    """标准化客户端 IP；非法/空值返回空字符串。"""
    if not ip:
        return ""
    candidate = ip.strip()
    if not candidate:
        return ""
    if "," in candidate or " " in candidate or "\t" in candidate:
        return ""
    if ":" in candidate:
        return _normalize_ipv6(candidate)
    if all(part.isdigit() and 0 <= int(part) <= 255 for part in candidate.split(".") if part != ""):
        if candidate.count(".") == 3:
            return candidate
    return ""


def is_trusted_proxy(remote_addr: str | None, trusted_proxies: list[str]) -> bool:
    """判断直接连接 IP 是否在可信代理白名单内。"""
    norm = normalize_client_ip(remote_addr)
    if not norm:
        return False
    return norm in trusted_proxies


def extract_client_ip(
    remote_addr: str | None,
    x_forwarded_for: str | None,
    x_real_ip: str | None,
    trusted_proxies: list[str],
) -> str:
    """根据可信代理规则提取客户端 IP。"""
    if not is_trusted_proxy(remote_addr, trusted_proxies):
        return normalize_client_ip(remote_addr)
    if x_forwarded_for:
        for part in x_forwarded_for.split(","):
            candidate = normalize_client_ip(part)
            if candidate:
                return candidate
    if x_real_ip:
        candidate = normalize_client_ip(x_real_ip)
        if candidate:
            return candidate
    return normalize_client_ip(remote_addr)


def parse_trusted_proxies(raw: str) -> list[str]:
    """解析 AUTH_TRUSTED_PROXY_IPS 字符串。"""
    if not raw:
        return []
    return [normalize_client_ip(p) for p in raw.split(",") if normalize_client_ip(p)]


# --- 哈希键 ---


def hash_dimension_key(dimension: str, raw_value: str, salt: str) -> str:
    """对 IP / username 做不可逆哈希。"""
    if dimension not in _VALID_DIMENSIONS:
        raise ValueError(f"invalid dimension: {dimension}")
    payload = f"{dimension}:{raw_value}".encode()
    h = hashlib.sha256()
    h.update(salt.encode())
    h.update(b"|")
    h.update(payload)
    return h.hexdigest()


def normalize_username(username: str) -> str:
    """标准化用户名：小写 + strip；非空。"""
    return (username or "").strip().lower()


# --- LRU 缓存（仅缓存"已封禁"判定） ---


class _BlockedCache:
    """进程内 LRU 缓存 key -> blocked_until_unix。"""

    def __init__(self, capacity: int) -> None:
        self._capacity = max(0, capacity)
        self._data: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str, now_ts: float) -> bool | None:
        """True = 仍被封禁；False = 已过期；None = 未命中。"""
        if self._capacity == 0:
            return None
        with self._lock:
            v = self._data.get(key)
            if v is None:
                return None
            if v <= now_ts:
                self._data.pop(key, None)
                return False
            self._data.move_to_end(key)
            return True

    def set(self, key: str, blocked_until_ts: float) -> None:
        if self._capacity == 0:
            return
        with self._lock:
            self._data[key] = blocked_until_ts
            self._data.move_to_end(key)
            while len(self._data) > self._capacity:
                self._data.popitem(last=False)

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


# --- 限流器 ---


class LoginRateLimiter:
    """登录端点速率限制器。"""

    def __init__(self, settings: Settings, *, clock=time.time) -> None:
        self._settings = settings
        self._config = RateLimitConfig.from_settings(settings)
        self._clock = clock
        self._salt = self._resolve_salt(settings)
        self._trusted_proxies = parse_trusted_proxies(settings.AUTH_TRUSTED_PROXY_IPS)
        self._cache = _BlockedCache(self._config.cache_size)
        self._cleanup_counter = 0
        self._cleanup_lock = threading.Lock()

    @property
    def config(self) -> RateLimitConfig:
        return self._config

    def trusted_proxies(self) -> list[str]:
        return list(self._trusted_proxies)

    def extract_client_ip(
        self,
        remote_addr: str | None,
        x_forwarded_for: str | None = None,
        x_real_ip: str | None = None,
    ) -> str:
        return extract_client_ip(remote_addr, x_forwarded_for, x_real_ip, self._trusted_proxies)

    async def check(
        self,
        session: AsyncSession,
        *,
        ip: str,
        username: str,
    ) -> RateLimitDecision:
        """检查 IP 与 username 是否在封禁中。任一维度被封禁即整体阻断。"""
        if not self._config.enabled:
            return RateLimitDecision(blocked=False, retry_after_seconds=0)

        now_ts = self._clock()
        now_dt = self._utcnow()

        ip_norm = normalize_client_ip(ip)
        user_norm = normalize_username(username)

        keys: list[tuple[str, str, str]] = []
        if ip_norm:
            keys.append((DIM_IP, ip_norm, hash_dimension_key(DIM_IP, ip_norm, self._salt)))
        if user_norm:
            keys.append((DIM_USERNAME, user_norm, hash_dimension_key(DIM_USERNAME, user_norm, self._salt)))

        # LRU 快速路径
        for _dim, _raw, hashed in keys:
            cached = self._cache.get(hashed, now_ts)
            if cached is True:
                retry_after = max(1, int(self._cache_peek_retry_after(hashed, now_ts)))
                return RateLimitDecision(blocked=True, retry_after_seconds=retry_after)

        try:
            for dimension, _raw, hashed in keys:
                decision = await self._check_one(session, dimension, hashed, now_dt, now_ts)
                if decision.blocked:
                    return decision
        except SQLAlchemyError as e:
            logger.warning("Login rate limiter DB error, fail-open: %s", e)
            return RateLimitDecision(blocked=False, retry_after_seconds=0)

        return RateLimitDecision(blocked=False, retry_after_seconds=0)

    async def record_failure(
        self,
        session: AsyncSession,
        *,
        ip: str,
        username: str,
    ) -> None:
        """记录一次登录失败，可能触发新的封禁。"""
        if not self._config.enabled:
            return

        now_dt = self._utcnow()
        now_ts = self._clock()

        ip_norm = normalize_client_ip(ip)
        user_norm = normalize_username(username)

        updates: list[tuple[str, str]] = []
        if ip_norm:
            updates.append((DIM_IP, hash_dimension_key(DIM_IP, ip_norm, self._salt)))
        if user_norm:
            updates.append((DIM_USERNAME, hash_dimension_key(DIM_USERNAME, user_norm, self._salt)))

        try:
            for dimension, hashed in updates:
                await self._record_failure_one(session, dimension, hashed, now_dt, now_ts)
        except SQLAlchemyError as e:
            await self._safe_rollback(session)
            logger.warning("Login rate limiter record_failure DB error: %s", e)
            return

        self._maybe_cleanup_expired(session)

    async def record_success(
        self,
        session: AsyncSession,
        *,
        username: str,
        ip: str | None = None,
    ) -> None:
        """记录一次登录成功：清除该用户名的失败计数（不清 IP）。"""
        if not self._config.enabled:
            return

        user_norm = normalize_username(username)
        if not user_norm:
            return

        hashed_user = hash_dimension_key(DIM_USERNAME, user_norm, self._salt)
        try:
            if self._config.reset_username_on_success:
                stmt = select(LoginAttempt).where(
                    LoginAttempt.dimension == DIM_USERNAME,
                    LoginAttempt.key_hash == hashed_user,
                )
                row = (await session.execute(stmt)).scalar_one_or_none()
                if row is not None:
                    await session.delete(row)
                    await session.commit()
                self._cache.invalidate(hashed_user)
        except SQLAlchemyError as e:
            await self._safe_rollback(session)
            logger.warning("Login rate limiter record_success DB error: %s", e)

    # --- 内部：单维度检查 ---

    async def _check_one(
        self,
        session: AsyncSession,
        dimension: str,
        hashed: str,
        now_dt: datetime,
        now_ts: float,
    ) -> RateLimitDecision:
        threshold = (
            self._config.max_failures_per_ip
            if dimension == DIM_IP
            else self._config.max_failures_per_username
        )
        stmt = select(LoginAttempt).where(
            LoginAttempt.dimension == dimension,
            LoginAttempt.key_hash == hashed,
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return RateLimitDecision(blocked=False, retry_after_seconds=0)

        # 封禁判定
        if row.blocked_until is not None and row.blocked_until > now_dt:
            retry_after = max(1, int((row.blocked_until - now_dt).total_seconds()))
            self._cache.set(hashed, row.blocked_until.timestamp())
            return RateLimitDecision(blocked=True, retry_after_seconds=retry_after)

        # 封禁已过期但行未清理：放行
        if row.blocked_until is not None and row.blocked_until <= now_dt:
            return RateLimitDecision(blocked=False, retry_after_seconds=0)

        # 窗口已过期：放行
        window_end = row.window_started_at + timedelta(seconds=self._config.window_seconds)
        if window_end <= now_dt:
            return RateLimitDecision(blocked=False, retry_after_seconds=0)

        # 未封禁、未过期：检查当前窗口内失败数
        if row.failure_count >= threshold:
            return RateLimitDecision(blocked=False, retry_after_seconds=0)
        return RateLimitDecision(blocked=False, retry_after_seconds=0)

    async def _record_failure_one(
        self,
        session: AsyncSession,
        dimension: str,
        hashed: str,
        now_dt: datetime,
        now_ts: float,
    ) -> None:
        """单维度失败记录：单条 SQLite INSERT ... ON CONFLICT DO UPDATE 原子操作。

        数据库表达式完成：
        - failure_count：窗口外重置为 1；窗口内原值 + 1
        - window_started_at：窗口外更新为 now_dt；窗口内保留
        - last_failure_at：每次更新为 now_dt
        - blocked_until：若新 count >= threshold，设为 now + block_seconds
                        否则保留已有（未到期）封禁；过期则清空

        不做"先 SELECT / Python 累加 / 再 UPDATE"的多步操作；
        整条语句在 SQLite 串行写保护下是原子的。
        """
        threshold = (
            self._config.max_failures_per_ip
            if dimension == DIM_IP
            else self._config.max_failures_per_username
        )
        window_seconds = self._config.window_seconds
        block_seconds = self._config.block_seconds

        # 窗口过期判定边界 = now_dt - window_seconds（naive UTC 与 DB 中存的格式一致）
        window_expired_at = now_dt - timedelta(seconds=window_seconds)
        # 封禁到期时间 = now_dt + block_seconds
        new_blocked_until = now_dt + timedelta(seconds=block_seconds)

        # SQLite dialect 单语句 upsert：所有运算在 DB 表达式内完成
        stmt = sqlite_insert(LoginAttempt).values(
            dimension=dimension,
            key_hash=hashed,
            failure_count=1,
            window_started_at=now_dt,
            blocked_until=None,
            last_failure_at=now_dt,
        )
        # excluded 是 INSERT 试图写入的虚拟行（失败时含 1）
        # login_attempts 是已存在的行
        # 用 case 表达式：
        # - 窗口已过期：new failure_count = 1（即 INSERT VALUES 的 1）
        # - 窗口内：new failure_count = login_attempts.failure_count + 1
        new_failure_count = case(
            (LoginAttempt.window_started_at <= window_expired_at, 1),
            else_=LoginAttempt.failure_count + 1,
        )
        new_window_started_at = case(
            (LoginAttempt.window_started_at <= window_expired_at, now_dt),
            else_=LoginAttempt.window_started_at,
        )
        # blocked_until 决策：
        # - 新 count >= threshold：设新 blocked_until
        # - 旧 blocked_until 未到期：保留
        # - 旧 blocked_until 已到期：清空
        new_blocked_until_expr = case(
            (new_failure_count >= threshold, new_blocked_until),
            # 保留未到期的旧封禁（now_dt < 旧 blocked_until）
            (LoginAttempt.blocked_until > now_dt, LoginAttempt.blocked_until),
            else_=None,
        )

        stmt = stmt.on_conflict_do_update(
            index_elements=["dimension", "key_hash"],
            set_={
                "failure_count": new_failure_count,
                "window_started_at": new_window_started_at,
                "last_failure_at": now_dt,
                "blocked_until": new_blocked_until_expr,
            },
        ).returning(
            LoginAttempt.failure_count,
            LoginAttempt.blocked_until,
        )
        result = await session.execute(stmt)
        await session.commit()
        # 同步 LRU：仅在"新触发封禁"时写入缓存；已有封禁时已被 check 写入过。
        row = result.first()
        if row is not None:
            new_count, new_block = row[0], row[1]
            if new_count >= threshold and new_block is not None and new_block > now_dt:
                # naive datetime.timestamp() 会按本地时区解释，强制按 UTC
                block_ts = new_block.replace(tzinfo=UTC).timestamp()
                self._cache.set(hashed, block_ts)

    # --- 内部：清理 ---

    def _maybe_cleanup_expired(self, session: AsyncSession) -> None:
        with self._cleanup_lock:
            self._cleanup_counter += 1
            if self._cleanup_counter < 100:
                return
            self._cleanup_counter = 0
        try:
            import asyncio
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._cleanup_expired(session))

    async def _cleanup_expired(self, session: AsyncSession) -> None:
        """清理超过 block_sec*2 仍未被访问的记录。"""
        try:
            now_dt = self._utcnow()
            cutoff = now_dt - timedelta(seconds=self._config.block_seconds * 2)
            stmt = select(LoginAttempt).where(LoginAttempt.last_failure_at < cutoff)
            rows = (await session.execute(stmt)).scalars().all()
            for r in rows:
                await session.delete(r)
            if rows:
                await session.commit()
        except SQLAlchemyError as e:
            await self._safe_rollback(session)
            logger.debug("Login rate limiter cleanup skipped: %s", e)
        except Exception as e:  # noqa: BLE001
            logger.debug("Login rate limiter cleanup unexpected error: %s", e)

    # --- 内部：时间（可注入时钟） ---

    def _utcnow(self) -> datetime:
        """返回 naive UTC datetime，基于可注入时钟（用于测试时间冻结）。"""
        return self._utcfromtimestamp(self._clock())

    def _utcfromtimestamp(self, ts: float) -> datetime:
        """将 Unix timestamp 转换为 naive UTC datetime（兼容 SQLite CURRENT_TIMESTAMP）。"""
        return datetime.fromtimestamp(ts, tz=UTC).replace(tzinfo=None)

    @staticmethod
    def _resolve_salt(settings: Settings) -> str:
        secret = (settings.AUTH_JWT_SECRET or "").strip()
        if secret:
            return f"login-rl:{secret}"
        env = (settings.APP_ENV or "development").lower()
        return f"login-rl:dev:{env}:{settings.APP_NAME}"

    async def _safe_rollback(self, session: AsyncSession) -> None:
        try:
            await session.rollback()
        except SQLAlchemyError:
            pass

    def _cache_peek_retry_after(self, hashed: str, now_ts: float) -> float:
        with self._cache._lock:  # noqa: SLF001
            v = self._cache._data.get(hashed)  # noqa: SLF001
            if v is None:
                return float(self._config.block_seconds)
            return max(1.0, v - now_ts)


# --- 模块级单例 ---


_limiter: LoginRateLimiter | None = None
_limiter_lock = threading.Lock()


def get_login_rate_limiter(settings: Settings | None = None) -> LoginRateLimiter:
    """获取进程内单例。测试可通过 reset_login_rate_limiter 重置。"""
    global _limiter
    if _limiter is None:
        with _limiter_lock:
            if _limiter is None:
                if settings is None:
                    from app.core.config import get_settings
                    settings = get_settings()
                _limiter = LoginRateLimiter(settings)
    return _limiter


def reset_login_rate_limiter() -> None:
    """重置单例（仅测试）。"""
    global _limiter
    with _limiter_lock:
        _limiter = None
