"""AI Hot Radar - FastAPI 应用入口"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.hotspots import router as hotspots_router
from app.api.scan import router as scan_router
from app.api.search_strategies import router as search_strategies_router
from app.api.subscriptions import router as subscriptions_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import dispose_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    settings = get_settings()
    setup_logging(debug=settings.APP_DEBUG)

    # 启动时：验证数据库配置可用（不执行 Migration，不执行 create_all）
    logger.info("Application starting, database config validated")

    yield

    # 关闭时：释放数据库引擎
    await dispose_engine()
    logger.info("Application shutdown complete")


app = FastAPI(
    title="AI Hot Radar",
    version="0.1.0",
    description="智能热点订阅平台 API",
    lifespan=lifespan,
)

# CORS 配置
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(health_router)
app.include_router(subscriptions_router)
app.include_router(search_strategies_router)
app.include_router(scan_router)
app.include_router(hotspots_router)
