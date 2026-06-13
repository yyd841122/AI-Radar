"""AI Hot Radar - SearchStrategy API Router"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.core.exceptions import (
    ActiveSearchStrategyNotFoundError,
    AIInvalidStructuredOutputError,
    AIOutputTooLargeError,
    OpenRouterAuthFailedError,
    OpenRouterNotConfiguredError,
    OpenRouterRateLimitedError,
    OpenRouterRequestFailedError,
    OpenRouterTimeoutError,
    SearchStrategyConflictError,
    SearchStrategyNotFoundError,
    SubscriptionNotFoundError,
)
from app.db.session import get_db
from app.schemas.search_strategy import (
    SearchStrategyGenerateRequest,
    SearchStrategyGenerateResponse,
    SearchStrategyListResponse,
    SearchStrategyRead,
    SearchStrategyUpdate,
)
from app.services.search_strategy import SearchStrategyService

router = APIRouter(
    prefix="/api",
    tags=["search-strategies"],
    dependencies=[Depends(require_admin)],
)


def _err(code: int, exc: Exception, msg: str | None = None) -> HTTPException:
    """快捷构造 HTTPException"""
    return HTTPException(
        status_code=code,
        detail={"code": getattr(exc, "code", "unknown"), "message": msg or getattr(exc, "message", str(exc))},
    )


def _map_error_to_http(exc: Exception) -> HTTPException:
    """将领域异常映射为 HTTP 异常。"""
    if isinstance(exc, SubscriptionNotFoundError):
        return _err(status.HTTP_404_NOT_FOUND, exc)
    if isinstance(exc, SearchStrategyNotFoundError):
        return _err(status.HTTP_404_NOT_FOUND, exc)
    if isinstance(exc, ActiveSearchStrategyNotFoundError):
        return _err(status.HTTP_404_NOT_FOUND, exc)
    if isinstance(exc, OpenRouterNotConfiguredError):
        return _err(status.HTTP_503_SERVICE_UNAVAILABLE, exc)
    if isinstance(exc, OpenRouterTimeoutError):
        return _err(status.HTTP_504_GATEWAY_TIMEOUT, exc)
    if isinstance(exc, OpenRouterRateLimitedError):
        return _err(status.HTTP_429_TOO_MANY_REQUESTS, exc)
    if isinstance(exc, OpenRouterAuthFailedError):
        return _err(status.HTTP_502_BAD_GATEWAY, exc, "AI service authentication failed")
    if isinstance(exc, OpenRouterRequestFailedError):
        return _err(status.HTTP_502_BAD_GATEWAY, exc)
    if isinstance(exc, AIInvalidStructuredOutputError):
        return _err(status.HTTP_422_UNPROCESSABLE_ENTITY, exc)
    if isinstance(exc, AIOutputTooLargeError):
        return _err(status.HTTP_422_UNPROCESSABLE_ENTITY, exc)
    if isinstance(exc, SearchStrategyConflictError):
        return _err(status.HTTP_409_CONFLICT, exc)
    return _err(status.HTTP_500_INTERNAL_SERVER_ERROR, exc)


# --- 生成 ---


@router.post(
    "/subscriptions/{subscription_id}/search-strategies/generate",
    response_model=SearchStrategyGenerateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"description": "Strategy generated or existing returned"},
        404: {"description": "Subscription not found"},
        502: {"description": "OpenRouter request failed"},
        503: {"description": "OpenRouter not configured"},
        504: {"description": "OpenRouter timeout"},
    },
)
async def generate_search_strategy(
    subscription_id: uuid.UUID,
    request: SearchStrategyGenerateRequest = SearchStrategyGenerateRequest(),
    db: AsyncSession = Depends(get_db),
):
    """为订阅生成搜索策略。默认返回已有 active 策略，设置 force_regenerate=true 重新生成。"""
    service = SearchStrategyService(db)
    try:
        strategy, generated = await service.generate(
            subscription_id,
            model_role=request.model_role,
            force_regenerate=request.force_regenerate,
            additional_instruction=request.additional_instruction,
        )
        await service.session.commit()
        return SearchStrategyGenerateResponse(strategy=strategy, generated=generated)
    except Exception as e:
        raise _map_error_to_http(e)


# --- 查询 ---


@router.get(
    "/subscriptions/{subscription_id}/search-strategies",
    response_model=SearchStrategyListResponse,
)
async def list_search_strategies(
    subscription_id: uuid.UUID,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    """列出订阅的策略历史版本（按 version desc）。"""
    service = SearchStrategyService(db)
    try:
        return await service.list_by_subscription(subscription_id, page=page, page_size=page_size)
    except Exception as e:
        raise _map_error_to_http(e)


@router.get(
    "/subscriptions/{subscription_id}/search-strategies/active",
    response_model=SearchStrategyRead,
    responses={
        200: {"description": "Active strategy found"},
        404: {"description": "No active strategy for this subscription"},
    },
)
async def get_active_search_strategy(
    subscription_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """获取订阅的当前 active 策略。"""
    service = SearchStrategyService(db)
    try:
        return await service.get_active(subscription_id)
    except Exception as e:
        raise _map_error_to_http(e)


@router.get(
    "/search-strategies/{strategy_id}",
    response_model=SearchStrategyRead,
)
async def get_search_strategy(
    strategy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """获取指定策略。"""
    service = SearchStrategyService(db)
    try:
        return await service.get_by_id(strategy_id)
    except Exception as e:
        raise _map_error_to_http(e)


# --- 编辑 ---


@router.patch(
    "/search-strategies/{strategy_id}",
    response_model=SearchStrategyRead,
    summary="Edit strategy (creates new user_edit version)",
)
async def update_search_strategy(
    strategy_id: uuid.UUID,
    schema: SearchStrategyUpdate,
    db: AsyncSession = Depends(get_db),
):
    """基于现有策略内容创建 user_edit 新版本。原策略保持不变。"""
    service = SearchStrategyService(db)
    try:
        result = await service.update_strategy(strategy_id, schema)
        await service.session.commit()
        return result
    except Exception as e:
        raise _map_error_to_http(e)


# --- 激活 ---


@router.post(
    "/search-strategies/{strategy_id}/activate",
    response_model=SearchStrategyRead,
)
async def activate_search_strategy(
    strategy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """激活指定策略（幂等）。激活时停用同订阅其他策略。"""
    service = SearchStrategyService(db)
    try:
        result = await service.activate(strategy_id)
        await service.session.commit()
        return result
    except Exception as e:
        raise _map_error_to_http(e)
