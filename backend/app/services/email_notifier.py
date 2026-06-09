"""AI Hot Radar - 邮件通知客户端

支持 SMTP 邮件发送，包括纯文本和 HTML 邮件。
"""

import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# 内容限制
MAX_SUBJECT_LENGTH = 100
MAX_BODY_LENGTH = 10000


class EmailSendResult:
    """邮件发送结果。"""

    def __init__(
        self,
        success: bool,
        error_code: str | None = None,
        error_message: str | None = None,
        provider_message_id: str | None = None,
    ):
        self.success = success
        self.error_code = error_code
        self.error_message = error_message
        self.provider_message_id = provider_message_id

    def __bool__(self) -> bool:
        return self.success


class EmailClient:
    """邮件发送客户端。

    支持 SMTP 发送，包括 TLS、认证和超时控制。
    """

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        from_email: str | None = None,
        from_name: str | None = None,
        use_tls: bool | None = None,
        timeout: int | None = None,
    ):
        """初始化邮件客户端。

        Args:
            host: SMTP 服务器地址
            port: SMTP 端口
            username: SMTP 用户名
            password: SMTP 密码
            from_email: 发件人邮箱
            from_name: 发件人名称
            use_tls: 是否使用 TLS
            timeout: 连接超时（秒）
        """
        settings = get_settings()

        self.host = host or settings.EMAIL_HOST
        self.port = port or settings.EMAIL_PORT
        self.username = username or settings.EMAIL_USERNAME
        self.password = password or settings.EMAIL_PASSWORD
        self.from_email = from_email or settings.EMAIL_FROM_EMAIL
        self.from_name = from_name or settings.EMAIL_FROM_NAME
        self.use_tls = use_tls if use_tls is not None else settings.EMAIL_USE_TLS
        self.timeout = timeout or settings.EMAIL_TIMEOUT_SECONDS

        # 检查是否启用
        self._enabled = bool(
            settings.EMAIL_ENABLED
            and self.host
            and self.from_email
        )

    @property
    def enabled(self) -> bool:
        """是否已启用。"""
        return self._enabled

    async def send(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str | None = None,
    ) -> EmailSendResult:
        """发送邮件。

        Args:
            to_email: 收件人邮箱
            subject: 邮件主题
            text_content: 纯文本内容
            html_content: HTML 内容（可选）

        Returns:
            发送结果
        """
        if not self.enabled:
            return EmailSendResult(
                success=False,
                error_code="not_enabled",
                error_message="Email client not enabled",
            )

        if not to_email:
            return EmailSendResult(
                success=False,
                error_code="no_recipient",
                error_message="No recipient email address",
            )

        # 截断过长的内容
        subject = subject[:MAX_SUBJECT_LENGTH]
        text_content = text_content[:MAX_BODY_LENGTH]
        if html_content:
            html_content = html_content[:MAX_BODY_LENGTH]

        try:
            # 创建邮件消息
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = formataddr((self.from_name, self.from_email))
            msg["To"] = to_email

            # 设置纯文本内容
            msg.set_content(text_content)

            # 如果有 HTML 内容，添加为替代内容
            if html_content:
                msg.add_alternative(html_content, subtype="html")

            # 同步发送 SMTP（使用 timeout）
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as server:
                if self.use_tls:
                    server.starttls()

                # 如果有用户名和密码，进行认证
                if self.username and self.password:
                    server.login(self.username, self.password)

                # 发送邮件
                server.send_message(msg)

            logger.info(
                "Email sent successfully: to=%s, subject=%s",
                to_email,
                subject,
            )

            return EmailSendResult(success=True)

        except smtplib.SMTPAuthenticationError as e:
            logger.warning("Email authentication failed: %s", e)
            return EmailSendResult(
                success=False,
                error_code="auth_failed",
                error_message="SMTP authentication failed",
            )

        except smtplib.SMTPException as e:
            logger.warning("Email SMTP error: %s", e)
            return EmailSendResult(
                success=False,
                error_code="smtp_error",
                error_message=str(e),
            )

        except TimeoutError as e:
            logger.warning("Email timeout: %s", e)
            return EmailSendResult(
                success=False,
                error_code="timeout",
                error_message="Connection timeout",
            )

        except Exception as e:
            logger.exception("Email sending error: %s", e)
            return EmailSendResult(
                success=False,
                error_code="unknown",
                error_message=str(e),
            )
