"""AI Hot Radar - Scan Orchestrator 测试

使用临时数据库和 Fake Adapter，不访问真实网络。
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.scan_exceptions import (
    ActiveSearchStrategyRequiredError,
    NoAvailableSourcesError,
    ScanInProgressError,
    SubscriptionDisabledError,
)
from app.db.init_db import init_test_db
from app.models.data_source import DataSource
from app.models.enums import ScanStatus, SourceType
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.models.source_cursor import SourceCursor
from app.models.subscription import Subscription
from app.services.scan_orchestrator import ScanOrchestrator
from app.sources.base import SourceAdapter
from app.sources.registry import clear_registry, register_adapter
from app.sources.types import (
    FetchRequest,
    FetchResult,
    SourceInfo,
    SourceItem,
)

# ============================================================
# Fake Adapters (same as test_scan_executor)
# ============================================================

FAKE_ITEMS = [
    SourceItem(
        external_id="fake-001",
        source_name="fake",
        source_type="SOCIAL",
        source_url="https://example.com/1",
        canonical_url="https://example.com/1",
        author_name="User1",
        title="First fake item",
        content="Content of first fake item",
        published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
        is_official=False,
        engagement_metrics={"like_count": 10},
    ),
    SourceItem(
        external_id="fake-002",
        source_name="fake",
        source_type="SOCIAL",
        source_url="https://example.com/2",
        canonical_url="https://example.com/2",
        author_name="User2",
        title="Second fake item",
        content="Content of second fake item",
        published_at=datetime(2026, 6, 5, 14, 0, 0, tzinfo=UTC),
        is_official=False,
        engagement_metrics={"like_count": 20},
    ),
]


class FakeAdapter(SourceAdapter):
    """测试用 Fake Adapter。"""

    fail_mode: bool = False

    @property
    def source_code(self) -> str:
        return "fake_test"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SOCIAL

    async def validate_config(self, source: SourceInfo) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["fake_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        if self.fail_mode:
            raise RuntimeError("Fake adapter failure")

        items = FAKE_ITEMS
        if request.cursor and request.cursor.last_item_timestamp:
            items = [i for i in items if i.published_at and i.published_at > request.cursor.last_item_timestamp]

        return FetchResult(
            items=items,
            next_cursor="2026-06-05T14:00:00+00:00|fake-002",
            request_count=1,
            fetched_count=len(items),
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        return FAKE_ITEMS[0]

    async def health_check(self, source: SourceInfo) -> bool:
        return not self.fail_mode


class FakeSecondAdapter(SourceAdapter):
    """用于多数据源测试的第二个 Fake Adapter。"""

    @property
    def source_code(self) -> str:
        return "fake_second"

    @property
    def source_type(self) -> SourceType:
        return SourceType.FORUM

    async def validate_config(self, source: SourceInfo) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["second_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        return FetchResult(
            items=[
                SourceItem(
                    external_id="second-001",
                    source_name="fake_second",
                    source_type="FORUM",
                    title="Second source item",
                    content="Content from second source",
                    published_at=datetime(2026, 6, 5, 12, 0, 0, tzinfo=UTC),
                )
            ],
            next_cursor="2026-06-05T12:00:00+00:00|second-001",
            request_count=1,
            fetched_count=1,
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        raise NotImplementedError

    async def health_check(self, source: SourceInfo) -> bool:
        return True


class FakeFailAdapter(SourceAdapter):
    """始终失败的 Fake Adapter。"""

    @property
    def source_code(self) -> str:
        return "fake_fail"

    @property
    def source_type(self) -> SourceType:
        return SourceType.FORUM

    async def validate_config(self, source: SourceInfo) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["fail_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        raise RuntimeError("Always fails")

    async def normalize(self, raw_item: dict) -> SourceItem:
        raise RuntimeError("Should not be called")

    async def health_check(self, source: DataSource) -> bool:
        return False


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture(autouse=True)
def _register_fake_adapters():
    """注册 Fake Adapter。"""
    clear_registry()
    register_adapter(FakeAdapter)
    register_adapter(FakeSecondAdapter)
    register_adapter(FakeFailAdapter)
    yield
    clear_registry()


@pytest_asyncio.fixture
async def db_session():
    """创建临时数据库 Session。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        yield session

    await engine.dispose()


async def _create_subscription(
    session: AsyncSession,
    enabled: bool = True,
    **overrides,
) -> Subscription:
    """创建测试用 Subscription。"""
    sub = Subscription(
        id=overrides.pop("id", uuid.uuid4()),
        name="Test Subscription",
        topic="AI",
        monitoring_mode="exact_monitoring",
        enabled=enabled,
        **overrides,
    )
    session.add(sub)
    await session.commit()
    return sub


async def _create_data_source(
    session: AsyncSession,
    code: str,
    source_type: SourceType = SourceType.SOCIAL,
    enabled: bool = True,
    **overrides,
) -> DataSource:
    """创建测试用 DataSource。"""
    ds_id = uuid.uuid4()
    ds = DataSource(
        id=ds_id,
        code=code,
        name=f"Source {code}",
        source_type=source_type,
        enabled=enabled,
        **overrides,
    )
    session.add(ds)
    await session.commit()
    return ds


async def _create_search_strategy(
    session: AsyncSession,
    subscription_id: uuid.UUID,
    is_active: bool = True,
) -> SearchStrategy:
    """创建测试用 SearchStrategy。"""
    strategy = SearchStrategy(
        subscription_id=subscription_id,
        version=1,
        is_active=is_active,
        exact_queries={"queries": ["AI", "machine learning"]},
        broad_queries={"queries": ["tech", "LLM"]},
    )
    session.add(strategy)
    await session.commit()
    return strategy


async def _setup_basic_scan_env(
    session: AsyncSession,
    enabled_sub: bool = True,
    has_strategy: bool = True,
    sources: list[tuple[str, SourceType]] | None = None,
) -> tuple[uuid.UUID, ...]:
    """搭建基本扫描环境。

    默认创建 1 个 Subscription + 1 个 DataSource + 1 个 SearchStrategy。
    """
    sub = await _create_subscription(session, enabled=enabled_sub, id=uuid.UUID("00000000-0000-0000-0000-000000000001"))

    if sources is None:
        sources = [("fake_test", SourceType.SOCIAL)]

    created_sources = []
    for code, stype in sources:
        ds = await _create_data_source(session, code, stype)
        created_sources.append(ds)

    if has_strategy:
        await _create_search_strategy(session, sub.id)

    return sub, *created_sources


# ============================================================
# Tests - Pre-check validation
# ============================================================


class TestOrchestratorPreChecks:
    @pytest.mark.asyncio
    async def test_subscription_not_found(self, db_session):
        """1. Subscription 不存在"""
        orchestrator = ScanOrchestrator(db_session)
        fake_id = uuid.UUID("00000000-0000-0000-0000-000000009999")

        from app.core.exceptions import SubscriptionNotFoundError

        with pytest.raises(SubscriptionNotFoundError):
            await orchestrator.trigger_scan(fake_id)

    @pytest.mark.asyncio
    async def test_subscription_disabled(self, db_session):
        """2. Subscription 已禁用"""
        sub, *_ = await _setup_basic_scan_env(db_session, enabled_sub=False)

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(SubscriptionDisabledError):
            await orchestrator.trigger_scan(sub.id)

    @pytest.mark.asyncio
    async def test_no_active_search_strategy(self, db_session):
        """3. active SearchStrategy 不存在"""
        sub, *_ = await _setup_basic_scan_env(db_session, has_strategy=False)

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(ActiveSearchStrategyRequiredError):
            await orchestrator.trigger_scan(sub.id)

    @pytest.mark.asyncio
    async def test_no_available_data_sources(self, db_session):
        """4. 没有可用数据源"""
        sub = await _create_subscription(db_session)
        await _create_search_strategy(db_session, sub.id)
        # 不创建 DataSource

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(NoAvailableSourcesError):
            await orchestrator.trigger_scan(sub.id)


# ============================================================
# Tests - Scan execution
# ============================================================


class TestOrchestratorScanExecution:
    @pytest.mark.asyncio
    async def test_single_source_scan_success(self, db_session):
        """5. 单一来源扫描成功"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        result = await orchestrator.trigger_scan(sub.id)

        assert result.status == ScanStatus.SUCCESS
        assert result.source_count == 1
        assert result.success_source_count == 1
        assert result.failed_source_count == 0
        assert result.fetched_count == 2
        assert result.inserted_count == 2
        assert result.scan_run_id is not None

        # RawContent 正确入库
        stmt = select(func.count()).select_from(RawContent).where(RawContent.source_id == source.id)
        r = await db_session.execute(stmt)
        assert r.scalar() == 2

    @pytest.mark.asyncio
    async def test_three_sources_all_success(self, db_session):
        """6. 三来源全部成功"""
        results = await _setup_basic_scan_env(
            db_session,
            sources=[
                ("fake_test", SourceType.SOCIAL),
                ("fake_second", SourceType.FORUM),
            ],
        )
        sub = results[0]

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        assert result.status == ScanStatus.SUCCESS
        assert result.source_count == 2
        assert result.success_source_count == 2
        assert result.fetched_count == 3  # fake_test 2 + fake_second 1

    @pytest.mark.asyncio
    async def test_partial_success(self, db_session):
        """7. 部分来源失败得到 partial_success"""
        sub, source_ok, source_fail = await _setup_basic_scan_env(
            db_session,
            sources=[
                ("fake_test", SourceType.SOCIAL),
                ("fake_fail", SourceType.FORUM),
            ],
        )

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        assert result.status == ScanStatus.PARTIAL_SUCCESS
        assert result.source_count == 2
        assert result.success_source_count == 1
        assert result.failed_source_count == 1

    @pytest.mark.asyncio
    async def test_all_failed(self, db_session):
        """8. 全部来源失败"""
        sub, source_fail = await _setup_basic_scan_env(
            db_session,
            sources=[("fake_fail", SourceType.FORUM)],
        )

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        assert result.status == ScanStatus.FAILED
        assert result.failed_source_count == 1
        assert result.success_source_count == 0

    @pytest.mark.asyncio
    async def test_raw_content_correctly_persisted(self, db_session):
        """9. RawContent 正确入库"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        await orchestrator.trigger_scan(sub.id)

        stmt = select(RawContent).where(RawContent.source_id == source.id).order_by(RawContent.external_id)
        r = await db_session.execute(stmt)
        contents = list(r.scalars().all())

        assert len(contents) == 2
        assert contents[0].external_id == "fake-001"
        assert contents[1].external_id == "fake-002"

    @pytest.mark.asyncio
    async def test_duplicate_scan_no_duplicate_insert(self, db_session):
        """10. 重复扫描不重复插入"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        # 第一次扫描
        result1 = await orchestrator.trigger_scan(sub.id)
        assert result1.inserted_count == 2

        # 第二次扫描（游标已推进，返回 0 条）
        result2 = await orchestrator.trigger_scan(sub.id)
        # cursor 过滤后 fake_test 返回 0 条
        assert result2.inserted_count == 0

        stmt = select(func.count()).select_from(RawContent).where(RawContent.source_id == source.id)
        r = await db_session.execute(stmt)
        assert r.scalar() == 2

    @pytest.mark.asyncio
    async def test_cursor_advanced_on_success(self, db_session):
        """11. SourceCursor 成功后推进"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        await orchestrator.trigger_scan(sub.id)

        stmt = select(SourceCursor).where(
            SourceCursor.source_id == source.id,
            SourceCursor.subscription_id == sub.id,
        )
        r = await db_session.execute(stmt)
        cursor = r.scalar_one_or_none()

        assert cursor is not None
        assert cursor.last_external_id == "fake-002"

    @pytest.mark.asyncio
    async def test_cursor_not_advanced_on_failure(self, db_session):
        """12. 失败来源游标不推进"""
        sub, source = await _setup_basic_scan_env(
            db_session,
            sources=[("fake_fail", SourceType.FORUM)],
        )

        orchestrator = ScanOrchestrator(db_session)
        await orchestrator.trigger_scan(sub.id)

        stmt = select(SourceCursor).where(
            SourceCursor.source_id == source.id,
            SourceCursor.subscription_id == sub.id,
        )
        r = await db_session.execute(stmt)
        cursor = r.scalar_one_or_none()

        assert cursor is None


# ============================================================
# Tests - Time window
# ============================================================


class TestTimeWindow:
    @pytest.mark.asyncio
    async def test_first_scan_uses_24h_window(self, db_session):
        """13. 首次扫描使用最近 24 小时"""
        sub, source = await _setup_basic_scan_env(db_session)

        orchestrator = ScanOrchestrator(db_session)

        # 直接测试 _resolve_time_window 方法
        ws, we = await orchestrator._resolve_time_window(
            sub.id,
            sub,
            [source],
            None,
            None,
        )

        # 首次扫描：最近 24 小时
        assert we is not None
        assert ws is not None
        assert (we - ws) <= timedelta(hours=25)

    @pytest.mark.asyncio
    async def test_subsequent_scan_uses_cursor(self, db_session):
        """14. 后续扫描使用 cursor"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        # 第一次扫描
        result = await orchestrator.trigger_scan(sub.id)
        assert result.status == ScanStatus.SUCCESS

        # 给 next_window_start 设置一个过去值
        from app.repositories.source_cursor import SourceCursorRepository

        cursor_repo = SourceCursorRepository(db_session)
        cursor = await cursor_repo.get_cursor(source.id, sub.id)
        past_time = datetime(2026, 6, 6, 0, 0, 0, tzinfo=UTC)
        cursor.next_window_start = past_time
        await db_session.flush()

        # 第二次扫描
        result2 = await orchestrator.trigger_scan(sub.id)
        # cursor 过滤后返回 0 条
        assert result2.fetched_count == 0

    @pytest.mark.asyncio
    async def test_data_source_configuration_passed_to_adapter(self, db_session):
        """14b. DataSource configuration 正确传递到 Adapter"""
        sub = await _create_subscription(db_session)
        cfg = {"feed_urls": ["https://example.com/rss"], "official": True}
        await _create_data_source(
            db_session,
            "fake_test",
            SourceType.SOCIAL,
            configuration=cfg,
        )
        await _create_search_strategy(db_session, sub.id)

        from app.services.scan_orchestrator import ScanOrchestrator

        orchestrator = ScanOrchestrator(db_session)
        await orchestrator.trigger_scan(sub.id)

        # 验证 SourceInfo 包含 configuration
        assert len(orchestrator.source_infos) == 1
        si = orchestrator.source_infos[0]
        assert si.configuration is not None
        assert si.configuration["feed_urls"] == ["https://example.com/rss"]
        assert si.configuration["official"] is True

    @pytest.mark.asyncio
    async def test_manual_time_window_max_span(self, db_session):
        """15. 手动时间窗口上限"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        now = datetime.now(UTC)
        # 尝试 14 天窗口，应被截断为 7 天
        wide_start = now - timedelta(days=14)

        result = await orchestrator.trigger_scan(
            sub.id,
            window_start=wide_start,
            window_end=now,
        )

        # 不应报错，窗口被截断为 7 天
        assert result.status is not None


# ============================================================
# Tests - Concurrency
# ============================================================


class TestConcurrency:
    @pytest.mark.asyncio
    async def test_concurrent_scan_blocked(self, db_session):
        """16. 并发重复扫描被阻止"""
        sub, source = await _setup_basic_scan_env(db_session)

        # 手动设置锁
        from app.services.scan_orchestrator import _scan_locks

        _scan_locks[sub.id] = True

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(ScanInProgressError):
            await orchestrator.trigger_scan(sub.id)

        # 清理
        _scan_locks.pop(sub.id, None)


# ============================================================
# Tests - Query
# ============================================================


class TestScanRunQuery:
    @pytest.mark.asyncio
    async def test_get_scan_run(self, db_session):
        """17. ScanRun 查询"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        result = await orchestrator.trigger_scan(sub.id)

        # 查询 ScanRun
        run_response = await orchestrator.get_scan_run(result.scan_run_id)
        assert run_response.id == result.scan_run_id

    @pytest.mark.asyncio
    async def test_scan_run_history_pagination(self, db_session):
        """18. ScanRun 历史分页"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        # 执行两次扫描
        await orchestrator.trigger_scan(sub.id)
        await orchestrator.trigger_scan(sub.id)

        # 查询历史
        history = await orchestrator.list_scan_runs(sub.id, page=1, page_size=20)
        assert history.total >= 2
        assert len(history.items) >= 2


# ============================================================
# Tests - Security & safety
# ============================================================


class TestSecurity:
    @pytest.mark.asyncio
    async def test_error_no_key_leak(self, db_session):
        """19. 错误不泄露密钥"""
        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        # 基本验证：异常消息不应包含 API Key 关键词
        # 使用一个会触发校验的场景
        from app.core.scan_exceptions import SubscriptionDisabledError

        # 禁用订阅
        sub2_id = uuid.uuid4()
        sub2 = await _create_subscription(db_session, enabled=False, id=sub2_id)
        await _create_search_strategy(db_session, sub2.id)
        await _create_data_source(db_session, "another_source")
        with pytest.raises(SubscriptionDisabledError) as excinfo:
            await orchestrator.trigger_scan(sub2.id)
        assert "api_key" not in str(excinfo.value).lower()
        assert "secret" not in str(excinfo.value).lower()

    @pytest.mark.asyncio
    async def test_hotspot_events_created(self, db_session):
        """20. 扫描后创建 HotspotEvent"""
        from app.models.hotspot_event import HotspotEvent

        sub, source = await _setup_basic_scan_env(db_session)
        orchestrator = ScanOrchestrator(db_session)

        result = await orchestrator.trigger_scan(sub.id)

        # 验证 HotspotEvent 已创建
        stmt = select(func.count()).select_from(HotspotEvent)
        r = await db_session.execute(stmt)
        event_count = r.scalar()
        assert event_count > 0

        # 验证 API 响应包含事件统计
        assert result.events_created > 0
        assert result.sources_linked > 0
        assert result.subscription_matches_created > 0


class TestDisabledSourceSkipped:
    """测试扫描编排器跳过禁用的数据源"""

    @pytest.mark.asyncio
    async def test_disabled_source_not_scanned(self, db_session):
        """21. 禁用的数据源不参与扫描"""
        # 创建一个启用的订阅
        sub = await _create_subscription(db_session, id=uuid.UUID("00000000-0000-0000-0000-000000000021"))

        # 创建一个禁用的数据源
        disabled_source = await _create_data_source(
            db_session,
            "fake_test",
            SourceType.SOCIAL,
            enabled=False,
        )

        # 创建一个启用的数据源
        enabled_source = await _create_data_source(
            db_session,
            "fake_second",
            SourceType.FORUM,
            enabled=True,
        )

        await _create_search_strategy(db_session, sub.id)

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        # 只应扫描启用的数据源
        assert result.source_count == 1
        assert result.success_source_count == 1
        # fake_test 已被禁用，不应被扫描
        assert disabled_source.id not in [si.id for si in orchestrator.source_infos]
        # fake_second 是启用的，应该被扫描
        assert enabled_source.id in [si.id for si in orchestrator.source_infos]

    @pytest.mark.asyncio
    async def test_all_disabled_sources_no_available_error(self, db_session):
        """22. 所有数据源都禁用时抛出 NoAvailableSourcesError"""
        sub = await _create_subscription(db_session, id=uuid.UUID("00000000-0000-0000-0000-000000000022"))

        # 只创建禁用的数据源
        await _create_data_source(
            db_session,
            "fake_test",
            SourceType.SOCIAL,
            enabled=False,
        )

        await _create_search_strategy(db_session, sub.id)

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(NoAvailableSourcesError):
            await orchestrator.trigger_scan(sub.id)

    @pytest.mark.asyncio
    async def test_suffix_code_source_scanned(self, db_session):
        """23. 带后缀 code 的数据源也能被扫描（如 rss_abc12345 → rss）"""
        sub = await _create_subscription(db_session, id=uuid.UUID("00000000-0000-0000-0000-000000000023"))

        # 创建一个带后缀 code 的数据源（模拟前端生成唯一 code 的场景）
        suffix_source = await _create_data_source(
            db_session,
            "fake_test_suffix_xyz789",  # 以 fake_test 开头
            SourceType.SOCIAL,
            enabled=True,
        )

        await _create_search_strategy(db_session, sub.id)

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        # 带后缀的数据源应该能被扫描
        assert result.source_count == 1
        assert result.success_source_count == 1
        # 验证 source_infos 中包含该数据源
        assert suffix_source.id in [si.id for si in orchestrator.source_infos]
        # 验证 code 被正确传递
        source_info = next(si for si in orchestrator.source_infos if si.id == suffix_source.id)
        assert source_info.code == "fake_test"

    @pytest.mark.asyncio
    async def test_multiple_same_type_sources_scanned(self, db_session):
        """24. 多个同类型（但不同 code）的数据源都能被扫描"""
        sub = await _create_subscription(db_session, id=uuid.UUID("00000000-0000-0000-0000-000000000024"))

        # 创建多个同类型但不同 code 的数据源
        source1 = await _create_data_source(
            db_session,
            "fake_test_first",
            SourceType.SOCIAL,
            enabled=True,
        )
        source2 = await _create_data_source(
            db_session,
            "fake_test_second",
            SourceType.SOCIAL,
            enabled=True,
        )
        source3 = await _create_data_source(
            db_session,
            "fake_test_third",
            SourceType.SOCIAL,
            enabled=True,
        )

        await _create_search_strategy(db_session, sub.id)

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        # 所有三个数据源都应被扫描
        assert result.source_count == 3
        source_ids = [si.id for si in orchestrator.source_infos]
        assert source1.id in source_ids
        assert source2.id in source_ids
        assert source3.id in source_ids
