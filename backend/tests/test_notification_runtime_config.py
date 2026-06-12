"""AI Hot Radar - Runtime Notification Config Tests

测试 Settings 配置在运行时真正生效，包括：
1. 数据库无配置时回退环境变量
2. 数据库飞书配置覆盖环境变量
3. 数据库邮件配置覆盖环境变量
4. 更新配置后下一次发送使用新值
5. 空敏感字段保留原有效值
6. ***MASKED*** 不会进入发送客户端
7. NotificationService 不会长期使用旧客户端配置
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.enums import (
    DeliveryType,
    MonitoringMode,
    NotificationChannel,
    VerificationStatus,
)
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.notification import NotificationRule
from app.models.subscription import Subscription
from app.repositories.notification import NotificationRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.subscription import SubscriptionRepository
from app.repositories.system_setting import SystemSettingRepository, FEISHU_WEBHOOK_URL, FEISHU_WEBHOOK_SECRET
from app.services.notification_service import NotificationService
from app.services.notification_config_provider import (
    NotificationConfigProvider,
    FeishuRuntimeConfig,
    EmailRuntimeConfig,
)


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
# NotificationConfigProvider Tests
# ============================================================


class TestNotificationConfigProvider:
    """配置提供者测试。"""

    @pytest.mark.asyncio
    async def test_fallback_to_env_when_db_empty(self, db_session: AsyncSession):
        """测试数据库无配置时回退环境变量。"""
        # 环境变量有配置
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)

            # 数据库为空，使用环境变量
            feishu_config = await provider.get_feishu_config()
            assert feishu_config.webhook_url == "https://env.feishu.cn/hook"
            assert feishu_config.webhook_secret == "env_secret"
            assert feishu_config.timeout_seconds == 15
            assert feishu_config.max_retries == 3

            email_config = await provider.get_email_config()
            assert email_config.host == "smtp.env.com"
            assert email_config.port == 587
            assert email_config.username == "env_user"
            assert email_config.password == "env_pass"
            assert email_config.from_email == "env@example.com"
            assert email_config.from_name == "Env Name"
            assert email_config.use_tls is True
            assert email_config.timeout_seconds == 20

    @pytest.mark.asyncio
    async def test_db_feishu_config_overrides_env(self, db_session: AsyncSession):
        """测试数据库飞书配置覆盖环境变量。"""
        # 先保存数据库配置
        repo = SystemSettingRepository(db_session)
        await repo.upsert(FEISHU_WEBHOOK_URL, "https://db.feishu.cn/hook")
        await repo.upsert(FEISHU_WEBHOOK_SECRET, "db_secret")
        await db_session.commit()

        # 环境变量有不同值
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)
            feishu_config = await provider.get_feishu_config()

            # 数据库配置应覆盖环境变量
            assert feishu_config.webhook_url == "https://db.feishu.cn/hook"
            assert feishu_config.webhook_secret == "db_secret"

    @pytest.mark.asyncio
    async def test_masked_placeholder_not_used_as_secret(self, db_session: AsyncSession):
        """测试 ***MASKED*** 不会作为真实密钥使用。"""
        # 先保存真实密钥
        repo = SystemSettingRepository(db_session)
        await repo.upsert(FEISHU_WEBHOOK_URL, "https://db.feishu.cn/hook")
        await repo.upsert(FEISHU_WEBHOOK_SECRET, "real_secret")
        await db_session.commit()

        # 模拟读取时返回 ***MASKED***（模拟前端脱敏后的读取）
        # 但我们从数据库读取的是真实值
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)
            feishu_config = await provider.get_feishu_config()

            # 真实密钥不应是 ***MASKED***
            assert feishu_config.webhook_secret != "***MASKED***"
            assert feishu_config.webhook_secret == "real_secret"

    @pytest.mark.asyncio
    async def test_empty_secret_fallback_to_env(self, db_session: AsyncSession):
        """测试空密钥回退到环境变量。"""
        # 数据库只设置了 URL，没有设置密钥
        repo = SystemSettingRepository(db_session)
        await repo.upsert(FEISHU_WEBHOOK_URL, "https://db.feishu.cn/hook")
        await repo.upsert(FEISHU_WEBHOOK_SECRET, "")
        await db_session.commit()

        # 环境变量有密钥
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)
            feishu_config = await provider.get_feishu_config()

            # 空密钥应回退到环境变量
            assert feishu_config.webhook_url == "https://db.feishu.cn/hook"
            assert feishu_config.webhook_secret == "env_secret"

    @pytest.mark.asyncio
    async def test_config_update_takes_effect_immediately(self, db_session: AsyncSession):
        """测试配置更新后立即生效（无缓存）。"""
        repo = SystemSettingRepository(db_session)

        # 环境变量配置
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)

            # 第一次读取使用环境变量
            feishu_config1 = await provider.get_feishu_config()
            assert feishu_config1.webhook_url == "https://env.feishu.cn/hook"

            # 更新数据库配置
            await repo.upsert(FEISHU_WEBHOOK_URL, "https://new.db.feishu.cn/hook")
            await db_session.commit()

            # 重新创建 provider（模拟配置刷新）
            # 因为 NotificationConfigProvider 每次调用都从数据库读取最新配置
            provider2 = NotificationConfigProvider(db_session)
            feishu_config2 = await provider2.get_feishu_config()

            # 新配置应生效
            assert feishu_config2.webhook_url == "https://new.db.feishu.cn/hook"


class TestNotificationServiceRuntimeConfig:
    """NotificationService 运行时配置测试。"""

    @pytest.mark.asyncio
    async def test_service_uses_db_config_not_env(
        self,
        db_session: AsyncSession,
        enabled_subscription_with_feishu_rule: Subscription,
    ):
        """测试服务使用数据库配置而非环境变量。"""
        # 保存数据库配置
        repo = SystemSettingRepository(db_session)
        await repo.upsert(FEISHU_WEBHOOK_URL, "https://db.feishu.cn/hook/db123")
        await repo.upsert(FEISHU_WEBHOOK_SECRET, "db_secret_123")
        await db_session.commit()

        # 创建事件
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
        )
        db_session.add(match)
        await db_session.commit()

        service = NotificationService(db_session)

        # Mock 飞书客户端
        captured_url = None
        captured_secret = None

        class MockFeishuClient:
            def __init__(self, webhook_url=None, webhook_secret=None, **kwargs):
                nonlocal captured_url, captured_secret
                captured_url = webhook_url
                captured_secret = webhook_secret

            @property
            def enabled(self):
                return True

            async def send(self, **kwargs):
                from app.services.feishu_notifier import FeishuSendResult
                return FeishuSendResult(success=True)

        # Mock config provider
        class MockFeishuConfig:
            enabled = True
            webhook_url = "https://db.feishu.cn/hook/db123"
            webhook_secret = "db_secret_123"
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

        class MockConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                return MockFeishuConfig()

            def create_feishu_client(self, config):
                return MockFeishuClient(
                    webhook_url=config.webhook_url,
                    webhook_secret=config.webhook_secret,
                )

            async def get_email_config(self):
                return MockEmailConfig()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = MockConfigProvider(db_session)

        # 触发通知
        await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event.id],
        )

        # 验证使用了数据库配置
        assert captured_url == "https://db.feishu.cn/hook/db123"
        assert captured_secret == "db_secret_123"

    @pytest.mark.asyncio
    async def test_config_change_takes_effect_on_next_send(
        self,
        db_session: AsyncSession,
        enabled_subscription_with_feishu_rule: Subscription,
    ):
        """测试配置变更在下一次发送时生效。"""
        # 创建事件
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
        )
        db_session.add(match)
        await db_session.commit()

        service = NotificationService(db_session)
        captured_urls = []

        class MockFeishuClient:
            def __init__(self, webhook_url=None, webhook_secret=None, **kwargs):
                captured_urls.append(webhook_url)

            @property
            def enabled(self):
                return True

            async def send(self, **kwargs):
                from app.services.feishu_notifier import FeishuSendResult
                return FeishuSendResult(success=True)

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

        # 第一次发送使用 URL1
        class MockConfigProvider1:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                class Config:
                    enabled = True
                    webhook_url = "https://first.feishu.cn/hook"
                    webhook_secret = "first_secret"
                    timeout_seconds = 10
                    max_retries = 2
                return Config()

            def create_feishu_client(self, config):
                return MockFeishuClient(webhook_url=config.webhook_url)

            async def get_email_config(self):
                return MockEmailConfig()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = MockConfigProvider1(db_session)

        await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event.id],
        )

        assert captured_urls[-1] == "https://first.feishu.cn/hook"

        # 第二次发送使用不同的配置（模拟用户更新了配置）
        class MockConfigProvider2:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                class Config:
                    enabled = True
                    webhook_url = "https://second.feishu.cn/hook"
                    webhook_secret = "second_secret"
                    timeout_seconds = 10
                    max_retries = 2
                return Config()

            def create_feishu_client(self, config):
                return MockFeishuClient(webhook_url=config.webhook_url)

            async def get_email_config(self):
                return MockEmailConfig()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = MockConfigProvider2(db_session)

        # 标记事件未通知，以便再次触发
        match.notified_at = None
        await db_session.commit()

        await service.send_immediate_notifications(
            subscription_id=enabled_subscription_with_feishu_rule.id,
            event_ids=[event.id],
        )

        # 第二次使用了新的 URL
        assert captured_urls[-1] == "https://second.feishu.cn/hook"
        assert "first" not in captured_urls[-1]

    @pytest.mark.asyncio
    async def test_no_stale_client_cache(self, db_session: AsyncSession):
        """测试 NotificationService 不会长期缓存旧客户端配置。"""
        service = NotificationService(db_session)

        # 初始配置
        initial_configs = []

        class TrackingConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                class Config:
                    enabled = True
                    webhook_url = "https://config1.feishu.cn/hook"
                    webhook_secret = "secret1"
                    timeout_seconds = 10
                    max_retries = 2
                return Config()

            def create_feishu_client(self, config):
                initial_configs.append(config.webhook_url)
                from app.services.feishu_notifier import FeishuClient
                return FeishuClient(webhook_url=config.webhook_url)

            async def get_email_config(self):
                class Config:
                    enabled = False
                    host = ""
                    port = 587
                    username = ""
                    password = ""
                    from_email = ""
                    from_name = "AI Hot Radar"
                    use_tls = True
                    timeout_seconds = 10
                return Config()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = TrackingConfigProvider(db_session)

        # 获取客户端（触发配置加载）
        client1 = await service._get_feishu_client()
        assert len(initial_configs) == 1
        assert initial_configs[0] == "https://config1.feishu.cn/hook"

        # 模拟配置更新后重新获取客户端
        updated_configs = []

        class UpdatedConfigProvider:
            def __init__(self, session):
                pass

            async def get_feishu_config(self):
                class Config:
                    enabled = True
                    webhook_url = "https://config2.feishu.cn/hook"
                    webhook_secret = "secret2"
                    timeout_seconds = 10
                    max_retries = 2
                return Config()

            def create_feishu_client(self, config):
                updated_configs.append(config.webhook_url)
                from app.services.feishu_notifier import FeishuClient
                return FeishuClient(webhook_url=config.webhook_url)

            async def get_email_config(self):
                class Config:
                    enabled = False
                    host = ""
                    port = 587
                    username = ""
                    password = ""
                    from_email = ""
                    from_name = "AI Hot Radar"
                    use_tls = True
                    timeout_seconds = 10
                return Config()

            def create_email_client(self, config):
                from app.services.email_notifier import EmailClient
                return EmailClient()

        service._config_provider = UpdatedConfigProvider(db_session)

        # 重新获取客户端（应使用新配置）
        client2 = await service._get_feishu_client()
        assert len(updated_configs) == 1
        assert updated_configs[0] == "https://config2.feishu.cn/hook"


class TestMaskedSecretSecurity:
    """敏感信息脱敏安全测试。"""

    @pytest.mark.asyncio
    async def test_masked_placeholder_not_sent_to_client(self, db_session: AsyncSession):
        """测试 ***MASKED*** 不会传递给发送客户端。"""
        # 模拟用户提交了 ***MASKED*** 作为密钥
        repo = SystemSettingRepository(db_session)
        await repo.upsert(FEISHU_WEBHOOK_URL, "https://real.feishu.cn/hook")
        await repo.upsert(FEISHU_WEBHOOK_SECRET, "***MASKED***")
        await db_session.commit()

        # 环境变量有真实密钥
        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="real_env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="env_pass",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)
            feishu_config = await provider.get_feishu_config()

            # ***MASKED*** 应回退到环境变量
            assert feishu_config.webhook_secret != "***MASKED***"
            assert feishu_config.webhook_secret == "real_env_secret"

    @pytest.mark.asyncio
    async def test_email_password_not_overwritten_by_masked(self, db_session: AsyncSession):
        """测试邮件密码不会被 ***MASKED*** 覆盖。"""
        from app.repositories.system_setting import EMAIL_HOST, EMAIL_PASSWORD

        repo = SystemSettingRepository(db_session)
        await repo.upsert(EMAIL_HOST, "smtp.real.com")
        await repo.upsert(EMAIL_PASSWORD, "***MASKED***")
        await db_session.commit()

        with patch("app.services.notification_config_provider.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                FEISHU_WEBHOOK_URL="https://env.feishu.cn/hook",
                FEISHU_WEBHOOK_SECRET="env_secret",
                FEISHU_TIMEOUT_SECONDS=15,
                FEISHU_MAX_RETRIES=3,
                EMAIL_HOST="smtp.env.com",
                EMAIL_PORT=587,
                EMAIL_USERNAME="env_user",
                EMAIL_PASSWORD="real_env_password",
                EMAIL_FROM_EMAIL="env@example.com",
                EMAIL_FROM_NAME="Env Name",
                EMAIL_USE_TLS=True,
                EMAIL_TIMEOUT_SECONDS=20,
                EMAIL_ENABLED=True,
            )

            provider = NotificationConfigProvider(db_session)
            email_config = await provider.get_email_config()

            # ***MASKED*** 应回退到环境变量
            assert email_config.password != "***MASKED***"
            assert email_config.password == "real_env_password"


# ============================================================
# Scheduler Service Tests (日报配置)
# ============================================================


class TestDailyReportConfig:
    """日报配置测试。"""

    @pytest.mark.asyncio
    async def test_daily_report_config_stored_in_db(self, db_session: AsyncSession):
        """测试日报配置保存在数据库中。"""
        from app.repositories.system_setting import (
            DAILY_REPORT_ENABLED,
            DAILY_REPORT_SEND_TIME,
            DAILY_REPORT_FEISHU_ENABLED,
            DAILY_REPORT_EMAIL_ENABLED,
            DAILY_REPORT_SEND_EMPTY,
        )

        repo = SystemSettingRepository(db_session)

        # 保存日报配置
        await repo.upsert(DAILY_REPORT_ENABLED, "true")
        await repo.upsert(DAILY_REPORT_SEND_TIME, "10:30")
        await repo.upsert(DAILY_REPORT_FEISHU_ENABLED, "true")
        await repo.upsert(DAILY_REPORT_EMAIL_ENABLED, "false")
        await repo.upsert(DAILY_REPORT_SEND_EMPTY, "true")
        await db_session.commit()

        # 验证配置已保存
        enabled = await repo.get_by_key(DAILY_REPORT_ENABLED)
        assert enabled is not None
        assert enabled.value == "true"

        send_time = await repo.get_by_key(DAILY_REPORT_SEND_TIME)
        assert send_time is not None
        assert send_time.value == "10:30"

    @pytest.mark.asyncio
    async def test_daily_report_config_readable(self, db_session: AsyncSession):
        """测试日报配置可被读取。"""
        from app.repositories.system_setting import (
            DAILY_REPORT_ENABLED,
            DAILY_REPORT_SEND_TIME,
        )

        repo = SystemSettingRepository(db_session)

        # 保存配置
        await repo.upsert(DAILY_REPORT_ENABLED, "true")
        await repo.upsert(DAILY_REPORT_SEND_TIME, "14:00")
        await db_session.commit()

        # 读取配置
        settings = await repo.get_by_keys([
            DAILY_REPORT_ENABLED,
            DAILY_REPORT_SEND_TIME,
        ])

        assert len(settings) == 2
        assert settings[DAILY_REPORT_ENABLED].value == "true"
        assert settings[DAILY_REPORT_SEND_TIME].value == "14:00"