"""AI Hot Radar - Report API Schema"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import ReportType


class ReportBase(BaseModel):
    """报告基础 Schema"""

    subscription_id: uuid.UUID
    report_type: ReportType
    window_start: datetime | None = None
    window_end: datetime | None = None
    summary_language: str = "original"
    title: str | None = None
    content: str | None = None
    item_count: int = 0
    generated_at: datetime


class ReportCreate(BaseModel):
    """创建报告请求"""

    subscription_id: uuid.UUID | None = None  # None 表示全局报告
    report_type: ReportType = ReportType.DAILY
    window_start: datetime | None = None
    window_end: datetime | None = None
    summary_language: str = "original"
    title: str | None = None


class ReportResponse(ReportBase):
    """报告响应"""

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    markdown: str | None = None  # 动态生成的 Markdown 内容

    class Config:
        from_attributes = True


class ReportListResponse(BaseModel):
    """报告列表响应"""

    items: list[ReportResponse]
    total: int
    limit: int
    offset: int


class ReportGenerateRequest(BaseModel):
    """生成报告请求"""

    subscription_id: uuid.UUID | None = Field(
        default=None,
        description="订阅 ID，为 None 时生成全局报告",
    )
    report_type: ReportType = Field(
        default=ReportType.DAILY,
        description="报告类型",
    )
    window_start: datetime | None = Field(
        default=None,
        description="时间窗口开始，默认为 24 小时前",
    )
    window_end: datetime | None = Field(
        default=None,
        description="时间窗口结束，默认为当前时间",
    )
    summary_language: str = Field(
        default="original",
        description="摘要语言",
    )
