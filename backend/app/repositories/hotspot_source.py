"""AI Hot Radar - HotspotSource Repository

负责 HotspotSource 关联的创建和去重查询。
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import RelationshipType
from app.models.hotspot_source import HotspotSource

logger = logging.getLogger(__name__)


class HotspotSourceRepository:
    """HotspotSource 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_event_and_content(
        self,
        hotspot_event_id: uuid.UUID,
        raw_content_id: uuid.UUID,
    ) -> HotspotSource | None:
        """查询已存在的 HotspotSource 关联（幂等保护）。"""
        stmt = select(HotspotSource).where(
            HotspotSource.hotspot_event_id == hotspot_event_id,
            HotspotSource.raw_content_id == raw_content_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        hotspot_event_id: uuid.UUID,
        raw_content_id: uuid.UUID,
        relationship_type: RelationshipType,
        is_primary: bool = False,
        evidence_weight: float = 1.0,
    ) -> HotspotSource:
        """创建 HotspotSource 关联（唯一约束保护）。"""
        source = HotspotSource(
            hotspot_event_id=hotspot_event_id,
            raw_content_id=raw_content_id,
            relationship_type=relationship_type,
            is_primary=is_primary,
            evidence_weight=evidence_weight,
        )
        self.session.add(source)
        await self.session.flush()
        return source

    async def get_or_create(
        self,
        hotspot_event_id: uuid.UUID,
        raw_content_id: uuid.UUID,
        relationship_type: RelationshipType,
        is_primary: bool = False,
        evidence_weight: float = 1.0,
    ) -> tuple[HotspotSource, bool]:
        """幂等地获取或创建 HotspotSource。

        Returns:
            (HotspotSource, created): 关联对象和是否为新创建。
        """
        existing = await self.find_by_event_and_content(hotspot_event_id, raw_content_id)
        if existing:
            return existing, False

        source = await self.create(
            hotspot_event_id=hotspot_event_id,
            raw_content_id=raw_content_id,
            relationship_type=relationship_type,
            is_primary=is_primary,
            evidence_weight=evidence_weight,
        )
        return source, True

    async def set_primary(
        self,
        hotspot_event_id: uuid.UUID,
        raw_content_id: uuid.UUID,
    ) -> None:
        """将指定关联设置为代表来源（先清除其他 primary 标记）。"""
        # 清除所有 primary
        from sqlalchemy import update

        stmt_clear = (
            update(HotspotSource).where(HotspotSource.hotspot_event_id == hotspot_event_id).values(is_primary=False)
        )
        await self.session.execute(stmt_clear)

        # 设置目标为 primary
        source = await self.find_by_event_and_content(hotspot_event_id, raw_content_id)
        if source:
            source.is_primary = True
            await self.session.flush()

    async def get_primary_source(self, hotspot_event_id: uuid.UUID) -> HotspotSource | None:
        """获取事件的代表来源。"""
        stmt = select(HotspotSource).where(
            HotspotSource.hotspot_event_id == hotspot_event_id,
            HotspotSource.is_primary == True,  # noqa: E712
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
