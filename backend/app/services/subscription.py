"""AI Hot Radar - Subscription Service

业务逻辑：校验、标准化、启用/停用、删除判断。
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import SubscriptionNotFoundError
from app.models.enums import MonitoringMode
from app.models.subscription import Subscription
from app.repositories.subscription import SubscriptionRepository
from app.schemas.subscription import SubscriptionCreate, SubscriptionListResponse, SubscriptionRead, SubscriptionUpdate


class SubscriptionService:
    """Subscription 业务逻辑层"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = SubscriptionRepository(session)

    async def create(self, schema: SubscriptionCreate) -> Subscription:
        """创建订阅"""
        data = self._prepare_create_data(schema)
        return await self.repo.create(data)

    async def get_by_id(self, subscription_id: uuid.UUID) -> Subscription:
        """查询单条，不存在则抛异常"""
        sub = await self.repo.get_by_id(subscription_id)
        if sub is None:
            raise SubscriptionNotFoundError(str(subscription_id))
        return sub

    async def list_subscriptions(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        enabled: bool | None = None,
        monitoring_mode: MonitoringMode | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> SubscriptionListResponse:
        """分页列表"""
        items, total = await self.repo.list_paginated(
            page=page,
            page_size=page_size,
            enabled=enabled,
            monitoring_mode=monitoring_mode,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        total_pages = SubscriptionRepository.calc_total_pages(total, page_size)
        return SubscriptionListResponse(
            items=[SubscriptionRead.model_validate(item) for item in items],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    async def update(self, subscription_id: uuid.UUID, schema: SubscriptionUpdate) -> Subscription:
        """部分更新"""
        sub = await self.get_by_id(subscription_id)
        update_data = self._prepare_update_data(schema)
        if not update_data:
            return sub
        return await self.repo.update(sub, update_data)

    async def enable(self, subscription_id: uuid.UUID) -> Subscription:
        """启用订阅（幂等）"""
        sub = await self.get_by_id(subscription_id)
        if not sub.enabled:
            return await self.repo.update(sub, {"enabled": True})
        return sub

    async def disable(self, subscription_id: uuid.UUID) -> Subscription:
        """停用订阅（幂等）"""
        sub = await self.get_by_id(subscription_id)
        if sub.enabled:
            return await self.repo.update(sub, {"enabled": False})
        return sub

    async def delete(self, subscription_id: uuid.UUID) -> None:
        """删除订阅"""
        sub = await self.get_by_id(subscription_id)
        await self.repo.delete(sub)

    @staticmethod
    def _prepare_create_data(schema: SubscriptionCreate) -> dict[str, Any]:
        """将 Schema 转为 ORM 可用的 dict，处理 JSON 字段"""
        data = schema.model_dump()
        # 列表字段 None 保持 None（数据库 JSON NULL）
        for key in ("content_languages", "regions", "include_keywords", "exclude_keywords", "delivery_schedule"):
            val = data.get(key)
            if isinstance(val, list) and not val:
                data[key] = None
        return data

    @staticmethod
    def _prepare_update_data(schema: SubscriptionUpdate) -> dict[str, Any]:
        """提取实际设置了值的字段"""
        data = schema.model_dump(exclude_unset=True)
        # 列表字段空列表转为 None
        for key in ("content_languages", "regions", "include_keywords", "exclude_keywords", "delivery_schedule"):
            if key in data:
                val = data[key]
                if isinstance(val, list) and not val:
                    data[key] = None
        return data
