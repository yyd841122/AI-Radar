"""AI Hot Radar - Source Adapter 标准化工具

提供所有 Adapter 共用的 URL、文本、时间、元数据标准化函数。
"""

import json
import re
from datetime import datetime

from app.sources.exceptions import SourceNormalizationFailedError
from app.sources.types import MAX_ITEMS_PER_BATCH, MAX_RAW_METADATA_BYTES


def normalize_url(url: str | None) -> str | None:
    """标准化 URL：strip 空格，校验 http/https 协议。

    Args:
        url: 原始 URL，None 或空字符串返回 None。

    Returns:
        清理后的 URL 或 None。

    Raises:
        SourceNormalizationFailedError: URL 协议不是 http/https。
    """
    if url is None:
        return None
    url = url.strip()
    if not url:
        return None
    if not re.match(r"^https?://", url):
        raise SourceNormalizationFailedError(detail=f"Invalid URL scheme: {url[:50]}")
    return url


def clean_text(text: str | None) -> str | None:
    """清理文本：strip 首尾空格，空字符串转 None。"""
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    return text


def validate_utc_datetime(dt: datetime | None, field_name: str = "") -> datetime | None:
    """校验 datetime 是否为 UTC 时区感知。

    Args:
        dt: 待校验时间。
        field_name: 字段名（用于错误消息）。

    Returns:
        原始 datetime 或 None。

    Raises:
        SourceNormalizationFailedError: datetime 是 naive（无时区信息）。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        name_hint = f" for field '{field_name}'" if field_name else ""
        raise SourceNormalizationFailedError(detail=f"Naive datetime received{name_hint}, UTC timezone required")
    return dt


def validate_engagement_metrics(metrics: dict | None) -> dict | None:
    """校验 engagement_metrics 是否为合法 dict。"""
    if metrics is None:
        return None
    if not isinstance(metrics, dict):
        raise SourceNormalizationFailedError(detail="engagement_metrics must be a dict")
    return metrics


def truncate_raw_metadata(metadata: dict | None, max_bytes: int = MAX_RAW_METADATA_BYTES) -> dict | None:
    """校验 raw_metadata 大小，超过限制则抛异常。

    Args:
        metadata: 原始元数据。
        max_bytes: 最大字节数。

    Returns:
        原始 metadata 或 None。

    Raises:
        SourceNormalizationFailedError: 超过大小限制。
    """
    if metadata is None:
        return None
    serialized = json.dumps(metadata, default=str)
    if len(serialized) > max_bytes:
        raise SourceNormalizationFailedError(
            detail=f"raw_metadata size {len(serialized)} exceeds limit {max_bytes} bytes"
        )
    return metadata


def validate_batch_size(items: list, max_items: int = MAX_ITEMS_PER_BATCH) -> list:
    """截断批次到最大数量。

    Args:
        items: 原始列表。
        max_items: 每批最大数量。

    Returns:
        截断后的列表。
    """
    if len(items) <= max_items:
        return items
    return items[:max_items]
