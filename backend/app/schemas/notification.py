"""AI Hot Radar - Notification API Schemas

通知相关的请求和响应模型。
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class NotificationDeliveryBrief(BaseModel):
    """通知投递简要信息。"""

    id: uuid.UUID
    subscription_id: uuid.UUID
    hotspot_event_id: uuid.UUID | None = None
    channel: str
    status: str
    attempt_count: int
    sent_at: datetime | None = None
    failed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationDeliveryResponse(BaseModel):
    """通知投递详细信息。"""

    id: uuid.UUID
    subscription_id: uuid.UUID
    hotspot_event_id: uuid.UUID | None = None
    notification_rule_id: uuid.UUID
    channel: str
    status: str
    attempt_count: int
    scheduled_at: datetime | None = None
    sent_at: datetime | None = None
    failed_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
    provider_message_id: str | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class NotificationListResponse(BaseModel):
    """通知列表响应。"""

    items: list[NotificationDeliveryBrief]
    total: int
    page: int = 1
    page_size: int = 20
    total_pages: int = 1


class NotificationStatsResponse(BaseModel):
    """通知统计响应。"""

    total_events: int = Field(description="总事件数")
    eligible_events: int = Field(description="符合条件的事件数")
    notifications_sent: int = Field(description="成功发送的通知数")
    notifications_failed: int = Field(description="失败的通知数")
    notifications_skipped: int = Field(description="跳过的通知数")
