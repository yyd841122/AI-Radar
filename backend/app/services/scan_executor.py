"""AI Hot Radar - Scan Executor

统一扫描执行器：协调 Adapter fetch → RawContent 入库 → SourceCursor 更新 → ScanRun 状态记录。
"""

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ScanStatus, TriggerType
from app.models.scan_run import ScanRun
from app.repositories.raw_content import RawContentRepository
from app.repositories.scan_run import ScanRunRepository
from app.repositories.source_cursor import SourceCursorRepository
from app.sources.registry import get_adapter
from app.sources.types import CursorInfo, FetchRequest, FetchResult, SourceInfo

logger = logging.getLogger(__name__)


class FetchPersistResult:
    """_fetch_and_persist 的返回结果，包含 FetchResult 和入库统计。"""

    def __init__(
        self,
        fetch_result: FetchResult,
        inserted_count: int = 0,
        duplicated_count: int = 0,
    ):
        self.fetch_result = fetch_result
        self.fetched_count = fetch_result.fetched_count
        self.request_count = fetch_result.request_count
        self.next_cursor = fetch_result.next_cursor
        self.inserted_count = inserted_count
        self.duplicated_count = duplicated_count


class ScanExecutor:
    """统一扫描执行器。

    协调多个数据源 Adapter 的 fetch → 入库 → 游标更新 → 状态记录。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.raw_content_repo = RawContentRepository(session)
        self.cursor_repo = SourceCursorRepository(session)
        self.scan_run_repo = ScanRunRepository(session)

    async def execute(
        self,
        subscription_id: uuid.UUID,
        source_infos: list[SourceInfo],
        search_strategy: Any,
        trigger_type: TriggerType = TriggerType.MANUAL,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
    ) -> ScanRun:
        """执行一次完整扫描。

        Args:
            subscription_id: 订阅 ID。
            source_infos: 要扫描的数据源列表。
            search_strategy: SearchStrategyInfo 或兼容字典。
            trigger_type: 触发类型。
            window_start: 时间窗口起点。
            window_end: 时间窗口终点。

        Returns:
            更新后的 ScanRun（含最终状态）。
        """
        # 1. 创建 ScanRun
        scan_run = await self.scan_run_repo.create_scan_run(
            subscription_id=subscription_id,
            trigger_type=trigger_type,
            window_start=window_start,
            window_end=window_end,
        )

        # 更新状态为 running
        scan_run.status = ScanStatus.RUNNING
        await self.session.flush()

        # 2. 逐源执行
        for source_info in source_infos:
            source_run = await self.scan_run_repo.create_source_run(
                scan_run_id=scan_run.id,
                source_id=source_info.id,
            )

            try:
                fp_result = await self._fetch_and_persist(
                    subscription_id=subscription_id,
                    source_info=source_info,
                    search_strategy=search_strategy,
                    window_start=window_start,
                    window_end=window_end,
                )

                await self.scan_run_repo.update_source_run_success(
                    source_run_id=source_run.id,
                    items_fetched=fp_result.fetched_count,
                    items_accepted=fp_result.inserted_count,
                    request_count=fp_result.request_count,
                )

                # 推进游标（仅成功时）
                if fp_result.next_cursor:
                    await self._update_cursor(
                        subscription_id=subscription_id,
                        source_info=source_info,
                        next_cursor=fp_result.next_cursor,
                    )

            except Exception as e:
                error_code = getattr(e, "code", "unknown")
                error_message = str(e)[:500]
                logger.warning(
                    "Source run %s for source %s failed: %s",
                    source_run.id,
                    source_info.code,
                    error_code,
                )
                await self.scan_run_repo.update_source_run_failed(
                    source_run_id=source_run.id,
                    error_code=error_code,
                    error_message=error_message,
                )

        # 3. 汇总 ScanRun 状态
        scan_run = await self.scan_run_repo.finalize_scan_run(scan_run.id)

        # 4. Commit
        await self.session.commit()

        return scan_run

    async def _fetch_and_persist(
        self,
        subscription_id: uuid.UUID,
        source_info: SourceInfo,
        search_strategy: Any,
        window_start: datetime | None,
        window_end: datetime | None,
    ) -> FetchPersistResult:
        """执行单个数据源的 fetch 并入库。"""
        adapter = get_adapter(source_info.code)

        # 构建游标
        cursor = None
        cursor_record = await self.cursor_repo.get_cursor(
            source_id=source_info.id,
            subscription_id=subscription_id,
        )
        if cursor_record:
            cursor = CursorInfo(
                cursor_value=cursor_record.cursor_value,
                last_item_timestamp=cursor_record.last_item_timestamp,
                last_external_id=cursor_record.last_external_id,
            )

        # 构建 FetchRequest
        if isinstance(search_strategy, dict):
            from app.sources.types import SearchStrategyInfo

            search_strategy = SearchStrategyInfo(**search_strategy)

        request = FetchRequest(
            subscription_id=subscription_id,
            search_strategy=search_strategy,
            source=source_info,
            cursor=cursor,
            window_start=window_start,
            window_end=window_end,
        )

        # Fetch
        result = await adapter.fetch(request)

        inserted = 0
        duplicated = 0

        # 入库
        if result.items:
            inserted, duplicated = await self.raw_content_repo.bulk_insert(
                items=result.items,
                source_id=source_info.id,
            )
            logger.info(
                "Source %s: fetched=%d, inserted=%d, duplicated=%d",
                source_info.code,
                len(result.items),
                inserted,
                duplicated,
            )

        return FetchPersistResult(
            fetch_result=result,
            inserted_count=inserted,
            duplicated_count=duplicated,
        )

    async def _update_cursor(
        self,
        subscription_id: uuid.UUID,
        source_info: SourceInfo,
        next_cursor: str | None,
    ) -> None:
        """从 FetchResult 解析并更新游标。"""
        if not next_cursor:
            return

        # 解析 cursor 格式："{timestamp}|{external_id}"
        parts = next_cursor.split("|", 1)
        timestamp_str = parts[0] if len(parts) > 0 else ""
        external_id = parts[1] if len(parts) > 1 else ""

        last_timestamp = None
        if timestamp_str:
            try:
                last_timestamp = datetime.fromisoformat(timestamp_str)
            except (ValueError, TypeError):
                pass

        await self.cursor_repo.update_cursor(
            source_id=source_info.id,
            subscription_id=subscription_id,
            cursor_value=next_cursor,
            last_item_timestamp=last_timestamp,
            last_external_id=external_id,
        )
