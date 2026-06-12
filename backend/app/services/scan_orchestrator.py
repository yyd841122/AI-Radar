"""AI Hot Radar - Scan Orchestrator

统一手动扫描编排服务：前置检查、时间窗口计算、并发防护、构建 DataSource→SourceInfo、
执行扫描、汇总结果。
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.scan_exceptions import (
    ActiveSearchStrategyRequiredError,
    NoAvailableSourcesError,
    ScanInProgressError,
    ScanRunNotFoundError,
    SubscriptionDisabledError,
)
from app.models.data_source import DataSource
from app.models.enums import TriggerType
from app.models.scan_run import ScanRun
from app.models.search_strategy import SearchStrategy
from app.models.subscription import Subscription
from app.repositories.data_source import DataSourceRepository
from app.repositories.scan_run import ScanRunRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.source_cursor import SourceCursorRepository
from app.repositories.subscription import SubscriptionRepository
from app.schemas.scan_run import (
    ScanRunListResponse,
    ScanRunResponse,
    ScanSourceRunBrief,
    ScanTriggerResponse,
)
from app.services.scan_executor import ScanEventResult, ScanExecutor
from app.sources.registry import get_adapter, list_registered
from app.sources.types import SourceInfo

logger = logging.getLogger(__name__)

# 扫描锁：subscription_id -> bool
_scan_locks: dict[uuid.UUID, bool] = {}

# 手动时间窗口最大跨度
MAX_MANUAL_WINDOW_HOURS = 168  # 7 天

# 首次扫描默认回看窗口
DEFAULT_FIRST_SCAN_WINDOW_HOURS = 24


class ScanOrchestrator:
    """手动扫描编排器。"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.sub_repo = SubscriptionRepository(session)
        self.strategy_repo = SearchStrategyRepository(session)
        self.source_repo = DataSourceRepository(session)
        self.cursor_repo = SourceCursorRepository(session)
        self.scan_run_repo = ScanRunRepository(session)
        self.source_infos: list[SourceInfo] = []

    async def trigger_scan(
        self,
        subscription_id: uuid.UUID,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
    ) -> ScanTriggerResponse:
        """触发一次手动扫描。"""
        # 1. 前置检查
        sub = await self._check_subscription(subscription_id)
        strategy = await self._check_search_strategy(subscription_id)
        sources = await self._select_sources(subscription_id)

        # 2. 计算时间窗口
        effective_window_start, effective_window_end = await self._resolve_time_window(
            subscription_id,
            sub,
            sources,
            window_start,
            window_end,
        )

        # 3. 并发防护
        if _scan_locks.get(subscription_id):
            raise ScanInProgressError(str(subscription_id))
        _scan_locks[subscription_id] = True
        try:
            # 4. 执行扫描
            scan_run, scan_event_result = await ScanExecutor(self.session).execute(
                subscription_id=subscription_id,
                source_infos=self.source_infos,
                search_strategy=self._build_search_strategy(strategy),
                trigger_type=TriggerType.MANUAL,
                window_start=effective_window_start,
                window_end=effective_window_end,
            )
        finally:
            _scan_locks.pop(subscription_id, None)

        # 5. 汇总响应
        return await self._build_trigger_response(scan_run, sources, scan_event_result)

    async def get_scan_run(self, scan_run_id: uuid.UUID) -> ScanRunResponse:
        """查询单次 ScanRun。"""
        run = await self.scan_run_repo.get_by_id(scan_run_id)
        if run is None:
            raise ScanRunNotFoundError(str(scan_run_id))
        return await self._build_scan_run_response(run)

    async def list_scan_runs(
        self,
        subscription_id: uuid.UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> ScanRunListResponse:
        """分页查询 ScanRun 历史。"""
        items, total = await self.scan_run_repo.list_by_subscription(
            subscription_id,
            page=page,
            page_size=page_size,
        )
        total_pages = ScanRunRepository.calc_total_pages(total, page_size)
        run_responses: list[ScanRunResponse] = []
        for run in items:
            run_responses.append(await self._build_scan_run_response(run))
        return ScanRunListResponse(
            items=run_responses,
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    # --- 内部方法 ---

    async def _check_subscription(self, subscription_id: uuid.UUID) -> Subscription:
        """检查 Subscription 是否存在且已启用。"""
        sub = await self.sub_repo.get_by_id(subscription_id)
        if sub is None:
            from app.core.exceptions import SubscriptionNotFoundError

            raise SubscriptionNotFoundError(str(subscription_id))
        if not sub.enabled:
            raise SubscriptionDisabledError(str(subscription_id))
        return sub

    async def _check_search_strategy(self, subscription_id: uuid.UUID) -> SearchStrategy:
        """检查是否存在 active SearchStrategy。"""
        strategy = await self.strategy_repo.get_active_for_subscription(subscription_id)
        if strategy is None:
            raise ActiveSearchStrategyRequiredError(str(subscription_id))
        return strategy

    async def _select_sources(self, subscription_id: uuid.UUID) -> list[DataSource]:
        """选择已启用且注册了 Adapter 的数据源。

        支持精确匹配和带后缀匹配（如 rss_123 → rss）。
        """
        # 获取所有已注册的 adapter codes
        registered = list_registered()
        all_enabled = await self.source_repo.list_enabled()

        selected: list[DataSource] = []
        for ds in all_enabled:
            # 检查是否直接匹配或带后缀匹配（如 rss_123 匹配 rss）
            matching_code = None
            for reg_code in registered:
                if ds.code == reg_code or ds.code.startswith(f"{reg_code}_"):
                    matching_code = reg_code
                    break

            if matching_code:
                try:
                    adapter = get_adapter(matching_code)
                    # 尝试校验配置（非严格：仅确认 adapter 可实例化）
                    selected.append(ds)
                    self.source_infos.append(
                        SourceInfo(
                            id=ds.id,
                            code=matching_code,
                            name=ds.name,
                            source_type=ds.source_type.value,
                            configuration=ds.configuration,
                        )
                    )
                except Exception:
                    logger.warning("DataSource %s adapter init failed, skipping", ds.code)

        if not selected:
            raise NoAvailableSourcesError(str(subscription_id))

        return selected

    async def _resolve_time_window(
        self,
        subscription_id: uuid.UUID,
        sub: Subscription,
        sources: list[DataSource],
        manual_window_start: datetime | None,
        manual_window_end: datetime | None,
    ) -> tuple[datetime | None, datetime | None]:
        """计算有效时间窗口。

        规则：
        - 手动指定窗口：允许，但最大跨度 7 天
        - 未指定窗口：首次扫描用最近 24 小时，后续用 cursor.next_window_start
        """
        now = datetime.now(UTC)

        # 手动窗口覆盖
        if manual_window_start is not None or manual_window_end is not None:
            ws = manual_window_start
            we = manual_window_end or now
            if ws and ws > we:
                ws = we - timedelta(hours=1)
            if ws and (we - ws) > timedelta(hours=MAX_MANUAL_WINDOW_HOURS):
                ws = we - timedelta(hours=MAX_MANUAL_WINDOW_HOURS)
            return ws, we

        # 自动窗口：检查所有所选来源的游标
        has_cursor = False
        next_window_start: datetime | None = None
        for source in sources:
            cursor = await self.cursor_repo.get_cursor(source.id, subscription_id)
            if cursor and cursor.next_window_start:
                has_cursor = True
                if next_window_start is None or cursor.next_window_start < next_window_start:
                    next_window_start = cursor.next_window_start

        if has_cursor and next_window_start:
            return next_window_start, now

        # 首次扫描：最近 24 小时
        return now - timedelta(hours=DEFAULT_FIRST_SCAN_WINDOW_HOURS), now

    @staticmethod
    def _build_search_strategy(strategy: SearchStrategy) -> dict:
        """从 ORM SearchStrategy 构建 search_strategy dict。

        SearchStrategy 中的查询字段为 JSON dict 格式：{"queries": [...]}，
        需要转换为 flat list 传递给 SearchStrategyInfo。
        """

        def _extract_queries(val: dict | None) -> list[str]:
            if not val:
                return []
            if isinstance(val, dict):
                return val.get("queries") or val.get("queries", [])
            return []

        return {
            "exact_queries": _extract_queries(strategy.exact_queries),
            "broad_queries": _extract_queries(strategy.broad_queries),
            "english_queries": _extract_queries(strategy.english_queries),
            "chinese_queries": _extract_queries(strategy.chinese_queries),
            "other_language_queries": _extract_queries(strategy.other_language_queries),
            "negative_keywords": _extract_queries(strategy.negative_keywords),
        }

    async def _build_trigger_response(
        self,
        scan_run: ScanRun,
        sources: list[DataSource],
        scan_event_result: "ScanEventResult | None" = None,
    ) -> ScanTriggerResponse:
        """构建触发扫描响应。"""
        source_code_map = {s.id: s.code for s in sources}
        source_name_map = {s.id: s.name for s in sources}

        source_runs = scan_run.source_runs or []
        briefs: list[ScanSourceRunBrief] = []
        success_count = 0
        failed_count = 0
        total_fetched = 0
        total_inserted = 0

        for sr in source_runs:
            briefs.append(
                ScanSourceRunBrief(
                    source_id=sr.source_id,
                    source_code=source_code_map.get(sr.source_id, "unknown"),
                    source_name=source_name_map.get(sr.source_id, ""),
                    status=sr.status,
                    items_fetched=sr.items_fetched or 0,
                    items_inserted=sr.items_accepted or 0,
                    error_code=sr.error_code,
                )
            )
            if sr.status == "success":
                success_count += 1
            elif sr.status == "failed":
                failed_count += 1
            total_fetched += sr.items_fetched or 0
            total_inserted += sr.items_accepted or 0

        er = scan_event_result
        return ScanTriggerResponse(
            scan_run_id=scan_run.id,
            subscription_id=scan_run.subscription_id,
            status=scan_run.status,
            started_at=scan_run.started_at,
            finished_at=scan_run.finished_at,
            source_count=len(source_runs),
            success_source_count=success_count,
            failed_source_count=failed_count,
            fetched_count=total_fetched,
            inserted_count=total_inserted,
            duplicate_count=total_fetched - total_inserted,
            source_runs=briefs,
            events_created=er.events_created if er else 0,
            events_merged=er.events_merged if er else 0,
            event_merge_failed=er.event_merge_failed if er else 0,
            sources_linked=er.sources_linked if er else 0,
            subscription_matches_created=er.subscription_matches_created if er else 0,
            events_scored=er.events_scored if er else 0,
            event_score_failed=er.event_score_failed if er else 0,
            matches_scored=er.matches_scored if er else 0,
        )

    async def _build_scan_run_response(
        self,
        run: ScanRun,
    ) -> ScanRunResponse:
        """构建 ScanRun 查询响应。"""
        source_runs = run.source_runs or []
        briefs: list[ScanSourceRunBrief] = []
        success_count = 0
        failed_count = 0
        total_fetched = 0
        total_inserted = 0

        for sr in source_runs:
            briefs.append(
                ScanSourceRunBrief(
                    source_id=sr.source_id,
                    source_code="",
                    source_name="",
                    status=sr.status,
                    items_fetched=sr.items_fetched or 0,
                    items_inserted=sr.items_accepted or 0,
                    error_code=sr.error_code,
                )
            )
            if sr.status == "success":
                success_count += 1
            elif sr.status == "failed":
                failed_count += 1
            total_fetched += sr.items_fetched or 0
            total_inserted += sr.items_accepted or 0

        return ScanRunResponse(
            id=run.id,
            subscription_id=run.subscription_id,
            status=run.status,
            trigger_type=run.trigger_type.value if hasattr(run.trigger_type, "value") else str(run.trigger_type or ""),
            started_at=run.started_at,
            finished_at=run.finished_at,
            source_count=len(source_runs),
            success_source_count=success_count,
            failed_source_count=failed_count,
            fetched_count=total_fetched,
            inserted_count=total_inserted,
            duplicate_count=total_fetched - total_inserted,
            source_runs=briefs,
            events_scored=0,
            event_score_failed=0,
            matches_scored=0,
        )
