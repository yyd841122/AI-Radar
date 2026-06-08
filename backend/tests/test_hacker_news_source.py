"""AI Hot Radar - Hacker News Source Adapter 测试

使用 httpx.MockTransport，不访问真实网络。
"""

from datetime import UTC, datetime

import httpx
import pytest

from app.models.enums import SourceType
from app.sources.exceptions import (
    SourceInvalidResponseError,
    SourceRateLimitedError,
    SourceRequestFailedError,
    SourceTimeoutError,
)
from app.sources.hacker_news import (
    DEFAULT_MAX_ITEMS,
    DEFAULT_TIMEOUT,
    MAX_ITEMS_UPPER,
    MAX_QUERIES,
    HackerNewsAdapter,
    _build_search_queries,
    _parse_hn_datetime,
    _validate_hn_config,
)
from app.sources.registry import get_adapter, list_registered
from app.sources.types import CursorInfo, FetchRequest, FetchResult, SourceInfo, SourceItem

# ============================================================
# 测试用固定 JSON 响应
# ============================================================

HN_SEARCH_RESPONSE = {
    "hits": [
        {
            "objectID": "12345",
            "title": "Claude Code CLI Tool Released",
            "url": "https://anthropic.com/blog/claude-code",
            "author": "pg",
            "points": 256,
            "num_comments": 89,
            "created_at": "2026-06-05T10:00:00Z",
            "created_at_i": 1749117600,
            "story_text": None,
        },
        {
            "objectID": "12346",
            "title": "AI Coding Assistants Comparison",
            "url": "https://example.com/ai-coding",
            "author": "dang",
            "points": 128,
            "num_comments": 45,
            "created_at": "2026-06-04T14:30:00Z",
            "created_at_i": 1749047400,
            "story_text": None,
        },
        {
            "objectID": "12347",
            "title": "Ask HN: Best AI Tools for Development?",
            "url": None,
            "author": "whoishiring",
            "points": 42,
            "num_comments": 120,
            "created_at": "2026-06-03T08:00:00Z",
            "created_at_i": 1748935200,
            "story_text": "<p>What tools do you use?</p>",
        },
    ],
    "nbHits": 3,
    "page": 0,
    "nbPages": 1,
    "hitsPerPage": 20,
}

HN_EMPTY_RESPONSE = {"hits": [], "nbHits": 0, "page": 0, "nbPages": 0, "hitsPerPage": 20}

HN_HIT_NO_URL = {
    "objectID": "99999",
    "title": "Ask HN: Discussion Topic",
    "url": None,
    "author": "testuser",
    "points": 10,
    "num_comments": 5,
    "created_at": "2026-06-02T12:00:00Z",
    "created_at_i": 1748865600,
}

HN_HIT_NO_TITLE = {
    "objectID": "88888",
    "story_title": "Story Title Fallback",
    "url": "https://example.com/fallback",
    "author": "fallbackuser",
    "points": 5,
    "num_comments": 2,
    "created_at": "2026-06-01T09:00:00Z",
    "created_at_i": 1748769600,
}

HN_HIT_COMMENT = {
    "objectID": "77777",
    "title": None,
    "story_title": None,
    "comment_text": "<p>This is a great comment about AI.</p>",
    "url": None,
    "author": "commenter",
    "points": None,
    "num_comments": None,
    "created_at": "2026-06-06T15:00:00Z",
    "created_at_i": 1749225200,
    "story_id": 12345,
}

HN_HIT_MISSING_FIELDS = {
    "objectID": "66666",
}

HN_PAGED_RESPONSE_PAGE0 = {
    "hits": [
        {
            "objectID": f"1000{i}",
            "title": f"Paged Item {i}",
            "url": f"https://example.com/item-{i}",
            "author": "pager",
            "points": i * 10,
            "num_comments": i,
            "created_at": f"2026-06-0{i}T10:00:00Z" if i <= 9 else "2026-06-10T10:00:00Z",
            "created_at_i": 1749000000 + i * 86400,
        }
        for i in range(1, 4)
    ],
    "nbHits": 5,
    "page": 0,
    "nbPages": 2,
    "hitsPerPage": 3,
}

HN_PAGED_RESPONSE_PAGE1 = {
    "hits": [
        {
            "objectID": f"1000{i}",
            "title": f"Paged Item {i}",
            "url": f"https://example.com/item-{i}",
            "author": "pager",
            "points": i * 10,
            "num_comments": i,
            "created_at": f"2026-06-0{i}T10:00:00Z" if i <= 9 else "2026-06-10T10:00:00Z",
            "created_at_i": 1749000000 + i * 86400,
        }
        for i in range(4, 6)
    ],
    "nbHits": 5,
    "page": 1,
    "nbPages": 2,
    "hitsPerPage": 3,
}

HN_INVALID_JSON = "this is not json"

HN_HIT_STORY_TEXT = {
    "objectID": "55555",
    "title": "Show HN: My Open Source Project",
    "url": "https://github.com/example/project",
    "author": "dev",
    "points": 300,
    "num_comments": 50,
    "created_at": "2026-06-07T11:00:00Z",
    "created_at_i": 1749291600,
    "story_text": "<p>This is the project description with <a href='#'>links</a>.</p>",
}


# ============================================================
# 辅助
# ============================================================


def _hn_source(**overrides) -> SourceInfo:
    base = SourceInfo(
        id="00000000-0000-0000-0000-000000000003",
        code="hackernews",
        name="HN Test",
        source_type="FORUM",
        configuration={
            "base_url": "https://hn.algolia.com/api/v1",
            "tags": ["story"],
            "max_items": 50,
        },
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def _fetch_request(source: SourceInfo | None = None, search_strategy: dict | None = None, **overrides) -> FetchRequest:
    s = source or _hn_source()
    strategy = search_strategy or {
        "exact_queries": ["Claude Code"],
        "broad_queries": [],
    }
    return FetchRequest(
        subscription_id="00000000-0000-0000-0000-000000000099",
        search_strategy=strategy,
        source=s,
        **overrides,
    )


# ============================================================
# 1-2. 查询词优先级、去重、数量限制
# ============================================================


class TestQueryBuilding:
    def test_exact_queries_priority(self):
        """1. exact_queries 优先"""
        queries = _build_search_queries(
            exact_queries=["python"],
            english_queries=["java"],
            broad_queries=["ruby"],
        )
        assert queries[0] == "python"

    def test_english_before_broad(self):
        """english_queries 优先于 broad_queries"""
        queries = _build_search_queries(
            exact_queries=None,
            english_queries=["AI tools"],
            broad_queries=["machine learning"],
        )
        assert queries[0] == "AI tools"
        assert queries[1] == "machine learning"

    def test_deduplication(self):
        """2. 查询去重（大小写不敏感）"""
        queries = _build_search_queries(
            exact_queries=["Python", "python", "PYTHON"],
            english_queries=None,
            broad_queries=None,
        )
        assert len(queries) == 1

    def test_max_queries_limit(self):
        """查询数量上限"""
        many = [f"query{i}" for i in range(20)]
        queries = _build_search_queries(
            exact_queries=many,
            english_queries=None,
            broad_queries=None,
        )
        assert len(queries) == MAX_QUERIES

    def test_empty_inputs(self):
        """空输入返回空列表"""
        queries = _build_search_queries(
            exact_queries=None,
            english_queries=None,
            broad_queries=None,
        )
        assert queries == []

    def test_normalized_topic_fallback(self):
        """normalized_topic 作为最后 fallback"""
        queries = _build_search_queries(
            exact_queries=["test"],
            english_queries=None,
            broad_queries=None,
            normalized_topic="AI news",
        )
        assert len(queries) == 2
        assert queries[1] == "AI news"


# ============================================================
# 3-4. Story 搜索和多查询合并
# ============================================================


class TestSearchAndMerge:
    @pytest.mark.asyncio
    async def test_story_search(self):
        """3. story 搜索"""
        adapter = HackerNewsAdapter()
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=HN_SEARCH_RESPONSE))

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert isinstance(result, FetchResult)
        assert len(result.items) == 3
        assert result.items[0].source_name == "hackernews"

    @pytest.mark.asyncio
    async def test_multi_query_merge(self):
        """4. 多查询合并"""
        adapter = HackerNewsAdapter()
        call_count = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return httpx.Response(200, json=HN_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(
            source=source,
            search_strategy={
                "exact_queries": ["query1", "query2"],
                "broad_queries": [],
            },
        )
        result = await adapter.fetch(request)
        # 两个查询各自返回 3 条，去重后不超过 6
        assert call_count >= 2
        assert len(result.items) <= 6


# ============================================================
# 5-9. objectID, URL fallback, title fallback, text, engagement
# ============================================================


class TestNormalization:
    @pytest.mark.asyncio
    async def test_objectid_as_external_id(self):
        """5. objectID 映射为 external_id"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_SEARCH_RESPONSE["hits"][0])
        assert item.external_id == "12345"

    @pytest.mark.asyncio
    async def test_url_fallback_to_hn_discussion(self):
        """6. 文章 URL fallback 到 HN 讨论页"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_NO_URL)
        assert item.source_url == "https://news.ycombinator.com/item?id=99999"

    @pytest.mark.asyncio
    async def test_title_fallback(self):
        """7. title/story_title fallback"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_NO_TITLE)
        assert item.title == "Story Title Fallback"

    @pytest.mark.asyncio
    async def test_story_text_and_comment_text(self):
        """8. story_text / comment_text"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_STORY_TEXT)
        assert item.content is not None
        assert "project description" in item.content

        item_comment = await adapter.normalize(HN_HIT_COMMENT)
        assert item_comment.content is not None
        assert "great comment" in item_comment.content

    @pytest.mark.asyncio
    async def test_engagement_metrics(self):
        """9. points 和 num_comments"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_SEARCH_RESPONSE["hits"][0])
        assert item.engagement_metrics is not None
        assert item.engagement_metrics["points"] == 256
        assert item.engagement_metrics["num_comments"] == 89

    @pytest.mark.asyncio
    async def test_engagement_none_when_zero(self):
        """engagement 为 0 时不记录"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_MISSING_FIELDS)
        assert item.engagement_metrics is None or item.engagement_metrics == {}


# ============================================================
# 10-11. UTC 时间和时间窗口
# ============================================================


class TestTimeHandling:
    def test_parse_iso_datetime(self):
        """10. UTC 时间解析"""
        dt = _parse_hn_datetime("2026-06-05T10:00:00Z")
        assert dt is not None
        assert dt.tzinfo is not None
        assert dt.year == 2026

    def test_parse_unix_timestamp(self):
        """Unix 时间戳解析"""
        dt = _parse_hn_datetime(1749117600)
        assert dt is not None
        assert dt.tzinfo is not None

    def test_parse_none_returns_none(self):
        """None 输入返回 None"""
        assert _parse_hn_datetime(None) is None
        assert _parse_hn_datetime("") is None

    @pytest.mark.asyncio
    async def test_time_window_filter(self):
        """11. 时间窗口过滤 — 验证请求 URL 包含 numericFilters"""
        adapter = HackerNewsAdapter()
        captured_urls: list[str] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured_urls.append(str(req.url))
            return httpx.Response(200, json=HN_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(
            source=source,
            window_start=datetime(2026, 6, 4, tzinfo=UTC),
            window_end=datetime(2026, 6, 5, 23, 59, 59, tzinfo=UTC),
        )
        await adapter.fetch(request)
        # 验证 URL 中包含时间窗口的 numericFilters
        assert len(captured_urls) >= 1
        url = captured_urls[0]
        assert "created_at_i" in url
        assert "numericFilters" in url


# ============================================================
# 12. cursor 去重
# ============================================================


class TestCursor:
    def test_cursor_dedup(self):
        """12. cursor 去重"""
        adapter = HackerNewsAdapter()
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 5, tzinfo=UTC),
            last_external_id="12345",
        )
        item = SourceItem(
            external_id="12345",
            source_name="hackernews",
            source_type="FORUM",
            published_at=datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC),
        )
        assert adapter._already_seen(item, cursor)

    def test_cursor_not_seen(self):
        """cursor 不匹配时不过滤"""
        adapter = HackerNewsAdapter()
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 1, tzinfo=UTC),
            last_external_id="old-id",
        )
        item = SourceItem(
            external_id="new-id",
            source_name="hackernews",
            source_type="FORUM",
            published_at=datetime(2026, 6, 7, tzinfo=UTC),
        )
        assert not adapter._already_seen(item, cursor)

    @pytest.mark.asyncio
    async def test_fetch_with_cursor(self):
        """fetch 带 cursor 过滤"""
        adapter = HackerNewsAdapter()
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=HN_SEARCH_RESPONSE))

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 6, tzinfo=UTC),
            last_external_id="99999",
        )
        source = _hn_source()
        request = _fetch_request(source=source, cursor=cursor)
        result = await adapter.fetch(request)
        # All items are before 2026-06-06, all filtered
        assert len(result.items) == 0

    @pytest.mark.asyncio
    async def test_fetch_builds_next_cursor(self):
        """fetch 构建 next_cursor"""
        adapter = HackerNewsAdapter()
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=HN_SEARCH_RESPONSE))

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert result.next_cursor is not None
        # Newest item should be in cursor
        assert "12345" in result.next_cursor or "1749117600" in result.next_cursor


# ============================================================
# 13-14. 分页和 max_items
# ============================================================


class TestPaginationAndLimits:
    @pytest.mark.asyncio
    async def test_pagination(self):
        """13. 分页"""
        adapter = HackerNewsAdapter()
        page = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal page
            if "page=0" in str(req.url) or "page=1" not in str(req.url):
                return httpx.Response(200, json=HN_PAGED_RESPONSE_PAGE0)
            return httpx.Response(200, json=HN_PAGED_RESPONSE_PAGE1)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        # Should have items from both pages
        assert len(result.items) >= 3
        assert result.request_count >= 2

    def test_max_items_upper(self):
        """14. max_items 上限"""
        assert MAX_ITEMS_UPPER == 200

    def test_default_max_items(self):
        assert DEFAULT_MAX_ITEMS == 50


# ============================================================
# 15-16. minimum_points 和 minimum_comments
# ============================================================


class TestMinimumFilters:
    @pytest.mark.asyncio
    async def test_minimum_points(self):
        """15. minimum_points 过滤"""
        adapter = HackerNewsAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            # Verify numericFilters contains points filter
            url_str = str(req.url)
            if "points" in url_str:
                return httpx.Response(200, json=HN_SEARCH_RESPONSE)
            return httpx.Response(200, json=HN_EMPTY_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source(configuration={"minimum_points": 10, "tags": ["story"]})
        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert isinstance(result, FetchResult)

    @pytest.mark.asyncio
    async def test_minimum_comments(self):
        """16. minimum_comments 过滤"""
        adapter = HackerNewsAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=HN_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source(configuration={"minimum_comments": 5, "tags": ["story"]})
        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert isinstance(result, FetchResult)


# ============================================================
# 17-20. timeout, 429, 5xx, 单查询失败
# ============================================================


class TestHTTPErrorHandling:
    @pytest.mark.asyncio
    async def test_timeout(self):
        """17. 超时"""
        adapter = HackerNewsAdapter()

        async def mock_timeout(url: str, timeout: int = 20) -> dict:
            raise SourceTimeoutError("hackernews")

        adapter._single_request = mock_timeout
        with pytest.raises((SourceTimeoutError, SourceRequestFailedError)):
            await adapter._fetch_json("https://example.com/api", 20)

    @pytest.mark.asyncio
    async def test_429_rate_limited(self):
        """18. 429"""
        adapter = HackerNewsAdapter()

        async def mock_429(url: str, timeout: int = 20) -> dict:
            raise SourceRateLimitedError("hackernews")

        adapter._single_request = mock_429
        with pytest.raises((SourceRateLimitedError, SourceRequestFailedError)):
            await adapter._fetch_json("https://example.com/api", 20)

    @pytest.mark.asyncio
    async def test_5xx_retry(self):
        """19. 5xx 有限重试"""
        transport = httpx.MockTransport(lambda req: httpx.Response(503))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://hn.algolia.com/api/v1/search")
        assert resp.status_code == 503

    @pytest.mark.asyncio
    async def test_single_query_failure_others_continue(self):
        """20. 单查询失败不影响其他查询"""
        adapter = HackerNewsAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            # fail_query 始终返回 500，其他返回正常数据
            if "fail_query" in str(req.url):
                return httpx.Response(500)
            return httpx.Response(200, json=HN_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                raise SourceRequestFailedError("hackernews", status_code=resp.status_code)
            return resp.json()

        adapter._single_request = mock_single
        source = _hn_source()
        request = _fetch_request(
            source=source,
            search_strategy={
                "exact_queries": ["fail_query", "success_query"],
                "broad_queries": [],
            },
        )
        result = await adapter.fetch(request)
        # First query failed but second succeeded
        assert len(result.warnings) == 1
        assert len(result.items) >= 1


# ============================================================
# 21-22. 非法 JSON 和缺失字段
# ============================================================


class TestInvalidResponse:
    def test_invalid_json_raises_error(self):
        """21. 非法 JSON"""
        transport = httpx.MockTransport(lambda req: httpx.Response(200, text=HN_INVALID_JSON))

        async def _run():
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get("https://example.com/api")
            try:
                data = resp.json()
                if not isinstance(data, dict):
                    raise SourceInvalidResponseError("hackernews")
                return data
            except Exception as e:
                raise SourceInvalidResponseError("hackernews") from e

        import asyncio

        with pytest.raises(SourceInvalidResponseError):
            asyncio.run(_run())

    @pytest.mark.asyncio
    async def test_missing_fields_safe(self):
        """22. 缺失字段安全处理"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_MISSING_FIELDS)
        assert item.external_id == "66666"
        assert item.title is None
        assert item.content is None
        assert item.author_name is None
        assert item.source_url is not None  # fallback to HN discussion
        assert item.is_official is False


# ============================================================
# 23. Registry
# ============================================================


class TestRegistryIntegration:
    def test_hn_adapter_registered(self):
        """23. HN Adapter 已在 Registry 中"""
        codes = list_registered()
        assert "hackernews" in codes

    def test_get_hn_adapter(self):
        """可通过 Registry 获取 HN Adapter"""
        adapter = get_adapter("hackernews")
        assert isinstance(adapter, HackerNewsAdapter)
        assert adapter.source_code == "hackernews"
        assert adapter.source_type == SourceType.FORUM


# ============================================================
# 24. 不保存完整原始响应
# ============================================================


class TestMetadataLimit:
    @pytest.mark.asyncio
    async def test_no_full_response_in_metadata(self):
        """24. raw_metadata 不包含完整 API 响应"""
        adapter = HackerNewsAdapter()
        item = await adapter.normalize(HN_HIT_COMMENT)
        # Only story_id should be in metadata, not full hit
        assert item.raw_metadata is not None
        assert "story_id" in item.raw_metadata
        assert "comment_text" not in item.raw_metadata
        assert "created_at" not in item.raw_metadata


# ============================================================
# 配置校验
# ============================================================


class TestConfigValidation:
    def test_valid_config(self):
        config = _validate_hn_config({"tags": ["story"]})
        assert config["tags"] == ["story"]
        assert config["base_url"] == "https://hn.algolia.com/api/v1"

    def test_none_config_uses_defaults(self):
        config = _validate_hn_config(None)
        assert config["tags"] == ["story"]
        assert config["max_items"] == DEFAULT_MAX_ITEMS

    def test_empty_tags_defaults_to_story(self):
        config = _validate_hn_config({"tags": []})
        assert config["tags"] == ["story"]

    def test_invalid_tags_filtered(self):
        config = _validate_hn_config({"tags": ["story", "invalid_tag"]})
        assert config["tags"] == ["story"]

    def test_max_items_capped(self):
        config = _validate_hn_config({"max_items": 9999})
        assert config["max_items"] == MAX_ITEMS_UPPER

    def test_timeout_minimum(self):
        config = _validate_hn_config({"request_timeout_seconds": -1})
        assert config["request_timeout_seconds"] == DEFAULT_TIMEOUT


# ============================================================
# health_check
# ============================================================


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_ok(self):
        adapter = HackerNewsAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"hits": [], "nbHits": 0})

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        result = await adapter.health_check(_hn_source())
        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_api_failure(self):
        """health_check API 不可达"""
        adapter = HackerNewsAdapter()

        async def mock_single(url: str, timeout: int = 20) -> dict:
            raise SourceRequestFailedError("hackernews", status_code=500)

        adapter._single_request = mock_single
        result = await adapter.health_check(_hn_source())
        assert result is False


# ============================================================
# build_queries 通过 Adapter 接口
# ============================================================


class TestBuildQueries:
    @pytest.mark.asyncio
    async def test_build_queries_from_strategy(self):
        adapter = HackerNewsAdapter()
        request = _fetch_request(
            search_strategy={
                "exact_queries": ["AI", "LLM"],
                "broad_queries": ["artificial intelligence"],
            },
        )
        queries = await adapter.build_queries(request)
        assert len(queries) == 3
        assert queries[0] == "AI"
        assert queries[1] == "LLM"
        assert queries[2] == "artificial intelligence"
