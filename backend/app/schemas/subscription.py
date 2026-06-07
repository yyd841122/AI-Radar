"""AI Hot Radar - Subscription Pydantic Schema"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import MonitoringMode, SortMode

# --- 受控常量 ---

VALID_SCAN_FREQUENCIES = {"30m", "1h", "3h", "6h", "24h"}
MAX_KEYWORD_COUNT = 50
MAX_KEYWORD_LENGTH = 200
MAX_LANGUAGES = 20
MAX_REGIONS = 20
MAX_DELIVERY_TIMES = 10
VALID_DELIVERY_TYPES = {"daily", "digest", "immediate", "scheduled", "hybrid"}

# --- 辅助函数 ---


def _normalize_str_list(items: list[str] | None) -> list[str] | None:
    """去除空项、首尾空格、去重，保持顺序"""
    if items is None:
        return None
    cleaned = [item.strip() for item in items if item and item.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for item in cleaned:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result if result else None


def _validate_delivery_schedule(value: dict | None) -> dict | None:
    """校验 delivery_schedule 结构"""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("delivery_schedule must be a JSON object")

    ds_type = value.get("type")
    if not ds_type or not isinstance(ds_type, str):
        raise ValueError("delivery_schedule.type is required and must be a string")
    if ds_type not in VALID_DELIVERY_TYPES:
        raise ValueError(f"delivery_schedule.type must be one of {sorted(VALID_DELIVERY_TYPES)}")

    times = value.get("times")
    if times is not None:
        if not isinstance(times, list):
            raise ValueError("delivery_schedule.times must be an array")
        if len(times) > MAX_DELIVERY_TIMES:
            raise ValueError(f"delivery_schedule.times allows at most {MAX_DELIVERY_TIMES} entries")
        import re

        time_pattern = re.compile(r"^\d{2}:\d{2}$")
        deduped: list[str] = []
        seen_t: set[str] = set()
        for t in times:
            if not isinstance(t, str) or not time_pattern.match(t):
                raise ValueError(f"Invalid time format '{t}', expected HH:MM")
            hour, minute = int(t[:2]), int(t[3:])
            if hour > 23 or minute > 59:
                raise ValueError(f"Invalid time '{t}', hour 0-23, minute 0-59")
            if t not in seen_t:
                seen_t.add(t)
                deduped.append(t)
        value = {**value, "times": deduped}

    tz = value.get("timezone")
    if tz is not None:
        if not isinstance(tz, str) or not tz.strip():
            raise ValueError("delivery_schedule.timezone must be a non-empty string")

    return value


# --- Schema ---


class SubscriptionCreate(BaseModel):
    """创建订阅请求"""

    name: str = Field(..., min_length=1, max_length=120, description="订阅名称")
    topic: str = Field(..., min_length=1, max_length=500, description="监控主题")
    description: str | None = Field(None, max_length=2000, description="描述")
    monitoring_mode: MonitoringMode = Field(MonitoringMode.EXACT_MONITORING)
    enabled: bool = Field(True)
    content_languages: list[str] | None = Field(None, max_length=MAX_LANGUAGES)
    summary_language: str = Field("original", max_length=30)
    regions: list[str] | None = Field(None, max_length=MAX_REGIONS)
    include_keywords: list[str] | None = Field(None, max_length=MAX_KEYWORD_COUNT)
    exclude_keywords: list[str] | None = Field(None, max_length=MAX_KEYWORD_COUNT)
    scan_frequency: str = Field("3h", description="扫描频率")
    delivery_schedule: dict | None = Field(None, description="通知时间配置")
    minimum_relevance_score: float = Field(50.0, ge=0, le=100)
    minimum_confidence_score: float = Field(30.0, ge=0, le=100)
    minimum_heat_score: float = Field(0.0, ge=0, le=100)
    maximum_report_items: int = Field(20, ge=1, le=100)
    sort_mode: SortMode = Field(SortMode.PRIORITY)
    immediate_alert_enabled: bool = Field(False)

    @field_validator("name", "topic")
    @classmethod
    def strip_whitespace(cls, v: str) -> str:
        return v.strip()

    @field_validator("name", "topic")
    @classmethod
    def reject_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Field cannot be empty or whitespace only")
        return v

    @field_validator("description")
    @classmethod
    def strip_description(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v

    @field_validator("content_languages", "regions", "include_keywords", "exclude_keywords")
    @classmethod
    def normalize_list_fields(cls, v: list[str] | None) -> list[str] | None:
        return _normalize_str_list(v)

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def validate_keyword_items(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        for item in v:
            if len(item) > MAX_KEYWORD_LENGTH:
                raise ValueError(f"Keyword exceeds max length ({MAX_KEYWORD_LENGTH}): '{item[:20]}...'")
        return v

    @field_validator("scan_frequency")
    @classmethod
    def validate_scan_frequency(cls, v: str) -> str:
        if v not in VALID_SCAN_FREQUENCIES:
            raise ValueError(f"scan_frequency must be one of {sorted(VALID_SCAN_FREQUENCIES)}")
        return v

    @field_validator("delivery_schedule")
    @classmethod
    def validate_delivery(cls, v: dict | None) -> dict | None:
        return _validate_delivery_schedule(v)


class SubscriptionUpdate(BaseModel):
    """更新订阅请求（部分更新）"""

    name: str | None = Field(None, min_length=1, max_length=120)
    topic: str | None = Field(None, min_length=1, max_length=500)
    description: str | None = Field(None, max_length=2000)
    monitoring_mode: MonitoringMode | None = None
    enabled: bool | None = None
    content_languages: list[str] | None = Field(None, max_length=MAX_LANGUAGES)
    summary_language: str | None = Field(None, max_length=30)
    regions: list[str] | None = Field(None, max_length=MAX_REGIONS)
    include_keywords: list[str] | None = Field(None, max_length=MAX_KEYWORD_COUNT)
    exclude_keywords: list[str] | None = Field(None, max_length=MAX_KEYWORD_COUNT)
    scan_frequency: str | None = None
    delivery_schedule: dict | None = None
    minimum_relevance_score: float | None = Field(None, ge=0, le=100)
    minimum_confidence_score: float | None = Field(None, ge=0, le=100)
    minimum_heat_score: float | None = Field(None, ge=0, le=100)
    maximum_report_items: int | None = Field(None, ge=1, le=100)
    sort_mode: SortMode | None = None
    immediate_alert_enabled: bool | None = None

    @field_validator("name", "topic")
    @classmethod
    def strip_and_reject_blank(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("Field cannot be empty or whitespace only")
        return v

    @field_validator("description")
    @classmethod
    def strip_description(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v

    @field_validator("content_languages", "regions", "include_keywords", "exclude_keywords")
    @classmethod
    def normalize_list_fields(cls, v: list[str] | None) -> list[str] | None:
        return _normalize_str_list(v)

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def validate_keyword_items(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        for item in v:
            if len(item) > MAX_KEYWORD_LENGTH:
                raise ValueError(f"Keyword exceeds max length ({MAX_KEYWORD_LENGTH}): '{item[:20]}...'")
        return v

    @field_validator("scan_frequency")
    @classmethod
    def validate_scan_frequency(cls, v: str | None) -> str | None:
        if v is not None and v not in VALID_SCAN_FREQUENCIES:
            raise ValueError(f"scan_frequency must be one of {sorted(VALID_SCAN_FREQUENCIES)}")
        return v

    @field_validator("delivery_schedule")
    @classmethod
    def validate_delivery(cls, v: dict | None) -> dict | None:
        return _validate_delivery_schedule(v)

    @model_validator(mode="after")
    def check_has_updates(self) -> "SubscriptionUpdate":
        """确保至少有一个字段被设置"""
        if all(v is None for v in self.model_dump().values()):
            raise ValueError("At least one field must be provided for update")
        return self


class SubscriptionRead(BaseModel):
    """订阅响应"""

    id: UUID
    name: str
    topic: str
    description: str | None
    monitoring_mode: MonitoringMode
    enabled: bool
    content_languages: list[str] | None
    summary_language: str
    regions: list[str] | None
    include_keywords: list[str] | None
    exclude_keywords: list[str] | None
    scan_frequency: str
    delivery_schedule: dict | None
    minimum_relevance_score: float
    minimum_confidence_score: float
    minimum_heat_score: float
    maximum_report_items: int
    sort_mode: SortMode
    immediate_alert_enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PaginationMeta(BaseModel):
    """分页元信息"""

    page: int
    page_size: int
    total: int
    total_pages: int


class SubscriptionListResponse(BaseModel):
    """订阅列表响应"""

    items: list[SubscriptionRead]
    page: int
    page_size: int
    total: int
    total_pages: int
