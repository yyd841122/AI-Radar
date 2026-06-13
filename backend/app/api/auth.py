"""AI Hot Radar - 认证 API Router

- POST /api/auth/login    登录
- POST /api/auth/logout   登出
- GET  /api/auth/me       当前登录状态
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.core.auth import (
    InvalidCredentialsError,
    authenticate_admin,
    cookie_settings,
    create_session_token,
    maybe_current_admin,
    require_admin,
)
from app.core.config import Settings, get_settings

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
    },
)
async def login(
    body: LoginRequest,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """管理员登录。

    成功后通过 HttpOnly + SameSite Cookie 颁发 JWT 会话。
    """
    try:
        username = authenticate_admin(settings, body.username, body.password)
    except InvalidCredentialsError as exc:
        # 统一 401 文案，避免泄露用户名/密码错误类型
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Invalid username or password"},
        ) from exc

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
    _admin: Annotated[str, Depends(require_admin)],
) -> dict[str, Any]:
    """登出。清除会话 Cookie。"""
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
