"""AI Hot Radar - Report API 测试

使用 httpx AsyncClient + ASGI 传输，不污染正式数据库。
"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — ensure models registered with Base.metadata before create_all
from app.db.base import Base
from app.models.enums import MonitoringMode, VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.subscription import Subscription
from tests._auth import TEST_ADMIN_PASSWORD, TEST_ADMIN_USERNAME, make_test_env_overrides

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
    """创建 httpx AsyncClient，使用独立 Session 工厂"""

    # 注入测试认证环境变量
    from app.core import config as _config
    _config._settings = None
    for key, value in make_test_env_overrides().items():
        monkeypatch.setenv(key, value)

    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # 确保模块级 engine/session_factory 指向测试引擎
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
        # 自动登录
        resp = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert resp.status_code == 200, f"test login failed: {resp.text}"
        yield ac

    app.dependency_overrides.clear()


async def _create_subscription(session: AsyncSession, **overrides) -> Subscription:
    """创建测试订阅"""
    data = {
        "name": "Test Subscription",
        "topic": "AI and Machine Learning",
        "enabled": True,
        "monitoring_mode": MonitoringMode.EXACT_MONITORING,
        "scan_frequency": "3h",
        "summary_language": "original",
        "minimum_relevance_score": 50.0,
        "minimum_confidence_score": 30.0,
        "minimum_heat_score": 0.0,
        "maximum_report_items": 20,
    }
    data.update(overrides)

    sub = Subscription(**data)
    session.add(sub)
    await session.flush()
    await session.refresh(sub)
    return sub


async def _create_hotspot_event(session: AsyncSession, **overrides) -> HotspotEvent:
    """创建测试热点事件"""
    from app.models.data_source import DataSource

    now = datetime.now(UTC)

    data = {
        "title": "Major AI Breakthrough in 2024",
        "original_title": "Major AI Breakthrough in 2024",
        "summary": "Significant advancement in AI technology",
        "original_language": "en",
        "event_type": "news",
        "source_count": 1,
        "official_source_count": 0,
        "relevance_score": 85.0,
        "confidence_score": 75.0,
        "heat_score": 60.0,
        "freshness_score": 90.0,
        "priority_score": 80.0,
        "verification_status": VerificationStatus.CONFIRMED,
        "trend_status": "new",
        "first_published_at": now - timedelta(hours=2),
        "first_discovered_at": now - timedelta(hours=1),
        "last_updated_at": now,
    }
    data.update(overrides)

    event = HotspotEvent(**data)
    session.add(event)
    await session.flush()
    await session.refresh(event)

    # 创建数据源和原始内容
    data_source = DataSource(
        code="test_source",
        name="Test Source",
        source_type="news",
        enabled=True,
        trust_level=50,
        requires_api_key=False,
    )
    session.add(data_source)
    await session.flush()

    raw_content = RawContent(
        source_id=data_source.id,
        external_id="test_123456",
        source_url="https://example.com/article",
        title="Test Article",
        content="Test content",
        raw_metadata={},
    )
    session.add(raw_content)
    await session.flush()

    hotspot_source = HotspotSource(
        hotspot_event_id=event.id,
        raw_content_id=raw_content.id,
    )
    session.add(hotspot_source)
    await session.flush()

    return event


async def _create_subscription_match(
    session: AsyncSession, subscription_id: uuid.UUID, hotspot_event_id: uuid.UUID, **overrides
) -> SubscriptionMatch:
    """创建测试订阅匹配"""
    data = {
        "subscription_id": subscription_id,
        "hotspot_event_id": hotspot_event_id,
        "relevance_score": 85.0,
        "priority_score": 80.0,
        "match_reasons": {"test": "reason"},
    }
    data.update(overrides)

    match = SubscriptionMatch(**data)
    session.add(match)
    await session.flush()
    await session.refresh(match)
    return match


# ============================================================
# 报告生成 API 测试
# ============================================================


class TestReportGenerateAPI:
    @pytest.mark.asyncio
    async def test_generate_report_success(self, client, engine):
        """成功生成报告"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        request_data = {
            "subscription_id": str(subscription.id),
            "report_type": "daily",
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        if resp.status_code != 201:
            print(f"Error response: {resp.text}")

        assert resp.status_code == 201
        data = resp.json()
        assert data["subscription_id"] == str(subscription.id)
        assert data["report_type"] == "daily"
        assert data["item_count"] == 1
        assert data["title"] is not None
        assert data["content"] is not None
        assert "id" in data

    @pytest.mark.asyncio
    async def test_generate_global_report(self, client, engine):
        """生成全局报告（无 subscription_id）"""
        # 首先创建虚拟全局订阅（因为 Report.subscription_id 是外键）
        global_subscription_id = uuid.UUID("00000000-0000-0000-0000-000000000000")

        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            # 创建虚拟全局订阅
            global_sub = Subscription(
                id=global_subscription_id,
                name="Global Virtual Subscription",
                topic="ALL",
                enabled=False,  # 禁用的虚拟订阅
                monitoring_mode=MonitoringMode.EXACT_MONITORING,
                scan_frequency="24h",
                summary_language="original",
            )
            session.add(global_sub)

            await session.commit()

        request_data = {
            "subscription_id": None,
            "report_type": "daily",
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        if resp.status_code != 201:
            print(f"Error response: {resp.text}")

        assert resp.status_code == 201
        data = resp.json()
        assert data["subscription_id"] == "00000000-0000-0000-0000-000000000000"

    @pytest.mark.asyncio
    async def test_generate_report_with_custom_time_range(self, client, engine):
        """使用自定义时间范围生成报告"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            now = datetime.now(UTC)
            hotspot = await _create_hotspot_event(
                session,
                first_published_at=now - timedelta(hours=2),
                first_discovered_at=now - timedelta(hours=2),
            )
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        request_data = {
            "subscription_id": str(subscription.id),
            "window_start": (now - timedelta(hours=3)).isoformat(),
            "window_end": now.isoformat(),
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        assert resp.status_code == 201
        data = resp.json()
        assert data["item_count"] == 1

    @pytest.mark.asyncio
    async def test_generate_report_invalid_time_range(self, client):
        """非法时间范围返回 400"""
        now = datetime.now(UTC)
        request_data = {
            "subscription_id": str(uuid.uuid4()),
            "window_start": now.isoformat(),
            "window_end": (now - timedelta(hours=1)).isoformat(),
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        assert resp.status_code == 400
        assert "window_start must be before window_end" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_generate_report_time_range_too_large(self, client):
        """时间范围过大返回 400"""
        now = datetime.now(UTC)
        request_data = {
            "subscription_id": str(uuid.uuid4()),
            "window_start": (now - timedelta(days=31)).isoformat(),
            "window_end": now.isoformat(),
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        assert resp.status_code == 400
        assert "Time window too large" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_generate_report_empty(self, client, engine):
        """生成空报告（无热点）"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            await session.commit()

        request_data = {
            "subscription_id": str(subscription.id),
            "report_type": "daily",
        }

        resp = await client.post("/api/reports/generate", json=request_data)

        assert resp.status_code == 201
        data = resp.json()
        assert data["item_count"] == 0

    @pytest.mark.asyncio
    async def test_generate_report_idempotent(self, client, engine):
        """幂等生成：相同请求返回相同报告"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        # 明确指定时间窗口以测试幂等性
        now = datetime.now(UTC)
        request_data = {
            "subscription_id": str(subscription.id),
            "report_type": "daily",
            "window_start": (now - timedelta(hours=24)).isoformat(),
            "window_end": now.isoformat(),
        }

        resp1 = await client.post("/api/reports/generate", json=request_data)
        resp2 = await client.post("/api/reports/generate", json=request_data)

        assert resp1.status_code == 201
        assert resp2.status_code == 201

        data1 = resp1.json()
        data2 = resp2.json()

        # 幂等：返回相同 ID
        assert data1["id"] == data2["id"]
        assert data1["item_count"] == data2["item_count"]


# ============================================================
# 报告列表 API 测试
# ============================================================


class TestReportListAPI:
    @pytest.mark.asyncio
    async def test_list_reports_empty(self, client):
        """空报告列表"""
        resp = await client.get("/api/reports")

        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0
        assert data["limit"] == 50
        assert data["offset"] == 0

    @pytest.mark.asyncio
    async def test_list_reports_with_filter(self, client, engine):
        """按订阅 ID 和报告类型过滤"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription1 = await _create_subscription(session, name="Sub 1")
            subscription2 = await _create_subscription(session, name="Sub 2")
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription1.id, hotspot.id)
            await _create_subscription_match(session, subscription2.id, hotspot.id)
            await session.commit()

        # 为两个订阅生成报告
        resp1 = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription1.id), "report_type": "daily"},
        )
        resp2 = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription2.id), "report_type": "morning"},
        )

        assert resp1.status_code == 201
        assert resp2.status_code == 201

        # 按 subscription_id 过滤
        resp = await client.get(f"/api/reports?subscription_id={subscription1.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["subscription_id"] == str(subscription1.id)

        # 按 report_type 过滤
        resp = await client.get("/api/reports?report_type=daily")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1

    @pytest.mark.asyncio
    async def test_list_reports_pagination(self, client, engine):
        """分页测试"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            await session.commit()

        # 创建多个报告（通过略微不同的时间窗口）
        for i in range(5):
            now = datetime.now(UTC) - timedelta(hours=i)
            request_data = {
                "subscription_id": str(subscription.id),
                "window_start": (now - timedelta(hours=24)).isoformat(),
                "window_end": now.isoformat(),
            }
            await client.post("/api/reports/generate", json=request_data)

        # 分页查询
        resp = await client.get("/api/reports?limit=3&offset=0")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) == 3
        assert data["total"] == 5

        resp = await client.get("/api/reports?limit=3&offset=3")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) == 2

    @pytest.mark.asyncio
    async def test_list_reports_invalid_time_filter(self, client):
        """非法时间过滤返回 400"""
        resp = await client.get("/api/reports?window_start=invalid-date")

        assert resp.status_code == 400
        assert "Invalid window_start format" in resp.json()["detail"]


# ============================================================
# 报告详情 API 测试
# ============================================================


class TestReportDetailAPI:
    @pytest.mark.asyncio
    async def test_get_report_success(self, client, engine):
        """获取报告详情"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        # 生成报告
        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        report_id = resp.json()["id"]

        # 获取详情
        resp = await client.get(f"/api/reports/{report_id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == report_id
        assert data["subscription_id"] == str(subscription.id)

    @pytest.mark.asyncio
    async def test_get_report_not_found(self, client):
        """报告不存在返回 404"""
        resp = await client.get(f"/api/reports/{uuid.uuid4()}")
        assert resp.status_code == 404
        assert "Report not found" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_get_report_contains_content(self, client, engine):
        """报告内容包含完整 JSON 结构"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        report_id = resp.json()["id"]

        resp = await client.get(f"/api/reports/{report_id}")
        data = resp.json()

        # 验证内容结构
        import json

        content_data = json.loads(data["content"])
        assert "statistics" in content_data
        assert "top_hotspots" in content_data
        assert content_data["statistics"]["total_count"] == 1
        assert len(content_data["top_hotspots"]) == 1


# ============================================================
# 安全测试
# ============================================================


class TestReportSecurity:
    @pytest.mark.asyncio
    async def test_report_url_safety(self, client, engine):
        """报告过滤非法 URL"""
        from app.models.data_source import DataSource

        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            now = datetime.now(UTC)

            hotspot = HotspotEvent(
                title="URL Safety Test",
                original_title="URL Safety Test",
                summary="Test",
                original_language="en",
                event_type="test",
                first_published_at=now,
                first_discovered_at=now,
                last_updated_at=now,
                source_count=3,
                official_source_count=0,
                relevance_score=80.0,
                confidence_score=85.0,
                heat_score=70.0,
                freshness_score=75.0,
                priority_score=82.0,
                verification_status=VerificationStatus.CONFIRMED,
                trend_status="new",
            )
            session.add(hotspot)
            await session.flush()

            # 创建数据源
            data_source = DataSource(
                code="url_safety_source",
                name="URL Safety Source",
                source_type="news",
                enabled=True,
                trust_level=50,
                requires_api_key=False,
            )
            session.add(data_source)
            await session.flush()

            # 创建多个来源（包括非法 URL）
            urls = [
                "https://example.com/good",
                "javascript:alert('xss')",
                "ftp://example.com/bad",
            ]

            for i, url in enumerate(urls):
                raw_content = RawContent(
                    source_id=data_source.id,
                    external_id=f"url_safety_{i}",
                    source_url=url,
                    title=f"URL Safety {i}",
                    raw_metadata={},
                )
                session.add(raw_content)
                await session.flush()

                source = HotspotSource(
                    hotspot_event_id=hotspot.id,
                    raw_content_id=raw_content.id,
                )
                session.add(source)
                await session.flush()

            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        # 使用明确的时间窗口以确保热点在范围内
        window_start = (now - timedelta(hours=24)).isoformat()
        window_end = (now + timedelta(minutes=1)).isoformat()

        resp = await client.post(
            "/api/reports/generate",
            json={
                "subscription_id": str(subscription.id),
                "report_type": "daily",
                "window_start": window_start,
                "window_end": window_end,
            },
        )
        assert resp.status_code == 201

        import json

        content_data = json.loads(resp.json()["content"])
        assert content_data["statistics"]["total_count"] == 1

        # 验证 primary_url 是合法的
        primary_url = content_data["top_hotspots"][0]["primary_url"]
        assert primary_url is not None
        assert primary_url.startswith("http")
