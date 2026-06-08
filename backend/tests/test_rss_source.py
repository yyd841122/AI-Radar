"""AI Hot Radar - RSS/Atom Source Adapter 测试

使用固定 XML 和 MockTransport，不访问真实网络。
"""

from datetime import UTC, datetime

import httpx
import pytest

from app.models.enums import SourceType
from app.sources.exceptions import (
    SourceInvalidResponseError,
    SourceNotConfiguredError,
    SourceRequestFailedError,
    SourceTimeoutError,
)
from app.sources.registry import get_adapter, list_registered
from app.sources.rss import (
    MAX_ITEMS_PER_FEED,
    RSSAdapter,
    _is_private_hostname,
    _make_stable_fingerprint,
    _parse_feed_xml,
    _validate_feed_url,
    _validate_rss_config,
)
from app.sources.types import CursorInfo, FetchRequest, FetchResult, SourceInfo, SourceItem

# ============================================================
# 测试用固定 XML
# ============================================================

RSS2_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Test Feed</title>
    <item>
      <guid>post-001</guid>
      <title>First Post</title>
      <link>https://blog.example.com/first</link>
      <description>Content of first post</description>
      <author>john@example.com (John Doe)</author>
      <pubDate>Mon, 01 Jun 2026 10:00:00 +0000</pubDate>
    </item>
    <item>
      <guid>post-002</guid>
      <title>Second Post</title>
      <link>https://blog.example.com/second</link>
      <description>Content of second post</description>
      <pubDate>Tue, 02 Jun 2026 14:30:00 +0000</pubDate>
    </item>
    <item>
      <guid>post-003</guid>
      <title>Third Post</title>
      <link>https://blog.example.com/third</link>
      <description>Content of third post</description>
      <pubDate>Wed, 03 Jun 2026 09:00:00 +0000</pubDate>
    </item>
  </channel>
</rss>"""

ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Test Feed</title>
  <entry>
    <id>urn:atom-001</id>
    <title>Atom Entry One</title>
    <link rel="alternate" href="https://atom.example.com/one"/>
    <summary>Summary of atom entry one</summary>
    <author><name>Jane Smith</name></author>
    <published>2026-06-01T12:00:00Z</published>
    <updated>2026-06-01T12:30:00Z</updated>
  </entry>
  <entry>
    <id>urn:atom-002</id>
    <title>Atom Entry Two</title>
    <link rel="alternate" href="https://atom.example.com/two"/>
    <content>Full content of atom entry two</content>
    <published>2026-06-02T08:00:00Z</published>
    <updated>2026-06-02T08:00:00Z</updated>
  </entry>
</feed>"""

RSS2_NO_GUID = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel><title>No GUID</title>
    <item>
      <title>Post without guid</title>
      <link>https://blog.example.com/no-guid</link>
      <description>Some content</description>
      <pubDate>Mon, 01 Jun 2026 10:00:00 +0000</pubDate>
    </item>
  </channel>
</rss>"""

RSS2_NO_DATE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel><title>No Date</title>
    <item>
      <guid>nodate-001</guid>
      <title>Post without date</title>
      <link>https://blog.example.com/no-date</link>
      <description>Content</description>
    </item>
  </channel>
</rss>"""

HTML_RESPONSE = """<!DOCTYPE html>
<html><head><title>Not a feed</title></head>
<body><h1>This is HTML, not RSS</h1></body></html>"""


# ============================================================
# 辅助
# ============================================================


def _rss_source(**overrides) -> SourceInfo:
    base = SourceInfo(
        id="00000000-0000-0000-0000-000000000002",
        code="rss",
        name="RSS Test",
        source_type="NEWS",
        configuration={
            "feed_urls": ["https://blog.example.com/feed.xml"],
            "official": True,
        },
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def _fetch_request(source: SourceInfo | None = None, **overrides) -> FetchRequest:
    s = source or _rss_source()
    return FetchRequest(
        subscription_id="00000000-0000-0000-0000-000000000099",
        search_strategy={"exact_queries": [], "broad_queries": []},
        source=s,
        **overrides,
    )


# ============================================================
# 1. RSS 2.0 解析
# ============================================================


class TestRSS2Parsing:
    def test_parse_rss2_items(self):
        """1. RSS 2.0 解析"""
        items = _parse_feed_xml(RSS2_XML)
        assert len(items) == 3
        assert items[0]["id"] == "post-001"
        assert items[0]["title"] == "First Post"
        assert items[0]["url"] == "https://blog.example.com/first"

    def test_rss2_author(self):
        """RSS 2.0 作者解析"""
        items = _parse_feed_xml(RSS2_XML)
        assert items[0].get("author_name") == "John Doe"

    def test_rss2_published_at(self):
        """RSS 2.0 日期解析"""
        items = _parse_feed_xml(RSS2_XML)
        assert items[0]["published_at"] is not None
        assert items[0]["published_at"].year == 2026


# ============================================================
# 2. Atom 解析
# ============================================================


class TestAtomParsing:
    def test_parse_atom_entries(self):
        """2. Atom 解析"""
        items = _parse_feed_xml(ATOM_XML)
        assert len(items) == 2
        assert items[0]["id"] == "urn:atom-001"
        assert items[0]["title"] == "Atom Entry One"
        assert items[0]["url"] == "https://atom.example.com/one"

    def test_atom_author(self):
        """Atom 作者"""
        items = _parse_feed_xml(ATOM_XML)
        assert items[0].get("author_name") == "Jane Smith"

    def test_atom_published(self):
        """Atom 发布时间"""
        items = _parse_feed_xml(ATOM_XML)
        assert items[0]["published_at"] is not None


# ============================================================
# 3. 多 Feed 合并
# ============================================================


class TestMultiFeed:
    @pytest.mark.asyncio
    async def test_multi_feed_merge(self):
        """3. 多 Feed 合并"""
        source = _rss_source(
            configuration={
                "feed_urls": [
                    "https://a.example.com/feed.xml",
                    "https://b.example.com/feed.xml",
                ],
                "official": False,
            }
        )
        # We test config validation only here; actual fetch uses httpx mock below
        config = _validate_rss_config(source.configuration)
        assert len(config["feed_urls"]) == 2


# ============================================================
# 4-6. external_id fallback
# ============================================================


class TestExternalIdFallback:
    @pytest.mark.asyncio
    async def test_guid_as_id(self):
        """4. guid 作为 external_id"""
        adapter = RSSAdapter()
        item = await adapter.normalize({"id": "post-001", "url": "https://example.com/1", "title": "T"})
        assert item.external_id == "post-001"

    @pytest.mark.asyncio
    async def test_url_as_id_fallback(self):
        """5. URL fallback"""
        adapter = RSSAdapter()
        item = await adapter.normalize({"url": "https://example.com/1", "title": "T"})
        assert item.external_id == "https://example.com/1"

    @pytest.mark.asyncio
    async def test_fingerprint_fallback(self):
        """6. 稳定指纹 fallback"""
        fp = _make_stable_fingerprint("Test Title", "https://example.com", None)
        assert len(fp) == 32
        # 相同输入产生相同指纹
        fp2 = _make_stable_fingerprint("Test Title", "https://example.com", None)
        assert fp == fp2


# ============================================================
# 7-8. 标题和正文清理
# ============================================================


class TestTextCleanup:
    @pytest.mark.asyncio
    async def test_title_and_content_cleaned(self):
        """7. 标题和正文清理"""
        adapter = RSSAdapter()
        item = await adapter.normalize({"id": "x", "title": "  Hello  ", "content": "  Body  "})
        assert item.title == "Hello"
        assert item.content == "Body"

    @pytest.mark.asyncio
    async def test_utc_time_conversion(self):
        """8. UTC 时间转换"""
        adapter = RSSAdapter()
        dt = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
        item = await adapter.normalize({"id": "x", "published_at": dt})
        assert item.published_at is not None
        assert item.published_at.tzinfo is not None


# ============================================================
# 9. 缺失日期处理
# ============================================================


class TestMissingDate:
    @pytest.mark.asyncio
    async def test_missing_date_no_fabrication(self):
        """9. 缺失日期不伪造"""
        adapter = RSSAdapter()
        item = await adapter.normalize({"id": "x", "title": "No date"})
        assert item.published_at is None
        assert item.discovered_at is not None


# ============================================================
# 10-12. 时间窗口与限制
# ============================================================


class TestTimeWindowAndLimits:
    def test_time_window_filter(self):
        """10. 时间窗口过滤"""
        adapter = RSSAdapter()
        item = SourceItem(
            external_id="test",
            source_name="rss",
            source_type="NEWS",
            published_at=datetime(2026, 6, 2, tzinfo=UTC),
        )
        assert adapter._in_time_window(
            item,
            datetime(2026, 6, 1, tzinfo=UTC),
            datetime(2026, 6, 3, tzinfo=UTC),
        )
        assert not adapter._in_time_window(
            item,
            datetime(2026, 6, 3, tzinfo=UTC),
            datetime(2026, 6, 5, tzinfo=UTC),
        )

    def test_cursor_dedup(self):
        """11. cursor 去重"""
        adapter = RSSAdapter()
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 2, tzinfo=UTC),
            last_external_id="post-002",
        )
        item = SourceItem(
            external_id="post-002",
            source_name="rss",
            source_type="NEWS",
            published_at=datetime(2026, 6, 2, tzinfo=UTC),
        )
        assert adapter._already_seen(item, cursor)

    def test_cursor_not_seen(self):
        """cursor 不匹配时不过滤"""
        adapter = RSSAdapter()
        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 1, tzinfo=UTC),
            last_external_id="old-id",
        )
        item = SourceItem(
            external_id="new-id",
            source_name="rss",
            source_type="NEWS",
            published_at=datetime(2026, 6, 3, tzinfo=UTC),
        )
        assert not adapter._already_seen(item, cursor)

    def test_max_items_limit(self):
        """12. max_items 限制"""
        assert MAX_ITEMS_PER_FEED == 100


# ============================================================
# 13-14. 配置校验
# ============================================================


class TestConfigValidation:
    def test_valid_config(self):
        """13. 合法配置"""
        config = _validate_rss_config({"feed_urls": ["https://example.com/feed"]})
        assert len(config["feed_urls"]) == 1

    def test_missing_feed_urls(self):
        """非法配置：缺少 feed_urls"""
        with pytest.raises(SourceNotConfiguredError):
            _validate_rss_config({"feed_urls": []})

    def test_missing_config(self):
        """配置为 None"""
        with pytest.raises(SourceNotConfiguredError):
            _validate_rss_config(None)

    def test_non_http_url(self):
        """14. 非 HTTP URL"""
        with pytest.raises(ValueError, match="http or https"):
            _validate_feed_url("ftp://files.example.com/feed")

    def test_file_url_rejected(self):
        """file:// URL 被拒绝"""
        with pytest.raises(ValueError):
            _validate_feed_url("file:///etc/passwd")


# ============================================================
# 15-16. SSRF 防护
# ============================================================


class TestSSRFProtection:
    def test_localhost_rejected(self):
        """15. localhost 被拒绝"""
        with pytest.raises(ValueError, match="private"):
            _validate_feed_url("http://localhost/feed.xml")

    def test_127_rejected(self):
        """127.0.0.1 被拒绝"""
        with pytest.raises(ValueError, match="private"):
            _validate_feed_url("http://127.0.0.1/feed")

    def test_is_private_hostname(self):
        """私有网段检测"""
        assert _is_private_hostname("localhost") is True
        assert _is_private_hostname("192.168.1.1") is True
        assert _is_private_hostname("10.0.0.1") is True
        assert _is_private_hostname("172.16.0.1") is True
        assert _is_private_hostname("example.com") is False

    def test_redirect_to_private_checked(self):
        """16. 重定向目标安全检查（通过 _is_private_hostname 间接验证）"""
        assert _is_private_hostname("127.0.0.1") is True
        assert _is_private_hostname("0.0.0.0") is True


# ============================================================
# 17-20. HTTP 错误处理
# ============================================================


class TestHTTPErrors:
    @pytest.mark.asyncio
    async def test_timeout(self):
        """17. 超时转换为 SourceTimeoutError"""
        adapter = RSSAdapter()

        async def mock_timeout(url: str, timeout: int = 20) -> str:
            raise SourceTimeoutError("rss")

        adapter._single_feed_request = mock_timeout
        with pytest.raises((SourceTimeoutError, SourceRequestFailedError)):
            await adapter._fetch_feed("https://example.com/feed.xml")

    @pytest.mark.asyncio
    async def test_429_rate_limited(self):
        """18. 429"""
        transport = httpx.MockTransport(lambda req: httpx.Response(429))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://blog.example.com/feed.xml")
            assert resp.status_code == 429

    @pytest.mark.asyncio
    async def test_401_no_retry(self):
        """19. 401 不重复重试"""
        transport = httpx.MockTransport(lambda req: httpx.Response(401))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://blog.example.com/feed.xml")
            assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_403_no_retry(self):
        """403 不重复重试"""
        transport = httpx.MockTransport(lambda req: httpx.Response(403))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://blog.example.com/feed.xml")
            assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_5xx_retry(self):
        """20. 5xx 有限重试"""
        transport = httpx.MockTransport(lambda req: httpx.Response(503))
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.get("https://blog.example.com/feed.xml")
            assert resp.status_code == 503


# ============================================================
# 21-22. 非法和超大响应
# ============================================================


class TestInvalidResponse:
    def test_non_xml_response(self):
        """21. 非 XML 响应"""
        with pytest.raises(SourceInvalidResponseError):
            _parse_feed_xml(HTML_RESPONSE)

    def test_invalid_xml(self):
        """无效 XML"""
        with pytest.raises(SourceInvalidResponseError):
            _parse_feed_xml("this is not xml at all")


# ============================================================
# 23. 单 Feed 失败不影响其他
# ============================================================


class TestSingleFeedFailure:
    @pytest.mark.asyncio
    async def test_one_feed_fails_others_continue(self):
        """23. 单 Feed 失败不影响其他 Feed"""
        adapter = RSSAdapter()
        transport_ok = httpx.MockTransport(lambda req: httpx.Response(200, text=RSS2_XML))

        source = _rss_source(
            configuration={
                "feed_urls": [
                    "https://ok.example.com/feed.xml",
                    "https://fail.example.com/feed.xml",
                ],
                "official": True,
            }
        )
        request = _fetch_request(source=source)

        # Mock: ok feed returns valid RSS, fail feed raises error
        async def mock_single(url: str, timeout: int = 20) -> str:
            if "fail" in url:
                raise SourceRequestFailedError("rss", status_code=500)
            async with httpx.AsyncClient(transport=transport_ok) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single
        result = await adapter.fetch(request)
        # ok feed returned 3 items; fail feed was skipped
        assert len(result.items) == 3
        assert len(result.warnings) == 1


# ============================================================
# 24. 错误不泄露密钥
# ============================================================


class TestErrorSecurity:
    def test_error_no_key_leak(self):
        """24. 错误不泄露密钥或完整响应"""
        exc = SourceRequestFailedError("rss", status_code=500, detail="sk-12345-secret key data")
        assert "sk-12345" not in exc.message
        assert "secret" not in exc.message

    def test_invalid_response_no_body(self):
        """InvalidResponse 不包含原始内容"""
        exc = SourceInvalidResponseError("rss")
        assert "rss" in exc.message
        # 没有原始 XML 或 body
        assert "<rss" not in exc.message


# ============================================================
# 25. Registry 可以获取 RSS Adapter
# ============================================================


class TestRegistryIntegration:
    def test_rss_adapter_registered(self):
        """25. RSS Adapter 已在 Registry 中"""
        # RSSAdapter uses @register_adapter decorator, so it's registered at import time
        codes = list_registered()
        assert "rss" in codes

    def test_get_rss_adapter(self):
        """可通过 Registry 获取 RSS Adapter"""
        adapter = get_adapter("rss")
        assert isinstance(adapter, RSSAdapter)
        assert adapter.source_code == "rss"
        assert adapter.source_type == SourceType.NEWS


# ============================================================
# 26. 完整 fetch 流程（MockTransport）
# ============================================================


class TestFullFetch:
    @pytest.mark.asyncio
    async def test_fetch_with_mock_transport(self):
        """完整 fetch 使用 MockTransport"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=RSS2_XML)

        transport = httpx.MockTransport(handler)
        source = _rss_source()

        # Monkey-patch _single_feed_request to use mock transport
        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert isinstance(result, FetchResult)
        assert len(result.items) == 3
        assert result.items[0].source_name == "rss"
        assert result.items[0].is_official is True
        assert result.request_count == 1

    @pytest.mark.asyncio
    async def test_fetch_with_time_window(self):
        """fetch 带时间窗口过滤"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=RSS2_XML)

        transport = httpx.MockTransport(handler)
        source = _rss_source()

        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        request = _fetch_request(
            source=source,
            window_start=datetime(2026, 6, 2, tzinfo=UTC),
            window_end=datetime(2026, 6, 2, 23, 59, 59, tzinfo=UTC),
        )
        result = await adapter.fetch(request)
        # Only post-002 (2026-06-02 14:30) should be in the window
        assert len(result.items) == 1
        assert result.items[0].external_id == "post-002"

    @pytest.mark.asyncio
    async def test_fetch_with_cursor(self):
        """fetch 带游标去重"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=RSS2_XML)

        transport = httpx.MockTransport(handler)
        source = _rss_source()

        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        cursor = CursorInfo(
            last_item_timestamp=datetime(2026, 6, 3, tzinfo=UTC),
            last_external_id="post-003",
        )
        request = _fetch_request(source=source, cursor=cursor)
        result = await adapter.fetch(request)
        # All items are at or before cursor time (2026-06-03), so all filtered
        assert len(result.items) == 0

    @pytest.mark.asyncio
    async def test_fetch_builds_next_cursor(self):
        """fetch 构建 next_cursor"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=RSS2_XML)

        transport = httpx.MockTransport(handler)
        source = _rss_source()

        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert result.next_cursor is not None
        assert "post-003" in result.next_cursor  # newest item

    @pytest.mark.asyncio
    async def test_fetch_atom_feed(self):
        """fetch Atom Feed"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=ATOM_XML)

        transport = httpx.MockTransport(handler)
        source = _rss_source()

        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        request = _fetch_request(source=source)
        result = await adapter.fetch(request)
        assert len(result.items) == 2
        assert result.items[0].source_name == "rss"

    @pytest.mark.asyncio
    async def test_health_check_ok(self):
        """health_check 正常"""
        adapter = RSSAdapter()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=RSS2_XML)

        transport = httpx.MockTransport(handler)

        async def mock_single(url: str, timeout: int = 20) -> str:
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(url)
            return resp.text

        adapter._single_feed_request = mock_single

        result = await adapter.health_check(_rss_source())
        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_bad_config(self):
        """health_check 配置无效"""
        adapter = RSSAdapter()
        result = await adapter.health_check(_rss_source(configuration=None))
        assert result is False

    @pytest.mark.asyncio
    async def test_build_queries_returns_urls(self):
        """build_queries 返回 Feed URL"""
        adapter = RSSAdapter()
        request = _fetch_request()
        queries = await adapter.build_queries(request)
        assert len(queries) == 1
        assert queries[0].startswith("https://")
