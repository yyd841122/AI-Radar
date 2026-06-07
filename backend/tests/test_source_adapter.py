"""AI Hot Radar - Source Adapter 基础架构测试

使用 FakeAdapter 测试抽象接口、注册表、类型校验、标准化和错误安全。
不访问真实网络。
"""

from datetime import UTC, datetime, timezone

import pytest

from app.models.enums import SourceType
from app.sources.base import SourceAdapter
from app.sources.exceptions import (
    SourceNormalizationFailedError,
    SourceNotConfiguredError,
    SourceRequestFailedError,
)
from app.sources.normalization import (
    MAX_ITEMS_PER_BATCH,
    MAX_RAW_METADATA_BYTES,
    clean_text,
    normalize_url,
    truncate_raw_metadata,
    validate_batch_size,
    validate_utc_datetime,
)
from app.sources.registry import clear_registry, get_adapter, list_registered, register_adapter
from app.sources.types import (
    FetchRequest,
    FetchResult,
    SearchStrategyInfo,
    SourceInfo,
    SourceItem,
)

# ============================================================
# Fake Adapter（仅用于测试）
# ============================================================


def _make_source_info(**overrides) -> SourceInfo:
    """构造测试用 SourceInfo"""
    base = SourceInfo(
        id="00000000-0000-0000-0000-000000000001",
        code="fake_test",
        name="Fake Test Source",
        source_type="SOCIAL",
        configuration={"api_key": "test-key"},
        requires_api_key=True,
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def _make_strategy_info(**overrides) -> SearchStrategyInfo:
    """构造测试用 SearchStrategyInfo"""
    return SearchStrategyInfo(
        exact_queries=["Claude Code"],
        broad_queries=["Claude Code news"],
        english_queries=["Claude Code update"],
        **overrides,
    )


def _make_fetch_request(**overrides) -> FetchRequest:
    """构造测试用 FetchRequest"""
    base = {
        "subscription_id": "00000000-0000-0000-0000-000000000099",
        "search_strategy": _make_strategy_info(),
        "source": _make_source_info(),
    }
    base.update(overrides)
    return FetchRequest(**base)


class FakeAdapter(SourceAdapter):
    """测试用最小 Adapter 实现"""

    @property
    def source_code(self) -> str:
        return "fake_test"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SOCIAL

    async def validate_config(self, source: SourceInfo) -> None:
        if source.configuration is None:
            raise SourceNotConfiguredError(source.code)

    async def build_queries(self, request: FetchRequest) -> list[str]:
        queries = []
        for q in request.search_strategy.exact_queries or []:
            queries.append(f'"{q}"')
        for q in request.search_strategy.broad_queries or []:
            queries.append(q)
        return queries or ["*"]

    async def fetch(self, request: FetchRequest) -> FetchResult:
        count = min(request.max_items, 3)
        items = [
            await self.normalize(
                {
                    "id": f"fake-{i}",
                    "text": f"Fake item {i}",
                    "url": f"https://example.com/item/{i}",
                    "created_at": "2026-01-01T00:00:00+00:00",
                }
            )
            for i in range(count)
        ]
        return FetchResult(items=items, request_count=1, fetched_count=count)

    async def normalize(self, raw_item: dict) -> SourceItem:
        return SourceItem(
            external_id=str(raw_item["id"]),
            source_name=self.source_code,
            source_type=self.source_type.value,
            source_url=normalize_url(raw_item.get("url")),
            title=clean_text(raw_item.get("text")),
            published_at=validate_utc_datetime(
                datetime.fromisoformat(raw_item["created_at"]),
            ),
        )

    async def health_check(self, source: SourceInfo) -> bool:
        return source.configuration is not None


# ============================================================
# 1. 抽象 Adapter 不能实例化
# ============================================================


class TestAbstractAdapter:
    @pytest.mark.asyncio
    async def test_cannot_instantiate_abstract(self):
        """1. 抽象 Adapter 不能直接实例化"""
        with pytest.raises(TypeError):
            SourceAdapter()  # type: ignore[abstract]


# ============================================================
# 2-4. 注册表测试
# ============================================================


class TestRegistry:
    def setup_method(self):
        clear_registry()

    def teardown_method(self):
        clear_registry()

    def test_register_and_retrieve(self):
        """2. Fake Adapter 可注册和获取"""
        register_adapter(FakeAdapter)
        adapter = get_adapter("fake_test")
        assert adapter.source_code == "fake_test"
        assert adapter.source_type == SourceType.SOCIAL

    def test_duplicate_registration_fails(self):
        """3. 重复注册失败"""
        register_adapter(FakeAdapter)
        with pytest.raises(ValueError, match="already registered"):
            register_adapter(FakeAdapter)

    def test_unregistered_source_fails(self):
        """4. 未注册来源返回明确错误"""
        with pytest.raises(SourceNotConfiguredError) as exc_info:
            get_adapter("nonexistent_source")
        assert "nonexistent_source" in exc_info.value.message

    def test_list_registered(self):
        """注册列表正确"""
        register_adapter(FakeAdapter)
        codes = list_registered()
        assert codes == ["fake_test"]


# ============================================================
# 5. 查询构建
# ============================================================


class TestQueryBuilding:
    @pytest.mark.asyncio
    async def test_build_queries_correct(self):
        """5. 查询构建输入正确"""
        adapter = FakeAdapter()
        request = _make_fetch_request()
        queries = await adapter.build_queries(request)
        assert '"Claude Code"' in queries
        assert "Claude Code news" in queries

    @pytest.mark.asyncio
    async def test_build_queries_empty_strategy(self):
        """空策略返回默认查询"""
        adapter = FakeAdapter()
        strategy = SearchStrategyInfo()
        request = _make_fetch_request(search_strategy=strategy)
        queries = await adapter.build_queries(request)
        assert queries == ["*"]


# ============================================================
# 6-9. SourceItem 校验
# ============================================================


class TestSourceItemValidation:
    def test_valid_source_item(self):
        """6. SourceItem 校验通过"""
        item = SourceItem(
            external_id="post-123",
            source_name="twitter",
            source_type="SOCIAL",
            source_url="https://twitter.com/user/status/123",
            title="Test Post",
            published_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        assert item.external_id == "post-123"
        assert item.source_url.startswith("https://")

    def test_invalid_url_fails(self):
        """7. URL 非法时失败"""
        with pytest.raises(Exception):  # Pydantic ValidationError
            SourceItem(
                external_id="test",
                source_name="test",
                source_type="SOCIAL",
                source_url="ftp://bad-url.com",
            )

    def test_empty_external_id_fails(self):
        """8. external_id 为空时失败"""
        with pytest.raises(Exception):  # Pydantic ValidationError
            SourceItem(
                external_id="   ",
                source_name="test",
                source_type="SOCIAL",
            )

    def test_utc_time_handling(self):
        """9. UTC 时间处理"""
        # 有时区的时间应通过
        item = SourceItem(
            external_id="test",
            source_name="test",
            source_type="SOCIAL",
            published_at=datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC),
        )
        assert item.published_at is not None
        assert item.published_at.tzinfo is not None

    def test_none_url_allowed(self):
        """source_url=None 允许"""
        item = SourceItem(
            external_id="test",
            source_name="test",
            source_type="SOCIAL",
            source_url=None,
        )
        assert item.source_url is None

    def test_empty_url_becomes_none(self):
        """空字符串 URL 变为 None"""
        item = SourceItem(
            external_id="test",
            source_name="test",
            source_type="SOCIAL",
            source_url="   ",
        )
        assert item.source_url is None


# ============================================================
# 10. 文本清理
# ============================================================


class TestTextCleanup:
    def test_strip_whitespace(self):
        """10. 文本清理：strip 空格"""
        assert clean_text("  hello world  ") == "hello world"

    def test_empty_string_to_none(self):
        """空字符串转为 None"""
        assert clean_text("") is None

    def test_none_stays_none(self):
        """None 保持 None"""
        assert clean_text(None) is None

    def test_whitespace_only_to_none(self):
        """纯空格转为 None"""
        assert clean_text("   ") is None


# ============================================================
# 11. 批次数量限制
# ============================================================


class TestBatchSizeLimit:
    def test_within_limit(self):
        """11. 批次内数量不变"""
        items = list(range(100))
        result = validate_batch_size(items, max_items=500)
        assert len(result) == 100

    def test_exceeds_limit_truncated(self):
        """超出限制被截断"""
        items = list(range(600))
        result = validate_batch_size(items, max_items=500)
        assert len(result) == 500

    def test_default_limit(self):
        """默认限制 500"""
        items = list(range(600))
        result = validate_batch_size(items)
        assert len(result) == MAX_ITEMS_PER_BATCH


# ============================================================
# 12. raw_metadata 大小限制
# ============================================================


class TestMetadataSizeLimit:
    def test_small_metadata_passes(self):
        """12. 小元数据通过"""
        metadata = {"key": "value", "count": 42}
        result = truncate_raw_metadata(metadata)
        assert result == metadata

    def test_large_metadata_fails(self):
        """大元数据抛异常"""
        large_metadata = {"data": "x" * (MAX_RAW_METADATA_BYTES + 1000)}
        with pytest.raises(SourceNormalizationFailedError):
            truncate_raw_metadata(large_metadata)

    def test_none_metadata_passes(self):
        """None 元数据通过"""
        assert truncate_raw_metadata(None) is None


# ============================================================
# 13. 错误不泄露密钥
# ============================================================


class TestErrorSecurity:
    def test_request_failed_no_detail_in_message(self):
        """13. 错误不泄露 API Key"""
        exc = SourceRequestFailedError(
            source_code="twitter",
            status_code=500,
            detail="Response body contains sk-12345-secret-key",
        )
        assert "sk-12345" not in exc.message
        assert "secret-key" not in exc.message
        assert "twitter" in exc.message

    def test_normalization_error_no_detail_in_message(self):
        """标准化错误不泄露内部数据"""
        exc = SourceNormalizationFailedError(
            source_code="hackernews",
            detail="Raw data contains sensitive info",
        )
        assert "sensitive info" not in exc.message
        assert "hackernews" in exc.message


# ============================================================
# 14. Fake fetch 不访问网络
# ============================================================


class TestFakeFetch:
    @pytest.mark.asyncio
    async def test_fetch_returns_items(self):
        """14. Fake fetch 返回数据且不访问网络"""
        adapter = FakeAdapter()
        request = _make_fetch_request(max_items=2)
        result = await adapter.fetch(request)
        assert isinstance(result, FetchResult)
        assert len(result.items) == 2
        assert result.request_count == 1
        assert result.fetched_count == 2
        assert result.items[0].external_id == "fake-0"
        assert result.items[0].source_name == "fake_test"

    @pytest.mark.asyncio
    async def test_fetch_respects_max_items(self):
        """fetch 尊重 max_items"""
        adapter = FakeAdapter()
        request = _make_fetch_request(max_items=1)
        result = await adapter.fetch(request)
        assert len(result.items) == 1

    @pytest.mark.asyncio
    async def test_health_check_healthy(self):
        """health_check 正常返回"""
        adapter = FakeAdapter()
        source = _make_source_info()
        assert await adapter.health_check(source) is True

    @pytest.mark.asyncio
    async def test_health_check_unhealthy(self):
        """health_check 无配置返回 False"""
        adapter = FakeAdapter()
        source = _make_source_info(configuration=None)
        assert await adapter.health_check(source) is False

    @pytest.mark.asyncio
    async def test_validate_config_raises(self):
        """validate_config 配置缺失抛异常"""
        adapter = FakeAdapter()
        source = _make_source_info(configuration=None)
        with pytest.raises(SourceNotConfiguredError):
            await adapter.validate_config(source)


# ============================================================
# URL 标准化
# ============================================================


class TestNormalizeUrl:
    def test_valid_https(self):
        assert normalize_url("  https://example.com  ") == "https://example.com"

    def test_valid_http(self):
        assert normalize_url("http://example.com") == "http://example.com"

    def test_none_returns_none(self):
        assert normalize_url(None) is None

    def test_empty_returns_none(self):
        assert normalize_url("") is None

    def test_invalid_scheme_raises(self):
        with pytest.raises(SourceNormalizationFailedError):
            normalize_url("ftp://files.com")

    def test_no_scheme_raises(self):
        with pytest.raises(SourceNormalizationFailedError):
            normalize_url("example.com/path")


# ============================================================
# UTC 时间校验
# ============================================================


class TestUtcDatetime:
    def test_utc_datetime_passes(self):
        dt = datetime(2026, 1, 1, tzinfo=UTC)
        assert validate_utc_datetime(dt) == dt

    def test_none_returns_none(self):
        assert validate_utc_datetime(None) is None

    def test_naive_datetime_raises(self):
        with pytest.raises(SourceNormalizationFailedError):
            validate_utc_datetime(datetime(2026, 1, 1))

    def test_other_timezone_passes(self):
        """非 UTC 但有时区的时间也应通过"""
        from datetime import timedelta

        tz_plus8 = timezone(timedelta(hours=8))
        dt = datetime(2026, 1, 1, tzinfo=tz_plus8)
        assert validate_utc_datetime(dt) == dt
