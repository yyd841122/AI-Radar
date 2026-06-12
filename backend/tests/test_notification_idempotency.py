"""幂等去重回归测试

测试同一订阅和热点连续两次调用应该只发送一次真实 HTTP 请求。
"""
import pytest
import pytest_asyncio
import uuid
from unittest.mock import AsyncMock, patch, Mock
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload
from sqlalchemy import select

from app.db.init_db import init_test_db
from app.services.notification_service import NotificationService
from app.models.enums import (
    MonitoringMode,
    NotificationChannel,
    VerificationStatus,
    DeliveryType,
)
from app.models.subscription import Subscription
from app.models.notification import NotificationRule
from app.models.search_strategy import SearchStrategy
from app.models.hotspot_event import HotspotEvent
from app.models.match import SubscriptionMatch


# ============================================================
# Fixtures
# ============================================================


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


# ============================================================
# Tests
# ============================================================


@pytest.mark.asyncio
async def test_idempotent_send_same_subscription_same_event(db_session: AsyncSession):
    """测试同一订阅和热点连续两次调用只发送一次真实 HTTP 请求。

    这是一个回归测试，用于验证幂等键去重功能。
    """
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

    # 3. 创建飞书通知规则
    notification_rule = NotificationRule(
        subscription_id=subscription.id,
        channel=NotificationChannel.FEISHU_BOT,
        enabled=True,
        delivery_type=DeliveryType.IMMEDIATE,
        minimum_relevance_score=0.0,
        minimum_confidence_score=0.0,
        minimum_priority_score=0.0,
    )
    db_session.add(notification_rule)
    await db_session.flush()

    # 4. 创建热点事件
    hotspot = HotspotEvent(
        title="Test Hotspot",
        original_title="Test Hotspot",
        summary="Test summary",
        original_language="zh",
        event_type="test",
        first_published_at=datetime.now(UTC),
        first_discovered_at=datetime.now(UTC),
        last_updated_at=datetime.now(UTC),
        source_count=1,
        official_source_count=0,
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

    # 提交所有数据
    await db_session.commit()

    # 重新加载订阅（预加载 notification_rules）
    from sqlalchemy import select
    stmt = select(Subscription).options(selectinload(Subscription.notification_rules)).where(Subscription.id == subscription.id)
    result = await db_session.execute(stmt)
    subscription = result.scalars().first()

    # 6. Mock 飞书客户端响应
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json = Mock(return_value={"code": 0, "msg": "success"})

    http_call_count = {"count": 0}

    async def mock_post(url, json=None, headers=None):
        http_call_count["count"] += 1
        return mock_response

    with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client_class:
        async_mock_client = AsyncMock()
        async_mock_client.post = mock_post
        mock_client_class.return_value.__aenter__.return_value = async_mock_client

        # 7. 第一次发送
        service1 = NotificationService(db_session)

        # Mock config provider to provide a working feishu client
        class MockConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                from app.services.notification_config_provider import FeishuRuntimeConfig
                return FeishuRuntimeConfig(
                    enabled=True,
                    webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test",
                    webhook_secret="test_secret",
                    timeout_seconds=10,
                    max_retries=2,
                )

            def create_feishu_client(self, config):
                from app.services.feishu_notifier import FeishuClient
                return FeishuClient(
                    webhook_url=config.webhook_url,
                    webhook_secret=config.webhook_secret,
                    timeout=config.timeout_seconds,
                    max_retries=config.max_retries,
                )

            async def get_email_config(self):
                from app.services.notification_config_provider import EmailRuntimeConfig
                return EmailRuntimeConfig(
                    enabled=False,
                    host="",
                    port=587,
                    username="",
                    password="",
                    from_email="",
                    from_name="AI Hot Radar",
                    use_tls=True,
                    timeout_seconds=10,
                )

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service1._config_provider = MockConfigProvider(db_session)

        stats1 = await service1.send_immediate_notifications(
            subscription_id=subscription.id,
            event_ids=[hotspot.id],
        )

        assert stats1["notifications_sent"] == 1
        assert stats1["notifications_failed"] == 0
        assert stats1["notifications_skipped"] == 0
        assert http_call_count["count"] == 1

        # 8. 第二次发送（相同订阅和热点）
        # 使用相同的 session，模拟没有 commit 的情况
        service2 = NotificationService(db_session)
        service2._config_provider = MockConfigProvider(db_session)
        stats2 = await service2.send_immediate_notifications(
            subscription_id=subscription.id,
            event_ids=[hotspot.id],
        )

        # 预期：第二次应该跳过（因为幂等键已存在）
        assert stats2["notifications_sent"] == 0, f"Expected 0 sent, got {stats2['notifications_sent']}"
        assert stats2["notifications_skipped"] == 1, f"Expected 1 skipped, got {stats2['notifications_skipped']}"
        # 重要：HTTP 调用次数不应增加
        assert http_call_count["count"] == 1, f"Expected 1 HTTP call, got {http_call_count['count']}"


@pytest.mark.asyncio
async def test_different_subscriptions_same_event(db_session: AsyncSession):
    """测试不同订阅、同一热点应该各自发送一次。"""
    # 创建热点
    hotspot = HotspotEvent(
        title="Test Hotspot",
        original_title="Test Hotspot",
        summary="Test summary",
        original_language="zh",
        event_type="test",
        first_published_at=datetime.now(UTC),
        first_discovered_at=datetime.now(UTC),
        last_updated_at=datetime.now(UTC),
        source_count=1,
        official_source_count=0,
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

    # 创建订阅和匹配关系
    subs = []
    for i in range(2):
        sub = Subscription(
            name=f"Test Subscription {i}",
            topic="Test",
            monitoring_mode=MonitoringMode.EXACT_MONITORING,
            enabled=True,
            scan_frequency="1h",
            summary_language="original",
        )
        db_session.add(sub)
        await db_session.flush()

        strategy = SearchStrategy(
            subscription_id=sub.id,
            is_active=True,
            exact_queries={"queries": ["test"]},
        )
        db_session.add(strategy)
        await db_session.flush()

        notification_rule = NotificationRule(
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
            enabled=True,
            delivery_type=DeliveryType.IMMEDIATE,
        )
        db_session.add(notification_rule)
        await db_session.flush()

        match = SubscriptionMatch(
            subscription_id=sub.id,
            hotspot_event_id=hotspot.id,  # 直接设置热点 ID
            relevance_score=85.0,
            priority_score=88.0,
        )
        db_session.add(match)
        await db_session.flush()
        subs.append(sub)

    await db_session.commit()

    # 确保 session 状态干净，刷新所有对象
    await db_session.refresh(subs[0])
    await db_session.refresh(subs[1])

    # Mock HTTP
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json = Mock(return_value={"code": 0, "msg": "success"})

    http_call_count = {"count": 0}

    async def mock_post(url, json=None, headers=None):
        http_call_count["count"] += 1
        return mock_response

    with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client_class:
        async_mock_client = AsyncMock()
        async_mock_client.post = mock_post
        mock_client_class.return_value.__aenter__.return_value = async_mock_client

        # Mock config provider
        class MockConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                from app.services.notification_config_provider import FeishuRuntimeConfig
                return FeishuRuntimeConfig(
                    enabled=True,
                    webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test",
                    webhook_secret="test_secret",
                    timeout_seconds=10,
                    max_retries=2,
                )

            def create_feishu_client(self, config):
                from app.services.feishu_notifier import FeishuClient
                return FeishuClient(
                    webhook_url=config.webhook_url,
                    webhook_secret=config.webhook_secret,
                    timeout=config.timeout_seconds,
                    max_retries=config.max_retries,
                )

            async def get_email_config(self):
                from app.services.notification_config_provider import EmailRuntimeConfig
                return EmailRuntimeConfig(
                    enabled=False,
                    host="",
                    port=587,
                    username="",
                    password="",
                    from_email="",
                    from_name="AI Hot Radar",
                    use_tls=True,
                    timeout_seconds=10,
                )

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        # 第一个订阅发送
        service1 = NotificationService(db_session)
        service1._config_provider = MockConfigProvider(db_session)
        stats1 = await service1.send_immediate_notifications(
            subscription_id=subs[0].id,
            event_ids=[hotspot.id],
        )

        # 第二个订阅发送
        service2 = NotificationService(db_session)
        service2._config_provider = MockConfigProvider(db_session)
        stats2 = await service2.send_immediate_notifications(
            subscription_id=subs[1].id,
            event_ids=[hotspot.id],
        )

        # 两个都应该成功发送（不同的订阅有不同的幂等键）
        assert stats1["notifications_sent"] == 1
        assert stats2["notifications_sent"] == 1
        assert http_call_count["count"] == 2
