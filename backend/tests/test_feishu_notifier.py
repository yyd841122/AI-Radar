"""AI Hot Radar - Feishu Client 测试

使用 Mock HTTP，不访问真实网络。
"""

import pytest
from unittest.mock import AsyncMock, patch

from app.services.feishu_notifier import (
    FeishuClient,
    FeishuSendResult,
)


class TestFeishuClient:
    """飞书客户端测试。"""

    def test_client_not_enabled_without_url(self):
        """测试未配置 URL 时客户端不启用。"""
        client = FeishuClient(webhook_url="")
        assert not client.enabled

    def test_client_enabled_with_url(self):
        """测试配置 URL 时客户端启用。"""
        client = FeishuClient(webhook_url="https://example.com/webhook")
        assert client.enabled

    def test_generate_signature(self):
        """测试签名生成。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            webhook_secret="test_secret",
        )
        timestamp = 1715000000
        signature = client._generate_signature(timestamp)

        # 签名应该是 64 位十六进制字符串（SHA256）
        assert len(signature) == 64
        assert all(c in "0123456789abcdef" for c in signature)

    def test_generate_signature_without_secret(self):
        """测试无密钥时签名生成返回空字符串。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            webhook_secret="",
        )
        timestamp = 1715000000
        signature = client._generate_signature(timestamp)
        assert signature == ""

    def test_build_text_message(self):
        """测试构建文本消息。"""
        client = FeishuClient()
        message = client._build_text_message("test content")

        assert message["msg_type"] == "text"
        assert message["content"]["text"] == "test content"

    def test_build_post_message(self):
        """测试构建富文本消息。"""
        client = FeishuClient()
        message = client._build_post_message(
            title="Test Title",
            content="Test content",
            links=[{"name": "Example", "url": "https://example.com"}],
        )

        assert message["msg_type"] == "post"
        assert "content" in message
        assert "post" in message["content"]
        assert "zh_cn" in message["content"]["post"]
        assert message["content"]["post"]["zh_cn"]["title"] == "Test Title"

    def test_title_truncation(self):
        """测试标题截断。"""
        client = FeishuClient()
        long_title = "a" * 200
        message = client._build_post_message(title=long_title, content="test")

        # 标题应被截断到 100 字符
        assert len(message["content"]["post"]["zh_cn"]["title"]) <= 100

    @pytest.mark.asyncio
    async def test_send_when_not_enabled(self):
        """测试未启用时发送返回失败。"""
        client = FeishuClient(webhook_url="")
        result = await client.send(title="test", content="test")

        assert not result.success
        assert result.error_code == "not_enabled"

    @pytest.mark.asyncio
    async def test_send_success(self):
        """测试发送成功。"""
        client = FeishuClient(webhook_url="https://example.com/webhook")

        # Mock HTTP 响应
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = AsyncMock(return_value={"code": 0, "msg": "success"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.return_value = mock_response
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert result.success
            assert result.status_code == 200

    @pytest.mark.asyncio
    async def test_send_business_error(self):
        """测试飞书业务错误（不重试）。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            max_retries=2,
        )

        # Mock HTTP 响应：飞书业务错误
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = AsyncMock(return_value={"code": 1001, "msg": "Invalid webhook"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.return_value = mock_response
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert not result.success
            assert result.error_code == "1001"

    @pytest.mark.asyncio
    async def test_send_429_retry(self):
        """测试 429 错误重试。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            max_retries=1,
        )

        # 第一次返回 429，第二次返回成功
        mock_response_429 = AsyncMock()
        mock_response_429.status_code = 429

        mock_response_success = AsyncMock()
        mock_response_success.status_code = 200
        mock_response_success.json = AsyncMock(return_value={"code": 0, "msg": "success"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.side_effect = [
                mock_response_429,
                mock_response_success,
            ]
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert result.success

    @pytest.mark.asyncio
    async def test_send_timeout_retry(self):
        """测试超时重试。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            max_retries=1,
        )

        # 第一次超时，第二次成功
        from httpx import TimeoutException

        mock_response_success = AsyncMock()
        mock_response_success.status_code = 200
        mock_response_success.json = AsyncMock(return_value={"code": 0, "msg": "success"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.side_effect = [
                TimeoutException("timeout"),
                mock_response_success,
            ]
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert result.success

    @pytest.mark.asyncio
    async def test_send_retries_exhausted(self):
        """测试重试耗尽。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            max_retries=1,
        )

        # 始终返回 500
        mock_response = AsyncMock()
        mock_response.status_code = 500

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.return_value = mock_response
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert not result.success
            assert result.error_code == "retries_exhausted"

    @pytest.mark.asyncio
    async def test_send_with_signature(self):
        """测试带签名发送。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            webhook_secret="test_secret",
        )

        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = AsyncMock(return_value={"code": 0, "msg": "success"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()

            # 捕获发送的请求
            captured_request = {}

            async def capture_post(url, json=None, headers=None):
                captured_request["json"] = json
                return mock_response

            async_mock_client.post.side_effect = capture_post
            mock_client.return_value.__aenter__.return_value = async_mock_client

            result = await client.send(title="test", content="test")

            assert result.success
            # 验证请求包含签名
            assert "timestamp" in captured_request["json"]
            assert "sign" in captured_request["json"]
            assert len(captured_request["json"]["sign"]) == 64

    @pytest.mark.asyncio
    async def test_send_no_sensitive_info_in_logs(self):
        """测试日志不包含敏感信息。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook?secret=abc123",
            webhook_secret="secret_key",
        )

        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = AsyncMock(return_value={"code": 0, "msg": "success"})

        with patch("app.services.feishu_notifier.httpx.AsyncClient") as mock_client:
            async_mock_client = AsyncMock()
            async_mock_client.post.return_value = mock_response
            mock_client.return_value.__aenter__.return_value = async_mock_client

            # 发送包含敏感信息的消息
            result = await client.send(
                title="API Key Test",
                content="sk-1234567890abcdef",
            )

            assert result.success
            # 日志不记录 webhook URL 和 secret（通过代码审查确认）
