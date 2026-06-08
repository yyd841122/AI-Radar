"""AI Hot Radar - TwitterAPI.io Source Adapter

通过 TwitterAPI.io 高级搜索 API 搜索推文，转换为统一 SourceItem。
支持多查询合并、时间窗口、有限请求、API Key 安全。
"""

import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.models.enums import SourceType
from app.sources.base import SourceAdapter
from app.sources.exceptions import (
    SourceAuthFailedError,
    SourceInvalidResponseError,
    SourceNotConfiguredError,
    SourceRateLimitedError,
    SourceRequestFailedError,
    SourceTimeoutError,
)
from app.sources.normalization import (
    clean_text,
    normalize_url,
)
from app.sources.registry import register_adapter
from app.sources.types import (
    FetchRequest,
    FetchResult,
    SourceInfo,
    SourceItem,
)

logger = logging.getLogger(__name__)

# --- 受控常量 ---
DEFAULT_BASE_URL = "https://api.twitterapi.io"
DEFAULT_TIMEOUT = 20
DEFAULT_MAX_RETRIES = 2
DEFAULT_MAX_QUERIES = 5
DEFAULT_MAX_REQUESTS_PER_SCAN = 10
DEFAULT_MAX_ITEMS = 50
MAX_ITEMS_UPPER = 200
MAX_QUERY_LENGTH = 500
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB
USER_AGENT = "AI-Hot-Radar/0.1 (TwitterAPI.io Reader)"

# 不重试的 HTTP 状态码
_NO_RETRY_STATUS = {401, 403}


def _get_api_key() -> str:
    """从配置获取 TwitterAPI.io API Key。"""
    settings = get_settings()
    return settings.TWITTERAPI_IO_API_KEY or ""


def _build_twitter_queries(
    exact_queries: list[str] | None,
    english_queries: list[str] | None,
    broad_queries: list[str] | None,
    include_keywords: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    max_queries: int = DEFAULT_MAX_QUERIES,
) -> list[str]:
    """从 SearchStrategy 按优先级生成 Twitter 搜索查询。

    优先级：exact_queries → english_queries → broad_queries。
    追加 include/exclude keywords 修饰。
    """
    seen: set[str] = set()
    queries: list[str] = []

    for source in [exact_queries, english_queries, broad_queries]:
        if not source:
            continue
        for q in source:
            q = q.strip()
            if not q or q.lower() in seen:
                continue
            seen.add(q.lower())

            # 追加 include keywords
            parts = [q]
            if include_keywords:
                for kw in include_keywords:
                    kw = kw.strip()
                    if kw:
                        parts.append(kw)
            query_text = " ".join(parts)

            # 排除 keywords
            if exclude_keywords:
                for ew in exclude_keywords:
                    ew = ew.strip()
                    if ew:
                        query_text += f" -{ew}"

            # 长度限制
            if len(query_text) > MAX_QUERY_LENGTH:
                query_text = query_text[:MAX_QUERY_LENGTH]

            queries.append(query_text)
            if len(queries) >= max_queries:
                return queries

    return queries


def _parse_twitter_datetime(value: str | None) -> datetime | None:
    """解析 TwitterAPI.io 返回的日期时间。

    常见格式：ISO 8601 "2026-06-05T10:00:00.000Z" 等。
    """
    if not value:
        return None
    value = value.strip()
    if not value:
        return None

    # 移除毫秒部分
    cleaned = re.sub(r"\.\d{3}", "", value)

    for fmt in (
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%a %b %d %H:%M:%S %z %Y",  # Twitter 原始格式
    ):
        try:
            dt = datetime.strptime(cleaned, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except ValueError:
            continue
    return None


def _truncate_title(text: str | None, max_len: int = 120) -> str | None:
    """安全截断推文文本作为标题。"""
    if not text:
        return None
    text = text.strip()
    if not text:
        return None
    # 去除换行，取第一行
    first_line = text.split("\n")[0].strip()
    if len(first_line) > max_len:
        return first_line[: max_len - 3] + "..."
    return first_line


@register_adapter
class TwitterAPIIoAdapter(SourceAdapter):
    """TwitterAPI.io 数据源 Adapter。"""

    @property
    def source_code(self) -> str:
        return "twitter"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SOCIAL

    async def validate_config(self, source: SourceInfo) -> None:
        """校验 TwitterAPI.io 配置。"""
        api_key = _get_api_key()
        if not api_key:
            raise SourceNotConfiguredError("twitter")

    async def build_queries(self, request: FetchRequest) -> list[str]:
        """从 SearchStrategy 构建 Twitter 搜索查询。"""
        strategy = request.search_strategy
        return _build_twitter_queries(
            exact_queries=strategy.exact_queries,
            english_queries=strategy.english_queries,
            broad_queries=strategy.broad_queries,
        )

    async def fetch(self, request: FetchRequest) -> FetchResult:
        """从 TwitterAPI.io 搜索推文。"""
        api_key = _get_api_key()
        if not api_key:
            raise SourceNotConfiguredError("twitter")

        settings = get_settings()
        base_url = getattr(settings, "TWITTERAPI_IO_BASE_URL", None) or DEFAULT_BASE_URL
        timeout = getattr(settings, "TWITTERAPI_IO_TIMEOUT_SECONDS", None) or DEFAULT_TIMEOUT
        max_queries = getattr(settings, "TWITTERAPI_IO_MAX_QUERIES", None) or DEFAULT_MAX_QUERIES
        max_requests = getattr(settings, "TWITTERAPI_IO_MAX_REQUESTS_PER_SCAN", None) or DEFAULT_MAX_REQUESTS_PER_SCAN
        max_items = min(getattr(settings, "TWITTERAPI_IO_MAX_ITEMS", None) or DEFAULT_MAX_ITEMS, MAX_ITEMS_UPPER)

        strategy = request.search_strategy
        queries = _build_twitter_queries(
            exact_queries=strategy.exact_queries,
            english_queries=strategy.english_queries,
            broad_queries=strategy.broad_queries,
            include_keywords=strategy.other_language_queries,  # 复用字段传递 include
            exclude_keywords=strategy.negative_keywords,
            max_queries=max_queries,
        )

        if not queries:
            return FetchResult(items=[], request_count=0, fetched_count=0)

        all_items: list[SourceItem] = []
        warnings: list[str] = []
        total_requests = 0
        seen_ids: set[str] = set()

        for query in queries:
            if total_requests >= max_requests:
                break

            try:
                items, req_count = await self._search_query(
                    query=query,
                    base_url=base_url,
                    api_key=api_key,
                    timeout=timeout,
                    max_items=max_items - len(all_items),
                    window_start=request.window_start,
                    window_end=request.window_end,
                    cursor=request.cursor,
                )
                total_requests += req_count

                for item in items:
                    if item.external_id in seen_ids:
                        continue
                    seen_ids.add(item.external_id)
                    all_items.append(item)

            except Exception as e:
                code = getattr(e, "code", "unknown")
                warnings.append(f"Query '{query[:30]}' failed: {code}")
                logger.warning("Twitter query '%s' failed: %s", query[:30], code)
                total_requests += 1
                continue

            if len(all_items) >= max_items:
                break

        # 按 published_at 降序排序
        all_items.sort(key=lambda x: x.published_at or datetime.min.replace(tzinfo=UTC), reverse=True)

        if len(all_items) > max_items:
            all_items = all_items[:max_items]

        next_cursor = self._build_next_cursor(all_items)

        return FetchResult(
            items=all_items,
            next_cursor=next_cursor,
            request_count=total_requests,
            fetched_count=len(all_items),
            warnings=warnings,
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        """将单条推文标准化为 SourceItem。"""
        return self._normalize_tweet(raw_item)

    async def health_check(self, source: SourceInfo) -> bool:
        """检查 TwitterAPI.io 是否健康。"""
        api_key = _get_api_key()
        if not api_key:
            return False
        settings = get_settings()
        base_url = getattr(settings, "TWITTERAPI_IO_BASE_URL", None) or DEFAULT_BASE_URL
        try:
            url = f"{base_url}/twitter/tweet/advanced_search?query=test&cursor="
            data = await self._fetch_json(url, api_key, timeout=10)
            return isinstance(data, dict)
        except Exception:
            return False

    # --- 内部方法 ---

    async def _search_query(
        self,
        query: str,
        base_url: str,
        api_key: str,
        timeout: int,
        max_items: int,
        window_start: datetime | None,
        window_end: datetime | None,
        cursor: Any,
    ) -> tuple[list[SourceItem], int]:
        """搜索单个查询。"""
        params: dict[str, str] = {
            "query": query,
            "cursor": "",
        }

        if window_start:
            params["since_time"] = window_start.strftime("%Y-%m-%d_%H:%M:%S_UTC")
        if window_end:
            params["until_time"] = window_end.strftime("%Y-%m-%d_%H:%M:%S_UTC")

        url = f"{base_url}/twitter/tweet/advanced_search?{urlencode(params)}"
        data = await self._fetch_json(url, api_key, timeout)

        tweets = data.get("tweets", [])
        if not tweets and isinstance(data, dict):
            # 尝试其他常见响应格式
            tweets = data.get("data", [])
            if not isinstance(tweets, list):
                tweets = []

        items: list[SourceItem] = []
        for tweet in tweets:
            try:
                item = self._normalize_tweet(tweet)
            except Exception:
                continue

            if self._already_seen(item, cursor):
                continue

            # 客户端二次时间窗口过滤
            if window_start and item.published_at and item.published_at < window_start:
                continue
            if window_end and item.published_at and item.published_at > window_end:
                continue

            items.append(item)
            if len(items) >= max_items:
                break

        return items, 1

    async def _fetch_json(self, url: str, api_key: str, timeout: int) -> dict:
        """获取 JSON 响应，带重试。"""
        backoff = 1.0
        last_exc: Exception | None = None

        for attempt in range(DEFAULT_MAX_RETRIES + 1):
            try:
                return await self._single_request(url, api_key, timeout)
            except SourceTimeoutError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = SourceTimeoutError("twitter")
            except SourceRateLimitedError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff * 2)
                    backoff *= 2
                    continue
                last_exc = SourceRateLimitedError("twitter")
            except SourceRequestFailedError as e:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = e
            except (SourceAuthFailedError, SourceInvalidResponseError, SourceNotConfiguredError):
                raise

        if last_exc:
            raise last_exc
        raise SourceRequestFailedError("twitter")

    async def _single_request(self, url: str, api_key: str, timeout: int) -> dict:
        """单次 HTTP 获取 JSON。"""
        async with httpx.AsyncClient(
            timeout=timeout,
            headers={
                "User-Agent": USER_AGENT,
                "X-API-Key": api_key,
            },
        ) as client:
            try:
                resp = await client.get(url)
            except httpx.TimeoutException:
                raise SourceTimeoutError("twitter")
            except httpx.ConnectError:
                raise SourceRequestFailedError("twitter", detail="Connection failed")
            except httpx.HTTPError:
                raise SourceRequestFailedError("twitter")

        # 检查响应大小
        if len(resp.content) > MAX_RESPONSE_BYTES:
            raise SourceInvalidResponseError("twitter")

        if resp.status_code in _NO_RETRY_STATUS:
            raise SourceAuthFailedError("twitter")
        if resp.status_code == 429:
            raise SourceRateLimitedError("twitter")
        if resp.status_code >= 500:
            raise SourceRequestFailedError("twitter", status_code=resp.status_code)
        if resp.status_code != 200:
            raise SourceRequestFailedError("twitter", status_code=resp.status_code)

        try:
            data = resp.json()
        except Exception as e:
            raise SourceInvalidResponseError("twitter") from e

        if not isinstance(data, dict):
            raise SourceInvalidResponseError("twitter")

        return data

    def _normalize_tweet(self, tweet: dict[str, Any]) -> SourceItem:
        """标准化单条推文。"""
        tweet_id = str(tweet.get("id", ""))
        if not tweet_id:
            tweet_id = str(tweet.get("tweet_id", ""))
        if not tweet_id:
            raise ValueError("Missing tweet ID")

        # 推文 URL
        author_username = ""
        author_info = tweet.get("author")
        if isinstance(author_info, dict):
            # TwitterAPI.io 返回 camelCase：userName, name, id
            author_username = author_info.get("userName", "") or author_info.get("username", "")
            author_name = author_info.get("name", "")
            author_id = str(author_info.get("id", ""))
        else:
            author_name = tweet.get("author_name", "") or tweet.get("author", "")
            author_id = str(tweet.get("author_id", ""))
            author_username = tweet.get("author_username", "")

        if author_username and tweet_id:
            source_url = f"https://x.com/{author_username}/status/{tweet_id}"
        elif tweet_id:
            source_url = f"https://x.com/i/status/{tweet_id}"
        else:
            source_url = None
        canonical_url = source_url

        # 文本
        text = tweet.get("text", "") or tweet.get("full_text", "") or tweet.get("content", "")
        title = _truncate_title(text)
        content = clean_text(text)

        # 发布时间：TwitterAPI.io 返回 createdAt (camelCase)
        published_at = _parse_twitter_datetime(
            tweet.get("createdAt", "") or tweet.get("created_at", "") or tweet.get("created_at_utc", "")
        )

        # engagement metrics：TwitterAPI.io 返回 camelCase (likeCount, retweetCount...)
        # 同时兼容 snake_case fallback（测试和其他 API 格式）
        engagement: dict[str, Any] = {}
        for key, camel_key, snake_key in [
            ("like_count", "likeCount", "like_count"),
            ("retweet_count", "retweetCount", "retweet_count"),
            ("reply_count", "replyCount", "reply_count"),
            ("quote_count", "quoteCount", "quote_count"),
            ("view_count", "viewCount", "view_count"),
            ("bookmark_count", "bookmarkCount", "bookmark_count"),
        ]:
            val = tweet.get(camel_key) or tweet.get(snake_key, 0)
            if isinstance(val, dict):
                val = 0
            if val:
                engagement[key] = int(val)

        # raw_metadata：仅保留必要字段
        raw_metadata: dict[str, Any] = {}
        if tweet.get("lang"):
            raw_metadata["lang"] = tweet["lang"]
        if tweet.get("is_retweet"):
            raw_metadata["is_retweet"] = True

        # original_language
        original_language = tweet.get("lang") or None

        return SourceItem(
            external_id=tweet_id,
            source_name=self.source_code,
            source_type=self.source_type.value,
            source_url=normalize_url(source_url),
            canonical_url=normalize_url(canonical_url),
            author_name=clean_text(author_name),
            author_external_id=clean_text(author_id) if author_id else None,
            title=title,
            content=content,
            original_language=original_language,
            published_at=published_at,
            is_official=False,
            engagement_metrics=engagement if engagement else None,
            raw_metadata=raw_metadata if raw_metadata else None,
        )

    @staticmethod
    def _already_seen(item: SourceItem, cursor: Any) -> bool:
        """基于游标过滤已处理条目。"""
        if cursor is None:
            return False
        cursor_ts = getattr(cursor, "last_item_timestamp", None)
        cursor_id = getattr(cursor, "last_external_id", None)
        if not cursor_ts and not cursor_id:
            return False
        if cursor_ts and item.published_at and item.published_at <= cursor_ts:
            return True
        if cursor_id and item.external_id == cursor_id:
            return True
        return False

    @staticmethod
    def _build_next_cursor(items: list[SourceItem]) -> str | None:
        """从结果中构建 next_cursor。"""
        if not items:
            return None
        latest = items[0]
        ts = latest.published_at.isoformat() if latest.published_at else ""
        eid = latest.external_id
        return f"{ts}|{eid}"
