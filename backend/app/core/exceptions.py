"""AI Hot Radar - 领域异常定义"""


class AppError(Exception):
    """应用层基础异常"""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class NotFoundError(AppError):
    """资源不存在"""

    def __init__(self, resource: str = "Resource", resource_id: str = ""):
        detail = f"{resource} not found" if not resource_id else f"{resource} '{resource_id}' not found"
        super().__init__(code=f"{resource.lower().replace(' ', '_')}_not_found", message=detail)


class SubscriptionNotFoundError(NotFoundError):
    def __init__(self, subscription_id: str = ""):
        super().__init__(resource="Subscription", resource_id=str(subscription_id))


class SearchStrategyNotFoundError(NotFoundError):
    def __init__(self, strategy_id: str = ""):
        super().__init__(resource="SearchStrategy", resource_id=str(strategy_id))


class ActiveSearchStrategyNotFoundError(AppError):
    """当前无 active 策略"""

    def __init__(self, subscription_id: str = ""):
        if subscription_id:
            msg = f"No active search strategy for subscription '{subscription_id}'"
        else:
            msg = "No active search strategy found"
        super().__init__(code="active_search_strategy_not_found", message=msg)


class DatabaseConflictError(AppError):
    """数据库冲突"""

    def __init__(self, message: str = "Database conflict"):
        super().__init__(code="database_conflict", message=message)


class DatabaseError(AppError):
    """数据库内部错误"""

    def __init__(self, message: str = "Internal database error"):
        super().__init__(code="database_error", message=message)


# --- OpenRouter / AI 异常 ---


class OpenRouterNotConfiguredError(AppError):
    """OpenRouter 未配置"""

    def __init__(self):
        super().__init__(code="openrouter_not_configured", message="OpenRouter API key is not configured")


class OpenRouterTimeoutError(AppError):
    """OpenRouter 超时"""

    def __init__(self):
        super().__init__(code="openrouter_timeout", message="OpenRouter request timed out")


class OpenRouterRateLimitedError(AppError):
    """OpenRouter 限流"""

    def __init__(self):
        super().__init__(code="openrouter_rate_limited", message="OpenRouter rate limit exceeded")


class OpenRouterAuthFailedError(AppError):
    """OpenRouter 认证失败"""

    def __init__(self):
        super().__init__(code="openrouter_auth_failed", message="OpenRouter authentication failed")


class OpenRouterRequestFailedError(AppError):
    """OpenRouter 请求失败"""

    def __init__(self, status_code: int = 0, detail: str = ""):
        msg = f"OpenRouter request failed (status={status_code})" if status_code else "OpenRouter request failed"
        if detail:
            msg = f"{msg}: {detail}"
        super().__init__(code="openrouter_request_failed", message=msg)


class AIInvalidStructuredOutputError(AppError):
    """AI 结构化输出无效"""

    def __init__(self, detail: str = "AI output validation failed"):
        super().__init__(code="ai_invalid_structured_output", message=detail)


class AIOutputTooLargeError(AppError):
    """AI 输出过大"""

    def __init__(self):
        super().__init__(code="ai_output_too_large", message="AI output exceeds maximum allowed size")


class SearchStrategyConflictError(AppError):
    """策略版本冲突"""

    def __init__(self, detail: str = "Search strategy conflict"):
        super().__init__(code="search_strategy_conflict", message=detail)
