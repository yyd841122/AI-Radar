"""AI Hot Radar - Notification Service 测试

使用 Mock HTTP，不访问真实网络。
"""

import uuid
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import UTC, datetime

import pytest
import pytest_asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.enums import (
    DeliveryType,
    MonitoringMode,
    NotificationChannel,
    NotificationDeliveryStatus,
    VerificationStatus,
)
from app.models.notification import NotificationRule
from app.models.subscription import Subscription
from app.repositories.notification import NotificationRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.notification_service import NotificationService
from app.services.feishu_notifier import FeishuClient, FeishuSendResult


# ============================================================
# Fixtures
# ============================================================


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """创建临时数据库 Session。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)

    async_session_maker = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_session_maker() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def enabled_subscription_with_feishu_rule(db_session: AsyncSession) -> Subscription:
    """创建启用订阅和飞书通知规则。"""
    sub_repo = SubscriptionRepository(db_session)
    sub = await sub_repo.create(
        {
            "name": "Test Sub",
            "topic": "AI",
            "monitoring_mode": MonitoringMode.EXACT_MONITORING,
            "enabled": True,
            "scan_frequency": "1h",
            "summary_language": "original",
        }
    )

    # 创建飞书通知规则
    rule = NotificationRule(
        subscription_id=sub.id,
        channel=NotificationChannel.FEISHU_BOT,
        enabled=True,
        delivery_type=DeliveryType.IMMEDIATE,
        minimum_relevance_score=50.0,
        minimum_confidence_score=30.0,
        minimum_priority_score=0.0,
    )
    db_session.add(rule)

    # 创建 SearchStrategy
    strategy_repo = SearchStrategyRepository(db_session)
    await strategy_repo.create(
        {
            "subscription_id": sub.id,
            "is_active": True,
            "exact_queries": {"queries": ["AI"]},
        }
    )

    await db_session.commit()
    await db_session.refresh(sub)

    return sub


# ============================================================
# 通知规则测试
# ============================================================


class TestNotificationRules:
    """通知规则测试。"""

    @pytest.mark.asyncio
    async def test_skip_when_subscription_disabled(
        self, db_session: AsyncSession, enabled_subscription_with_feishu_rule: Subscription
    ):
        """测试订阅禁用时跳过通知。"""
        # 禁用订阅
        enabled_subscription_with_feishu_rule.enabled = False
        await db_session.commit()

        service = NotificationService(db_session)
        event_id = uuid.uuid4()

        stats = await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event_id],
        )

        assert stats["notifications_skipped"] == 1
        assert stats["notifications_sent"] == 0

    @pytest.mark.asyncio
    async def test_skip_when_no_feishu_rule(self, db_session: AsyncSession):
        """测试无飞书规则时跳过通知。"""
        sub_repo = SubscriptionRepository(db_session)
        sub = await sub_repo.create(
            {
                "name": "Test Sub",
                "topic": "AI",
                "monitoring_mode": MonitoringMode.EXACT_MONITORING,
                "enabled": True,
                "scan_frequency": "1h",
                "summary_language": "original",
            }
        )
        await db_session.commit()

        service = NotificationService(db_session)
        event_id = uuid.uuid4()

        stats = await service.send_immediate_notifications(
            subscription_id=sub.id,
            event_ids=[event_id],
        )

        assert stats["notifications_skipped"] == 1
        assert stats["notifications_sent"] == 0

    @pytest.mark.asyncio
    async def test_skip_when_feishu_client_not_enabled(
        self, db_session: AsyncSession, enabled_subscription_with_feishu_rule: Subscription
    ):
        """测试飞书客户端未启用时跳过通知。"""
        # 创建禁用的飞书客户端
        service = NotificationService(db_session)
        disabled_client = FeishuClient(webhook_url="invalid-url")
        service.feishu_client = disabled_client

        event_id = uuid.uuid4()

        stats = await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event_id],
        )

        assert stats["notifications_skipped"] == 1
        assert stats["notifications_sent"] == 0


# ============================================================
# 阈值测试
# ============================================================


class TestThresholds:
    """通知阈值测试。"""

    @pytest.mark.asyncio
    async def test_check_thresholds_pass(self, db_session: AsyncSession):
        """测试阈值检查通过。"""
        service = NotificationService(db_session)

        # 创建 Mock 规则
        rule = NotificationRule(
            minimum_relevance_score=50.0,
            minimum_confidence_score=30.0,
            minimum_priority_score=0.0,
        )

        # 创建 Mock 事件
        from app.models.hotspot_event import HotspotEvent

        event = HotspotEvent(
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )

        result = service._check_thresholds(event, rule)
        assert result is True

    @pytest.mark.asyncio
    async def test_check_thresholds_fail_priority(self, db_session: AsyncSession):
        """测试优先级阈值检查失败。"""
        service = NotificationService(db_session)

        rule = NotificationRule(
            minimum_relevance_score=50.0,
            minimum_confidence_score=30.0,
            minimum_priority_score=50.0,  # 要求至少 50
        )

        from app.models.hotspot_event import HotspotEvent

        event = HotspotEvent(
            priority_score=30.0,  # 低于阈值
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )

        result = service._check_thresholds(event, rule)
        assert result is False

    @pytest.mark.asyncio
    async def test_check_thresholds_fail_suspicious(self, db_session: AsyncSession):
        """测试可疑状态不通知。"""
        service = NotificationService(db_session)

        rule = NotificationRule(
            minimum_relevance_score=50.0,
            minimum_confidence_score=30.0,
            minimum_priority_score=0.0,
        )

        from app.models.hotspot_event import HotspotEvent

        event = HotspotEvent(
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.SUSPICIOUS,  # 可疑
        )

        result = service._check_thresholds(event, rule)
        assert result is False

    @pytest.mark.asyncio
    async def test_check_thresholds_fail_needs_verification(
        self, db_session: AsyncSession
    ):
        """测试待验证状态不通知。"""
        service = NotificationService(db_session)

        rule = NotificationRule(
            minimum_relevance_score=50.0,
            minimum_confidence_score=30.0,
            minimum_priority_score=0.0,
        )

        from app.models.hotspot_event import HotspotEvent

        event = HotspotEvent(
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.NEEDS_VERIFICATION,
        )

        result = service._check_thresholds(event, rule)
        assert result is False


# ============================================================
# 去重测试
# ============================================================


class TestDeduplication:
    """通知去重测试。"""

    @pytest.mark.asyncio
    async def test_skip_already_notified(
        self, db_session: AsyncSession, enabled_subscription_with_feishu_rule: Subscription
    ):
        """测试已通知的事件跳过。"""
        from app.models.hotspot_event import HotspotEvent
        from app.models.match import SubscriptionMatch

        service = NotificationService(db_session)

        # 创建事件和匹配（已通知）
        event = HotspotEvent(
            title="Test Event",
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )
        db_session.add(event)
        await db_session.flush()

        match = SubscriptionMatch(
            subscription_id=enabled_subscription_with_feishu_rule.id,
 hotspot_event_id=event.id,
            relevance_score=80.0,
            priority_score=60.0,
            notified_at=datetime.now(UTC),  # 已通知
        )
        db_session.add(match)
        await db_session.commit()

        # 使用禁用的飞书客户端（避免实际发送）
        disabled_client = FeishuClient(webhook_url="")

        # 使用 mock config provider 来返回禁用的 client
        from app.services.notification_config_provider import NotificationConfigProvider

        class MockDisabledFeishuConfig:
            enabled = False
            webhook_url = ""
            webhook_secret = ""
            timeout_seconds = 10
            max_retries = 2

        class MockDisabledEmailConfig:
            enabled = False
            host = ""
            port = 587
            username = ""
            password = ""
            from_email = ""
            from_name = "AI Hot Radar"
            use_tls = True
            timeout_seconds = 10

        class MockDisabledConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                return MockDisabledFeishuConfig()

            def create_feishu_client(self, config):
                return disabled_client

            async def get_email_config(self):
                return MockDisabledEmailConfig()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = MockDisabledConfigProvider(db_session)

        stats = await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event.id],
        )

        assert stats["notifications_skipped"] == 1
        assert stats["notifications_sent"] == 0

    @pytest.mark.asyncio
    async def test_skip_no_match(
        self, db_session: AsyncSession, enabled_subscription_with_feishu_rule: Subscription
    ):
        """测试无匹配的事件跳过。"""
        from app.models.hotspot_event import HotspotEvent

        service = NotificationService(db_session)

        # 创建事件但无匹配
        event = HotspotEvent(
            title="Test Event",
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )
        db_session.add(event)
        await db_session.commit()

        # 使用禁用的飞书客户端
        disabled_client = FeishuClient(webhook_url="")

        # 使用 mock config provider 来返回禁用的 client
        from app.services.notification_config_provider import NotificationConfigProvider

        class MockDisabledFeishuConfig:
            enabled = False
            webhook_url = ""
            webhook_secret = ""
            timeout_seconds = 10
            max_retries = 2

        class MockDisabledEmailConfig:
            enabled = False
            host = ""
            port = 587
            username = ""
            password = ""
            from_email = ""
            from_name = "AI Hot Radar"
            use_tls = True
            timeout_seconds = 10

        class MockDisabledConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                return MockDisabledFeishuConfig()

            def create_feishu_client(self, config):
                return disabled_client

            async def get_email_config(self):
                return MockDisabledEmailConfig()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = MockDisabledConfigProvider(db_session)

        stats = await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event.id],
        )

        assert stats["notifications_skipped"] == 1
        assert stats["notifications_sent"] == 0


# ============================================================
# 隔离测试
# ============================================================


class TestIsolation:
    """隔离性测试。"""

    @pytest.mark.asyncio
    async def test_one_failure_doesnt_affect_others(
        self, db_session: AsyncSession, enabled_subscription_with_feishu_rule: Subscription
    ):
        """测试单个通知失败不影响其他通知。"""
        from app.models.hotspot_event import HotspotEvent
        from app.models.match import SubscriptionMatch

        service = NotificationService(db_session)

        # 创建两个事件和匹配
        event1 = HotspotEvent(
            title="Event 1",
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )
        event2 = HotspotEvent(
            title="Event 2",
            priority_score=60.0,
            confidence_score=70.0,
            relevance_score=80.0,
            verification_status=VerificationStatus.CONFIRMED,
        )
        db_session.add_all([event1, event2])
        await db_session.flush()

        match1 = SubscriptionMatch(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            hotspot_event_id=event1.id,
            relevance_score=80.0,
            priority_score=60.0,
        )
        match2 = SubscriptionMatch(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            hotspot_event_id=event2.id,
            relevance_score=80.0,
            priority_score=60.0,
        )
        db_session.add_all([match1, match2])
        await db_session.commit()

        # 使用 mock config provider 来返回 mock client
        from app.services.feishu_notifier import FeishuClient
        from app.services.email_notifier import EmailClient

        # 创建模拟飞书客户端：第一个成功，第二个失败
        mock_client = FeishuClient(webhook_url="https://example.com/webhook")
        call_count = 0

        async def mock_send(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return FeishuSendResult(success=True)
            else:
                return FeishuSendResult(success=False, error_code="test_error")

        mock_client.send = mock_send

        class MockFeishuConfig:
            enabled = True
            webhook_url = "https://example.com/webhook"
            webhook_secret = ""
            timeout_seconds = 10
            max_retries = 2

        class MockEmailConfig:
            enabled = False
            host = ""
            port = 587
            username = ""
            password = ""
            from_email = ""
            from_name = "AI Hot Radar"
            use_tls = True
            timeout_seconds = 10

        mock_email_client = EmailClient()

        class MockConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                return MockFeishuConfig()

            def create_feishu_client(self, config):
                return mock_client

            async def get_email_config(self):
                return MockEmailConfig()

            def create_email_client(self, config):
                return mock_email_client

        mock_email_client = EmailClient()
        service._config_provider = MockConfigProvider(db_session)

        stats = await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event1.id, event2.id],
        )

        assert stats["notifications_sent"] == 1
        assert stats["notifications_failed"] == 1


# ============================================================
# Repository 测试
# ============================================================


class TestNotificationRepository:
    """NotificationRepository 测试。"""

    @pytest.mark.asyncio
    async def test_create_and_get_delivery(self, db_session: AsyncSession):
        """测试创建和获取投递记录。"""
        repo = NotificationRepository(db_session)

        delivery = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=uuid.uuid4(),
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="test:key",
        )

        assert delivery.id is not None
        assert delivery.status == NotificationDeliveryStatus.PENDING
        assert delivery.attempt_count == 0

        retrieved = await repo.get_by_id(delivery.id)
        assert retrieved is not None
        assert retrieved.id == delivery.id

    @pytest.mark.asyncio
    async def test_mark_success(self, db_session: AsyncSession):
        """测试标记成功。"""
        repo = NotificationRepository(db_session)

        delivery = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=uuid.uuid4(),
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="test:key",
        )

        await repo.mark_success(delivery.id, provider_message_id="msg123")
        await db_session.commit()

        retrieved = await repo.get_by_id(delivery.id)
        assert retrieved.status == NotificationDeliveryStatus.SENT
        assert retrieved.sent_at is not None
        assert retrieved.provider_message_id == "msg123"
        assert retrieved.attempt_count == 1

    @pytest.mark.asyncio
    async def test_mark_failed(self, db_session: AsyncSession):
        """测试标记失败。"""
        repo = NotificationRepository(db_session)

        delivery = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=uuid.uuid4(),
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="test:key",
        )

        await repo.mark_failed(delivery.id, error_code="test_error", error_message="Test")
        await db_session.commit()

        retrieved = await repo.get_by_id(delivery.id)
        assert retrieved.status == NotificationDeliveryStatus.FAILED
        assert retrieved.failed_at is not None
        assert retrieved.error_code == "test_error"
        assert retrieved.attempt_count == 1

    @pytest.mark.asyncio
    async def test_idempotency_key_unique(self, db_session: AsyncSession):
        """测试幂等键唯一性。"""
        repo = NotificationRepository(db_session)
        subscription_id = uuid.uuid4()

        delivery1 = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=subscription_id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="test:key",
        )

        # 查找幂等键
        found = await repo.get_by_idempotency_key("test:key")
        assert found is not None
        assert found.id == delivery1.id

        # 尝试创建相同幂等键的记录（应该在数据库层面失败，但这里只测试查询）
        found2 = await repo.get_by_idempotency_key("test:key")
        assert found2.id == delivery1.id

    @pytest.mark.asyncio
    async def test_list_by_subscription(self, db_session: AsyncSession):
        """测试按订阅列出通知。"""
        repo = NotificationRepository(db_session)
        subscription_id = uuid.uuid4()

        # 创建多个投递记录
        for i in range(3):
            await repo.create_delivery(
                notification_rule_id=uuid.uuid4(),
                subscription_id=subscription_id,
                channel=NotificationChannel.FEISHU_BOT,
                idempotency_key=f"test:key{i}",
            )
        await db_session.commit()

        # 查询
        deliveries, total = await repo.list_by_subscription(subscription_id)
        assert total == 3
        assert len(deliveries) == 3

    @pytest.mark.asyncio
    async def test_list_with_status_filter(self, db_session: AsyncSession):
        """测试状态过滤。"""
        repo = NotificationRepository(db_session)
        subscription_id = uuid.uuid4()

        # 创建不同状态的记录
        delivery1 = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=subscription_id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="key1",
        )
        await repo.mark_success(delivery1.id)

        delivery2 = await repo.create_delivery(
            notification_rule_id=uuid.uuid4(),
            subscription_id=subscription_id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="key2",
        )
        await db_session.commit()

        # 查询成功状态
        deliveries, total = await repo.list_by_subscription(
            subscription_id, status=NotificationDeliveryStatus.SENT
        )
        assert total == 1
        assert len(deliveries) == 1
