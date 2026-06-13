"""AI Hot Radar - Notification API Routes

通知相关的 API 端点。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.db.session import get_db
from app.models.enums import NotificationChannel, NotificationDeliveryStatus
from app.repositories.notification import NotificationRepository
from app.schemas.notification import (
    NotificationDeliveryBrief,
    NotificationDeliveryResponse,
    NotificationListResponse,
)

router = APIRouter(
    prefix="/api/notifications",
    tags=["notifications"],
    dependencies=[Depends(require_admin)],
)


@router.get("", response_model=NotificationListResponse)
async def list_notifications(
    subscription_id: uuid.UUID | None = Query(None, description="按订阅 ID 过滤"),
    status_filter: str | None = Query(None, alias="status", description="按状态过滤"),
    channel: str | None = Query(None, description="按渠道过滤"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    session: AsyncSession = Depends(get_db),
) -> NotificationListResponse:
    """列出通知投递记录。

    支持按订阅、状态、渠道过滤。
    """
    repo = NotificationRepository(session)

    # 解析状态过滤
    status_enum = None
    if status_filter:
        try:
            status_enum = NotificationDeliveryStatus(status_filter)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status: {status_filter}",
            )

    # 解析渠道过滤
    channel_enum = None
    if channel:
        try:
            channel_enum = NotificationChannel(channel)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid channel: {channel}",
            )

    offset = (page - 1) * page_size
    deliveries, total = await repo.list_all(
        status=status_enum,
        subscription_id=subscription_id,
        channel=channel_enum,
        limit=page_size,
        offset=offset,
    )

    # 计算总页数
    total_pages = (total + page_size - 1) // page_size

    items = [NotificationDeliveryBrief.model_validate(d) for d in deliveries]

    return NotificationListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{notification_id}", response_model=NotificationDeliveryResponse)
async def get_notification(
    notification_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> NotificationDeliveryResponse:
    """获取单个通知投递详情。"""
    repo = NotificationRepository(session)
    delivery = await repo.get_by_id(notification_id)

    if not delivery:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Notification {notification_id} not found",
        )

    return NotificationDeliveryResponse.model_validate(delivery)
