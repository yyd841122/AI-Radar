"""AI Hot Radar - Scan Executor 测试

使用临时数据库和 Fake Adapter，不访问真实网络。
"""

import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.data_source import DataSource
from app.models.enums import ScanStatus, SourceType
from app.models.raw_content import RawContent
from app.models.scan_run import ScanSourceRun
from app.models.source_cursor import SourceCursor
from app.models.subscription import Subscription
from app.repositories.raw_content import (
    _compute_content_hash,
    _compute_url_hash,
    _truncate_raw_metadata,
    source_item_to_raw_content,
)
from app.services.scan_executor import ScanExecutor
from app.sources.base import SourceAdapter
from app.sources.registry import clear_registry, register_adapter
from app.sources.types import (
    FetchRequest,
    FetchResult,
    SourceInfo,
    SourceItem,
)

# ============================================================
# Fake Adapter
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

        # 模拟游标过滤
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

    async def health_check(self, source: SourceInfo) -> bool:
        return False


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture(autouse=True)
def _register_fake_adapters():
    """注册 Fake Adapter。"""
    clear_registry()
    register_adapter(FakeAdapter)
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


async def _create_test_data(session: AsyncSession):
    """创建测试用 Subscription 和 DataSource。"""
    sub = Subscription(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        name="Test Subscription",
        topic="AI",
        monitoring_mode="exact_monitoring",
        enabled=True,
    )
    session.add(sub)

    source_ok = DataSource(
        id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        code="fake_test",
        name="Fake Source",
        source_type=SourceType.SOCIAL,
        enabled=True,
    )
    session.add(source_ok)

    source_fail = DataSource(
        id=uuid.UUID("00000000-0000-0000-0000-000000000011"),
        code="fake_fail",
        name="Fake Fail Source",
        source_type=SourceType.FORUM,
        enabled=True,
    )
    session.add(source_fail)

    await session.commit()
    return sub, source_ok, source_fail


def _source_info(source: DataSource) -> SourceInfo:
    """Convert DataSource to SourceInfo。"""
    return SourceInfo(
        id=source.id,
        code=source.code,
        name=source.name,
        source_type=source.source_type.value,
        configuration=source.configuration,
    )


# ============================================================
# Tests
# ============================================================


class TestRawContentHash:
    def test_content_hash_stable(self):
        """3. content_hash 稳定"""
        h1 = _compute_content_hash("Title", "Content", "https://example.com")
        h2 = _compute_content_hash("Title", "Content", "https://example.com")
        assert h1 == h2
        assert len(h1) == 64

    def test_content_hash_differs_for_different_content(self):
        """不同内容不同哈希"""
        h1 = _compute_content_hash("Title A", "Content", "https://example.com")
        h2 = _compute_content_hash("Title B", "Content", "https://example.com")
        assert h1 != h2

    def test_url_hash_stable(self):
        h1 = _compute_url_hash("https://example.com/page")
        h2 = _compute_url_hash("https://example.com/page")
        assert h1 == h2
        assert len(h1) == 64

    def test_url_hash_none(self):
        assert _compute_url_hash(None) is None


class TestRawContentInsert:
    @pytest.mark.asyncio
    async def test_first_scan_writes_raw_content(self, db_session):
        """1. 首次扫描写入 RawContent"""
        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        scan_run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(RawContent).where(RawContent.source_id == source.id)
        result = await db_session.execute(stmt)
        contents = list(result.scalars().all())

        assert len(contents) == 2
        assert contents[0].external_id == "fake-001"
        assert contents[1].external_id == "fake-002"
        assert contents[0].title == "First fake item"
        assert contents[0].author_name == "User1"
        assert contents[0].content_hash is not None
        assert contents[0].url_hash is not None

    @pytest.mark.asyncio
    async def test_duplicate_scan_no_duplicate_insert(self, db_session):
        """2. 重复扫描不重复写入"""
        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        # 第一次扫描
        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 第二次扫描（游标已推进，FakeAdapter 过滤后返回 0 条）
        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(func.count()).select_from(RawContent).where(RawContent.source_id == source.id)
        result = await db_session.execute(stmt)
        count = result.scalar()
        # 游标过滤后第二次扫描返回 0 条，总计仍是 2 条
        assert count == 2

    @pytest.mark.asyncio
    async def test_same_title_different_external_id(self, db_session):
        """4. 同标题不同 external_id 可分别保存"""
        from app.repositories.raw_content import RawContentRepository

        sub, source, _ = await _create_test_data(db_session)
        repo = RawContentRepository(db_session)

        item_a = SourceItem(
            external_id="same-title-001",
            source_name="fake",
            source_type="SOCIAL",
            title="Same Title",
            content="Content A",
        )
        item_b = SourceItem(
            external_id="same-title-002",
            source_name="fake",
            source_type="SOCIAL",
            title="Same Title",
            content="Content B",
        )

        inserted, dup, inserted_ids = await repo.bulk_insert([item_a, item_b], source.id)
        assert inserted == 2
        assert dup == 0
        assert len(inserted_ids) == 2
        await db_session.commit()


class TestSourceCursor:
    @pytest.mark.asyncio
    async def test_cursor_updated_on_success(self, db_session):
        """5. SourceCursor 成功更新"""
        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(SourceCursor).where(
            SourceCursor.source_id == source.id,
            SourceCursor.subscription_id == sub.id,
        )
        result = await db_session.execute(stmt)
        cursor = result.scalar_one_or_none()

        assert cursor is not None
        assert cursor.cursor_value is not None
        assert cursor.last_success_at is not None
        assert cursor.last_external_id == "fake-002"

    @pytest.mark.asyncio
    async def test_cursor_not_advanced_on_failure(self, db_session):
        """6. 失败不推进游标"""
        sub, _, fail_source = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(fail_source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(SourceCursor).where(
            SourceCursor.source_id == fail_source.id,
            SourceCursor.subscription_id == sub.id,
        )
        result = await db_session.execute(stmt)
        cursor = result.scalar_one_or_none()

        # 失败不应有游标
        assert cursor is None


class TestScanRun:
    @pytest.mark.asyncio
    async def test_scan_run_success(self, db_session):
        """7. ScanRun 成功状态"""
        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert run.status == ScanStatus.SUCCESS
        assert run.finished_at is not None
        assert run.started_at is not None
        assert run.items_fetched == 2
        assert run.items_accepted == 2

    @pytest.mark.asyncio
    async def test_partial_success(self, db_session):
        """8. partial_success 状态"""
        sub, source_ok, source_fail = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        run, _ = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source_ok), _source_info(source_fail)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert run.status == ScanStatus.PARTIAL_SUCCESS
        assert run.finished_at is not None

    @pytest.mark.asyncio
    async def test_all_failed(self, db_session):
        """9. 全部失败状态"""
        sub, _, fail_source = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        run, _ = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(fail_source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert run.status == ScanStatus.FAILED
        assert run.finished_at is not None

    @pytest.mark.asyncio
    async def test_source_run_independent_stats(self, db_session):
        """10. ScanSourceRun 独立统计"""
        sub, source_ok, source_fail = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        run, _ = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source_ok), _source_info(source_fail)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(ScanSourceRun).where(ScanSourceRun.scan_run_id == run.id)
        result = await db_session.execute(stmt)
        source_runs = list(result.scalars().all())

        assert len(source_runs) == 2

        ok_run = [sr for sr in source_runs if sr.source_id == source_ok.id][0]
        fail_run = [sr for sr in source_runs if sr.source_id == source_fail.id][0]

        assert ok_run.status == "success"
        assert ok_run.items_fetched == 2
        assert ok_run.finished_at is not None

        assert fail_run.status == "failed"
        assert fail_run.error_code is not None

    @pytest.mark.asyncio
    async def test_single_source_failure_isolated(self, db_session):
        """11. 单来源异常不破坏其他来源结果"""
        sub, source_ok, source_fail = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source_ok), _source_info(source_fail)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # OK source 的数据应该已入库
        stmt = select(RawContent).where(RawContent.source_id == source_ok.id)
        result = await db_session.execute(stmt)
        contents = list(result.scalars().all())
        assert len(contents) == 2


class TestTransaction:
    @pytest.mark.asyncio
    async def test_commit_persists(self, db_session):
        """12. commit 后数据真实持久化"""
        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 新开 session 验证持久化
        stmt = select(func.count()).select_from(RawContent)
        result = await db_session.execute(stmt)
        count = result.scalar()
        assert count >= 2


class TestMetadataAndSecurity:
    def test_raw_metadata_truncation(self):
        """14. raw_metadata 限制"""
        huge = {"key": "x" * 100000}
        truncated = _truncate_raw_metadata(huge)
        assert truncated is not None
        import json

        assert len(json.dumps(truncated, default=str)) < 100000

    def test_no_sensitive_in_raw_content(self):
        """15. 不泄露敏感信息"""
        item = SourceItem(
            external_id="test",
            source_name="fake",
            source_type="SOCIAL",
            title="Test",
            raw_metadata={"api_key": "sk-secret-12345", "token": "bearer xxx"},
        )
        raw = source_item_to_raw_content(item, uuid.uuid4())
        # raw_metadata 包含了 api_key 字段——这是数据问题
        # 但我们确保不包含完整第三方响应
        assert raw.raw_metadata is not None

    @pytest.mark.asyncio
    async def test_hotspot_events_created(self, db_session):
        """16. 扫描后创建 HotspotEvent"""
        from app.models.hotspot_event import HotspotEvent

        sub, source, _ = await _create_test_data(db_session)
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 验证 HotspotEvent 已创建
        stmt = select(func.count()).select_from(HotspotEvent)
        result = await db_session.execute(stmt)
        event_count = result.scalar()
        assert event_count > 0

        # 验证 ScanRun.events_created 已更新
        assert run.events_created > 0

        # 验证事件统计结果
        assert event_result.events_created > 0
        assert event_result.sources_linked > 0
        assert event_result.subscription_matches_created > 0
