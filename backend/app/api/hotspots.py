"""AI Hot Radar - Hotspot Query API Router

3 个端点：
- GET /api/hotspots - 全局热点列表
- GET /api/hotspots/{hotspot_id} - 热点详情
- GET /api/subscriptions/{subscription_id}/hotspots - 订阅的热点列表
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.core.exceptions import DatabaseError, NotFoundError, SubscriptionNotFoundError
from app.db.session import get_db
from app.models.enums import VerificationStatus
from app.schemas.hotspot import HotspotDetailWithSources, HotspotListResponse
from app.services.hotspot_query import HotspotQueryService

router = APIRouter(
    prefix="/api/hotspots",
    tags=["hotspots"],
    dependencies=[Depends(require_admin)],
)


def _get_service(session: Annotated[AsyncSession, Depends(get_db)]) -> HotspotQueryService:
    return HotspotQueryService(session)


# --- 异常映射 ---


def _map_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, (NotFoundError, SubscriptionNotFoundError)):
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, DatabaseError):
        return HTTPException(status_code=500, detail={"code": exc.code, "message": exc.message})
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail={"code": "invalid_parameter", "message": str(exc)})
    return HTTPException(status_code=500, detail={"code": "internal_error", "message": "Internal server error"})


# --- 全局热点列表 ---


@router.get("", response_model=HotspotListResponse)
async def list_hotspots(
    service: Annotated[HotspotQueryService, Depends(_get_service)],
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    subscription_id: UUID | None = Query(None, description="按订阅筛选"),
    verification_status: VerificationStatus | None = Query(None, description="按验证状态筛选"),
    search: str | None = Query(None, max_length=200, description="搜索标题"),
    min_relevance: float | None = Query(None, ge=0, le=100, description="最小相关性分数"),
    min_confidence: float | None = Query(None, ge=0, le=100, description="最小可信度分数"),
    min_heat: float | None = Query(None, ge=0, le=100, description="最小热度分数"),
    min_freshness: float | None = Query(None, ge=0, le=100, description="最小新鲜度分数"),
    min_priority: float | None = Query(None, ge=0, le=100, description="最小优先级分数"),
    min_source_count: int | None = Query(None, ge=0, description="最小来源数量"),
    official_only: bool = Query(False, description="只显示有官方来源的热点"),
    published_from: datetime | None = Query(None, description="发布时间起始"),
    published_to: datetime | None = Query(None, description="发布时间结束"),
    discovered_from: datetime | None = Query(None, description="发现时间起始"),
    discovered_to: datetime | None = Query(None, description="发现时间结束"),
    sort_by: str = Query("priority", description="排序字段"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="排序方向"),
):
    """获取热点列表（分页、筛选、排序）"""
    try:
        # 验证时间范围
        if published_from and published_to and published_from > published_to:
            raise ValueError("published_from must be before published_to")
        if discovered_from and discovered_to and discovered_from > discovered_to:
            raise ValueError("discovered_from must be before discovered_to")

        return await service.list_hotspots(
            page=page,
            page_size=page_size,
            subscription_id=subscription_id,
            verification_status=verification_status,
            search=search,
            min_relevance=min_relevance,
            min_confidence=min_confidence,
            min_heat=min_heat,
            min_freshness=min_freshness,
            min_priority=min_priority,
            min_source_count=min_source_count,
            official_only=official_only,
            published_from=published_from,
            published_to=published_to,
            discovered_from=discovered_from,
            discovered_to=discovered_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except (NotFoundError, DatabaseError, ValueError) as exc:
        raise _map_exception(exc) from exc


# --- 热点详情 ---


@router.get("/{hotspot_id}", response_model=HotspotDetailWithSources)
async def get_hotspot_detail(
    hotspot_id: UUID,
    service: Annotated[HotspotQueryService, Depends(_get_service)],
):
    """获取热点详情（含来源和订阅匹配）"""
    try:
        return await service.get_hotspot_detail(hotspot_id)
    except (NotFoundError, DatabaseError) as exc:
        raise _map_exception(exc) from exc


# --- 订阅的热点列表 ---


@router.get("/subscriptions/{subscription_id}/hotspots", response_model=HotspotListResponse)
async def list_subscription_hotspots(
    subscription_id: UUID,
    service: Annotated[HotspotQueryService, Depends(_get_service)],
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    verification_status: VerificationStatus | None = Query(None, description="按验证状态筛选"),
    search: str | None = Query(None, max_length=200, description="搜索标题"),
    min_relevance: float | None = Query(None, ge=0, le=100, description="最小相关性分数"),
    min_confidence: float | None = Query(None, ge=0, le=100, description="最小可信度分数"),
    min_heat: float | None = Query(None, ge=0, le=100, description="最小热度分数"),
    min_freshness: float | None = Query(None, ge=0, le=100, description="最小新鲜度分数"),
    min_priority: float | None = Query(None, ge=0, le=100, description="最小优先级分数"),
    min_source_count: int | None = Query(None, ge=0, description="最小来源数量"),
    official_only: bool = Query(False, description="只显示有官方来源的热点"),
    published_from: datetime | None = Query(None, description="发布时间起始"),
    published_to: datetime | None = Query(None, description="发布时间结束"),
    discovered_from: datetime | None = Query(None, description="发现时间起始"),
    discovered_to: datetime | None = Query(None, description="发现时间结束"),
    sort_by: str = Query("match_priority", description="排序字段"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="排序方向"),
):
    """获取特定订阅的热点列表（分页、筛选、排序）"""
    try:
        # 验证时间范围
        if published_from and published_to and published_from > published_to:
            raise ValueError("published_from must be before published_to")
        if discovered_from and discovered_to and discovered_from > discovered_to:
            raise ValueError("discovered_from must be before discovered_to")

        return await service.list_subscription_hotspots(
            subscription_id=subscription_id,
            page=page,
            page_size=page_size,
            verification_status=verification_status,
            search=search,
            min_relevance=min_relevance,
            min_confidence=min_confidence,
            min_heat=min_heat,
            min_freshness=min_freshness,
            min_priority=min_priority,
            min_source_count=min_source_count,
            official_only=official_only,
            published_from=published_from,
            published_to=published_to,
            discovered_from=discovered_from,
            discovered_to=discovered_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except (SubscriptionNotFoundError, DatabaseError, ValueError) as exc:
        raise _map_exception(exc) from exc
