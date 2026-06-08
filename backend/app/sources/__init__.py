"""AI Hot Radar - Data Sources Package

提供统一的数据源 Adapter 基础架构。
所有数据源（Twitter、HN、RSS 等）通过 SourceAdapter 接口统一访问。
"""

from app.sources.base import SourceAdapter
from app.sources.exceptions import (
    SourceAuthFailedError,
    SourceInvalidResponseError,
    SourceNormalizationFailedError,
    SourceNotConfiguredError,
    SourceRateLimitedError,
    SourceRequestFailedError,
    SourceTimeoutError,
)
from app.sources.hacker_news import HackerNewsAdapter  # noqa: F401 — trigger @register_adapter
from app.sources.normalization import (
    MAX_ITEMS_PER_BATCH,
    MAX_RAW_METADATA_BYTES,
    clean_text,
    normalize_url,
    truncate_raw_metadata,
    validate_batch_size,
    validate_engagement_metrics,
    validate_utc_datetime,
)
from app.sources.registry import clear_registry, get_adapter, list_registered, register_adapter
from app.sources.rss import RSSAdapter  # noqa: F401 — trigger @register_adapter
from app.sources.twitter_api_io import TwitterAPIIoAdapter  # noqa: F401 — trigger @register_adapter
from app.sources.types import (
    CursorInfo,
    FetchRequest,
    FetchResult,
    SearchStrategyInfo,
    SourceInfo,
    SourceItem,
)

__all__ = [
    # Base
    "SourceAdapter",
    # Types
    "SearchStrategyInfo",
    "SourceInfo",
    "CursorInfo",
    "FetchRequest",
    "SourceItem",
    "FetchResult",
    # Exceptions
    "SourceNotConfiguredError",
    "SourceAuthFailedError",
    "SourceRateLimitedError",
    "SourceTimeoutError",
    "SourceRequestFailedError",
    "SourceInvalidResponseError",
    "SourceNormalizationFailedError",
    # Normalization
    "normalize_url",
    "clean_text",
    "validate_utc_datetime",
    "validate_engagement_metrics",
    "truncate_raw_metadata",
    "validate_batch_size",
    "MAX_ITEMS_PER_BATCH",
    "MAX_RAW_METADATA_BYTES",
    # Registry
    "register_adapter",
    "get_adapter",
    "list_registered",
    "clear_registry",
]
