"""AI Hot Radar - 健康检查接口"""

from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health_check():
    """健康检查接口，返回服务状态。

    不泄露 API Key、数据库路径、系统绝对路径或环境变量内容。
    """
    settings = get_settings()
    return {
        "status": "ok",
        "service": "ai-hot-radar-backend",
        "version": "0.1.0",
        "environment": settings.APP_ENV,
    }
