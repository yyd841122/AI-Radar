"""AI Hot Radar - 异步数据库引擎与会话管理"""

import logging
from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine = None
_session_factory = None


def _resolve_database_url(database_url: str) -> str:
    """解析数据库 URL，处理 SQLite 相对路径。

    如果是 SQLite 相对路径，基于 backend 目录解析绝对路径，
    避免启动位置变化导致数据库落到意外目录。
    """
    if database_url.startswith("sqlite:///"):
        path_part = database_url[len("sqlite:///") :]
        if not Path(path_part).is_absolute():
            # 相对于 backend/ 目录
            backend_dir = Path(__file__).resolve().parent.parent.parent
            abs_path = backend_dir / path_part
            return f"sqlite:///{abs_path.as_posix()}"
    return database_url


def _ensure_db_dir(database_url: str) -> None:
    """确保 SQLite 数据库目录存在"""
    if database_url.startswith("sqlite:///"):
        path_part = database_url[len("sqlite:///") :]
        db_path = Path(path_part)
        if not db_path.is_absolute():
            return  # 相对路径已在 _resolve_database_url 中处理
        db_path.parent.mkdir(parents=True, exist_ok=True)


def get_engine():
    """获取或创建异步引擎（懒初始化）"""
    global _engine
    if _engine is None:
        settings = get_settings()
        database_url = _resolve_database_url(settings.DATABASE_URL)
        _ensure_db_dir(database_url)

        _engine = create_async_engine(
            database_url,
            echo=settings.DATABASE_ECHO,
            pool_pre_ping=settings.DATABASE_POOL_PRE_PING,
        )

        # SQLite PRAGMA 配置
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={settings.DATABASE_BUSY_TIMEOUT_MS}")
            cursor.execute("PRAGMA journal_mode")
            result = cursor.fetchone()
            logger.debug("SQLite journal_mode: %s", result[0] if result else "unknown")
            cursor.close()

        logger.info("Database engine created: %s", _mask_url(database_url))
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """获取或创建 Session 工厂"""
    global _session_factory
    if _session_factory is None:
        engine = get_engine()
        _session_factory = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖注入：提供数据库 Session"""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """关闭引擎，释放连接"""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database engine disposed")


def _mask_url(url: str) -> str:
    """脱敏数据库 URL，不泄露绝对路径和密码"""
    if url.startswith("sqlite:///"):
        return "sqlite:///***"
    if "@" in url:
        # postgresql://user:pass@host/db -> postgresql://user@***
        prefix = url.split("://")[0] + "://"
        user_info = url.split("://")[1].split("@")[0]
        # 只保留用户名，去掉密码
        user = user_info.split(":")[0]
        return f"{prefix}{user}@***"
    return url
