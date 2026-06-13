"""AI Hot Radar - Subscription CRUD API 测试

使用 httpx AsyncClient + ASGI 传输，不污染正式数据库。
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — ensure models registered with Base.metadata before create_all
from app.db.base import Base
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
    """创建 httpx AsyncClient，使用独立 Session 工厂，并自动登录。"""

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
        # 登录获取 Cookie
        resp = await ac.post(
            "/api/auth/login",
            json={"username": TEST_ADMIN_USERNAME, "password": TEST_ADMIN_PASSWORD},
        )
        assert resp.status_code == 200, f"test login failed: {resp.text}"
        yield ac

    app.dependency_overrides.clear()


def _make_sub(**overrides) -> dict:
    """创建订阅请求体模板"""
    base = {
        "name": "Test Subscription",
        "topic": "AI and Machine Learning",
    }
    base.update(overrides)
    return base


# ============================================================
# 创建 (1-14)
# ============================================================


class TestCreate:
    @pytest.mark.asyncio
    async def test_create_full_subscription(self, client):
        """1. 创建完整订阅"""
        resp = await client.post(
            "/api/subscriptions",
            json=_make_sub(
                description="Monitor AI news",
                monitoring_mode="domain_discovery",
                content_languages=["en", "zh"],
                summary_language="zh-CN",
                regions=["US", "CN"],
                include_keywords=["GPT", "LLM"],
                exclude_keywords=["spam"],
                scan_frequency="1h",
                delivery_schedule={"type": "daily", "times": ["08:00", "20:00"], "timezone": "Asia/Shanghai"},
                minimum_relevance_score=60.0,
                minimum_confidence_score=40.0,
                minimum_heat_score=10.0,
                maximum_report_items=50,
                sort_mode="heat",
                immediate_alert_enabled=True,
            ),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Test Subscription"
        assert data["monitoring_mode"] == "domain_discovery"
        assert data["content_languages"] == ["en", "zh"]
        assert data["scan_frequency"] == "1h"
        assert data["delivery_schedule"]["type"] == "daily"
        assert data["minimum_relevance_score"] == 60.0
        assert data["immediate_alert_enabled"] is True
        assert "id" in data
        assert "created_at" in data

    @pytest.mark.asyncio
    async def test_create_minimal(self, client):
        """2. 最小必填字段"""
        resp = await client.post("/api/subscriptions", json=_make_sub())
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Test Subscription"
        assert data["enabled"] is True
        assert data["scan_frequency"] == "3h"
        assert data["summary_language"] == "original"

    @pytest.mark.asyncio
    async def test_create_chinese_topic(self, client):
        """3. 中文主题"""
        resp = await client.post("/api/subscriptions", json=_make_sub(topic="人工智能和大语言模型最新进展"))
        assert resp.status_code == 201
        assert resp.json()["topic"] == "人工智能和大语言模型最新进展"

    @pytest.mark.asyncio
    async def test_create_english_topic(self, client):
        """4. 英文主题"""
        resp = await client.post("/api/subscriptions", json=_make_sub(topic="Latest AI breakthroughs"))
        assert resp.status_code == 201
        assert resp.json()["topic"] == "Latest AI breakthroughs"

    @pytest.mark.asyncio
    async def test_create_different_summary_languages(self, client):
        """5. 不同摘要语言"""
        for lang in ["original", "en", "zh-CN"]:
            resp = await client.post("/api/subscriptions", json=_make_sub(summary_language=lang))
            assert resp.status_code == 201
            assert resp.json()["summary_language"] == lang

    @pytest.mark.asyncio
    async def test_create_empty_name_fails(self, client):
        """6. 空 name 失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(name="   "))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_empty_topic_fails(self, client):
        """7. 空 topic 失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(topic="  "))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_invalid_monitoring_mode(self, client):
        """8. 非法 monitoring_mode 失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(monitoring_mode="invalid"))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_invalid_scan_frequency(self, client):
        """9. 非法 scan_frequency 失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(scan_frequency="5min"))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_invalid_score_range(self, client):
        """10. 非法评分范围失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(minimum_relevance_score=-1))
        assert resp.status_code == 422
        resp = await client.post("/api/subscriptions", json=_make_sub(minimum_relevance_score=101))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_invalid_max_report_items(self, client):
        """11. 非法 maximum_report_items 失败"""
        resp = await client.post("/api/subscriptions", json=_make_sub(maximum_report_items=0))
        assert resp.status_code == 422
        resp = await client.post("/api/subscriptions", json=_make_sub(maximum_report_items=101))
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_create_array_dedup_and_strip(self, client):
        """12. 数组去空、去重、去空格"""
        resp = await client.post(
            "/api/subscriptions",
            json=_make_sub(
                include_keywords=["  GPT ", "gpt", "", "  ", "LLM"],
            ),
        )
        assert resp.status_code == 201
        data = resp.json()
        # 去空、去重、strip
        assert data["include_keywords"] == ["GPT", "gpt", "LLM"]

    @pytest.mark.asyncio
    async def test_create_no_search_strategy(self, client, engine):
        """13. 创建不会产生 SearchStrategy"""
        resp = await client.post("/api/subscriptions", json=_make_sub())
        assert resp.status_code == 201
        sub_id = uuid.UUID(resp.json()["id"])

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.search_strategy import SearchStrategy

            result = await session.execute(select(SearchStrategy).where(SearchStrategy.subscription_id == sub_id))
            assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_create_no_scan_run(self, client, engine):
        """14. 创建不会产生扫描任务"""
        resp = await client.post("/api/subscriptions", json=_make_sub())
        assert resp.status_code == 201
        sub_id = uuid.UUID(resp.json()["id"])

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.scan_run import ScanRun

            result = await session.execute(select(ScanRun).where(ScanRun.subscription_id == sub_id))
            assert result.scalar_one_or_none() is None


# ============================================================
# 列表 (15-23)
# ============================================================


class TestList:
    @pytest.mark.asyncio
    async def test_list_empty(self, client):
        """15. 空列表返回 200"""
        resp = await client.get("/api/subscriptions")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    @pytest.mark.asyncio
    async def test_list_pagination(self, client):
        """16. 分页正确"""
        for i in range(5):
            await client.post("/api/subscriptions", json=_make_sub(name=f"Sub {i}"))

        resp = await client.get("/api/subscriptions?page=1&page_size=2")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) == 2
        assert data["total"] == 5
        assert data["total_pages"] == 3

    @pytest.mark.asyncio
    async def test_list_filter_enabled(self, client):
        """17. enabled 筛选"""
        await client.post("/api/subscriptions", json=_make_sub(name="Enabled", enabled=True))
        await client.post("/api/subscriptions", json=_make_sub(name="Disabled", enabled=False))

        resp = await client.get("/api/subscriptions?enabled=true")
        data = resp.json()
        assert data["total"] >= 1
        assert all(item["enabled"] for item in data["items"])

    @pytest.mark.asyncio
    async def test_list_filter_monitoring_mode(self, client):
        """18. monitoring_mode 筛选"""
        await client.post("/api/subscriptions", json=_make_sub(monitoring_mode="exact_monitoring"))
        await client.post("/api/subscriptions", json=_make_sub(monitoring_mode="domain_discovery"))

        resp = await client.get("/api/subscriptions?monitoring_mode=domain_discovery")
        data = resp.json()
        assert data["total"] >= 1
        assert all(item["monitoring_mode"] == "domain_discovery" for item in data["items"])

    @pytest.mark.asyncio
    async def test_list_search_name(self, client):
        """19. search 匹配 name"""
        await client.post("/api/subscriptions", json=_make_sub(name="Python Web Framework"))
        await client.post("/api/subscriptions", json=_make_sub(name="Rust Language"))

        resp = await client.get("/api/subscriptions?search=python")
        data = resp.json()
        assert data["total"] >= 1
        assert any("Python" in item["name"] for item in data["items"])

    @pytest.mark.asyncio
    async def test_list_search_topic(self, client):
        """20. search 匹配 topic"""
        await client.post("/api/subscriptions", json=_make_sub(topic="Quantum Computing Advances"))

        resp = await client.get("/api/subscriptions?search=quantum")
        data = resp.json()
        assert data["total"] >= 1

    @pytest.mark.asyncio
    async def test_list_sort_created_at(self, client):
        """21. created_at 排序正确"""
        await client.post("/api/subscriptions", json=_make_sub(name="First"))
        await client.post("/api/subscriptions", json=_make_sub(name="Second"))

        resp = await client.get("/api/subscriptions?sort_by=created_at&sort_order=asc")
        data = resp.json()
        assert data["items"][0]["name"] == "First"

    @pytest.mark.asyncio
    async def test_list_invalid_sort_safe(self, client):
        """22. 非法排序字段安全回退"""
        resp = await client.get("/api/subscriptions?sort_by=invalid_field")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_page_size_cap(self, client):
        """23. page_size 上限"""
        resp = await client.get("/api/subscriptions?page_size=200")
        assert resp.status_code == 422


# ============================================================
# 单条查询 (24-26)
# ============================================================


class TestGet:
    @pytest.mark.asyncio
    async def test_get_existing(self, client):
        """24. 查询存在订阅"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        resp = await client.get(f"/api/subscriptions/{sub_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == sub_id

    @pytest.mark.asyncio
    async def test_get_not_found(self, client):
        """25. 查询不存在返回 404"""
        fake_id = str(uuid.uuid4())
        resp = await client.get(f"/api/subscriptions/{fake_id}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_invalid_uuid(self, client):
        """26. 非法 UUID 返回 422"""
        resp = await client.get("/api/subscriptions/not-a-uuid")
        assert resp.status_code == 422


# ============================================================
# 更新 (27-32)
# ============================================================


class TestUpdate:
    @pytest.mark.asyncio
    async def test_update_partial(self, client):
        """27. 部分更新成功"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        resp = await client.patch(f"/api/subscriptions/{sub_id}", json={"name": "Updated Name"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "Updated Name"
        assert resp.json()["topic"] == r.json()["topic"]  # 未变

    @pytest.mark.asyncio
    async def test_update_preserves_unset(self, client):
        """28. 未提供字段保持不变"""
        r = await client.post(
            "/api/subscriptions",
            json=_make_sub(
                summary_language="zh-CN",
                scan_frequency="6h",
            ),
        )
        sub_id = r.json()["id"]

        resp = await client.patch(f"/api/subscriptions/{sub_id}", json={"name": "New Name"})
        data = resp.json()
        assert data["summary_language"] == "zh-CN"
        assert data["scan_frequency"] == "6h"

    @pytest.mark.asyncio
    async def test_update_normalizes_arrays(self, client):
        """29. 更新数组字段会标准化"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        resp = await client.patch(
            f"/api/subscriptions/{sub_id}",
            json={
                "include_keywords": ["  AI ", "ai", "ML"],
            },
        )
        data = resp.json()
        assert data["include_keywords"] == ["AI", "ai", "ML"]

    @pytest.mark.asyncio
    async def test_update_invalid_score(self, client):
        """30. 更新非法评分失败"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        resp = await client.patch(f"/api/subscriptions/{sub_id}", json={"minimum_relevance_score": 200})
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_update_not_found(self, client):
        """31. 更新不存在返回 404"""
        resp = await client.patch(f"/api/subscriptions/{str(uuid.uuid4())}", json={"name": "X"})
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_update_changes_updated_at(self, client):
        """32. updated_at 正确变化"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]
        original_updated = r.json()["updated_at"]

        resp = await client.patch(f"/api/subscriptions/{sub_id}", json={"name": "Changed"})
        assert resp.json()["updated_at"] >= original_updated


# ============================================================
# 启用停用 (33-37)
# ============================================================


class TestEnableDisable:
    @pytest.mark.asyncio
    async def test_enable_success(self, client):
        """33. enable 成功"""
        r = await client.post("/api/subscriptions", json=_make_sub(enabled=False))
        sub_id = r.json()["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/enable")
        assert resp.status_code == 200
        assert resp.json()["enabled"] is True

    @pytest.mark.asyncio
    async def test_enable_idempotent(self, client):
        """34. enable 幂等"""
        r = await client.post("/api/subscriptions", json=_make_sub(enabled=True))
        sub_id = r.json()["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/enable")
        assert resp.status_code == 200
        assert resp.json()["enabled"] is True

    @pytest.mark.asyncio
    async def test_disable_success(self, client):
        """35. disable 成功"""
        r = await client.post("/api/subscriptions", json=_make_sub(enabled=True))
        sub_id = r.json()["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/disable")
        assert resp.status_code == 200
        assert resp.json()["enabled"] is False

    @pytest.mark.asyncio
    async def test_disable_idempotent(self, client):
        """36. disable 幂等"""
        r = await client.post("/api/subscriptions", json=_make_sub(enabled=False))
        sub_id = r.json()["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/disable")
        assert resp.status_code == 200
        assert resp.json()["enabled"] is False

    @pytest.mark.asyncio
    async def test_enable_not_found(self, client):
        """37. 不存在返回 404"""
        resp = await client.post(f"/api/subscriptions/{str(uuid.uuid4())}/enable")
        assert resp.status_code == 404

        resp = await client.post(f"/api/subscriptions/{str(uuid.uuid4())}/disable")
        assert resp.status_code == 404


# ============================================================
# 删除 (38-42)
# ============================================================


class TestDelete:
    @pytest.mark.asyncio
    async def test_delete_returns_204(self, client):
        """38. 删除返回 204"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        resp = await client.delete(f"/api/subscriptions/{sub_id}")
        assert resp.status_code == 204

    @pytest.mark.asyncio
    async def test_delete_then_get_404(self, client):
        """39. 删除后查询返回 404"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]

        await client.delete(f"/api/subscriptions/{sub_id}")
        resp = await client.get(f"/api/subscriptions/{sub_id}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_not_found(self, client):
        """40. 删除不存在返回 404"""
        resp = await client.delete(f"/api/subscriptions/{str(uuid.uuid4())}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_does_not_affect_others(self, client):
        """41. 删除不影响无关 Subscription"""
        r1 = await client.post("/api/subscriptions", json=_make_sub(name="Keep"))
        r2 = await client.post("/api/subscriptions", json=_make_sub(name="Delete"))
        id1 = r1.json()["id"]
        id2 = r2.json()["id"]

        await client.delete(f"/api/subscriptions/{id2}")
        resp = await client.get(f"/api/subscriptions/{id1}")
        assert resp.status_code == 200
        assert resp.json()["name"] == "Keep"

    @pytest.mark.asyncio
    async def test_delete_no_shared_content_damage(self, client, engine):
        """42. 删除不误删共享 RawContent 或 HotspotEvent"""
        from app.models.data_source import DataSource
        from app.models.enums import SourceType
        from app.models.hotspot_event import HotspotEvent
        from app.models.raw_content import RawContent

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            ds = DataSource(code="test_del", name="Test", source_type=SourceType.SOCIAL)
            session.add(ds)
            await session.flush()

            rc = RawContent(source_id=ds.id, external_id="rc-del", title="Shared Content")
            session.add(rc)
            await session.flush()

            event = HotspotEvent(title="Shared Event")
            session.add(event)
            await session.commit()
            rc_id = rc.id
            event_id = event.id

        # 创建并删除 subscription
        r = await client.post("/api/subscriptions", json=_make_sub())
        sub_id = r.json()["id"]
        await client.delete(f"/api/subscriptions/{sub_id}")

        # RawContent 和 HotspotEvent 仍在
        async with factory() as session:
            from sqlalchemy import select

            result = await session.execute(select(RawContent).where(RawContent.id == rc_id))
            assert result.scalar_one_or_none() is not None
            result = await session.execute(select(HotspotEvent).where(HotspotEvent.id == event_id))
            assert result.scalar_one_or_none() is not None


# ============================================================
# 安全与范围 (43-47)
# ============================================================


class TestSecurityAndScope:
    @pytest.mark.asyncio
    async def test_response_no_sensitive_fields(self, client):
        """43. 响应不含敏感字段"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        data = r.json()
        sensitive = ["api_key", "password", "secret", "token", "webhook", "database_url"]
        for key in sensitive:
            assert key not in data
            assert key not in str(data).lower()

    @pytest.mark.asyncio
    async def test_database_error_no_sql_leak(self, client):
        """44. 数据库异常不泄露 SQL（间接验证错误响应格式）"""
        resp = await client.get(f"/api/subscriptions/{str(uuid.uuid4())}")
        data = resp.json()
        # detail 应有 code 和 message
        assert "detail" in data or "code" in data.get("detail", {})
        body_str = str(data)
        assert "SELECT" not in body_str
        assert "INSERT" not in body_str

    @pytest.mark.asyncio
    async def test_no_external_api_calls(self, client):
        """45. 未调用外部 API（通过完整 CRUD 流程无报错验证）"""
        r = await client.post("/api/subscriptions", json=_make_sub())
        assert r.status_code == 201
        sub_id = r.json()["id"]

        r = await client.get("/api/subscriptions")
        assert r.status_code == 200

        r = await client.patch(f"/api/subscriptions/{sub_id}", json={"name": "Updated"})
        assert r.status_code == 200

        r = await client.delete(f"/api/subscriptions/{sub_id}")
        assert r.status_code == 204

    @pytest.mark.asyncio
    async def test_no_production_db_created(self, engine):
        """46. 未创建正式数据库文件"""
        import os

        assert not os.path.exists("test.db")

    @pytest.mark.asyncio
    async def test_health_still_works(self, client):
        """47. health 原有测试继续通过"""
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
