"""AI Hot Radar - Scan Run Pydantic Schema"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import ScanStatus


class ScanSourceRunBrief(BaseModel):
    """单数据源扫描结果摘要"""

    source_id: UUID
    source_code: str
    source_name: str
    status: str
    items_fetched: int = 0
    items_inserted: int = 0
    error_code: str | None = None


class ScanRunResponse(BaseModel):
    """单次扫描运行详情"""

    id: UUID
    subscription_id: UUID
    status: ScanStatus
    trigger_type: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    source_count: int = 0
    success_source_count: int = 0
    failed_source_count: int = 0
    fetched_count: int = 0
    inserted_count: int = 0
    duplicate_count: int = 0
    source_runs: list[ScanSourceRunBrief] = []
    events_scored: int = 0
    event_score_failed: int = 0
    matches_scored: int = 0

    model_config = {"from_attributes": True}


class ScanRunListResponse(BaseModel):
    """扫描运行历史列表"""

    items: list[ScanRunResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ScanTriggerResponse(BaseModel):
    """手动触发扫描响应"""

    scan_run_id: UUID
    subscription_id: UUID
    status: ScanStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    source_count: int = 0
    success_source_count: int = 0
    failed_source_count: int = 0
    fetched_count: int = 0
    inserted_count: int = 0
    duplicate_count: int = 0
    source_runs: list[ScanSourceRunBrief] = []
    events_created: int = 0
    events_merged: int = 0
    event_merge_failed: int = 0
    sources_linked: int = 0
    subscription_matches_created: int = 0
    events_scored: int = 0
    event_score_failed: int = 0
    matches_scored: int = 0


class ScanTriggerAcceptedResponse(BaseModel):
    """异步触发扫描响应（仅返回任务 ID 和接受状态）"""

    scan_run_id: UUID
    subscription_id: UUID
    status: ScanStatus = ScanStatus.PENDING
    message: str = "Scan accepted and running in background"
