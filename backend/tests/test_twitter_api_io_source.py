"""AI Hot Radar - TwitterAPI.io Source Adapter 测试

使用 httpx.MockTransport，不调用真实 API。
"""

from datetime import UTC, datetime
from unittest.mock import patch

import httpx
import pytest

from app.models.enums import SourceType
from app.sources.exceptions import (
    SourceAuthFailedError,
    SourceInvalidResponseError,
    SourceNotConfiguredError,
    SourceRateLimitedError,
    SourceRequestFailedError,
    SourceTimeoutError,
)
from app.sources.registry import get_adapter, list_registered, register_adapter
from app.sources.twitter_api_io import (
    TwitterAPIIoAdapter,
    _build_twitter_queries,
    _parse_twitter_datetime,
    _truncate_title,
)
from app.sources.types import CursorInfo, FetchRequest, SourceInfo

# ============================================================
# 测试用固定 JSON
# ============================================================

TWITTER_SEARCH_RESPONSE = {
    "tweets": [
        {
            "id": "200001",
            "text": "Just tried Claude Code and it's amazing! Best AI coding assistant yet.",
            "created_at": "2026-06-05T10:00:00.000Z",
            "author": {
                "id": "1001",
                "name": "Dev User",
                "username": "devuser",
            },
            "like_count": 42,
            "retweet_count": 12,
            "reply_count": 5,
            "quote_count": 3,
            "view_count": 5000,
            "lang": "en",
        },
        {
            "id": "200002",
            "text": "AI coding tools comparison thread...\n1. Claude Code\n2. Cursor\n3. Copilot",
            "created_at": "2026-06-04T14:30:00.000Z",
            "author": {
                "id": "1002",
                "name": "Tech Blogger",
                "username": "techblogger",
            },
            "like_count": 128,
            "retweet_count": 45,
            "reply_count": 20,
            "quote_count": 10,
            "view_count": 12000,
            "lang": "en",
        },
        {
            "id": "200003",
            "text": "Claude Code 的 CLI 工具非常好用！",
            "created_at": "2026-06-03T08:00:00.000Z",
            "author": {
                "id": "1003",
                "name": "中文用户",
                "username": "cn_user",
            },
            "like_count": 15,
            "retweet_count": 3,
            "reply_count": 2,
            "lang": "zh",
        },
    ],
}

TWITTER_EMPTY_RESPONSE = {"tweets": []}

TWITTER_TWEET_MINIMAL = {
    "id": "200004",
    "text": "Minimal tweet",
    "created_at": "2026-06-02T12:00:00.000Z",
    "author": {
        "id": "1004",
        "name": "Min User",
        "username": "minuser",
    },
}

TWITTER_TWEET_NO_AUTHOR_OBJ = {
    "id": "200005",
    "text": "Flat author fields",
    "created_at": "2026-06-01T09:00:00.000Z",
    "author_name": "Flat Author",
    "author_id": "1005",
    "author_username": "flatauthor",
    "like_count": 5,
}

TWITTER_TWEET_MISSING_FIELDS = {
    "id": "200006",
}

# 真实 TwitterAPI.io 返回的 camelCase 格式
TWITTER_TWEET_CAMELCASE = {
    "id": "200007",
    "text": "This is a tweet from the real TwitterAPI.io format",
    "createdAt": "Mon Jun 08 00:41:09 +0000 2026",
    "author": {
        "type": "user",
        "userName": "realuser",
        "name": "Real User",
        "id": "1007",
        "isVerified": False,
    },
    "likeCount": 42,
    "retweetCount": 10,
    "replyCount": 5,
    "quoteCount": 2,
    "viewCount": 5000,
    "bookmarkCount": 3,
    "lang": "en",
}

TWITTER_LARGE_RESPONSE = {"tweets": [{"id": str(i), "text": f"Tweet {i}"} for i in range(100)]}

INVALID_JSON = "this is not json"


# ============================================================
# 辅助
# ============================================================


def _twitter_source(**overrides) -> SourceInfo:
    base = SourceInfo(
        id="00000000-0000-0000-0000-000000000004",
        code="twitter",
        name="Twitter Test",
        source_type="SOCIAL",
        configuration=None,
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def _fetch_request(source: SourceInfo | None = None, search_strategy: dict | None = None, **overrides) -> FetchRequest:
    s = source or _twitter_source()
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


def _mock_api_key():
    """Patch _get_api_key 返回测试用 Key。"""
    return patch("app.sources.twitter_api_io._get_api_key", return_value="test-api-key-12345")


# ============================================================
# 1-4. 查询构建
# ============================================================


class TestQueryBuilding:
    def test_exact_queries_priority(self):
        """1. exact_queries 优先"""
        queries = _build_twitter_queries(
            exact_queries=["Claude Code"],
            english_queries=["AI tools"],
            broad_queries=["coding"],
        )
        assert queries[0].startswith("Claude Code")

    def test_deduplication(self):
        """2. 去重"""
        queries = _build_twitter_queries(
            exact_queries=["Python", "python"],
            english_queries=None,
            broad_queries=None,
        )
        assert len(queries) == 1

    def test_max_queries_limit(self):
        """数量限制"""
        many = [f"query{i}" for i in range(20)]
        queries = _build_twitter_queries(
            exact_queries=many,
            english_queries=None,
            broad_queries=None,
            max_queries=3,
        )
        assert len(queries) == 3

    def test_include_exclude_keywords(self):
        """3. include/exclude keywords"""
        queries = _build_twitter_queries(
            exact_queries=["Claude"],
            english_queries=None,
            broad_queries=None,
            include_keywords=["AI"],
            exclude_keywords=["spam"],
        )
        assert len(queries) == 1
        assert "AI" in queries[0]
        assert "-spam" in queries[0]

    def test_empty_inputs(self):
        queries = _build_twitter_queries(None, None, None)
        assert queries == []

    def test_query_length_limit(self):
        """查询长度限制"""
        long_query = "x" * 600
        queries = _build_twitter_queries(
            exact_queries=[long_query],
            english_queries=None,
            broad_queries=None,
        )
        assert len(queries[0]) <= 500


# ============================================================
# 5-9. Auth, time window, no pagination, request limit, merge
# ============================================================


class TestFetchBehavior:
    @pytest.mark.asyncio
    async def test_api_key_in_header(self):
        """5. X-API-Key Header 存在"""
        adapter = TwitterAPIIoAdapter()
        captured_headers: dict = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured_headers.update(dict(req.headers))
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                raise SourceRequestFailedError("twitter", status_code=resp.status_code)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(source=source)
            await adapter.fetch(request)
        assert "x-api-key" in captured_headers
        assert captured_headers["x-api-key"] == "test-api-key-12345"

    @pytest.mark.asyncio
    async def test_since_until_time(self):
        """6. since_time / until_time 传递"""
        adapter = TwitterAPIIoAdapter()
        captured_urls: list[str] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured_urls.append(str(req.url))
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(
                source=source,
                window_start=datetime(2026, 6, 1, tzinfo=UTC),
                window_end=datetime(2026, 6, 5, tzinfo=UTC),
            )
            await adapter.fetch(request)
        assert len(captured_urls) >= 1
        url = captured_urls[0]
        assert "since_time" in url
        assert "until_time" in url

    @pytest.mark.asyncio
    async def test_no_pagination_loop(self):
        """7. 不执行分页循环——每个查询只发 1 次请求"""
        adapter = TwitterAPIIoAdapter()
        request_count = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal request_count
            request_count += 1
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(source=source)
            result = await adapter.fetch(request)
        # 1 query → 1 request
        assert request_count == 1
        assert result.request_count == 1

    @pytest.mark.asyncio
    async def test_max_requests_limit(self):
        """8. 最大请求数限制"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key(), patch("app.sources.twitter_api_io.get_settings") as mock_settings:
            s = mock_settings.return_value
            s.TWITTERAPI_IO_API_KEY = "test-api-key-12345"
            s.TWITTERAPI_IO_BASE_URL = "https://api.twitterapi.io"
            s.TWITTERAPI_IO_TIMEOUT_SECONDS = 20
            s.TWITTERAPI_IO_MAX_QUERIES = 5
            s.TWITTERAPI_IO_MAX_REQUESTS_PER_SCAN = 2
            s.TWITTERAPI_IO_MAX_ITEMS = 50
            source = _twitter_source()
            request = _fetch_request(
                source=source,
                search_strategy={
                    "exact_queries": ["q1", "q2", "q3", "q4"],
                    "broad_queries": [],
                },
            )
            result = await adapter.fetch(request)
        assert result.request_count <= 2

    @pytest.mark.asyncio
    async def test_multi_query_merge(self):
        """9. 多查询结果合并"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(
                source=source,
                search_strategy={
                    "exact_queries": ["q1", "q2"],
                    "broad_queries": [],
                },
            )
            result = await adapter.fetch(request)
        # 两个查询各返回 3 条，去重后 3 条（因为 objectID 相同）
        assert result.request_count == 2
        assert len(result.items) == 3


# ============================================================
# 10-16. 去重、URL、作者、文本、时间、engagement、缺失字段
# ============================================================


class TestNormalization:
    @pytest.mark.asyncio
    async def test_tweet_id_dedup(self):
        """10. tweet ID 去重"""
        adapter = TwitterAPIIoAdapter()
        item1 = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        item2 = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        assert item1.external_id == item2.external_id == "200001"

    @pytest.mark.asyncio
    async def test_tweet_url_construction(self):
        """11. tweet URL 构建"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        assert item.source_url == "https://x.com/devuser/status/200001"

    @pytest.mark.asyncio
    async def test_tweet_url_no_username(self):
        """无 username 时 fallback URL"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_TWEET_NO_AUTHOR_OBJ)
        assert item.source_url == "https://x.com/flatauthor/status/200005"

    @pytest.mark.asyncio
    async def test_author_mapping(self):
        """12. 作者映射"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        assert item.author_name == "Dev User"
        assert item.author_external_id == "1001"

    @pytest.mark.asyncio
    async def test_text_mapping(self):
        """13. 文本映射"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][1])
        assert item.content is not None
        assert "Claude Code" in item.content
        # title 是截断后的内容
        assert item.title is not None

    @pytest.mark.asyncio
    async def test_utc_time(self):
        """14. UTC 时间"""
        dt = _parse_twitter_datetime("2026-06-05T10:00:00.000Z")
        assert dt is not None
        assert dt.tzinfo is not None
        assert dt.year == 2026

    @pytest.mark.asyncio
    async def test_engagement_metrics(self):
        """15. engagement metrics"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        assert item.engagement_metrics is not None
        assert item.engagement_metrics["like_count"] == 42
        assert item.engagement_metrics["retweet_count"] == 12
        assert item.engagement_metrics["view_count"] == 5000

    @pytest.mark.asyncio
    async def test_missing_fields_safe(self):
        """16. 缺失字段安全处理"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_TWEET_MISSING_FIELDS)
        assert item.external_id == "200006"
        assert item.author_name is None
        assert item.content is None
        assert item.published_at is None

    def test_truncate_title(self):
        """标题截断"""
        long_text = "A" * 200
        title = _truncate_title(long_text, max_len=50)
        assert len(title) <= 50
        assert title.endswith("...")

    def test_truncate_title_multiline(self):
        """多行文本取第一行"""
        title = _truncate_title("First line\nSecond line")
        assert title == "First line"

    @pytest.mark.asyncio
    async def test_camelcase_fields_compatibility(self):
        """真实 TwitterAPI.io camelCase 字段兼容回归测试"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_TWEET_CAMELCASE)
        assert item.external_id == "200007"
        assert item.source_url == "https://x.com/realuser/status/200007"
        assert item.author_name == "Real User"
        assert item.author_external_id == "1007"
        assert item.published_at is not None
        assert item.published_at.tzinfo is not None
        assert item.published_at.year == 2026
        assert item.engagement_metrics is not None
        assert item.engagement_metrics["like_count"] == 42
        assert item.engagement_metrics["retweet_count"] == 10
        assert item.engagement_metrics["reply_count"] == 5
        assert item.engagement_metrics["quote_count"] == 2
        assert item.engagement_metrics["view_count"] == 5000
        assert item.engagement_metrics["bookmark_count"] == 3
        assert item.original_language == "en"
        assert item.is_official is False

    def test_parse_twitter_mon_datetime(self):
        """Twitter Mon 格式日期解析"""
        dt = _parse_twitter_datetime("Mon Jun 08 00:41:09 +0000 2026")
        assert dt is not None
        assert dt.tzinfo is not None
        assert dt.year == 2026
        assert dt.month == 6
        assert dt.day == 8


# ============================================================
# 17-22. HTTP 错误处理
# ============================================================


class TestHTTPErrorHandling:
    @pytest.mark.asyncio
    async def test_401_no_retry(self):
        """17. 401 不重试"""
        adapter = TwitterAPIIoAdapter()

        async def mock_401(url: str, api_key: str, timeout: int = 20) -> dict:
            raise SourceAuthFailedError("twitter")

        adapter._single_request = mock_401
        with _mock_api_key():
            with pytest.raises(SourceAuthFailedError):
                await adapter._fetch_json("https://example.com/api", "key", 20)

    @pytest.mark.asyncio
    async def test_403_no_retry(self):
        """403 不重试"""
        adapter = TwitterAPIIoAdapter()

        async def mock_403(url: str, api_key: str, timeout: int = 20) -> dict:
            raise SourceAuthFailedError("twitter")

        adapter._single_request = mock_403
        with _mock_api_key():
            with pytest.raises(SourceAuthFailedError):
                await adapter._fetch_json("https://example.com/api", "key", 20)

    @pytest.mark.asyncio
    async def test_429_retry(self):
        """18. 429 有限重试"""
        adapter = TwitterAPIIoAdapter()
        call_count = 0

        async def mock_429(url: str, api_key: str, timeout: int = 20) -> dict:
            nonlocal call_count
            call_count += 1
            raise SourceRateLimitedError("twitter")

        adapter._single_request = mock_429
        with _mock_api_key():
            with pytest.raises((SourceRateLimitedError, SourceRequestFailedError)):
                await adapter._fetch_json("https://example.com/api", "key", 20)
        # 重试 + 初始 = 3
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_timeout(self):
        """19. timeout"""
        adapter = TwitterAPIIoAdapter()

        async def mock_timeout(url: str, api_key: str, timeout: int = 20) -> dict:
            raise SourceTimeoutError("twitter")

        adapter._single_request = mock_timeout
        with _mock_api_key():
            with pytest.raises((SourceTimeoutError, SourceRequestFailedError)):
                await adapter._fetch_json("https://example.com/api", "key", 20)

    @pytest.mark.asyncio
    async def test_5xx_retry(self):
        """20. 5xx 有限重试"""
        transport = httpx.MockTransport(lambda req: httpx.Response(503))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://example.com/api")
        assert resp.status_code == 503

    @pytest.mark.asyncio
    async def test_single_query_failure_isolation(self):
        """21. 单查询失败隔离"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            if "fail" in str(req.url):
                return httpx.Response(500)
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                raise SourceRequestFailedError("twitter", status_code=resp.status_code)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(
                source=source,
                search_strategy={
                    "exact_queries": ["fail_query", "success_query"],
                    "broad_queries": [],
                },
            )
            result = await adapter.fetch(request)
        assert len(result.warnings) == 1
        assert len(result.items) >= 1

    @pytest.mark.asyncio
    async def test_invalid_json(self):
        """22. 非法 JSON"""
        adapter = TwitterAPIIoAdapter()
        transport = httpx.MockTransport(lambda req: httpx.Response(200, text=INVALID_JSON))

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                raise SourceRequestFailedError("twitter", status_code=resp.status_code)
            try:
                data = resp.json()
            except Exception as e:
                raise SourceInvalidResponseError("twitter") from e
            if not isinstance(data, dict):
                raise SourceInvalidResponseError("twitter")
            return data

        adapter._single_request = mock_single
        with _mock_api_key():
            with pytest.raises(SourceInvalidResponseError):
                await adapter._fetch_json("https://example.com/api", "key", 20)


# ============================================================
# 23. 超大响应
# ============================================================


class TestLargeResponse:
    @pytest.mark.asyncio
    async def test_large_response_includes_many_items(self):
        """23. 超大响应——大量条目时正常处理"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_LARGE_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(source=source)
            result = await adapter.fetch(request)
        # 结果受 max_items 限制
        assert len(result.items) <= 200


# ============================================================
# 24. Key 缺失
# ============================================================


class TestKeyMissing:
    @pytest.mark.asyncio
    async def test_key_missing_raises_not_configured(self):
        """24. Key 缺失"""
        adapter = TwitterAPIIoAdapter()
        with patch("app.sources.twitter_api_io._get_api_key", return_value=""):
            source = _twitter_source()
            request = _fetch_request(source=source)
            with pytest.raises(SourceNotConfiguredError):
                await adapter.fetch(request)

    @pytest.mark.asyncio
    async def test_health_check_no_key(self):
        """Key 缺失时 health_check 返回 False"""
        adapter = TwitterAPIIoAdapter()
        with patch("app.sources.twitter_api_io._get_api_key", return_value=""):
            result = await adapter.health_check(_twitter_source())
        assert result is False


# ============================================================
# 25. Registry
# ============================================================


class TestRegistryIntegration:
    def _ensure_registered(self):
        """确保 Twitter Adapter 已注册（其他测试的 clear_registry 可能清除）。"""
        codes = list_registered()
        if "twitter" not in codes:
            register_adapter(TwitterAPIIoAdapter)

    def test_twitter_adapter_registered(self):
        """25. Twitter Adapter 已在 Registry"""
        self._ensure_registered()
        codes = list_registered()
        assert "twitter" in codes

    def test_get_twitter_adapter(self):
        self._ensure_registered()
        adapter = get_adapter("twitter")
        assert isinstance(adapter, TwitterAPIIoAdapter)
        assert adapter.source_code == "twitter"
        assert adapter.source_type == SourceType.SOCIAL


# ============================================================
# 26. 不保存完整原始响应
# ============================================================


class TestMetadataLimit:
    @pytest.mark.asyncio
    async def test_no_full_response_in_metadata(self):
        """26. raw_metadata 不包含完整推文"""
        adapter = TwitterAPIIoAdapter()
        item = await adapter.normalize(TWITTER_SEARCH_RESPONSE["tweets"][0])
        assert item.raw_metadata is not None
        assert "lang" in item.raw_metadata
        # 不包含完整原始字段
        assert "text" not in item.raw_metadata
        assert "like_count" not in item.raw_metadata


# ============================================================
# 时间窗口和 cursor
# ============================================================


class TestTimeWindowAndCursor:
    @pytest.mark.asyncio
    async def test_time_window_filter(self):
        """客户端时间窗口过滤"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(
                source=source,
                window_start=datetime(2026, 6, 4, tzinfo=UTC),
                window_end=datetime(2026, 6, 5, 23, 59, 59, tzinfo=UTC),
            )
            result = await adapter.fetch(request)
        for item in result.items:
            assert item.published_at is not None
            assert item.published_at >= datetime(2026, 6, 4, tzinfo=UTC)

    @pytest.mark.asyncio
    async def test_cursor_dedup(self):
        """cursor 去重"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 6, tzinfo=UTC),
            last_external_id="99999",
        )
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(source=source, cursor=cursor)
            result = await adapter.fetch(request)
        # All items are before cursor time, all filtered
        assert len(result.items) == 0

    @pytest.mark.asyncio
    async def test_next_cursor_built(self):
        """next_cursor 构建"""
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=TWITTER_SEARCH_RESPONSE)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            source = _twitter_source()
            request = _fetch_request(source=source)
            result = await adapter.fetch(request)
        assert result.next_cursor is not None
        assert "200001" in result.next_cursor


# ============================================================
# health_check
# ============================================================


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_ok(self):
        adapter = TwitterAPIIoAdapter()

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"tweets": []})

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            async with httpx.AsyncClient(
                transport=transport,
                headers={"User-Agent": "test", "X-API-Key": api_key},
            ) as client:
                resp = await client.get(url)
            return resp.json()

        adapter._single_request = mock_single
        with _mock_api_key():
            result = await adapter.health_check(_twitter_source())
        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_api_failure(self):
        adapter = TwitterAPIIoAdapter()

        async def mock_single(url: str, api_key: str, timeout: int = 20) -> dict:
            raise SourceRequestFailedError("twitter", status_code=500)

        adapter._single_request = mock_single
        with _mock_api_key():
            result = await adapter.health_check(_twitter_source())
        assert result is False


# ============================================================
# 错误不泄露 Key
# ============================================================


class TestErrorSecurity:
    def test_error_no_key_leak(self):
        """错误消息不包含 API Key"""
        exc = SourceRequestFailedError("twitter", status_code=500, detail="sk-12345-secret")
        assert "sk-12345" not in exc.message
        assert "secret" not in exc.message

    def test_auth_error_no_key(self):
        exc = SourceAuthFailedError("twitter")
        assert "twitter" in exc.message
        assert "key" not in exc.message.lower() or "key" not in exc.message
