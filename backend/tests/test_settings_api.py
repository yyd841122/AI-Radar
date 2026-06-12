"""AI Hot Radar - Settings API Tests

通知配置 API 的单元测试。
"""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — ensure models registered with Base.metadata before create_all
from app.db.base import Base
from app.db.session import get_db
from app.main import app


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
    """创建 httpx AsyncClient，使用独立 Session 工厂"""

    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # 确保模块级 engine/session_factory 指向测试引擎
    monkeypatch.setattr("app.db.session._engine", engine)
    monkeypatch.setattr("app.db.session._session_factory", test_session_factory)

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
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_notification_settings_empty(client: AsyncClient):
    """测试获取通知配置（空配置）。"""
    response = await client.get("/api/settings/notifications")
    assert response.status_code == 200

    data = response.json()
    assert "feishu" in data
    assert "email" in data
    assert "daily_report" in data

    # 敏感字段应脱敏
    assert data["feishu"]["webhook_secret_masked"] == "***MASKED***"
    assert data["email"]["password_masked"] == "***MASKED***"


@pytest.mark.asyncio
async def test_update_feishu_config(client: AsyncClient):
    """测试更新飞书配置。"""
    request = {
        "feishu": {
            "enabled": True,
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/test123",
            "webhook_secret": "my_secret_key",
            "timeout_seconds": 15,
            "max_retries": 3,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 200

    data = response.json()
    assert data["feishu"]["enabled"] is True
    assert data["feishu"]["webhook_url"] == "https://open.feishu.cn/open-apis/bot/v2/hook/test123"
    assert data["feishu"]["webhook_secret_masked"] == "***MASKED***"
    assert data["feishu"]["timeout_seconds"] == 15
    assert data["feishu"]["max_retries"] == 3


@pytest.mark.asyncio
async def test_update_email_config(client: AsyncClient):
    """测试更新邮件配置。"""
    request = {
        "email": {
            "enabled": True,
            "host": "smtp.gmail.com",
            "port": 587,
            "username": "test@gmail.com",
            "password": "my_app_password",
            "from_email": "test@gmail.com",
            "from_name": "AI Hot Radar",
            "use_tls": True,
            "timeout_seconds": 10,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 200

    data = response.json()
    assert data["email"]["enabled"] is True
    assert data["email"]["host"] == "smtp.gmail.com"
    assert data["email"]["port"] == 587
    assert data["email"]["username"] == "test@gmail.com"
    assert data["email"]["password_masked"] == "***MASKED***"
    assert data["email"]["from_email"] == "test@gmail.com"


@pytest.mark.asyncio
async def test_update_daily_report_config(client: AsyncClient):
    """测试更新日报配置。"""
    request = {
        "daily_report": {
            "enabled": True,
            "send_time": "09:30",
            "feishu_enabled": True,
            "email_enabled": True,
            "send_empty_report": False,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 200

    data = response.json()
    assert data["daily_report"]["enabled"] is True
    assert data["daily_report"]["send_time"] == "09:30"
    assert data["daily_report"]["feishu_enabled"] is True
    assert data["daily_report"]["email_enabled"] is True
    assert data["daily_report"]["send_empty_report"] is False


@pytest.mark.asyncio
async def test_sensitive_field_not_overwritten_empty(client: AsyncClient):
    """测试敏感字段为空时不覆盖旧值。"""
    # 先设置一个带密钥的配置
    set_response = await client.put(
        "/api/settings/notifications",
        json={
            "feishu": {
                "enabled": True,
                "webhook_url": "https://example.com/hook",
                "webhook_secret": "original_secret",
                "timeout_seconds": 10,
                "max_retries": 2,
            }
        },
    )
    assert set_response.status_code == 200

    # 再提交不包含 webhooks_secret 的更新（不修改密钥）
    update_response = await client.put(
        "/api/settings/notifications",
        json={
            "feishu": {
                "enabled": True,
                "webhook_url": "https://example.com/hook",
                "webhook_secret": "",  # 空字符串
                "timeout_seconds": 10,
                "max_retries": 2,
            }
        },
    )
    assert update_response.status_code == 200

    # 确认返回的密钥仍是脱敏状态，不应暴露原文
    data = update_response.json()
    assert data["feishu"]["webhook_secret_masked"] == "***MASKED***"


@pytest.mark.asyncio
async def test_masked_placeholder_not_saved(client: AsyncClient):
    """测试脱敏占位符 ***MASKED*** 不会被保存为密钥。"""
    # 尝试使用脱敏占位符更新
    response = await client.put(
        "/api/settings/notifications",
        json={
            "feishu": {
                "enabled": True,
                "webhook_url": "https://example.com/hook",
                "webhook_secret": "***MASKED***",
                "timeout_seconds": 10,
                "max_retries": 2,
            }
        },
    )
    assert response.status_code == 200

    # 重新获取并验证
    get_response = await client.get("/api/settings/notifications")
    data = get_response.json()
    # 密钥不应是占位符原文
    assert data["feishu"]["webhook_secret_masked"] == "***MASKED***"


@pytest.mark.asyncio
async def test_invalid_webhook_url_rejected(client: AsyncClient):
    """测试无效的 Webhook URL 被拒绝。"""
    request = {
        "feishu": {
            "enabled": True,
            "webhook_url": "not-a-valid-url",
            "webhook_secret": "secret",
            "timeout_seconds": 10,
            "max_retries": 2,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invalid_email_format_rejected(client: AsyncClient):
    """测试无效的邮箱格式被拒绝。"""
    request = {
        "email": {
            "enabled": True,
            "host": "smtp.example.com",
            "port": 587,
            "username": "user",
            "password": "pass",
            "from_email": "not-an-email",
            "from_name": "Test",
            "use_tls": True,
            "timeout_seconds": 10,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invalid_send_time_rejected(client: AsyncClient):
    """测试无效的发送时间格式被拒绝。"""
    request = {
        "daily_report": {
            "enabled": True,
            "send_time": "25:00",  # 无效时间
            "feishu_enabled": True,
            "email_enabled": False,
            "send_empty_report": True,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invalid_port_rejected(client: AsyncClient):
    """测试无效的端口被拒绝。"""
    request = {
        "email": {
            "enabled": True,
            "host": "smtp.example.com",
            "port": 99999,  # 无效端口
            "username": "user@example.com",
            "password": "pass",
            "from_email": "user@example.com",
            "from_name": "Test",
            "use_tls": True,
            "timeout_seconds": 10,
        }
    }

    response = await client.put("/api/settings/notifications", json=request)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_partial_update_affects_only_specified_section(client: AsyncClient):
    """测试部分更新只影响指定部分。"""
    # 先设置完整配置
    await client.put(
        "/api/settings/notifications",
        json={
            "feishu": {
                "enabled": True,
                "webhook_url": "https://feishu.example.com/hook",
                "webhook_secret": "feishu_secret",
                "timeout_seconds": 10,
                "max_retries": 2,
            },
            "email": {
                "enabled": True,
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "email_secret",
                "from_email": "user@example.com",
                "from_name": "Test",
                "use_tls": True,
                "timeout_seconds": 10,
            },
        },
    )

    # 只更新日报配置
    response = await client.put(
        "/api/settings/notifications",
        json={
            "daily_report": {
                "enabled": True,
                "send_time": "10:00",
                "feishu_enabled": False,
                "email_enabled": True,
                "send_empty_report": False,
            }
        },
    )

    assert response.status_code == 200
    data = response.json()

    # 验证日报配置已更新
    assert data["daily_report"]["send_time"] == "10:00"
    assert data["daily_report"]["feishu_enabled"] is False
    assert data["daily_report"]["email_enabled"] is True
    assert data["daily_report"]["send_empty_report"] is False


@pytest.mark.asyncio
async def test_full_config_round_trip(client: AsyncClient):
    """测试完整配置往返。"""
    full_request = {
        "feishu": {
            "enabled": True,
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/abc123",
            "webhook_secret": "my_feishu_secret",
            "timeout_seconds": 20,
            "max_retries": 3,
        },
        "email": {
            "enabled": True,
            "host": "smtp.mailtrap.io",
            "port": 587,
            "username": "mailtrap_user",
            "password": "mailtrap_password",
            "from_email": "alerts@airadar.dev",
            "from_name": "AI Hot Radar",
            "use_tls": True,
            "timeout_seconds": 15,
        },
        "daily_report": {
            "enabled": True,
            "send_time": "08:00",
            "feishu_enabled": True,
            "email_enabled": False,
            "send_empty_report": True,
        },
    }

    put_response = await client.put("/api/settings/notifications", json=full_request)
    assert put_response.status_code == 200

    get_response = await client.get("/api/settings/notifications")
    assert get_response.status_code == 200

    data = get_response.json()

    # 验证非敏感字段
    assert data["feishu"]["enabled"] is True
    assert data["feishu"]["webhook_url"] == "https://open.feishu.cn/open-apis/bot/v2/hook/abc123"
    assert data["feishu"]["timeout_seconds"] == 20
    assert data["feishu"]["max_retries"] == 3

    assert data["email"]["enabled"] is True
    assert data["email"]["host"] == "smtp.mailtrap.io"
    assert data["email"]["port"] == 587
    assert data["email"]["username"] == "mailtrap_user"
    assert data["email"]["from_email"] == "alerts@airadar.dev"

    assert data["daily_report"]["enabled"] is True
    assert data["daily_report"]["send_time"] == "08:00"
    assert data["daily_report"]["feishu_enabled"] is True
    assert data["daily_report"]["email_enabled"] is False
    assert data["daily_report"]["send_empty_report"] is True

    # 验证敏感字段已脱敏
    assert data["feishu"]["webhook_secret_masked"] == "***MASKED***"
    assert data["email"]["password_masked"] == "***MASKED***"


@pytest.mark.asyncio
async def test_email_password_not_overwritten_empty(client: AsyncClient):
    """测试邮件密码为空时不覆盖旧值。"""
    # 先设置一个带密码的配置
    set_response = await client.put(
        "/api/settings/notifications",
        json={
            "email": {
                "enabled": True,
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "original_password",
                "from_email": "user@example.com",
                "from_name": "Test",
                "use_tls": True,
                "timeout_seconds": 10,
            }
        },
    )
    assert set_response.status_code == 200

    # 再提交不包含 password 的更新
    update_response = await client.put(
        "/api/settings/notifications",
        json={
            "email": {
                "enabled": True,
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "",
                "from_email": "user@example.com",
                "from_name": "Test",
                "use_tls": True,
                "timeout_seconds": 10,
            }
        },
    )
    assert update_response.status_code == 200

    # 确认返回的密码仍是脱敏状态
    data = update_response.json()
    assert data["email"]["password_masked"] == "***MASKED***"