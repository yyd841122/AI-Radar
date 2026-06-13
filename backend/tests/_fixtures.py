"""AI Hot Radar - 测试通用 Fixture

为各测试模块提供：
- 已注入测试环境变量的 app + AsyncClient
- 自动登录的 auth_client

使用方法：在测试模块中覆盖 `engine`、`client`、`auth_client` 三个 fixture，
或直接从 conftest 继承。
"""

from __future__ import annotations

import os
from http.cookiejar import Cookie

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.base import Base
from tests._auth import (
    TEST_ADMIN_PASSWORD,
    TEST_ADMIN_USERNAME,
    make_test_env_overrides,
)

BASE_URL = "http://test"


def _ensure_test_env(monkeypatch):
    """注入测试认证环境变量并重置 settings 缓存。"""
    from app.core import config as _config
    _config._settings = None
    for key, value in make_test_env_overrides().items():
        monkeypatch.setenv(key, value)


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
    """提供 httpx AsyncClient（已注入测试环境 + 认证 Cookie）。

    默认就是已登录状态。绝大多数管理 API 测试需要已登录客户端。
    如果需要测试未登录行为，请手工 clear cookies 或在测试里
    创建独立的未登录 client。
    """
    _ensure_test_env(monkeypatch)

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
        # 登录获取 Cookie
        resp = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert resp.status_code == 200, f"Test login failed: {resp.text}"
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def unauth_client(engine, monkeypatch):
    """未登录的 httpx AsyncClient（用于测试 401 等未授权场景）。

    注意：这个 fixture 必须在 test_auth.py 中以更早注入环境变量的方式覆盖，
    因为它需要测试自身先注入环境变量再创建 client。
    """
    _ensure_test_env(monkeypatch)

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
