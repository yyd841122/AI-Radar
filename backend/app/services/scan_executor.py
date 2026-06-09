"""AI Hot Radar - Scan Executor

统一扫描执行器：协调 Adapter fetch → RawContent 入库 → EventMerger → SourceCursor 更新 → ScanRun 状态记录 → 通知发送。
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ScanStatus, TriggerType
from app.models.raw_content import RawContent
from app.models.scan_run import ScanRun
from app.repositories.raw_content import RawContentRepository
from app.repositories.scan_run import ScanRunRepository
from app.repositories.source_cursor import SourceCursorRepository
from app.services.event_merger import EventMerger
from app.services.hotspot_scorer import HotspotScorer
from app.services.notification_service import NotificationService
from app.sources.registry import get_adapter
from app.sources.types import CursorInfo, FetchRequest, FetchResult, SourceInfo

logger = logging.getLogger(__name__)


@dataclass
class EventProcessingResult:
    """单个来源的事件处理结果。"""

    events_created: int = 0
    events_merged: int = 0
    event_merge_failed: int = 0
    sources_linked: int = 0
    subscription_matches_created: int = 0
    events_scored: int = 0
    event_score_failed: int = 0
    matches_scored: int = 0


@dataclass
class ScanEventResult:
    """整次扫描的事件处理汇总。"""

    events_created: int = 0
    events_merged: int = 0
    event_merge_failed: int = 0
    sources_linked: int = 0
    subscription_matches_created: int = 0
    events_scored: int = 0
    event_score_failed: int = 0
    matches_scored: int = 0
    # 通知统计
    notifications_sent: int = 0
    notifications_failed: int = 0
    notifications_skipped: int = 0
    affected_event_ids: list[uuid.UUID] = field(default_factory=list)

    def add(self, other: EventProcessingResult) -> None:
        self.events_created += other.events_created
        self.events_merged += other.events_merged
        self.event_merge_failed += other.event_merge_failed
        self.sources_linked += other.sources_linked
        self.subscription_matches_created += other.subscription_matches_created
        self.events_scored += other.events_scored
        self.event_score_failed += other.event_score_failed
        self.matches_scored += getattr(other, 'matches_scored', 0)

    def add_notification_stats(self, stats: dict[str, Any]) -> None:
        """添加通知统计。"""
        self.notifications_sent += stats.get("notifications_sent", 0)
        self.notifications_failed += stats.get("notifications_failed", 0)
        self.notifications_skipped += stats.get("notifications_skipped", 0)


class FetchPersistResult:
    """_fetch_and_persist 的返回结果，包含 FetchResult 和入库统计。"""

    def __init__(
        self,
        fetch_result: FetchResult,
        inserted_count: int = 0,
        duplicated_count: int = 0,
        inserted_raw_ids: list[uuid.UUID] | None = None,
    ):
        self.fetch_result = fetch_result
        self.fetched_count = fetch_result.fetched_count
        self.request_count = fetch_result.request_count
        self.next_cursor = fetch_result.next_cursor
        self.inserted_count = inserted_count
        self.duplicated_count = duplicated_count
        self.inserted_raw_ids = inserted_raw_ids or []


class ScanExecutor:
    """统一扫描执行器。

    协调多个数据源 Adapter 的 fetch → 入库 → 事件合并 → 游标更新 → 状态记录。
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
    ) -> tuple[ScanRun, ScanEventResult]:
        """执行一次完整扫描。

        Args:
            subscription_id: 订阅 ID。
            source_infos: 要扫描的数据源列表。
            search_strategy: SearchStrategyInfo 或兼容字典。
            trigger_type: 触发类型。
            window_start: 时间窗口起点。
            window_end: 时间窗口终点。

        Returns:
            (更新后的 ScanRun, ScanEventResult)。
        """
        scan_event_result = ScanEventResult()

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

                # 对本次新增 RawContent 执行 EventMerger
                ep_result = EventProcessingResult()
                affected_ids = []
                if fp_result.inserted_count > 0 and fp_result.inserted_raw_ids:
                    ep_result, affected_ids = await self._merge_events(
                        subscription_id=subscription_id,
                        inserted_raw_ids=fp_result.inserted_raw_ids,
                    )
                    # 记录受影响的事件 ID（去重）
                    for eid in affected_ids:
                        if eid not in scan_event_result.affected_event_ids:
                            scan_event_result.affected_event_ids.append(eid)

                scan_event_result.add(ep_result)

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
                logger.exception(
                    "Source run %s for source %s failed: %s, error: %s",
                    source_run.id,
                    source_info.code,
                    error_code,
                    str(e),
                )
                await self.scan_run_repo.update_source_run_failed(
                    source_run_id=source_run.id,
                    error_code=error_code,
                    error_message=error_message,
                )

        # 3. 汇总 ScanRun 状态
        scan_run = await self.scan_run_repo.finalize_scan_run(scan_run.id)

        # 4. 记录事件统计到 ScanRun（利用已有 events_created 字段）
        scan_run.events_created = scan_event_result.events_created
        await self.session.flush()

        # 5. Commit（确保事务提交后再发送通知）
        await self.session.commit()

        # 6. 发送即时通知（独立于扫描事务）
        if scan_event_result.affected_event_ids:
            await self._send_notifications(
                subscription_id=subscription_id,
                event_ids=scan_event_result.affected_event_ids,
                scan_event_result=scan_event_result,
            )

        return scan_run, scan_event_result

    async def _fetch_and_persist(
        self,
        subscription_id: uuid.UUID,
        source_info: SourceInfo,
        search_strategy: Any,
        window_start: datetime | None,
        window_end: datetime | None,
    ) -> FetchPersistResult:
        """执行单个数据源的 fetch 并入库，返回新增 RawContent ID 列表。"""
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
        inserted_raw_ids: list[uuid.UUID] = []

        # 入库
        if result.items:
            inserted, duplicated, inserted_raw_ids = await self.raw_content_repo.bulk_insert(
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
            inserted_raw_ids=inserted_raw_ids,
        )

    async def _merge_events(
        self,
        subscription_id: uuid.UUID,
        inserted_raw_ids: list[uuid.UUID],
    ) -> tuple[EventProcessingResult, list[uuid.UUID]]:
        """对新增 RawContent 执行 EventMerger 和 HotspotScorer。

        Returns:
            (处理结果, 受影响的事件 ID 列表)
        """
        result = EventProcessingResult()
        affected_event_ids: list[uuid.UUID] = []

        if not inserted_raw_ids:
            return result, affected_event_ids

        try:
            # 查询 RawContent 对象
            stmt = select(RawContent).where(RawContent.id.in_(inserted_raw_ids))
            rows = await self.session.execute(stmt)
            raw_contents = list(rows.scalars().all())

            if not raw_contents:
                return result, affected_event_ids

            merger = EventMerger(self.session)
            batch = await merger.merge_batch(raw_contents, subscription_id)

            for mr in batch.results:
                if mr.is_new_event:
                    result.events_created += 1
                else:
                    result.events_merged += 1
                if mr.is_new_source:
                    result.sources_linked += 1
                if mr.is_new_match:
                    result.subscription_matches_created += 1

            # 合并失败数 = 总处理数 - 成功结果数
            result.event_merge_failed = batch.total_processed - len(batch.results)

            # 收集受影响的事件ID（去重）
            affected_event_ids = set()
            for mr in batch.results:
                if mr.event:
                    affected_event_ids.add(mr.event.id)

            # 转换为列表
            result_affected_ids = list(affected_event_ids)

            # 对受影响的事件进行评分
            if result_affected_ids:
                await self._score_events(
                    subscription_id=subscription_id,
                    event_ids=result_affected_ids,
                    result=result,
                )

        except Exception:
            logger.exception(
                "EventMerger failed for subscription %s",
                subscription_id,
            )
            result.event_merge_failed = len(inserted_raw_ids)

        return result, result_affected_ids

    async def _score_events(
        self,
        subscription_id: uuid.UUID,
        event_ids: list[uuid.UUID],
        result: EventProcessingResult,
    ) -> None:
        """对受影响的事件执行 HotspotScorer 评分。"""
        scorer = HotspotScorer(self.session)

        for event_id in event_ids:
            try:
                # 调用评分器
                await scorer.score_event(
                    event_id=event_id,
                    subscription_id=subscription_id,
                )

                # 记录评分成功
                result.events_scored += 1
                result.matches_scored += 1

            except Exception as e:
                # 单个评分失败不影响其他事件
                error_code = getattr(e, "code", "unknown")
                exception_type = type(e).__name__
                logger.warning(
                    "Scoring failed for event %s (subscription %s): %s - %s",
                    event_id,
                    subscription_id,
                    exception_type,
                    error_code,
                )
                result.event_score_failed += 1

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

    async def _send_notifications(
        self,
        subscription_id: uuid.UUID,
        event_ids: list[uuid.UUID],
        scan_event_result: ScanEventResult,
    ) -> None:
        """发送即时通知。

        通知失败不会影响扫描结果，只会记录日志。

        Args:
            subscription_id: 订阅 ID
            event_ids: 受影响的事件 ID 列表
            scan_event_result: 扫描结果（用于记录通知统计）
        """
        if not event_ids:
            return

        try:
            # 创建新的 session 用于通知（避免与扫描 session 冲突）
            from app.db.session import get_session_factory

            async_session_maker = get_session_factory()

            async with async_session_maker() as notification_session:
                notification_service = NotificationService(notification_session)
                stats = await notification_service.send_immediate_notifications(
                    subscription_id=subscription_id,
                    event_ids=event_ids,
                )
                # 更新统计
                scan_event_result.add_notification_stats(stats)

                logger.info(
                    "Notification stats for subscription %s: sent=%d, failed=%d, skipped=%d",
                    subscription_id,
                    stats.get("notifications_sent", 0),
                    stats.get("notifications_failed", 0),
                    stats.get("notifications_skipped", 0),
                )

        except Exception as e:
            logger.exception(
                "Failed to send notifications for subscription %s: %s",
                subscription_id,
                str(e),
            )
            # 不影响扫描结果
