"""AI Hot Radar - HotspotEvent Repository

负责 HotspotEvent 的查询、创建和统计更新。
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.services.text_similarity import (
    MergeConfig,
    extract_keywords,
    normalize_title,
)

logger = logging.getLogger(__name__)


class HotspotEventRepository:
    """HotspotEvent 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_event(
        self,
        title: str | None,
        original_title: str | None,
        original_language: str | None,
        first_published_at: datetime | None,
    ) -> HotspotEvent:
        """创建新 HotspotEvent（初始状态：NEEDS_VERIFICATION，评分默认为 0）。"""
        now = datetime.now(UTC)
        event = HotspotEvent(
            title=title,
            original_title=original_title,
            original_language=original_language,
            first_published_at=first_published_at,
            first_discovered_at=now,
            last_updated_at=now,
            source_count=0,
            official_source_count=0,
            verification_status=VerificationStatus.NEEDS_VERIFICATION,
            relevance_score=0.0,
            confidence_score=0.0,
            heat_score=0.0,
            freshness_score=0.0,
            priority_score=0.0,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def get_by_id(self, event_id: uuid.UUID) -> HotspotEvent | None:
        """按 ID 查询 HotspotEvent。"""
        stmt = select(HotspotEvent).where(HotspotEvent.id == event_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def find_candidates_in_window(
        self,
        time_window_start: datetime,
    ) -> list[HotspotEvent]:
        """查询时间窗口内可合并的候选事件。"""
        stmt = (
            select(HotspotEvent)
            .where(HotspotEvent.first_discovered_at >= time_window_start)
            .order_by(HotspotEvent.first_discovered_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_event_canonical_urls(self, event_id: uuid.UUID) -> set[str]:
        """查询事件关联的所有 canonical_url。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        stmt = (
            select(RawContent.canonical_url)
            .join(HotspotSource, HotspotSource.raw_content_id == RawContent.id)
            .where(HotspotSource.hotspot_event_id == event_id)
        )
        result = await self.session.execute(stmt)
        return {row[0] for row in result.all() if row[0]}

    async def get_event_url_hashes(self, event_id: uuid.UUID) -> set[str]:
        """查询事件关联的所有 url_hash。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        stmt = (
            select(RawContent.url_hash)
            .join(HotspotSource, HotspotSource.raw_content_id == RawContent.id)
            .where(HotspotSource.hotspot_event_id == event_id)
        )
        result = await self.session.execute(stmt)
        return {row[0] for row in result.all() if row[0]}

    async def get_event_normalized_titles(self, event_id: uuid.UUID) -> set[str]:
        """查询事件关联的所有规范化标题。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        stmt = (
            select(RawContent.title)
            .join(HotspotSource, HotspotSource.raw_content_id == RawContent.id)
            .where(HotspotSource.hotspot_event_id == event_id)
        )
        result = await self.session.execute(stmt)
        titles = set()
        for row in result.all():
            nt = normalize_title(row[0])
            if nt:
                titles.add(nt)
        return titles

    async def get_event_keywords(self, event_id: uuid.UUID) -> list[set[str]]:
        """查询事件关联的所有关键词集合。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        stmt = (
            select(RawContent.title, RawContent.content)
            .join(HotspotSource, HotspotSource.raw_content_id == RawContent.id)
            .where(HotspotSource.hotspot_event_id == event_id)
        )
        result = await self.session.execute(stmt)
        keywords_list: list[set[str]] = []
        for row in result.all():
            kw = extract_keywords(row[0], row[1])
            if kw:
                keywords_list.append(kw)
        return keywords_list

    async def get_source_count(self, event_id: uuid.UUID) -> tuple[int, int]:
        """获取事件的 (总来源数, 官方来源数)。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        total_stmt = select(func.count()).select_from(HotspotSource).where(HotspotSource.hotspot_event_id == event_id)
        official_stmt = (
            select(func.count())
            .select_from(HotspotSource)
            .join(RawContent, RawContent.id == HotspotSource.raw_content_id)
            .where(
                HotspotSource.hotspot_event_id == event_id,
                RawContent.is_official == True,  # noqa: E712
            )
        )
        total_result = await self.session.execute(total_stmt)
        official_result = await self.session.execute(official_stmt)
        return total_result.scalar() or 0, official_result.scalar() or 0

    async def has_official_source(self, event_id: uuid.UUID) -> bool:
        """检查事件是否有官方来源。"""
        from app.models.hotspot_source import HotspotSource
        from app.models.raw_content import RawContent

        stmt = (
            select(func.count())
            .select_from(HotspotSource)
            .join(RawContent, RawContent.id == HotspotSource.raw_content_id)
            .where(
                HotspotSource.hotspot_event_id == event_id,
                RawContent.is_official == True,  # noqa: E712
            )
        )
        result = await self.session.execute(stmt)
        return (result.scalar() or 0) > 0


def compute_window_cutoff(published_at: datetime | None) -> datetime:
    """计算合并时间窗口起点。"""
    if published_at is not None:
        return published_at - timedelta(hours=MergeConfig.TIME_WINDOW_HOURS)
    return datetime.now(UTC) - timedelta(hours=MergeConfig.TIME_WINDOW_HOURS)


def within_merge_window(
    published_at: datetime | None,
    event_time: datetime | None,
) -> bool:
    """检查两个时间是否在合并窗口内。"""
    if published_at is None or event_time is None:
        return True
    # Ensure timezone-aware comparison (SQLite may return naive)
    try:
        delta = abs((published_at.replace(tzinfo=None) - event_time.replace(tzinfo=None)).total_seconds())
    except Exception:
        return True
    window_seconds = MergeConfig.TIME_WINDOW_HOURS * 3600
    return delta <= window_seconds
