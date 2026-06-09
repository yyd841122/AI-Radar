"""AI Hot Radar - 飞书机器人通知客户端

支持飞书自定义机器人 Webhook，包括签名验证、消息构建和发送。
"""

import base64
import hashlib
import hmac
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# 消息内容最大长度限制
MAX_TITLE_LENGTH = 100
MAX_SUMMARY_LENGTH = 200
MAX_URL_LENGTH = 500


class FeishuSendResult:
    """飞书消息发送结果。"""

    def __init__(
        self,
        success: bool,
        status_code: int | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        provider_message_id: str | None = None,
    ):
        self.success = success
        self.status_code = status_code
        self.error_code = error_code
        self.error_message = error_message
        self.provider_message_id = provider_message_id

    def __bool__(self) -> bool:
        return self.success


class FeishuClient:
    """飞书自定义机器人客户端。

    支持文本和富文本消息，带签名验证和重试机制。
    """

    def __init__(
        self,
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
        timeout: int | None = None,
        max_retries: int | None = None,
    ):
        """初始化飞书客户端。

        Args:
            webhook_url: Webhook URL（默认从环境变量读取）
            webhook_secret: Webhook 签名密钥（默认从环境变量读取）
            timeout: 请求超时时间（秒）
            max_retries: 最大重试次数
        """
        settings = get_settings()

        self.webhook_url = webhook_url or settings.FEISHU_WEBHOOK_URL
        self.webhook_secret = webhook_secret or settings.FEISHU_WEBHOOK_SECRET
        self.timeout = timeout or settings.FEISHU_TIMEOUT_SECONDS
        self.max_retries = max_retries or settings.FEISHU_MAX_RETRIES

        # 验证配置：去除空白字符后检查
        url_clean = (self.webhook_url or "").strip()
        self._enabled = bool(url_clean and url_clean.startswith(("http://", "https://")))

    @property
    def enabled(self) -> bool:
        """是否已启用（配置了有效的 Webhook URL）。"""
        return self._enabled

    def _generate_signature(self, timestamp: int) -> str:
        """生成飞书签名。

        飞书官方签名算法：
        - key = timestamp + "\n" + secret
        - msg = b""
        - digest = hmac.new(key.encode(), msg, digestmod=hashlib.sha256).digest()
        - sign = base64.b64encode(digest).decode("utf-8")

        Args:
            timestamp: 当前时间戳（秒）

        Returns:
            签名字符串
        """
        if not self.webhook_secret:
            return ""

        # 飞书官方算法：key = timestamp + "\n" + secret
        key = f"{timestamp}\n{self.webhook_secret}"
        # msg 为空字节
        msg = b""
        # HMAC-SHA256 计算
        digest = hmac.new(
            key.encode("utf-8"),
            msg,
            digestmod=hashlib.sha256,
        ).digest()

        # Base64 编码
        return base64.b64encode(digest).decode("utf-8")

    def _build_text_message(self, content: str) -> dict[str, Any]:
        """构建文本消息。

        Args:
            content: 文本内容

        Returns:
            飞书消息格式
        """
        return {
            "msg_type": "text",
            "content": {"text": content},
        }

    def _build_post_message(
        self,
        title: str,
        content: str,
        links: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """构建富文本消息。

        Args:
            title: 标题
            content: 正文内容
            links: 可选链接列表

        Returns:
            飞书富文本消息格式
        """
        # 构建文本段落元素
        paragraph_elements = [
            {
                "tag": "text",
                "text": content,
            }
        ]

        # 添加链接（如果有）
        if links:
            paragraph_elements.append({"tag": "text", "text": "\n\n来源："})
            for link in links[:5]:  # 最多显示 5 个链接
                paragraph_elements.append(
                    {
                        "tag": "a",
                        "text": link.get("name", "链接"),
                        "href": link.get("url", "")[:MAX_URL_LENGTH],
                    }
                )
                paragraph_elements.append({"tag": "text", "text": " "})

        return {
            "msg_type": "post",
            "content": {
                "post": {
                    "zh_cn": {
                        "title": title[:MAX_TITLE_LENGTH],
                        "content": [
                            paragraph_elements,  # 一个段落，是一个元素数组
                        ],
                    }
                }
            },
        }

    async def send(
        self,
        title: str,
        content: str,
        links: list[dict[str, str]] | None = None,
        use_rich_text: bool = True,
    ) -> FeishuSendResult:
        """发送飞书消息。

        Args:
            title: 消息标题
            content: 消息内容
            links: 可选链接列表 [{"name": "...", "url": "..."}]
            use_rich_text: 是否使用富文本格式（默认 True）

        Returns:
            发送结果
        """
        if not self.enabled:
            logger.debug("Feishu client not enabled, skipping send")
            return FeishuSendResult(success=False, error_code="not_enabled")

        # 构建消息
        if use_rich_text:
            message = self._build_post_message(title, content, links)
        else:
            message = self._build_text_message(f"{title}\n\n{content}")

        # 添加签名（如果配置了密钥）
        timestamp = int(datetime.now(UTC).timestamp())
        signature = self._generate_signature(timestamp)
        if signature:
            message["timestamp"] = str(timestamp)
            message["sign"] = signature

        # 发送请求（带重试）
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        self.webhook_url,
                        json=message,
                        headers={"Content-Type": "application/json"},
                    )

                    # 飞书成功响应：{"code": 0, "msg": "success"}
                    if response.status_code == 200:
                        data = response.json()
                        if data.get("code") == 0:
                            logger.info(
                                "Feishu message sent successfully, notification_id=%s",
                                uuid.uuid4().hex[:8],
                            )
                            return FeishuSendResult(
                                success=True,
                                status_code=response.status_code,
                            )
                        else:
                            # 飞书业务错误
                            error_code = data.get("code", "unknown")
                            error_msg = data.get("msg", "Unknown error")
                            logger.warning(
                                "Feishu business error: code=%s, msg=%s",
                                error_code,
                                error_msg,
                            )
                            # 业务错误不重试
                            return FeishuSendResult(
                                success=False,
                                status_code=response.status_code,
                                error_code=str(error_code),
                                error_message=error_msg,
                            )
                    else:
                        # HTTP 错误
                        logger.warning(
                            "Feishu HTTP error: status=%s, attempt=%s/%s",
                            response.status_code,
                            attempt + 1,
                            self.max_retries + 1,
                        )

                        # 可重试的错误码：429、5xx
                        if response.status_code in (429, 500, 502, 503, 504):
                            if attempt < self.max_retries:
                                last_error = f"HTTP {response.status_code}, will retry"
                                continue
                            else:
                                # 重试耗尽
                                return FeishuSendResult(
                                    success=False,
                                    status_code=response.status_code,
                                    error_code="retries_exhausted",
                                    error_message=last_error or f"HTTP {response.status_code}",
                                )

                        # 非重试错误
                        return FeishuSendResult(
                            success=False,
                            status_code=response.status_code,
                            error_code=f"http_{response.status_code}",
                            error_message=f"HTTP {response.status_code}: {response.text[:200]}",
                        )

            except httpx.TimeoutException:
                logger.warning(
                    "Feishu request timeout, attempt=%s/%s",
                    attempt + 1,
                    self.max_retries + 1,
                )
                if attempt < self.max_retries:
                    last_error = "timeout, will retry"
                    continue

                return FeishuSendResult(
                    success=False,
                    error_code="retries_exhausted",
                    error_message=last_error or "Request timeout",
                )

            except httpx.HTTPError as e:
                logger.warning(
                    "Feishu HTTP error: %s, attempt=%s/%s",
                    str(e),
                    attempt + 1,
                    self.max_retries + 1,
                )
                if attempt < self.max_retries:
                    last_error = str(e)
                    continue

                return FeishuSendResult(
                    success=False,
                    error_code="retries_exhausted",
                    error_message=last_error or str(e)[:200],
                )

            except Exception as e:
                logger.exception("Unexpected error sending Feishu message")
                return FeishuSendResult(
                    success=False,
                    error_code="unexpected",
                    error_message=str(e)[:200],
                )

        # 重试耗尽
        return FeishuSendResult(
            success=False,
            error_code="retries_exhausted",
            error_message=last_error or "Max retries exceeded",
        )
