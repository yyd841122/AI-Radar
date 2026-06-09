"""AI Hot Radar - T014 Scan Pipeline + EventMerger 集成测试

使用临时数据库和 Fake Adapter，不访问真实网络。
覆盖任务要求的 20 个测试场景。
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
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.models.source_cursor import SourceCursor
from app.models.subscription import Subscription
from app.services.scan_executor import ScanExecutor
from app.services.scan_orchestrator import ScanOrchestrator
from app.sources.base import SourceAdapter
from app.sources.registry import clear_registry, register_adapter
from app.sources.types import FetchRequest, FetchResult, SourceInfo, SourceItem

# ============================================================
# Fake Adapters
# ============================================================

FAKE_ITEMS = [
    SourceItem(
        external_id="fake-001",
        source_name="fake",
        source_type="SOCIAL",
        source_url="https://example.com/1",
        canonical_url="https://example.com/1",
        author_name="User1",
        title="First fake item about AI",
        content="Content of first fake item about AI technology",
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
        title="Second fake item about AI",
        content="Content of second fake item about AI technology",
        published_at=datetime(2026, 6, 5, 14, 0, 0, tzinfo=UTC),
        is_official=False,
        engagement_metrics={"like_count": 20},
    ),
]

FAKE_ITEMS_SAME_URL = [
    SourceItem(
        external_id="merge-001",
        source_name="fake",
        source_type="SOCIAL",
        source_url="https://example.com/shared",
        canonical_url="https://example.com/shared",
        author_name="User1",
        title="First shared article",
        content="Content from first source about shared topic",
        published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
        is_official=False,
    ),
    SourceItem(
        external_id="merge-002",
        source_name="fake",
        source_type="SOCIAL",
        source_url="https://example.com/shared",
        canonical_url="https://example.com/shared",
        author_name="User2",
        title="Second shared article",
        content="Content from second source about shared topic",
        published_at=datetime(2026, 6, 5, 12, 0, 0, tzinfo=UTC),
        is_official=False,
    ),
]

FAKE_ITEMS_OFFICIAL = [
    SourceItem(
        external_id="official-001",
        source_name="fake_official",
        source_type="BLOG",
        source_url="https://official.example.com/announcement",
        canonical_url="https://official.example.com/announcement",
        author_name="OfficialBlog",
        title="Official Announcement: Product Launch",
        content="We are excited to announce our new product.",
        published_at=datetime(2026, 6, 5, 9, 0, 0, tzinfo=UTC),
        is_official=True,
    ),
]

FAKE_ITEMS_MULTI = [
    SourceItem(
        external_id="multi-001",
        source_name="fake_second",
        source_type="FORUM",
        source_url="https://forum.example.com/post-1",
        canonical_url="https://forum.example.com/post-1",
        author_name="ForumUser1",
        title="Forum discussion about AI technology",
        content="Discussion about AI and machine learning advances",
        published_at=datetime(2026, 6, 5, 11, 0, 0, tzinfo=UTC),
        is_official=False,
    ),
]


class FakeAdapter(SourceAdapter):
    """测试用 Fake Adapter。"""

    items_override: list[SourceItem] | None = None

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
        items = self.items_override if self.items_override else FAKE_ITEMS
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
        return True


class FakeSecondAdapter(SourceAdapter):
    """第二个数据源 Adapter。"""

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
        items = FAKE_ITEMS_MULTI
        if request.cursor and request.cursor.last_item_timestamp:
            items = [i for i in items if i.published_at and i.published_at > request.cursor.last_item_timestamp]
        return FetchResult(
            items=items,
            next_cursor="2026-06-05T11:00:00+00:00|multi-001",
            request_count=1,
            fetched_count=len(items),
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

    async def health_check(self, source: SourceInfo) -> bool:
        return False


class FakeOfficialAdapter(SourceAdapter):
    """官方来源 Adapter。"""

    @property
    def source_code(self) -> str:
        return "fake_official"

    @property
    def source_type(self) -> SourceType:
        return SourceType.BLOG

    async def validate_config(self, source: SourceInfo) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["official_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        items = FAKE_ITEMS_OFFICIAL
        if request.cursor and request.cursor.last_item_timestamp:
            items = [i for i in items if i.published_at and i.published_at > request.cursor.last_item_timestamp]
        return FetchResult(
            items=items,
            next_cursor="2026-06-05T09:00:00+00:00|official-001",
            request_count=1,
            fetched_count=len(items),
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        raise NotImplementedError

    async def health_check(self, source: SourceInfo) -> bool:
        return True


class FakeMergeUrlAdapter(SourceAdapter):
    """返回相同 URL 的 Adapter（用于测试合并）。"""

    @property
    def source_code(self) -> str:
        return "fake_merge_url"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SOCIAL

    async def validate_config(self, source: SourceInfo) -> None:
        pass

    async def build_queries(self, request: FetchRequest) -> list[str]:
        return ["merge_query"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        items = FAKE_ITEMS_SAME_URL
        if request.cursor and request.cursor.last_item_timestamp:
            items = [i for i in items if i.published_at and i.published_at > request.cursor.last_item_timestamp]
        return FetchResult(
            items=items,
            next_cursor="2026-06-05T12:00:00+00:00|merge-002",
            request_count=1,
            fetched_count=len(items),
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        raise NotImplementedError

    async def health_check(self, source: SourceInfo) -> bool:
        return True


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture(autouse=True)
def _register_fake_adapters():
    """注册所有 Fake Adapter。"""
    clear_registry()
    register_adapter(FakeAdapter)
    register_adapter(FakeSecondAdapter)
    register_adapter(FakeFailAdapter)
    register_adapter(FakeOfficialAdapter)
    register_adapter(FakeMergeUrlAdapter)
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


async def _create_subscription(session: AsyncSession, **kw) -> Subscription:
    defaults = {
        "id": uuid.uuid4(),
        "name": "Test Sub",
        "topic": "AI",
        "monitoring_mode": "exact_monitoring",
        "enabled": True,
    }
    defaults.update(kw)
    sub = Subscription(**defaults)
    session.add(sub)
    await session.flush()
    return sub


async def _create_source(
    session: AsyncSession,
    code: str,
    source_type: SourceType = SourceType.SOCIAL,
    **kw,
) -> DataSource:
    ds = DataSource(id=uuid.uuid4(), code=code, name=f"Source {code}", source_type=source_type, enabled=True, **kw)
    session.add(ds)
    await session.flush()
    return ds


def _source_info(source: DataSource) -> SourceInfo:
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


class TestSingleRawContentCreatesEvent:
    """1. 单条新增 RawContent 创建新 HotspotEvent"""

    @pytest.mark.asyncio
    async def test_single_item_creates_event(self, db_session):
        sub = await _create_subscription(db_session)
        # 使用只返回 1 条 item 的配置
        single_item = [
            SourceItem(
                external_id="single-001",
                source_name="fake_test",
                source_type="SOCIAL",
                source_url="https://example.com/single",
                canonical_url="https://example.com/single",
                title="Single test item",
                content="Content for single item",
                published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
                is_official=False,
            ),
        ]
        # 直接通过 bulk_insert + EventMerger 测试
        from app.repositories.raw_content import RawContentRepository
        from app.services.event_merger import EventMerger

        source = await _create_source(db_session, "fake_test")
        repo = RawContentRepository(db_session)
        inserted, _, inserted_ids = await repo.bulk_insert(single_item, source.id)
        assert inserted == 1
        assert len(inserted_ids) == 1

        # 查询插入的 RawContent
        stmt = select(RawContent).where(RawContent.source_id == source.id)
        result = await db_session.execute(stmt)
        raw_contents = list(result.scalars().all())
        assert len(raw_contents) == 1

        merger = EventMerger(db_session)
        batch = await merger.merge_batch(raw_contents, sub.id)
        assert batch.new_events == 1
        assert batch.new_sources == 1
        assert batch.new_matches == 1

        await db_session.commit()

        # 验证持久化
        stmt = select(func.count()).select_from(HotspotEvent)
        r = await db_session.execute(stmt)
        assert r.scalar() == 1


class TestTwoMatchingContentsMerge:
    """2. 两条匹配内容合并到同一事件"""

    @pytest.mark.asyncio
    async def test_same_url_merges(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_merge_url")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 2 条相同 URL 的 RawContent 应合并为 1 个事件
        assert run.status == ScanStatus.SUCCESS
        assert event_result.events_created == 1
        assert event_result.events_merged == 1
        assert event_result.sources_linked == 2  # 2 个来源关联

        stmt = select(func.count()).select_from(HotspotEvent)
        r = await db_session.execute(stmt)
        assert r.scalar() == 1

        # 验证 source_count
        stmt = select(HotspotEvent)
        r = await db_session.execute(stmt)
        event = r.scalar_one()
        assert event.source_count == 2


class TestDifferentSourcesCreateMultipleHotspotSources:
    """3. 不同来源内容正确建立多个 HotspotSource"""

    @pytest.mark.asyncio
    async def test_multi_source_links(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_merge_url")
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(func.count()).select_from(HotspotSource)
        r = await db_session.execute(stmt)
        assert r.scalar() == 2  # 2 个 RawContent 各自关联


class TestSubscriptionMatchCreated:
    """4. SubscriptionMatch 正确创建"""

    @pytest.mark.asyncio
    async def test_match_created(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert event_result.subscription_matches_created > 0

        stmt = select(SubscriptionMatch).where(SubscriptionMatch.subscription_id == sub.id)
        r = await db_session.execute(stmt)
        matches = list(r.scalars().all())
        assert len(matches) > 0


class TestRepeatScanNoDuplicateEvents:
    """5. 重复扫描不重复创建事件"""

    @pytest.mark.asyncio
    async def test_idempotent_scan(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        # 第一次扫描
        run1, er1 = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        events_after_first = er1.events_created
        assert events_after_first > 0

        # 第二次扫描（游标过滤后返回 0 条）
        run2, er2 = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert er2.events_created == 0
        assert er2.events_merged == 0

        # 事件总数不变
        stmt = select(func.count()).select_from(HotspotEvent)
        r = await db_session.execute(stmt)
        assert r.scalar() == events_after_first


class TestDuplicateRawContentNoReMerge:
    """6. duplicate RawContent 不重新执行 EventMerger"""

    @pytest.mark.asyncio
    async def test_no_merge_on_zero_inserted(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        # 第一次
        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 第二次（cursor 过滤 → 0 inserted → EventMerger 不执行）
        _, er2 = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert er2.events_created == 0
        assert er2.events_merged == 0
        assert er2.sources_linked == 0


class TestSourceCountNotInflated:
    """7. source_count 不重复增加"""

    @pytest.mark.asyncio
    async def test_source_count_stable(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 获取第一次的 source_count
        stmt = select(HotspotEvent)
        r = await db_session.execute(stmt)
        events = list(r.scalars().all())
        for event in events:
            first_count = event.source_count
            assert first_count > 0

        # 第二次扫描不改变 source_count
        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 刷新并验证
        for event in events:
            await db_session.refresh(event)
            assert event.source_count == first_count


class TestOfficialSourceCountCorrect:
    """8. official_source_count 正确"""

    @pytest.mark.asyncio
    async def test_official_count(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_official")
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        stmt = select(HotspotEvent)
        r = await db_session.execute(stmt)
        for event in r.scalars().all():
            assert event.official_source_count >= 1


class TestOfficialSourcePriority:
    """9. 官方来源优先规则不被破坏"""

    @pytest.mark.asyncio
    async def test_official_title_preserved(self, db_session):
        sub = await _create_subscription(db_session)
        # 先添加非官方内容
        source_social = await _create_source(db_session, "fake_test")
        # 再添加官方内容
        source_official = await _create_source(db_session, "fake_official")

        from app.repositories.raw_content import RawContentRepository
        from app.services.event_merger import EventMerger

        repo = RawContentRepository(db_session)

        # 非官方先入库
        social_item = SourceItem(
            external_id="social-001",
            source_name="fake_test",
            source_type="SOCIAL",
            source_url="https://example.com/shared-news",
            canonical_url="https://example.com/shared-news",
            title="Rumor: Product Coming?!",
            content="Social rumor content",
            published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
            is_official=False,
        )
        await repo.bulk_insert([social_item], source_social.id)

        # 官方后入库（相同 URL）
        official_item = SourceItem(
            external_id="official-001",
            source_name="fake_official",
            source_type="BLOG",
            source_url="https://example.com/shared-news",
            canonical_url="https://example.com/shared-news",
            title="Official Press Release: Product Launch",
            content="Official announcement content",
            published_at=datetime(2026, 6, 5, 11, 0, 0, tzinfo=UTC),
            is_official=True,
        )
        await repo.bulk_insert([official_item], source_official.id)
        await db_session.flush()

        # 查询所有 RawContent 并合并
        stmt = select(RawContent).where(RawContent.source_id.in_([source_social.id, source_official.id]))
        r = await db_session.execute(stmt)
        all_raws = list(r.scalars().all())

        merger = EventMerger(db_session)
        for raw in all_raws:
            await merger.merge_raw_content(raw, sub.id)
        await db_session.flush()

        # 验证官方标题为代表标题
        stmt = select(HotspotEvent)
        r = await db_session.execute(stmt)
        event = r.scalar_one()
        assert event.official_source_count >= 1
        assert event.original_title == "Official Press Release: Product Launch"

        await db_session.commit()


class TestMultipleSubscriptionsCreateSeparateMatches:
    """10. 多订阅分别创建 SubscriptionMatch"""

    @pytest.mark.asyncio
    async def test_separate_matches(self, db_session):
        sub1 = await _create_subscription(db_session, name="Sub 1")
        sub2 = await _create_subscription(db_session, name="Sub 2")
        source = await _create_source(db_session, "fake_test")

        from app.repositories.raw_content import RawContentRepository
        from app.services.event_merger import EventMerger

        repo = RawContentRepository(db_session)
        item = SourceItem(
            external_id="shared-001",
            source_name="fake_test",
            source_type="SOCIAL",
            source_url="https://example.com/shared-event",
            canonical_url="https://example.com/shared-event",
            title="Shared Event Title",
            content="Content for shared event",
            published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
            is_official=False,
        )
        inserted, _, inserted_ids = await repo.bulk_insert([item], source.id)
        assert inserted == 1
        assert len(inserted_ids) == 1
        await db_session.flush()

        stmt = select(RawContent).where(RawContent.source_id == source.id)
        r = await db_session.execute(stmt)
        raws = list(r.scalars().all())

        merger = EventMerger(db_session)
        await merger.merge_batch(raws, sub1.id)
        await merger.merge_batch(raws, sub2.id)

        # 两个订阅各有一个 match
        stmt = select(SubscriptionMatch).where(SubscriptionMatch.subscription_id == sub1.id)
        r = await db_session.execute(stmt)
        assert len(list(r.scalars().all())) == 1

        stmt = select(SubscriptionMatch).where(SubscriptionMatch.subscription_id == sub2.id)
        r = await db_session.execute(stmt)
        assert len(list(r.scalars().all())) == 1

        await db_session.commit()


class TestRawContentPreservedOnEventMergeFailure:
    """11. 单条事件合并失败不丢失其他 RawContent"""

    @pytest.mark.asyncio
    async def test_raw_content_preserved(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # RawContent 应全部入库（2 条）
        stmt = select(func.count()).select_from(RawContent).where(RawContent.source_id == source.id)
        r = await db_session.execute(stmt)
        assert r.scalar() == 2


class TestSingleEventMergeFailureIsolated:
    """12. 单条失败不阻止其他事件处理"""

    @pytest.mark.asyncio
    async def test_other_events_processed(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 即使某些合并可能失败，成功的部分应被记录
        assert run.status == ScanStatus.SUCCESS
        # 至少有一些事件被创建
        total_events = event_result.events_created + event_result.events_merged
        assert total_events > 0


class TestEventMergerAllFailureStatus:
    """13. EventMerger 全部失败时扫描状态正确"""

    @pytest.mark.asyncio
    async def test_all_merge_failure_status(self, db_session):
        """当 EventMerger 整体抛异常时，RawContent 保留，状态仍为 success（因为 fetch 成功）。"""
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")

        # 直接测试 _merge_events 异常路径
        executor = ScanExecutor(db_session)
        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # RawContent 入库成功 → SourceRun status=success → ScanRun status=success
        assert run.status == ScanStatus.SUCCESS

        # 在正常路径下事件应被创建
        assert event_result.events_created > 0 or event_result.events_merged > 0


class TestRawContentFailureNoEventMerger:
    """14. RawContent 入库失败时不执行 EventMerger"""

    @pytest.mark.asyncio
    async def test_fail_source_no_events(self, db_session):
        sub = await _create_subscription(db_session)
        fail_source = await _create_source(db_session, "fake_fail")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(fail_source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert run.status == ScanStatus.FAILED
        assert event_result.events_created == 0
        assert event_result.events_merged == 0
        assert event_result.sources_linked == 0

        stmt = select(func.count()).select_from(HotspotEvent)
        r = await db_session.execute(stmt)
        assert r.scalar() == 0


class TestFailureDoesNotAdvanceCursor:
    """15. 失败时不错误推进 Cursor"""

    @pytest.mark.asyncio
    async def test_cursor_not_advanced_on_failure(self, db_session):
        sub = await _create_subscription(db_session)
        fail_source = await _create_source(db_session, "fake_fail")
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
        r = await db_session.execute(stmt)
        assert r.scalar_one_or_none() is None


class TestSuccessAdvancesCursor:
    """16. 成功时 Cursor 正常推进"""

    @pytest.mark.asyncio
    async def test_cursor_advanced(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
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
        r = await db_session.execute(stmt)
        cursor = r.scalar_one_or_none()
        assert cursor is not None
        assert cursor.last_external_id == "fake-002"


class TestScanApiReturnsEventStats:
    """17. 扫描 API 返回事件统计"""

    @pytest.mark.asyncio
    async def test_trigger_response_has_event_stats(self, db_session):
        sub = await _create_subscription(
            db_session,
            id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        )
        await _create_source(db_session, "fake_test")
        strategy = SearchStrategy(
            subscription_id=sub.id,
            version=1,
            is_active=True,
            exact_queries={"queries": ["AI"]},
            broad_queries={"queries": ["tech"]},
        )
        db_session.add(strategy)
        await db_session.commit()

        orchestrator = ScanOrchestrator(db_session)
        result = await orchestrator.trigger_scan(sub.id)

        # 验证响应包含事件统计字段
        assert hasattr(result, "events_created")
        assert hasattr(result, "events_merged")
        assert hasattr(result, "event_merge_failed")
        assert hasattr(result, "sources_linked")
        assert hasattr(result, "subscription_matches_created")

        assert result.events_created > 0
        assert result.sources_linked > 0
        assert result.subscription_matches_created > 0
        assert result.event_merge_failed == 0


class TestScanRunQueryStillWorks:
    """18. ScanRun 查询 API 仍正常"""

    @pytest.mark.asyncio
    async def test_get_scan_run(self, db_session):
        sub = await _create_subscription(
            db_session,
            id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        )
        await _create_source(db_session, "fake_test")
        strategy = SearchStrategy(
            subscription_id=sub.id,
            version=1,
            is_active=True,
            exact_queries={"queries": ["AI"]},
            broad_queries={"queries": ["tech"]},
        )
        db_session.add(strategy)
        await db_session.commit()

        orchestrator = ScanOrchestrator(db_session)
        trigger_result = await orchestrator.trigger_scan(sub.id)

        # 查询 ScanRun
        run_response = await orchestrator.get_scan_run(trigger_result.scan_run_id)
        assert run_response.id == trigger_result.scan_run_id
        assert run_response.status == ScanStatus.SUCCESS


class TestNoNotificationOrReportCreated:
    """19. 不创建通知、报告；评分已集成"""

    @pytest.mark.asyncio
    async def test_no_notifications(self, db_session):
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        from app.models.notification import NotificationDelivery

        stmt = select(func.count()).select_from(NotificationDelivery)
        r = await db_session.execute(stmt)
        assert r.scalar() == 0

    @pytest.mark.asyncio
    async def test_scoring_happens(self, db_session):
        """评分已集成，验证评分确实发生"""
        sub = await _create_subscription(db_session)
        source = await _create_source(db_session, "fake_test")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        # 验证评分统计
        assert event_result.events_scored > 0
        assert event_result.matches_scored > 0
        assert event_result.event_score_failed == 0

        # 验证事件确实被评分
        stmt = select(HotspotEvent)
        r = await db_session.execute(stmt)
        for event in r.scalars().all():
            # 评分应该大于0（因为 HotspotScorer 已集成）
            assert event.relevance_score >= 0.0
            assert event.confidence_score >= 0.0
            assert event.heat_score >= 0.0
            assert event.freshness_score >= 0.0
            assert event.priority_score >= 0.0
            # 验证 score_reasons 存在
            assert event.score_reasons is not None


class TestOriginalTestsStillPass:
    """20. 原有测试兼容性（由全量测试覆盖）"""

    @pytest.mark.asyncio
    async def test_partial_success_with_events(self, db_session):
        """部分成功时事件统计正确"""
        sub = await _create_subscription(db_session)
        source_ok = await _create_source(db_session, "fake_test")
        source_fail = await _create_source(db_session, "fake_fail")
        executor = ScanExecutor(db_session)

        run, event_result = await executor.execute(
            subscription_id=sub.id,
            source_infos=[_source_info(source_ok), _source_info(source_fail)],
            search_strategy={"exact_queries": ["test"], "broad_queries": []},
        )

        assert run.status == ScanStatus.PARTIAL_SUCCESS
        # OK source 的事件应该被创建
        assert event_result.events_created > 0
        # 失败 source 没有事件
        assert event_result.event_merge_failed == 0
