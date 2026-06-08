"""AI Hot Radar - T015 Hotspot Scoring 测试

使用临时数据库，不访问真实网络，不调用 OpenRouter。
覆盖 36 个测试场景。
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.data_source import DataSource
from app.models.enums import SourceType, VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.models.subscription import Subscription
from app.services.hotspot_scorer import HotspotScorer, HotspotScoreResult
from app.services.scoring_rules import SCORE_MAX, SCORE_MIN, clamp_score, safe_log_normalize

# ============================================================
# Fixtures
# ============================================================


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _now() -> datetime:
    return datetime.now(UTC)


async def _setup_subscription(session: AsyncSession) -> Subscription:
    sub = Subscription(
        id=uuid.uuid4(),
        name="Test Sub",
        topic="Claude Code",
        monitoring_mode="exact_monitoring",
        enabled=True,
    )
    session.add(sub)
    await session.flush()
    return sub


async def _setup_strategy(
    session: AsyncSession,
    subscription_id: uuid.UUID,
    exact_queries: list[str] | None = None,
    broad_queries: list[str] | None = None,
    negative_keywords: list[str] | None = None,
) -> SearchStrategy:
    strategy = SearchStrategy(
        subscription_id=subscription_id,
        version=1,
        is_active=True,
        exact_queries={"queries": exact_queries or ["Claude Code"]},
        broad_queries={"queries": broad_queries or []},
        negative_keywords={"queries": negative_keywords or []},
    )
    session.add(strategy)
    await session.flush()
    return strategy


async def _create_source(
    session: AsyncSession,
    source_type: SourceType = SourceType.SOCIAL,
    trust_level: int = 50,
    **kw,
) -> DataSource:
    uid = uuid.uuid4().hex[:8]
    ds = DataSource(
        id=uuid.uuid4(),
        code=kw.get("code", f"test_{source_type.value}_{uid}"),
        name=kw.get("name", f"Source {source_type.value} {uid}"),
        source_type=source_type,
        enabled=True,
        trust_level=trust_level,
    )
    session.add(ds)
    await session.flush()
    return ds


async def _create_raw(
    session: AsyncSession,
    source_id: uuid.UUID,
    title: str = "Test Title",
    content: str = "Test content",
    is_official: bool = False,
    published_at: datetime | None = None,
    engagement_metrics: dict | None = None,
    source_type: str = "SOCIAL",
    **kw,
) -> RawContent:
    raw = RawContent(
        id=uuid.uuid4(),
        source_id=source_id,
        external_id=kw.get("external_id", f"test-{uuid.uuid4().hex[:8]}"),
        source_type=source_type,
        source_url=kw.get("source_url", f"https://example.com/{uuid.uuid4().hex[:8]}"),
        canonical_url=kw.get("canonical_url", None),
        title=title,
        content=content,
        content_excerpt=content[:500] if content else None,
        published_at=published_at or _now(),
        is_official=is_official,
        engagement_metrics=engagement_metrics,
        content_hash=uuid.uuid4().hex,
    )
    session.add(raw)
    await session.flush()
    return raw


async def _create_event(
    session: AsyncSession,
    title: str = "Test Event",
    source_count: int = 0,
    official_source_count: int = 0,
    first_published_at: datetime | None = None,
) -> HotspotEvent:
    event = HotspotEvent(
        id=uuid.uuid4(),
        title=title,
        original_title=title,
        source_count=source_count,
        official_source_count=official_source_count,
        first_published_at=first_published_at or _now(),
        first_discovered_at=_now(),
        last_updated_at=_now(),
    )
    session.add(event)
    await session.flush()
    return event


async def _link_source(
    session: AsyncSession,
    event_id: uuid.UUID,
    raw_content_id: uuid.UUID,
) -> HotspotSource:
    hs = HotspotSource(
        hotspot_event_id=event_id,
        raw_content_id=raw_content_id,
        relationship_type="url_match",
    )
    session.add(hs)
    await session.flush()
    return hs


async def _create_match(
    session: AsyncSession,
    subscription_id: uuid.UUID,
    event_id: uuid.UUID,
) -> SubscriptionMatch:
    match = SubscriptionMatch(
        subscription_id=subscription_id,
        hotspot_event_id=event_id,
    )
    session.add(match)
    await session.flush()
    return match


async def _build_full_event(
    session: AsyncSession,
    sub: Subscription,
    title: str = "Claude Code 4.0 Released",
    content: str = "Claude Code 4.0 has been released with new features",
    is_official: bool = False,
    source_type: SourceType = SourceType.SOCIAL,
    engagement: dict | None = None,
    published_at: datetime | None = None,
) -> tuple[HotspotEvent, RawContent]:
    """快速构建完整的事件链路。"""
    ds = await _create_source(session, source_type=source_type)
    raw = await _create_raw(
        session,
        source_id=ds.id,
        title=title,
        content=content,
        is_official=is_official,
        engagement_metrics=engagement,
        published_at=published_at,
        source_type=source_type.value,
    )
    event = await _create_event(
        session,
        title=title,
        source_count=1,
        official_source_count=1 if is_official else 0,
        first_published_at=published_at,
    )
    await _link_source(session, event.id, raw.id)
    await _create_match(session, sub.id, event.id)
    return event, raw


# ============================================================
# Helper: score and verify
# ============================================================


async def _score(session: AsyncSession, event: HotspotEvent, sub: Subscription) -> HotspotScoreResult:
    scorer = HotspotScorer(session)
    return await scorer.score_event(event.id, sub.id)


# ============================================================
# Tests: Relevance 相关性
# ============================================================


class TestRelevance:
    @pytest.mark.asyncio
    async def test_exact_query_title_hit_high_score(self, db_session):
        """1. exact query 标题命中获得高分"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id, exact_queries=["Claude Code"])
        event, _ = await _build_full_event(db_session, sub, title="Claude Code 4.0 Released")
        result = await _score(db_session, event, sub)
        assert result.relevance.score >= 60.0

    @pytest.mark.asyncio
    async def test_content_hit_lower_than_title(self, db_session):
        """2. 正文命中低于标题命中"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id, exact_queries=["Claude Code"])
        # Title hit
        event1, _ = await _build_full_event(
            db_session,
            sub,
            title="Claude Code 4.0 Released",
            content="New version of the tool is now available",
        )
        r1 = await _score(db_session, event1, sub)
        # Content only hit
        event2, _ = await _build_full_event(
            db_session,
            sub,
            title="New AI Tool Released",
            content="Claude Code is great for development workflows",
        )
        r2 = await _score(db_session, event2, sub)
        assert r1.relevance.score >= r2.relevance.score

    @pytest.mark.asyncio
    async def test_broad_query_domain_discovery(self, db_session):
        """3. broad query 在 domain discovery 中有效"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id, broad_queries=["AI", "machine learning"])
        event, _ = await _build_full_event(db_session, sub, title="AI Breakthrough in Machine Learning")
        result = await _score(db_session, event, sub)
        assert result.relevance.score >= 40.0

    @pytest.mark.asyncio
    async def test_negative_keyword_penalty(self, db_session):
        """4. negative keyword 明显扣分"""
        sub = await _setup_subscription(db_session)
        # Without negative
        await _setup_strategy(db_session, sub.id, exact_queries=["Claude Code"], negative_keywords=["spam"])
        event1, _ = await _build_full_event(db_session, sub, title="Claude Code Updates")
        r1 = await _score(db_session, event1, sub)
        # With negative hit
        event2, _ = await _build_full_event(db_session, sub, title="Claude Code spam spam Updates")
        r2 = await _score(db_session, event2, sub)
        assert r1.relevance.score > r2.relevance.score

    @pytest.mark.asyncio
    async def test_unrelated_content_low_relevance(self, db_session):
        """5. 完全无关内容相关性低"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id, exact_queries=["Claude Code"])
        event, _ = await _build_full_event(
            db_session,
            sub,
            title="Weather Forecast for Tomorrow",
            content="Rain expected in the afternoon with clear skies by evening",
        )
        result = await _score(db_session, event, sub)
        assert result.relevance.score < 50.0

    @pytest.mark.asyncio
    async def test_chinese_and_case_handling(self, db_session):
        """6. 中文、英文及大小写处理"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id, exact_queries=["Claude Code"])
        event, _ = await _build_full_event(db_session, sub, title="CLAUDE CODE 大更新")
        result = await _score(db_session, event, sub)
        assert result.relevance.score >= 50.0


# ============================================================
# Tests: Confidence 可信度
# ============================================================


class TestConfidence:
    @pytest.mark.asyncio
    async def test_official_single_higher_than_normal(self, db_session):
        """7. 官方单来源高于普通单来源"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event_off, _ = await _build_full_event(db_session, sub, is_official=True, source_type=SourceType.BLOG)
        r_off = await _score(db_session, event_off, sub)
        event_norm, _ = await _build_full_event(db_session, sub, is_official=False, source_type=SourceType.SOCIAL)
        r_norm = await _score(db_session, event_norm, sub)
        assert r_off.confidence.score > r_norm.confidence.score

    @pytest.mark.asyncio
    async def test_multi_source_higher_than_single(self, db_session):
        """8. 多独立来源高于单来源"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        # Single source event
        ds1 = await _create_source(db_session, SourceType.SOCIAL)
        raw1 = await _create_raw(db_session, ds1.id, title="Single Source")
        event = await _create_event(db_session, source_count=1)
        await _link_source(db_session, event.id, raw1.id)
        await _create_match(db_session, sub.id, event.id)
        r_single = await _score(db_session, event, sub)
        # Multi source event
        ds2 = await _create_source(db_session, SourceType.FORUM)
        raw2 = await _create_raw(db_session, ds2.id, title="Multi Source 1")
        ds3 = await _create_source(db_session, SourceType.BLOG)
        raw3 = await _create_raw(db_session, ds3.id, title="Multi Source 2")
        event2 = await _create_event(db_session, source_count=3)
        await _link_source(db_session, event2.id, raw2.id)
        await _link_source(db_session, event2.id, raw3.id)
        await _create_match(db_session, sub.id, event2.id)
        r_multi = await _score(db_session, event2, sub)
        assert r_multi.confidence.score > r_single.confidence.score

    @pytest.mark.asyncio
    async def test_single_twitter_not_high_confidence(self, db_session):
        """9. 单一 Twitter 来源不能高可信"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(
            db_session,
            sub,
            source_type=SourceType.SOCIAL,
            is_official=False,
            engagement={"like_count": 50000, "retweet_count": 10000},
        )
        result = await _score(db_session, event, sub)
        assert result.confidence.score < 70.0

    @pytest.mark.asyncio
    async def test_hn_not_official_fact(self, db_session):
        """10. HN 讨论不被误认为官方事实"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub, source_type=SourceType.FORUM, is_official=False)
        result = await _score(db_session, event, sub)
        assert result.verification_status != VerificationStatus.CONFIRMED

    @pytest.mark.asyncio
    async def test_missing_fields_penalty(self, db_session):
        """11. 字段缺失扣分"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        # Full fields
        event1, _ = await _build_full_event(db_session, sub, title="Full Title", content="Full content")
        r1 = await _score(db_session, event1, sub)
        # Missing fields
        ds = await _create_source(db_session, SourceType.SOCIAL)
        raw = RawContent(
            id=uuid.uuid4(),
            source_id=ds.id,
            external_id=f"test-{uuid.uuid4().hex[:8]}",
            source_type="SOCIAL",
            title=None,
            content=None,
            published_at=None,
            content_hash=uuid.uuid4().hex,
        )
        db_session.add(raw)
        await db_session.flush()
        event2 = await _create_event(db_session, source_count=1)
        await _link_source(db_session, event2.id, raw.id)
        await _create_match(db_session, sub.id, event2.id)
        r2 = await _score(db_session, event2, sub)
        assert r1.confidence.score > r2.confidence.score

    @pytest.mark.asyncio
    async def test_high_heat_not_increase_confidence(self, db_session):
        """12. 热度高不提高 confidence"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event_low, _ = await _build_full_event(db_session, sub, engagement={"like_count": 10})
        r_low = await _score(db_session, event_low, sub)
        event_high, _ = await _build_full_event(
            db_session, sub, engagement={"like_count": 100000, "retweet_count": 50000}
        )
        r_high = await _score(db_session, event_high, sub)
        # Same source setup → confidence should be similar
        assert abs(r_high.confidence.score - r_low.confidence.score) < 5.0


# ============================================================
# Tests: Heat 热度
# ============================================================


class TestHeat:
    @pytest.mark.asyncio
    async def test_twitter_high_engagement_higher(self, db_session):
        """13. Twitter 高互动内容高于低互动内容"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        # Low engagement
        ds = await _create_source(db_session, SourceType.SOCIAL)
        raw_low = await _create_raw(
            db_session,
            ds.id,
            engagement_metrics={"like_count": 5},
            source_type="SOCIAL",
        )
        event_low = await _create_event(db_session, source_count=1)
        await _link_source(db_session, event_low.id, raw_low.id)
        await _create_match(db_session, sub.id, event_low.id)
        r_low = await _score(db_session, event_low, sub)

        # High engagement
        ds2 = await _create_source(db_session, SourceType.SOCIAL)
        raw_high = await _create_raw(
            db_session,
            ds2.id,
            engagement_metrics={"like_count": 5000, "retweet_count": 1000},
            source_type="SOCIAL",
        )
        event_high = await _create_event(db_session, source_count=1)
        await _link_source(db_session, event_high.id, raw_high.id)
        await _create_match(db_session, sub.id, event_high.id)
        r_high = await _score(db_session, event_high, sub)
        assert r_high.heat.score > r_low.heat.score

    @pytest.mark.asyncio
    async def test_hn_points_comments_correct(self, db_session):
        """14. HN points/comments 正确参与"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(
            db_session,
            sub,
            source_type=SourceType.FORUM,
            engagement={"points": 500, "num_comments": 200},
        )
        result = await _score(db_session, event, sub)
        assert result.heat.score > 5.0

    @pytest.mark.asyncio
    async def test_rss_no_fake_heat(self, db_session):
        """15. RSS 无互动时不伪造高热度"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub, source_type=SourceType.BLOG, engagement=None)
        result = await _score(db_session, event, sub)
        assert result.heat.score <= 20.0

    @pytest.mark.asyncio
    async def test_extreme_values_normalized(self, db_session):
        """16. 极端互动值经过归一化"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(
            db_session,
            sub,
            engagement={"like_count": 10000000, "view_count": 999999999},
        )
        result = await _score(db_session, event, sub)
        assert result.heat.score <= 100.0

    @pytest.mark.asyncio
    async def test_negative_values_safe(self, db_session):
        """17. 非法负值安全处理"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(
            db_session,
            sub,
            engagement={"like_count": -100, "retweet_count": -50},
        )
        result = await _score(db_session, event, sub)
        assert result.heat.score >= SCORE_MIN

    @pytest.mark.asyncio
    async def test_engagement_metrics_not_modified(self, db_session):
        """18. 不修改原始 engagement_metrics"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        original = {"like_count": 100, "retweet_count": 50}
        event, raw = await _build_full_event(db_session, sub, engagement=dict(original))
        await _score(db_session, event, sub)
        assert raw.engagement_metrics == original


# ============================================================
# Tests: Freshness 新鲜度
# ============================================================


class TestFreshness:
    @pytest.mark.asyncio
    async def test_within_1h_high_score(self, db_session):
        """19. 1 小时内高分"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub, published_at=datetime.now(UTC) - timedelta(minutes=30))
        result = await _score(db_session, event, sub)
        assert result.freshness.score >= 80.0

    @pytest.mark.asyncio
    async def test_24h_lower_than_1h(self, db_session):
        """20. 24 小时内容低于 1 小时内容"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event_1h, _ = await _build_full_event(db_session, sub, published_at=datetime.now(UTC) - timedelta(minutes=30))
        r1 = await _score(db_session, event_1h, sub)
        event_24h, _ = await _build_full_event(db_session, sub, published_at=datetime.now(UTC) - timedelta(hours=12))
        r2 = await _score(db_session, event_24h, sub)
        assert r1.freshness.score > r2.freshness.score

    @pytest.mark.asyncio
    async def test_72h_continues_decay(self, db_session):
        """21. 72 小时内容继续衰减"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        old_time = datetime.now(UTC) - timedelta(hours=48)
        event, _ = await _build_full_event(db_session, sub, published_at=old_time)
        event.first_discovered_at = old_time
        await db_session.flush()
        result = await _score(db_session, event, sub)
        assert result.freshness.score < 50.0

    @pytest.mark.asyncio
    async def test_7d_low_score(self, db_session):
        """22. 7 天内容低分"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        old_time = datetime.now(UTC) - timedelta(days=8)
        event, _ = await _build_full_event(db_session, sub, published_at=old_time)
        event.first_discovered_at = old_time
        await db_session.flush()
        result = await _score(db_session, event, sub)
        assert result.freshness.score <= 25.0

    @pytest.mark.asyncio
    async def test_future_timestamp_safe(self, db_session):
        """23. 未来时间戳安全限制"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub, published_at=datetime.now(UTC) + timedelta(hours=10))
        result = await _score(db_session, event, sub)
        assert result.freshness.score <= 100.0

    @pytest.mark.asyncio
    async def test_no_published_at_uses_discovered(self, db_session):
        """24. 缺少发布时间时使用 discovered_at"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        event.first_published_at = None
        event.first_discovered_at = datetime.now(UTC) - timedelta(hours=2)
        await db_session.flush()
        result = await _score(db_session, event, sub)
        assert result.freshness.score > 0.0


# ============================================================
# Tests: Priority & VerificationStatus
# ============================================================


class TestPriorityAndVerification:
    @pytest.mark.asyncio
    async def test_weight_formula_correct(self, db_session):
        """25. 权重公式正确"""
        from app.services.scoring_rules import (
            PRIORITY_WEIGHT_CONFIDENCE,
            PRIORITY_WEIGHT_FRESHNESS,
            PRIORITY_WEIGHT_HEAT,
            PRIORITY_WEIGHT_RELEVANCE,
        )

        total = (
            PRIORITY_WEIGHT_RELEVANCE + PRIORITY_WEIGHT_CONFIDENCE + PRIORITY_WEIGHT_HEAT + PRIORITY_WEIGHT_FRESHNESS
        )
        assert abs(total - 1.0) < 1e-9

    @pytest.mark.asyncio
    async def test_all_scores_in_range(self, db_session):
        """26. 各分数范围均在 0～100"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        result = await _score(db_session, event, sub)
        for name, score in result.all_scores.items():
            assert SCORE_MIN <= score <= SCORE_MAX, f"{name}={score} out of range"

    @pytest.mark.asyncio
    async def test_deterministic_same_input(self, db_session):
        """27. 相同输入结果一致"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        r1 = await _score(db_session, event, sub)
        r2 = await _score(db_session, event, sub)
        assert abs(r1.priority.score - r2.priority.score) < 0.01

    @pytest.mark.asyncio
    async def test_official_source_affects_verification(self, db_session):
        """28. 官方来源影响 verification_status"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        # Official blog + multi source → should get CONFIRMED or LIKELY_TRUE
        ds1 = await _create_source(db_session, SourceType.BLOG)
        raw1 = await _create_raw(db_session, ds1.id, title="Official", is_official=True, source_type="BLOG")
        ds2 = await _create_source(db_session, SourceType.FORUM)
        raw2 = await _create_raw(db_session, ds2.id, title="Forum Post")
        event = await _create_event(db_session, source_count=2, official_source_count=1)
        await _link_source(db_session, event.id, raw1.id)
        await _link_source(db_session, event.id, raw2.id)
        await _create_match(db_session, sub.id, event.id)
        result = await _score(db_session, event, sub)
        assert result.verification_status in (
            VerificationStatus.CONFIRMED,
            VerificationStatus.LIKELY_TRUE,
        )

    @pytest.mark.asyncio
    async def test_multi_source_status_correct(self, db_session):
        """29. 多来源状态正确"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        ds1 = await _create_source(db_session, SourceType.FORUM)
        raw1 = await _create_raw(db_session, ds1.id, title="Forum 1")
        ds2 = await _create_source(db_session, SourceType.BLOG)
        raw2 = await _create_raw(db_session, ds2.id, title="Blog 1")
        event = await _create_event(db_session, source_count=2)
        await _link_source(db_session, event.id, raw1.id)
        await _link_source(db_session, event.id, raw2.id)
        await _create_match(db_session, sub.id, event.id)
        result = await _score(db_session, event, sub)
        assert result.verification_status in (
            VerificationStatus.LIKELY_TRUE,
            VerificationStatus.NEEDS_VERIFICATION,
        )

    @pytest.mark.asyncio
    async def test_single_unofficial_needs_verification(self, db_session):
        """30. 单一非官方来源保持待验证"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub, is_official=False, source_type=SourceType.SOCIAL)
        result = await _score(db_session, event, sub)
        assert result.verification_status in (
            VerificationStatus.NEEDS_VERIFICATION,
            VerificationStatus.SUSPICIOUS,
        )

    @pytest.mark.asyncio
    async def test_high_heat_low_conf_stays_unverified(self, db_session):
        """31. 高热度低可信内容不会变为已验证"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(
            db_session,
            sub,
            is_official=False,
            source_type=SourceType.SOCIAL,
            engagement={"like_count": 50000, "retweet_count": 20000, "view_count": 1000000},
        )
        result = await _score(db_session, event, sub)
        assert result.verification_status != VerificationStatus.CONFIRMED

    @pytest.mark.asyncio
    async def test_subscription_match_updated(self, db_session):
        """32. SubscriptionMatch 分数正确更新"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        await _score(db_session, event, sub)
        stmt = select(SubscriptionMatch).where(
            SubscriptionMatch.subscription_id == sub.id,
            SubscriptionMatch.hotspot_event_id == event.id,
        )
        r = await db_session.execute(stmt)
        match = r.scalar_one()
        assert match.relevance_score > 0
        assert match.priority_score > 0

    @pytest.mark.asyncio
    async def test_hotspot_event_scores_updated(self, db_session):
        """33. HotspotEvent 五维评分正确更新"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        await _score(db_session, event, sub)
        stmt = select(HotspotEvent).where(HotspotEvent.id == event.id)
        r = await db_session.execute(stmt)
        updated = r.scalar_one()
        assert updated.relevance_score > 0
        assert updated.confidence_score > 0
        assert updated.heat_score >= 0
        assert updated.freshness_score > 0
        assert updated.priority_score > 0
        assert updated.score_reasons is not None

    @pytest.mark.asyncio
    async def test_repeat_scoring_idempotent(self, db_session):
        """34. 重复评分幂等"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        r1 = await _score(db_session, event, sub)
        r2 = await _score(db_session, event, sub)
        assert abs(r1.priority.score - r2.priority.score) < 0.01

    @pytest.mark.asyncio
    async def test_no_notifications_created(self, db_session):
        """35. 不创建通知和 Report"""
        sub = await _setup_subscription(db_session)
        await _setup_strategy(db_session, sub.id)
        event, _ = await _build_full_event(db_session, sub)
        await _score(db_session, event, sub)
        from app.models.notification import NotificationDelivery

        stmt = select(func.count()).select_from(NotificationDelivery)
        r = await db_session.execute(stmt)
        assert r.scalar() == 0


# ============================================================
# Tests: Scoring rules unit tests
# ============================================================


class TestScoringRulesUnit:
    def test_clamp_score_in_range(self):
        assert clamp_score(50.0) == 50.0
        assert clamp_score(-10.0) == SCORE_MIN
        assert clamp_score(150.0) == SCORE_MAX

    def test_safe_log_normalize(self):
        assert safe_log_normalize(0, 15.0) == SCORE_MIN
        assert safe_log_normalize(-5, 15.0) == SCORE_MIN
        assert safe_log_normalize(100, 15.0) > 0
        assert safe_log_normalize(100, 15.0) <= 100.0

    def test_safe_log_normalize_extreme(self):
        result = safe_log_normalize(1e9, 15.0)
        assert result <= 100.0
