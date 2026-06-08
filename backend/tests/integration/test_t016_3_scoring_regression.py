"""T016.3 评分回归测试 - 基于 T016.1 真实字段模式"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data_source import DataSource
from app.models.enums import SourceType
from app.models.hotspot_event import HotspotEvent
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.models.subscription import Subscription
from app.services.hotspot_scorer import HotspotScorer


@pytest.mark.asyncio
async def test_scoring_with_real_field_patterns(db_session: AsyncSession):
    """测试评分能正确处理真实数据中可能出现的字段模式（包括 None 值）。

    基于 T016.1 真实扫描结果：
    - title 非空
    - first_published_at 可能为 None
    - 一些 RawContent 字段可能为 None
    - score_reasons 需要安全处理 None 值
    """

    # 1. 创建订阅
    subscription = Subscription(
        id=uuid.uuid4(),
        name="T016.3 回归测试订阅",
        topic="AI and machine learning",
        enabled=True,
    )
    db_session.add(subscription)

    # 2. 创建数据源
    data_source = DataSource(
        id=uuid.uuid4(),
        name="Test Source",
        code="test_source",
        source_type=SourceType.SOCIAL,
        enabled=True,
        configuration={},
    )
    db_session.add(data_source)

    # 3. 创建 SearchStrategy
    strategy = SearchStrategy(
        id=uuid.uuid4(),
        subscription_id=subscription.id,
        is_active=True,
        exact_queries={"queries": ["AI", "machine learning"]},
        broad_queries=None,  # 可能为 None
        english_queries=None,
        chinese_queries=None,
        other_language_queries=None,
        negative_keywords=None,
    )
    db_session.add(strategy)

    # 4. 创建 RawContent（模拟真实数据）
    raw_content = RawContent(
        id=uuid.uuid4(),
        source_id=data_source.id,
        external_id="test-123",
        title="AI breakthrough in 2026",
        content="Content about AI and machine learning",
        content_excerpt="AI breakthrough",
        author_name=None,  # 真实数据可能为 None
        canonical_url="https://example.com/ai-breakthrough",
        published_at=datetime.now(UTC),
    )
    db_session.add(raw_content)

    await db_session.flush()

    # 5. 创建 HotspotEvent
    event = HotspotEvent(
        id=uuid.uuid4(),
        title="AI breakthrough in 2026",
        first_published_at=datetime.now(UTC),
        first_discovered_at=datetime.now(UTC),
        source_count=1,
    )
    db_session.add(event)

    # 6. 创建关联
    # HotspotSource 关系
    from app.models.hotspot_source import HotspotSource

    hotspot_source = HotspotSource(
        hotspot_event_id=event.id,
        raw_content_id=raw_content.id,
    )
    db_session.add(hotspot_source)

    # SubscriptionMatch 关系
    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=event.id,
    )
    db_session.add(match)

    await db_session.commit()

    # 7. 执行评分（不应抛出序列化异常）
    scorer = HotspotScorer(db_session)
    await scorer.score_event(
        event_id=event.id,
        subscription_id=subscription.id,
    )

    # 8. 验证结果
    await db_session.refresh(event)
    await db_session.refresh(match)

    # 验证评分已计算（不应该都是 0）
    assert event.relevance_score > 0, "相关性评分应大于 0"
    assert event.confidence_score >= 0, "可信度评分应非负"
    assert event.heat_score >= 0, "热度评分应非负"
    assert event.freshness_score > 0, "新鲜度评分应大于 0（有发布时间）"
    assert event.priority_score > 0, "优先级评分应大于 0"

    # 验证 score_reasons 已成功填充（不是 None 或 {}）
    assert event.score_reasons is not None, "score_reasons 不应为 None"
    assert len(event.score_reasons) > 0, "score_reasons 应有内容"

    # 验证结构正确性
    assert "relevance" in event.score_reasons
    assert "confidence" in event.score_reasons
    assert "heat" in event.score_reasons
    assert "freshness" in event.score_reasons
    assert "priority" in event.score_reasons

    # 验证每个维度都有 components 和 reasons
    for dimension in event.score_reasons.values():
        assert "components" in dimension
        assert "reasons" in dimension
        assert isinstance(dimension["components"], dict)
        assert isinstance(dimension["reasons"], list)

    # 验证 SubscriptionMatch 也已更新
    assert match.relevance_score > 0, "SubscriptionMatch relevance_score 应大于 0"
    assert match.priority_score > 0, "SubscriptionMatch priority_score 应大于 0"


@pytest.mark.asyncio
async def test_scoring_handles_none_fields_gracefully(db_session: AsyncSession):
    """测试评分能优雅处理所有可能的 None 字段组合。"""

    # 创建最小测试数据
    subscription = Subscription(
        id=uuid.uuid4(),
        name="None 字段测试订阅",
        topic="Test topic",
        enabled=True,
    )
    db_session.add(subscription)

    strategy = SearchStrategy(
        id=uuid.uuid4(),
        subscription_id=subscription.id,
        is_active=True,
        exact_queries=None,  # 测试 None
        broad_queries=None,
        english_queries=None,
        chinese_queries=None,
        other_language_queries=None,
        negative_keywords=None,
    )
    db_session.add(strategy)

    data_source = DataSource(
        id=uuid.uuid4(),
        name="Minimal Source",
        code="minimal_source",
        source_type=SourceType.SOCIAL,
        enabled=True,
        configuration={},
    )
    db_session.add(data_source)

    # 创建字段为 None 的 RawContent
    raw_content = RawContent(
        id=uuid.uuid4(),
        source_id=data_source.id,
        external_id="minimal-123",
        title="Test title",
        content=None,  # 可能为 None
        content_excerpt=None,
        author_name=None,
        canonical_url=None,
        published_at=None,  # 可能为 None
    )
    db_session.add(raw_content)

    # 创建 first_published_at 为 None 的事件
    event = HotspotEvent(
        id=uuid.uuid4(),
        title="Test event",
        first_published_at=None,  # None 值
        first_discovered_at=datetime.now(UTC),
        source_count=1,
    )
    db_session.add(event)

    await db_session.flush()

    from app.models.hotspot_source import HotspotSource

    hotspot_source = HotspotSource(
        hotspot_event_id=event.id,
        raw_content_id=raw_content.id,
    )
    db_session.add(hotspot_source)

    match = SubscriptionMatch(
        subscription_id=subscription.id,
        hotspot_event_id=event.id,
    )
    db_session.add(match)

    await db_session.commit()

    # 评分不应抛出异常
    scorer = HotspotScorer(db_session)
    await scorer.score_event(
        event_id=event.id,
        subscription_id=subscription.id,
    )

    # 验证结果
    await db_session.refresh(event)
    await db_session.refresh(match)

    # 即使字段为 None，评分也应该成功计算
    assert event.relevance_score >= 0
    assert event.confidence_score >= 0
    assert event.heat_score >= 0
    assert event.freshness_score >= 0  # 可能使用默认值
    assert event.priority_score >= 0

    # score_reasons 必须成功序列化
    assert event.score_reasons is not None
    assert isinstance(event.score_reasons, dict)
