"""邮件通知客户端测试

全部使用 Mock，不发送真实邮件。
"""
import smtplib
from unittest.mock import MagicMock, Mock, patch

import pytest

from app.services.email_notifier import (
    EmailClient,
    EmailSendResult,
)


class TestEmailClient:
    """测试邮件客户端。"""

    def test_client_not_enabled_when_email_disabled(self):
        """测试 EMAIL_ENABLED=false 时客户端不启用。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            mock_settings.return_value.EMAIL_ENABLED = False
            client = EmailClient()
            assert not client.enabled

    def test_client_not_enabled_without_config(self):
        """测试未配置时客户端不启用。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            mock_settings.return_value.EMAIL_ENABLED = True
            mock_settings.return_value.EMAIL_HOST = ""
            client = EmailClient()
            assert not client.enabled

    def test_client_enabled_with_config(self):
        """测试正确配置时客户端启用。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            mock_settings.return_value.EMAIL_ENABLED = True
            mock_settings.return_value.EMAIL_HOST = "smtp.example.com"
            mock_settings.return_value.EMAIL_FROM_EMAIL = "noreply@example.com"
            client = EmailClient()
            assert client.enabled

    @pytest.mark.asyncio
    async def test_send_when_not_enabled(self):
        """测试未启用时发送返回失败。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            mock_settings.return_value.EMAIL_ENABLED = False
            client = EmailClient()
            result = await client.send(
                to_email="test@example.com",
                subject="test",
                text_content="test",
            )
            assert not result.success
            assert result.error_code == "not_enabled"

    @pytest.mark.asyncio
    async def test_send_without_recipient(self):
        """测试无收件人时返回失败。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            mock_settings.return_value.EMAIL_ENABLED = True
            mock_settings.return_value.EMAIL_HOST = "smtp.example.com"
            mock_settings.return_value.EMAIL_FROM_EMAIL = "noreply@example.com"
            client = EmailClient()
            result = await client.send(
                to_email="",
                subject="test",
                text_content="test",
            )
            assert not result.success
            assert result.error_code == "no_recipient"

    @pytest.mark.asyncio
    async def test_send_success(self):
        """测试成功发送邮件。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 587
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = True
            settings.EMAIL_TIMEOUT_SECONDS = 10
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = Mock(return_value=mock_smtp)
            mock_smtp.__exit__ = Mock(return_value=False)
            mock_smtp.starttls = Mock()
            mock_smtp.login = Mock()
            mock_smtp.send_message = Mock()

            with patch("smtplib.SMTP", return_value=mock_smtp):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test Subject",
                    text_content="Test Content",
                    html_content="<p>Test HTML</p>",
                )

        assert result.success
        assert mock_smtp.starttls.called
        assert mock_smtp.send_message.called

    @pytest.mark.asyncio
    async def test_send_auth_failure(self):
        """测试 SMTP 认证失败。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 587
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = True
            settings.EMAIL_USERNAME = "user"
            settings.EMAIL_PASSWORD = "pass"
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP with auth failure
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = Mock(return_value=mock_smtp)
            mock_smtp.__exit__ = Mock(return_value=False)
            mock_smtp.starttls = Mock()
            mock_smtp.login = Mock(side_effect=smtplib.SMTPAuthenticationError(500, b"Auth failed"))

            with patch("smtplib.SMTP", return_value=mock_smtp):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test",
                    text_content="Test",
                )

        assert not result.success
        assert result.error_code == "auth_failed"

    @pytest.mark.asyncio
    async def test_send_timeout(self):
        """测试超时错误。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 587
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = True
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP with timeout
            with patch("smtplib.SMTP", side_effect=TimeoutError("Connection timeout")):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test",
                    text_content="Test",
                )

        assert not result.success
        assert result.error_code == "timeout"

    @pytest.mark.asyncio
    async def test_send_smtp_error(self):
        """测试 SMTP 错误。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 587
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = True
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP with generic error
            with patch("smtplib.SMTP", side_effect=smtplib.SMTPException("SMTP error")):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test",
                    text_content="Test",
                )

        assert not result.success
        assert result.error_code == "smtp_error"

    @pytest.mark.asyncio
    async def test_send_without_tls(self):
        """测试不使用 TLS 的发送。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 25
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = False
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = Mock(return_value=mock_smtp)
            mock_smtp.__exit__ = Mock(return_value=False)
            mock_smtp.send_message = Mock()

            with patch("smtplib.SMTP", return_value=mock_smtp):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test",
                    text_content="Test",
                )

        assert result.success
        assert not mock_smtp.starttls.called
        assert mock_smtp.send_message.called

    @pytest.mark.asyncio
    async def test_send_without_auth(self):
        """测试无认证的发送。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 25
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = False
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = Mock(return_value=mock_smtp)
            mock_smtp.__exit__ = Mock(return_value=False)
            mock_smtp.send_message = Mock()

            with patch("smtplib.SMTP", return_value=mock_smtp):
                result = await client.send(
                    to_email="test@example.com",
                    subject="Test",
                    text_content="Test",
                )

        assert result.success
        assert not mock_smtp.login.called
        assert mock_smtp.send_message.called

    @pytest.mark.asyncio
    async def test_content_truncation(self):
        """测试内容截断。"""
        with patch("app.services.email_notifier.get_settings") as mock_settings:
            settings = Mock()
            settings.EMAIL_ENABLED = True
            settings.EMAIL_HOST = "smtp.example.com"
            settings.EMAIL_PORT = 587
            settings.EMAIL_FROM_EMAIL = "noreply@example.com"
            settings.EMAIL_FROM_NAME = "AI Hot Radar"
            settings.EMAIL_USE_TLS = True
            settings.EMAIL_USERNAME = ""
            settings.EMAIL_PASSWORD = ""
            mock_settings.return_value = settings

            client = EmailClient()

            # Mock SMTP
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = Mock(return_value=mock_smtp)
            mock_smtp.__exit__ = Mock(return_value=False)
            mock_smtp.starttls = Mock()
            mock_smtp.send_message = Mock()

            with patch("smtplib.SMTP", return_value=mock_smtp):
                # 发送超长主题和内容
                long_subject = "A" * 200
                long_content = "B" * 20000

                result = await client.send(
                    to_email="test@example.com",
                    subject=long_subject,
                    text_content=long_content,
                )

        assert result.success
        # 验证主题被截断
        sent_message = mock_smtp.send_message.call_args[0][0]
        assert len(sent_message["Subject"]) <= 100
        # 验证内容被截断（应该小于原始长度 20000）
        content_length = len(sent_message.get_body().get_content())
        assert content_length < 20000, f"Content should be truncated, but got {content_length} chars"


class TestEmailSendResult:
    """测试邮件发送结果。"""

    def test_success_result(self):
        """测试成功结果。"""
        result = EmailSendResult(success=True)
        assert result.success
        assert bool(result) is True

    def test_failure_result(self):
        """测试失败结果。"""
        result = EmailSendResult(
            success=False,
            error_code="test_error",
            error_message="Test error message",
        )
        assert not result.success
        assert result.error_code == "test_error"
        assert result.error_message == "Test error message"
        assert bool(result) is False

    def test_result_with_provider_message_id(self):
        """测试包含提供商消息 ID 的结果。"""
        result = EmailSendResult(
            success=True,
            provider_message_id="msg-123",
        )
        assert result.success
        assert result.provider_message_id == "msg-123"
