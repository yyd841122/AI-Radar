"""AI Hot Radar - ScanRun Repository

负责 ScanRun / ScanSourceRun 的创建和状态更新。
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ScanStatus, TriggerType
from app.models.scan_run import ScanRun, ScanSourceRun

logger = logging.getLogger(__name__)


class ScanRunRepository:
    """ScanRun 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_scan_run(
        self,
        subscription_id: uuid.UUID,
        trigger_type: TriggerType,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
    ) -> ScanRun:
        """创建 ScanRun 记录。"""
        run = ScanRun(
            subscription_id=subscription_id,
            status=ScanStatus.PENDING,
            trigger_type=trigger_type,
            window_start=window_start,
            window_end=window_end,
            started_at=datetime.now(UTC),
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def create_source_run(
        self,
        scan_run_id: uuid.UUID,
        source_id: uuid.UUID,
    ) -> ScanSourceRun:
        """创建 ScanSourceRun 记录。"""
        source_run = ScanSourceRun(
            scan_run_id=scan_run_id,
            source_id=source_id,
            status="running",
            started_at=datetime.now(UTC),
        )
        self.session.add(source_run)
        await self.session.flush()
        return source_run

    async def update_source_run_success(
        self,
        source_run_id: uuid.UUID,
        items_fetched: int,
        items_accepted: int,
        request_count: int,
    ) -> None:
        """更新 SourceRun 为成功状态。"""
        stmt = select(ScanSourceRun).where(ScanSourceRun.id == source_run_id)
        result = await self.session.execute(stmt)
        source_run = result.scalar_one()

        source_run.status = "success"
        source_run.finished_at = datetime.now(UTC)
        source_run.items_fetched = items_fetched
        source_run.items_accepted = items_accepted
        source_run.request_count = request_count

        await self.session.flush()

    async def update_source_run_failed(
        self,
        source_run_id: uuid.UUID,
        error_code: str,
        error_message: str,
        items_fetched: int = 0,
        request_count: int = 0,
    ) -> None:
        """更新 SourceRun 为失败状态。"""
        stmt = select(ScanSourceRun).where(ScanSourceRun.id == source_run_id)
        result = await self.session.execute(stmt)
        source_run = result.scalar_one()

        source_run.status = "failed"
        source_run.finished_at = datetime.now(UTC)
        source_run.items_fetched = items_fetched
        source_run.request_count = request_count
        source_run.error_code = error_code
        source_run.error_message = error_message[:500] if error_message else None

        await self.session.flush()

    async def get_by_id(self, scan_run_id: uuid.UUID) -> ScanRun | None:
        """按 ID 查询 ScanRun（连带加载 source_runs）。"""
        stmt = select(ScanRun).where(ScanRun.id == scan_run_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_subscription(
        self,
        subscription_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ScanRun], int]:
        """按订阅分页列出 ScanRun（按 started_at desc）。"""
        base_query = select(ScanRun).where(ScanRun.subscription_id == subscription_id)
        count_query = select(func.count()).select_from(ScanRun).where(ScanRun.subscription_id == subscription_id)

        total_result = await self.session.execute(count_query)
        total = total_result.scalar() or 0

        offset = (page - 1) * page_size
        result = await self.session.execute(
            base_query.order_by(ScanRun.started_at.desc()).offset(offset).limit(page_size)
        )
        items = list(result.scalars().all())

        return items, total

    @staticmethod
    def calc_total_pages(total: int, page_size: int) -> int:
        import math

        return math.ceil(total / page_size) if total > 0 else 0

    async def finalize_scan_run(
        self,
        scan_run_id: uuid.UUID,
    ) -> ScanRun:
        """根据所有 SourceRun 状态汇总 ScanRun 最终状态。"""
        stmt = select(ScanRun).where(ScanRun.id == scan_run_id)
        result = await self.session.execute(stmt)
        run = result.scalar_one()

        # 查询所有 source runs
        sr_stmt = select(ScanSourceRun).where(ScanSourceRun.scan_run_id == scan_run_id)
        sr_result = await self.session.execute(sr_stmt)
        source_runs = list(sr_result.scalars().all())

        total_fetched = sum(sr.items_fetched for sr in source_runs)
        total_accepted = sum(sr.items_accepted for sr in source_runs)

        statuses = {sr.status for sr in source_runs}

        if statuses == {"success"} or statuses == {"success", "skipped"}:
            run.status = ScanStatus.SUCCESS
        elif "success" in statuses and ("failed" in statuses):
            run.status = ScanStatus.PARTIAL_SUCCESS
        elif statuses == {"failed"}:
            run.status = ScanStatus.FAILED
        elif "failed" in statuses:
            run.status = ScanStatus.PARTIAL_SUCCESS
        else:
            run.status = ScanStatus.FAILED

        run.items_fetched = total_fetched
        run.items_accepted = total_accepted
        run.finished_at = datetime.now(UTC)

        await self.session.flush()
        return run
