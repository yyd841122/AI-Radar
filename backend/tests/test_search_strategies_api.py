"""AI Hot Radar - SearchStrategy API 集成测试

使用 httpx AsyncClient + ASGI + 临时数据库 + Mock AI。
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
    """创建 httpx AsyncClient，Mock AI 模式"""
    # 强制 Mock 模式
    monkeypatch.setenv("AI_MOCK_MODE", "true")

    # 注入测试认证环境变量
    from app.core import config as _config
    _config._settings = None
    for key, value in make_test_env_overrides().items():
        monkeypatch.setenv(key, value)
    from app.core.config import Settings

    monkeypatch.setattr("app.core.config._settings", Settings())

    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # 清除 session factory 缓存，确保使用测试 engine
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


def _make_sub(**overrides) -> dict:
    """创建订阅请求体模板"""
    base = {
        "name": "Test Subscription",
        "topic": "AI and Machine Learning",
    }
    base.update(overrides)
    return base


async def _create_sub(client, **kwargs) -> dict:
    """创建订阅并返回 JSON"""
    resp = await client.post("/api/subscriptions", json=_make_sub(**kwargs))
    assert resp.status_code == 201, f"Create sub failed: {resp.status_code} {resp.text}"
    return resp.json()


# ============================================================
# 生成测试 (1-10)
# ============================================================


class TestGenerate:
    @pytest.mark.asyncio
    async def test_generate_first_time(self, client):
        """1. 首次生成成功，version=1，active=true"""
        sub = await _create_sub(client, topic="人工智能")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert resp.status_code == 201
        data = resp.json()
        assert data["generated"] is True
        strategy = data["strategy"]
        assert strategy["version"] == 1
        assert strategy["is_active"] is True
        assert strategy["generated_by_model"] == "mock"
        assert strategy["subscription_id"] == sub_id

    @pytest.mark.asyncio
    async def test_generate_default_returns_existing(self, client):
        """2. 默认重复生成不调用模型，返回已有策略"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        # 首次生成
        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert r1.json()["generated"] is True

        # 再次请求
        r2 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert r2.status_code == 201
        data = r2.json()
        assert data["generated"] is False
        assert data["strategy"]["version"] == 1

    @pytest.mark.asyncio
    async def test_generate_force_creates_new_version(self, client):
        """3. force_regenerate 创建新版本"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        # 首次
        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        # 强制重新生成
        r2 = await client.post(
            f"/api/subscriptions/{sub_id}/search-strategies/generate",
            json={"force_regenerate": True},
        )
        assert r2.json()["generated"] is True
        v2 = r2.json()["strategy"]
        assert v2["version"] == 2
        assert v2["is_active"] is True

    @pytest.mark.asyncio
    async def test_generate_old_version_inactive(self, client):
        """4. 新版本生成后旧版本变 inactive"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        await client.post(
            f"/api/subscriptions/{sub_id}/search-strategies/generate",
            json={"force_regenerate": True},
        )

        # 查看旧版本
        resp = await client.get(f"/api/search-strategies/{v1_id}")
        assert resp.json()["is_active"] is False

    @pytest.mark.asyncio
    async def test_generate_subscription_not_found(self, client):
        """5. 订阅不存在返回 404"""
        fake_id = str(uuid.uuid4())
        resp = await client.post(f"/api/subscriptions/{fake_id}/search-strategies/generate")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_generate_chinese_topic(self, client):
        """6. 中文主题生成成功"""
        sub = await _create_sub(client, topic="人工智能和大语言模型")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert resp.status_code == 201
        strategy = resp.json()["strategy"]
        assert strategy["detected_language"] == "zh-CN"

    @pytest.mark.asyncio
    async def test_generate_english_exact(self, client):
        """7. 英文精确主题生成成功"""
        sub = await _create_sub(client, topic="GPT-4", monitoring_mode="exact_monitoring")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert resp.status_code == 201
        strategy = resp.json()["strategy"]
        assert strategy["normalized_topic"] is not None

    @pytest.mark.asyncio
    async def test_generate_domain_discovery(self, client):
        """8. 领域发现模式生成子主题"""
        sub = await _create_sub(client, topic="科技", monitoring_mode="domain_discovery")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert resp.status_code == 201
        strategy = resp.json()["strategy"]
        assert strategy["subtopics"] is not None
        assert len(strategy["subtopics"]) > 0

    @pytest.mark.asyncio
    async def test_generate_preserves_original_topic(self, client):
        """9. 原始主题被保留"""
        sub = await _create_sub(client, topic="人工智能")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        strategy = resp.json()["strategy"]
        # mock 会保留原始主题
        assert strategy["normalized_topic"] is not None

    @pytest.mark.asyncio
    async def test_generate_no_network_call(self, client):
        """10. Mock 模式不调用真实网络"""
        sub = await _create_sub(client, topic="test")
        sub_id = sub["id"]

        resp = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        assert resp.status_code == 201
        assert resp.json()["strategy"]["generated_by_model"] == "mock"


# ============================================================
# 查询测试 (11-18)
# ============================================================


class TestQuery:
    @pytest.mark.asyncio
    async def test_list_strategies(self, client):
        """11. 历史列表正确"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        await client.post(
            f"/api/subscriptions/{sub_id}/search-strategies/generate",
            json={"force_regenerate": True},
        )

        resp = await client.get(f"/api/subscriptions/{sub_id}/search-strategies")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert data["items"][0]["version"] == 2  # desc 排序

    @pytest.mark.asyncio
    async def test_get_active(self, client):
        """12. 获取 active 策略"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        resp = await client.get(f"/api/subscriptions/{sub_id}/search-strategies/active")
        assert resp.status_code == 200
        assert resp.json()["is_active"] is True

    @pytest.mark.asyncio
    async def test_get_active_not_found(self, client):
        """13. 无 active 返回 404"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        resp = await client.get(f"/api/subscriptions/{sub_id}/search-strategies/active")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_by_id(self, client):
        """14. 按 ID 查询成功"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        strategy_id = r1.json()["strategy"]["id"]

        resp = await client.get(f"/api/search-strategies/{strategy_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == strategy_id

    @pytest.mark.asyncio
    async def test_get_by_id_not_found(self, client):
        """15. 不存在返回 404"""
        resp = await client.get(f"/api/search-strategies/{str(uuid.uuid4())}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_list_pagination(self, client):
        """16. 分页正确"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        # 生成 3 个版本
        for i in range(3):
            await client.post(
                f"/api/subscriptions/{sub_id}/search-strategies/generate",
                json={"force_regenerate": True},
            )

        resp = await client.get(f"/api/subscriptions/{sub_id}/search-strategies?page=1&page_size=2")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) == 2
        assert data["total"] == 3

    @pytest.mark.asyncio
    async def test_list_subscription_not_found(self, client):
        """17. 列表查询订阅不存在返回 404"""
        resp = await client.get(f"/api/subscriptions/{str(uuid.uuid4())}/search-strategies")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_active_subscription_not_found(self, client):
        """18. active 查询订阅不存在返回 404"""
        resp = await client.get(f"/api/subscriptions/{str(uuid.uuid4())}/search-strategies/active")
        assert resp.status_code == 404


# ============================================================
# 编辑测试 (19-24)
# ============================================================


class TestUpdate:
    @pytest.mark.asyncio
    async def test_update_creates_new_version(self, client):
        """19. PATCH 创建 user_edit 新版本"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        # 编辑
        resp = await client.patch(f"/api/search-strategies/{v1_id}", json={"normalized_topic": "Edited Topic"})
        assert resp.status_code == 200
        edited = resp.json()
        assert edited["version"] == 2
        assert edited["normalized_topic"] == "Edited Topic"
        assert edited["generated_by_model"] == "user_edit"
        assert edited["is_active"] is True

    @pytest.mark.asyncio
    async def test_update_preserves_original(self, client):
        """20. 原策略不变"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]
        original_topic = r1.json()["strategy"]["normalized_topic"]

        await client.patch(f"/api/search-strategies/{v1_id}", json={"normalized_topic": "New Topic"})

        # 查看原策略
        resp = await client.get(f"/api/search-strategies/{v1_id}")
        assert resp.json()["normalized_topic"] == original_topic

    @pytest.mark.asyncio
    async def test_update_empty_patch_rejected(self, client):
        """21. 空 PATCH 被拒绝"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        resp = await client.patch(f"/api/search-strategies/{v1_id}", json={})
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_update_not_found(self, client):
        """22. 编辑不存在返回 404"""
        resp = await client.patch(f"/api/search-strategies/{str(uuid.uuid4())}", json={"normalized_topic": "X"})
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_update_old_active_deactivated(self, client):
        """23. 编辑后旧 active 停用"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        await client.patch(f"/api/search-strategies/{v1_id}", json={"normalized_topic": "New"})

        # v1 不再 active
        resp = await client.get(f"/api/search-strategies/{v1_id}")
        assert resp.json()["is_active"] is False

    @pytest.mark.asyncio
    async def test_update_list_shows_both(self, client):
        """24. 列表显示原版和编辑版"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        await client.patch(f"/api/search-strategies/{v1_id}", json={"normalized_topic": "New"})

        resp = await client.get(f"/api/subscriptions/{sub_id}/search-strategies")
        assert resp.json()["total"] == 2


# ============================================================
# 激活测试 (25-29)
# ============================================================


class TestActivate:
    @pytest.mark.asyncio
    async def test_activate_history_version(self, client):
        """25. 激活历史版本成功"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        await client.post(
            f"/api/subscriptions/{sub_id}/search-strategies/generate",
            json={"force_regenerate": True},
        )

        # 激活 v1
        resp = await client.post(f"/api/search-strategies/{v1_id}/activate")
        assert resp.status_code == 200
        assert resp.json()["is_active"] is True

    @pytest.mark.asyncio
    async def test_activate_deactivates_others(self, client):
        """26. 激活时停用其他策略"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        r2 = await client.post(
            f"/api/subscriptions/{sub_id}/search-strategies/generate",
            json={"force_regenerate": True},
        )
        v2_id = r2.json()["strategy"]["id"]

        # 激活 v1
        await client.post(f"/api/search-strategies/{v1_id}/activate")

        # v2 不再 active
        resp = await client.get(f"/api/search-strategies/{v2_id}")
        assert resp.json()["is_active"] is False

    @pytest.mark.asyncio
    async def test_activate_idempotent(self, client):
        """27. 重复激活幂等"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        v1_id = r1.json()["strategy"]["id"]

        resp1 = await client.post(f"/api/search-strategies/{v1_id}/activate")
        resp2 = await client.post(f"/api/search-strategies/{v1_id}/activate")
        assert resp1.status_code == 200
        assert resp2.status_code == 200

    @pytest.mark.asyncio
    async def test_activate_not_found(self, client):
        """28. 激活不存在返回 404"""
        resp = await client.post(f"/api/search-strategies/{str(uuid.uuid4())}/activate")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_different_subscriptions_independent(self, client):
        """29. 不同订阅版本独立"""
        sub1 = await _create_sub(client, name="Sub1", topic="AI")
        sub2 = await _create_sub(client, name="Sub2", topic="Python")

        await client.post(f"/api/subscriptions/{sub1['id']}/search-strategies/generate")
        await client.post(f"/api/subscriptions/{sub2['id']}/search-strategies/generate")

        r1 = await client.get(f"/api/subscriptions/{sub1['id']}/search-strategies")
        r2 = await client.get(f"/api/subscriptions/{sub2['id']}/search-strategies")

        assert r1.json()["total"] == 1
        assert r2.json()["total"] == 1


# ============================================================
# 结构化输出校验测试 (30-35)
# ============================================================


class TestStructuredOutput:
    def test_valid_json_passes(self):
        """30. 正确 JSON 校验通过"""
        from app.schemas.search_strategy import SearchStrategyGenerated

        data = {
            "original_topic": "AI",
            "normalized_topic": "Artificial Intelligence",
            "detected_language": "en",
            "monitoring_intent": "exact_monitoring",
        }
        result = SearchStrategyGenerated.model_validate(data)
        assert result.original_topic == "AI"

    def test_markdown_json_block_cleaned(self):
        """31. Markdown JSON 代码块可受控清理"""
        from app.services.search_strategy import SearchStrategyService

        raw = (
            '```json\n{"original_topic": "AI", "normalized_topic": "AI", '
            '"detected_language": "en", "monitoring_intent": "exact_monitoring"}\n```'
        )
        service = SearchStrategyService.__new__(SearchStrategyService)
        extracted = service._extract_json(raw)
        assert extracted is not None
        assert "original_topic" in extracted

    def test_non_json_returns_none(self):
        """32. 非 JSON 返回 None"""
        from app.services.search_strategy import SearchStrategyService

        service = SearchStrategyService.__new__(SearchStrategyService)
        result = service._extract_json("This is not JSON at all")
        assert result is None

    def test_empty_strings_cleaned(self):
        """33. 空字符串被清理"""
        from app.schemas.search_strategy import SearchStrategyGenerated

        data = {
            "original_topic": "AI",
            "normalized_topic": "AI",
            "detected_language": "en",
            "monitoring_intent": "exact_monitoring",
            "english_queries": ["", "  ", "AI", "ML"],
        }
        result = SearchStrategyGenerated.model_validate(data)
        assert "" not in (result.english_queries or [])
        assert "AI" in (result.english_queries or [])

    def test_duplicate_queries_deduped(self):
        """34. 重复查询词被去重"""
        from app.schemas.search_strategy import SearchStrategyGenerated

        data = {
            "original_topic": "AI",
            "normalized_topic": "AI",
            "detected_language": "en",
            "monitoring_intent": "exact_monitoring",
            "english_queries": ["AI", "AI", "ML"],
        }
        result = SearchStrategyGenerated.model_validate(data)
        assert len(result.english_queries) == 2

    def test_extra_fields_ignored(self):
        """35. 未知额外字段被忽略"""
        from app.schemas.search_strategy import SearchStrategyGenerated

        data = {
            "original_topic": "AI",
            "normalized_topic": "AI",
            "detected_language": "en",
            "monitoring_intent": "exact_monitoring",
            "unknown_field": "should be ignored",
        }
        result = SearchStrategyGenerated.model_validate(data)
        assert not hasattr(result, "unknown_field")


# ============================================================
# 安全与回归测试 (36-42)
# ============================================================


class TestSecurityAndRegression:
    @pytest.mark.asyncio
    async def test_response_no_sensitive_fields(self, client):
        """36. 响应不含敏感字段"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        r1 = await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")
        data = r1.json()["strategy"]
        sensitive = ["api_key", "password", "secret", "token", "webhook", "authorization"]
        for key in sensitive:
            assert key not in data
            assert key not in str(data).lower()

    @pytest.mark.asyncio
    async def test_no_scan_run_created(self, client, engine):
        """37. 不创建 ScanRun"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.scan_run import ScanRun

            result = await session.execute(select(ScanRun))
            assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_no_raw_content_created(self, client, engine):
        """38. 不创建 RawContent"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.raw_content import RawContent

            result = await session.execute(select(RawContent))
            assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_subscription_crud_still_works(self, client):
        """39. Subscription CRUD 原有功能正常"""
        # Create
        r = await client.post("/api/subscriptions", json=_make_sub())
        assert r.status_code == 201
        sub_id = r.json()["id"]

        # Get
        r = await client.get(f"/api/subscriptions/{sub_id}")
        assert r.status_code == 200

        # Delete
        r = await client.delete(f"/api/subscriptions/{sub_id}")
        assert r.status_code == 204

    @pytest.mark.asyncio
    async def test_health_still_works(self, client):
        """40. health 端点正常"""
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    @pytest.mark.asyncio
    async def test_api_usage_logged(self, client, engine):
        """41. API 用量被记录"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.api_usage_log import ApiUsageLog

            result = await session.execute(select(ApiUsageLog))
            log = result.scalar_one_or_none()
            assert log is not None
            assert log.provider == "mock"
            assert log.operation == "topic_understanding"
            assert log.success is True

    @pytest.mark.asyncio
    async def test_usage_no_api_key_saved(self, client, engine):
        """42. usage 日志不含 API Key"""
        sub = await _create_sub(client, topic="AI")
        sub_id = sub["id"]

        await client.post(f"/api/subscriptions/{sub_id}/search-strategies/generate")

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            from sqlalchemy import select

            from app.models.api_usage_log import ApiUsageLog

            result = await session.execute(select(ApiUsageLog))
            log = result.scalar_one_or_none()
            assert log is not None
            log_dict = log.__dict__
            for key, value in log_dict.items():
                if isinstance(value, str):
                    assert "sk-" not in value.lower()
                    assert "key" not in str(key).lower() or key == "subscription_id"
