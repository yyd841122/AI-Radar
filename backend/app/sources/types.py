"""AI Hot Radar - Source Adapter 数据类型

定义统一的 Source Adapter 输入输出类型，不依赖 ORM 模型或数据库。
"""

import json
import re
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

# --- 受控常量 ---
MAX_RAW_METADATA_BYTES = 65536  # 64 KB
MAX_ITEMS_PER_BATCH = 500


# --- 轻量信息类型（避免直接导入 ORM 模型）---


class SearchStrategyInfo(BaseModel):
    """SearchStrategy 的轻量视图，只含 Adapter 需要的查询字段。"""

    exact_queries: list[str] | None = None
    broad_queries: list[str] | None = None
    english_queries: list[str] | None = None
    chinese_queries: list[str] | None = None
    other_language_queries: list[str] | None = None
    negative_keywords: list[str] | None = None


class SourceInfo(BaseModel):
    """DataSource 的轻量视图，只含 Adapter 需要的配置字段。"""

    id: UUID
    code: str
    name: str
    source_type: str
    configuration: dict | None = None
    requires_api_key: bool = False


class CursorInfo(BaseModel):
    """SourceCursor 的轻量视图，只含增量抓取需要的字段。"""

    cursor_value: str | None = None
    last_item_timestamp: datetime | None = None
    last_external_id: str | None = None


# --- 请求/响应类型 ---


class FetchRequest(BaseModel):
    """Adapter.fetch() 的统一输入。"""

    subscription_id: UUID
    search_strategy: SearchStrategyInfo
    source: SourceInfo
    cursor: CursorInfo | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    max_items: int = Field(default=100, ge=1, le=1000)


class SourceItem(BaseModel):
    """标准化后的单条数据项，字段与 RawContent ORM 模型对齐。"""

    external_id: str
    source_name: str
    source_type: str
    source_url: str | None = None
    canonical_url: str | None = None
    author_name: str | None = None
    author_external_id: str | None = None
    title: str | None = None
    content: str | None = None
    original_language: str | None = None
    published_at: datetime | None = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    engagement_metrics: dict | None = None
    raw_metadata: dict | None = None
    is_official: bool = False

    @field_validator("external_id")
    @classmethod
    def validate_external_id(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("external_id must not be empty")
        return v

    @field_validator("source_url", "canonical_url")
    @classmethod
    def validate_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        if not re.match(r"^https?://", v):
            raise ValueError(f"URL must start with http:// or https://, got: {v[:50]}")
        return v

    @field_validator("engagement_metrics")
    @classmethod
    def validate_engagement_metrics(cls, v: dict | None) -> dict | None:
        if v is None:
            return None
        if not isinstance(v, dict):
            raise ValueError("engagement_metrics must be a dict")
        return v

    @field_validator("raw_metadata")
    @classmethod
    def validate_raw_metadata_size(cls, v: dict | None) -> dict | None:
        if v is None:
            return None
        serialized = json.dumps(v, default=str)
        if len(serialized) > MAX_RAW_METADATA_BYTES:
            raise ValueError(f"raw_metadata exceeds maximum size ({len(serialized)} > {MAX_RAW_METADATA_BYTES} bytes)")
        return v


class FetchResult(BaseModel):
    """Adapter.fetch() 的统一输出。"""

    items: list[SourceItem]
    next_cursor: str | None = None
    request_count: int = Field(default=0, ge=0)
    fetched_count: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)
