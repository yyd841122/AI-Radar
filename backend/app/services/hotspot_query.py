"""AI Hot Radar - HotspotQuery Service

业务逻辑：数据构建、primary source 选择、订阅验证、敏感信息清理。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, SubscriptionNotFoundError
from app.models.hotspot_event import HotspotEvent
from app.models.subscription import Subscription
from app.repositories.hotspot_query import HotspotQueryRepository
from app.schemas.hotspot import (
    HotspotDetailWithSources,
    HotspotListItem,
    HotspotListResponse,
    HotspotSourceEvidence,
    HotspotSubscriptionMatch,
)


class HotspotQueryService:
    """热点查询业务逻辑层"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = HotspotQueryRepository(session)

    async def list_hotspots(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        subscription_id: uuid.UUID | None = None,
        verification_status: str | None = None,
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
    ) -> HotspotListResponse:
        """查询热点列表（全局或特定订阅）"""
        # 如果指定了订阅，验证订阅是否存在
        if subscription_id is not None:
            await self._get_subscription(subscription_id)  # noqa: F841

        # 查询数据
        items, total = await self.repo.list_paginated(
            page=page,
            page_size=page_size,
            subscription_id=subscription_id,
            verification_status=verification_status,
            search=search,
            min_relevance=min_relevance,
            min_confidence=min_confidence,
            min_heat=min_heat,
            min_freshness=min_freshness,
            min_priority=min_priority,
            min_source_count=min_source_count,
            official_only=official_only,
            published_from=published_from,
            published_to=published_to,
            discovered_from=discovered_from,
            discovered_to=discovered_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        # 构建列表项
        list_items = []
        for item in items:
            list_item = await self._build_list_item(item, subscription_id)
            list_items.append(list_item)

        total_pages = self.repo.calc_total_pages(total, page_size)
        return HotspotListResponse(
            items=list_items,
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    async def list_subscription_hotspots(
        self,
        subscription_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
        verification_status: str | None = None,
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
    ) -> HotspotListResponse:
        """查询特定订阅的热点列表"""
        # 验证订阅是否存在
        await self._get_subscription(subscription_id)  # noqa: F841

        # 查询数据
        items, total = await self.repo.list_by_subscription_paginated(
            subscription_id=subscription_id,
            page=page,
            page_size=page_size,
            verification_status=verification_status,
            search=search,
            min_relevance=min_relevance,
            min_confidence=min_confidence,
            min_heat=min_heat,
            min_freshness=min_freshness,
            min_priority=min_priority,
            min_source_count=min_source_count,
            official_only=official_only,
            published_from=published_from,
            published_to=published_to,
            discovered_from=discovered_from,
            discovered_to=discovered_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        # 构建列表项
        list_items = []
        for item in items:
            list_item = await self._build_list_item(item, subscription_id)
            list_items.append(list_item)

        total_pages = self.repo.calc_total_pages(total, page_size)
        return HotspotListResponse(
            items=list_items,
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    async def get_hotspot_detail(self, hotspot_id: uuid.UUID) -> HotspotDetailWithSources:
        """获取热点详情（含来源和订阅匹配）"""
        hotspot = await self.repo.get_by_id(hotspot_id)
        if hotspot is None:
            raise NotFoundError(resource="Hotspot", resource_id=str(hotspot_id))

        # 构建来源证据列表
        sources = await self._build_source_evidences(hotspot)

        # 构建订阅匹配信息
        subscription_matches = await self._build_subscription_matches(hotspot)

        # 使用 Pydantic 的 model_validate 来安全构建响应
        return HotspotDetailWithSources.model_validate(
            {**hotspot.__dict__, "sources": sources, "subscription_matches": subscription_matches}
        )

    async def _get_subscription(self, subscription_id: uuid.UUID) -> Subscription:
        """获取订阅，不存在时抛出异常"""
        from sqlalchemy import select

        result = await self.session.execute(select(Subscription).where(Subscription.id == subscription_id))
        subscription = result.scalar_one_or_none()
        if subscription is None:
            raise SubscriptionNotFoundError(str(subscription_id))
        return subscription

    async def _build_list_item(
        self, hotspot: HotspotEvent, subscription_id: uuid.UUID | None
    ) -> HotspotListItem:
        """构建热点列表项"""
        # 选择 primary source
        primary_source_info = await self._get_primary_source_info(hotspot)

        # 获取订阅匹配信息（如果有）
        match_relevance_score = None
        match_priority_score = None
        match_reasons = None

        if subscription_id is not None and hotspot.subscription_matches:
            for match in hotspot.subscription_matches:
                if match.subscription_id == subscription_id:
                    match_relevance_score = match.relevance_score
                    match_priority_score = match.priority_score
                    match_reasons = match.match_reasons
                    break

        return HotspotListItem(
            id=hotspot.id,
            title=hotspot.title,
            original_title=hotspot.original_title,
            summary=hotspot.summary,
            first_published_at=hotspot.first_published_at,
            first_discovered_at=hotspot.first_discovered_at,
            last_updated_at=hotspot.last_updated_at,
            source_count=hotspot.source_count,
            official_source_count=hotspot.official_source_count,
            relevance_score=hotspot.relevance_score,
            confidence_score=hotspot.confidence_score,
            heat_score=hotspot.heat_score,
            freshness_score=hotspot.freshness_score,
            priority_score=hotspot.priority_score,
            verification_status=hotspot.verification_status,
            primary_source=primary_source_info.get("source_name") if primary_source_info else None,
            primary_url=primary_source_info.get("source_url") if primary_source_info else None,
            primary_source_type=primary_source_info.get("source_type") if primary_source_info else None,
            match_relevance_score=match_relevance_score,
            match_priority_score=match_priority_score,
            match_reasons=match_reasons,
            created_at=hotspot.created_at,
            updated_at=hotspot.updated_at,
        )

    async def _get_primary_source_info(self, hotspot: HotspotEvent) -> dict[str, Any] | None:
        """获取 primary source 信息"""
        if not hotspot.hotspot_sources:
            return None

        # 查找 is_primary=True 的来源
        primary_source = None
        for hs in hotspot.hotspot_sources:
            if hs.is_primary and hs.raw_content:
                primary_source = hs
                break

        # 如果没有 primary，选择第一个
        if primary_source is None and hotspot.hotspot_sources:
            primary_source = hotspot.hotspot_sources[0]

        if primary_source is None or primary_source.raw_content is None:
            return None

        raw_content = primary_source.raw_content
        source = raw_content.data_source if hasattr(raw_content, "data_source") else None

        return {
            "source_name": source.name if source else None,
            "source_url": raw_content.source_url,
            "source_type": source.source_type.value if source and source.source_type else None,
        }

    async def _build_source_evidences(self, hotspot: HotspotEvent) -> list[HotspotSourceEvidence]:
        """构建来源证据列表"""
        if not hotspot.hotspot_sources:
            return []

        sources = []
        for hs in hotspot.hotspot_sources:
            if not hs.raw_content:
                continue

            raw_content = hs.raw_content
            source = raw_content.data_source if hasattr(raw_content, "data_source") else None

            # 清理 engagement_metrics，确保是安全的 JSON
            engagement_metrics = raw_content.engagement_metrics
            if engagement_metrics is not None and not isinstance(engagement_metrics, dict):
                engagement_metrics = None

            evidence = HotspotSourceEvidence(
                hotspot_source_id=hs.id,
                raw_content_id=raw_content.id,
                source_id=source.id if source else None,
                source_code=source.code if source else None,
                source_name=source.name if source else None,
                source_type=source.source_type.value if source and source.source_type else None,
                relationship_type=hs.relationship_type.value if hs.relationship_type else None,
                is_primary=hs.is_primary,
                evidence_weight=hs.evidence_weight,
                title=raw_content.title,
                source_url=raw_content.source_url,
                author_name=raw_content.author_name,
                published_at=raw_content.published_at,
                language=raw_content.original_language,
                region=None,  # RawContent 没有明确的 region 字段
                engagement_metrics=engagement_metrics,
                is_official=raw_content.is_official,
            )
            sources.append(evidence)

        # 排序：primary 优先，official 优先，published_at 较早优先
        sources.sort(
            key=lambda x: (
                not x.is_primary,
                not x.is_official,
                x.published_at or datetime.min,
            )
        )

        # 限制最大数量（安全考虑）
        return sources[:100]

    async def _build_subscription_matches(self, hotspot: HotspotEvent) -> list[HotspotSubscriptionMatch]:
        """构建订阅匹配信息列表"""
        if not hotspot.subscription_matches:
            return []

        matches = []
        for match in hotspot.subscription_matches:
            # 预加载 subscription 关系
            if not hasattr(match, "subscription") or match.subscription is None:
                continue

            subscription = match.subscription

            match_info = HotspotSubscriptionMatch(
                subscription_id=subscription.id,
                subscription_name=subscription.name,
                relevance_score=match.relevance_score,
                priority_score=match.priority_score,
                match_reasons=match.match_reasons,
                created_at=match.created_at,
                updated_at=match.updated_at,
            )
            matches.append(match_info)

        # 按 priority_score 降序排序
        matches.sort(key=lambda x: x.priority_score, reverse=True)

        return matches
