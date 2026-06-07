"""AI Hot Radar - Source Adapter 异常

所有异常继承 AppError，遵循项目统一异常模式。
detail 参数不写入 message，防止泄露 API Key 或原始响应。
"""

from app.core.exceptions import AppError


class SourceNotConfiguredError(AppError):
    """数据源未配置（如缺少 API Key）。"""

    def __init__(self, source_code: str = ""):
        msg = f"Source '{source_code}' is not configured" if source_code else "Source not configured"
        super().__init__(code="source_not_configured", message=msg)


class SourceAuthFailedError(AppError):
    """数据源认证失败。"""

    def __init__(self, source_code: str = ""):
        msg = f"Authentication failed for source '{source_code}'" if source_code else "Source authentication failed"
        super().__init__(code="source_auth_failed", message=msg)


class SourceRateLimitedError(AppError):
    """数据源限流。"""

    def __init__(self, source_code: str = "", retry_after: int | None = None):
        msg = f"Rate limited by source '{source_code}'" if source_code else "Source rate limited"
        super().__init__(code="source_rate_limited", message=msg)
        self.retry_after = retry_after


class SourceTimeoutError(AppError):
    """数据源请求超时。"""

    def __init__(self, source_code: str = ""):
        msg = f"Request to source '{source_code}' timed out" if source_code else "Source request timed out"
        super().__init__(code="source_timeout", message=msg)


class SourceRequestFailedError(AppError):
    """数据源请求失败。

    注意：detail 参数不写入 message，防止泄露原始响应内容。
    """

    def __init__(self, source_code: str = "", status_code: int | None = None, detail: str = ""):
        if status_code:
            msg = f"Request to source '{source_code}' failed (status={status_code})"
        elif source_code:
            msg = f"Request to source '{source_code}' failed"
        else:
            msg = "Source request failed"
        super().__init__(code="source_request_failed", message=msg)


class SourceInvalidResponseError(AppError):
    """数据源响应无法解析。"""

    def __init__(self, source_code: str = ""):
        msg = f"Invalid response from source '{source_code}'" if source_code else "Invalid source response"
        super().__init__(code="source_invalid_response", message=msg)


class SourceNormalizationFailedError(AppError):
    """数据源内容标准化失败。

    注意：detail 参数不写入 message，防止泄露原始数据。
    """

    def __init__(self, source_code: str = "", detail: str = ""):
        msg = f"Normalization failed for source '{source_code}'" if source_code else "Source normalization failed"
        super().__init__(code="source_normalization_failed", message=msg)
