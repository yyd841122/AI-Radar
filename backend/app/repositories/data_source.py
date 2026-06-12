"""AI Hot Radar - DataSource Repository

数据源查询和 CRUD 操作。
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data_source import DataSource


class DataSourceRepository:
    """DataSource 数据访问层"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, ds_id: UUID) -> DataSource | None:
        """按 ID 查询数据源。"""
        result = await self.session.execute(
            select(DataSource).where(DataSource.id == ds_id)
        )
        return result.scalar_one_or_none()

    async def get_by_code(self, code: str) -> DataSource | None:
        """按 code 查询数据源（不限启用状态）。"""
        result = await self.session.execute(select(DataSource).where(DataSource.code == code))
        return result.scalar_one_or_none()

    async def get_enabled_by_code(self, code: str) -> DataSource | None:
        """按 code 查询已启用的数据源。"""
        result = await self.session.execute(
            select(DataSource).where(DataSource.code == code, DataSource.enabled == True)  # noqa: E712
        )
        return result.scalar_one_or_none()

    async def list_all(self) -> list[DataSource]:
        """列出所有数据源。"""
        result = await self.session.execute(
            select(DataSource).order_by(DataSource.source_type, DataSource.name)
        )
        return list(result.scalars().all())

    async def list_enabled(self) -> list[DataSource]:
        """列出所有已启用的数据源。"""
        result = await self.session.execute(
            select(DataSource).where(DataSource.enabled == True)  # noqa: E712
        )
        return list(result.scalars().all())

    async def count_all(self) -> int:
        """统计所有数据源数量。"""
        result = await self.session.execute(select(func.count(DataSource.id)))
        return result.scalar_one() or 0

    async def create(self, ds: DataSource) -> DataSource:
        """创建新数据源。"""
        self.session.add(ds)
        await self.session.flush()
        await self.session.refresh(ds)
        return ds

    async def update(self, ds: DataSource) -> DataSource:
        """更新数据源。"""
        await self.session.flush()
        await self.session.refresh(ds)
        return ds

    async def delete(self, ds: DataSource) -> None:
        """删除数据源。"""
        await self.session.delete(ds)
        await self.session.flush()
