"""AI Hot Radar - Data Sources API Tests

使用 httpx AsyncClient + ASGI 传输，不污染正式数据库。
"""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid import UUID

import app.models  # noqa: F401 — ensure models registered with Base.metadata before create_all
from app.db.base import Base
from app.models.data_source import DataSource
from app.models.enums import SourceType
from app.repositories.data_source import DataSourceRepository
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
    """创建 httpx AsyncClient，使用独立 Session 工厂

    行为与生产环境 ``app.db.session.get_db`` 完全一致：不在请求结束时自动 commit，
    仅在异常时 rollback。这样新持久化测试可以验证 API 层是否真的在写接口内 commit。
    """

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


@pytest_asyncio.fixture
async def fresh_session(engine) -> AsyncSession:
    """用于断言真实持久化的新 session 工厂。

    该 session 在每个用例中独立创建，确保 API 写入后从全新连接读取。
    """
    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with test_session_factory() as session:
        return session


@pytest_asyncio.fixture
async def db_session(engine) -> AsyncSession:
    """创建测试数据库会话"""
    test_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with test_session_factory() as session:
        return session


@pytest_asyncio.fixture
async def ds_repo(db_session: AsyncSession):
    """创建 DataSource Repository"""
    return DataSourceRepository(db_session)


@pytest_asyncio.fixture
async def sample_rss_source(db_session: AsyncSession, ds_repo) -> DataSource:
    """创建示例 RSS 数据源"""
    ds = DataSource(
        code="rss",
        name="Tech News RSS",
        source_type=SourceType.NEWS,
        enabled=True,
        trust_level=70,
        requires_api_key=False,
        configuration={
            "feed_urls": ["https://example.com/feed.xml"],
            "official": True,
        },
    )
    return await ds_repo.create(ds)


@pytest_asyncio.fixture
async def sample_hn_source(db_session: AsyncSession, ds_repo) -> DataSource:
    """创建示例 Hacker News 数据源"""
    ds = DataSource(
        code="hackernews",
        name="Hacker News",
        source_type=SourceType.FORUM,
        enabled=True,
        trust_level=80,
        requires_api_key=False,
        configuration={"tags": ["story"], "minimum_points": 10},
    )
    return await ds_repo.create(ds)


@pytest_asyncio.fixture
async def sample_twitter_source(db_session: AsyncSession, ds_repo) -> DataSource:
    """创建示例 Twitter 数据源"""
    ds = DataSource(
        code="twitter",
        name="Twitter Feed",
        source_type=SourceType.SOCIAL,
        enabled=False,
        trust_level=60,
        requires_api_key=True,
        configuration={"api_key_configured": True},
    )
    return await ds_repo.create(ds)


class TestListDataSources:
    """测试获取数据源列表"""

    @pytest.mark.asyncio
    async def test_list_empty(self, client: AsyncClient):
        """空列表返回"""
        response = await client.get("/api/data-sources")
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "total" in data
        assert data["items"] == []
        assert data["total"] == 0

    @pytest.mark.asyncio
    async def test_list_with_sources(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
        sample_hn_source: DataSource,
    ):
        """返回数据源列表"""
        response = await client.get("/api/data-sources")
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 2
        assert data["total"] == 2

        # 验证敏感字段不泄露
        for item in data["items"]:
            assert "api_key" not in item.get("configuration_summary", "")
            assert "***MASKED***" not in str(item)


class TestGetDataSource:
    """测试获取单个数据源"""

    @pytest.mark.asyncio
    async def test_get_existing(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
    ):
        """获取已存在的数据源"""
        response = await client.get(f"/api/data-sources/{sample_rss_source.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["code"] == "rss"
        assert data["name"] == "Tech News RSS"
        assert data["source_type"] == "news"
        assert data["enabled"] is True

    @pytest.mark.asyncio
    async def test_get_nonexistent(self, client: AsyncClient):
        """获取不存在的数据源"""
        fake_id = "00000000-0000-0000-0000-000000000000"
        response = await client.get(f"/api/data-sources/{fake_id}")
        assert response.status_code == 404


class TestCreateDataSource:
    """测试创建数据源"""

    @pytest.mark.asyncio
    async def test_create_rss_source(self, client: AsyncClient):
        """创建 RSS 数据源"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "rss",
                "name": "My RSS Feed",
                "source_type": "news",
                "enabled": True,
                "trust_level": 50,
                "configuration": {
                    "feed_urls": ["https://blog.example.com/feed.xml"],
                    "official": False,
                },
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "rss"
        assert data["name"] == "My RSS Feed"
        assert data["source_type"] == "news"

    @pytest.mark.asyncio
    async def test_create_hackernews_source(self, client: AsyncClient):
        """创建 Hacker News 数据源"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "hackernews",
                "name": "My HN Source",
                "source_type": "forum",
                "enabled": True,
                "configuration": {
                    "tags": ["story", "ask_hn"],
                    "minimum_points": 5,
                },
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "hackernews"

    @pytest.mark.asyncio
    async def test_create_duplicate_code(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
    ):
        """创建重复 code 的数据源"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "rss",
                "name": "Another RSS",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert response.status_code == 409

    @pytest.mark.asyncio
    async def test_create_invalid_type(self, client: AsyncClient):
        """创建无效类型的数据源"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "invalid_source",
                "name": "Invalid Source",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert response.status_code == 400


class TestUpdateDataSource:
    """测试更新数据源"""

    @pytest.mark.asyncio
    async def test_update_name(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
    ):
        """更新数据源名称"""
        response = await client.put(
            f"/api/data-sources/{sample_rss_source.id}",
            json={"name": "Updated RSS Name"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Updated RSS Name"

    @pytest.mark.asyncio
    async def test_update_configuration(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
    ):
        """更新数据源配置"""
        response = await client.put(
            f"/api/data-sources/{sample_rss_source.id}",
            json={
                "configuration": {
                    "feed_urls": [
                        "https://new.example.com/feed.xml",
                        "https://another.example.com/feed.xml",
                    ],
                    "official": False,
                }
            },
        )
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_update_nonexistent(self, client: AsyncClient):
        """更新不存在的数据源"""
        fake_id = "00000000-0000-0000-0000-000000000000"
        response = await client.put(
            f"/api/data-sources/{fake_id}", json={"name": "Test"}
        )
        assert response.status_code == 404


class TestToggleDataSource:
    """测试启用/停用数据源"""

    @pytest.mark.asyncio
    async def test_disable_source(
        self,
        client: AsyncClient,
        sample_rss_source: DataSource,
    ):
        """停用数据源"""
        response = await client.patch(
            f"/api/data-sources/{sample_rss_source.id}/toggle?enabled=false"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is False

    @pytest.mark.asyncio
    async def test_enable_source(
        self,
        client: AsyncClient,
        sample_twitter_source: DataSource,
    ):
        """启用数据源"""
        response = await client.patch(
            f"/api/data-sources/{sample_twitter_source.id}/toggle?enabled=true"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is True


class TestDeleteDataSource:
    """测试删除数据源"""

    @pytest.mark.asyncio
    async def test_delete_existing(
        self,
        client: AsyncClient,
        sample_hn_source: DataSource,
    ):
        """删除已存在的数据源"""
        response = await client.delete(
            f"/api/data-sources/{sample_hn_source.id}"
        )
        assert response.status_code == 204

        # 验证已删除
        get_response = await client.get(
            f"/api/data-sources/{sample_hn_source.id}"
        )
        assert get_response.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, client: AsyncClient):
        """删除不存在的数据源"""
        fake_id = "00000000-0000-0000-0000-000000000000"
        response = await client.delete(f"/api/data-sources/{fake_id}")
        assert response.status_code == 404


class TestSensitiveFields:
    """测试敏感字段脱敏"""

    @pytest.mark.asyncio
    async def test_api_key_not_exposed(
        self,
        client: AsyncClient,
        sample_twitter_source: DataSource,
    ):
        """API Key 不暴露原文"""
        response = await client.get(f"/api/data-sources/{sample_twitter_source.id}")
        assert response.status_code == 200
        data = response.json()

        # 配置中不应有真实 API key
        config = data.get("configuration") or {}
        # 确保没有真实的 API key 值（如 sk- 开头的）
        assert "sk-" not in str(config)
        # api_key_configured 只是标记字段，不是敏感信息

    @pytest.mark.asyncio
    async def test_list_masked_fields(
        self,
        client: AsyncClient,
        sample_twitter_source: DataSource,
    ):
        """列表返回脱敏字段"""
        response = await client.get("/api/data-sources")
        assert response.status_code == 200
        data = response.json()

        for item in data["items"]:
            assert "has_api_key_configured" in item
            assert "configuration_summary" in item


class TestSuffixCodeSupport:
    """测试带后缀 code 的数据源（前端生成唯一 code 的场景）"""

    @pytest.mark.asyncio
    async def test_create_rss_with_suffix_code(self, client: AsyncClient):
        """创建带后缀的 RSS 数据源代码"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_abc12345",
                "name": "RSS With Suffix",
                "source_type": "news",
                "enabled": True,
                "configuration": {
                    "feed_urls": ["https://example.com/feed.xml"],
                },
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "rss_abc12345"
        assert data["name"] == "RSS With Suffix"

    @pytest.mark.asyncio
    async def test_create_multiple_rss_with_unique_codes(self, client: AsyncClient):
        """创建多个 RSS 数据源，使用唯一 code"""
        codes = ["rss_aaaa1111", "rss_bbbb2222", "rss_cccc3333"]
        created_ids = []

        for code in codes:
            response = await client.post(
                "/api/data-sources",
                json={
                    "code": code,
                    "name": f"RSS {code}",
                    "source_type": "news",
                    "enabled": True,
                    "configuration": {
                        "feed_urls": [f"https://{code}.com/feed.xml"],
                    },
                },
            )
            assert response.status_code == 201
            data = response.json()
            assert data["code"] == code
            created_ids.append(data["id"])

        # 验证所有数据源都能被列出
        list_response = await client.get("/api/data-sources")
        assert list_response.status_code == 200
        list_data = list_response.json()
        assert list_data["total"] == 3

        # 验证每个数据源都能被单独获取
        for ds_id in created_ids:
            get_response = await client.get(f"/api/data-sources/{ds_id}")
            assert get_response.status_code == 200

    @pytest.mark.asyncio
    async def test_create_hackernews_with_suffix_code(self, client: AsyncClient):
        """创建带后缀的 HackerNews 数据源代码"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "hackernews_xyz999",
                "name": "HN With Suffix",
                "source_type": "forum",
                "enabled": True,
                "configuration": {
                    "tags": ["story", "ask_hn"],
                },
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "hackernews_xyz999"

    @pytest.mark.asyncio
    async def test_create_duplicate_suffix_code(
        self,
        client: AsyncClient,
    ):
        """创建重复的带后缀 code 应该失败"""
        # 创建第一个
        response1 = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_unique123",
                "name": "First RSS",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert response1.status_code == 201

        # 尝试创建相同的 code
        response2 = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_unique123",
                "name": "Second RSS",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert response2.status_code == 409

    @pytest.mark.asyncio
    async def test_invalid_suffix_code_rejected(self, client: AsyncClient):
        """无效的后缀 code（不以已注册类型开头）应该被拒绝"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "invalid_12345",
                "name": "Invalid Code",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert response.status_code == 400


class TestPersistenceWithNewSession:
    """使用全新的 session 验证 DataSource API 的真实事务持久化。

    这些测试不依赖 ``client`` fixture 自动 commit。每个用例在 API 写操作结束后
    打开一个独立 session，确认数据已真正落库，从而避免被 session 缓存掩盖 commit 缺失。
    """

    @pytest.mark.asyncio
    async def test_create_persists_in_new_session(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """创建 RSS 数据源后，新 session 重新查询仍能读到记录。"""
        response = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_persist1",
                "name": "Persist RSS One",
                "source_type": "news",
                "enabled": True,
                "configuration": {"feed_urls": ["https://example.com/a.xml"]},
            },
        )
        assert response.status_code == 201
        created_id = response.json()["id"]

        # 用全新 session 重新查询
        repo = DataSourceRepository(fresh_session)
        found = await repo.get_by_id(UUID(created_id))
        assert found is not None
        assert found.name == "Persist RSS One"
        assert found.code == "rss_persist1"
        assert found.enabled is True

    @pytest.mark.asyncio
    async def test_update_persists_in_new_session(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """更新名称后，新 session 读到新名称（不能只在原 session 缓存中）。"""
        # 先创建
        create_resp = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_persist2",
                "name": "Original Name",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert create_resp.status_code == 201
        source_id = create_resp.json()["id"]

        # 更新
        update_resp = await client.put(
            f"/api/data-sources/{source_id}",
            json={"name": "Updated Name"},
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["name"] == "Updated Name"

        # 新 session 验证
        repo = DataSourceRepository(fresh_session)
        found = await repo.get_by_id(UUID(source_id))
        assert found is not None
        assert found.name == "Updated Name"

    @pytest.mark.asyncio
    async def test_toggle_persists_in_new_session(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """停用后，新 session 读到 enabled=False。"""
        create_resp = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_persist3",
                "name": "Toggle RSS",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert create_resp.status_code == 201
        source_id = create_resp.json()["id"]

        # 停用
        toggle_resp = await client.patch(
            f"/api/data-sources/{source_id}/toggle?enabled=false"
        )
        assert toggle_resp.status_code == 200
        assert toggle_resp.json()["enabled"] is False

        # 新 session 验证
        repo = DataSourceRepository(fresh_session)
        found = await repo.get_by_id(UUID(source_id))
        assert found is not None
        assert found.enabled is False

    @pytest.mark.asyncio
    async def test_delete_persists_in_new_session(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """删除后，新 session 查询返 None。"""
        create_resp = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_persist4",
                "name": "Delete Me",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert create_resp.status_code == 201
        source_id = create_resp.json()["id"]

        delete_resp = await client.delete(f"/api/data-sources/{source_id}")
        assert delete_resp.status_code == 204

        repo = DataSourceRepository(fresh_session)
        found = await repo.get_by_id(UUID(source_id))
        assert found is None

    @pytest.mark.asyncio
    async def test_multiple_rss_with_unique_suffix_codes_persist(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """创建两条 RSS（带不同后缀 code）后，新 session 列表两条都在。

        这是 T029.12 浏览器复验 "创建两条 RSS 后刷新仍在" 的后端等价物。
        """
        codes = ["rss_acpt_a1b2", "rss_acpt_c3d4"]
        created_ids: list[str] = []
        for code in codes:
            resp = await client.post(
                "/api/data-sources",
                json={
                    "code": code,
                    "name": f"RSS {code}",
                    "source_type": "news",
                    "enabled": True,
                    "configuration": {"feed_urls": [f"https://{code}.example.com/feed.xml"]},
                },
            )
            assert resp.status_code == 201
            created_ids.append(resp.json()["id"])

        # 用新 session 列出全部
        repo = DataSourceRepository(fresh_session)
        all_sources = await repo.list_all()
        all_codes = {ds.code for ds in all_sources}
        assert "rss_acpt_a1b2" in all_codes
        assert "rss_acpt_c3d4" in all_codes

    @pytest.mark.asyncio
    async def test_disabled_source_kept_in_list_excluded_from_enabled(
        self,
        client: AsyncClient,
        fresh_session: AsyncSession,
    ):
        """停用后：list_all 仍包含，但 list_enabled 不包含。

        这同时验证 toggle 接口的持久化和 repository 的过滤逻辑。
        """
        create_resp = await client.post(
            "/api/data-sources",
            json={
                "code": "rss_persist5",
                "name": "Disabled RSS",
                "source_type": "news",
                "enabled": True,
            },
        )
        assert create_resp.status_code == 201
        source_id = create_resp.json()["id"]

        toggle_resp = await client.patch(
            f"/api/data-sources/{source_id}/toggle?enabled=false"
        )
        assert toggle_resp.status_code == 200

        repo = DataSourceRepository(fresh_session)
        all_sources = await repo.list_all()
        enabled_sources = await repo.list_enabled()

        assert any(ds.id == UUID(source_id) for ds in all_sources)
        assert not any(ds.id == UUID(source_id) for ds in enabled_sources)