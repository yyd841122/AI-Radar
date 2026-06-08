"""AI Hot Radar - Hotspot Pydantic Schema"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import VerificationStatus

# --- 来源证据 Schema ---


class HotspotSourceEvidence(BaseModel):
    """热点来源证据"""

    hotspot_source_id: UUID
    raw_content_id: UUID
    source_id: UUID | None = None
    source_code: str | None = None
    source_name: str | None = None
    source_type: str | None = None

    relationship_type: str | None = None
    is_primary: bool = False
    evidence_weight: float = 1.0

    title: str | None = None
    source_url: str | None = None
    author_name: str | None = None
    published_at: datetime | None = None
    language: str | None = None
    region: str | None = None

    engagement_metrics: dict | None = None
    is_official: bool = False

    model_config = {"from_attributes": True}


# --- 订阅匹配信息 Schema ---


class HotspotSubscriptionMatch(BaseModel):
    """热点订阅匹配信息"""

    subscription_id: UUID
    subscription_name: str | None = None
    relevance_score: float = 0.0
    priority_score: float = 0.0
    match_reasons: dict | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- 热点列表项 Schema ---


class HotspotListItem(BaseModel):
    """热点列表项"""

    id: UUID
    title: str | None = None
    original_title: str | None = None
    summary: str | None = None
    first_published_at: datetime | None = None
    first_discovered_at: datetime | None = None
    last_updated_at: datetime | None = None

    source_count: int = 0
    official_source_count: int = 0

    relevance_score: float = 0.0
    confidence_score: float = 0.0
    heat_score: float = 0.0
    freshness_score: float = 0.0
    priority_score: float = 0.0
    verification_status: VerificationStatus = VerificationStatus.NEEDS_VERIFICATION

    primary_source: str | None = None
    primary_url: str | None = None
    primary_source_type: str | None = None

    # 订阅匹配信息（仅在订阅列表或指定订阅时存在）
    match_relevance_score: float | None = None
    match_priority_score: float | None = None
    match_reasons: dict | None = None

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- 热点详情 Schema ---


class HotspotDetail(BaseModel):
    """热点详情"""

    id: UUID
    title: str | None = None
    original_title: str | None = None
    summary: str | None = None

    first_published_at: datetime | None = None
    first_discovered_at: datetime | None = None
    last_updated_at: datetime | None = None

    source_count: int = 0
    official_source_count: int = 0

    relevance_score: float = 0.0
    confidence_score: float = 0.0
    heat_score: float = 0.0
    freshness_score: float = 0.0
    priority_score: float = 0.0

    verification_status: VerificationStatus = VerificationStatus.NEEDS_VERIFICATION
    score_reasons: dict | None = None

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class HotspotDetailWithSources(HotspotDetail):
    """热点详情（含来源和订阅匹配）"""

    sources: list[HotspotSourceEvidence] = []
    subscription_matches: list[HotspotSubscriptionMatch] = []


# --- 分页响应 Schema ---


class PaginationMeta(BaseModel):
    """分页元信息"""

    page: int
    page_size: int
    total: int
    total_pages: int


class HotspotListResponse(BaseModel):
    """热点列表响应"""

    items: list[HotspotListItem]
    page: int
    page_size: int
    total: int
    total_pages: int
