"""AI Hot Radar - Scheduler Service

定时扫描调度服务：管理 APScheduler，为启用订阅创建定时任务，到期调用 ScanOrchestrator。

单实例保护：通过跨平台文件锁保证同一台服务器上仅一个进程实际启动 APScheduler；
非 owner 进程仍可作为 API worker 运行，所有 job 管理 API 仍然可用。
"""

import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.scheduler_lock import SchedulerLock
from app.repositories.subscription import SubscriptionRepository
from app.services.scan_orchestrator import ScanOrchestrator

logger = logging.getLogger(__name__)

# 任务 ID 前缀
JOB_PREFIX = "subscription_scan"
REPORT_JOB_PREFIX = "subscription_report"

# 扫描频率映射（分钟）
FREQUENCY_MAP = {
    "30m": 30,
    "1h": 60,
    "3h": 180,
    "6h": 360,
    "24h": 1440,
}

# 任务存储数据库路径
SCHEDULER_DB_URL = "sqlite:///data/scheduler.db"


async def execute_subscription_scan(subscription_id: uuid.UUID) -> None:
    """执行订阅扫描任务（模块级函数，可序列化）。

    这是 APScheduler Job 的 callable，必须是模块级函数才能被 pickle 序列化。

    Args:
        subscription_id: 订阅 ID
    """
    logger.info("Executing scheduled scan for subscription: %s", subscription_id)

    # 需要创建新的数据库会话
    from app.db.session import get_session_factory

    async_session_maker = get_session_factory()

    async with async_session_maker() as session:
        orchestrator = ScanOrchestrator(session)
        try:
            # 调用现有的 trigger_scan
            await orchestrator.trigger_scan(subscription_id)
            logger.info("Scheduled scan completed for subscription: %s", subscription_id)
        except Exception as e:
            # 记录错误但不抛出异常（避免影响其他任务）
            logger.error(
                "Scheduled scan failed for subscription: %s, error: %s",
                subscription_id,
                str(e),
                exc_info=True,
            )


async def execute_scheduled_daily_report(subscription_id: uuid.UUID) -> None:
    """执行订阅日报生成和发送任务（模块级函数，可序列化）。

    这是 APScheduler Job 的 callable，必须是模块级函数才能被 pickle 序列化。

    Args:
        subscription_id: 订阅 ID
    """
    logger.info("Executing scheduled daily report for subscription: %s", subscription_id)

    from app.db.session import get_session_factory
    from app.models.subscription import Subscription
    from app.schemas.report import ReportGenerateRequest
    from app.models.enums import ReportType
    from app.services.notification_service import NotificationService

    async_session_maker = get_session_factory()

    async with async_session_maker() as session:
        try:
            # 1. 检查订阅是否存在并启用
            subscription = await session.get(Subscription, subscription_id)
            if not subscription or not subscription.enabled:
                logger.debug(
                    "Subscription %s not found or disabled, skipping daily report",
                    subscription_id,
                )
                return

            # 2. 生成日报（使用稳定的秒级时间边界）
            from app.services.report_service import ReportService
            report_service = ReportService(session)

            now = datetime.now(UTC)
            window_end = now.replace(microsecond=0)
            window_start = window_end - timedelta(hours=24)

            request = ReportGenerateRequest(
                subscription_id=subscription_id,
                report_type=ReportType.DAILY,
                window_start=window_start,
                window_end=window_end,
            )

            report_response = await report_service.generate_report(request)
            logger.info(
                "Daily report generated for subscription: %s, report_id: %s",
                subscription_id,
                report_response.id,
            )

            # 3. 发送通知（通过 NotificationService）
            notification_service = NotificationService(session)
            await notification_service.send_scheduled_report_notification(
                subscription_id=subscription_id,
                report_id=report_response.id,
            )

            logger.info(
                "Scheduled daily report completed for subscription: %s",
                subscription_id,
            )
        except Exception as e:
            # 记录安全摘要，不暴露敏感信息
            logger.error(
                "Scheduled daily report failed for subscription: %s, error: %s",
                subscription_id,
                str(e),
                exc_info=True,
            )


class SchedulerService:
    """定时扫描调度服务。"""

    def __init__(
        self,
        db_session: AsyncSession | None = None,
        lock: SchedulerLock | None = None,
    ):
        """初始化调度器。

        Args:
            db_session: 数据库会话（用于启动恢复和任务执行时获取订阅状态）
            lock: 单实例锁对象（可选；测试可注入自定义 lock；运行时由 start() 创建）
        """
        self._db_session = db_session
        self._scheduler: AsyncIOScheduler | None = None
        self._jobstore = SQLAlchemyJobStore(url=SCHEDULER_DB_URL)
        self._lock: SchedulerLock | None = lock
        self._is_lock_owner = False

    @property
    def scheduler(self) -> AsyncIOScheduler:
        """获取调度器实例（懒加载）。"""
        if self._scheduler is None:
            self._scheduler = AsyncIOScheduler(
                jobstores={"default": self._jobstore},
                timezone=UTC,
            )
        return self._scheduler

    @property
    def is_lock_owner(self) -> bool:
        """当前进程是否持有调度器单实例锁（即是否真正运行 Scheduler）。"""
        return self._is_lock_owner

    def start(self) -> None:
        """启动调度器。

        行为：
        - 若 SCHEDULER_ENABLED=False：仅记录日志，**不**启动 Scheduler，所有 job 管理 API 仍可用。
        - 否则尝试获取 SchedulerLock：
          - 成功 → 启动 Scheduler，记录 acquired
          - 失败 → 不启动 Scheduler，记录 skipped
        - 多次调用幂等。
        """
        if self._is_lock_owner and self.scheduler.running:
            return

        settings = get_settings()

        if not settings.SCHEDULER_ENABLED:
            logger.info(
                "Scheduler disabled (SCHEDULER_ENABLED=False); skipping startup. "
                "Job management APIs remain available."
            )
            return

        # 构造锁（运行时）
        if self._lock is None:
            lock_path = self._resolve_lock_path(settings.SCHEDULER_LOCK_PATH)
            self._lock = SchedulerLock(lock_path)

        # 尝试获取锁
        logger.info(
            "Scheduler lock: attempting acquire path=%s pid=%s",
            self._lock.path,
            os.getpid(),
        )
        try:
            acquired = self._lock.acquire()
        except OSError as e:
            logger.error("Scheduler lock: failed to acquire file lock: %s", e)
            raise

        if not acquired:
            logger.warning(
                "Scheduler lock: skipped (held by another instance). "
                "This process will run as a pure API worker."
            )
            return

        # 成功获取，启动 Scheduler
        self._is_lock_owner = True
        try:
            if not self.scheduler.running:
                self.scheduler.start()
            logger.info("Scheduler lock: acquired; scheduler started")
        except Exception as e:
            # 启动失败：释放锁并 re-raise
            logger.error("Scheduler lock: releasing after start failure: %s", e)
            self._is_lock_owner = False
            try:
                self._lock.release()
            except Exception:  # noqa: BLE001
                pass
            raise

    def shutdown(self, wait: bool = True) -> None:
        """关闭调度器。

        仅当本进程是 lock owner 时才真正关闭 Scheduler 并释放锁；
        非 owner 调用是安全 no-op。
        """
        if not self._is_lock_owner:
            # 非 owner：不调用 scheduler.shutdown()（避免影响他人持有的 lock）
            logger.debug("Scheduler lock: release skipped (not owner)")
            return

        if self.scheduler.running:
            self.scheduler.shutdown(wait=wait)
            logger.info("Scheduler shutdown complete")

        # 释放锁
        if self._lock is not None:
            try:
                self._lock.release()
            except Exception as e:  # noqa: BLE001
                logger.warning("Scheduler lock: release failed: %s", e)
        self._is_lock_owner = False

    @staticmethod
    def _resolve_lock_path(raw_path: str) -> Path:
        """解析锁文件路径：相对路径基于 backend/ 解析。"""
        p = Path(raw_path)
        if p.is_absolute():
            return p
        backend_dir = Path(__file__).resolve().parent.parent.parent
        return (backend_dir / raw_path).resolve()

    async def startup_recovery(self, session: AsyncSession) -> None:
        """启动时恢复所有启用订阅的定时任务。

        流程：
        1. 获取所有启用的订阅
        2. 为每个订阅创建或更新任务（使用 replace_existing）
        3. 清理已禁用或删除订阅的残留任务
        """
        sub_repo = SubscriptionRepository(session)
        enabled_subs = await sub_repo.list_enabled()

        # 记录当前启用订阅 ID 集合
        enabled_ids = {sub.id for sub in enabled_subs}

        # 获取调度器中的现有任务
        existing_jobs = self.scheduler.get_jobs()
        existing_scan_job_ids = {job.id for job in existing_jobs if job.id and job.id.startswith(JOB_PREFIX)}
        existing_report_job_ids = {job.id for job in existing_jobs if job.id and job.id.startswith(REPORT_JOB_PREFIX)}

        # 为启用订阅创建任务
        for sub in enabled_subs:
            await self.add_or_update_subscription_job(sub.id, sub.scan_frequency)
            await self.add_or_update_daily_report_job(sub.id)

        # 清理残留任务（已禁用或删除的订阅）
        for job_id in existing_scan_job_ids:
            # 从 job_id 提取 subscription_id
            try:
                sub_id_str = job_id.replace(f"{JOB_PREFIX}:", "")
                sub_uuid = uuid.UUID(sub_id_str)
                if sub_uuid not in enabled_ids:
                    self.remove_subscription_job(sub_uuid)
                    logger.info("Removed stale scan job for subscription: %s", sub_uuid)
            except (ValueError, AttributeError):
                # 无法解析的 job_id，跳过
                continue

        # 清理残留的日报任务
        for job_id in existing_report_job_ids:
            try:
                # subscription_report:{subscription_id}:daily
                parts = job_id.replace(f"{REPORT_JOB_PREFIX}:", "")
                sub_id_str = parts.replace(":daily", "")
                sub_uuid = uuid.UUID(sub_id_str)
                if sub_uuid not in enabled_ids:
                    self.remove_daily_report_job(sub_uuid)
                    logger.info("Removed stale report job for subscription: %s", sub_uuid)
            except (ValueError, AttributeError):
                continue

        logger.info("Startup recovery completed. Active jobs: %d", len(self.scheduler.get_jobs()))

    def get_job_id(self, subscription_id: uuid.UUID) -> str:
        """生成稳定的任务 ID。"""
        return f"{JOB_PREFIX}:{subscription_id}"

    async def add_or_update_subscription_job(
        self,
        subscription_id: uuid.UUID,
        scan_frequency: str,
    ) -> None:
        """为订阅添加或更新定时任务。

        Args:
            subscription_id: 订阅 ID
            scan_frequency: 扫描频率（30m, 1h, 3h, 6h, 24h）
        """
        if scan_frequency not in FREQUENCY_MAP:
            logger.warning(
                "Unsupported scan frequency: %s for subscription: %s",
                scan_frequency,
                subscription_id,
            )
            return

        minutes = FREQUENCY_MAP[scan_frequency]
        job_id = self.get_job_id(subscription_id)

        # 检查任务是否已存在
        existing_job = self.scheduler.get_job(job_id)

        if existing_job:
            # 更新现有任务的触发器
            self.scheduler.reschedule_job(
                job_id,
                trigger=IntervalTrigger(minutes=minutes, timezone=UTC),
            )
            logger.debug(
                "Updated job for subscription: %s, frequency: %s",
                subscription_id,
                scan_frequency,
            )
        else:
            # 添加新任务（使用模块级函数以确保可序列化）
            self.scheduler.add_job(
                execute_subscription_scan,
                trigger=IntervalTrigger(minutes=minutes, timezone=UTC),
                id=job_id,
                args=[subscription_id],
                replace_existing=True,
            )
            logger.debug(
                "Added job for subscription: %s, frequency: %s",
                subscription_id,
                scan_frequency,
            )

    def remove_subscription_job(self, subscription_id: uuid.UUID) -> None:
        """移除订阅的定时任务。"""
        job_id = self.get_job_id(subscription_id)
        job = self.scheduler.get_job(job_id)
        if job:
            self.scheduler.remove_job(job_id)
            logger.debug("Removed job for subscription: %s", subscription_id)

    # ============================================================
    # 日报 Job 管理
    # ============================================================

    def get_daily_report_job_id(self, subscription_id: uuid.UUID) -> str:
        """生成稳定的日报任务 ID。

        Args:
            subscription_id: 订阅 ID

        Returns:
            日报任务 ID
        """
        return f"{REPORT_JOB_PREFIX}:{subscription_id}:daily"

    async def add_or_update_daily_report_job(
        self,
        subscription_id: uuid.UUID,
    ) -> None:
        """为订阅添加或更新日报定时任务（每天执行一次）。

        Args:
            subscription_id: 订阅 ID
        """
        job_id = self.get_daily_report_job_id(subscription_id)

        # 检查任务是否已存在
        existing_job = self.scheduler.get_job(job_id)

        if existing_job:
            # 日报任务频率固定，不需要更新
            logger.debug(
                "Daily report job already exists for subscription: %s",
                subscription_id,
            )
        else:
            # 添加新任务（每天执行一次，使用模块级函数以确保可序列化）
            self.scheduler.add_job(
                execute_scheduled_daily_report,
                trigger=IntervalTrigger(minutes=24 * 60, timezone=UTC),
                id=job_id,
                args=[subscription_id],
                replace_existing=True,
            )
            logger.debug(
                "Added daily report job for subscription: %s",
                subscription_id,
            )

    def remove_daily_report_job(self, subscription_id: uuid.UUID) -> None:
        """移除订阅的日报定时任务。

        Args:
            subscription_id: 订阅 ID
        """
        job_id = self.get_daily_report_job_id(subscription_id)
        job = self.scheduler.get_job(job_id)
        if job:
            self.scheduler.remove_job(job_id)
            logger.debug("Removed daily report job for subscription: %s", subscription_id)

    def get_daily_report_job_status(self, subscription_id: uuid.UUID) -> dict | None:
        """获取订阅的日报任务状态。

        Args:
            subscription_id: 订阅 ID

        Returns:
            任务状态字典，如果任务不存在则返回 None
        """
        job_id = self.get_daily_report_job_id(subscription_id)
        job = self.scheduler.get_job(job_id)
        if not job:
            return None

        # next_run_time 可能不存在（调度器未启动）
        next_run = None
        if hasattr(job, "next_run_time") and job.next_run_time:
            next_run = job.next_run_time.isoformat()

        return {
            "job_id": job.id,
            "subscription_id": str(subscription_id),
            "registered": True,
            "next_run_time": next_run,
            "frequency": "24h",
            "enabled": True,
        }

    def get_status(self) -> dict:
        """获取调度器状态。

        Returns:
            包含调度器运行状态和任务信息的字典
        """
        jobs = self.scheduler.get_jobs()
        subscription_jobs = []
        for job in jobs:
            if job.id and job.id.startswith(JOB_PREFIX):
                # next_run_time 可能不存在（调度器未启动）
                next_run = None
                if hasattr(job, 'next_run_time') and job.next_run_time:
                    next_run = job.next_run_time.isoformat()

                subscription_jobs.append({
                    "job_id": job.id,
                    "subscription_id": job.id.replace(f"{JOB_PREFIX}:", ""),
                    "next_run_time": next_run,
                })

        return {
            "running": self.scheduler.running,
            "job_count": len(subscription_jobs),
            "jobs": subscription_jobs,
            "lock_held": self._is_lock_owner,
        }

    def get_subscription_job_status(self, subscription_id: uuid.UUID) -> dict | None:
        """获取订阅的任务状态。

        Args:
            subscription_id: 订阅 ID

        Returns:
            任务状态字典，如果任务不存在则返回 None
        """
        job_id = self.get_job_id(subscription_id)
        job = self.scheduler.get_job(job_id)
        if not job:
            return None

        # 从 trigger 推断频率
        frequency = "unknown"
        if hasattr(job.trigger, "interval_length"):
            minutes = job.trigger.interval_length / 60  # 转换为分钟
            for freq, mins in FREQUENCY_MAP.items():
                if mins == minutes:
                    frequency = freq
                    break

        # next_run_time 可能不存在（调度器未启动）
        next_run = None
        if hasattr(job, 'next_run_time') and job.next_run_time:
            next_run = job.next_run_time.isoformat()

        return {
            "job_id": job.id,
            "subscription_id": str(subscription_id),
            "registered": True,
            "next_run_time": next_run,
            "frequency": frequency,
        }


# 全局调度器实例
_scheduler_service: SchedulerService | None = None


def get_scheduler_service() -> SchedulerService:
    """获取全局调度器服务单例。"""
    global _scheduler_service
    if _scheduler_service is None:
        _scheduler_service = SchedulerService()
    return _scheduler_service


def set_scheduler_service(service: SchedulerService) -> None:
    """设置全局调度器服务（用于测试）。"""
    global _scheduler_service
    _scheduler_service = service
