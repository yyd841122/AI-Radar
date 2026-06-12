"""AI Hot Radar - Settings API Routes

通知配置相关的 API 端点。
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.repositories.system_setting import (
    SystemSettingRepository,
    ALL_DAILY_REPORT_KEYS,
    ALL_EMAIL_KEYS,
    ALL_FEISHU_KEYS,
    DAILY_REPORT_EMAIL_ENABLED,
    DAILY_REPORT_ENABLED,
    DAILY_REPORT_FEISHU_ENABLED,
    DAILY_REPORT_SEND_EMPTY,
    DAILY_REPORT_SEND_TIME,
    EMAIL_ENABLED,
    EMAIL_FROM_EMAIL,
    EMAIL_FROM_NAME,
    EMAIL_HOST,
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
)
from app.schemas.settings import (
    DailyReportConfig,
    EmailConfig,
    EmailConfigMasked,
    FeishuConfig,
    FeishuConfigMasked,
    NotificationSettingsMaskedResponse,
    NotificationSettingsResponse,
    NotificationSettingsUpdateRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _parse_bool(value: str | None) -> bool:
    """解析布尔值。"""
    if value is None:
        return False
    return value.lower() in ("true", "1", "yes")


def _parse_int(value: str | None, default: int = 0) -> int:
    """解析整数。"""
    if value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


async def _load_notification_settings(repo: SystemSettingRepository) -> dict[str, Any]:
    """从数据库加载通知配置。"""
    # 批量加载所有配置
    all_keys = ALL_FEISHU_KEYS + ALL_EMAIL_KEYS + ALL_DAILY_REPORT_KEYS
    settings = await repo.get_by_keys(all_keys)
    settings_map = {s.key: s.value for s in settings.values()}

    # 构建飞书配置
    feishu = FeishuConfig(
        enabled=_parse_bool(settings_map.get(FEISHU_ENABLED)),
        webhook_url=settings_map.get(FEISHU_WEBHOOK_URL, ""),
        webhook_secret=settings_map.get(FEISHU_WEBHOOK_SECRET, ""),
        timeout_seconds=_parse_int(settings_map.get(FEISHU_TIMEOUT), 10),
        max_retries=_parse_int(settings_map.get(FEISHU_MAX_RETRIES), 2),
    )

    # 构建邮件配置
    email = EmailConfig(
        enabled=_parse_bool(settings_map.get(EMAIL_ENABLED)),
        host=settings_map.get(EMAIL_HOST, ""),
        port=_parse_int(settings_map.get(EMAIL_PORT), 587),
        username=settings_map.get(EMAIL_USERNAME, ""),
        password=settings_map.get(EMAIL_PASSWORD, ""),
        from_email=settings_map.get(EMAIL_FROM_EMAIL, ""),
        from_name=settings_map.get(EMAIL_FROM_NAME, "AI Hot Radar"),
        use_tls=_parse_bool(settings_map.get(EMAIL_USE_TLS)),
        timeout_seconds=_parse_int(settings_map.get(EMAIL_TIMEOUT), 10),
    )

    # 构建日报配置
    daily_report = DailyReportConfig(
        enabled=_parse_bool(settings_map.get(DAILY_REPORT_ENABLED)),
        send_time=settings_map.get(DAILY_REPORT_SEND_TIME, "08:00"),
        feishu_enabled=_parse_bool(settings_map.get(DAILY_REPORT_FEISHU_ENABLED)),
        email_enabled=_parse_bool(settings_map.get(DAILY_REPORT_EMAIL_ENABLED)),
        send_empty_report=_parse_bool(settings_map.get(DAILY_REPORT_SEND_EMPTY)),
    )

    return {
        "feishu": feishu,
        "email": email,
        "daily_report": daily_report,
    }


async def _save_notification_settings(
    repo: SystemSettingRepository,
    feishu: FeishuConfig | None,
    email: EmailConfig | None,
    daily_report: DailyReportConfig | None,
) -> dict[str, Any]:
    """保存通知配置到数据库。"""
    updates = {}

    if feishu is not None:
        updates[FEISHU_WEBHOOK_URL] = (feishu.webhook_url, False)
        # 仅在非空且非占位符时更新密钥
        if feishu.webhook_secret and feishu.webhook_secret != "***MASKED***":
            updates[FEISHU_WEBHOOK_SECRET] = (feishu.webhook_secret, True)
        updates[FEISHU_TIMEOUT] = (str(feishu.timeout_seconds), False)
        updates[FEISHU_MAX_RETRIES] = (str(feishu.max_retries), False)
        updates[FEISHU_ENABLED] = ("true" if feishu.enabled else "false", False)

    if email is not None:
        updates[EMAIL_HOST] = (email.host, False)
        updates[EMAIL_PORT] = (str(email.port), False)
        updates[EMAIL_USERNAME] = (email.username, False)
        # 仅在非空且非占位符时更新密码
        if email.password and email.password != "***MASKED***":
            updates[EMAIL_PASSWORD] = (email.password, True)
        updates[EMAIL_FROM_EMAIL] = (email.from_email, False)
        updates[EMAIL_FROM_NAME] = (email.from_name, False)
        updates[EMAIL_USE_TLS] = ("true" if email.use_tls else "false", False)
        updates[EMAIL_TIMEOUT] = (str(email.timeout_seconds), False)
        updates[EMAIL_ENABLED] = ("true" if email.enabled else "false", False)

    if daily_report is not None:
        updates[DAILY_REPORT_ENABLED] = ("true" if daily_report.enabled else "false", False)
        updates[DAILY_REPORT_SEND_TIME] = (daily_report.send_time, False)
        updates[DAILY_REPORT_FEISHU_ENABLED] = ("true" if daily_report.feishu_enabled else "false", False)
        updates[DAILY_REPORT_EMAIL_ENABLED] = ("true" if daily_report.email_enabled else "false", False)
        updates[DAILY_REPORT_SEND_EMPTY] = ("true" if daily_report.send_empty_report else "false", False)

    if updates:
        await repo.upsert_batch(updates)

    return await _load_notification_settings(repo)


@router.get("/notifications", response_model=NotificationSettingsMaskedResponse)
async def get_notification_settings(
    session: AsyncSession = Depends(get_db),
) -> NotificationSettingsMaskedResponse:
    """获取通知配置（敏感字段脱敏）。"""
    repo = SystemSettingRepository(session)
    settings = await _load_notification_settings(repo)

    # 脱敏处理
    feishu_masked = FeishuConfigMasked(
        enabled=settings["feishu"].enabled,
        webhook_url=settings["feishu"].webhook_url if settings["feishu"].webhook_url else "",
        webhook_secret_masked="***MASKED***" if settings["feishu"].webhook_secret else "***MASKED***",
        timeout_seconds=settings["feishu"].timeout_seconds,
        max_retries=settings["feishu"].max_retries,
    )

    email_masked = EmailConfigMasked(
        enabled=settings["email"].enabled,
        host=settings["email"].host,
        port=settings["email"].port,
        username=settings["email"].username,
        password_masked="***MASKED***" if settings["email"].password else "***MASKED***",
        from_email=settings["email"].from_email,
        from_name=settings["email"].from_name,
        use_tls=settings["email"].use_tls,
        timeout_seconds=settings["email"].timeout_seconds,
    )

    return NotificationSettingsMaskedResponse(
        feishu=feishu_masked,
        email=email_masked,
        daily_report=settings["daily_report"],
    )


@router.put("/notifications", response_model=NotificationSettingsMaskedResponse)
async def update_notification_settings(
    request: NotificationSettingsUpdateRequest,
    session: AsyncSession = Depends(get_db),
) -> NotificationSettingsMaskedResponse:
    """更新通知配置（敏感字段脱敏返回）。"""
    repo = SystemSettingRepository(session)

    # 验证输入
    if request.feishu is not None:
        try:
            FeishuConfig.model_validate(request.feishu)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"飞书配置格式错误: {e}",
            )

    if request.email is not None:
        try:
            EmailConfig.model_validate(request.email)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"邮件配置格式错误: {e}",
            )

    if request.daily_report is not None:
        try:
            DailyReportConfig.model_validate(request.daily_report)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"日报配置格式错误: {e}",
            )

    # 保存配置
    settings = await _save_notification_settings(
        repo,
        feishu=request.feishu,
        email=request.email,
        daily_report=request.daily_report,
    )

    # 脱敏返回
    feishu_masked = FeishuConfigMasked(
        enabled=settings["feishu"].enabled,
        webhook_url=settings["feishu"].webhook_url if settings["feishu"].webhook_url else "",
        webhook_secret_masked="***MASKED***" if settings["feishu"].webhook_secret else "***MASKED***",
        timeout_seconds=settings["feishu"].timeout_seconds,
        max_retries=settings["feishu"].max_retries,
    )

    email_masked = EmailConfigMasked(
        enabled=settings["email"].enabled,
        host=settings["email"].host,
        port=settings["email"].port,
        username=settings["email"].username,
        password_masked="***MASKED***" if settings["email"].password else "***MASKED***",
        from_email=settings["email"].from_email,
        from_name=settings["email"].from_name,
        use_tls=settings["email"].use_tls,
        timeout_seconds=settings["email"].timeout_seconds,
    )

    return NotificationSettingsMaskedResponse(
        feishu=feishu_masked,
        email=email_masked,
        daily_report=settings["daily_report"],
    )