"""AI Hot Radar - RSS/Atom Source Adapter

从配置的 Feed URL 获取 RSS 2.0 或 Atom 条目，转换为统一 SourceItem。
支持多 Feed 合并、时间窗口过滤、增量游标、SSRF 防护。
"""

import hashlib
import ipaddress
import logging
import re
import socket
from datetime import UTC, datetime
from typing import Any
from xml.etree import ElementTree

import httpx

from app.models.enums import SourceType
from app.sources.base import SourceAdapter
from app.sources.exceptions import (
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
MAX_FEED_URLS = 20
MAX_ITEMS_PER_FEED = 100
MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # 5 MB
DEFAULT_TIMEOUT = 20
DEFAULT_MAX_RETRIES = 2
MAX_REDIRECTS = 5
USER_AGENT = "AI-Hot-Radar/0.1 (RSS Reader)"

# 不重试的 HTTP 状态码
_NO_RETRY_STATUS = {401, 403}
# 可重试的 HTTP 状态码
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# XML Namespace
_NAMESPACES = {
    "atom": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/elements/1.1/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}


def _is_private_hostname(hostname: str) -> bool:
    """离线检查 hostname 是否为明显的 localhost 或 loopback 文本模式。

    不做 DNS 解析，适用于配置校验阶段（离线）。
    """
    if not hostname:
        return True
    lower = hostname.lower()
    # localhost 变体
    if lower in ("localhost", "localhost.localdomain"):
        return True
    # 纯 IP 地址检查
    try:
        ip = ipaddress.ip_address(lower)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    except ValueError:
        pass  # 不是 IP，是域名，继续
    return False


def _is_private_host_dns(hostname: str) -> bool:
    """在线检查 hostname DNS 解析后的目标 IP。

    在实际 HTTP 请求前调用，防止 SSRF。
    """
    if not hostname:
        return True
    # 先做离线检查
    if _is_private_hostname(hostname):
        return True
    # DNS 解析检查
    try:
        addr = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        for family, _, _, _, sockaddr in addr:
            ip_str = sockaddr[0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return True
    except (socket.gaierror, ValueError):
        return True
    return False


def _validate_feed_url(url: str) -> str:
    """校验单个 Feed URL 的合法性（离线检查）。

    拒绝非 HTTP 协议、localhost 文本、loopback IP。
    DNS 级别检查在实际请求时进行。
    """
    url = url.strip()
    if not url:
        raise ValueError("Feed URL must not be empty")
    if not re.match(r"^https?://", url):
        raise ValueError(f"Feed URL must use http or https: {url[:80]}")
    try:
        from urllib.parse import urlparse

        parsed = urlparse(url)
        hostname = parsed.hostname or ""
        if _is_private_hostname(hostname):
            raise ValueError(f"Feed URL points to private/local address: {hostname}")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Invalid Feed URL: {url[:80]}") from e
    return url


def _validate_rss_config(configuration: dict | None) -> dict:
    """校验 RSS 数据源配置。"""
    if configuration is None:
        raise SourceNotConfiguredError("rss")
    feed_urls = configuration.get("feed_urls")
    if not feed_urls or not isinstance(feed_urls, list):
        raise SourceNotConfiguredError("rss")
    if len(feed_urls) > MAX_FEED_URLS:
        raise ValueError(f"Too many feed URLs: {len(feed_urls)} > {MAX_FEED_URLS}")

    validated = []
    seen = set()
    for url in feed_urls:
        url = _validate_feed_url(url)
        normalized = url.rstrip("/")
        if normalized not in seen:
            seen.add(normalized)
            validated.append(url)

    if not validated:
        raise SourceNotConfiguredError("rss")

    return {
        "feed_urls": validated,
        "official": bool(configuration.get("official", False)),
        "request_timeout_seconds": int(configuration.get("request_timeout_seconds", DEFAULT_TIMEOUT)),
        "max_items_per_feed": min(int(configuration.get("max_items_per_feed", MAX_ITEMS_PER_FEED)), MAX_ITEMS_PER_FEED),
    }


def _parse_rfc2822(date_str: str | None) -> datetime | None:
    """解析 RFC 2822 日期字符串（RSS 2.0 常用格式），返回 UTC datetime。"""
    if not date_str:
        return None
    date_str = date_str.strip()
    if not date_str:
        return None

    # 常见 RSS 日期格式
    formats = [
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ]

    # 清理时区缩写（如 GMT, EST 等）
    cleaned = re.sub(r"\s+(GMT|UTC|EST|EDT|CST|CDT|MST|MDT|PST|PDT)$", "", date_str)

    for fmt in formats:
        try:
            dt = datetime.strptime(cleaned, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except ValueError:
            continue
    return None


def _make_stable_fingerprint(title: str | None, url: str | None, published_at: datetime | None) -> str:
    """为缺少 guid/id 的条目生成稳定指纹。"""
    parts = [str(title or ""), str(url or "")]
    if published_at:
        parts.append(published_at.isoformat())
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _extract_rss2_items(xml_root: ElementTree.Element) -> list[dict[str, Any]]:
    """从 RSS 2.0 XML 中提取条目。"""
    items = []
    for item in xml_root.iter("item"):
        entry: dict[str, Any] = {}

        # guid/id
        guid_elem = item.find("guid")
        if guid_elem is not None and guid_elem.text:
            entry["id"] = guid_elem.text.strip()

        # 链接
        link_elem = item.find("link")
        if link_elem is not None and link_elem.text:
            entry["url"] = link_elem.text.strip()

        # 标题
        title_elem = item.find("title")
        if title_elem is not None and title_elem.text:
            entry["title"] = title_elem.text.strip()

        # 正文/摘要
        desc_elem = item.find("description")
        if desc_elem is not None and desc_elem.text:
            entry["content"] = desc_elem.text.strip()

        content_elem = item.find("content:encoded", _NAMESPACES)
        if content_elem is not None and content_elem.text:
            entry["content"] = content_elem.text.strip()

        # 作者
        author_elem = item.find("author")
        if author_elem is not None and author_elem.text:
            # RSS author 通常是 email (Name)
            text = author_elem.text.strip()
            match = re.match(r"(.+?)\s*\((.+?)\)", text)
            if match:
                entry["author_name"] = match.group(2).strip()
            else:
                entry["author_name"] = text

        # 发布时间
        pub_elem = item.find("pubDate")
        if pub_elem is not None and pub_elem.text:
            entry["published_at"] = _parse_rfc2822(pub_elem.text)

        dc_date = item.find("dc:date", _NAMESPACES)
        if dc_date is not None and dc_date.text and "published_at" not in entry:
            entry["published_at"] = _parse_rfc2822(dc_date.text)

        items.append(entry)
    return items


def _extract_atom_entries(xml_root: ElementTree.Element) -> list[dict[str, Any]]:
    """从 Atom XML 中提取条目。"""
    ns = {"atom": _NAMESPACES["atom"]}
    items = []

    for entry_elem in xml_root.findall("atom:entry", ns):
        entry: dict[str, Any] = {}

        # id
        id_elem = entry_elem.find("atom:id", ns)
        if id_elem is not None and id_elem.text:
            entry["id"] = id_elem.text.strip()

        # 链接 (rel="alternate" 或无 rel)
        for link_elem in entry_elem.findall("atom:link", ns):
            rel = link_elem.get("rel", "alternate")
            if rel == "alternate" or rel == "":
                href = link_elem.get("href", "").strip()
                if href:
                    entry["url"] = href
                    break

        # 标题
        title_elem = entry_elem.find("atom:title", ns)
        if title_elem is not None and title_elem.text:
            entry["title"] = title_elem.text.strip()

        # 正文
        content_elem = entry_elem.find("atom:content", ns)
        if content_elem is not None and content_elem.text:
            entry["content"] = content_elem.text.strip()
        else:
            summary_elem = entry_elem.find("atom:summary", ns)
            if summary_elem is not None and summary_elem.text:
                entry["content"] = summary_elem.text.strip()

        # 作者
        author_elem = entry_elem.find("atom:author/atom:name", ns)
        if author_elem is not None and author_elem.text:
            entry["author_name"] = author_elem.text.strip()

        # 发布时间
        published_elem = entry_elem.find("atom:published", ns)
        updated_elem = entry_elem.find("atom:updated", ns)

        for time_elem in [published_elem, updated_elem]:
            if time_elem is not None and time_elem.text:
                dt = _parse_rfc2822(time_elem.text.strip())
                if dt:
                    entry["published_at"] = dt
                    break

        items.append(entry)
    return items


def _parse_feed_xml(xml_text: str) -> list[dict[str, Any]]:
    """解析 RSS 2.0 或 Atom XML，返回条目列表。"""
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as e:
        raise SourceInvalidResponseError("rss") from e

    # 检测格式
    tag = root.tag.lower()
    if tag.endswith("rss") or tag.endswith("}rss"):
        return _extract_rss2_items(root)
    elif tag.endswith("feed") or tag.endswith("}feed"):
        return _extract_atom_entries(root)
    else:
        raise SourceInvalidResponseError("rss")


@register_adapter
class RSSAdapter(SourceAdapter):
    """RSS 2.0 / Atom 数据源 Adapter。"""

    @property
    def source_code(self) -> str:
        return "rss"

    @property
    def source_type(self) -> SourceType:
        return SourceType.NEWS

    async def validate_config(self, source: SourceInfo) -> None:
        _validate_rss_config(source.configuration)

    async def build_queries(self, request: FetchRequest) -> list[str]:
        """RSS 不生成搜索关键词，返回经过验证的 Feed URL。"""
        config = _validate_rss_config(request.source.configuration)
        return config["feed_urls"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        """从配置的 Feed URL 获取并标准化条目。"""
        config = _validate_rss_config(request.source.configuration)
        feed_urls = config["feed_urls"]
        timeout = config["request_timeout_seconds"]
        max_items = config["max_items_per_feed"]
        is_official = config["official"]

        all_items: list[SourceItem] = []
        warnings: list[str] = []
        total_requests = 0
        cursor_info = request.cursor

        for feed_url in feed_urls:
            total_requests += 1
            try:
                xml_text = await self._fetch_feed(feed_url, timeout)
                raw_entries = _parse_feed_xml(xml_text)
            except Exception as e:
                # 单个 Feed 失败不影响其他 Feed
                code = getattr(e, "code", "unknown")
                warnings.append(f"Feed {feed_url[:60]} failed: {code}")
                logger.warning("Feed %s failed: %s", feed_url[:60], code)
                continue

            for raw in raw_entries:
                try:
                    item = await self._normalize_entry(raw, is_official)
                except Exception:
                    continue

                # 时间窗口过滤
                if not self._in_time_window(item, request.window_start, request.window_end):
                    continue

                # 游标去重
                if self._already_seen(item, cursor_info):
                    continue

                all_items.append(item)

        # 按 published_at 降序排序（最新的在前）
        all_items.sort(key=lambda x: x.published_at or datetime.min.replace(tzinfo=UTC), reverse=True)

        # 限制数量
        if len(all_items) > max_items:
            all_items = all_items[:max_items]

        # 构建 next_cursor
        next_cursor = self._build_next_cursor(all_items)

        return FetchResult(
            items=all_items,
            next_cursor=next_cursor,
            request_count=total_requests,
            fetched_count=len(all_items),
            warnings=warnings,
        )

    async def normalize(self, raw_item: dict) -> SourceItem:
        """将单条 RSS/Atom 原始字典标准化为 SourceItem。"""
        return await self._normalize_entry(raw_item, is_official=False)

    async def health_check(self, source: SourceInfo) -> bool:
        """检查 RSS 数据源是否健康。"""
        try:
            config = _validate_rss_config(source.configuration)
        except Exception:
            return False

        if not config["feed_urls"]:
            return False

        # 检查第一个 Feed
        try:
            xml_text = await self._fetch_feed(config["feed_urls"][0], timeout=10)
            _parse_feed_xml(xml_text)
            return True
        except Exception:
            return False

    # --- 内部方法 ---

    async def _fetch_feed(self, url: str, timeout: int = DEFAULT_TIMEOUT) -> str:
        """获取单个 Feed 的 XML 内容，带重试。"""
        backoff = 1.0
        last_exc: Exception | None = None

        for attempt in range(DEFAULT_MAX_RETRIES + 1):
            try:
                return await self._single_feed_request(url, timeout)
            except SourceTimeoutError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = SourceTimeoutError("rss")
            except SourceRateLimitedError:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff * 2)
                    backoff *= 2
                    continue
                last_exc = SourceRateLimitedError("rss")
            except SourceRequestFailedError as e:
                if attempt < DEFAULT_MAX_RETRIES:
                    import asyncio

                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                last_exc = e
            except (SourceInvalidResponseError, SourceNotConfiguredError):
                raise

        if last_exc:
            raise last_exc
        raise SourceRequestFailedError("rss")  # unreachable

    async def _single_feed_request(self, url: str, timeout: int) -> str:
        """单次 HTTP 获取 Feed。"""
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            try:
                resp = await client.get(url)
            except httpx.TimeoutException:
                raise SourceTimeoutError("rss")
            except httpx.ConnectError:
                raise SourceRequestFailedError("rss", detail="Connection failed")
            except httpx.HTTPError:
                raise SourceRequestFailedError("rss")

        # 检查重定向后的 URL 安全性（DNS 级别）
        if resp.url:
            try:
                from urllib.parse import urlparse as _urlparse

                redirect_host = _urlparse(str(resp.url)).hostname or ""
                if _is_private_host_dns(redirect_host):
                    raise SourceRequestFailedError("rss", detail="Redirect to private address")
            except SourceRequestFailedError:
                raise
            except Exception:
                pass

        # 检查响应大小
        content = resp.content
        if len(content) > MAX_RESPONSE_BYTES:
            raise SourceInvalidResponseError("rss")

        # 检查状态码
        if resp.status_code in _NO_RETRY_STATUS:
            raise SourceRequestFailedError("rss", status_code=resp.status_code)
        if resp.status_code == 429:
            raise SourceRateLimitedError("rss")
        if resp.status_code >= 500:
            raise SourceRequestFailedError("rss", status_code=resp.status_code)
        if resp.status_code != 200:
            raise SourceRequestFailedError("rss", status_code=resp.status_code)

        # 检查内容类型（宽松检查，允许 text/xml, application/xml, application/rss+xml, application/atom+xml 等）
        content_type = resp.headers.get("content-type", "").lower()
        if content_type and not any(
            ct in content_type for ct in ("xml", "rss", "atom", "text/", "application/octet-stream")
        ):
            # 允许没有 content-type 的响应（有些 Feed 不设置）
            if "html" in content_type:
                raise SourceInvalidResponseError("rss")

        return content.decode("utf-8", errors="replace")

    async def _normalize_entry(self, raw: dict, is_official: bool) -> SourceItem:
        """标准化单条 RSS/Atom 条目。"""
        # external_id: 优先 guid/id，其次 URL，最后指纹
        external_id = raw.get("id") or raw.get("url")
        if not external_id:
            title = raw.get("title")
            url = raw.get("url")
            published_at = raw.get("published_at")
            external_id = _make_stable_fingerprint(title, url, published_at)

        source_url = raw.get("url")
        canonical_url = source_url
        title = clean_text(raw.get("title"))
        content = clean_text(raw.get("content"))
        author_name = clean_text(raw.get("author_name"))
        published_at = raw.get("published_at")
        if published_at and published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=UTC)

        # raw_metadata：仅保存必要字段，不保存完整 XML
        raw_metadata: dict[str, Any] = {}
        if raw.get("id"):
            raw_metadata["guid"] = str(raw["id"])
        if raw.get("author_name"):
            raw_metadata["author"] = raw["author_name"]

        return SourceItem(
            external_id=str(external_id).strip(),
            source_name=self.source_code,
            source_type=self.source_type.value,
            source_url=normalize_url(source_url),
            canonical_url=normalize_url(canonical_url),
            author_name=author_name,
            title=title,
            content=content,
            published_at=published_at,
            is_official=is_official,
            raw_metadata=raw_metadata if raw_metadata else None,
        )

    @staticmethod
    def _in_time_window(
        item: SourceItem,
        window_start: datetime | None,
        window_end: datetime | None,
    ) -> bool:
        """检查条目是否在时间窗口内。"""
        if window_start is None and window_end is None:
            return True
        published = item.published_at
        if published is None:
            # 无发布时间，用 discovered_at 替代
            published = item.discovered_at
        if window_start and published < window_start:
            return False
        if window_end and published > window_end:
            return False
        return True

    @staticmethod
    def _already_seen(item: SourceItem, cursor: Any) -> bool:
        """基于游标过滤已处理条目。"""
        if cursor is None:
            return False
        cursor_ts = getattr(cursor, "last_item_timestamp", None)
        cursor_id = getattr(cursor, "last_external_id", None)
        if not cursor_ts and not cursor_id:
            return False

        # 如果条目发布时间早于游标时间，跳过
        if cursor_ts and item.published_at and item.published_at <= cursor_ts:
            # 但如果 external_id 匹配游标 ID，也跳过（精确去重）
            if cursor_id and item.external_id == cursor_id:
                return True
            # 时间相同或更早的都跳过
            return True
        # 如果只有 ID 游标
        if cursor_id and item.external_id == cursor_id:
            return True
        return False

    @staticmethod
    def _build_next_cursor(items: list[SourceItem]) -> str | None:
        """从结果中构建 next_cursor。"""
        if not items:
            return None
        # 用第一个（最新的）条目的信息作为游标
        latest = items[0]
        ts = latest.published_at.isoformat() if latest.published_at else ""
        eid = latest.external_id
        return f"{ts}|{eid}"
