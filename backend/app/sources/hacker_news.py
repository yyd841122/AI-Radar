"""AI Hot Radar - Hacker News Source Adapter

通过 HN Algolia Search API 搜索订阅相关内容，转换为统一 SourceItem。
支持多查询合并、时间窗口过滤、分页、游标、重试。
"""

import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from app.models.enums import SourceType
from app.sources.base import SourceAdapter
from app.sources.exceptions import (
    SourceInvalidResponseError,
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
DEFAULT_BASE_URL = "https://hn.algolia.com/api/v1"
DEFAULT_TIMEOUT = 20
DEFAULT_MAX_RETRIES = 2
DEFAULT_MAX_ITEMS = 50
MAX_ITEMS_UPPER = 200
MAX_QUERIES = 10
DEFAULT_PAGE_SIZE = 20
MAX_PAGES = 5
USER_AGENT = "AI-Hot-Radar/0.1 (HN Reader)"

# 受控 tags 值
_ALLOWED_TAGS = {"story", "comment", "poll", "pollopt", "show_hn", "ask_hn"}

# 可重试的 HTTP 状态码
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _validate_hn_config(configuration: dict | None) -> dict:
    """校验 HN 数据源配置。"""
    if configuration is None:
        configuration = {}

    base_url = configuration.get("base_url", DEFAULT_BASE_URL)
    if not isinstance(base_url, str) or not base_url.strip():
        base_url = DEFAULT_BASE_URL
    base_url = base_url.strip().rstrip("/")

    timeout = int(configuration.get("request_timeout_seconds", DEFAULT_TIMEOUT))
    if timeout <= 0:
        timeout = DEFAULT_TIMEOUT

    max_items = int(configuration.get("max_items", DEFAULT_MAX_ITEMS))
    max_items = min(max(1, max_items), MAX_ITEMS_UPPER)

    minimum_points = int(configuration.get("minimum_points", 0))
    minimum_comments = int(configuration.get("minimum_comments", 0))

    tags = configuration.get("tags", ["story"])
    if not isinstance(tags, list):
        tags = ["story"]
    validated_tags = [t for t in tags if t in _ALLOWED_TAGS]
    if not validated_tags:
        validated_tags = ["story"]

    return {
        "base_url": base_url,
        "request_timeout_seconds": timeout,
        "max_items": max_items,
        "minimum_points": minimum_points,
        "minimum_comments": minimum_comments,
        "tags": validated_tags,
    }


def _build_search_queries(
    exact_queries: list[str] | None,
    english_queries: list[str] | None,
    broad_queries: list[str] | None,
    normalized_topic: str | None = None,
) -> list[str]:
    """从 SearchStrategy 按优先级生成搜索查询词。

    优先级：exact_queries → english_queries → broad_queries → normalized_topic。
    去空、去重、限制数量。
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
            queries.append(q)
            if len(queries) >= MAX_QUERIES:
                return queries

    # 最后尝试 normalized_topic
    if normalized_topic and len(queries) < MAX_QUERIES:
        topic = normalized_topic.strip()
        if topic and topic.lower() not in seen:
            seen.add(topic.lower())
            queries.append(topic)

    return queries


def _parse_hn_datetime(value: str | int | None) -> datetime | None:
    """解析 HN Algolia 返回的 created_at 字段。

    Algolia 返回 ISO 8601 字符串（如 "2026-06-01T12:00:00Z"）。
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Unix timestamp
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (OSError, ValueError):
            return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        # ISO 8601
        for fmt in (
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S",
        ):
            try:
                dt = datetime.strptime(value, fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt.astimezone(UTC)
            except ValueError:
                continue
    return None


@register_adapter
class HackerNewsAdapter(SourceAdapter):
    """Hacker News (Algolia Search API) 数据源 Adapter。"""

    @property
    def source_code(self) -> str:
        return "hackernews"

    @property
    def source_type(self) -> SourceType:
        return SourceType.FORUM

    async def validate_config(self, source: SourceInfo) -> None:
        _validate_hn_config(source.configuration)

    async def build_queries(self, request: FetchRequest) -> list[str]:
        """从 SearchStrategy 按优先级生成 HN 搜索查询。"""
        strategy = request.search_strategy
        return _build_search_queries(
            exact_queries=strategy.exact_queries,
            english_queries=strategy.english_queries,
            broad_queries=strategy.broad_queries,
        )

    async def fetch(self, request: FetchRequest) -> FetchResult:
        """从 HN Algolia 搜索并标准化结果。"""
        config = _validate_hn_config(request.source.configuration)
        base_url = config["base_url"]
        timeout = config["request_timeout_seconds"]
        max_items = config["max_items"]
        tags = config["tags"]

        queries = await self.build_queries(request)
        if not queries:
            return FetchResult(items=[], request_count=0, fetched_count=0)

        all_items: list[SourceItem] = []
        warnings: list[str] = []
        total_requests = 0
        seen_ids: set[str] = set()

        for query in queries:
            try:
                items, req_count = await self._search_query(
                    query=query,
                    base_url=base_url,
                    timeout=timeout,
                    tags=tags,
                    max_items=max_items - len(all_items),
                    window_start=request.window_start,
                    window_end=request.window_end,
                    cursor=request.cursor,
                    minimum_points=config["minimum_points"],
                    minimum_comments=config["minimum_comments"],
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
                logger.warning("HN query '%s' failed: %s", query[:30], code)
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
        """将单条 HN API 响应标准化为 SourceItem。"""
        return self._normalize_hit(raw_item)

    async def health_check(self, source: SourceInfo) -> bool:
        """检查 HN Algolia API 是否可达。"""
        config = _validate_hn_config(source.configuration)
        try:
            url = f"{config['base_url']}/search?query=test&hitsPerPage=1"
            data = await self._fetch_json(url, timeout=10)
            return isinstance(data, dict) and "hits" in data
        except Exception:
            return False

    # --- 内部方法 ---

    async def _search_query(
        self,
        query: str,
        base_url: str,
        timeout: int,
        tags: list[str],
        max_items: int,
        window_start: datetime | None,
        window_end: datetime | None,
        cursor: Any,
        minimum_points: int = 0,
        minimum_comments: int = 0,
    ) -> tuple[list[SourceItem], int]:
        """搜索单个查询，支持分页。"""
        all_items: list[SourceItem] = []
        total_requests = 0
        tag_str = ",".join(tags)

        for page in range(MAX_PAGES):
            remaining = max_items - len(all_items)
            if remaining <= 0:
                break

            page_size = min(DEFAULT_PAGE_SIZE, remaining)
            params: dict[str, Any] = {
                "query": query,
                "tags": tag_str,
                "page": page,
                "hitsPerPage": page_size,
            }

            # 时间窗口 → Algolia numeric filters
            numeric_filters = []
            if window_start:
                ts = int(window_start.timestamp())
                numeric_filters.append(f"created_at_i>={ts}")
            if window_end:
                ts = int(window_end.timestamp())
                numeric_filters.append(f"created_at_i<={ts}")
            if minimum_points > 0:
                numeric_filters.append(f"points>={minimum_points}")
            if minimum_comments > 0:
                numeric_filters.append(f"num_comments>={minimum_comments}")
            if numeric_filters:
                params["numericFilters"] = ",".join(numeric_filters)

            url = f"{base_url}/search?{urlencode(params)}"
            total_requests += 1

            data = await self._fetch_json(url, timeout)

            hits = data.get("hits", [])
            if not hits:
                break

            for hit in hits:
                try:
                    item = self._normalize_hit(hit)
                except Exception:
                    continue

                # 游标去重
                if self._already_seen(item, cursor):
                    continue

                all_items.append(item)

            # 检查是否还有更多页
            nb_pages = data.get("nbPages", 0)
            if page + 1 >= nb_pages:
                break

        return all_items, total_requests

    async def _fetch_json(self, url: str, timeout: int) -> dict:
        """获取 JSON 响应，带重试。"""
        backoff = 1.0
        last_exc: Exception | None = None

        for attempt in range(DEFAULT_MAX_RETRIES + 1):
            try:
                return await self._single_request(url, timeout)
            except SourceTimeoutError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = SourceTimeoutError("hackernews")
            except SourceRateLimitedError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff * 2)
                    backoff *= 2
                    continue
                last_exc = SourceRateLimitedError("hackernews")
            except SourceRequestFailedError as e:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = e
            except SourceInvalidResponseError:
                raise

        if last_exc:
            raise last_exc
        raise SourceRequestFailedError("hackernews")

    async def _single_request(self, url: str, timeout: int) -> dict:
        """单次 HTTP 获取 JSON。"""
        async with httpx.AsyncClient(
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            try:
                resp = await client.get(url)
            except httpx.TimeoutException:
                raise SourceTimeoutError("hackernews")
            except httpx.ConnectError:
                raise SourceRequestFailedError("hackernews", detail="Connection failed")
            except httpx.HTTPError:
                raise SourceRequestFailedError("hackernews")

        if resp.status_code == 429:
            raise SourceRateLimitedError("hackernews")
        if resp.status_code >= 500:
            raise SourceRequestFailedError("hackernews", status_code=resp.status_code)
        if resp.status_code != 200:
            raise SourceRequestFailedError("hackernews", status_code=resp.status_code)

        try:
            data = resp.json()
        except Exception as e:
            raise SourceInvalidResponseError("hackernews") from e

        if not isinstance(data, dict):
            raise SourceInvalidResponseError("hackernews")

        return data

    def _normalize_hit(self, hit: dict[str, Any]) -> SourceItem:
        """标准化单条 HN hit。"""
        object_id = str(hit.get("objectID", ""))
        if not object_id:
            raise ValueError("Missing objectID")

        # URL：优先文章 URL，没有则使用 HN 讨论页
        story_url = hit.get("url")
        hn_id = hit.get("objectID")
        if story_url:
            source_url = story_url
        else:
            source_url = f"https://news.ycombinator.com/item?id={hn_id}"
        canonical_url = source_url

        # 标题：title 或 story_title
        title = hit.get("title") or hit.get("story_title")

        # 正文：story_text 或 comment_text
        content = hit.get("story_text") or hit.get("comment_text")

        author_name = hit.get("author")

        # 发布时间
        published_at = _parse_hn_datetime(hit.get("created_at"))
        if published_at is None:
            created_at_i = hit.get("created_at_i")
            if created_at_i:
                published_at = _parse_hn_datetime(created_at_i)

        # engagement_metrics
        points = hit.get("points") or 0
        num_comments = hit.get("num_comments") or 0
        engagement_metrics: dict[str, Any] = {}
        if points:
            engagement_metrics["points"] = int(points)
        if num_comments:
            engagement_metrics["num_comments"] = int(num_comments)

        # raw_metadata：只保留必要字段
        raw_metadata: dict[str, Any] = {}
        if hit.get("story_id"):
            raw_metadata["story_id"] = int(hit["story_id"])

        return SourceItem(
            external_id=object_id,
            source_name=self.source_code,
            source_type=self.source_type.value,
            source_url=normalize_url(source_url),
            canonical_url=normalize_url(canonical_url),
            author_name=clean_text(author_name),
            title=clean_text(title),
            content=clean_text(content),
            published_at=published_at,
            is_official=False,
            engagement_metrics=engagement_metrics if engagement_metrics else None,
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

        # 时间相同或更早 → 跳过
        if cursor_ts and item.published_at and item.published_at <= cursor_ts:
            return True
        # ID 匹配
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
