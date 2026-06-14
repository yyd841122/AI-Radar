"""AI Hot Radar - 登录限流运行时端到端验收

将原一次性脚本 `scripts/runtime_acceptance_login_rate_limit.py` 的 6 步
验收流程迁入 pytest。覆盖：

  1. 阈值前失败：连续 N 次错误密码 -> 401
  2. 达阈值：再次错误密码 -> 429 + Retry-After
  3. 封禁期间正确密码：仍 429（bcrypt 短路）
  4. 其它接口不受影响：/api/health、/api/auth/me、/api/auth/logout
  5. 恢复后登录：清空限流表 -> 正确密码 -> 200 + Set-Cookie
  6. logout 契约：未登录 logout 200、清除 Cookie、后续 me 401

验收配置使用 `acceptance_env`（阈值=2、短窗口）；与 unit test 用的
`tight_env`（阈值=3）隔离。**不**修改 .env / .env.example，使用
monkeypatch 注入环境变量。
"""

from __future__ import annotations

import bcrypt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core import config as _config
from app.core.auth import hash_password
from app.db.base import Base
from app.models.login_attempt import LoginAttempt
from app.services import login_rate_limiter
from tests._auth import TEST_ADMIN_PASSWORD, TEST_ADMIN_USERNAME, make_test_env_overrides

# bcrypt 探针：每次 checkpw 调用 +1，用于断言"封禁中正确密码不走 bcrypt"
_BCRYPT_PROBE: dict[str, int] = {"count": 0}
_orig_checkpw = bcrypt.checkpw


def _wrapped_checkpw(password_bytes, hashed_bytes):
    _BCRYPT_PROBE["count"] += 1
    return _orig_checkpw(password_bytes, hashed_bytes)


def _reset_bcrypt_probe() -> None:
    _BCRYPT_PROBE["count"] = 0


# 验收专用低阈值 + 短窗口（threshold=2 便于单次会话触发）
def _acceptance_env() -> dict[str, str]:
    base = make_test_env_overrides()
    base.update(
        {
            "AUTH_LOGIN_RATE_LIMIT_ENABLED": "true",
            "AUTH_LOGIN_MAX_FAILURES_PER_IP": "2",
            "AUTH_LOGIN_MAX_FAILURES_PER_USERNAME": "2",
            "AUTH_LOGIN_WINDOW_SECONDS": "60",
            "AUTH_LOGIN_BLOCK_SECONDS": "30",
            "AUTH_LOGIN_RESET_USERNAME_ON_SUCCESS": "true",
            "AUTH_LOGIN_CACHE_SIZE": "64",
            "AUTH_TRUSTED_PROXY_IPS": "",
        }
    )
    return base


@pytest_asyncio.fixture
async def acceptance_client(monkeypatch):
    """低阈值运行时验收客户端。

    注入 monkeypatch 后的环境变量，构造内存 SQLite ASGI 客户端；
    装/卸 bcrypt 探针。
    """
    _config._settings = None
    for key, value in _acceptance_env().items():
        monkeypatch.setenv(key, value)
    # bcrypt 哈希也注入；避免与 tests/_auth 的固定哈希不一致
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(TEST_ADMIN_PASSWORD))

    login_rate_limiter.reset_login_rate_limiter()

    eng = create_async_engine("sqlite+aiosqlite://", echo=False)

    @event.listens_for(eng.sync_engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):  # noqa: ARG001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    sf = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("app.db.session._engine", eng)
    monkeypatch.setattr("app.db.session._session_factory", sf)

    from app.db.session import get_db
    from app.main import app

    async def override_get_db():
        async with sf() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    app.dependency_overrides[get_db] = override_get_db

    # 装 bcrypt 探针
    bcrypt.checkpw = _wrapped_checkpw  # type: ignore[assignment]

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://runtime-acceptance.local") as ac:
            yield ac, sf
    finally:
        bcrypt.checkpw = _orig_checkpw  # type: ignore[assignment]
        app.dependency_overrides.clear()
        await eng.dispose()
        login_rate_limiter.reset_login_rate_limiter()
        _config._settings = None


class TestLoginRateLimitRuntimeAcceptance:
    """T034.2 端到端运行时验收（替代一次性脚本）。"""

    @pytest.mark.asyncio
    async def test_step1_threshold_before(self, acceptance_client):
        """Step 1: 阈值前连续 N 次错误密码 -> 401，code=invalid_credentials。"""
        ac, _ = acceptance_client
        threshold = 2  # 与 _acceptance_env 同步
        for i in range(threshold):
            r = await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
            )
            assert r.status_code == 401, f"attempt {i + 1}: expected 401, got {r.status_code}"
            assert r.json()["detail"]["code"] == "invalid_credentials"

    @pytest.mark.asyncio
    async def test_step2_reach_threshold(self, acceptance_client):
        """Step 2: 第 (N+1) 次错误密码 -> 429 + Retry-After；响应体不含敏感信息。"""
        ac, _ = acceptance_client
        # 触发阈值（前面 2 次 401 已由 step1 fixture-state 隔离；
        # 本测试独立运行，从空状态开始）
        for _ in range(2):
            r = await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
            )
            assert r.status_code == 401
        # 第三次：429
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        assert r.status_code == 429
        retry_after = r.headers.get("retry-after")
        assert retry_after is not None
        retry_int = int(retry_after)
        assert 1 <= retry_int <= 60
        # 响应体不含 IP 维度、username 维度、计数或管理员用户名
        body = r.text
        sensitive_markers = [
            "failure_count",
            "key_hash",
            TEST_ADMIN_USERNAME,
            "wrong-pw",
        ]
        leaked = [m for m in sensitive_markers if m in body]
        assert not leaked, f"response body leaked sensitive markers: {leaked}"

    @pytest.mark.asyncio
    async def test_step3_blocked_correct_password(self, acceptance_client):
        """Step 3: 封禁期使用正确密码 -> 仍 429，且 bcrypt 短路（未调用 verify_password）。"""
        ac, _ = acceptance_client
        for _ in range(2):
            await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
            )
        # 触发 429
        await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )
        # 重置探针：仅观察本次请求中的 bcrypt 调用
        _reset_bcrypt_probe()
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert r.status_code == 429
        assert _BCRYPT_PROBE["count"] == 0, (
            f"bcrypt was called {_BCRYPT_PROBE['count']} times during block"
        )

    @pytest.mark.asyncio
    async def test_step4_other_endpoints(self, acceptance_client):
        """Step 4: /api/health、/api/auth/me、/api/auth/logout 不受登录限流影响。"""
        ac, _ = acceptance_client
        # 触发限流
        for _ in range(2):
            await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
            )
        await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )

        # /api/health：始终 200
        r = await ac.get("/api/health")
        assert r.status_code == 200

        # /api/auth/me：未登录 401
        r = await ac.get("/api/auth/me")
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "unauthenticated"

        # /api/auth/logout：公开幂等，200
        r = await ac.post("/api/auth/logout")
        assert r.status_code == 200
        assert r.json().get("authenticated") is False
        # Set-Cookie 仍下发（用于清除可能存在的 cookie）
        set_cookies = "\n".join(r.headers.get_list("set-cookie")).lower()
        assert "ai_radar_session" in set_cookies

    @pytest.mark.asyncio
    async def test_step5_reset_and_login(self, acceptance_client):
        """Step 5: 清理限流状态 -> 正确密码登录 -> 200 + Set-Cookie；响应体不含 JWT。"""
        ac, sf = acceptance_client
        # 触发限流
        for _ in range(2):
            await ac.post(
                "/api/auth/login",
                json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
            )
        await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": "wrong-pw-1234"},
        )

        # 清空限流表（隔离测试环境）
        async with sf() as s:
            await s.execute(delete(LoginAttempt))
            await s.commit()
        login_rate_limiter.reset_login_rate_limiter()

        # 正确密码登录
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert r.status_code == 200
        body = r.json()
        assert body.get("authenticated") is True
        assert body.get("username") == TEST_ADMIN_USERNAME
        # 响应体不含 JWT
        assert "eyJ" not in r.text, "JWT leaked in response body"
        # Set-Cookie 已下发
        set_cookies = "\n".join(r.headers.get_list("set-cookie")).lower()
        assert "ai_radar_session" in set_cookies
        assert "httponly" in set_cookies

        # 后续 /api/auth/me
        r2 = await ac.get("/api/auth/me")
        assert r2.status_code == 200
        assert r2.json()["username"] == TEST_ADMIN_USERNAME

    @pytest.mark.asyncio
    async def test_step6_logout_clears_cookie_and_protected_returns_401(self, acceptance_client):
        """Step 6: logout 公开、幂等；返回 200 + 清除 Cookie；后续 me 401。"""
        ac, _ = acceptance_client
        # 正常登录
        r = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert r.status_code == 200
        # logout
        r2 = await ac.post("/api/auth/logout")
        assert r2.status_code == 200
        assert r2.json().get("authenticated") is False
        set_cookies = "\n".join(r2.headers.get_list("set-cookie")).lower()
        assert "ai_radar_session" in set_cookies
        assert ("max-age=0" in set_cookies) or ("expires=" in set_cookies)

        # 连续两次 logout 都 200（幂等）
        r3 = await ac.post("/api/auth/logout")
        assert r3.status_code == 200

        # 未登录：/api/auth/me 返回 401
        r4 = await ac.get("/api/auth/me")
        assert r4.status_code == 401
        assert r4.json()["detail"]["code"] == "unauthenticated"
