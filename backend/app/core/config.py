"""AI Hot Radar - 应用配置管理"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置，从环境变量和 .env 文件加载"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 应用基础配置
    APP_NAME: str = "AI Hot Radar"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_DEBUG: bool = True

    # 数据库
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/ai_radar.db"
    DATABASE_ECHO: bool = False
    DATABASE_POOL_PRE_PING: bool = True
    DATABASE_BUSY_TIMEOUT_MS: int = 5000

    # 前端地址（CORS）
    FRONTEND_ORIGIN: str = "http://localhost:3000"

    # OpenRouter AI 模型配置（逻辑角色，不写死模型 ID）
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    AI_FAST_MODEL: str = "google/gemini-2.0-flash-001"
    AI_ANALYSIS_MODEL: str = "google/gemini-3.5-flash"
    AI_FALLBACK_MODELS: str = "[]"  # JSON 数组字符串
    AI_REQUEST_TIMEOUT_SECONDS: int = 60
    AI_MAX_RETRIES: int = 2
    AI_MOCK_MODE: bool = False
    AI_MAX_PROMPT_CHARS: int = 8000
    AI_MAX_RESPONSE_TOKENS: int = 2000

    # 数据源 API Key
    TWITTERAPI_IO_API_KEY: str = ""
    TWITTERAPI_IO_BASE_URL: str = "https://api.twitterapi.io"
    TWITTERAPI_IO_TIMEOUT_SECONDS: int = 20
    TWITTERAPI_IO_MAX_QUERIES: int = 5
    TWITTERAPI_IO_MAX_REQUESTS_PER_SCAN: int = 10
    TWITTERAPI_IO_MAX_ITEMS: int = 50

    # 飞书通知
    FEISHU_WEBHOOK_URL: str = ""
    FEISHU_WEBHOOK_SECRET: str = ""
    FEISHU_TIMEOUT_SECONDS: int = 10
    FEISHU_MAX_RETRIES: int = 2

    # Email 通知
    EMAIL_ENABLED: bool = False
    EMAIL_HOST: str = ""
    EMAIL_PORT: int = 587
    EMAIL_USERNAME: str = ""
    EMAIL_PASSWORD: str = ""
    EMAIL_FROM_EMAIL: str = ""
    EMAIL_FROM_NAME: str = "AI Hot Radar"
    EMAIL_USE_TLS: bool = True
    EMAIL_TIMEOUT_SECONDS: int = 10

    # === 认证与授权（单管理员） ===
    # JWT 签名密钥。生产环境必须显式提供；开发环境若未提供则使用不安全的占位并允许启动。
    AUTH_JWT_SECRET: str = ""
    # JWT 算法。锁定 HS256。
    AUTH_JWT_ALGORITHM: str = "HS256"
    # 登录会话有效期（秒）。默认 12 小时。
    AUTH_SESSION_MAX_AGE_SECONDS: int = 12 * 60 * 60
    # 登录 Cookie 名称。
    AUTH_COOKIE_NAME: str = "ai_radar_session"
    # Cookie SameSite 策略。默认 Lax（既防 CSRF 又允许同站导航）。
    AUTH_COOKIE_SAMESITE: str = "lax"
    # 管理员用户名。
    ADMIN_USERNAME: str = "admin"
    # 管理员密码哈希（bcrypt）。生产环境必须显式提供。
    ADMIN_PASSWORD_HASH: str = ""

    # === 调度器单实例保护（v0.1 锁定） ===
    # 是否允许当前进程启动 APScheduler 任务。
    # 默认 True；测试可通过设置 False 旁路锁机制。
    SCHEDULER_ENABLED: bool = True
    # 调度器排他锁文件路径。相对路径基于 backend/ 解析。
    # 多进程部署时所有 worker 必须共享同一文件系统（不支持 NFS）。
    SCHEDULER_LOCK_PATH: str = "./data/.scheduler.lock"

    # === 登录端点速率限制（v0.1） ===
    # 总开关。生产必须 True；测试可显式 False 旁路限流。
    AUTH_LOGIN_RATE_LIMIT_ENABLED: bool = True
    # 滑动窗口长度（秒）。
    AUTH_LOGIN_WINDOW_SECONDS: int = 300
    # 单 IP 在窗口内允许的失败次数；超过后触发 429。
    AUTH_LOGIN_MAX_FAILURES_PER_IP: int = 10
    # 单用户名（哈希后）在窗口内允许的失败次数；超过后触发 429。
    AUTH_LOGIN_MAX_FAILURES_PER_USERNAME: int = 10
    # 触发封禁后的阻断时长（秒）。
    AUTH_LOGIN_BLOCK_SECONDS: int = 600
    # 成功登录后是否立即重置对应用户名失败计数（推荐 True）。
    AUTH_LOGIN_RESET_USERNAME_ON_SUCCESS: bool = True
    # 进程内 LRU 缓存容量（条目数），用于快速命中已封禁的键，避免高频 SQLite 查询。
    AUTH_LOGIN_CACHE_SIZE: int = 1024
    # 可信代理 IP 列表（逗号分隔），仅当请求直接来自这些 IP 时
    # 才允许读取 X-Forwarded-For / X-Real-IP 头。生产应填 Nginx 反代 127.0.0.1。
    AUTH_TRUSTED_PROXY_IPS: str = ""

    # === 数据库备份与恢复（v0.1） ===
    # 备份根目录（相对路径基于 backend/ 解析）。不得位于前端静态目录或 Web 根。
    BACKUP_DIRECTORY: str = "./backups"
    # 备份保留天数。0 表示仅按数量保留。
    BACKUP_RETENTION_DAYS: int = 14
    # 备份保留最大数量。最少 1。
    BACKUP_RETENTION_COUNT: int = 30
    # 是否同时备份 Scheduler 数据库。
    BACKUP_INCLUDE_SCHEDULER_DB: bool = True
    # 备份创建后是否立即执行 schema / integrity 校验（推荐 True）。
    BACKUP_VERIFY_AFTER_CREATE: bool = True
    # Scheduler 数据库路径（相对路径基于 backend/ 解析）。
    # 留空时使用 services/scheduler_service.py 内置默认。
    SCHEDULER_DB_PATH: str = ""


_settings: Settings | None = None


def get_settings() -> Settings:
    """获取全局配置单例"""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
