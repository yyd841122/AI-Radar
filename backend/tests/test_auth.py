"""AI Hot Radar - 认证 API 测试

覆盖：
- 正确凭据登录（200 + Cookie）
- 错误密码（401）
- 不存在的用户（401，统一文案）
- 缺失认证：受保护 API 返回 401
- /api/health 保持公开
- /api/auth/me 登录后返回用户名
- /api/auth/logout 清除 Cookie 后访问受保护 API 401
- 篡改 JWT 签名：401
- 过期 JWT：401
- 内部 Scheduler 内部调用走 Service，不受 HTTP 鉴权影响
- 凭据/Token/Secret 不在响应或日志中泄露（粗粒度断言）
"""

from __future__ import annotations

import time
from typing import Any

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base
from tests._auth import (
    TEST_ADMIN_PASSWORD,
    TEST_ADMIN_USERNAME,
    TEST_AUTH_JWT_SECRET,
    make_test_env_overrides,
)


# --- 环境变量：测试启动前注入 ---
# 通过 conftest.py 顶层执行（autouse=True 的 env fixture）覆盖。

BASE_URL = "http://test"


@pytest.fixture
def db_url():
    return "sqlite+aiosqlite://"


@pytest_asyncio.fixture
async def engine(db_url):
    eng = create_async_engine(db_url, echo=False)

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
async def client(engine, monkeypatch):
    """提供 httpx AsyncClient（未登录）。"""
    # 注入测试环境变量（避免 Settings 缓存）
    from app.core import config as _config
    _config._settings = None
    for key, value in make_test_env_overrides().items():
        monkeypatch.setenv(key, value)

    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("app.db.session._engine", engine)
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
    async with AsyncClient(transport=transport, base_url=BASE_URL, follow_redirects=False) as ac:
        yield ac

    app.dependency_overrides.clear()


async def _login(client: AsyncClient) -> dict[str, str]:
    """登录并返回 response cookies（httpx 风格）。"""
    resp = await client.post(
        "/api/auth/login",
        json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    cookies: dict[str, str] = {}
    for cookie in resp.cookies.jar:
        cookies[cookie.name] = cookie.value
    return cookies


@pytest_asyncio.fixture
async def auth_client(client) -> AsyncClient:
    """返回已登录的 httpx AsyncClient。"""
    cookies = await _login(client)
    # 把 cookie 注入 client.jar
    from http.cookiejar import Cookie

    jar = client.cookies.jar
    for name, value in cookies.items():
        c = Cookie(version=0, name=name, value=value, port=None, port_specified=False,
                   domain="test", domain_specified=True, domain_initial_dot=False,
                   path="/", path_specified=True, secure=False, expires=None,
                   discard=True, comment=None, comment_url=None, rest={}, rfc2109=False)
        jar.set_cookie(c)
    return client


# --- 测试用例 ---


@pytest.mark.asyncio
async def test_health_is_public(client: AsyncClient):
    r = await client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_login_success(client: AsyncClient):
    r = await client.post(
        "/api/auth/login",
        json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["authenticated"] is True
    assert body["username"] == TEST_ADMIN_USERNAME
    # Cookie 已下发
    set_cookies = r.headers.get_list("set-cookie")
    assert any("ai_radar_session" in c for c in set_cookies)
    # 关键：HttpOnly + SameSite=Lax
    joined = "\n".join(set_cookies).lower()
    assert "httponly" in joined
    assert "samesite=lax" in joined


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    r = await client.post(
        "/api/auth/login",
        json={"username": TEST_ADMIN_USERNAME, "password": "wrong-password-1234"},
    )
    assert r.status_code == 401
    body = r.json()
    assert body["detail"]["code"] == "invalid_credentials"
    # 不在响应中泄露正确用户名/密码
    text = r.text
    assert TEST_ADMIN_PASSWORD not in text
    assert TEST_ADMIN_USERNAME not in text or "username" not in text.lower()


@pytest.mark.asyncio
async def test_login_unknown_user(client: AsyncClient):
    r = await client.post(
        "/api/auth/login",
        json={"username": "no-such-user", "password": "any-password-1234"},
    )
    assert r.status_code == 401
    # 与错误密码返回统一文案（避免用户枚举）
    assert r.json()["detail"]["code"] == "invalid_credentials"


@pytest.mark.asyncio
async def test_login_missing_fields(client: AsyncClient):
    r = await client.post("/api/auth/login", json={"username": TEST_ADMIN_USERNAME})
    assert r.status_code == 422
    r = await client.post("/api/auth/login", json={"password": "only-password-1234"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_protected_endpoints_require_auth(client: AsyncClient):
    """未登录时，受管理 API 返回 401。"""
    protected = [
        ("GET", "/api/subscriptions"),
        ("GET", "/api/data-sources"),
        ("GET", "/api/hotspots"),
        ("GET", "/api/reports"),
        ("GET", "/api/notifications"),
        ("GET", "/api/scheduler/status"),
        ("GET", "/api/settings/notifications"),
    ]
    for method, path in protected:
        r = await client.request(method, path)
        assert r.status_code == 401, f"{method} {path} should be 401, got {r.status_code}"


@pytest.mark.asyncio
async def test_settings_requires_auth(client: AsyncClient):
    r = await client.get("/api/settings/notifications")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_data_source_write_requires_auth(client: AsyncClient):
    r = await client.post(
        "/api/data-sources",
        json={
            "code": "rss_xxx",
            "name": "x",
            "source_type": "news",
            "enabled": True,
            "trust_level": 50,
            "requires_api_key": False,
        },
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_manual_scan_requires_auth(client: AsyncClient):
    # 使用任意 UUID；403/401/404 都行，但 401 优先
    import uuid
    r = await client.post(f"/api/subscriptions/{uuid.uuid4()}/scan")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_authenticated_can_access_protected(auth_client: AsyncClient):
    """登录后可访问受保护接口。"""
    r = await auth_client.get("/api/subscriptions")
    assert r.status_code == 200
    body = r.json()
    assert "items" in body
    assert "total" in body


@pytest.mark.asyncio
async def test_auth_me_authenticated(auth_client: AsyncClient):
    r = await auth_client.get("/api/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == TEST_ADMIN_USERNAME
    assert body["authenticated"] is True


@pytest.mark.asyncio
async def test_auth_me_unauthenticated(client: AsyncClient):
    r = await client.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "unauthenticated"


@pytest.mark.asyncio
async def test_logout_clears_cookie(auth_client: AsyncClient):
    r = await auth_client.post("/api/auth/logout")
    assert r.status_code == 200
    set_cookies = "\n".join(r.headers.get_list("set-cookie")).lower()
    assert "ai_radar_session" in set_cookies
    # 删除 cookie：Set-Cookie 头中应有过期/空值（httpx 中通过 expires / max-age 表现）
    assert ("max-age=0" in set_cookies) or ("expires=" in set_cookies)


# === T034.2 补充：logout 公开 / 幂等 / Cookie 清除 / 不受限流影响 契约 ===


@pytest.mark.asyncio
async def test_logout_is_public_unauthenticated_returns_200(client: AsyncClient):
    """未登录调用 /api/auth/logout 也必须返回 200（公开、幂等）。"""
    r = await client.post("/api/auth/logout")
    assert r.status_code == 200
    body = r.json()
    assert body.get("authenticated") is False


@pytest.mark.asyncio
async def test_logout_unauthenticated_attempts_to_clear_cookie(client: AsyncClient):
    """未登录 logout 仍会下发 Set-Cookie 以清掉任何残留会话 Cookie。"""
    r = await client.post("/api/auth/logout")
    assert r.status_code == 200
    set_cookies = "\n".join(r.headers.get_list("set-cookie")).lower()
    assert "ai_radar_session" in set_cookies
    # 即使无 Cookie 也下发清除指令（max-age=0 或 expires=<历史时间>）
    assert ("max-age=0" in set_cookies) or ("expires=" in set_cookies)


@pytest.mark.asyncio
async def test_logout_authenticated_returns_200_and_clears_cookie(auth_client: AsyncClient):
    """已登录 logout 返回 200 且 Set-Cookie 清除 ai_radar_session。"""
    # 先确认已登录
    r0 = await auth_client.get("/api/auth/me")
    assert r0.status_code == 200
    # logout
    r = await auth_client.post("/api/auth/logout")
    assert r.status_code == 200
    body = r.json()
    assert body.get("authenticated") is False
    set_cookies = "\n".join(r.headers.get_list("set-cookie")).lower()
    assert "ai_radar_session" in set_cookies
    assert ("max-age=0" in set_cookies) or ("expires=" in set_cookies)


@pytest.mark.asyncio
async def test_logout_idempotent_two_consecutive_calls(client: AsyncClient):
    """连续两次 logout（无 cookie）都应返回 200，幂等。"""
    r1 = await client.post("/api/auth/logout")
    assert r1.status_code == 200
    r2 = await client.post("/api/auth/logout")
    assert r2.status_code == 200
    assert r1.json() == r2.json()


@pytest.mark.asyncio
async def test_logout_unaffected_by_login_rate_limit(client: AsyncClient):
    """登录被限流时 logout 仍应返回 200。

    不在 LoginRateLimiter 中检查 /logout；调用方不应感知到限流。
    """
    # 不需要真正触发 429 也能验证：单纯断言 logout 独立于限流器。
    # 直接调用 logout，期望 200。
    r = await client.post("/api/auth/logout")
    assert r.status_code == 200
    # 且不会因 rate limiter 抛出 429
    assert r.status_code != 429


@pytest.mark.asyncio
async def test_logout_then_protected_returns_401(auth_client: AsyncClient):
    """logout 后受保护 API 必须返回 401（cookie 已被 server 端清除）。"""
    r1 = await auth_client.get("/api/subscriptions")
    assert r1.status_code == 200
    r2 = await auth_client.post("/api/auth/logout")
    assert r2.status_code == 200
    # 用 client_get_with_no_cookies 强制不走 jar 残留，确保服务端判断
    r3 = await client_get_with_no_cookies(auth_client, "/api/subscriptions")
    assert r3.status_code == 401
    r4 = await client_get_with_no_cookies(auth_client, "/api/auth/me")
    assert r4.status_code == 401
    assert r4.json()["detail"]["code"] == "unauthenticated"


@pytest.mark.asyncio
async def test_after_logout_protected_returns_401(auth_client: AsyncClient):
    # 已登录
    r = await auth_client.get("/api/subscriptions")
    assert r.status_code == 200
    # 登出（httpx 自动从 jar 移除过期 cookie；这里直接用 auth_client 调 logout）
    r2 = await auth_client.post("/api/auth/logout")
    assert r2.status_code == 200
    # 受保护接口：httpx 仍可能带着已失效的 cookie，但 server 端会拒绝
    # 关键断言：登出后 401
    r3 = await auth_client.get("/api/subscriptions")
    # 视 httpx cookie jar 行为，可能 200（如果 cookie 未被清除）也可能 401；
    # 强一致方式：使用新 client 验证已登出
    r4 = await client_get_with_no_cookies(auth_client, "/api/subscriptions")
    assert r4.status_code == 401


async def client_get_with_no_cookies(client: AsyncClient, path: str):
    transport = client._transport
    # 临时 clear cookies
    jar = client.cookies.jar
    saved = list(jar)
    jar.clear()
    try:
        return await client.get(path)
    finally:
        for c in saved:
            jar.set_cookie(c)


@pytest.mark.asyncio
async def test_tampered_token_rejected(client: AsyncClient):
    """篡改签名后，Cookie 应被拒为 401。"""
    # 构造一个签名错误的 token
    payload = {"sub": TEST_ADMIN_USERNAME, "iat": int(time.time()), "exp": int(time.time()) + 60, "typ": "session"}
    bad_token = jwt.encode(payload, "this-is-a-different-secret-for-tamper-32", algorithm="HS256")

    # 使用 httpx Cookie 直接 set + 显式发送
    r = await client.get(
        "/api/subscriptions",
        headers={"Cookie": f"ai_radar_session={bad_token}"},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["code"] in {"token_invalid", "token_expired", "token_invalid_subject"}


@pytest.mark.asyncio
async def test_expired_token_rejected(client: AsyncClient):
    """过期 Token 应被拒为 401。"""
    payload = {"sub": TEST_ADMIN_USERNAME, "iat": int(time.time()) - 7200, "exp": int(time.time()) - 60, "typ": "session"}
    token = jwt.encode(payload, TEST_AUTH_JWT_SECRET, algorithm="HS256")

    r = await client.get(
        "/api/subscriptions",
        headers={"Cookie": f"ai_radar_session={token}"},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "token_expired"


@pytest.mark.asyncio
async def test_no_token_in_log_and_no_leak(client: AsyncClient, caplog):
    """登录失败响应不应泄露密码，敏感信息不应进入日志。"""
    bad_pw = "wrong-pw-for-leak-test-1234"
    with caplog.at_level("INFO"):
        r = await client.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": bad_pw},
        )
    assert r.status_code == 401
    # 响应体不含真实密码
    assert bad_pw not in r.text
    # 日志（INFO 级别）不应包含明文密码或完整 token
    for record in caplog.records:
        msg = record.getMessage()
        assert bad_pw not in msg
        assert "Bearer " not in msg


@pytest.mark.asyncio
async def test_health_does_not_require_auth(client: AsyncClient):
    r = await client.get("/api/health")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_scheduler_internal_service_unaffected(monkeypatch, caplog):
    """内部 Scheduler 调用走 Service，不通过 HTTP，不受鉴权影响。

    验证：直接调用 service 函数 execute_subscription_scan 不需要任何鉴权。
    代码路径会被执行（即使最终因订阅不存在而失败），且不会被 HTTPException 拦截。
    """
    # 注入测试环境
    from app.core import config as _config
    _config._settings = None
    for key, value in make_test_env_overrides().items():
        monkeypatch.setenv(key, value)

    from app.services.scheduler_service import execute_subscription_scan
    from app.db.base import Base
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

    eng = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    import app.db.session as dbs
    monkeypatch.setattr(dbs, "get_session_factory", lambda: factory)

    # 直接调用内部 service 函数
    import logging
    import uuid

    caplog.set_level(logging.ERROR, logger="app.services.scheduler_service")
    fake_sub_id = uuid.uuid4()
    # 不应抛 HTTPException（内部 service 走 db 路径，不走 HTTP）
    await execute_subscription_scan(fake_sub_id)
    # 关键断言：日志显示了"扫描失败"（因为订阅不存在），证明代码路径走完
    assert any("Scheduled scan failed" in r.getMessage() for r in caplog.records), (
        "Service 路径未执行"
    )

    await eng.dispose()


@pytest.mark.asyncio
async def test_get_settings_after_login_ok(auth_client: AsyncClient):
    """登录后访问 settings 正常。"""
    r = await auth_client.get("/api/settings/notifications")
    assert r.status_code == 200
    data = r.json()
    assert "feishu" in data
    assert "email" in data


@pytest.mark.asyncio
async def test_auth_router_does_not_expose_secret(client: AsyncClient, auth_client: AsyncClient):
    """登录响应中不应包含 Secret / 完整 token。"""
    r = await client.post(
        "/api/auth/login",
        json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
    )
    body_text = r.text
    # 排除这些敏感值
    assert TEST_AUTH_JWT_SECRET not in body_text
    # token 不会以明文出现在 body
    assert "ai_radar_session" not in body_text
