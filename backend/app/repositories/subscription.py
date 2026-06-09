"""AI Hot Radar - Subscription Repository

负责 SQLAlchemy 查询、分页、筛选、排序、CRUD。
不引入 HTTPException，所有异常以领域异常抛出。
"""

import math
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseConflictError, DatabaseError
from app.models.enums import MonitoringMode
from app.models.subscription import Subscription

# 允许排序的白名单（列名 -> ORM 属性名）
SORT_COLUMN_MAP: dict[str, str] = {
    "created_at": "created_at",
    "updated_at": "updated_at",
    "name": "name",
    "topic": "topic",
    "enabled": "enabled",
    "scan_frequency": "scan_frequency",
    "priority_score": "sort_mode",  # fallback
}


class SubscriptionRepository:
    """Subscription 数据访问层"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, data: dict[str, Any]) -> Subscription:
        """创建 Subscription"""
        try:
            sub = Subscription(**data)
            self.session.add(sub)
            await self.session.flush()
            await self.session.refresh(sub)
            return sub
        except IntegrityError as e:
            await self.session.rollback()
            raise DatabaseConflictError(str(e)) from e
        except Exception as e:
            await self.session.rollback()
            raise DatabaseError(str(e)) from e

    async def get_by_id(self, subscription_id: uuid.UUID) -> Subscription | None:
        """按 ID 查询"""
        result = await self.session.execute(select(Subscription).where(Subscription.id == subscription_id))
        return result.scalar_one_or_none()

    async def update(self, subscription: Subscription, data: dict[str, Any]) -> Subscription:
        """部分更新"""
        try:
            for key, value in data.items():
                setattr(subscription, key, value)
            await self.session.flush()
            await self.session.refresh(subscription)
            return subscription
        except IntegrityError as e:
            await self.session.rollback()
            raise DatabaseConflictError(str(e)) from e
        except Exception as e:
            await self.session.rollback()
            raise DatabaseError(str(e)) from e

    async def delete(self, subscription: Subscription) -> None:
        """删除 Subscription"""
        try:
            await self.session.delete(subscription)
            await self.session.flush()
        except Exception as e:
            await self.session.rollback()
            raise DatabaseError(str(e)) from e

    async def list_enabled(self) -> list[Subscription]:
        """查询所有启用的订阅。"""
        result = await self.session.execute(
            select(Subscription).where(Subscription.enabled.is_(True))
        )
        return list(result.scalars().all())

    async def list_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        enabled: bool | None = None,
        monitoring_mode: MonitoringMode | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> tuple[list[Subscription], int]:
        """分页查询 Subscription 列表

        Returns: (items, total_count)
        """
        # 基础查询
        query = select(Subscription)
        count_query = select(func.count()).select_from(Subscription)

        # 筛选条件
        if enabled is not None:
            query = query.where(Subscription.enabled == enabled)
            count_query = count_query.where(Subscription.enabled == enabled)

        if monitoring_mode is not None:
            query = query.where(Subscription.monitoring_mode == monitoring_mode)
            count_query = count_query.where(Subscription.monitoring_mode == monitoring_mode)

        if search:
            search_term = f"%{search}%"
            query = query.where((Subscription.name.ilike(search_term)) | (Subscription.topic.ilike(search_term)))
            count_query = count_query.where(
                (Subscription.name.ilike(search_term)) | (Subscription.topic.ilike(search_term))
            )

        # 排序
        sort_col_name = SORT_COLUMN_MAP.get(sort_by, "created_at")
        sort_col = getattr(Subscription, sort_col_name, Subscription.created_at)
        if sort_order == "asc":
            query = query.order_by(sort_col.asc())
        else:
            query = query.order_by(sort_col.desc())

        # 总数
        total_result = await self.session.execute(count_query)
        total = total_result.scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await self.session.execute(query)
        items = list(result.scalars().all())

        return items, total

    @staticmethod
    def calc_total_pages(total: int, page_size: int) -> int:
        return math.ceil(total / page_size) if total > 0 else 0
