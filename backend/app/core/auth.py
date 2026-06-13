"""AI Hot Radar - 单管理员认证模块

设计原则：
- 单用户管理后台，仅一个管理员账号（环境变量配置）。
- 登录成功后下发 HttpOnly + SameSite=Lax 的会话 Cookie。
- Cookie 内是签名 JWT，签名密钥从配置读取。
- 所有受保护路由通过 Depends(require_admin) 校验。
- 启动时拒绝弱默认 Secret 启动（生产环境）。

依赖的外部库：
- PyJWT：签名 JWT
- bcrypt：密码哈希（passlib 1.7.x 与 bcrypt>=4.x 兼容性差，直接使用 bcrypt）
"""

from __future__ import annotations

import hmac
import logging
from typing import Annotated, Any

import bcrypt
import jwt
from fastapi import Cookie, Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

# bcrypt 单次接受的最大明文密码长度（字节）
_BCRYPT_MAX_PASSWORD_BYTES = 72

# 启动拒绝使用的弱默认 Secret 占位
_FORBIDDEN_SECRETS = {"", "change-me", "changeme", "secret", "default", "dev", "development"}

# 默认占位密码哈希（仅用于占位，启动校验会拒绝）
_DEV_PLACEHOLDER_HASH_PREFIX = "dev-only"


def _is_production(settings: Settings) -> bool:
    return settings.APP_ENV.lower() in {"production", "prod"}


def _build_session_secret(settings: Settings) -> str:
    """获取会话签名 Secret。

    优先级：环境变量 -> 派生值（仅开发环境）。
    """
    if settings.AUTH_JWT_SECRET:
        return settings.AUTH_JWT_SECRET
    if _is_production(settings):
        # 已在 validate_auth_configuration 中拦截，这里仅兜底
        return ""
    # 开发环境：基于应用名 + 环境派生一个非空 Secret。
    # 注意：开发重启会导致旧 Cookie 失效。
    return f"dev-only-{settings.APP_NAME}-{settings.APP_ENV}"


def validate_auth_configuration(settings: Settings) -> None:
    """启动时校验认证配置。

    规则：
    - 生产环境：必须显式提供 AUTH_JWT_SECRET 且不得为弱默认；必须显式提供 ADMIN_PASSWORD_HASH。
    - 开发环境：缺省 Secret/Hash 给出明确告警日志但允许启动，方便本地开发。
    """
    secret = (settings.AUTH_JWT_SECRET or "").strip()
    pwd_hash = (settings.ADMIN_PASSWORD_HASH or "").strip()
    username = (settings.ADMIN_USERNAME or "").strip()

    if not username:
        raise RuntimeError("ADMIN_USERNAME must be configured")

    if _is_production(settings):
        if not secret or secret.lower() in _FORBIDDEN_SECRETS:
            raise RuntimeError(
                "AUTH_JWT_SECRET must be set to a strong value in production"
            )
        if len(secret) < 32:
            raise RuntimeError(
                "AUTH_JWT_SECRET must be at least 32 characters in production"
            )
        if not pwd_hash or pwd_hash.startswith(_DEV_PLACEHOLDER_HASH_PREFIX):
            raise RuntimeError(
                "ADMIN_PASSWORD_HASH must be set to a real bcrypt hash in production"
            )
        if not pwd_hash.startswith(("$2a$", "$2b$", "$2y$")):
            raise RuntimeError(
                "ADMIN_PASSWORD_HASH must be a valid bcrypt hash"
            )
    else:
        if not secret:
            logger.warning(
                "AUTH_JWT_SECRET not set; using derived dev secret. "
                "Sessions will not survive restart."
            )
        elif secret.lower() in _FORBIDDEN_SECRETS:
            logger.warning(
                "AUTH_JWT_SECRET is set to a weak default. "
                "Override it in .env for any non-development use."
            )
        if not pwd_hash:
            logger.warning(
                "ADMIN_PASSWORD_HASH not set; default dev password is in use. "
                "Generate a hash via `python -m app.scripts.hash_password`."
            )


# --- 密码哈希 ---


def _to_bytes(text: str) -> bytes:
    """UTF-8 编码，bcrypt 限制不超过 72 字节。"""
    raw = text.encode("utf-8")
    if len(raw) > _BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError(
            f"password exceeds bcrypt's {_BCRYPT_MAX_PASSWORD_BYTES}-byte limit"
        )
    return raw


def hash_password(plain: str) -> str:
    """对明文密码进行 bcrypt 哈希。"""
    if not plain or len(plain) < 8:
        raise ValueError("password must be at least 8 characters")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(_to_bytes(plain), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文密码与 bcrypt 哈希是否匹配。"""
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(_to_bytes(plain), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --- JWT 会话 ---


def _now() -> int:
    import time
    return int(time.time())


def create_session_token(
    settings: Settings,
    subject: str,
    max_age_seconds: int | None = None,
) -> str:
    """签发会话 Token。"""
    secret = _build_session_secret(settings)
    if not secret:
        raise RuntimeError("session secret is not configured")
    algorithm = settings.AUTH_JWT_ALGORITHM or "HS256"
    if algorithm.lower() == "none":
        raise RuntimeError("'none' algorithm is not allowed")
    now = _now()
    max_age = max_age_seconds if max_age_seconds is not None else settings.AUTH_SESSION_MAX_AGE_SECONDS
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + int(max_age),
        "typ": "session",
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


class AuthError(HTTPException):
    """认证相关 HTTP 异常，统一返回 401。"""

    def __init__(self, detail_code: str = "unauthorized", message: str = "Unauthorized") -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": detail_code, "message": message},
        )


def _decode_session_token(settings: Settings, token: str) -> dict[str, Any]:
    """解码并校验会话 Token。

    校验项：签名、过期时间、算法（必须 HS256）、subject 存在。
    """
    secret = _build_session_secret(settings)
    if not secret:
        raise AuthError("auth_not_configured", "Authentication is not configured")
    algorithm = settings.AUTH_JWT_ALGORITHM or "HS256"
    if algorithm.lower() == "none":
        raise AuthError("auth_invalid_algorithm", "Invalid algorithm")
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            secret,
            algorithms=[algorithm],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("token_expired", "Token has expired") from exc
    except jwt.InvalidTokenError as exc:
        # 签名错误、解码错误、payload 缺字段等
        raise AuthError("token_invalid", "Invalid token") from exc
    if payload.get("typ") != "session":
        raise AuthError("token_invalid", "Invalid token type")
    return payload


# --- Cookie 工具 ---


def cookie_settings(settings: Settings) -> dict[str, Any]:
    """生成 Cookie 设置。

    Secure: 生产环境 True，开发环境 False（允许 http://localhost）。
    """
    return {
        "key": settings.AUTH_COOKIE_NAME,
        "httponly": True,
        "secure": _is_production(settings),
        "samesite": (settings.AUTH_COOKIE_SAMESITE or "lax").lower(),
        "path": "/",
        "max_age": settings.AUTH_SESSION_MAX_AGE_SECONDS,
    }


# --- 依赖：受保护路由 ---


async def require_admin(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    """FastAPI 依赖：从 Cookie 校验管理员身份，返回管理员用户名。"""
    cookie_name = settings.AUTH_COOKIE_NAME
    token = request.cookies.get(cookie_name)
    if not token:
        raise AuthError("missing_credentials", "Authentication required")
    payload = _decode_session_token(settings, token)
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject:
        raise AuthError("token_invalid_subject", "Invalid subject")
    # 防止用户名变更后旧 Token 仍然有效
    if subject != settings.ADMIN_USERNAME:
        raise AuthError("token_subject_mismatch", "Token subject does not match current admin")
    return subject


async def maybe_current_admin(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> str | None:
    """可选依赖：返回当前登录用户名（未登录返回 None）。

    用于 /api/auth/me 这类需要区分已登录 / 未登录的接口。
    """
    token = request.cookies.get(settings.AUTH_COOKIE_NAME)
    if not token:
        return None
    try:
        payload = _decode_session_token(settings, token)
    except AuthError:
        return None
    subject = payload.get("sub")
    if not isinstance(subject, str) or subject != settings.ADMIN_USERNAME:
        return None
    return subject


# --- 登录凭据校验 ---


class InvalidCredentialsError(Exception):
    """用户名或密码错误。"""


def authenticate_admin(settings: Settings, username: str, password: str) -> str:
    """校验用户名与密码。成功返回用户名，失败抛 InvalidCredentialsError。

    使用 hmac.compare_digest 做常量时间比较，避免用户名枚举时的时序差异。
    """
    expected_user = (settings.ADMIN_USERNAME or "").strip()
    if not expected_user:
        raise InvalidCredentialsError("admin not configured")
    if not hmac.compare_digest(username or "", expected_user):
        raise InvalidCredentialsError("invalid credentials")
    if not password:
        raise InvalidCredentialsError("invalid credentials")
    pwd_hash = (settings.ADMIN_PASSWORD_HASH or "").strip()
    if not pwd_hash:
        raise InvalidCredentialsError("admin password not configured")
    if not verify_password(password, pwd_hash):
        raise InvalidCredentialsError("invalid credentials")
    return expected_user
