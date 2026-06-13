"""AI Hot Radar - Scheduler API Router

调度器状态查询端点。
"""

from fastapi import APIRouter, Depends

from app.core.auth import require_admin
from app.services.scheduler_service import get_scheduler_service

router = APIRouter(
    prefix="/api/scheduler",
    tags=["scheduler"],
    dependencies=[Depends(require_admin)],
)


def _get_scheduler():
    """获取调度器服务依赖。"""
    return get_scheduler_service()


@router.get("/status")
async def get_scheduler_status(scheduler=Depends(_get_scheduler)):
    """获取调度器状态。

    返回调度器运行状态、任务数量、任务列表摘要，以及单实例锁持有情况。
    """
    status = scheduler.get_status()
    return {
        "running": status["running"],
        "job_count": status["job_count"],
        "jobs": status["jobs"],
        "lock_held": status.get("lock_held", False),
    }


@router.get("/subscriptions/{subscription_id}/schedule")
async def get_subscription_schedule(
    subscription_id: str,
    scheduler=Depends(_get_scheduler),
):
    """获取订阅的调度状态。

    返回订阅的定时任务信息，如果任务不存在则返回 registered=false。
    """
    from uuid import UUID

    status = scheduler.get_subscription_job_status(UUID(subscription_id))
    if status is None:
        return {
            "job_id": None,
            "subscription_id": subscription_id,
            "registered": False,
            "next_run_time": None,
            "frequency": None,
        }
    return status


@router.get("/subscriptions/{subscription_id}/report-schedule")
async def get_subscription_report_schedule(
    subscription_id: str,
    scheduler=Depends(_get_scheduler),
):
    """获取订阅的日报调度状态。

    返回订阅的日报定时任务信息，如果任务不存在则返回 registered=false。
    不返回任何密钥或收件地址。
    """
    from uuid import UUID

    status = scheduler.get_daily_report_job_status(UUID(subscription_id))
    if status is None:
        return {
            "job_id": None,
            "subscription_id": subscription_id,
            "registered": False,
            "next_run_time": None,
            "frequency": None,
            "enabled": False,
        }
    return status
