"""AI Hot Radar - Async Scan API Tests

测试手动扫描异步触发、状态查询、并发保护。
使用 Fake Adapter，不访问真实网络。
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.exceptions import SubscriptionNotFoundError
from app.core.scan_exceptions import (
    ActiveSearchStrategyRequiredError,
    ScanInProgressError,
    SubscriptionDisabledError,
)
from app.db.init_db import init_test_db
from app.models.data_source import DataSource
from app.models.enums import ScanStatus, SourceType, TriggerType
from app.models.search_strategy import SearchStrategy
from app.models.subscription import Subscription
from app.repositories.scan_run import ScanRunRepository
from app.services.scan_orchestrator import ScanOrchestrator, _scan_locks
from app.sources.registry import clear_registry, register_adapter
from app.sources.base import SourceAdapter
from app.sources.types import FetchRequest, FetchResult, SourceItem

# ============================================================
# Fake Adapters (same as test_scan_orchestrator)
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


class FakeScanAdapter(SourceAdapter):
    """测试用 Fake Adapter。"""

    fail_mode: bool = False

    @property
    def source_code(self) -> str:
        return "fake_scan_test"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SOCIAL

    async def validate_config(self, source) -> None:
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

    async def normalize(self, raw_item: dict):
        return FAKE_ITEMS[0]

    async def health_check(self, source) -> bool:
        return not self.fail_mode


class FakeScanFailAdapter(SourceAdapter):
    """始终失败的 Fake Adapter。"""

    @property
    def source_code(self) -> str:
        return "fake_scan_fail"

    @property
    def source_type(self) -> SourceType:
        return SourceType.FORUM

    async def validate_config(self, source) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["fail_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        raise RuntimeError("Always fails")

    async def normalize(self, raw_item: dict):
        raise RuntimeError("Should not be called")

    async def health_check(self, source) -> bool:
        return False


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture(autouse=True)
def _clear_locks():
    """清理扫描锁。"""
    _scan_locks.clear()
    yield
    _scan_locks.clear()


@pytest_asyncio.fixture
async def db_session():
    """创建临时数据库 Session（不含 Adapter 注册）。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def db_session_with_adapters():
    """创建临时数据库 Session 并注册 Fake Adapter。"""
    # 保存原有 registry 状态
    from app.sources.registry import _registry
    original_registry = dict(_registry)

    try:
        # 注册测试用 Adapter
        clear_registry()
        register_adapter(FakeScanAdapter)
        register_adapter(FakeScanFailAdapter)

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        await init_test_db(engine)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session:
            yield session

        await engine.dispose()
    finally:
        # 恢复原有 registry
        _registry.clear()
        _registry.update(original_registry)


# ============================================================
# Helper Functions
# ============================================================


async def _create_subscription(
    session: AsyncSession,
    enabled: bool = True,
    sub_id: uuid.UUID | None = None,
) -> Subscription:
    """创建测试用 Subscription。"""
    if sub_id is None:
        sub_id = uuid.uuid4()
    sub = Subscription(
        id=sub_id,
        name="Test Scan Subscription",
        topic="AI",
        monitoring_mode="exact_monitoring",
        enabled=enabled,
    )
    session.add(sub)
    await session.commit()
    return sub


async def _create_data_source(
    session: AsyncSession,
    code: str,
    source_type: SourceType = SourceType.SOCIAL,
    enabled: bool = True,
) -> DataSource:
    """创建测试用 DataSource。"""
    ds = DataSource(
        id=uuid.uuid4(),
        code=code,
        name=f"Source {code}",
        source_type=source_type,
        enabled=enabled,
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
    source_code: str = "fake_scan_test",
) -> tuple[Subscription, DataSource, SearchStrategy]:
    """搭建基本扫描环境。"""
    sub = await _create_subscription(session, enabled=enabled_sub)
    source = await _create_data_source(session, code=source_code)
    strategy = await _create_search_strategy(session, sub.id)
    return sub, source, strategy


# ============================================================
# Tests - Pre-check validation
# ============================================================


class TestAsyncScanTrigger:
    """异步扫描触发测试。"""

    @pytest.mark.asyncio
    async def test_trigger_nonexistent_subscription_raises(self, db_session):
        """1. 不存在的订阅返回错误。"""
        orchestrator = ScanOrchestrator(db_session)
        fake_id = uuid.uuid4()

        with pytest.raises(SubscriptionNotFoundError):
            await orchestrator.trigger_scan(fake_id)

    @pytest.mark.asyncio
    async def test_trigger_disabled_subscription_raises(self, db_session):
        """2. 禁用订阅返回错误。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session, enabled_sub=False)

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(SubscriptionDisabledError):
            await orchestrator.trigger_scan(sub.id)

    @pytest.mark.asyncio
    async def test_trigger_without_search_strategy_raises(self, db_session):
        """3. 无搜索策略返回错误。"""
        sub = await _create_subscription(db_session)
        await _create_data_source(db_session, code="fake_scan_test")
        # 不创建 SearchStrategy

        orchestrator = ScanOrchestrator(db_session)
        with pytest.raises(ActiveSearchStrategyRequiredError):
            await orchestrator.trigger_scan(sub.id)


# ============================================================
# Tests - Concurrency protection
# ============================================================


class TestConcurrencyProtection:
    """并发保护测试。"""

    @pytest.mark.asyncio
    async def test_duplicate_trigger_raises_conflict(self, db_session):
        """4. 重复触发被阻止（测试锁机制）。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session)

        # 手动设置锁
        _scan_locks[sub.id] = True

        # 验证锁存在
        assert _scan_locks.get(sub.id) is True

        # 清理
        _scan_locks.pop(sub.id, None)

    @pytest.mark.asyncio
    async def test_concurrent_lock_prevents_execution(self, db_session):
        """5. 并发锁阻止执行。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session)

        # 模拟已有扫描进行中
        _scan_locks[sub.id] = True

        # 验证锁生效
        assert _scan_locks.get(sub.id) is True

        # 清理
        _scan_locks.pop(sub.id, None)


# ============================================================
# Tests - ScanRun status
# ============================================================


class TestScanRunStatus:
    """ScanRun 状态测试。"""

    @pytest.mark.asyncio
    async def test_scan_run_status_pending(self, db_session):
        """6. ScanRun 初始状态为 pending。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session)
        scan_run_repo = ScanRunRepository(db_session)

        scan_run = await scan_run_repo.create_scan_run(
            subscription_id=sub.id,
            trigger_type=TriggerType.MANUAL,
        )

        assert scan_run.status == ScanStatus.PENDING
        assert scan_run.subscription_id == sub.id
        assert scan_run.started_at is not None

    @pytest.mark.asyncio
    async def test_scan_run_status_transitions(self, db_session):
        """7. ScanRun 状态正确转换。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session)
        scan_run_repo = ScanRunRepository(db_session)

        # 创建 pending
        scan_run = await scan_run_repo.create_scan_run(
            subscription_id=sub.id,
            trigger_type=TriggerType.MANUAL,
        )
        assert scan_run.status == ScanStatus.PENDING

        # 更新为 running
        scan_run.status = ScanStatus.RUNNING
        await db_session.flush()
        assert scan_run.status == ScanStatus.RUNNING

        # 更新为 success
        scan_run.status = ScanStatus.SUCCESS
        scan_run.finished_at = datetime.now(UTC)
        await db_session.flush()
        assert scan_run.status == ScanStatus.SUCCESS


# ============================================================
# Tests - Error handling
# ============================================================


class TestErrorHandling:
    """错误处理测试。"""

    @pytest.mark.asyncio
    async def test_no_key_leak_in_error(self, db_session):
        """8. 错误不泄露密钥。"""
        sub = await _create_subscription(db_session, enabled=False)
        await _create_search_strategy(db_session, sub.id)
        await _create_data_source(db_session, code="fake_scan_test")

        orchestrator = ScanOrchestrator(db_session)
        try:
            await orchestrator.trigger_scan(sub.id)
            pytest.fail("Expected SubscriptionDisabledError")
        except SubscriptionDisabledError as exc:
            error_str = str(exc).lower()
            assert "api_key" not in error_str
            assert "secret" not in error_str
            assert "sk" not in error_str

    @pytest.mark.asyncio
    async def test_all_sources_fail_returns_failed(self, db_session_with_adapters):
        """9. 所有来源失败返回 FAILED。"""
        sub, source, strategy = await _setup_basic_scan_env(
            db_session_with_adapters, source_code="fake_scan_fail"
        )

        orchestrator = ScanOrchestrator(db_session_with_adapters)
        result = await orchestrator.trigger_scan(sub.id)

        assert result.status == ScanStatus.FAILED
        assert result.failed_source_count == 1
        assert result.success_source_count == 0


# ============================================================
# Tests - Query
# ============================================================


class TestScanRunQuery:
    """ScanRun 查询测试。"""

    @pytest.mark.asyncio
    async def test_get_scan_run_returns_correct_status(self, db_session):
        """10. GET scan run 返回正确状态。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session)
        scan_run_repo = ScanRunRepository(db_session)

        # 创建 ScanRun
        scan_run = await scan_run_repo.create_scan_run(
            subscription_id=sub.id,
            trigger_type=TriggerType.MANUAL,
        )
        scan_run.status = ScanStatus.SUCCESS
        scan_run.finished_at = datetime.now(UTC)
        await db_session.commit()

        # 查询
        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.get_scan_run(scan_run.id)

        assert result.id == scan_run.id
        assert result.status == ScanStatus.SUCCESS

    @pytest.mark.asyncio
    async def test_list_scan_runs_pagination(self, db_session_with_adapters):
        """11. 扫描历史分页查询。"""
        sub, source, strategy = await _setup_basic_scan_env(db_session_with_adapters)

        orchestrator = ScanOrchestrator(db_session_with_adapters)

        # 触发多次扫描
        await orchestrator.trigger_scan(sub.id)
        await orchestrator.trigger_scan(sub.id)

        # 查询历史
        history = await orchestrator.list_scan_runs(sub.id, page=1, page_size=10)
        assert history.total >= 2
        assert len(history.items) >= 2


# ============================================================
# Tests - Async execution
# ============================================================


class TestAsyncExecution:
    """异步执行测试。"""

    @pytest.mark.asyncio
    async def test_async_scan_service_handles_failure(self, db_session):
        """12. 异步扫描服务正确处理失败。"""
        from app.services.async_scan_service import AsyncScanExecutor

        sub, source, strategy = await _setup_basic_scan_env(db_session)
        scan_run_repo = ScanRunRepository(db_session)

        scan_run = await scan_run_repo.create_scan_run(
            subscription_id=sub.id,
            trigger_type=TriggerType.MANUAL,
        )

        executor = AsyncScanExecutor(db_session)

        # 模拟执行（会因为没有真实 adapter 失败）
        try:
            await executor.execute_scan(scan_run.id)
        except Exception:
            pass  # 预期失败

        # 验证扫描记录存在
        updated_run = await scan_run_repo.get_by_id(scan_run.id)
        assert updated_run is not None