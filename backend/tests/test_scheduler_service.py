"""AI Hot Radar - Scheduler Service 测试

使用临时数据库和 Fake ScanOrchestrator，不访问真实网络。

T032 起：默认 SCHEDULER_ENABLED=False 旁路文件锁；需要 lock 行为的用例单独注入 SchedulerLock。
"""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.scheduler_lock import SchedulerLock
from app.db.init_db import init_test_db
from app.models.enums import MonitoringMode
from app.models.subscription import Subscription
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.scheduler_service import (
    FREQUENCY_MAP,
    SchedulerService,
    execute_subscription_scan,
    get_scheduler_service,
    set_scheduler_service,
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
async def scheduler(db_session: AsyncSession) -> SchedulerService:
    """创建调度器实例（不启动）。"""
    # T032：测试环境默认禁用 Scheduler，避免文件锁污染
    from app.core import config as _config
    _config._settings = None
    import os
    os.environ["SCHEDULER_ENABLED"] = "false"
    get_settings()  # 重新加载以应用 env

    svc = SchedulerService(db_session)
    # 重置全局单例
    set_scheduler_service(svc)
    yield svc
    set_scheduler_service(None)
    # 清理 env，避免污染后续测试
    os.environ.pop("SCHEDULER_ENABLED", None)
    _config._settings = None
    get_settings()


@pytest_asyncio.fixture
async def enabled_subscription(db_session: AsyncSession) -> Subscription:
    """创建启用订阅。"""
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

    # 添加 active SearchStrategy
    strategy_repo = SearchStrategyRepository(db_session)
    await strategy_repo.create(
        {
            "subscription_id": sub.id,
            "is_active": True,
            "exact_queries": {"queries": ["AI"]},
        }
    )
    await db_session.commit()

    return sub


@pytest_asyncio.fixture
async def disabled_subscription(db_session: AsyncSession) -> Subscription:
    """创建禁用订阅。"""
    sub_repo = SubscriptionRepository(db_session)
    sub = await sub_repo.create(
        {
            "name": "Disabled Sub",
            "topic": "ML",
            "monitoring_mode": MonitoringMode.EXACT_MONITORING,
            "enabled": False,
            "scan_frequency": "3h",
            "summary_language": "original",
        }
    )
    await db_session.commit()
    return sub


# ============================================================
# 基础功能测试
# ============================================================


class TestSchedulerBasics:
    """调度器基础功能测试。"""

    def test_scheduler_initialization(self, scheduler: SchedulerService):
        """测试调度器初始化。"""
        assert scheduler is not None
        assert scheduler.scheduler is not None
        assert not scheduler.scheduler.running

    def test_get_job_id(self, scheduler: SchedulerService):
        """测试任务 ID 生成稳定性。"""
        sub_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
        job_id = scheduler.get_job_id(sub_id)
        assert job_id == "subscription_scan:00000000-0000-0000-0000-000000000001"

        # 多次调用返回相同 ID
        assert scheduler.get_job_id(sub_id) == job_id

    def test_frequency_map(self):
        """测试频率映射完整性。"""
        expected = {"30m": 30, "1h": 60, "3h": 180, "6h": 360, "24h": 1440}
        assert FREQUENCY_MAP == expected


# ============================================================
# 任务管理测试
# ============================================================


class TestJobManagement:
    """任务管理测试。"""

    @pytest.mark.asyncio
    async def test_add_job(self, scheduler: SchedulerService, enabled_subscription: Subscription):
        """测试添加任务。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )

        job_id = scheduler.get_job_id(enabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is not None
        assert job.id == job_id

    @pytest.mark.asyncio
    async def test_add_job_duplicate_idempotent(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试重复添加任务幂等性（不创建多个任务）。"""
        job_id = scheduler.get_job_id(enabled_subscription.id)

        # 添加两次
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )

        # 只有一个任务
        jobs = [j for j in scheduler.scheduler.get_jobs() if j.id == job_id]
        assert len(jobs) == 1

    @pytest.mark.asyncio
    async def test_update_job_frequency(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试修改任务频率。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )

        # 更新为 3h
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "3h"
        )

        job_id = scheduler.get_job_id(enabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is not None
        # 验证触发器间隔（转换为分钟）
        interval_minutes = job.trigger.interval_length / 60
        assert interval_minutes == 180

    @pytest.mark.asyncio
    async def test_unsupported_frequency_safely_fails(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试不支持的频率安全失败（不创建任务）。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "invalid"
        )

        job_id = scheduler.get_job_id(enabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is None

    @pytest.mark.asyncio
    async def test_remove_job(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试移除任务。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )

        scheduler.remove_subscription_job(enabled_subscription.id)

        job_id = scheduler.get_job_id(enabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is None

    @pytest.mark.asyncio
    async def test_remove_nonexistent_job_no_error(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试移除不存在的任务不报错。"""
        scheduler.remove_subscription_job(enabled_subscription.id)
        # 不应抛出异常


# ============================================================
# 启动恢复测试
# ============================================================


class TestStartupRecovery:
    """启动恢复测试。"""

    @pytest.mark.asyncio
    async def test_startup_recovery_adds_enabled_jobs(
        self, scheduler: SchedulerService, enabled_subscription: Subscription, db_session: AsyncSession
    ):
        """测试启动恢复为启用订阅添加任务。"""
        await scheduler.startup_recovery(db_session)

        job_id = scheduler.get_job_id(enabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is not None

    @pytest.mark.asyncio
    async def test_startup_recovery_skips_disabled_jobs(
        self,
        scheduler: SchedulerService,
        disabled_subscription: Subscription,
        db_session: AsyncSession,
    ):
        """测试启动恢复跳过禁用订阅。"""
        await scheduler.startup_recovery(db_session)

        job_id = scheduler.get_job_id(disabled_subscription.id)
        job = scheduler.scheduler.get_job(job_id)

        assert job is None

    @pytest.mark.asyncio
    async def test_startup_recovery_clears_stale_jobs(
        self,
        scheduler: SchedulerService,
        enabled_subscription: Subscription,
        disabled_subscription: Subscription,
        db_session: AsyncSession,
    ):
        """测试启动恢复清除残留任务。"""
        # 手动为禁用订阅添加任务
        await scheduler.add_or_update_subscription_job(
            disabled_subscription.id, "1h"
        )

        # 执行恢复（应该清除禁用订阅的任务）
        await scheduler.startup_recovery(db_session)

        # 禁用订阅的任务应该被清除
        disabled_job_id = scheduler.get_job_id(disabled_subscription.id)
        assert scheduler.scheduler.get_job(disabled_job_id) is None

        # 启用订阅的任务应该存在
        enabled_job_id = scheduler.get_job_id(enabled_subscription.id)
        assert scheduler.scheduler.get_job(enabled_job_id) is not None


# ============================================================
# 生命周期测试
# ============================================================


class TestLifecycle:
    """生命周期测试。"""

    @pytest.mark.asyncio
    async def test_start_and_shutdown(self, db_session: AsyncSession, tmp_path):
        """测试启动和关闭（需要异步上下文）。

        T032：使用注入的 lock 对象，避开全局 SCHEDULER_ENABLED 旁路。
        """
        from app.core import config as _config
        import os
        _config._settings = None
        os.environ.pop("SCHEDULER_ENABLED", None)
        get_settings()

        lock = SchedulerLock(tmp_path / "scheduler.lock")
        svc = SchedulerService(db_session, lock=lock)
        assert not svc.scheduler.running

        svc.start()
        assert svc.scheduler.running
        assert svc.is_lock_owner is True

        svc.shutdown(wait=False)
        # shutdown 是异步的，状态可能需要一点时间更新
        # 只验证不抛出异常即可
        assert svc.is_lock_owner is False
        _config._settings = None
        get_settings()

    @pytest.mark.asyncio
    async def test_shutdown_idempotent(self, db_session: AsyncSession, tmp_path):
        """测试多次关闭不报错。"""
        from app.core import config as _config
        import os
        _config._settings = None
        os.environ.pop("SCHEDULER_ENABLED", None)
        get_settings()

        lock = SchedulerLock(tmp_path / "scheduler.lock")
        svc = SchedulerService(db_session, lock=lock)
        svc.shutdown(wait=False)
        svc.shutdown(wait=False)
        svc.shutdown(wait=False)
        # 不应抛出异常
        _config._settings = None
        get_settings()

    @pytest.mark.asyncio
    async def test_start_skips_when_disabled(self, db_session: AsyncSession, tmp_path):
        """T032：SCHEDULER_ENABLED=False 时不获取锁、不启动 Scheduler。"""
        from app.core import config as _config
        import os
        _config._settings = None
        os.environ["SCHEDULER_ENABLED"] = "false"
        get_settings()

        lock = SchedulerLock(tmp_path / "scheduler.lock")
        svc = SchedulerService(db_session, lock=lock)
        svc.start()
        # 锁未获取
        assert svc.is_lock_owner is False
        # scheduler 未启动
        assert svc.scheduler.running is False
        # 锁文件未创建
        assert not (tmp_path / "scheduler.lock").exists()

        svc.shutdown(wait=False)  # 也不应抛错

        # 清理
        os.environ.pop("SCHEDULER_ENABLED", None)
        _config._settings = None
        get_settings()


# ============================================================
# 状态查询测试
# ============================================================


class TestStatusQueries:
    """状态查询测试。"""

    @pytest.mark.asyncio
    async def test_get_status_running(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试获取调度器状态。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "1h"
        )

        # 不需要启动调度器也能查询状态
        status = scheduler.get_status()

        assert "running" in status
        assert "job_count" in status
        assert "jobs" in status
        assert status["job_count"] == 1
        assert len(status["jobs"]) == 1
        assert status["jobs"][0]["subscription_id"] == str(enabled_subscription.id)

    @pytest.mark.asyncio
    async def test_get_subscription_job_status_exists(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试获取订阅任务状态（任务存在）。"""
        await scheduler.add_or_update_subscription_job(
            enabled_subscription.id, "3h"
        )

        status = scheduler.get_subscription_job_status(enabled_subscription.id)

        assert status is not None
        assert status["registered"] is True
        assert status["subscription_id"] == str(enabled_subscription.id)
        assert status["frequency"] == "3h"
        # next_run_time 在调度器未启动时为 None（正常行为）
        assert status["next_run_time"] is None

    @pytest.mark.asyncio
    async def test_get_subscription_job_status_not_exists(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试获取订阅任务状态（任务不存在）。"""
        status = scheduler.get_subscription_job_status(enabled_subscription.id)

        assert status is None


# ============================================================
# 执行测试（Mock）
# ============================================================


class TestExecution:
    """执行测试（使用 Mock）。"""

    @pytest.mark.asyncio
    async def test_execute_scan_calls_orchestrator(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试执行扫描调用 ScanOrchestrator。"""
        # 创建真实的 async_sessionmaker mock
        mock_session = AsyncMock(spec=AsyncSession)
        mock_orchestrator = AsyncMock()

        # 直接 mock ScanOrchestrator 并记录调用
        with patch("app.services.scheduler_service.ScanOrchestrator") as mock_orch_cls:
            mock_orch_cls.return_value = mock_orchestrator

            # Mock get_session_factory 返回一个可调用对象
            with patch("app.db.session.get_session_factory") as mock_get_factory:
                # 返回一个函数，该函数返回 async context manager
                def mock_factory():
                    class MockSessionMaker:
                        async def __aenter__(self):
                            return mock_session

                        async def __aexit__(self, *args):
                            pass

                    return MockSessionMaker()

                mock_get_factory.return_value = mock_factory

                # 调用模块级函数（不再是实例方法）
                await execute_subscription_scan(enabled_subscription.id)

                # 验证 orchestrator 被调用
                mock_orchestrator.trigger_scan.assert_called_once_with(
                    enabled_subscription.id
                )

    @pytest.mark.asyncio
    async def test_execute_scan_error_isolation(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试扫描失败不影响调度器（错误隔离）。"""
        mock_session = AsyncMock(spec=AsyncSession)
        mock_orchestrator = AsyncMock()
        mock_orchestrator.trigger_scan.side_effect = RuntimeError("Test error")

        with patch("app.services.scheduler_service.ScanOrchestrator") as mock_orch_cls:
            mock_orch_cls.return_value = mock_orchestrator

            with patch("app.db.session.get_session_factory") as mock_get_factory:
                def mock_factory():
                    class MockSessionMaker:
                        async def __aenter__(self):
                            return mock_session

                        async def __aexit__(self, *args):
                            pass

                    return MockSessionMaker()

                mock_get_factory.return_value = mock_factory

                # 不应抛出异常（调用模块级函数）
                await execute_subscription_scan(enabled_subscription.id)

                # 验证逻辑：不因任务失败而停止
                assert True  # 到这里说明没有抛出异常

    @pytest.mark.asyncio
    async def test_execute_scan_concurrency_guard(
        self, scheduler: SchedulerService, enabled_subscription: Subscription
    ):
        """测试并发扫描保护（由 ScanOrchestrator 的锁处理）。"""
        # 这个测试验证调度器能正确调用 ScanOrchestrator
        # 并发防护由 ScanOrchestrator 的 _scan_locks 处理
        mock_session = AsyncMock(spec=AsyncSession)
        mock_orchestrator = AsyncMock()

        with patch("app.services.scheduler_service.ScanOrchestrator") as mock_orch_cls:
            mock_orch_cls.return_value = mock_orchestrator

            with patch("app.db.session.get_session_factory") as mock_get_factory:
                def mock_factory():
                    class MockSessionMaker:
                        async def __aenter__(self):
                            return mock_session

                        async def __aexit__(self, *args):
                            pass

                    return MockSessionMaker()

                mock_get_factory.return_value = mock_factory

                # 多次调用模块级函数
                await execute_subscription_scan(enabled_subscription.id)
                await execute_subscription_scan(enabled_subscription.id)

                # 两次都应调用 orchestrator
                assert mock_orchestrator.trigger_scan.call_count == 2


# ============================================================
# 单例测试
# ============================================================


class TestSingleton:
    """全局单例测试。"""

    def test_get_scheduler_service_singleton(self):
        """测试获取全局单例。"""
        svc1 = get_scheduler_service()
        svc2 = get_scheduler_service()

        assert svc1 is svc2

    def test_set_scheduler_service(self):
        """测试设置全局服务。"""
        custom = SchedulerService()
        set_scheduler_service(custom)

        assert get_scheduler_service() is custom

        # 重置
        set_scheduler_service(None)
