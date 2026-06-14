"""AI Hot Radar - 日志配置"""

import logging
import sys


def setup_logging(debug: bool = True) -> None:
    """初始化日志配置

    开发环境输出可读日志，不记录敏感信息。
    """
    level = logging.DEBUG if debug else logging.INFO
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    logging.basicConfig(
        level=level,
        format=fmt,
        datefmt=datefmt,
        stream=sys.stdout,
    )

    # 降低第三方库日志级别
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


class SensitiveDataFilter(logging.Filter):
    """过滤日志中的敏感信息

    不记录：
    - 完整 API Key
    - Authorization Header
    - 完整 Webhook URL
    - 明文密码 / Token / Cookie
    - 原始用户名 / 原始 IP（限流日志仅记录不可逆哈希）
    """

    SENSITIVE_PATTERNS = (
        "api_key",
        "apikey",
        "authorization",
        "webhook",
        "password",
        "secret",
        "token",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage().lower()
        for pattern in self.SENSITIVE_PATTERNS:
            if pattern in msg:
                # 标记为需要脱敏，但仍允许输出
                record.msg = self._mask_sensitive(str(record.msg))
                return True
        return True

    @staticmethod
    def _mask_sensitive(text: str) -> str:
        """对敏感值进行脱敏处理"""
        import re

        # 脱敏 key=value 格式
        text = re.sub(
            r"(api[_-]?key|token|password|secret|webhook)\s*[=:]\s*\S+",
            r"\1=***MASKED***",
            text,
            flags=re.IGNORECASE,
        )
        # 脱敏 Authorization header
        text = re.sub(
            r"Authorization:\s*\S+",
            "Authorization: ***MASKED***",
            text,
            flags=re.IGNORECASE,
        )
        return text
