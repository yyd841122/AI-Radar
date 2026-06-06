"""AI Hot Radar - 数据库初始化工具

正式数据库结构通过 Alembic Migration 管理。
此模块仅提供测试环境等场景的受控初始化能力。
"""

import logging

from app.db.base import Base

logger = logging.getLogger(__name__)


async def init_test_db(engine) -> None:
    """测试环境：使用 create_all 创建所有表。

    仅用于测试，正式环境必须使用 Alembic Migration。
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.debug("Test database tables created via create_all")


async def drop_test_db(engine) -> None:
    """测试环境：删除所有表"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    logger.debug("Test database tables dropped")
