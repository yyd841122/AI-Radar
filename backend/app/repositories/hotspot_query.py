"""AI Hot Radar - HotspotQuery Repository

负责热点查询的 SQLAlchemy 操作，包括列表、详情、筛选、排序、分页。
"""

import math
import uuid
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent

# 排序字段白名单（字段名 -> ORM 属性名）
SORT_COLUMN_MAP: dict[str, str] = {
    "priority": "priority_score",
    "relevance": "relevance_score",
    "confidence": "confidence_score",
    "heat": "heat_score",
    "freshness": "freshness_score",
    "source_count": "source_count",
    "official_source_count": "official_source_count",
    "first_published_at": "first_published_at",
    "first_discovered_at": "first_discovered_at",
    "last_updated_at": "last_updated_at",
    "created_at": "created_at",
}


class HotspotQueryRepository:
    """热点查询数据访问层"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        subscription_id: uuid.UUID | None = None,
        verification_status: VerificationStatus | None = None,
        search: str | None = None,
        min_relevance: float | None = None,
        min_confidence: float | None = None,
        min_heat: float | None = None,
        min_freshness: float | None = None,
        min_priority: float | None = None,
        min_source_count: int | None = None,
        official_only: bool = False,
        published_from: datetime | None = None,
        published_to: datetime | None = None,
        discovered_from: datetime | None = None,
        discovered_to: datetime | None = None,
        sort_by: str = "priority",
        sort_order: str = "desc",
    ) -> tuple[list[HotspotEvent], int]:
        """分页查询热点列表

        Returns: (items, total_count)
        """
        # 基础查询
        query = select(HotspotEvent)
        count_query = select(func.count()).select_from(HotspotEvent)

        # 筛选条件
        conditions = []
        count_conditions = []

        # 订阅筛选
        if subscription_id is not None:
            query = query.join(SubscriptionMatch, SubscriptionMatch.hotspot_event_id == HotspotEvent.id)
            query = query.where(SubscriptionMatch.subscription_id == subscription_id)
            count_query = count_query.join(
                SubscriptionMatch, SubscriptionMatch.hotspot_event_id == HotspotEvent.id
            )
            count_conditions.append(SubscriptionMatch.subscription_id == subscription_id)

        # 验证状态筛选
        if verification_status is not None:
            conditions.append(HotspotEvent.verification_status == verification_status)
            count_conditions.append(HotspotEvent.verification_status == verification_status)

        # 搜索筛选
        if search:
            search_term = f"%{search}%"
            search_condition = or_(
                HotspotEvent.title.ilike(search_term),
                HotspotEvent.original_title.ilike(search_term),
            )
            conditions.append(search_condition)
            count_conditions.append(search_condition)

        # 分数筛选
        if min_relevance is not None:
            conditions.append(HotspotEvent.relevance_score >= min_relevance)
            count_conditions.append(HotspotEvent.relevance_score >= min_relevance)

        if min_confidence is not None:
            conditions.append(HotspotEvent.confidence_score >= min_confidence)
            count_conditions.append(HotspotEvent.confidence_score >= min_confidence)

        if min_heat is not None:
            conditions.append(HotspotEvent.heat_score >= min_heat)
            count_conditions.append(HotspotEvent.heat_score >= min_heat)

        if min_freshness is not None:
            conditions.append(HotspotEvent.freshness_score >= min_freshness)
            count_conditions.append(HotspotEvent.freshness_score >= min_freshness)

        if min_priority is not None:
            conditions.append(HotspotEvent.priority_score >= min_priority)
            count_conditions.append(HotspotEvent.priority_score >= min_priority)

        # 来源数量筛选
        if min_source_count is not None:
            conditions.append(HotspotEvent.source_count >= min_source_count)
            count_conditions.append(HotspotEvent.source_count >= min_source_count)

        # 官方来源筛选
        if official_only:
            conditions.append(HotspotEvent.official_source_count > 0)
            count_conditions.append(HotspotEvent.official_source_count > 0)

        # 发布时间筛选
        if published_from is not None:
            conditions.append(HotspotEvent.first_published_at >= published_from)
            count_conditions.append(HotspotEvent.first_published_at >= published_from)

        if published_to is not None:
            conditions.append(HotspotEvent.first_published_at <= published_to)
            count_conditions.append(HotspotEvent.first_published_at <= published_to)

        # 发现时间筛选
        if discovered_from is not None:
            conditions.append(HotspotEvent.first_discovered_at >= discovered_from)
            count_conditions.append(HotspotEvent.first_discovered_at >= discovered_from)

        if discovered_to is not None:
            conditions.append(HotspotEvent.first_discovered_at <= discovered_to)
            count_conditions.append(HotspotEvent.first_discovered_at <= discovered_to)

        # 应用筛选条件
        if conditions:
            query = query.where(*conditions)
            count_query = count_query.where(*conditions)
            if count_conditions:
                count_query = count_query.where(*count_conditions)
        elif count_conditions:
            count_query = count_query.where(*count_conditions)

        # 去重（避免订阅匹配 join 导致重复）
        query = query.distinct()

        # 排序
        sort_col_name = SORT_COLUMN_MAP.get(sort_by, "priority_score")
        sort_col = getattr(HotspotEvent, sort_col_name, HotspotEvent.priority_score)

        if sort_order == "asc":
            query = query.order_by(sort_col.asc(), HotspotEvent.last_updated_at.desc(), HotspotEvent.id.desc())
        else:
            query = query.order_by(sort_col.desc(), HotspotEvent.last_updated_at.desc(), HotspotEvent.id.desc())

        # 总数统计
        total_result = await self.session.execute(count_query)
        total = total_result.scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        # 预加载关联数据
        query = query.options(
            selectinload(HotspotEvent.hotspot_sources)
            .selectinload(HotspotSource.raw_content)
            .joinedload(RawContent.data_source)
        )

        # 执行查询
        result = await self.session.execute(query)
        items = list(result.scalars().unique().all())

        return items, total

    async def list_by_subscription_paginated(
        self,
        subscription_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
        verification_status: VerificationStatus | None = None,
        search: str | None = None,
        min_relevance: float | None = None,
        min_confidence: float | None = None,
        min_heat: float | None = None,
        min_freshness: float | None = None,
        min_priority: float | None = None,
        min_source_count: int | None = None,
        official_only: bool = False,
        published_from: datetime | None = None,
        published_to: datetime | None = None,
        discovered_from: datetime | None = None,
        discovered_to: datetime | None = None,
        sort_by: str = "match_priority",
        sort_order: str = "desc",
    ) -> tuple[list[HotspotEvent], int]:
        """分页查询特定订阅的热点列表

        Returns: (items, total_count)
        """
        # 基础查询：通过 SubscriptionMatch 关联
        query = select(HotspotEvent).join(SubscriptionMatch, SubscriptionMatch.hotspot_event_id == HotspotEvent.id)
        count_query = select(func.count(HotspotEvent.id).distinct()).select_from(HotspotEvent).join(
            SubscriptionMatch, SubscriptionMatch.hotspot_event_id == HotspotEvent.id
        )

        # 订阅筛选
        conditions = [SubscriptionMatch.subscription_id == subscription_id]
        count_conditions = [SubscriptionMatch.subscription_id == subscription_id]

        # 验证状态筛选
        if verification_status is not None:
            conditions.append(HotspotEvent.verification_status == verification_status)
            count_conditions.append(HotspotEvent.verification_status == verification_status)

        # 搜索筛选
        if search:
            search_term = f"%{search}%"
            search_condition = or_(
                HotspotEvent.title.ilike(search_term),
                HotspotEvent.original_title.ilike(search_term),
            )
            conditions.append(search_condition)
            count_conditions.append(search_condition)

        # 分数筛选
        if min_relevance is not None:
            conditions.append(HotspotEvent.relevance_score >= min_relevance)
            count_conditions.append(HotspotEvent.relevance_score >= min_relevance)

        if min_confidence is not None:
            conditions.append(HotspotEvent.confidence_score >= min_confidence)
            count_conditions.append(HotspotEvent.confidence_score >= min_confidence)

        if min_heat is not None:
            conditions.append(HotspotEvent.heat_score >= min_heat)
            count_conditions.append(HotspotEvent.heat_score >= min_heat)

        if min_freshness is not None:
            conditions.append(HotspotEvent.freshness_score >= min_freshness)
            count_conditions.append(HotspotEvent.freshness_score >= min_freshness)

        if min_priority is not None:
            conditions.append(HotspotEvent.priority_score >= min_priority)
            count_conditions.append(HotspotEvent.priority_score >= min_priority)

        # 来源数量筛选
        if min_source_count is not None:
            conditions.append(HotspotEvent.source_count >= min_source_count)
            count_conditions.append(HotspotEvent.source_count >= min_source_count)

        # 官方来源筛选
        if official_only:
            conditions.append(HotspotEvent.official_source_count > 0)
            count_conditions.append(HotspotEvent.official_source_count > 0)

        # 发布时间筛选
        if published_from is not None:
            conditions.append(HotspotEvent.first_published_at >= published_from)
            count_conditions.append(HotspotEvent.first_published_at >= published_from)

        if published_to is not None:
            conditions.append(HotspotEvent.first_published_at <= published_to)
            count_conditions.append(HotspotEvent.first_published_at <= published_to)

        # 发现时间筛选
        if discovered_from is not None:
            conditions.append(HotspotEvent.first_discovered_at >= discovered_from)
            count_conditions.append(HotspotEvent.first_discovered_at >= discovered_from)

        if discovered_to is not None:
            conditions.append(HotspotEvent.first_discovered_at <= discovered_to)
            count_conditions.append(HotspotEvent.first_discovered_at <= discovered_to)

        # 应用筛选条件
        query = query.where(*conditions)
        count_query = count_query.where(*count_conditions)

        # 去重
        query = query.distinct()

        # 排序（支持 match 相关字段）
        if sort_by == "match_priority":
            query = query.order_by(SubscriptionMatch.priority_score.desc(), HotspotEvent.last_updated_at.desc())
        elif sort_by == "match_relevance":
            query = query.order_by(SubscriptionMatch.relevance_score.desc(), HotspotEvent.last_updated_at.desc())
        else:
            sort_col_name = SORT_COLUMN_MAP.get(sort_by, "priority_score")
            sort_col = getattr(HotspotEvent, sort_col_name, HotspotEvent.priority_score)
            if sort_order == "asc":
                query = query.order_by(sort_col.asc(), HotspotEvent.last_updated_at.desc())
            else:
                query = query.order_by(sort_col.desc(), HotspotEvent.last_updated_at.desc())

        # 总数统计
        total_result = await self.session.execute(count_query)
        total = total_result.scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        # 预加载关联数据
        query = query.options(
            selectinload(HotspotEvent.hotspot_sources)
            .selectinload(HotspotSource.raw_content)
            .joinedload(RawContent.data_source),
            selectinload(HotspotEvent.subscription_matches),
        )

        # 执行查询
        result = await self.session.execute(query)
        items = list(result.scalars().unique().all())

        return items, total

    async def get_by_id(self, hotspot_id: uuid.UUID) -> HotspotEvent | None:
        """按 ID 查询热点（含来源和订阅匹配）"""
        query = (
            select(HotspotEvent)
            .where(HotspotEvent.id == hotspot_id)
            .options(
                selectinload(HotspotEvent.hotspot_sources)
                .selectinload(HotspotSource.raw_content)
                .joinedload(RawContent.data_source),
                selectinload(HotspotEvent.subscription_matches).joinedload(SubscriptionMatch.subscription),
            )
        )

        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    def calc_total_pages(total: int, page_size: int) -> int:
        return math.ceil(total / page_size) if total > 0 else 0
