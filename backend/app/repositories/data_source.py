"""AI Hot Radar - DataSource Repository

数据源查询，不涉及 Migration 修改。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data_source import DataSource


class DataSourceRepository:
    """DataSource 数据访问层"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_enabled_by_code(self, code: str) -> DataSource | None:
        """按 code 查询已启用的数据源。"""
        result = await self.session.execute(
            select(DataSource).where(DataSource.code == code, DataSource.enabled == True)  # noqa: E712
        )
        return result.scalar_one_or_none()

    async def get_by_code(self, code: str) -> DataSource | None:
        """按 code 查询数据源（不限启用状态）。"""
        result = await self.session.execute(select(DataSource).where(DataSource.code == code))
        return result.scalar_one_or_none()

    async def list_enabled(self) -> list[DataSource]:
        """列出所有已启用的数据源。"""
        result = await self.session.execute(
            select(DataSource).where(DataSource.enabled == True)  # noqa: E712
        )
        return list(result.scalars().all())
