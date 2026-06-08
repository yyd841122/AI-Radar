"""AI Hot Radar - 扫描编排领域异常"""

from app.core.exceptions import AppError


class SubscriptionDisabledError(AppError):
    """订阅已禁用"""

    def __init__(self, subscription_id: str = ""):
        msg = f"Subscription '{subscription_id}' is disabled"
        super().__init__(code="subscription_disabled", message=msg)


class ActiveSearchStrategyRequiredError(AppError):
    """需要 active SearchStrategy"""

    def __init__(self, subscription_id: str = ""):
        msg = f"No active search strategy for subscription '{subscription_id}'"
        super().__init__(code="active_search_strategy_required", message=msg)


class NoAvailableSourcesError(AppError):
    """没有可用的数据源"""

    def __init__(self, subscription_id: str = ""):
        msg = f"No available data sources for subscription '{subscription_id}'"
        super().__init__(code="no_available_sources", message=msg)


class ScanInProgressError(AppError):
    """扫描正在进行中"""

    def __init__(self, subscription_id: str = ""):
        msg = f"Scan already in progress for subscription '{subscription_id}'"
        super().__init__(code="scan_in_progress", message=msg)


class ScanRunNotFoundError(AppError):
    """ScanRun 不存在"""

    def __init__(self, scan_run_id: str = ""):
        msg = f"Scan run '{scan_run_id}' not found"
        super().__init__(code="scan_run_not_found", message=msg)
