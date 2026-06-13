"""AI Hot Radar - 测试认证辅助

提供统一的 auth fixture 与 helper，使得管理 API 测试都使用同一份登录流程，
避免各测试文件重复实现。

使用：
    from tests._auth import auth_headers

    async with AsyncClient(...) as client:
        # 未登录
        r = await client.get("/api/subscriptions")
        assert r.status_code == 401

        # 登录后
        r = await client.post("/api/auth/login", json={"username": ..., "password": ...})
        assert r.status_code == 200
        r = await client.get("/api/subscriptions")  # cookie 已带
"""

from __future__ import annotations

import os
import secrets

# 测试默认账号
TEST_ADMIN_USERNAME = os.environ.get("TEST_ADMIN_USERNAME", "admin")
# bcrypt 单次最多接受 72 字节密码
TEST_ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "test-admin-pw-1234")
# 测试默认 secret（必须够长）
TEST_AUTH_JWT_SECRET = os.environ.get(
    "TEST_AUTH_JWT_SECRET",
    "test-secret-must-be-at-least-32-characters-long-for-hs256",
)


def make_test_env_overrides() -> dict[str, str]:
    """测试启动前需要注入的环境变量。"""
    return {
        "ADMIN_USERNAME": TEST_ADMIN_USERNAME,
        "ADMIN_PASSWORD_HASH": _hash_for_default(),
        "AUTH_JWT_SECRET": TEST_AUTH_JWT_SECRET,
        "AUTH_JWT_ALGORITHM": "HS256",
        "AUTH_SESSION_MAX_AGE_SECONDS": "3600",
        "AUTH_COOKIE_NAME": "ai_radar_session",
        "AUTH_COOKIE_SAMESITE": "lax",
    }


_HASH_CACHE: str | None = None


def _hash_for_default() -> str:
    """懒生成默认测试密码的 bcrypt 哈希（避免 import 时阻塞）。"""
    global _HASH_CACHE
    if _HASH_CACHE is None:
        from app.core.auth import hash_password
        _HASH_CACHE = hash_password(TEST_ADMIN_PASSWORD)
    return _HASH_CACHE


def reset_hash_cache() -> None:
    """测试中如果修改密码，可调用此函数重置。"""
    global _HASH_CACHE
    _HASH_CACHE = None


def get_test_hash() -> str:
    """导出当前默认测试密码的哈希，供按需引用。"""
    return _hash_for_default()


def new_test_password() -> str:
    """生成一个测试用的随机密码（用于个别测试改密场景）。"""
    return secrets.token_urlsafe(16)
