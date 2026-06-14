"""AI Hot Radar - 认证 API Router

- POST /api/auth/login    登录
- POST /api/auth/logout   登出
- GET  /api/auth/me       当前登录状态
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    InvalidCredentialsError,
    authenticate_admin,
    cookie_settings,
    create_session_token,
    maybe_current_admin,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.services.login_rate_limiter import (
    extract_client_ip,
    get_login_rate_limiter,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


# --- Schemas ---


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=256)


class CurrentUserResponse(BaseModel):
    username: str
    authenticated: bool = True


class LoginResponse(BaseModel):
    username: str
    authenticated: bool = True
    expires_in: int


# --- 端点 ---


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    responses={
        200: {"description": "Login success"},
        401: {"description": "Invalid credentials"},
        429: {"description": "Too many login attempts"},
    },
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoginResponse:
    """管理员登录。

    成功后通过 HttpOnly + SameSite Cookie 颁发 JWT 会话。
    失败由 LoginRateLimiter 在 IP 与 username 两个维度上累积计数；
    任一维度达到阈值后短时间内返回 429 并附带 Retry-After。
    """
    limiter = get_login_rate_limiter(settings)
    remote_addr = request.client.host if request.client else None
    xff = request.headers.get("x-forwarded-for")
    xri = request.headers.get("x-real-ip")
    client_ip = extract_client_ip(remote_addr, xff, xri, limiter.trusted_proxies())

    # 1) 限流预检：被封禁时立即返回 429，不进入 bcrypt。
    decision = await limiter.check(db, ip=client_ip, username=body.username)
    if decision.blocked:
        # 不在响应中泄露封禁原因 / 维度 / 计数
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "too_many_login_attempts", "message": "Too many login attempts. Please try again later."},
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )

    # 2) 凭据校验
    try:
        username = authenticate_admin(settings, body.username, body.password)
    except InvalidCredentialsError as exc:
        # 3) 失败：累积计数（无论用户是否存在，统一路径；不区分用户名/密码错误）
        await limiter.record_failure(db, ip=client_ip, username=body.username)
        logger.info(
            "login_failed ip_hash=%s user_hash=%s",
            _ip_hash_for_log(limiter, client_ip),
            _user_hash_for_log(limiter, body.username),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Invalid username or password"},
        ) from exc

    # 4) 成功：清理该用户名的失败计数（不清理 IP）
    await limiter.record_success(db, username=username, ip=client_ip)
    logger.info(
        "login_succeeded ip_hash=%s user_hash=%s",
        _ip_hash_for_log(limiter, client_ip),
        _user_hash_for_log(limiter, username),
    )

    token = create_session_token(settings, username)
    cookie_cfg = cookie_settings(settings)
    response.set_cookie(
        key=cookie_cfg["key"],
        value=token,
        max_age=cookie_cfg["max_age"],
        path=cookie_cfg["path"],
        secure=cookie_cfg["secure"],
        httponly=cookie_cfg["httponly"],
        samesite=cookie_cfg["samesite"],
    )
    return LoginResponse(
        username=username,
        authenticated=True,
        expires_in=int(cookie_cfg["max_age"]),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
)
async def logout(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """登出。清除会话 Cookie。

    该端点是公开、幂等接口：
    - 不要求已认证（require_admin 移除）；未登录调用也返回 200；
    - 总是尝试清除会话 Cookie（即使无 Cookie 也安全）；
    - 不调用 LoginRateLimiter，不受登录限流影响；
    - 不记录任何凭据/Token 信息。
    """
    cookie_cfg = cookie_settings(settings)
    response.delete_cookie(
        key=cookie_cfg["key"],
        path=cookie_cfg["path"],
        secure=cookie_cfg["secure"],
        httponly=cookie_cfg["httponly"],
        samesite=cookie_cfg["samesite"],
    )
    return {"authenticated": False}


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    responses={
        200: {"description": "Authenticated"},
        401: {"description": "Not authenticated"},
    },
)
async def me(
    username: Annotated[str | None, Depends(maybe_current_admin)],
) -> CurrentUserResponse:
    """当前登录状态。未登录返回 401。"""
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unauthenticated", "message": "Not authenticated"},
        )
    return CurrentUserResponse(username=username, authenticated=True)


# --- 内部：日志脱敏辅助 ---


def _ip_hash_for_log(limiter, ip: str) -> str:
    """日志中记录 IP 的不可逆哈希，避免直接记录 IP。"""
    from app.services.login_rate_limiter import DIM_IP, hash_dimension_key

    if not ip:
        return "none"
    # 直接复用 limiter 的内部盐；不在日志中暴露盐
    return hash_dimension_key(DIM_IP, ip, limiter._salt)[:12]  # noqa: SLF001


def _user_hash_for_log(limiter, username: str) -> str:
    """日志中记录用户名的不可逆哈希，避免泄露管理员用户名。"""
    from app.services.login_rate_limiter import DIM_USERNAME, hash_dimension_key, normalize_username

    norm = normalize_username(username)
    if not norm:
        return "none"
    return hash_dimension_key(DIM_USERNAME, norm, limiter._salt)[:12]  # noqa: SLF001
