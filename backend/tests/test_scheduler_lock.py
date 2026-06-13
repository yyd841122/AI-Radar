"""AI Hot Radar - Scheduler Lock 专项测试

覆盖 T032 单实例保护：
- 文件锁 acquire / release / 二进程互斥
- 锁目录自动创建
- 不可写路径下抛错
- SchedulerService start / shutdown 在 lock owner / 非 owner 下的行为
- SCHEDULER_ENABLED=False 旁路
- Scheduler 启动异常时锁被释放
- 锁文件留在磁盘上不被自动删除（避免误删仍活跃进程的锁）
"""

import os
import stat
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.scheduler_lock import SchedulerLock
from app.db.init_db import init_test_db
from app.models.enums import MonitoringMode
from app.models.subscription import Subscription
from app.repositories.subscription import SubscriptionRepository
from app.services.scheduler_service import SchedulerService, set_scheduler_service


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture
def lock_path(tmp_path: Path) -> Path:
    """临时锁文件路径。"""
    return tmp_path / "scheduler.lock"


# ============================================================
# SchedulerLock 基础测试
# ============================================================


class TestSchedulerLockBasics:
    """SchedulerLock 基础行为。"""

    def test_first_acquire_succeeds(self, lock_path: Path):
        """第一个实例获取成功。"""
        lock = SchedulerLock(lock_path)
        assert lock.acquire() is True
        assert lock.is_owner is True
        # 锁文件已被创建
        assert lock_path.exists()
        # owner marker 已写入（通过 FD 读取，避免 Windows 下 msvcrt 锁阻塞）
        assert lock._fd is not None
        import os as _os
        _os.lseek(lock._fd, 0, _os.SEEK_SET)
        content = _os.read(lock._fd, 256)
        assert b"ai-radar-scheduler-owner:" in content
        lock.release()

    def test_release_clears_ownership(self, lock_path: Path):
        """release 后 is_owner 变 False。"""
        lock = SchedulerLock(lock_path)
        lock.acquire()
        assert lock.is_owner is True
        lock.release()
        assert lock.is_owner is False

    def test_release_when_not_owner_is_noop(self, lock_path: Path):
        """非 owner 调用 release 是安全 no-op，不抛异常。"""
        lock1 = SchedulerLock(lock_path)
        lock1.acquire()

        lock2 = SchedulerLock(lock_path)
        # lock2 没获取成功，但调用 release 不应抛错
        lock2.release()
        assert lock2.is_owner is False
        # lock1 仍持有
        assert lock1.is_owner is True
        lock1.release()


class TestSchedulerLockMutualExclusion:
    """两个进程互斥：第二个实例 acquire 返回 False。"""

    def test_second_instance_fails(self, lock_path: Path):
        """第二个实例获取失败。"""
        lock1 = SchedulerLock(lock_path)
        assert lock1.acquire() is True

        lock2 = SchedulerLock(lock_path)
        assert lock2.acquire() is False
        assert lock2.is_owner is False

        lock1.release()

    def test_release_then_new_acquire_succeeds(self, lock_path: Path):
        """释放后新实例可立即获取。"""
        lock1 = SchedulerLock(lock_path)
        assert lock1.acquire() is True
        lock1.release()

        lock2 = SchedulerLock(lock_path)
        assert lock2.acquire() is True
        assert lock2.is_owner is True
        lock2.release()

    def test_lock_file_not_deleted_on_release(self, lock_path: Path):
        """释放后锁文件留在磁盘上（避免误删仍活跃进程的锁）。"""
        lock = SchedulerLock(lock_path)
        lock.acquire()
        assert lock_path.exists()
        lock.release()
        # 锁文件仍存在
        assert lock_path.exists()


class TestSchedulerLockDirectory:
    """锁目录行为。"""

    def test_creates_parent_directory_if_missing(self, tmp_path: Path):
        """锁目录不存在时可安全创建。"""
        nested = tmp_path / "a" / "b" / "scheduler.lock"
        assert not nested.parent.exists()
        lock = SchedulerLock(nested)
        assert lock.acquire() is True
        assert nested.parent.exists()
        lock.release()

    def test_unwritable_path_raises(self, tmp_path: Path):
        """锁路径不可写时抛 OSError（不静默）。"""
        if os.name == "nt":
            pytest.skip("POSIX-only test")
        # 创建只读目录
        ro_dir = tmp_path / "readonly"
        ro_dir.mkdir()
        os.chmod(ro_dir, stat.S_IRUSR | stat.S_IXUSR)
        try:
            lock = SchedulerLock(ro_dir / "scheduler.lock")
            with pytest.raises(OSError):
                lock.acquire()
        finally:
            os.chmod(ro_dir, stat.S_IRWXU)


class TestSchedulerLockReentrant:
    """同一 SchedulerLock 多次 acquire 行为。"""

    def test_double_acquire_returns_true(self, lock_path: Path):
        """同一 lock 多次 acquire 幂等返回 True。"""
        lock = SchedulerLock(lock_path)
        assert lock.acquire() is True
        assert lock.acquire() is True
        assert lock.is_owner is True
        lock.release()


# ============================================================
# SchedulerService 集成测试
# ============================================================


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """创建临时数据库 Session。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_test_db(engine)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def enabled_subscription(db_session: AsyncSession) -> Subscription:
    """创建启用订阅。"""
    sub_repo = SubscriptionRepository(db_session)
    sub = await sub_repo.create({
        "name": "Lock Test Sub",
        "topic": "AI",
        "monitoring_mode": MonitoringMode.EXACT_MONITORING,
        "enabled": True,
        "scan_frequency": "1h",
        "summary_language": "original",
    })
    await db_session.commit()
    return sub


class TestSchedulerServiceStartWithLock:
    """SchedulerService.start() 接入锁后的行为。"""

    @pytest.mark.asyncio
    async def test_start_acquires_lock_and_starts_scheduler(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """start() 获取锁并启动 Scheduler。"""
        svc = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        set_scheduler_service(svc)
        try:
            svc.start()
            assert svc.is_lock_owner is True
            assert svc.scheduler.running is True
        finally:
            svc.shutdown(wait=False)
            set_scheduler_service(None)

    @pytest.mark.asyncio
    async def test_start_idempotent(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """start() 多次调用幂等。"""
        svc = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        set_scheduler_service(svc)
        try:
            svc.start()
            svc.start()
            svc.start()
            assert svc.is_lock_owner is True
            assert svc.scheduler.running is True
        finally:
            svc.shutdown(wait=False)
            set_scheduler_service(None)

    @pytest.mark.asyncio
    async def test_second_instance_skips_scheduler(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """第二个实例 start() 不启动 Scheduler，API 路径仍可用。"""
        svc1 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc1.start()
        assert svc1.is_lock_owner is True

        svc2 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc2.start()
        assert svc2.is_lock_owner is False
        # 关键：第二个实例的 scheduler 不应运行
        assert svc2.scheduler.running is False

        # 第二个实例的 job 管理 API 仍可用（不依赖锁）
        assert hasattr(svc2, "add_or_update_subscription_job")

        svc1.shutdown(wait=False)

    @pytest.mark.asyncio
    async def test_non_owner_shutdown_is_noop(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """非 owner shutdown 不抛异常，不影响 owner 状态。"""
        svc1 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc1.start()

        svc2 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc2.start()
        assert svc2.is_lock_owner is False

        # 非 owner 关闭
        svc2.shutdown(wait=False)
        # 不应抛异常，svc1 仍持有
        assert svc1.is_lock_owner is True
        assert svc1.scheduler.running is True

        svc1.shutdown(wait=False)
        assert svc1.is_lock_owner is False

    @pytest.mark.asyncio
    async def test_owner_shutdown_releases_lock_for_takeover(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """owner 关闭后新实例可接管。"""
        svc1 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc1.start()
        assert svc1.is_lock_owner is True

        svc1.shutdown(wait=False)
        assert svc1.is_lock_owner is False

        svc2 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc2.start()
        assert svc2.is_lock_owner is True
        svc2.shutdown(wait=False)
        set_scheduler_service(None)

    @pytest.mark.asyncio
    async def test_start_releases_lock_on_scheduler_failure(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """Scheduler 启动异常时锁被释放。"""
        svc = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        set_scheduler_service(svc)

        # 注入异常：scheduler.start() 抛错
        with patch.object(svc.scheduler, "start", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                svc.start()

        # 锁应被释放
        assert svc.is_lock_owner is False

        # 新实例可以接管
        svc2 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc2.start()
        assert svc2.is_lock_owner is True
        svc2.shutdown(wait=False)
        set_scheduler_service(None)

    @pytest.mark.asyncio
    async def test_status_exposes_lock_held(
        self, db_session: AsyncSession, lock_path: Path
    ):
        """get_status() 暴露 lock_held 字段。"""
        svc1 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc1.start()
        status1 = svc1.get_status()
        assert status1["lock_held"] is True

        svc2 = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        svc2.start()
        status2 = svc2.get_status()
        assert status2["lock_held"] is False

        svc1.shutdown(wait=False)
        set_scheduler_service(None)


class TestSchedulerServiceDisabled:
    """SCHEDULER_ENABLED=False 行为。"""

    @pytest.mark.asyncio
    async def test_disabled_skips_lock_acquisition(
        self, db_session: AsyncSession, lock_path: Path, monkeypatch
    ):
        """disabled 模式下不获取锁，不启动 Scheduler。"""
        # 通过 env 覆盖（settings 是单例）
        from app.core import config as _config
        _config._settings = None
        monkeypatch.setenv("SCHEDULER_ENABLED", "false")
        get_settings()  # 重新加载

        svc = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        set_scheduler_service(svc)
        try:
            svc.start()
            # 锁未获取
            assert svc.is_lock_owner is False
            # scheduler 未启动
            assert svc.scheduler.running is False
            # 锁文件未被创建
            assert not lock_path.exists()
        finally:
            set_scheduler_service(None)
            # 恢复默认
            monkeypatch.delenv("SCHEDULER_ENABLED", raising=False)
            _config._settings = None
            get_settings()

    @pytest.mark.asyncio
    async def test_disabled_shutdown_is_safe(
        self, db_session: AsyncSession, lock_path: Path, monkeypatch
    ):
        """disabled 模式下 shutdown 不抛异常。"""
        from app.core import config as _config
        _config._settings = None
        monkeypatch.setenv("SCHEDULER_ENABLED", "false")
        get_settings()

        svc = SchedulerService(db_session, lock=SchedulerLock(lock_path))
        set_scheduler_service(svc)
        try:
            svc.start()
            svc.shutdown(wait=False)  # 不应抛
            assert svc.is_lock_owner is False
        finally:
            set_scheduler_service(None)
            monkeypatch.delenv("SCHEDULER_ENABLED", raising=False)
            _config._settings = None
            get_settings()
