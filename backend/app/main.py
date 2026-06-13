"""AI Hot Radar - FastAPI 应用入口"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.data_sources import router as data_sources_router
from app.api.health import router as health_router
from app.api.hotspots import router as hotspots_router
from app.api.notifications import router as notifications_router
from app.api.reports import router as reports_router
from app.api.scan import router as scan_router
from app.api.scheduler import router as scheduler_router
from app.api.search_strategies import router as search_strategies_router
from app.api.settings import router as settings_router
from app.api.subscriptions import router as subscriptions_router
from app.core.auth import validate_auth_configuration
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import dispose_engine, get_db
from app.services.scheduler_service import get_scheduler_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    settings = get_settings()
    setup_logging(debug=settings.APP_DEBUG)

    # 启动时：验证数据库配置可用（不执行 Migration，不执行 create_all）
    logger.info("Application starting, database config validated")

    # 启动时：验证认证配置（生产环境必须显式提供 Secret 与 Hash）
    validate_auth_configuration(settings)

    # 启动调度器并恢复启用订阅任务
    logger.info(
        "Scheduler: enabled=%s lock_path=%s pid=%s",
        settings.SCHEDULER_ENABLED,
        settings.SCHEDULER_LOCK_PATH,
        os.getpid(),
    )
    scheduler = get_scheduler_service()
    if settings.SCHEDULER_ENABLED:
        async for db in get_db():
            await scheduler.startup_recovery(db)
            break
    scheduler.start()

    yield

    # 关闭时：停止调度器，释放数据库引擎
    scheduler.shutdown(wait=False)
    await dispose_engine()
    logger.info("Application shutdown complete")


app = FastAPI(
    title="AI Hot Radar",
    version="0.1.0",
    description="智能热点订阅平台 API",
    lifespan=lifespan,
)

# CORS 配置：从环境变量/配置读取，支持多个 origin（逗号分隔）
settings = get_settings()
cors_origins_raw = settings.FRONTEND_ORIGIN or "http://localhost:3000"
cors_origins = [origin.strip() for origin in cors_origins_raw.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
# 公开路由：健康检查 + 认证
app.include_router(health_router)
app.include_router(auth_router)
# 受保护路由：管理 API
app.include_router(scheduler_router)
app.include_router(subscriptions_router)
app.include_router(search_strategies_router)
app.include_router(scan_router)
app.include_router(hotspots_router)
app.include_router(notifications_router)
app.include_router(reports_router)
app.include_router(settings_router)
app.include_router(data_sources_router)
