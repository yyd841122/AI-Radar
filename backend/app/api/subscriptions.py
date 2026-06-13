"""AI Hot Radar - Subscription API Router

7 个端点：CRUD + enable + disable
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.core.exceptions import DatabaseConflictError, DatabaseError, SubscriptionNotFoundError
from app.db.session import get_db
from app.models.enums import MonitoringMode
from app.schemas.subscription import (
    SubscriptionCreate,
    SubscriptionListResponse,
    SubscriptionRead,
    SubscriptionUpdate,
)
from app.services.scheduler_service import get_scheduler_service
from app.services.subscription import SubscriptionService

router = APIRouter(
    prefix="/api/subscriptions",
    tags=["subscriptions"],
    dependencies=[Depends(require_admin)],
)


def _get_service(session: Annotated[AsyncSession, Depends(get_db)]) -> SubscriptionService:
    return SubscriptionService(session)


# --- 异常映射 ---


def _map_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, SubscriptionNotFoundError):
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, DatabaseConflictError):
        return HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, DatabaseError):
        return HTTPException(status_code=500, detail={"code": exc.code, "message": exc.message})
    return HTTPException(status_code=500, detail={"code": "internal_error", "message": "Internal server error"})


# --- 端点 ---


@router.post("", response_model=SubscriptionRead, status_code=201)
async def create_subscription(
    body: SubscriptionCreate,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """创建订阅"""
    try:
        sub = await service.create(body)
        await service.session.commit()

        # 如果启用订阅，添加调度任务
        if sub.enabled:
            scheduler = get_scheduler_service()
            await scheduler.add_or_update_subscription_job(sub.id, sub.scan_frequency)

        return sub
    except (DatabaseConflictError, DatabaseError) as exc:
        raise _map_exception(exc) from exc


@router.get("", response_model=SubscriptionListResponse)
async def list_subscriptions(
    service: Annotated[SubscriptionService, Depends(_get_service)],
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    enabled: bool | None = Query(None, description="按启用状态筛选"),
    monitoring_mode: MonitoringMode | None = Query(None, description="按监控模式筛选"),
    search: str | None = Query(None, min_length=1, max_length=200, description="搜索 name 和 topic"),
    sort_by: str = Query("created_at", description="排序字段"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="排序方向"),
):
    """获取订阅列表（分页、筛选、排序）"""
    return await service.list_subscriptions(
        page=page,
        page_size=page_size,
        enabled=enabled,
        monitoring_mode=monitoring_mode,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/{subscription_id}", response_model=SubscriptionRead)
async def get_subscription(
    subscription_id: UUID,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """获取单条订阅"""
    try:
        return await service.get_by_id(subscription_id)
    except SubscriptionNotFoundError as exc:
        raise _map_exception(exc) from exc


@router.patch("/{subscription_id}", response_model=SubscriptionRead)
async def update_subscription(
    subscription_id: UUID,
    body: SubscriptionUpdate,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """部分更新订阅"""
    try:
        sub = await service.update(subscription_id, body)
        await service.session.commit()

        # 同步调度器任务
        scheduler = get_scheduler_service()
        # 如果 scan_frequency 变化或 enabled 变化，需要更新任务
        update_data = service._prepare_update_data(body)
        needs_schedule_update = "scan_frequency" in update_data or "enabled" in update_data

        if needs_schedule_update:
            if sub.enabled:
                await scheduler.add_or_update_subscription_job(sub.id, sub.scan_frequency)
            else:
                scheduler.remove_subscription_job(sub.id)

        return sub
    except (SubscriptionNotFoundError, DatabaseConflictError, DatabaseError) as exc:
        raise _map_exception(exc) from exc


@router.post("/{subscription_id}/enable", response_model=SubscriptionRead)
async def enable_subscription(
    subscription_id: UUID,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """启用订阅（幂等）"""
    try:
        sub = await service.enable(subscription_id)
        await service.session.commit()

        # 添加调度任务
        scheduler = get_scheduler_service()
        await scheduler.add_or_update_subscription_job(sub.id, sub.scan_frequency)

        return sub
    except SubscriptionNotFoundError as exc:
        raise _map_exception(exc) from exc


@router.post("/{subscription_id}/disable", response_model=SubscriptionRead)
async def disable_subscription(
    subscription_id: UUID,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """停用订阅（幂等）"""
    try:
        sub = await service.disable(subscription_id)
        await service.session.commit()

        # 移除调度任务
        scheduler = get_scheduler_service()
        scheduler.remove_subscription_job(sub.id)

        return sub
    except SubscriptionNotFoundError as exc:
        raise _map_exception(exc) from exc


@router.delete("/{subscription_id}", status_code=204)
async def delete_subscription(
    subscription_id: UUID,
    service: Annotated[SubscriptionService, Depends(_get_service)],
):
    """删除订阅"""
    try:
        # 先移除调度任务
        scheduler = get_scheduler_service()
        scheduler.remove_subscription_job(subscription_id)

        # 再删除订阅
        await service.delete(subscription_id)
        await service.session.commit()
        return Response(status_code=204)
    except SubscriptionNotFoundError as exc:
        raise _map_exception(exc) from exc
