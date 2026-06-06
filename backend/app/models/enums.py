"""AI Hot Radar - 数据库枚举类型

使用 Python Enum + SQLAlchemy String 映射，确保 SQLite 与 PostgreSQL 迁移兼容。
不依赖数据库原生 ENUM 类型。
"""

import enum


class MonitoringMode(enum.StrEnum):
    """订阅监控模式"""

    EXACT_MONITORING = "exact_monitoring"
    DOMAIN_DISCOVERY = "domain_discovery"


class ScanStatus(enum.StrEnum):
    """扫描任务状态"""

    PENDING = "pending"
    RUNNING = "running"
    PARTIAL_SUCCESS = "partial_success"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TriggerType(enum.StrEnum):
    """扫描触发类型"""

    SCHEDULED = "scheduled"
    MANUAL = "manual"


class SourceType(enum.StrEnum):
    """数据源类型"""

    SOCIAL = "social"
    FORUM = "forum"
    BLOG = "blog"
    CODE = "code"
    SEARCH = "search"
    NEWS = "news"


class VerificationStatus(enum.StrEnum):
    """热点验证状态"""

    CONFIRMED = "confirmed"
    LIKELY_TRUE = "likely_true"
    NEEDS_VERIFICATION = "needs_verification"
    SUSPICIOUS = "suspicious"


class TrendStatus(enum.StrEnum):
    """热点趋势状态"""

    NEW = "new"
    RISING = "rising"
    STABLE = "stable"
    DECLINING = "declining"


class NotificationChannel(enum.StrEnum):
    """通知渠道"""

    FEISHU_BOT = "feishu_bot"
    EMAIL = "email"


class DeliveryType(enum.StrEnum):
    """通知投递类型"""

    IMMEDIATE = "immediate"
    SCHEDULED = "scheduled"
    HYBRID = "hybrid"


class NotificationDeliveryStatus(enum.StrEnum):
    """通知投递状态"""

    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class ReportType(enum.StrEnum):
    """报告类型"""

    DAILY = "daily"
    MORNING = "morning"
    EVENING = "evening"
    WINDOW_SUMMARY = "window_summary"


class SortMode(enum.StrEnum):
    """排序模式"""

    PRIORITY = "priority"
    NEWEST = "newest"
    HEAT = "heat"
    CONFIDENCE = "confidence"
    RELEVANCE = "relevance"
    RISING = "rising"
    OFFICIAL_FIRST = "official_first"


class RelationshipType(enum.StrEnum):
    """热点-原始内容关系类型"""

    URL_MATCH = "url_match"
    TITLE_SIMILARITY = "title_similarity"
    ENTITY_OVERLAP = "entity_overlap"
    RETWEET = "retweet"
    QUOTE = "quote"
    REFERENCE = "reference"


class ScanSourceStatus(enum.StrEnum):
    """单数据源扫描状态"""

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
