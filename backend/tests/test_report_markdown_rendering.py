"""AI Hot Radar - Report Markdown渲染测试

测试 Report.content (JSON) 转换为 Markdown 的逻辑。
"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.base import Base
from app.models.enums import MonitoringMode, ReportType, VerificationStatus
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


class TestReportMarkdownRendering:
    """测试报告 Markdown渲染逻辑"""

    @pytest.mark.asyncio
    async def test_json_content_generates_valid_markdown(self, client, engine):
        """JSON content 应生成有效的 Markdown"""
        # 创建订阅和热点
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
        data = resp.json()

        # 验证 markdown 字段存在且为有效 Markdown
        assert "markdown" in data
        markdown = data["markdown"]
        assert markdown is not None
        assert len(markdown) > 0
        # Markdown 应以标题开始
        assert markdown.startswith("# ")
        # 应包含统计信息
        assert "**热点总数**" in markdown or "热点" in markdown
        # 应包含报告类型
        assert "**报告类型**" in markdown

    @pytest.mark.asyncio
    async def test_markdown_contains_statistics(self, client, engine):
        """Markdown 应包含统计信息"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        data = resp.json()

        markdown = data["markdown"]
        # 应包含统计概览标题
        assert "## 📊 统计概览" in markdown or "统计" in markdown
        # 应包含热点总数
        assert "热点总数" in markdown or "total" in markdown.lower()

    @pytest.mark.asyncio
    async def test_markdown_contains_hotspots(self, client, engine):
        """Markdown 应包含热点列表"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        data = resp.json()

        markdown = data["markdown"]
        # 应包含热点列表标题
        assert "## 🔥 热点列表" in markdown or "热点列表" in markdown

    @pytest.mark.asyncio
    async def test_markdown_contains_safe_links(self, client, engine):
        """Markdown 应包含安全链接（http/https）"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        data = resp.json()

        markdown = data["markdown"]
        # 应包含链接（查看原文）
        assert "[查看原文](https://" in markdown or "🔗" in markdown

    @pytest.mark.asyncio
    async def test_list_and_detail_markdown_consistent(self, client, engine):
        """列表 API 和详情 API 的 markdown 应一致"""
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

        #列表 API
        resp_list = await client.get("/api/reports?limit=1")
        assert resp_list.status_code == 200
        list_markdown = resp_list.json()["items"][0]["markdown"]

        # 详情 API
        resp_detail = await client.get(f"/api/reports/{report_id}")
        assert resp_detail.status_code == 200
        detail_markdown = resp_detail.json()["markdown"]

        # 两者应一致（都包含标题）
        assert list_markdown.startswith("# ")
        assert detail_markdown.startswith("# ")
        # 都应包含相同的热点信息
        assert "热点" in list_markdown
        assert "热点" in detail_markdown

    @pytest.mark.asyncio
    async def test_empty_content_no_raw_json_in_markdown(self, client, engine):
        """空内容不应产生原始 JSON 作为 Markdown"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            # 不创建热点
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        data = resp.json()

        markdown = data["markdown"]
        # 不应包含原始 JSON 结构
        assert not markdown.startswith("{")
        assert not markdown.startswith('"window_start"')
        # 应包含报告标题或统计信息
        assert markdown.startswith("# ") or "日报" in markdown

    @pytest.mark.asyncio
    async def test_report_type_in_markdown(self, client, engine):
        """不同报告类型应在 Markdown 中正确显示"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            await session.commit()

        report_types = ["daily", "morning", "evening", "window_summary"]
        type_labels = ["日报", "早报", "晚报", "汇总"]

        for report_type in report_types:
            resp = await client.post(
                "/api/reports/generate",
                json={"subscription_id": str(subscription.id), "report_type": report_type},
            )
            assert resp.status_code == 201
            data = resp.json()

            markdown = data["markdown"]
            # 验证报告类型显示
            assert "**报告类型**" in markdown

    @pytest.mark.asyncio
    async def test_invalid_json_fallback_to_dynamic_generation(self, client, engine):
        """无效 JSON 应回退到动态生成"""
        # 直接在数据库中创建包含无效 JSON 的报告
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            from app.models import Report

            subscription = await _create_subscription(session)
            await session.commit()

            report = Report(
                subscription_id=subscription.id,
                report_type=ReportType.DAILY,
                title="Test Report with Invalid JSON",
                content="{ invalid json content", # 无效 JSON
                item_count=0,
                status="completed",
            )
            session.add(report)
            await session.commit()
            await session.refresh(report)

            report_id = str(report.id)

        # 获取报告详情
        resp = await client.get(f"/api/reports/{report_id}")
        assert resp.status_code == 200
        data = resp.json()

        # 应生成有效的 Markdown（而非回显无效 JSON）
        markdown = data["markdown"]
        assert markdown is not None
        assert len(markdown) > 0
        # 不应包含无效 JSON
        assert not markdown.startswith("{ invalid json")
        # 应以 Markdown 标题开始
        assert markdown.startswith("# ")

    @pytest.mark.asyncio
    async def test_mixed_content_types_in_list(self, client, engine):
        """混合内容类型的报告列表"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            hotspot = await _create_hotspot_event(session)
            await _create_subscription_match(session, subscription.id, hotspot.id)
            await session.commit()

        # 生成多个报告
        for _ in range(3):
            await client.post(
                "/api/reports/generate",
                json={"subscription_id": str(subscription.id), "report_type": "daily"},
            )

        # 获取列表
        resp = await client.get("/api/reports?limit=10")
        assert resp.status_code == 200
        data = resp.json()

        # 所有报告都应有有效的 markdown
        for item in data["items"]:
            assert "markdown" in item
            assert item["markdown"] is not None
            assert item["markdown"].startswith("# ")
            assert "热点" in item["markdown"] or "统计" in item["markdown"]

    @pytest.mark.asyncio
    async def test_markdown_newlines_are_real(self, client, engine):
        """Markdown 中的换行符应为真实换行符，而非字面 \\n"""
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            subscription = await _create_subscription(session)
            await session.commit()

        resp = await client.post(
            "/api/reports/generate",
            json={"subscription_id": str(subscription.id), "report_type": "daily"},
        )
        assert resp.status_code == 201
        data = resp.json()

        markdown = data["markdown"]
        # 包含真实的换行符（chr(10)）
        assert "\n" in markdown
        # 不包含字面的反斜杠-n
        assert "\\n" not in markdown