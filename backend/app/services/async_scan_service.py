"""AI Hot Radar - Async Scan Service

后台异步扫描服务：接收任务 ID 后在后台执行扫描，不阻塞 HTTP 请求。
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session_factory
from app.models.enums import ScanStatus, TriggerType
from app.models.scan_run import ScanRun
from app.repositories.data_source import DataSourceRepository
from app.repositories.scan_run import ScanRunRepository
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.source_cursor import SourceCursorRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.scan_executor import ScanEventResult, ScanExecutor
from app.sources.registry import get_adapter, list_registered
from app.sources.types import SourceInfo

logger = logging.getLogger(__name__)

# 异步扫描锁：subscription_id -> bool
_async_scan_locks: dict[uuid.UUID, bool] = {}

# 手动时间窗口最大跨度
MAX_MANUAL_WINDOW_HOURS = 168  # 7 天

# 首次扫描默认回看窗口
DEFAULT_FIRST_SCAN_WINDOW_HOURS = 24


async def execute_async_scan(scan_run_id: uuid.UUID) -> None:
    """执行异步扫描任务（模块级函数，可序列化）。

    这是 asyncio.create_task 的回调，必须是模块级函数。

    Args:
        scan_run_id: ScanRun ID
    """
    logger.info("Starting async scan for scan_run_id: %s", scan_run_id)

    # 创建新的数据库会话
    async_session_maker = get_session_factory()

    async with async_session_maker() as session:
        try:
            executor = AsyncScanExecutor(session)
            await executor.execute_scan(scan_run_id)
            logger.info("Async scan completed for scan_run_id: %s", scan_run_id)
        except Exception as e:
            logger.error(
                "Async scan failed for scan_run_id: %s, error: %s",
                scan_run_id,
                str(e),
                exc_info=True,
            )
            # 尝试标记为失败状态
            await _mark_scan_failed(session, scan_run_id, str(e))


async def _mark_scan_failed(session: AsyncSession, scan_run_id: uuid.UUID, error_message: str) -> None:
    """标记扫描为失败状态。"""
    try:
        from app.repositories.scan_run import ScanRunRepository

        repo = ScanRunRepository(session)
        run = await repo.get_by_id(scan_run_id)
        if run:
            run.status = ScanStatus.FAILED
            run.finished_at = datetime.now(UTC)
            run.error_message = error_message[:500] if error_message else "Unknown error"
            await session.commit()
    except Exception:
        logger.exception("Failed to mark scan as failed: %s", scan_run_id)


class AsyncScanExecutor:
    """异步扫描执行器。

    继承 ScanExecutor 的核心逻辑，但不阻塞 HTTP 请求。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.sub_repo = SubscriptionRepository(session)
        self.strategy_repo = SearchStrategyRepository(session)
        self.source_repo = DataSourceRepository(session)
        self.cursor_repo = SourceCursorRepository(session)
        self.scan_run_repo = ScanRunRepository(session)
        self.source_infos: list[SourceInfo] = []

    async def execute_scan(self, scan_run_id: uuid.UUID) -> None:
        """执行扫描。

        Args:
            scan_run_id: ScanRun ID
        """
        # 1. 获取 ScanRun
        scan_run = await self.scan_run_repo.get_by_id(scan_run_id)
        if scan_run is None:
            logger.error("ScanRun not found: %s", scan_run_id)
            return

        subscription_id = scan_run.subscription_id

        # 2. 检查并发锁
        if _async_scan_locks.get(subscription_id):
            logger.warning("Scan already in progress for subscription: %s", subscription_id)
            return
        _async_scan_locks[subscription_id] = True

        try:
            # 3. 前置检查
            sub = await self._check_subscription(subscription_id)
            strategy = await self._check_search_strategy(subscription_id)
            sources = await self._select_sources(subscription_id)

            # 4. 计算时间窗口
            effective_window_start, effective_window_end = await self._resolve_time_window(
                subscription_id,
                sub,
                sources,
                scan_run.window_start,
                scan_run.window_end,
            )

            # 5. 更新 ScanRun 状态为 running
            scan_run.status = ScanStatus.RUNNING
            await self.session.flush()

            # 6. 执行扫描
            scan_event_result = await self._execute_with_executor(
                subscription_id=subscription_id,
                source_infos=self.source_infos,
                search_strategy=self._build_search_strategy(strategy),
                window_start=effective_window_start,
                window_end=effective_window_end,
            )

            # 7. 汇总状态
            scan_run = await self.scan_run_repo.finalize_scan_run(scan_run_id)
            scan_run.events_created = scan_event_result.events_created
            await self.session.flush()

            # 8. 提交事务
            await self.session.commit()

            # 9. 发送通知
            if scan_event_result.affected_event_ids:
                await self._send_notifications(
                    subscription_id=subscription_id,
                    event_ids=scan_event_result.affected_event_ids,
                )

        except Exception as e:
            logger.exception(
                "Async scan execution failed for subscription: %s",
                subscription_id,
            )
            scan_run.status = ScanStatus.FAILED
            scan_run.finished_at = datetime.now(UTC)
            scan_run.error_message = str(e)[:500]
            await self.session.commit()
        finally:
            _async_scan_locks.pop(subscription_id, None)

    async def _check_subscription(self, subscription_id: uuid.UUID) -> Any:
        """检查订阅是否存在且已启用。"""
        from app.models.subscription import Subscription

        sub = await self.sub_repo.get_by_id(subscription_id)
        if sub is None:
            raise ValueError(f"Subscription not found: {subscription_id}")
        if not sub.enabled:
            raise ValueError(f"Subscription disabled: {subscription_id}")
        return sub

    async def _check_search_strategy(self, subscription_id: uuid.UUID) -> Any:
        """检查是否存在 active SearchStrategy。"""
        strategy = await self.strategy_repo.get_active_for_subscription(subscription_id)
        if strategy is None:
            raise ValueError(f"No active search strategy for subscription: {subscription_id}")
        return strategy

    async def _select_sources(self, subscription_id: uuid.UUID) -> list[Any]:
        """选择已启用且注册了 Adapter 的数据源。"""
        registered = set(list_registered())
        all_enabled = await self.source_repo.list_enabled()

        selected = []
        for ds in all_enabled:
            if ds.code in registered:
                try:
                    get_adapter(ds.code)
                    selected.append(ds)
                    self.source_infos.append(
                        SourceInfo(
                            id=ds.id,
                            code=ds.code,
                            name=ds.name,
                            source_type=ds.source_type.value,
                            configuration=ds.configuration,
                        )
                    )
                except Exception:
                    logger.warning("DataSource %s adapter init failed, skipping", ds.code)

        if not selected:
            raise ValueError(f"No available sources for subscription: {subscription_id}")

        return selected

    async def _resolve_time_window(
        self,
        subscription_id: uuid.UUID,
        sub: Any,
        sources: list[Any],
        manual_window_start: datetime | None,
        manual_window_end: datetime | None,
    ) -> tuple[datetime | None, datetime | None]:
        """计算有效时间窗口。"""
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

        # 自动窗口：检查游标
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

        # 首次扫描
        return now - timedelta(hours=DEFAULT_FIRST_SCAN_WINDOW_HOURS), now

    @staticmethod
    def _build_search_strategy(strategy: Any) -> dict:
        """构建 search_strategy dict。"""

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

    async def _execute_with_executor(
        self,
        subscription_id: uuid.UUID,
        source_infos: list[SourceInfo],
        search_strategy: dict,
        window_start: datetime | None,
        window_end: datetime | None,
    ) -> ScanEventResult:
        """使用 ScanExecutor 执行扫描。"""
        executor = ScanExecutor(self.session)
        _, scan_event_result = await executor.execute(
            subscription_id=subscription_id,
            source_infos=source_infos,
            search_strategy=search_strategy,
            trigger_type=TriggerType.MANUAL,
            window_start=window_start,
            window_end=window_end,
        )
        return scan_event_result

    async def _send_notifications(
        self,
        subscription_id: uuid.UUID,
        event_ids: list[uuid.UUID],
    ) -> None:
        """发送即时通知。"""
        try:
            from app.db.session import get_session_factory
            from app.services.notification_service import NotificationService

            async_session_maker = get_session_factory()

            async with async_session_maker() as notification_session:
                notification_service = NotificationService(notification_session)
                await notification_service.send_immediate_notifications(
                    subscription_id=subscription_id,
                    event_ids=event_ids,
                )
        except Exception as e:
            logger.exception(
                "Failed to send notifications for subscription %s: %s",
                subscription_id,
                str(e),
            )
