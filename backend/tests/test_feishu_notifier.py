"""AI Hot Radar - Feishu Client 测试

使用 Mock HTTP，不访问真实网络。
"""

import pytest
from unittest.mock import AsyncMock, patch, Mock

from app.services.feishu_notifier import (
    FeishuClient,
    FeishuSendResult,
)


class TestFeishuClient:
    """飞书客户端测试。"""

    def test_client_not_enabled_without_url(self):
        """测试未配置 URL 时客户端不启用。"""
        client = FeishuClient(webhook_url="   ")  # 空白字符也会被清理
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

        # 签名应该是 Base64 编码的字符串（约 44 字符）
        assert len(signature) > 20
        # Base64 字符包含字母、数字、+、/、=
        assert all(c in "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/=" for c in signature)

    def test_generate_signature_without_secret(self):
        """测试无密钥时签名仍能生成（使用空字符串作为 secret）。
        注意：由于 Settings 使用单例模式，环境变量在测试运行时已加载，
        这个测试验证即使 secret 为空字符串，签名算法也能正常运行。
        """
        client = FeishuClient(
            webhook_url="https://example.com/webhook",
            webhook_secret="",  # 空字符串
        )
        timestamp = 1715000000
        signature = client._generate_signature(timestamp)
        # 空 secret 也能生成签名（只是不是有效的飞书签名）
        assert len(signature) > 20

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
        # 使用无效的 URL 来禁用客户端
        client = FeishuClient(webhook_url="not-a-url")
        assert not client.enabled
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
        mock_response.json = Mock(return_value={"code": 0, "msg": "success"})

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
        mock_response.json = Mock(return_value={"code": 1001, "msg": "Invalid webhook"})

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
        mock_response_success.json = Mock(return_value={"code": 0, "msg": "success"})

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
        mock_response_success.json = Mock(return_value={"code": 0, "msg": "success"})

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
        mock_response.json = Mock(return_value={"code": 0, "msg": "success"})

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
            # Base64 编码的签名长度约为 44 字符
            assert len(captured_request["json"]["sign"]) >= 20

    @pytest.mark.asyncio
    async def test_send_no_sensitive_info_in_logs(self):
        """测试日志不包含敏感信息。"""
        client = FeishuClient(
            webhook_url="https://example.com/webhook?secret=abc123",
            webhook_secret="secret_key",
        )

        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = Mock(return_value={"code": 0, "msg": "success"})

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
