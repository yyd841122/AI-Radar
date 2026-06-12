"""AI Hot Radar - Settings API Schemas

通知配置相关的请求和响应模型。
"""

from datetime import time
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, HttpUrl, field_validator


class FeishuConfig(BaseModel):
    """飞书通知配置。"""

    enabled: bool = False
    webhook_url: str = Field(default="", max_length=500, description="飞书 Webhook URL")
    webhook_secret: str = Field(default="", max_length=200, description="飞书签名密钥")
    timeout_seconds: int = Field(default=10, ge=1, le=60, description="请求超时秒数")
    max_retries: int = Field(default=2, ge=0, le=5, description="最大重试次数")

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url(cls, v: str) -> str:
        if v and not v.startswith(("http://", "https://")):
            raise ValueError("飞书 Webhook URL 必须以 http:// 或 https:// 开头")
        return v.strip()


class EmailConfig(BaseModel):
    """邮件通知配置。"""

    enabled: bool = False
    host: str = Field(default="", max_length=200, description="SMTP 服务器地址")
    port: int = Field(default=587, ge=1, le=65535, description="SMTP 端口")
    username: str = Field(default="", max_length=200, description="SMTP 用户名")
    password: str = Field(default="", max_length=500, description="SMTP 密码")
    from_email: str = Field(default="", max_length=200, description="发件人邮箱")
    from_name: str = Field(default="AI Hot Radar", max_length=100, description="发件人名称")
    use_tls: bool = True
    timeout_seconds: int = Field(default=10, ge=1, le=60, description="连接超时秒数")

    @field_validator("from_email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if v and "@" not in v:
            raise ValueError("发件人邮箱格式不正确")
        return v.strip().lower()


class DailyReportConfig(BaseModel):
    """日报发送配置。"""

    enabled: bool = True
    send_time: str = Field(default="08:00", description="发送时间 HH:MM")
    feishu_enabled: bool = Field(default=True, description="飞书日报是否启用")
    email_enabled: bool = Field(default=False, description="邮件日报是否启用")
    send_empty_report: bool = Field(default=True, description="无热点时是否发送空日报")

    @field_validator("send_time")
    @classmethod
    def validate_send_time(cls, v: str) -> str:
        if v:
            try:
                parts = v.split(":")
                if len(parts) != 2:
                    raise ValueError()
                hour = int(parts[0])
                minute = int(parts[1])
                if not (0 <= hour <= 23 and 0 <= minute <= 59):
                    raise ValueError()
            except (ValueError, IndexError):
                raise ValueError("发送时间格式应为 HH:MM，如 08:00")
        return v


class NotificationSettingsResponse(BaseModel):
    """通知设置响应。"""

    feishu: FeishuConfig
    email: EmailConfig
    daily_report: DailyReportConfig

    model_config = {"from_attributes": True}


class NotificationSettingsUpdateRequest(BaseModel):
    """通知设置更新请求。"""

    feishu: FeishuConfig | None = None
    email: EmailConfig | None = None
    daily_report: DailyReportConfig | None = None


class FeishuConfigMasked(BaseModel):
    """飞书配置（敏感字段脱敏）。"""

    enabled: bool = False
    webhook_url: str = ""
    webhook_secret_masked: str = "***MASKED***"
    timeout_seconds: int = 10
    max_retries: int = 2

    model_config = {"from_attributes": True}


class EmailConfigMasked(BaseModel):
    """邮件配置（敏感字段脱敏）。"""

    enabled: bool = False
    host: str = ""
    port: int = 587
    username: str = ""
    password_masked: str = "***MASKED***"
    from_email: str = ""
    from_name: str = "AI Hot Radar"
    use_tls: bool = True
    timeout_seconds: int = 10

    model_config = {"from_attributes": True}


class NotificationSettingsMaskedResponse(BaseModel):
    """通知设置响应（敏感字段脱敏）。"""

    feishu: FeishuConfigMasked
    email: EmailConfigMasked
    daily_report: DailyReportConfig

    model_config = {"from_attributes": True}