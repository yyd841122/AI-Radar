"""AI Hot Radar - SystemSetting Repository

SystemSetting 表的 CRUD 操作。
"""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.system_setting import SystemSetting

logger = logging.getLogger(__name__)

# 配置键名
FEISHU_WEBHOOK_URL = "feishu_webhook_url"
FEISHU_WEBHOOK_SECRET = "feishu_webhook_secret"
FEISHU_TIMEOUT = "feishu_timeout_seconds"
FEISHU_MAX_RETRIES = "feishu_max_retries"
FEISHU_ENABLED = "feishu_enabled"

EMAIL_HOST = "email_host"
EMAIL_PORT = "email_port"
EMAIL_USERNAME = "email_username"
EMAIL_PASSWORD = "email_password"
EMAIL_FROM_EMAIL = "email_from_email"
EMAIL_FROM_NAME = "email_from_name"
EMAIL_USE_TLS = "email_use_tls"
EMAIL_TIMEOUT = "email_timeout_seconds"
EMAIL_MAX_RETRIES = "email_max_retries"
EMAIL_ENABLED = "email_enabled"

DAILY_REPORT_ENABLED = "daily_report_enabled"
DAILY_REPORT_SEND_TIME = "daily_report_send_time"
DAILY_REPORT_FEISHU_ENABLED = "daily_report_feishu_enabled"
DAILY_REPORT_EMAIL_ENABLED = "daily_report_email_enabled"
DAILY_REPORT_SEND_EMPTY = "daily_report_send_empty"

# 所有配置键（用于批量操作）
ALL_FEISHU_KEYS = [FEISHU_WEBHOOK_URL, FEISHU_WEBHOOK_SECRET, FEISHU_TIMEOUT, FEISHU_MAX_RETRIES, FEISHU_ENABLED]
ALL_EMAIL_KEYS = [EMAIL_HOST, EMAIL_PORT, EMAIL_USERNAME, EMAIL_PASSWORD, EMAIL_FROM_EMAIL, EMAIL_FROM_NAME, EMAIL_USE_TLS, EMAIL_TIMEOUT, EMAIL_ENABLED, EMAIL_MAX_RETRIES]
ALL_DAILY_REPORT_KEYS = [DAILY_REPORT_ENABLED, DAILY_REPORT_SEND_TIME, DAILY_REPORT_FEISHU_ENABLED, DAILY_REPORT_EMAIL_ENABLED, DAILY_REPORT_SEND_EMPTY]


class SystemSettingRepository:
    """SystemSetting 表的 CRUD 操作。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_key(self, key: str) -> SystemSetting | None:
        """根据 key 获取配置。"""
        stmt = select(SystemSetting).where(SystemSetting.key == key)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_keys(self, keys: list[str]) -> dict[str, SystemSetting]:
        """批量获取配置。"""
        stmt = select(SystemSetting).where(SystemSetting.key.in_(keys))
        result = await self.session.execute(stmt)
        return {s.key: s for s in result.scalars().all()}

    async def upsert(self, key: str, value: str | None, is_secret: bool = False, description: str | None = None) -> SystemSetting:
        """插入或更新配置。"""
        existing = await self.get_by_key(key)
        if existing:
            existing.value = value
            existing.is_secret = is_secret
            if description is not None:
                existing.description = description
            return existing

        setting = SystemSetting(key=key, value=value, is_secret=is_secret, description=description)
        self.session.add(setting)
        await self.session.flush()
        return setting

    async def delete_by_key(self, key: str) -> bool:
        """删除配置。"""
        setting = await self.get_by_key(key)
        if setting:
            await self.session.delete(setting)
            return True
        return False

    async def upsert_batch(self, settings: dict[str, tuple[str | None, bool]]) -> list[SystemSetting]:
        """批量插入或更新配置。

        Args:
            settings: dict[key, (value, is_secret)]

        Returns:
            更新后的配置列表
        """
        results = []
        for key, (value, is_secret) in settings.items():
            setting = await self.upsert(key, value, is_secret)
            results.append(setting)
        return results