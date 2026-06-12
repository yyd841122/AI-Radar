"""AI Hot Radar - Notification Configuration Provider

从 SystemSetting 表读取运行时配置，支持以下优先级：
1. SystemSetting 中存在有效配置时优先使用
2. 数据库没有配置时回退环境变量
3. 敏感字段为空时不覆盖环境变量
4. 配置更新后立即生效（无缓存）
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.repositories.system_setting import (
    EMAIL_ENABLED,
    EMAIL_FROM_EMAIL,
    EMAIL_FROM_NAME,
    EMAIL_HOST,
    EMAIL_MAX_RETRIES,
    EMAIL_PASSWORD,
    EMAIL_PORT,
    EMAIL_TIMEOUT,
    EMAIL_USE_TLS,
    EMAIL_USERNAME,
    FEISHU_ENABLED,
    FEISHU_MAX_RETRIES,
    FEISHU_TIMEOUT,
    FEISHU_WEBHOOK_SECRET,
    FEISHU_WEBHOOK_URL,
    SystemSettingRepository,
)

logger = logging.getLogger(__name__)


@dataclass
class FeishuRuntimeConfig:
    """飞书运行时配置。"""
    enabled: bool
    webhook_url: str
    webhook_secret: str
    timeout_seconds: int
    max_retries: int


@dataclass
class EmailRuntimeConfig:
    """邮件运行时配置。"""
    enabled: bool
    host: str
    port: int
    username: str
    password: str
    from_email: str
    from_name: str
    use_tls: bool
    timeout_seconds: int


class NotificationConfigProvider:
    """通知配置提供者。

    从 SystemSetting 表读取运行时配置，支持优先级回退。
    每次调用都从数据库读取，确保配置更新后立即生效。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self._repo = SystemSettingRepository(session)
        self._settings = get_settings()

    def _parse_bool(self, value: str | None, default: bool = False) -> bool:
        """解析布尔值。"""
        if value is None:
            return default
        return value.lower() in ("true", "1", "yes")

    def _parse_int(self, value: str | None, default: int = 0) -> int:
        """解析整数。"""
        if value is None:
            return default
        try:
            return int(value)
        except (ValueError, TypeError):
            return default

    async def get_feishu_config(self) -> FeishuRuntimeConfig:
        """获取飞书运行时配置。

        优先级：
        1. SystemSetting 中的配置
        2. 环境变量（回退）
        """
        # 从数据库读取配置
        db_settings = await self._repo.get_by_keys([
            FEISHU_ENABLED,
            FEISHU_WEBHOOK_URL,
            FEISHU_WEBHOOK_SECRET,
            FEISHU_TIMEOUT,
            FEISHU_MAX_RETRIES,
        ])
        db_map = {s.key: s.value for s in db_settings.values()}

        # 获取数据库值
        db_webhook_url = db_map.get(FEISHU_WEBHOOK_URL, "")
        db_webhook_secret = db_map.get(FEISHU_WEBHOOK_SECRET, "")
        db_enabled = self._parse_bool(db_map.get(FEISHU_ENABLED))
        db_timeout = self._parse_int(db_map.get(FEISHU_TIMEOUT), -1)
        db_max_retries = self._parse_int(db_map.get(FEISHU_MAX_RETRIES), -1)

        # 获取环境变量值
        env_webhook_url = self._settings.FEISHU_WEBHOOK_URL
        env_webhook_secret = self._settings.FEISHU_WEBHOOK_SECRET
        env_timeout = self._settings.FEISHU_TIMEOUT_SECONDS
        env_max_retries = self._settings.FEISHU_MAX_RETRIES

        # 优先级：数据库 > 环境变量
        # 对于 URL：如果数据库有有效值则使用，否则使用环境变量
        final_webhook_url = db_webhook_url.strip() if db_webhook_url.strip() else env_webhook_url

        # 对于密钥：如果数据库有非空非占位符值则使用，否则使用环境变量
        final_webhook_secret = (
            db_webhook_secret
            if db_webhook_secret and db_webhook_secret != "***MASKED***"
            else env_webhook_secret
        )

        # 对于开关：优先使用数据库值，如果数据库没有明确设置则使用环境变量
        # 注意：环境变量 EMAIL_ENABLED 默认是 False，所以需要特别处理
        final_enabled = db_enabled if db_webhook_url.strip() else False

        # 如果数据库有明确设置 enabled，使用它
        if db_map.get(FEISHU_ENABLED) is not None:
            final_enabled = db_enabled

        # 对于数值参数：如果数据库有有效值则使用，否则使用环境变量
        final_timeout = db_timeout if db_timeout >= 0 else env_timeout
        final_max_retries = db_max_retries if db_max_retries >= 0 else env_max_retries

        return FeishuRuntimeConfig(
            enabled=final_enabled,
            webhook_url=final_webhook_url,
            webhook_secret=final_webhook_secret,
            timeout_seconds=final_timeout,
            max_retries=final_max_retries,
        )

    async def get_email_config(self) -> EmailRuntimeConfig:
        """获取邮件运行时配置。

        优先级：
        1. SystemSetting 中的配置
        2. 环境变量（回退）
        """
        # 从数据库读取配置
        db_settings = await self._repo.get_by_keys([
            EMAIL_ENABLED,
            EMAIL_HOST,
            EMAIL_PORT,
            EMAIL_USERNAME,
            EMAIL_PASSWORD,
            EMAIL_FROM_EMAIL,
            EMAIL_FROM_NAME,
            EMAIL_USE_TLS,
            EMAIL_TIMEOUT,
        ])
        db_map = {s.key: s.value for s in db_settings.values()}

        # 获取数据库值
        db_host = db_map.get(EMAIL_HOST, "")
        db_port = self._parse_int(db_map.get(EMAIL_PORT), -1)
        db_username = db_map.get(EMAIL_USERNAME, "")
        db_password = db_map.get(EMAIL_PASSWORD, "")
        db_from_email = db_map.get(EMAIL_FROM_EMAIL, "")
        db_from_name = db_map.get(EMAIL_FROM_NAME, "")
        db_use_tls = self._parse_bool(db_map.get(EMAIL_USE_TLS), True)
        db_timeout = self._parse_int(db_map.get(EMAIL_TIMEOUT), -1)
        db_enabled = self._parse_bool(db_map.get(EMAIL_ENABLED))

        # 获取环境变量值
        env_enabled = self._settings.EMAIL_ENABLED
        env_host = self._settings.EMAIL_HOST
        env_port = self._settings.EMAIL_PORT
        env_username = self._settings.EMAIL_USERNAME
        env_password = self._settings.EMAIL_PASSWORD
        env_from_email = self._settings.EMAIL_FROM_EMAIL
        env_from_name = self._settings.EMAIL_FROM_NAME
        env_use_tls = self._settings.EMAIL_USE_TLS
        env_timeout = self._settings.EMAIL_TIMEOUT_SECONDS

        # 优先级：数据库 > 环境变量
        # 对于主机：如果数据库有有效值则使用
        final_host = db_host.strip() if db_host.strip() else env_host

        # 对于密码：如果数据库有非空非占位符值则使用，否则使用环境变量
        final_password = (
            db_password
            if db_password and db_password != "***MASKED***"
            else env_password
        )

        # 对于端口：如果数据库有有效值则使用
        final_port = db_port if db_port > 0 else env_port

        # 对于其他字符串参数：如果数据库有值则使用
        final_username = db_username if db_username.strip() else env_username
        final_from_email = db_from_email if db_from_email.strip() else env_from_email
        final_from_name = db_from_name if db_from_name.strip() else env_from_name

        # 对于布尔值：优先使用数据库值
        final_use_tls = db_use_tls if db_map.get(EMAIL_USE_TLS) is not None else env_use_tls

        # 对于超时：如果数据库有有效值则使用
        final_timeout = db_timeout if db_timeout > 0 else env_timeout

        #启用状态：如果数据库有配置且 host 有值，则启用
        final_enabled = db_enabled if db_host.strip() else env_enabled
        if db_map.get(EMAIL_ENABLED) is not None:
            final_enabled = db_enabled

        return EmailRuntimeConfig(
            enabled=final_enabled,
            host=final_host,
            port=final_port,
            username=final_username,
            password=final_password,
            from_email=final_from_email,
            from_name=final_from_name,
            use_tls=final_use_tls,
            timeout_seconds=final_timeout,
        )

    def create_feishu_client(self, config: FeishuRuntimeConfig) -> "FeishuClient":
        """从配置创建飞书客户端。"""
        from app.services.feishu_notifier import FeishuClient
        return FeishuClient(
            webhook_url=config.webhook_url or None,
            webhook_secret=config.webhook_secret or None,
            timeout=config.timeout_seconds,
            max_retries=config.max_retries,
        )

    def create_email_client(self, config: EmailRuntimeConfig) -> "EmailClient":
        """从配置创建邮件客户端。"""
        from app.services.email_notifier import EmailClient
        return EmailClient(
            host=config.host or None,
            port=config.port,
            username=config.username or None,
            password=config.password or None,
            from_email=config.from_email or None,
            from_name=config.from_name or None,
            use_tls=config.use_tls,
            timeout=config.timeout_seconds,
        )