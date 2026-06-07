"""AI Hot Radar - OpenRouter Client

负责 HTTP 请求、认证、超时、重试、fallback、usage 提取、安全错误转换。
不负责 Subscription 业务规则、SearchStrategy 版本管理、数据库存储。
"""

import json
import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import (
    OpenRouterAuthFailedError,
    OpenRouterNotConfiguredError,
    OpenRouterRateLimitedError,
    OpenRouterRequestFailedError,
    OpenRouterTimeoutError,
)

logger = logging.getLogger(__name__)

# 不重试的 HTTP 状态码
_NO_RETRY_STATUS_CODES = {401, 403}
# 可重试的 HTTP 状态码
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class OpenRouterResponse:
    """OpenRouter 响应封装"""

    def __init__(
        self,
        content: str,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        finish_reason: str | None = None,
    ):
        self.content = content
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.finish_reason = finish_reason


class OpenRouterClient:
    """OpenRouter HTTP 客户端"""

    def __init__(self):
        self._settings = get_settings()

    @property
    def _api_key(self) -> str:
        return self._settings.OPENROUTER_API_KEY

    @property
    def _base_url(self) -> str:
        return self._settings.OPENROUTER_BASE_URL

    @property
    def _timeout(self) -> float:
        return float(self._settings.AI_REQUEST_TIMEOUT_SECONDS)

    @property
    def _max_retries(self) -> int:
        return self._settings.AI_MAX_RETRIES

    def _get_model_list(self, model_role: str | None = None) -> list[str]:
        """获取模型列表：主模型 + fallback 模型"""
        models: list[str] = []
        if model_role == "analysis":
            models.append(self._settings.AI_ANALYSIS_MODEL)
        else:
            models.append(self._settings.AI_FAST_MODEL)

        try:
            fallback = json.loads(self._settings.AI_FALLBACK_MODELS)
            if isinstance(fallback, list):
                models.extend(m for m in fallback if isinstance(m, str) and m not in models)
        except (json.JSONDecodeError, TypeError):
            pass

        return models

    def _build_headers(self) -> dict[str, str]:
        """构建请求头，不记录完整 Key"""
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://ai-hot-radar.local",
            "X-Title": "AI Hot Radar",
        }

    async def chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        model_role: str | None = None,
        max_tokens: int | None = None,
    ) -> OpenRouterResponse:
        """发送 Chat Completion 请求，支持重试和 fallback。

        Args:
            messages: OpenAI 格式消息列表
            model_role: 模型角色（fast/analysis）
            max_tokens: 最大输出 token 数

        Returns:
            OpenRouterResponse

        Raises:
            OpenRouterNotConfiguredError: API Key 未配置
            OpenRouterAuthFailedError: 认证失败
            OpenRouterTimeoutError: 超时
            OpenRouterRateLimitedError: 限流
            OpenRouterRequestFailedError: 其他请求失败
        """
        if not self._api_key:
            raise OpenRouterNotConfiguredError()

        models = self._get_model_list(model_role)
        if not models:
            raise OpenRouterNotConfiguredError()

        effective_max_tokens = max_tokens or self._settings.AI_MAX_RESPONSE_TOKENS

        for model in models:
            response = await self._try_model(
                model=model,
                messages=messages,
                max_tokens=effective_max_tokens,
            )
            if response is not None:
                return response

            # 如果到这里说明该模型失败了，继续下一个

        # 所有模型都失败
        raise OpenRouterRequestFailedError(detail="All models failed")

    async def _try_model(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
    ) -> OpenRouterResponse | None:
        """尝试单个模型，带重试"""
        backoff = 1.0

        for attempt in range(self._max_retries + 1):
            try:
                return await self._single_request(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens,
                )
            except OpenRouterAuthFailedError:
                # 认证失败不重试
                raise
            except OpenRouterTimeoutError:
                if attempt < self._max_retries:
                    logger.warning("Model %s timeout (attempt %d), retrying...", model, attempt + 1)
                    await self._async_sleep(backoff)
                    backoff *= 2
                    continue
                logger.error("Model %s timeout after %d attempts", model, attempt + 1)
                return None
            except OpenRouterRateLimitedError:
                if attempt < self._max_retries:
                    logger.warning("Model %s rate limited (attempt %d), retrying...", model, attempt + 1)
                    await self._async_sleep(backoff * 2)
                    backoff *= 2
                    continue
                logger.error("Model %s rate limited after %d attempts", model, attempt + 1)
                return None
            except OpenRouterRequestFailedError as e:
                if attempt < self._max_retries:
                    logger.warning("Model %s request failed (attempt %d): %s", model, attempt + 1, e.message)
                    await self._async_sleep(backoff)
                    backoff *= 2
                    continue
                logger.error("Model %s failed after %d attempts", model, attempt + 1)
                return None

        return None

    async def _single_request(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
    ) -> OpenRouterResponse:
        """单次 HTTP 请求"""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                resp = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._build_headers(),
                    json=payload,
                )
            except httpx.TimeoutException:
                raise OpenRouterTimeoutError()
            except httpx.ConnectError:
                raise OpenRouterRequestFailedError(detail="Connection failed")
            except httpx.HTTPError as e:
                raise OpenRouterRequestFailedError(detail=str(e))

        return self._parse_response(resp)

    def _parse_response(self, resp: httpx.Response) -> OpenRouterResponse:
        """解析 HTTP 响应，转换错误"""
        if resp.status_code in _NO_RETRY_STATUS_CODES:
            raise OpenRouterAuthFailedError()

        if resp.status_code == 429:
            raise OpenRouterRateLimitedError()

        if resp.status_code >= 500:
            raise OpenRouterRequestFailedError(status_code=resp.status_code)

        if resp.status_code != 200:
            raise OpenRouterRequestFailedError(
                status_code=resp.status_code,
                detail="Unexpected status code",
            )

        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError) as e:
            raise OpenRouterRequestFailedError(detail=f"Invalid JSON response: {e}")

        # 提取内容
        choices = data.get("choices", [])
        if not choices:
            raise OpenRouterRequestFailedError(detail="No choices in response")

        message = choices[0].get("message", {})
        content = message.get("content", "")
        finish_reason = choices[0].get("finish_reason")

        # 提取模型名
        actual_model = data.get("model", "")

        # 提取 usage
        usage = data.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0) or 0
        output_tokens = usage.get("completion_tokens", 0) or 0

        return OpenRouterResponse(
            content=content,
            model=actual_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )

    @staticmethod
    async def _async_sleep(seconds: float) -> None:
        """异步等待"""
        import asyncio

        await asyncio.sleep(seconds)


class MockOpenRouterClient:
    """Mock 模式客户端，不访问网络"""

    async def chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        model_role: str | None = None,
        max_tokens: int | None = None,
    ) -> OpenRouterResponse:
        """返回基于 Subscription 主题的 Mock 结构化策略"""
        # 从 messages 中提取主题和监控模式信息
        topic = ""
        monitoring_mode = "exact_monitoring"
        for msg in messages:
            content = msg.get("content", "")
            if "topic" in content.lower() and ":" in content:
                for line in content.split("\n"):
                    line = line.strip()
                    if line.lower().startswith("topic"):
                        topic = line.split(":", 1)[1].strip().strip('"').strip("'")
                    if "monitoring" in line.lower() and "mode" in line.lower():
                        mode_val = line.split(":", 1)[1].strip().strip('"').strip("'")
                        if "domain" in mode_val.lower():
                            monitoring_mode = "domain_discovery"

        mock_result = _generate_mock_strategy(topic, monitoring_mode)

        return OpenRouterResponse(
            content=json.dumps(mock_result, ensure_ascii=False),
            model="mock",
            input_tokens=100,
            output_tokens=500,
            finish_reason="stop",
        )


def _generate_mock_strategy(topic: str, monitoring_mode: str) -> dict[str, Any]:
    """根据主题和模式生成 Mock 策略"""
    result: dict[str, Any] = {
        "original_topic": topic or "Test Topic",
        "normalized_topic": topic.title() if topic else "Test Topic",
        "detected_language": "zh-CN" if any("一" <= c <= "鿿" for c in topic) else "en",
        "monitoring_intent": monitoring_mode,
        "entities": [],
        "subtopics": [],
        "synonyms": [],
        "aliases": [],
        "english_queries": [],
        "chinese_queries": [],
        "other_language_queries": [],
        "exact_queries": [],
        "broad_queries": [],
        "negative_keywords": [],
        "suggested_sources": [],
        "ambiguities": [],
        "split_recommended": False,
        "split_suggestions": [],
    }

    if monitoring_mode == "domain_discovery":
        result["subtopics"] = [f"{topic} subtopic 1", f"{topic} subtopic 2"]
        result["broad_queries"] = [topic, f"latest {topic} news"]
        result["english_queries"] = [f"{topic} trends"]
        result["negative_keywords"] = ["spam", "advertisement"]
        result["suggested_sources"] = ["hackernews", "rss"]
    else:
        result["exact_queries"] = [f'"{topic}"']
        result["aliases"] = [f"{topic} alias"]
        result["english_queries"] = [topic]
        result["suggested_sources"] = ["twitter", "rss"]

    return result


def get_openrouter_client() -> OpenRouterClient | MockOpenRouterClient:
    """根据配置返回真实或 Mock 客户端"""
    settings = get_settings()
    if settings.AI_MOCK_MODE:
        logger.warning("AI Mock mode is ENABLED - responses are simulated, not from real AI")
        return MockOpenRouterClient()
    return OpenRouterClient()
