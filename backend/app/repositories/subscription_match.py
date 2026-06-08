"""AI Hot Radar - SubscriptionMatch Repository

负责 SubscriptionMatch 的创建和去重查询。
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.match import SubscriptionMatch

logger = logging.getLogger(__name__)


class SubscriptionMatchRepository:
    """SubscriptionMatch 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_subscription_and_event(
        self,
        subscription_id: uuid.UUID,
        hotspot_event_id: uuid.UUID,
    ) -> SubscriptionMatch | None:
        """查询已存在的 SubscriptionMatch（幂等保护）。"""
        stmt = select(SubscriptionMatch).where(
            SubscriptionMatch.subscription_id == subscription_id,
            SubscriptionMatch.hotspot_event_id == hotspot_event_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        subscription_id: uuid.UUID,
        hotspot_event_id: uuid.UUID,
        match_reasons: dict | None = None,
    ) -> SubscriptionMatch:
        """创建 SubscriptionMatch。"""
        match = SubscriptionMatch(
            subscription_id=subscription_id,
            hotspot_event_id=hotspot_event_id,
            relevance_score=0.0,
            priority_score=0.0,
            match_reasons=match_reasons,
            matched_at=datetime.now(UTC),
            is_read=False,
            is_saved=False,
            is_ignored=False,
        )
        self.session.add(match)
        await self.session.flush()
        return match

    async def get_or_create(
        self,
        subscription_id: uuid.UUID,
        hotspot_event_id: uuid.UUID,
        match_reasons: dict | None = None,
    ) -> tuple[SubscriptionMatch, bool]:
        """幂等地获取或创建 SubscriptionMatch。

        Returns:
            (SubscriptionMatch, created): 匹配对象和是否为新创建。
        """
        existing = await self.find_by_subscription_and_event(subscription_id, hotspot_event_id)
        if existing:
            return existing, False

        match = await self.create(
            subscription_id=subscription_id,
            hotspot_event_id=hotspot_event_id,
            match_reasons=match_reasons,
        )
        return match, True
