"""AI Hot Radar - SearchStrategy Repository

负责 SearchStrategy 的数据库查询、版本管理、active 策略切换。
"""

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.search_strategy import SearchStrategy


class SearchStrategyRepository:
    """SearchStrategy 数据访问层"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, data: dict[str, Any]) -> SearchStrategy:
        """创建 SearchStrategy"""
        strategy = SearchStrategy(**data)
        self.session.add(strategy)
        await self.session.flush()
        await self.session.refresh(strategy)
        return strategy

    async def get_by_id(self, strategy_id: uuid.UUID) -> SearchStrategy | None:
        """按 ID 查询"""
        result = await self.session.execute(select(SearchStrategy).where(SearchStrategy.id == strategy_id))
        return result.scalar_one_or_none()

    async def get_active_for_subscription(self, subscription_id: uuid.UUID) -> SearchStrategy | None:
        """获取订阅的 active 策略"""
        result = await self.session.execute(
            select(SearchStrategy).where(
                SearchStrategy.subscription_id == subscription_id, SearchStrategy.is_active == True  # noqa: E712
            )
        )
        return result.scalar_one_or_none()

    async def get_max_version(self, subscription_id: uuid.UUID) -> int:
        """获取订阅的最大版本号"""
        result = await self.session.execute(
            select(func.coalesce(func.max(SearchStrategy.version), 0)).where(
                SearchStrategy.subscription_id == subscription_id
            )
        )
        return result.scalar() or 0

    async def deactivate_all_for_subscription(self, subscription_id: uuid.UUID) -> None:
        """停用订阅的所有策略"""
        await self.session.execute(
            update(SearchStrategy)
            .where(SearchStrategy.subscription_id == subscription_id, SearchStrategy.is_active == True)  # noqa: E712
            .values(is_active=False, updated_at=datetime.now(UTC))
        )
        await self.session.flush()

    async def activate_strategy(self, strategy_id: uuid.UUID) -> None:
        """激活指定策略"""
        await self.session.execute(
            update(SearchStrategy)
            .where(SearchStrategy.id == strategy_id)
            .values(is_active=True, updated_at=datetime.now(UTC))
        )
        await self.session.flush()

    async def list_by_subscription(
        self,
        subscription_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SearchStrategy], int]:
        """按订阅分页列出策略（按 version desc）"""
        base_query = select(SearchStrategy).where(SearchStrategy.subscription_id == subscription_id)
        count_query = (
            select(func.count()).select_from(SearchStrategy).where(SearchStrategy.subscription_id == subscription_id)
        )

        total_result = await self.session.execute(count_query)
        total = total_result.scalar() or 0

        offset = (page - 1) * page_size
        result = await self.session.execute(
            base_query.order_by(SearchStrategy.version.desc()).offset(offset).limit(page_size)
        )
        items = list(result.scalars().all())

        return items, total

    async def log_api_usage(self, data: dict[str, Any]) -> None:
        """记录 API 用量"""
        from app.models.api_usage_log import ApiUsageLog

        log_entry = ApiUsageLog(**data)
        self.session.add(log_entry)
        await self.session.flush()

    @staticmethod
    def calc_total_pages(total: int, page_size: int) -> int:
        return math.ceil(total / page_size) if total > 0 else 0
