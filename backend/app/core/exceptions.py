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


class DatabaseConflictError(AppError):
    """数据库冲突"""

    def __init__(self, message: str = "Database conflict"):
        super().__init__(code="database_conflict", message=message)


class DatabaseError(AppError):
    """数据库内部错误"""

    def __init__(self, message: str = "Internal database error"):
        super().__init__(code="database_error", message=message)
