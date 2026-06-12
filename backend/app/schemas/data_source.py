"""AI Hot Radar - DataSource Schemas

数据源 CRUD 操作的请求/响应模型。
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import SourceType


class DataSourceBase(BaseModel):
    """数据源基础字段"""

    name: str = Field(..., min_length=1, max_length=100, description="数据源显示名称")
    source_type: SourceType = Field(..., description="数据源类型")
    enabled: bool = Field(default=True, description="是否启用")
    trust_level: int = Field(default=50, ge=0, le=100, description="信任级别 (0-100)")


class DataSourceConfiguration(BaseModel):
    """数据源配置（各类型不同）"""

    # RSS 配置
    feed_urls: list[str] | None = Field(default=None, description="RSS Feed URL 列表")
    official: bool | None = Field(default=False, description="是否为官方来源")
    request_timeout_seconds: int | None = Field(default=None, ge=1, le=60, description="请求超时秒数")
    max_items_per_feed: int | None = Field(default=None, ge=1, le=500, description="每个 Feed 最大条目数")

    # HackerNews 配置
    base_url: str | None = Field(default=None, description="HN API 基础 URL")
    tags: list[str] | None = Field(default=None, description="HN tags 列表")
    minimum_points: int | None = Field(default=None, ge=0, description="最小分数")
    minimum_comments: int | None = Field(default=None, ge=0, description="最小评论数")


class DataSourceCreate(DataSourceBase):
    """创建数据源请求"""

    code: str = Field(..., min_length=1, max_length=50, pattern=r"^[a-z0-9_]+$", description="唯一标识符 (小写字母、数字、下划线)")
    requires_api_key: bool = Field(default=False, description="是否需要 API Key")
    configuration: dict[str, Any] | None = Field(default=None, description="数据源配置")


class DataSourceUpdate(BaseModel):
    """更新数据源请求"""

    name: str | None = Field(default=None, min_length=1, max_length=100, description="数据源显示名称")
    enabled: bool | None = Field(default=None, description="是否启用")
    trust_level: int | None = Field(default=None, ge=0, le=100, description="信任级别 (0-100)")
    configuration: dict[str, Any] | None = Field(default=None, description="数据源配置")


class DataSourceResponse(BaseModel):
    """数据源响应（敏感字段脱敏）"""

    id: str
    code: str
    name: str
    source_type: SourceType
    enabled: bool
    trust_level: int
    requires_api_key: bool
    configuration: dict[str, Any] | None = None
    health_status: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DataSourceListItem(BaseModel):
    """数据源列表项响应（不含 created_at/updated_at）"""

    id: str
    code: str
    name: str
    source_type: SourceType
    enabled: bool
    trust_level: int
    requires_api_key: bool
    has_api_key_configured: bool = Field(description="API Key 是否已配置（不显示具体值）")
    configuration_summary: str = Field(description="配置摘要（不包含敏感信息）")
    health_status: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None

    model_config = {"from_attributes": True}


class DataSourceListResponse(BaseModel):
    """数据源列表响应"""

    items: list[DataSourceListItem]
    total: int


class DataSourceMaskedResponse(BaseModel):
    """脱敏后的数据源响应（用于列表展示）"""

    id: str
    code: str
    name: str
    source_type: SourceType
    enabled: bool
    trust_level: int
    requires_api_key: bool
    has_api_key_configured: bool = Field(description="API Key 是否已配置（不显示具体值）")
    configuration_summary: str = Field(description="配置摘要（不包含敏感信息）")
    health_status: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None

    model_config = {"from_attributes": True}