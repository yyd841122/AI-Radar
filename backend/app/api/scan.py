"""AI Hot Radar - Scan API Router

手动扫描触发、ScanRun 查询端点。
"""

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import SubscriptionNotFoundError
from app.core.scan_exceptions import (
    ActiveSearchStrategyRequiredError,
    NoAvailableSourcesError,
    ScanInProgressError,
    ScanRunNotFoundError,
    SubscriptionDisabledError,
)
from app.db.session import get_db
from app.schemas.scan_run import ScanRunListResponse, ScanRunResponse, ScanTriggerResponse
from app.services.scan_orchestrator import ScanOrchestrator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["scan"])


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


@router.post(
    "/subscriptions/{subscription_id}/scan",
    response_model=ScanTriggerResponse,
    status_code=status.HTTP_200_OK,
)
async def trigger_manual_scan(
    subscription_id: UUID,
    orchestrator: Annotated[ScanOrchestrator, Depends(_get_orchestrator)],
    window_start: datetime | None = Query(None, description="起始时间（UTC ISO8601，可选）"),
    window_end: datetime | None = Query(None, description="结束时间（UTC ISO8601，可选）"),
):
    """手动触发订阅扫描。同步执行，返回完整扫描结果。"""
    try:
        result = await orchestrator.trigger_scan(
            subscription_id=subscription_id,
            window_start=window_start,
            window_end=window_end,
        )
        return result
    except (
        SubscriptionNotFoundError,
        SubscriptionDisabledError,
        ActiveSearchStrategyRequiredError,
        NoAvailableSourcesError,
        ScanInProgressError,
    ) as exc:
        raise _to_http(exc) from exc
    except Exception as exc:
        raise _to_http(exc) from exc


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
