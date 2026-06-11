"""AI Hot Radar - Report Delivery Tests

使用 Mock HTTP 和邮件客户端，不访问真实网络。
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.init_db import init_test_db
from app.models.enums import (
    DeliveryType,
    MonitoringMode,
    NotificationChannel,
    NotificationDeliveryStatus,
    ReportType,
    VerificationStatus,
)
from app.models.notification import NotificationDelivery, NotificationRule
from app.models.report import Report
from app.models.subscription import Subscription
from app.repositories.notification import NotificationRepository
from app.repositories.report import ReportRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.notification_service import NotificationService
from app.services.report_service import ReportService
from app.services.scheduler_service import (
    SchedulerService,
    execute_scheduled_daily_report,
    get_scheduler_service,
    set_scheduler_service,
)
from app.services.feishu_notifier import FeishuClient, FeishuSendResult
from app.services.email_notifier import EmailClient


# ============================================================
# Test Mock Clients (to bypass read-only enabled property)
# ============================================================


class MockFeishuClient:
    """Mock FeishuClient with settable enabled and send."""

    def __init__(self, enabled: bool = True):
        self._enabled = enabled
        self.send = AsyncMock()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value


class MockEmailClient:
    """Mock EmailClient with settable enabled and send."""

    def __init__(self, enabled: bool = True):
        self._enabled = enabled
        self.send = AsyncMock()
        self.from_email = "test@example.com"

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value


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
async def scheduler(db_session: AsyncSession) -> SchedulerService:
    """创建调度器实例（不启动）。"""
    svc = SchedulerService(db_session)
    set_scheduler_service(svc)
    yield svc
    set_scheduler_service(None)


@pytest_asyncio.fixture
async def subscription_with_report_rule(db_session: AsyncSession) -> Subscription:
    """创建带 SCHEDULED 通知规则的订阅。"""
    sub_repo = SubscriptionRepository(db_session)
    sub = await sub_repo.create({
        "name": "Report Test Sub",
        "topic": "AI",
        "monitoring_mode": MonitoringMode.EXACT_MONITORING,
        "enabled": True,
        "scan_frequency": "1h",
        "summary_language": "original",
    })
    await db_session.commit()

    # 添加 active SearchStrategy
    strategy_repo = SearchStrategyRepository(db_session)
    await strategy_repo.create({
        "subscription_id": sub.id,
        "is_active": True,
        "exact_queries": {"queries": ["AI"]},
    })
    await db_session.commit()

    # 添加 SCHEDULED 飞书通知规则
    feishu_rule = NotificationRule(
        subscription_id=sub.id,
        channel=NotificationChannel.FEISHU_BOT,
        enabled=True,
        delivery_type=DeliveryType.SCHEDULED,
        send_empty_report=True,
    )
    db_session.add(feishu_rule)

    # 添加 SCHEDULED 邮件通知规则
    email_rule = NotificationRule(
        subscription_id=sub.id,
        channel=NotificationChannel.EMAIL,
        enabled=True,
        delivery_type=DeliveryType.SCHEDULED,
        send_empty_report=False,
    )
    db_session.add(email_rule)

    await db_session.commit()
    return sub


@pytest_asyncio.fixture
async def subscription_with_immediate_rule(db_session: AsyncSession) -> Subscription:
    """创建只带 IMMEDIATE 通知规则的订阅（不应触发日报通知）。"""
    sub_repo = SubscriptionRepository(db_session)
    sub = await sub_repo.create({
        "name": "Immediate Only Sub",
        "topic": "ML",
        "monitoring_mode": MonitoringMode.EXACT_MONITORING,
        "enabled": True,
        "scan_frequency": "1h",
        "summary_language": "original",
    })
    await db_session.commit()

    # 添加 IMMEDIATE 飞书通知规则
    rule = NotificationRule(
        subscription_id=sub.id,
        channel=NotificationChannel.FEISHU_BOT,
        enabled=True,
        delivery_type=DeliveryType.IMMEDIATE,
        send_empty_report=True,
    )
    db_session.add(rule)
    await db_session.commit()
    return sub


# ============================================================
# 日报 Job 管理测试
# ============================================================


class TestReportJobManagement:
    """日报任务管理测试。"""

    def test_get_daily_report_job_id(self, scheduler: SchedulerService):
        """测试日报任务 ID 格式。"""
        sub_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
        job_id = scheduler.get_daily_report_job_id(sub_id)
        assert job_id == "subscription_report:00000000-0000-0000-0000-000000000001:daily"
        assert job_id.startswith("subscription_report:")
        assert ":daily" in job_id

    def test_get_daily_report_job_id_stable(self, scheduler: SchedulerService):
        """测试日报任务 ID 稳定性。"""
        sub_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
        assert scheduler.get_daily_report_job_id(sub_id) == scheduler.get_daily_report_job_id(sub_id)

    @pytest.mark.asyncio
    async def test_add_daily_report_job(self, scheduler: SchedulerService, subscription_with_report_rule: Subscription):
        """测试添加日报任务。"""
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is not None
        assert job.id == job_id
        assert "execute_scheduled_daily_report" in str(job.func)

    @pytest.mark.asyncio
    async def test_add_duplicate_daily_report_job_no_duplicate(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试添加重复日报任务不创建多个。"""
        job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)

        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        jobs = [j for j in scheduler.scheduler.get_jobs() if j.id == job_id]
        assert len(jobs) == 1

    @pytest.mark.asyncio
    async def test_remove_daily_report_job(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试移除日报任务。"""
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)
        scheduler.remove_daily_report_job(subscription_with_report_rule.id)

        job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)
        job = scheduler.scheduler.get_job(job_id)
        assert job is None

    @pytest.mark.asyncio
    async def test_remove_nonexistent_daily_report_job_no_error(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试移除不存在的日报任务不报错。"""
        scheduler.remove_daily_report_job(subscription_with_report_rule.id)
        # 不应抛出异常

    @pytest.mark.asyncio
    async def test_get_daily_report_job_status_exists(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试获取日报任务状态（存在）。"""
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        status = scheduler.get_daily_report_job_status(subscription_with_report_rule.id)

        assert status is not None
        assert status["registered"] is True
        assert status["subscription_id"] == str(subscription_with_report_rule.id)
        assert status["frequency"] == "24h"
        assert status["enabled"] is True

    @pytest.mark.asyncio
    async def test_get_daily_report_job_status_not_exists(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试获取日报任务状态（不存在）。"""
        status = scheduler.get_daily_report_job_status(subscription_with_report_rule.id)
        assert status is None

    @pytest.mark.asyncio
    async def test_report_job_different_from_scan_job(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试日报 Job 与扫描 Job 使用不同的前缀，互不覆盖。"""
        await scheduler.add_or_update_subscription_job(subscription_with_report_rule.id, "1h")
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        scan_job_id = scheduler.get_job_id(subscription_with_report_rule.id)
        report_job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)

        assert scan_job_id.startswith("subscription_scan:")
        assert report_job_id.startswith("subscription_report:")

        scan_job = scheduler.scheduler.get_job(scan_job_id)
        report_job = scheduler.scheduler.get_job(report_job_id)

        assert scan_job is not None
        assert report_job is not None
        assert scan_job.id != report_job.id


# ============================================================
# 启动恢复测试
# ============================================================


class TestReportStartupRecovery:
    """日报任务启动恢复测试。"""

    @pytest.mark.asyncio
    async def test_startup_recovery_adds_report_jobs(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription, db_session: AsyncSession
    ):
        """测试启动恢复为启用订阅添加日报任务。"""
        await scheduler.startup_recovery(db_session)

        job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is not None

    @pytest.mark.asyncio
    async def test_startup_recovery_clears_stale_report_jobs(
        self,
        scheduler: SchedulerService,
        subscription_with_report_rule: Subscription,
        db_session: AsyncSession,
    ):
        """测试启动恢复清除残留日报任务。"""
        # 手动为订阅添加日报任务
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        # 禁用订阅
        sub = await db_session.get(Subscription, subscription_with_report_rule.id)
        sub.enabled = False
        await db_session.commit()

        # 执行恢复（应清除残留日报任务）
        await scheduler.startup_recovery(db_session)

        job_id = scheduler.get_daily_report_job_id(subscription_with_report_rule.id)
        assert scheduler.scheduler.get_job(job_id) is None


# ============================================================
# 执行测试（Mock）
# ============================================================


class TestReportExecution:
    """日报执行测试。"""

    @pytest.mark.asyncio
    async def test_execute_daily_report_generates_report(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试执行日报生成报告。"""
        mock_session = AsyncMock(spec=AsyncSession)

        # Mock ReportService
        mock_report_service = AsyncMock()
        mock_report_response = MagicMock()
        mock_report_response.id = uuid.uuid4()
        mock_report_service.generate_report.return_value = mock_report_response

        # Mock NotificationService
        mock_notification_service = AsyncMock()
        mock_notification_service.send_scheduled_report_notification.return_value = {
            "notifications_sent": 1,
            "notifications_failed": 0,
            "notifications_skipped": 0,
        }

        # Mock subscription lookup
        mock_sub = MagicMock()
        mock_sub.enabled = True
        mock_sub.id = subscription_with_report_rule.id
        mock_session.get.return_value = mock_sub

        with patch("app.db.session.get_session_factory") as mock_get_factory:
            def mock_factory():
                class MockSessionMaker:
                    async def __aenter__(self):
                        return mock_session

                    async def __aexit__(self, *args):
                        pass

                return MockSessionMaker()

            mock_get_factory.return_value = mock_factory

            with patch("app.services.report_service.ReportService") as mock_rs_cls:
                mock_rs_cls.return_value = mock_report_service

                with patch("app.services.notification_service.NotificationService") as mock_ns_cls:
                    mock_ns_cls.return_value = mock_notification_service

                    # 执行
                    await execute_scheduled_daily_report(subscription_with_report_rule.id)

                    # 验证 ReportService.generate_report 被调用
                    mock_report_service.generate_report.assert_called_once()

    @pytest.mark.asyncio
    async def test_execute_daily_report_skips_disabled_subscription(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试执行日报跳过禁用订阅。"""
        mock_session = AsyncMock(spec=AsyncSession)

        with patch("app.db.session.get_session_factory") as mock_get_factory:
            def mock_factory():
                class MockSessionMaker:
                    async def __aenter__(self):
                        return mock_session

                    async def __aexit__(self, *args):
                        pass

                return MockSessionMaker()

            mock_get_factory.return_value = mock_factory

            # Mock subscription not found
            mock_session.get.return_value = None

            # 执行（不应报错）
            await execute_scheduled_daily_report(subscription_with_report_rule.id)

    @pytest.mark.asyncio
    async def test_execute_daily_report_error_isolation(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试执行日报失败不影响调度器（错误隔离）。"""
        mock_session = AsyncMock(spec=AsyncSession)

        with patch("app.db.session.get_session_factory") as mock_get_factory:
            def mock_factory():
                class MockSessionMaker:
                    async def __aenter__(self):
                        return mock_session

                    async def __aexit__(self, *args):
                        pass

                return MockSessionMaker()

            mock_get_factory.return_value = mock_factory

            # Mock subscription lookup raises
            mock_session.get.side_effect = RuntimeError("DB error")

            # 执行（不应抛出异常）
            await execute_scheduled_daily_report(subscription_with_report_rule.id)


# ============================================================
# 日报通知发送测试
# ============================================================


class TestScheduledReportNotification:
    """日报通知发送测试。"""

    @pytest.mark.asyncio
    async def test_send_scheduled_report_sends_feishu(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试发送日报飞书通知。"""
        # 创建报告
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Test Daily Report",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {
                    "total_count": 5,
                    "high_priority_count": 2,
                    "confirmed_count": 3,
                    "official_source_count": 1,
                    "verification_status_distribution": {},
                },
                "top_hotspots": [
                    {
                        "title": "Test Hotspot",
                        "priority_score": 85.0,
                        "primary_url": "https://example.com",
                    }
                ],
            }),
            item_count=5,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Use mock clients
        mock_feishu = MockFeishuClient(enabled=True)
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="msg123")
        )
        service.feishu_client = mock_feishu
        service.email_client = MockEmailClient(enabled=False)

        result = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )

        assert result["notifications_sent"] == 1
        assert result["notifications_failed"] == 0

    @pytest.mark.asyncio
    async def test_send_scheduled_report_sends_email(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试发送日报邮件通知。"""
        # 创建报告
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Test Daily Report",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {
                    "total_count": 5,
                    "high_priority_count": 2,
                    "confirmed_count": 3,
                    "official_source_count": 1,
                    "verification_status_distribution": {},
                },
                "top_hotspots": [],
            }),
            item_count=5,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Use mock email client
        mock_email = MockEmailClient(enabled=True)
        mock_email.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="email123")
        )
        service.email_client = mock_email
        service.feishu_client = MockFeishuClient(enabled=False)

        result = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )

        assert result["notifications_sent"] == 1
        assert result["notifications_failed"] == 0

    @pytest.mark.asyncio
    async def test_send_scheduled_report_channel_failure_isolation(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试渠道失败不影响其他渠道。"""
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Test Daily Report",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {"total_count": 1, "high_priority_count": 0, "confirmed_count": 0, "official_source_count": 0, "verification_status_distribution": {}},
                "top_hotspots": [],
            }),
            item_count=1,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Use mock clients - feishu succeeds, email fails
        mock_feishu = MockFeishuClient(enabled=True)
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="feishu_ok")
        )
        service.feishu_client = mock_feishu
        mock_email = MockEmailClient(enabled=True)
        mock_email.send = AsyncMock(
            return_value=FeishuSendResult(success=False, error_code="smtp_error", error_message="SMTP failed")
        )
        service.email_client = mock_email

        result = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )

        # 飞书成功，邮件失败
        assert result["notifications_sent"] == 1
        assert result["notifications_failed"] == 1

    @pytest.mark.asyncio
    async def test_send_scheduled_report_empty_skipped(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试空日报根据配置跳过发送。"""
        # 订阅的 email_rule.send_empty_report=False，所以空日报邮件应跳过
        # 但 feishu_rule.send_empty_report=True，所以飞书应发送

        # 创建空报告
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Empty Report",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {"total_count": 0, "high_priority_count": 0, "confirmed_count": 0, "official_source_count": 0, "verification_status_distribution": {}},
                "top_hotspots": [],
            }),
            item_count=0,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Replace both clients
        mock_feishu = FeishuClient(webhook_url="https://example.com/webhook")
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="feishu_ok")
        )
        service.feishu_client = mock_feishu
        mock_email = EmailClient()
        mock_email._enabled = True
        mock_email.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="email_ok")
        )
        service.email_client = mock_email

        result = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )

        # 飞书发送成功（send_empty_report=True），邮件跳过（send_empty_report=False）
        assert result["notifications_sent"] == 1
        assert result["notifications_skipped"] == 1

    @pytest.mark.asyncio
    async def test_send_scheduled_report_idempotency(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试相同 report+channel 不重复发送。"""
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Idempotency Test",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {"total_count": 1, "high_priority_count": 0, "confirmed_count": 0, "official_source_count": 0, "verification_status_distribution": {}},
                "top_hotspots": [],
            }),
            item_count=1,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Use mock clients
        mock_feishu = MockFeishuClient(enabled=True)
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="feishu_ok")
        )
        service.feishu_client = mock_feishu
        mock_email = MockEmailClient(enabled=True)
        mock_email.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="email_ok")
        )
        service.email_client = mock_email

        # 第一次发送
        result1 = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )
        assert result1["notifications_sent"] == 2

        # 第二次发送（应幂等跳过）
        result2 = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )
        assert result2["notifications_sent"] == 0
        assert result2["notifications_skipped"] == 2

    @pytest.mark.asyncio
    async def test_send_scheduled_report_first_failure_can_retry(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试首次失败后可以重试。"""
        report = Report(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            title="Retry Test",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {"total_count": 1, "high_priority_count": 0, "confirmed_count": 0, "official_source_count": 0, "verification_status_distribution": {}},
                "top_hotspots": [],
            }),
            item_count=1,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Replace feishu client - fails first
        mock_feishu = FeishuClient(webhook_url="https://example.com/webhook")
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=False, error_code="network_error", error_message="Timeout")
        )
        service.feishu_client = mock_feishu

        # 第一次发送失败
        result1 = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )
        assert result1["notifications_failed"] == 1

        # 模拟修复后重试 - 需要新的 delivery 记录
        # 先更新失败记录为 PENDING（幂等键相同，会跳过）
        notif_repo = NotificationRepository(db_session)
        deliveries, _ = await notif_repo.list_by_subscription(
            subscription_with_report_rule.id, NotificationDeliveryStatus.FAILED
        )
        for d in deliveries:
            d.status = NotificationDeliveryStatus.PENDING
        await db_session.commit()

        # 重试成功
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="msg_ok_retry")
        )
        result2 = await service.send_scheduled_report_notification(
            subscription_with_report_rule.id, report.id
        )
        assert result2["notifications_sent"] == 1

    @pytest.mark.asyncio
    async def test_send_scheduled_report_skips_immediate_only_subscription(
        self, db_session: AsyncSession, subscription_with_immediate_rule: Subscription
    ):
        """测试只有 IMMEDIATE 规则的订阅不发送日报。"""
        report = Report(
            subscription_id=subscription_with_immediate_rule.id,
            report_type=ReportType.DAILY,
            title="Immediate Only Report",
            content=json.dumps({
                "window_start": datetime.now(UTC).isoformat(),
                "window_end": datetime.now(UTC).isoformat(),
                "statistics": {"total_count": 1, "high_priority_count": 0, "confirmed_count": 0, "official_source_count": 0, "verification_status_distribution": {}},
                "top_hotspots": [],
            }),
            item_count=1,
            generated_at=datetime.now(UTC),
        )
        db_session.add(report)
        await db_session.commit()

        service = NotificationService(db_session)

        # Replace feishu client
        mock_feishu = FeishuClient(webhook_url="https://example.com/webhook")
        mock_feishu.send = AsyncMock(
            return_value=FeishuSendResult(success=True, provider_message_id="msg")
        )
        service.feishu_client = mock_feishu

        result = await service.send_scheduled_report_notification(
            subscription_with_immediate_rule.id, report.id
        )

        # 没有 SCHEDULED 规则，跳过
        assert result["notifications_sent"] == 0
        assert result["notifications_skipped"] == 0


# ============================================================
# 报告生成幂等测试
# ============================================================


class TestReportGenerationIdempotency:
    """报告生成幂等测试。"""

    @pytest.mark.asyncio
    async def test_daily_report_idempotent_with_same_time_window(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试相同时间窗口不重复生成报告。"""
        from app.schemas.report import ReportGenerateRequest

        service = ReportService(db_session)

        now = datetime.now(UTC)
        window_end = now.replace(microsecond=0)
        window_start = window_end - timedelta(hours=24)

        request = ReportGenerateRequest(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            window_start=window_start,
            window_end=window_end,
        )

        # 第一次生成
        report1 = await service.generate_report(request)

        # 第二次生成（相同参数）
        report2 = await service.generate_report(request)

        # 相同 report_id
        assert report1.id == report2.id

        # 数据库中只有一个报告
        report_repo = ReportRepository(db_session)
        reports, total = await report_repo.list_reports(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
        )
        assert total == 1

    @pytest.mark.asyncio
    async def test_daily_report_generates_empty_report(
        self, db_session: AsyncSession, subscription_with_report_rule: Subscription
    ):
        """测试无热点时生成空日报。"""
        from app.schemas.report import ReportGenerateRequest

        service = ReportService(db_session)

        now = datetime.now(UTC)
        window_end = now.replace(microsecond=0)
        window_start = window_end - timedelta(hours=24)

        request = ReportGenerateRequest(
            subscription_id=subscription_with_report_rule.id,
            report_type=ReportType.DAILY,
            window_start=window_start,
            window_end=window_end,
        )

        report = await service.generate_report(request)

        assert report.item_count == 0
        assert report.content is not None
        content_data = json.loads(report.content)
        assert content_data["statistics"]["total_count"] == 0


# ============================================================
# API 状态端点测试
# ============================================================


class TestReportScheduleAPI:
    """日报调度状态 API 测试。"""

    @pytest.mark.asyncio
    async def test_report_schedule_endpoint_exists(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试报告调度端点返回正确结构。"""
        await scheduler.add_or_update_daily_report_job(subscription_with_report_rule.id)

        status = scheduler.get_daily_report_job_status(subscription_with_report_rule.id)

        assert status is not None
        assert "job_id" in status
        assert "subscription_id" in status
        assert "registered" in status
        assert "next_run_time" in status
        assert "frequency" in status
        assert "enabled" in status
        # 不应返回敏感信息
        assert "webhook" not in status
        assert "email" not in status
        assert "api_key" not in status

    @pytest.mark.asyncio
    async def test_report_schedule_endpoint_not_registered(
        self, scheduler: SchedulerService, subscription_with_report_rule: Subscription
    ):
        """测试未注册的订阅返回正确结构。"""
        status = scheduler.get_daily_report_job_status(subscription_with_report_rule.id)

        assert status is None