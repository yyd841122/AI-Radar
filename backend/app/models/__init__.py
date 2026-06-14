"""AI Hot Radar - Models package

导入顺序保证：先被引用的模型后导入（避免 ForwardRef 问题）。
所有模型在此汇总，供 Alembic 和应用代码统一引用。
"""

# 枚举类型（无依赖）
from app.models.api_usage_log import ApiUsageLog  # noqa: F401

# 基础模型（无外键依赖）
from app.models.data_source import DataSource  # noqa: F401
from app.models.enums import (  # noqa: F401
    DeliveryType,
    MonitoringMode,
    NotificationChannel,
    NotificationDeliveryStatus,
    RelationshipType,
    ReportType,
    ScanSourceStatus,
    ScanStatus,
    SortMode,
    SourceType,
    TrendStatus,
    TriggerType,
    VerificationStatus,
)
from app.models.hotspot_event import HotspotEvent  # noqa: F401
from app.models.hotspot_source import HotspotSource  # noqa: F401
from app.models.login_attempt import LoginAttempt  # noqa: F401
from app.models.match import SubscriptionMatch  # noqa: F401
from app.models.notification import NotificationDelivery, NotificationRule  # noqa: F401
from app.models.raw_content import RawContent  # noqa: F401
from app.models.report import Report  # noqa: F401
from app.models.scan_run import ScanRun, ScanSourceRun  # noqa: F401
from app.models.search_strategy import SearchStrategy  # noqa: F401
from app.models.source_cursor import SourceCursor  # noqa: F401

# 核心业务模型（按依赖顺序）
from app.models.subscription import Subscription  # noqa: F401
from app.models.system_setting import SystemSetting  # noqa: F401
