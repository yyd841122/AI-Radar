"""AI Hot Radar - OpenRouter Client 单元测试

使用 httpx MockTransport，不访问真实网络。
"""

import json

import httpx
import pytest

from app.clients.openrouter import (
    MockOpenRouterClient,
    OpenRouterClient,
    OpenRouterResponse,
    _generate_mock_strategy,
)
from app.core.exceptions import (
    OpenRouterAuthFailedError,
    OpenRouterNotConfiguredError,
    OpenRouterRateLimitedError,
    OpenRouterRequestFailedError,
    OpenRouterTimeoutError,
)

# ============================================================
# Mock 客户端测试
# ============================================================


class TestMockClient:
    @pytest.mark.asyncio
    async def test_mock_returns_json(self):
        """1. Mock 返回有效 JSON"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: AI"}],
        )
        assert resp.model == "mock"
        data = json.loads(resp.content)
        assert "original_topic" in data
        assert data["original_topic"] == "AI"

    @pytest.mark.asyncio
    async def test_mock_chinese_topic(self):
        """2. Mock 中文主题检测语言"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: 人工智能"}],
        )
        data = json.loads(resp.content)
        assert data["detected_language"] == "zh-CN"

    @pytest.mark.asyncio
    async def test_mock_english_topic(self):
        """3. Mock 英文主题检测语言"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: AI"}],
        )
        data = json.loads(resp.content)
        assert data["detected_language"] == "en"

    @pytest.mark.asyncio
    async def test_mock_domain_discovery_mode(self):
        """4. Mock 领域发现模式生成子主题"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: 科技\nMonitoring mode: domain_discovery"}],
        )
        data = json.loads(resp.content)
        assert len(data["subtopics"]) > 0

    @pytest.mark.asyncio
    async def test_mock_exact_monitoring_mode(self):
        """5. Mock 精确监控模式生成精确查询"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: GPT-4\nMonitoring mode: exact_monitoring"}],
        )
        data = json.loads(resp.content)
        assert len(data["exact_queries"]) > 0

    @pytest.mark.asyncio
    async def test_mock_does_not_access_network(self):
        """6. Mock 不访问网络（无异常即可）"""
        client = MockOpenRouterClient()
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "Topic: test"}],
        )
        assert resp.input_tokens > 0
        assert resp.output_tokens > 0


# ============================================================
# Mock 策略生成函数测试
# ============================================================


class TestMockStrategyGeneration:
    def test_generate_exact_strategy(self):
        """7. 精确模式策略结构正确"""
        result = _generate_mock_strategy("GPT-4", "exact_monitoring")
        assert result["original_topic"] == "GPT-4"
        assert result["monitoring_intent"] == "exact_monitoring"
        assert len(result["exact_queries"]) > 0

    def test_generate_domain_strategy(self):
        """8. 领域发现模式策略结构正确"""
        result = _generate_mock_strategy("科技", "domain_discovery")
        assert result["monitoring_intent"] == "domain_discovery"
        assert len(result["subtopics"]) > 0
        assert len(result["broad_queries"]) > 0

    def test_generate_chinese_detection(self):
        """9. 中文主题检测"""
        result = _generate_mock_strategy("人工智能", "exact_monitoring")
        assert result["detected_language"] == "zh-CN"

    def test_generate_english_detection(self):
        """10. 英文主题检测"""
        result = _generate_mock_strategy("Technology", "exact_monitoring")
        assert result["detected_language"] == "en"


# ============================================================
# 真实 Client 单元测试（使用 MockTransport）
# ============================================================


def _make_settings(monkeypatch, **overrides):
    """设置测试环境变量"""
    defaults = {
        "OPENROUTER_API_KEY": "test-key-123",
        "OPENROUTER_BASE_URL": "https://openrouter.ai/api/v1",
        "AI_FAST_MODEL": "test-model",
        "AI_ANALYSIS_MODEL": "test-analysis-model",
        "AI_FALLBACK_MODELS": "[]",
        "AI_REQUEST_TIMEOUT_SECONDS": "10",
        "AI_MAX_RETRIES": "1",
        "AI_MOCK_MODE": "false",
        "AI_MAX_PROMPT_CHARS": "8000",
        "AI_MAX_RESPONSE_TOKENS": "2000",
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        monkeypatch.setenv(key, str(value))


def _make_success_response(content: str = '{"choices":[]}', model: str = "test-model") -> httpx.Response:
    """构造成功的 OpenRouter 响应"""
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [
                {
                    "message": {"content": content, "role": "assistant"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 200},
        },
    )


class TestRealClient:
    @pytest.mark.asyncio
    async def test_successful_request(self, monkeypatch):
        """11. 成功请求返回正确响应"""
        _make_settings(monkeypatch)
        # 重新加载 settings
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()
        # 使用 mock transport 测试（通过 monkeypatch _single_request）
        original_content = '{"test": true}'
        mock_resp = OpenRouterResponse(
            content=original_content,
            model="test-model",
            input_tokens=50,
            output_tokens=100,
        )
        monkeypatch.setattr(client, "_single_request", lambda **kwargs: _async_return(mock_resp))

        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "test"}],
        )
        assert resp.content == original_content
        assert resp.model == "test-model"

    @pytest.mark.asyncio
    async def test_api_key_missing_raises(self, monkeypatch):
        """12. API Key 缺失抛出异常"""
        _make_settings(monkeypatch, OPENROUTER_API_KEY="")
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        with pytest.raises(OpenRouterNotConfiguredError):
            await client.chat_completion(messages=[{"role": "user", "content": "test"}])

    @pytest.mark.asyncio
    async def test_timeout_raises(self, monkeypatch):
        """13. 超时转换为 OpenRouterTimeoutError"""
        _make_settings(monkeypatch, AI_MAX_RETRIES=0)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        async def _timeout(**kwargs):
            raise OpenRouterTimeoutError()

        monkeypatch.setattr(client, "_single_request", _timeout)

        with pytest.raises(OpenRouterRequestFailedError):
            await client.chat_completion(messages=[{"role": "user", "content": "test"}])

    @pytest.mark.asyncio
    async def test_auth_failure_no_retry(self, monkeypatch):
        """14. 认证失败不重试"""
        _make_settings(monkeypatch, AI_MAX_RETRIES=3)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        call_count = 0

        async def _auth_fail(**kwargs):
            nonlocal call_count
            call_count += 1
            raise OpenRouterAuthFailedError()

        monkeypatch.setattr(client, "_single_request", _auth_fail)

        with pytest.raises(OpenRouterAuthFailedError):
            await client.chat_completion(messages=[{"role": "user", "content": "test"}])

        assert call_count == 1  # 不重试

    @pytest.mark.asyncio
    async def test_rate_limit_retries(self, monkeypatch):
        """15. 限流重试后 fallback"""
        _make_settings(monkeypatch, AI_MAX_RETRIES=1)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        call_count = 0

        async def _rate_limited(**kwargs):
            nonlocal call_count
            call_count += 1
            raise OpenRouterRateLimitedError()

        monkeypatch.setattr(client, "_single_request", _rate_limited)

        from app.core.exceptions import OpenRouterRequestFailedError

        with pytest.raises(OpenRouterRequestFailedError):
            await client.chat_completion(messages=[{"role": "user", "content": "test"}])

        assert call_count >= 1

    @pytest.mark.asyncio
    async def test_5xx_retries(self, monkeypatch):
        """16. 5xx 重试"""
        _make_settings(monkeypatch, AI_MAX_RETRIES=1)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()
        from app.core.exceptions import OpenRouterRequestFailedError

        call_count = 0

        async def _fail(**kwargs):
            nonlocal call_count
            call_count += 1
            raise OpenRouterRequestFailedError(status_code=500)

        monkeypatch.setattr(client, "_single_request", _fail)

        with pytest.raises(OpenRouterRequestFailedError):
            await client.chat_completion(messages=[{"role": "user", "content": "test"}])

        assert call_count >= 2

    @pytest.mark.asyncio
    async def test_response_parsing(self, monkeypatch):
        """17. 响应解析正确"""
        _make_settings(monkeypatch)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        resp_200 = httpx.Response(
            200,
            json={
                "model": "real-model",
                "choices": [{"message": {"content": "hello", "role": "assistant"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

        result = client._parse_response(resp_200)
        assert result.content == "hello"
        assert result.model == "real-model"
        assert result.input_tokens == 10
        assert result.output_tokens == 5

    @pytest.mark.asyncio
    async def test_401_raises_auth_failed(self, monkeypatch):
        """18. 401 转换为认证失败"""
        _make_settings(monkeypatch)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        resp_401 = httpx.Response(401, json={"error": "unauthorized"})
        with pytest.raises(OpenRouterAuthFailedError):
            client._parse_response(resp_401)

    @pytest.mark.asyncio
    async def test_429_raises_rate_limited(self, monkeypatch):
        """19. 429 转换为限流"""
        _make_settings(monkeypatch)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        resp_429 = httpx.Response(429, json={"error": "rate limited"})
        with pytest.raises(OpenRouterRateLimitedError):
            client._parse_response(resp_429)

    @pytest.mark.asyncio
    async def test_usage_no_tokens_safe(self, monkeypatch):
        """20. 无 usage 信息时安全处理"""
        _make_settings(monkeypatch)
        from app.core.config import Settings

        monkeypatch.setattr("app.core.config._settings", Settings())

        client = OpenRouterClient()

        resp_no_usage = httpx.Response(
            200,
            json={
                "model": "model",
                "choices": [{"message": {"content": "ok", "role": "assistant"}, "finish_reason": "stop"}],
            },
        )

        result = client._parse_response(resp_no_usage)
        assert result.input_tokens == 0
        assert result.output_tokens == 0


# ============================================================
# 辅助
# ============================================================


async def _async_return(value):
    """将值包装为协程返回值"""
    return value
