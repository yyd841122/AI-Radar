"""AI Hot Radar - Scan API Router

手动扫描触发、ScanRun 查询端点。
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.core.exceptions import SubscriptionNotFoundError
from app.core.scan_exceptions import (
    ActiveSearchStrategyRequiredError,
    NoAvailableSourcesError,
    ScanInProgressError,
    ScanRunNotFoundError,
    SubscriptionDisabledError,
)
from app.db.session import get_db
from app.models.enums import ScanStatus, TriggerType
from app.repositories.data_source import DataSourceRepository
from app.repositories.scan_run import ScanRunRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.source_cursor import SourceCursorRepository
from app.repositories.subscription import SubscriptionRepository
from app.schemas.scan_run import (
    ScanRunListResponse,
    ScanRunResponse,
    ScanTriggerAcceptedResponse,
    ScanTriggerResponse,
)
from app.services.async_scan_service import execute_async_scan
from app.services.scan_orchestrator import ScanOrchestrator
from app.sources.registry import get_adapter, list_registered
from app.sources.types import SourceInfo

logger = logging.getLogger(__name__)

# 异步扫描锁
_async_scan_locks: dict[UUID, bool] = {}

# 手动时间窗口最大跨度
MAX_MANUAL_WINDOW_HOURS = 168  # 7 天

# 首次扫描默认回看窗口
DEFAULT_FIRST_SCAN_WINDOW_HOURS = 24

router = APIRouter(
    prefix="/api",
    tags=["scan"],
    dependencies=[Depends(require_admin)],
)


def _to_http(exc: Exception) -> HTTPException:
    if isinstance(exc, SubscriptionNotFoundError):
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, ScanRunNotFoundError):
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, SubscriptionDisabledError):
        return HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, ActiveSearchStrategyRequiredError):
        return HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, NoAvailableSourcesError):
        return HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, ScanInProgressError):
        return HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message})
    logger.exception("Unexpected error during scan operation")
    return HTTPException(status_code=500, detail={"code": "internal_error", "message": "Internal server error"})


def _get_orchestrator(session: Annotated[AsyncSession, Depends(get_db)]) -> ScanOrchestrator:
    return ScanOrchestrator(session)


def _get_db_session(session: Annotated[AsyncSession, Depends(get_db)]) -> AsyncSession:
    return session


async def _validate_subscription_for_scan(
    session: AsyncSession,
    subscription_id: UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> tuple:
    """验证订阅并计算时间窗口。返回 (subscription, source_infos, effective_window_start, effective_window_end)。"""
    sub_repo = SubscriptionRepository(session)
    strategy_repo = SearchStrategyRepository(session)
    source_repo = DataSourceRepository(session)
    cursor_repo = SourceCursorRepository(session)

    # 检查订阅
    sub = await sub_repo.get_by_id(subscription_id)
    if sub is None:
        raise SubscriptionNotFoundError(str(subscription_id))
    if not sub.enabled:
        raise SubscriptionDisabledError(str(subscription_id))

    # 检查搜索策略
    strategy = await strategy_repo.get_active_for_subscription(subscription_id)
    if strategy is None:
        raise ActiveSearchStrategyRequiredError(str(subscription_id))

    # 选择数据源
    registered = set(list_registered())
    all_enabled = await source_repo.list_enabled()
    source_infos: list[SourceInfo] = []

    for ds in all_enabled:
        if ds.code in registered:
            try:
                get_adapter(ds.code)
                source_infos.append(
                    SourceInfo(
                        id=ds.id,
                        code=ds.code,
                        name=ds.name,
                        source_type=ds.source_type.value,
                        configuration=ds.configuration,
                    )
                )
            except Exception:
                logger.warning("DataSource %s adapter init failed, skipping", ds.code)

    if not source_infos:
        raise NoAvailableSourcesError(str(subscription_id))

    # 计算时间窗口
    now = datetime.now(UTC)
    effective_window_start = window_start
    effective_window_end = window_end or now

    if window_start is not None or window_end is not None:
        # 手动窗口
        ws = window_start
        we = window_end or now
        if ws and ws > we:
            ws = we - timedelta(hours=1)
        if ws and (we - ws) > timedelta(hours=MAX_MANUAL_WINDOW_HOURS):
            ws = we - timedelta(hours=MAX_MANUAL_WINDOW_HOURS)
        effective_window_start = ws
        effective_window_end = we
    else:
        # 自动窗口：检查游标
        has_cursor = False
        next_window_start: datetime | None = None
        for si in source_infos:
            cursor = await cursor_repo.get_cursor(si.id, subscription_id)
            if cursor and cursor.next_window_start:
                has_cursor = True
                if next_window_start is None or cursor.next_window_start < next_window_start:
                    next_window_start = cursor.next_window_start

        if has_cursor and next_window_start:
            effective_window_start = next_window_start
        else:
            effective_window_start = now - timedelta(hours=DEFAULT_FIRST_SCAN_WINDOW_HOURS)

    return sub, source_infos, effective_window_start, effective_window_end


@router.post(
    "/subscriptions/{subscription_id}/scan",
    response_model=ScanTriggerAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="手动触发订阅扫描（异步模式）",
    description="立即返回任务 ID，后台异步执行扫描。前端轮询 GET /api/scan-runs/{scan_run_id} 查询状态。",
)
async def trigger_manual_scan(
    subscription_id: UUID,
    session: Annotated[AsyncSession, Depends(_get_db_session)],
    window_start: datetime | None = Query(None, description="起始时间（UTC ISO8601，可选）"),
    window_end: datetime | None = Query(None, description="结束时间（UTC ISO8601，可选）"),
):
    """手动触发订阅扫描（异步模式）。"""
    # 1. 并发检查
    if _async_scan_locks.get(subscription_id):
        raise _to_http(ScanInProgressError(str(subscription_id)))

    # 2. 前置验证
    try:
        await _validate_subscription_for_scan(
            session, subscription_id, window_start, window_end
        )
    except (
        SubscriptionNotFoundError,
        SubscriptionDisabledError,
        ActiveSearchStrategyRequiredError,
        NoAvailableSourcesError,
    ) as exc:
        raise _to_http(exc) from exc
    except Exception as exc:
        raise _to_http(exc) from exc

    # 3. 创建 ScanRun
    scan_run_repo = ScanRunRepository(session)
    scan_run = await scan_run_repo.create_scan_run(
        subscription_id=subscription_id,
        trigger_type=TriggerType.MANUAL,
        window_start=window_start,
        window_end=window_end,
    )

    # 4. 更新状态为 running（让前端知道已在执行）
    scan_run.status = ScanStatus.RUNNING
    await session.commit()

    # 5. 记录锁并异步执行
    _async_scan_locks[subscription_id] = True
    asyncio.create_task(
        _run_async_scan(
            scan_run_id=scan_run.id,
            subscription_id=subscription_id,
        )
    )

    return ScanTriggerAcceptedResponse(
        scan_run_id=scan_run.id,
        subscription_id=scan_run.subscription_id,
        status=scan_run.status,
        message="Scan accepted and running in background",
    )


async def _run_async_scan(scan_run_id: UUID, subscription_id: UUID) -> None:
    """后台执行异步扫描。"""
    try:
        await execute_async_scan(scan_run_id)
    finally:
        _async_scan_locks.pop(subscription_id, None)


@router.get(
    "/scan-runs/{scan_run_id}",
    response_model=ScanRunResponse,
)
async def get_scan_run(
    scan_run_id: UUID,
    orchestrator: Annotated[ScanOrchestrator, Depends(_get_orchestrator)],
):
    """获取单次扫描运行详情。"""
    try:
        return await orchestrator.get_scan_run(scan_run_id)
    except ScanRunNotFoundError as exc:
        raise _to_http(exc) from exc
    except Exception as exc:
        raise _to_http(exc) from exc


@router.get(
    "/subscriptions/{subscription_id}/scan-runs",
    response_model=ScanRunListResponse,
)
async def list_scan_runs(
    subscription_id: UUID,
    orchestrator: Annotated[ScanOrchestrator, Depends(_get_orchestrator)],
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
):
    """分页查询订阅的扫描历史。"""
    try:
        return await orchestrator.list_scan_runs(
            subscription_id=subscription_id,
            page=page,
            page_size=page_size,
        )
    except Exception as exc:
        raise _to_http(exc) from exc
