"""日报生成服务测试"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.enums import (
    MonitoringMode,
    ReportType,
    VerificationStatus,
)
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.models.subscription import Subscription
from app.schemas.report import ReportGenerateRequest
from app.services.report_service import ReportService


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """创建临时数据库 Session。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)

    maker = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with maker() as session:
        yield session

    await engine.dispose()


@pytest.mark.asyncio
async def test_generate_report_with_hotspots(db_session: AsyncSession):
    """测试生成包含热点的报告。"""
    # 1. 创建订阅
    subscription = Subscription(
        name="Test Subscription",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()

    # 2. 创建搜索策略
    strategy = SearchStrategy(
        subscription_id=subscription.id,
        is_active=True,
        exact_queries={"queries": ["test"]},
    )
    db_session.add(strategy)
    await db_session.flush()

    # 3. 创建热点事件
    now = datetime.now(UTC)
    hotspot = HotspotEvent(
        title="Test Hotspot",
        original_title="Test Hotspot",
        summary="Test summary for report generation",
        original_language="zh",
        event_type="test",
        first_published_at=now,
        first_discovered_at=now,
        last_updated_at=now,
        source_count=2,
        official_source_count=1,
        relevance_score=85.0,
        confidence_score=90.0,
        heat_score=75.0,
        freshness_score=80.0,
        priority_score=88.0,
        verification_status=VerificationStatus.CONFIRMED,
        trend_status="new",
    )
    db_session.add(hotspot)
    await db_session.flush()

    # 4. 创建来源和原始内容
    # RawContent 需要 source_id，先创建一个虚拟 DataSource
    from app.models.data_source import DataSource

    data_source = DataSource(
        code="test_source",
        name="Test Source",
        source_type="news",
        enabled=True,
        trust_level=50,
        requires_api_key=False,
    )
    db_session.add(data_source)
    await db_session.flush()

    raw_content = RawContent(
        source_id=data_source.id,
        external_id="test_123456",
        source_url="https://example.com/test",
        title="Test Article",
        content="Test content",
        raw_metadata={},
    )
    db_session.add(raw_content)
    await db_session.flush()

    source = HotspotSource(
        hotspot_event_id=hotspot.id,
        raw_content_id=raw_content.id,
    )
    db_session.add(source)
    await db_session.flush()

    # 5. 创建订阅匹配
    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=hotspot.id,
        relevance_score=85.0,
        priority_score=88.0,
        match_reasons={"exact_match": True},
    )
    db_session.add(match)
    await db_session.flush()

    await db_session.commit()

    # 6. 生成报告（使用明确的时间窗口以确保热点在范围内）
    service = ReportService(db_session)
    # 使用热点时间作为窗口结束点，确保热点在窗口内
    window_end = hotspot.first_published_at + timedelta(minutes=1)
    window_start = window_end - timedelta(hours=24)
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        report_type=ReportType.DAILY,
        window_start=window_start,
        window_end=window_end,
    )

    report = await service.generate_report(request)

    # 验证报告
    assert report.subscription_id == subscription.id
    assert report.report_type == ReportType.DAILY
    assert report.item_count == 1
    assert report.title is not None
    assert report.content is not None

    # 验证 JSON 内容
    import json

    content_data = json.loads(report.content)
    assert "statistics" in content_data
    assert content_data["statistics"]["total_count"] == 1
    assert "top_hotspots" in content_data
    assert len(content_data["top_hotspots"]) == 1
    assert content_data["top_hotspots"][0]["title"] == "Test Hotspot"
    assert "primary_url" in content_data["top_hotspots"][0]


@pytest.mark.asyncio
async def test_generate_report_empty(db_session: AsyncSession):
    """测试生成空报告（无热点）。"""
    # 创建订阅
    subscription = Subscription(
        name="Empty Subscription",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()
    await db_session.commit()

    # 生成报告
    service = ReportService(db_session)
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        report_type=ReportType.DAILY,
    )

    report = await service.generate_report(request)

    # 验证空报告
    assert report.item_count == 0
    assert report.content is not None

    import json

    content_data = json.loads(report.content)
    assert content_data["statistics"]["total_count"] == 0
    assert len(content_data["top_hotspots"]) == 0


@pytest.mark.asyncio
async def test_generate_report_idempotent(db_session: AsyncSession):
    """测试报告生成幂等性。"""
    # 创建订阅
    subscription = Subscription(
        name="Idempotent Test",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()

    # 创建热点
    now = datetime.now(UTC)
    hotspot = HotspotEvent(
        title="Idempotent Hotspot",
        original_title="Idempotent Hotspot",
        summary="Test",
        original_language="zh",
        event_type="test",
        first_published_at=now,
        first_discovered_at=now,
        last_updated_at=now,
        source_count=1,
        official_source_count=0,
        relevance_score=80.0,
        confidence_score=85.0,
        heat_score=70.0,
        freshness_score=75.0,
        priority_score=82.0,
        verification_status=VerificationStatus.CONFIRMED,
        trend_status="new",
    )
    db_session.add(hotspot)
    await db_session.flush()

    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=hotspot.id,
        relevance_score=80.0,
        priority_score=82.0,
        match_reasons={"exact_match": True},
    )
    db_session.add(match)
    await db_session.flush()

    await db_session.commit()

    # 生成两次相同报告（明确指定时间窗口）
    service = ReportService(db_session)
    window_start = now - timedelta(hours=24)
    window_end = now
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        report_type=ReportType.DAILY,
        window_start=window_start,
        window_end=window_end,
    )

    report1 = await service.generate_report(request)
    report2 = await service.generate_report(request)

    # 验证幂等：返回相同的报告
    assert report1.id == report2.id
    assert report1.item_count == report2.item_count


@pytest.mark.asyncio
async def test_generate_report_invalid_time_range(db_session: AsyncSession):
    """测试非法时间范围。"""
    service = ReportService(db_session)

    # window_start >= window_end
    with pytest.raises(ValueError, match="window_start must be before window_end"):
        request = ReportGenerateRequest(
            subscription_id=uuid.uuid4(),
            window_start=datetime.now(UTC),
            window_end=datetime.now(UTC) - timedelta(hours=1),
        )
        await service.generate_report(request)

    # 时间范围太大
    with pytest.raises(ValueError, match="Time window too large"):
        request = ReportGenerateRequest(
            subscription_id=uuid.uuid4(),
            window_start=datetime.now(UTC) - timedelta(days=31),
            window_end=datetime.now(UTC),
        )
        await service.generate_report(request)


@pytest.mark.asyncio
async def test_generate_report_custom_time_range(db_session: AsyncSession):
    """测试自定义时间范围。"""
    subscription = Subscription(
        name="Custom Range Test",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()

    now = datetime.now(UTC)
    hotspot = HotspotEvent(
        title="Custom Range Hotspot",
        original_title="Custom Range Hotspot",
        summary="Test",
        original_language="zh",
        event_type="test",
        first_published_at=now - timedelta(hours=2),
        first_discovered_at=now - timedelta(hours=2),
        last_updated_at=now,
        source_count=1,
        official_source_count=0,
        relevance_score=80.0,
        confidence_score=85.0,
        heat_score=70.0,
        freshness_score=75.0,
        priority_score=82.0,
        verification_status=VerificationStatus.CONFIRMED,
        trend_status="new",
    )
    db_session.add(hotspot)
    await db_session.flush()

    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=hotspot.id,
        relevance_score=80.0,
        priority_score=82.0,
        match_reasons={"exact_match": True},
    )
    db_session.add(match)
    await db_session.flush()

    await db_session.commit()

    # 自定义时间范围（3小时内）
    service = ReportService(db_session)
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        window_start=now - timedelta(hours=3),
        window_end=now,
    )

    report = await service.generate_report(request)

    # 验证
    assert report.item_count == 1
    import json

    content_data = json.loads(report.content)
    assert content_data["statistics"]["total_count"] == 1


@pytest.mark.asyncio
async def test_global_report(db_session: AsyncSession):
    """测试全局报告（无 subscription_id）。"""
    # 创建虚拟全局订阅（因为 Report.subscription_id 是外键）
    global_subscription_id = uuid.UUID("00000000-0000-0000-0000-000000000000")
    global_sub = Subscription(
        id=global_subscription_id,
        name="Global Virtual Subscription",
        topic="ALL",
        enabled=False,
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        scan_frequency="24h",
        summary_language="original",
    )
    db_session.add(global_sub)
    await db_session.flush()

    service = ReportService(db_session)
    request = ReportGenerateRequest(
        subscription_id=None,  # 全局报告
        report_type=ReportType.DAILY,
    )

    report = await service.generate_report(request)

    # 验证全局报告使用虚拟订阅 ID
    assert report.subscription_id == uuid.UUID("00000000-0000-0000-0000-000000000000")
    assert report.item_count == 0  # 应该没有热点


@pytest.mark.asyncio
async def test_report_url_safety(db_session: AsyncSession):
    """测试 URL 安全过滤。"""
    subscription = Subscription(
        name="URL Safety Test",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()

    now = datetime.now(UTC)
    hotspot = HotspotEvent(
        title="URL Safety Hotspot",
        original_title="URL Safety Hotspot",
        summary="Test",
        original_language="zh",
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
    db_session.add(hotspot)
    await db_session.flush()

    # 创建多个来源（包括非法 URL）
    from app.models.data_source import DataSource

    data_source = DataSource(
        code="url_test_source",
        name="URL Test Source",
        source_type="news",
        enabled=True,
        trust_level=50,
        requires_api_key=False,
    )
    db_session.add(data_source)
    await db_session.flush()

    urls = [
        "https://example.com/good",  # 合法
        "http://example.org/good",  # 合法
        "javascript:alert('xss')",  # 非法
        "ftp://example.com/bad",  # 非法
    ]

    for i, url in enumerate(urls):
        raw_content = RawContent(
            source_id=data_source.id,
            external_id=f"url_test_{i}",
            source_url=url,
            title=f"URL Test {i}",
            raw_metadata={},
        )
        db_session.add(raw_content)
        await db_session.flush()

        source = HotspotSource(
            hotspot_event_id=hotspot.id,
            raw_content_id=raw_content.id,
        )
        db_session.add(source)
        await db_session.flush()

    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=hotspot.id,
        relevance_score=80.0,
        priority_score=82.0,
        match_reasons={"exact_match": True},
    )
    db_session.add(match)
    await db_session.flush()

    await db_session.commit()

    # 生成报告（使用明确的时间窗口以确保热点在范围内）
    service = ReportService(db_session)
    # 使用热点时间作为窗口结束点，确保热点在窗口内
    window_end = hotspot.first_published_at + timedelta(minutes=1)
    window_start = window_end - timedelta(hours=24)
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        report_type=ReportType.DAILY,
        window_start=window_start,
        window_end=window_end,
    )

    report = await service.generate_report(request)

    # 验证只有合法 URL 出现在报告中
    import json

    content_data = json.loads(report.content)
    assert content_data["statistics"]["total_count"] == 1
    assert len(content_data["top_hotspots"]) == 1

    hotspot_data = content_data["top_hotspots"][0]
    assert "primary_url" in hotspot_data
    # primary_url 应该是第一个合法的 URL
    assert hotspot_data["primary_url"] is not None
    assert hotspot_data["primary_url"].startswith("http")


@pytest.mark.asyncio
async def test_report_sorting(db_session: AsyncSession):
    """测试热点排序。"""
    subscription = Subscription(
        name="Sorting Test",
        topic="Test",
        monitoring_mode=MonitoringMode.EXACT_MONITORING,
        enabled=True,
        scan_frequency="1h",
        summary_language="original",
    )
    db_session.add(subscription)
    await db_session.flush()

    now = datetime.now(UTC)

    # 创建多个热点，不同的优先级和可信度
    priorities = [
        (95.0, 85.0),  # 高优先级，中可信度
        (90.0, 95.0),  # 中优先级，高可信度
        (85.0, 90.0),  # 中优先级，中可信度
    ]

    for i, (priority, confidence) in enumerate(priorities):
        hotspot = HotspotEvent(
            title=f"Hotspot {i}",
            original_title=f"Hotspot {i}",
            summary=f"Summary {i}",
            original_language="zh",
            event_type="test",
            first_published_at=now - timedelta(hours=i + 1),
            first_discovered_at=now - timedelta(hours=i + 1),
            last_updated_at=now,
            source_count=1,
            official_source_count=0,
            relevance_score=80.0,
            confidence_score=confidence,
            heat_score=70.0,
            freshness_score=75.0,
            priority_score=priority,
            verification_status=VerificationStatus.CONFIRMED,
            trend_status="new",
        )
        db_session.add(hotspot)
        await db_session.flush()

        match = SubscriptionMatch(
            subscription_id=subscription.id,
            hotspot_event_id=hotspot.id,
            relevance_score=80.0,
            priority_score=priority,
            match_reasons={"exact_match": True},
        )
        db_session.add(match)
        await db_session.flush()

    await db_session.commit()

    # 生成报告（使用明确的时间窗口以确保热点在范围内）
    service = ReportService(db_session)
    # 使用最晚的热点时间作为窗口结束点，确保所有热点在窗口内
    # priorities 中的每个元素 (priority, confidence) 对应一个热点，按创建顺序 i=0,1,2
    # first_published_at 分别为 now - 1h, now - 2h, now - 3h
    latest_time = now - timedelta(hours=1)  # i=0 时最晚
    window_end = latest_time + timedelta(minutes=1)
    window_start = window_end - timedelta(hours=24)
    request = ReportGenerateRequest(
        subscription_id=subscription.id,
        report_type=ReportType.DAILY,
        window_start=window_start,
        window_end=window_end,
    )

    report = await service.generate_report(request)

    # 验证排序
    import json

    content_data = json.loads(report.content)
    assert content_data["statistics"]["total_count"] == 3

    top_hotspots = content_data["top_hotspots"]
    # 应该按 priority desc, confidence desc 排序
    assert top_hotspots[0]["priority_score"] == 95.0
    assert top_hotspots[1]["priority_score"] == 90.0
    assert top_hotspots[2]["priority_score"] == 85.0
