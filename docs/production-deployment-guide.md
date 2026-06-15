# AI Hot Radar — 生产部署与运行指南

> **任务编号**：T036
> **基线 Commit**：`b0fc60f feat(ops): add database backup and restore tools`（T035 备份恢复后）
> **适用范围**：v0.1（单管理员 + 单服务器 MVP）
> **本文档已实现**：登录限流（T034）、数据库备份恢复（T035）、Alembic / 安装一致性（T036）；**不实现**：OpenAPI 生产关闭（T042）、故障排错完整指南（T037）

---

## 0. 重要边界（先读）

1. **首次部署必须先 `alembic upgrade head`**：主业务库（`backend/data/ai_radar.db`）的全部 schema 由 Alembic 管理；当前 head `9a1c2d3e4f50`。`app/main.py` lifespan **不**调用 `create_all` 静默建表，**不**自动跑 migration；运维必须在 §4.7 显式执行 `alembic upgrade head`，否则首启会因缺表失败。Scheduler JobStore（`backend/data/scheduler.db`）由 APScheduler 自建（`apscheduler_jobs` 表），**不**走 Alembic，**不要**为其写 migration。
2. **单服务器部署**：当前 Scheduler 单实例保护基于本地文件锁（`SCHEDULER_LOCK_PATH`），**仅在同一台机器的同一文件系统**下有效。**不支持多服务器 / NFS / 容器集群多副本**。
3. **SQLite 仅适合 MVP**：当前默认使用 SQLite（`backend/data/ai_radar.db`），适合单管理员、低并发场景；不支持大规模并发写入。
4. **多 worker 仅允许一个 Scheduler**：Uvicorn 可启动多 worker（CPU 核数），但**只有一个 worker 会持有 Scheduler 文件锁**；其余 worker 作为纯 API worker 运行。所有 worker 共享同一数据库文件，依赖 SQLite WAL。
5. **当前不宣称为高可用 / 分布式方案**：本部署文档仅描述单服务器单数据库的最小生产形态。
6. **本指南不包含**：登录限流实现（已包含，见 T034）、数据库备份恢复实现（已包含，见 §11）、Alembic / 安装一致性（已包含，见 T036）、监控告警实现、TLS 证书签发（请使用 Let's Encrypt 或自签证书）。
7. **所有示例命令独立成行**：禁止使用 `&&` / `;` / `|` 串联。

---

## 1. 部署架构总览

### 1.1 推荐架构

```
┌──────────────────────────────────────────┐
│ Nginx（80/443，反代 + 静态托管 + HTTPS） │
└──────────┬──────────────┬────────────────┘
           │ /            │ /api/*
           │ 静态         │ 反代
           ▼              ▼
   /opt/ai-radar/    127.0.0.1:8000
   frontend/dist     Uvicorn (systemd)
                     ├─ worker 1 (含 Scheduler 锁)
                     └─ worker N (API only)
                          │
                          ▼
                /opt/ai-radar/backend/data/
                  ├─ ai_radar.db
                  ├─ ai_radar.db-wal
                  ├─ ai_radar.db-shm
                  ├─ scheduler.db
                  └─ .scheduler.lock
```

### 1.2 目录与文件

| 角色 | 推荐路径 | 权限 | 说明 |
|------|----------|------|------|
| 项目根 | `/opt/ai-radar` | `0755` owner=`ai-radar` | Git 拉取代码 |
| Python venv | `/opt/ai-radar/backend/.venv` | `0750` owner=`ai-radar` | 后端虚拟环境 |
| 前端构建产物 | `/opt/ai-radar/frontend/dist` | `0755` owner=`ai-radar` | Nginx 静态服务 |
| 数据持久化 | `/opt/ai-radar/backend/data` | `0750` owner=`ai-radar` | 数据库 / 锁 / JobStore |
| 日志目录 | `/var/log/ai-radar` | `0755` owner=`ai-radar` | journald 转发后可省略 |
| `.env` | `/opt/ai-radar/backend/.env` | `0640` owner=`ai-radar:ai-radar` | **绝不进入 Git** |
| systemd 单元 | `/etc/systemd/system/ai-radar-backend.service` | `0644` root | 进程管理 |
| Nginx 站点 | `/etc/nginx/sites-available/ai-radar` | `0644` root | 反代配置 |
| TLS 证书 | `/etc/letsencrypt/live/<your-domain>/` | root | Certbot 申请 |

### 1.3 运行用户

- 创建系统用户 `ai-radar`（无登录 shell，无 home）。
- 仅该用户可读写 `/opt/ai-radar/backend/.env` 和 `backend/data/`。
- systemd 单元以 `User=ai-radar` / `Group=ai-radar` 运行。

### 1.4 不支持的部署形态

| 形态 | 状态 | 原因 |
|------|------|------|
| 多服务器集群 | ❌ | Scheduler 文件锁非分布式 |
| NFS / 共享存储后端 | ❌ | `fcntl.flock` 在 NFS 上语义不可靠 |
| 多副本容器（K8s / Docker Swarm） | ❌ | 同一副本的多个进程需要共享 PID 命名空间，文件锁语义未验证 |
| 自动横向扩缩容 | ❌ | 新副本不会自动接管 Scheduler 任务 |
| PostgreSQL 高可用 | ❌（未实现切换工具链） | ORM 兼容，但切换流程在 T050 中实现 |

> **何时可放开限制**：待 Scheduler 升级为外部协调（如 Redis / DB 锁）、数据库切换到 PostgreSQL 集群后另行评估。

---

## 2. 系统要求

| 项 | 版本 | 说明 |
|------|------|------|
| OS | Ubuntu 22.04 LTS 或 24.04 LTS | 主流 systemd + Python 3.12 仓库；其他 systemd 系发行版需自行适配 |
| Python | 3.12（pyproject.toml `requires-python` 锁定） | 仓库 `python3.12` |
| Node.js | 20.x 或 22.x LTS（前端 `package.json` 不锁版本，但 `npm>=10`） | 仅构建时需要 |
| systemd | 245+ | `Restart=` / `RestartSec=` / `EnvironmentFile=` 行为 |
| Nginx | 1.18+（22.04 仓库）或 1.24+（24.04 仓库） | WebSocket 转发非必需 |
| 内存 | ≥ 512 MB 可用（仅 API + Scheduler） | 高频扫描场景建议 ≥ 1 GB |
| 磁盘 | `/opt/ai-radar` ≥ 2 GB | 数据库与日志增长需额外预留 |

> **不在本指南范围**：systemd 之外的进程管理（supervisord、PM2、Foreman、SC）。

---

## 3. 环境变量清单（生产）

> 所有变量从代码 `backend/app/core/config.py` 与 `backend/.env.example` 真实提取。下文标注"敏感=是"的变量**不得**写入 Git 仓库或前端任何位置。

### 3.1 应用基础

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `APP_NAME` | 否 | `AI Hot Radar` | 保持默认 | 否 | 仅显示名 |
| `APP_ENV` | **是** | `development` | **`production`** | 否 | 触发认证启动校验、CORS、Cookie Secure 等关键行为 |
| `APP_HOST` | 否 | `0.0.0.0` | `127.0.0.1`（由 Nginx 反代） | 否 | `0.0.0.0` 会让后端直连公网，存在风险 |
| `APP_PORT` | 否 | `8000` | `8000`（仅监听 127.0.0.1） | 否 | Nginx 通过 `proxy_pass http://127.0.0.1:8000` 访问 |
| `APP_DEBUG` | 否 | `true` | **`false`** | 否 | `true` 会泄露堆栈并降低日志等级到 DEBUG |

### 3.2 数据库

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `DATABASE_URL` | **是** | `sqlite+aiosqlite:///./data/ai_radar.db` | 保持默认（绝对路径在首次启动时由 `_resolve_database_url` 解析为 `backend/data/ai_radar.db`） | 否 | 路径不可写会启动失败 |
| `DATABASE_ECHO` | 否 | `false` | `false` | 否 | `true` 会把 SQL 写入日志，包含敏感数据 |
| `DATABASE_POOL_PRE_PING` | 否 | `true` | `true` | 否 | 关闭可能导致 stale 连接 |
| `DATABASE_BUSY_TIMEOUT_MS` | 否 | `5000` | `5000` | 否 | SQLite 并发写阻塞时长 |

> **当前 MVP 不提供 PostgreSQL 切换工具链**。T050 任务才会引入。**生产请保持 SQLite + WAL**。

### 3.3 CORS / 前端地址

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `FRONTEND_ORIGIN` | **是** | `http://localhost:3000` | 同源部署填 `https://<your-domain>`；分域部署填 `https://<frontend-domain>`（多个 origin 用逗号分隔） | 否 | 错误 origin 会导致浏览器 CORS 拒绝 |

> **注意**：后端 CORS 中间件启用 `allow_credentials=True`。`FRONTEND_ORIGIN` **不得**填通配符 `*`；必须列出明确域名。

### 3.4 管理员认证（v0.1 锁定）

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `AUTH_JWT_SECRET` | **是**（生产） | 空（开发派生 dev secret） | 强随机字符串，**≥ 32 字符**，**不得**为 `change-me` / `secret` / `dev` 等弱默认 | **是** | 启动拒绝；`AUTH_JWT_SECRET` 改后旧 Cookie 全部失效 |
| `AUTH_JWT_ALGORITHM` | 否 | `HS256` | **保持 `HS256`**（代码仅接受 HS256） | 否 | 启动或解码报错 |
| `AUTH_SESSION_MAX_AGE_SECONDS` | 否 | `43200`（12h） | `43200` | 否 | 过长增加 token 暴露窗口 |
| `AUTH_COOKIE_NAME` | 否 | `ai_radar_session` | 保持默认 | 否 | 改名后旧 Cookie 失效 |
| `AUTH_COOKIE_SAMESITE` | 否 | `lax` | `lax` | 否 | `none` 必须配合 `Secure` |
| `ADMIN_USERNAME` | **是** | `admin` | 改名为不易猜的名字 | 否 | 暴露后增加爆破价值 |
| `ADMIN_PASSWORD_HASH` | **是**（生产） | 空（开发） | 通过 `python -m app.scripts.hash_password` 生成 bcrypt 哈希 | **是** | 启动拒绝；`bcrypt` 格式必须为 `$2a$` / `$2b$` / `$2y$` 开头 |

> **生产环境启动拒绝**（代码：`backend/app/core/auth.py: validate_auth_configuration`）：
> - `AUTH_JWT_SECRET` 为空、为弱默认（`change-me` / `secret` / `dev` / `development` / `default` / `changeme`）、长度 < 32；
> - `ADMIN_PASSWORD_HASH` 为空、以 `dev-only` 开头或不是合法 bcrypt 哈希。

### 3.5 Scheduler（v0.1 锁定）

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `SCHEDULER_ENABLED` | **是** | `true` | **`true`** | 否 | 设为 `false` 后所有定时任务不运行（**生产不要关**） |
| `SCHEDULER_LOCK_PATH` | 否 | `./data/.scheduler.lock` | 保持默认（相对路径基于 `backend/` 解析） | 否 | 路径不可写则启动时抛 `OSError` |

> **关键事实**：
> - 锁文件不是分布式锁；
> - **多 worker 下仅第一个抢到锁的 worker 运行 Scheduler**；其他 worker 仅作 API 进程；
> - **同一服务器上禁止再启动第二个独立的 Scheduler 进程**（例如手动 `python -m app.main`）。

### 3.6 登录端点速率限制（v0.1）

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `AUTH_LOGIN_RATE_LIMIT_ENABLED` | 否 | `true` | **`true`** | 否 | 关闭后登录无任何限制 |
| `AUTH_LOGIN_WINDOW_SECONDS` | 否 | `300` | `300` | 否 | 过短影响正常误输；过长降低防护效果 |
| `AUTH_LOGIN_MAX_FAILURES_PER_IP` | 否 | `10` | `10` | 否 | 单 IP 超过后该 IP 收到 429 |
| `AUTH_LOGIN_MAX_FAILURES_PER_USERNAME` | 否 | `10` | `10` | 否 | 超过后提交的用户名收到 429 |
| `AUTH_LOGIN_BLOCK_SECONDS` | 否 | `600` | `600` | 否 | 封禁时长，到期自动解除 |
| `AUTH_LOGIN_RESET_USERNAME_ON_SUCCESS` | 否 | `true` | **`true`** | 否 | 关闭后成功登录不清理失败计数 |
| `AUTH_LOGIN_CACHE_SIZE` | 否 | `1024` | `1024` | 否 | 进程内 LRU 缓存容量；0 禁用缓存 |
| `AUTH_TRUSTED_PROXY_IPS` | 否 | 空 | `127.0.0.1`（Nginx 反代时） | 否 | 仅当请求直接来自这些 IP 时才读取 XFF/X-Real-IP；留空表示不信任任何代理 |

> **设计原则**：
> - **两个维度**：IP + 用户名（哈希后存储，原始值不入库）；
> - **不可逆哈希**：IP 与用户名均以 SHA-256 + 服务端 salt 哈希后写入数据库，不泄露原始值；
> - **统一响应**：429 返回 `too_many_login_attempts`，不区分 IP/用户名维度，不暴露管理员用户名；
> - **Fail-open**：数据库错误视为"放行"，避免限流子系统异常阻断合法登录；
> - **bcrypt 短路**：封禁期间根本不执行 bcrypt 校验，避免高并发撞库消耗 CPU；
> - **多 worker 共享**：通过 SQLite（业务 DB）持久化，所有 worker 共享同一计数；
> - **成功不清 IP**：正确用户登录后清除用户名维度的失败记录，但保留 IP 维度的失败记录（共享 IP 可能是 NAT，攻击者仍在尝试）。

### 3.7 抓取与数据源

### 3.7 AI（OpenRouter）

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `OPENROUTER_API_KEY` | **是**（AI 功能） | 空 | 真实 API Key | **是** | SearchStrategy 生成 / AI 分析返回错误 |
| `OPENROUTER_BASE_URL` | 否 | `https://openrouter.ai/api/v1` | 保持默认 | 否 | URL 错误时所有 AI 请求失败 |
| `AI_FAST_MODEL` | 否 | `google/gemini-2.0-flash-001` | 保持或按账户调整 | 否 | 模型 ID 错误调用失败 |
| `AI_ANALYSIS_MODEL` | 否 | `google/gemini-3.5-flash` | 保持或按账户调整 | 否 | 同上 |
| `AI_FALLBACK_MODELS` | 否 | `[]` | JSON 数组字符串，按需填 | 否 | 解析失败降级处理 |
| `AI_REQUEST_TIMEOUT_SECONDS` | 否 | `60` | `60` | 否 | 超时后重试 |
| `AI_MAX_RETRIES` | 否 | `2` | `2` | 否 | 失败重试次数 |
| `AI_MOCK_MODE` | **是** | `false` | **`false`** | 否 | `true` 会**不调用真实 AI**，所有分析走 mock；**生产必须关闭** |
| `AI_MAX_PROMPT_CHARS` | 否 | `8000` | `8000` | 否 | 超长 prompt 截断 |
| `AI_MAX_RESPONSE_TOKENS` | 否 | `2000` | `2000` | 否 | 限制单次响应大小 |

### 3.8 通知 — 飞书

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `FEISHU_WEBHOOK_URL` | 否 | 空 | 飞书自定义机器人 Webhook URL | **是** | 投递失败 |
| `FEISHU_WEBHOOK_SECRET` | 否 | 空 | 飞书签名密钥（启用签名校验时） | **是** | 签名校验失败 |
| `FEISHU_TIMEOUT_SECONDS` | 否 | `10` | `10` | 否 | 超时重试 |
| `FEISHU_MAX_RETRIES` | 否 | `2` | `2` | 否 | 失败重试次数 |

### 3.9 通知 — Email

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `EMAIL_ENABLED` | 否 | `false` | `true`（若启用邮件） | 否 | 关闭后邮件通道不投递 |
| `EMAIL_HOST` | 否 | 空 | 真实 SMTP 服务器 | 否 | 投递失败 |
| `EMAIL_PORT` | 否 | `587` | `587`（STARTTLS）/ `465`（SSL） | 否 | 端口错误连接失败 |
| `EMAIL_USERNAME` | 否 | 空 | SMTP 账号 | **是** | 认证失败 |
| `EMAIL_PASSWORD` | 否 | 空 | SMTP 密码 / 授权码 | **是** | 认证失败 |
| `EMAIL_FROM_EMAIL` | 否 | 空 | 发件人邮箱 | 否 | 留空投递失败 |
| `EMAIL_FROM_NAME` | 否 | `AI Hot Radar` | 自定义显示名 | 否 | 显示名错 |
| `EMAIL_USE_TLS` | 否 | `true` | `true` | 否 | 关闭后明文 |
| `EMAIL_TIMEOUT_SECONDS` | 否 | `10` | `10` | 否 | 超时失败 |

### 3.10 前端环境变量

`frontend/.env.example`：

| 变量 | 必填 | 开发默认 | 生产建议 | 敏感 | 错误配置后果 |
|------|------|----------|----------|------|---------------|
| `VITE_API_BASE_URL` | 否 | 空 | **留空**（生产走 Nginx 同源 `/api`） | 否 | 错误值会导致请求发到错误域名 |

> **生产推荐同源部署**：Nginx 同时托管 `frontend/dist` 和反代 `/api/*`，无需设置 `VITE_API_BASE_URL`。
> 分域部署时填写完整 `https://<api-domain>`。

### 3.11 启动安全自检（生产）

启动时后端会自动执行（`app/core/auth.py: validate_auth_configuration`）：

| 检查项 | 失败行为 |
|--------|----------|
| `APP_ENV=production` 下 `AUTH_JWT_SECRET` 缺失 | 抛 `RuntimeError` 拒绝启动 |
| `AUTH_JWT_SECRET` 是弱默认 | 同上 |
| `AUTH_JWT_SECRET` 长度 < 32 | 同上 |
| `ADMIN_PASSWORD_HASH` 缺失 | 同上 |
| `ADMIN_PASSWORD_HASH` 以 `dev-only` 开头 | 同上 |
| `ADMIN_PASSWORD_HASH` 不是合法 bcrypt 哈希 | 同上 |

---

## 4. 首次部署流程

> 所有命令**逐条执行**。切换目录、启动进程、查看文件分开执行。
> 不要把 `cd` 与 `git` / `python` / `npm` 等命令串联。

### 4.1 创建系统用户与目录

```bash
sudo useradd --system --shell /usr/sbin/nologin --home /opt/ai-radar ai-radar
```

```bash
sudo mkdir -p /opt/ai-radar
```

```bash
sudo chown -R ai-radar:ai-radar /opt/ai-radar
```

```bash
sudo mkdir -p /var/log/ai-radar
```

```bash
sudo chown ai-radar:ai-radar /var/log/ai-radar
```

### 4.2 拉取代码

```bash
cd /opt/ai-radar
```

```bash
sudo -u ai-radar git clone https://github.com/yyd841122/AI-Radar.git .
```

```bash
cd /opt/ai-radar
```

```bash
sudo -u ai-radar git checkout master
```

```bash
sudo -u ai-radar git log -1 --oneline
```

> 预期输出形如 `30aafa0 fix(scheduler): enforce single-instance execution`。

### 4.3 安装后端依赖

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar python3.12 -m venv .venv
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/pip install --upgrade pip
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/pip install -e ".[dev]"
```

> 验证：执行 `sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -V`，预期 `Python 3.12.x`。
> 验证：执行 `sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/uvicorn --version`，预期输出版本号。

### 4.4 安装前端依赖

```bash
cd /opt/ai-radar/frontend
```

```bash
sudo -u ai-radar npm ci
```

> 若 `package-lock.json` 缺失，改用 `sudo -u ai-radar npm install`。
> 仅在首次构建前需要 Node 运行时；运行期无需。

### 4.5 创建生产 `.env`

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar cp .env.example .env
```

```bash
sudo chmod 640 /opt/ai-radar/backend/.env
```

```bash
sudo chown ai-radar:ai-radar /opt/ai-radar/backend/.env
```

> **手工编辑 `.env`**（用 `sudo -u ai-radar vim .env` 或 `sudo nano .env`），至少修改：
> - `APP_ENV=production`
> - `APP_DEBUG=false`
> - `APP_HOST=127.0.0.1`
> - `FRONTEND_ORIGIN=https://<your-domain>`
> - `AUTH_JWT_SECRET=<强随机 ≥ 32 字符>`
> - `ADMIN_USERNAME=<非默认>`
> - `ADMIN_PASSWORD_HASH=<bcrypt 哈希>`
> - `OPENROUTER_API_KEY=<真实 Key>`
> - `AI_MOCK_MODE=false`
> - 通知相关凭据（飞书 / 邮件）
> - 数据库 / Scheduler 路径可保持默认

#### 4.5.1 生成强 JWT Secret

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

> 复制输出到 `.env` 的 `AUTH_JWT_SECRET=` 后面。

#### 4.5.2 生成管理员密码 bcrypt 哈希

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.hash_password
```

> 提示输入密码（≥ 8 字符），将输出形如 `$2b$12$...` 的哈希写入 `.env` 的 `ADMIN_PASSWORD_HASH=` 后面。
> **不要**把明文密码、生成的哈希传到日志或屏幕截图。

### 4.6 准备数据目录与权限

```bash
sudo -u ai-radar mkdir -p /opt/ai-radar/backend/data
```

```bash
sudo chown -R ai-radar:ai-radar /opt/ai-radar/backend/data
```

```bash
sudo chmod 750 /opt/ai-radar/backend/data
```

### 4.7 执行 Alembic 升级

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic current
```

> 首次部署预期输出 `INFO  [alembic] Context impl SQLiteImpl.` 与一个空行；这是正常的（尚未建表）。

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic upgrade head
```

> 预期看到 `Running upgrade  -> fed59b3d6108, initial schema v0.1` 以及 `Running upgrade fed59b3d6108 -> 9a1c2d3e4f50, add login_attempts table for rate limiting`（或更新版本号）。
> 验证：`alembic current` 应显示 `9a1c2d3e4f50 (head)`。

### 4.8 构建前端

```bash
cd /opt/ai-radar/frontend
```

```bash
sudo -u ai-radar npm run build
```

> 验证：`ls /opt/ai-radar/frontend/dist/index.html` 存在；`dist/assets/` 下应有 `index-*.js` / `index-*.css` 等。

### 4.9 验证后端可启动（不创建 systemd 之前）

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

> 预期日志（节选）：
> - `Application starting, database config validated`
> - `Scheduler: enabled=true lock_path=./data/.scheduler.lock pid=...`
> - `Scheduler lock: acquired; scheduler started`
> - `Uvicorn running on http://127.0.0.1:8000`
>
> 在另一终端：
>
> ```bash
> curl -s http://127.0.0.1:8000/api/health
> ```
>
> 预期：
>
> ```json
> {"status":"ok","service":"ai-hot-radar-backend","version":"0.1.0","environment":"production"}
> ```
>
> 确认无误后回到启动终端按 `Ctrl+C` 结束。

### 4.10 创建 systemd 服务

将以下内容保存为 `/etc/systemd/system/ai-radar-backend.service`：

```ini
[Unit]
Description=AI Hot Radar Backend (FastAPI + Uvicorn)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ai-radar
Group=ai-radar
WorkingDirectory=/opt/ai-radar/backend
EnvironmentFile=/opt/ai-radar/backend/.env
ExecStart=/opt/ai-radar/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5
TimeoutStopSec=20
KillMode=mixed
KillSignal=SIGTERM
# 不要启用 --reload：lifespan 内 Scheduler 重启会反复抢锁并可能损坏 scheduler.db

# 优雅关闭：先 SIGTERM，Uvicorn 收到信号后会触发 lifespan shutdown（释放锁、停止 Scheduler、关闭 DB 引擎）
# 多 worker 部署（见 §5.4）需要把 ExecStart 改为带 --workers N 的命令
# 多 worker 下只有抢到锁的那个 worker 真正运行 Scheduler；其余 worker 作为纯 API worker

# 安全约束
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=/opt/ai-radar/backend/data /var/log/ai-radar

# 日志输出到 journald（journalctl -u ai-radar-backend -f）
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ai-radar-backend

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
```

```bash
sudo systemctl enable ai-radar-backend
```

```bash
sudo systemctl start ai-radar-backend
```

```bash
sudo systemctl status ai-radar-backend
```

> 预期：`active (running)`。
> 查看实时日志：
>
> ```bash
> sudo journalctl -u ai-radar-backend -f
> ```

### 4.11 配置 Nginx

将以下内容保存为 `/etc/nginx/sites-available/ai-radar`（把 `<your-domain>` 替换为真实域名）：

```nginx
# HTTP：强制跳 HTTPS（首次配置后可先关掉，等证书签发完成）
server {
    listen 80;
    listen [::]:80;
    server_name <your-domain>;

    # Let's Encrypt ACME challenge 保留
    location ^~ /.well-known/acme-challenge/ {
        root /var/www/html;
        default_type "text/plain";
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

# HTTPS：主站点
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name <your-domain>;

    # === TLS 证书（Certbot 自动续期） ===
    ssl_certificate     /etc/letsencrypt/live/<your-domain>/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/<your-domain>/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;

    # === 安全响应头 ===
    add_header X-Frame-Options DENY always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    # === 客户端最大请求体（默认 1m 够用） ===
    client_max_body_size 1m;

    # === 代理超时 ===
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_connect_timeout 5s;
    proxy_send_timeout 60s;
    proxy_read_timeout 60s;

    # === 前端静态（构建产物） ===
    root /opt/ai-radar/frontend/dist;
    index index.html;

    # 长期缓存 hashed assets
    location /assets/ {
        try_files $uri =404;
        expires 1y;
        add_header Cache-Control "public, immutable";
        access_log off;
    }

    # SPA fallback：未匹配的非 /api 路径回退到 index.html
    location / {
        try_files $uri $uri/ /index.html;
    }

    # === 后端 API 反代 ===
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        # Cookie 转发：避免把 Cookie 路径改写
        proxy_cookie_path / /;
        # Nginx 层限流（纵深防御，不是应用层限流的替代）
        limit_req_zone $binary_remote_addr zone=login:10m rate=5r/m;
    }

    # 登录端点专属限流（Nginx 层 + 应用层双重保护）
    location = /api/auth/login {
        limit_req zone=login burst=10 nodelay;
        proxy_pass http://127.0.0.1:8000;
        proxy_cookie_path / /;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # === 拒绝暴露敏感路径（兜底：实际不应被命中） ===
    location ~ /\.(env|git|db|sqlite|sqlite3|lock) {
        deny all;
        return 404;
    }
}
```

启用站点：

```bash
sudo ln -s /etc/nginx/sites-available/ai-radar /etc/nginx/sites-enabled/ai-radar
```

```bash
sudo nginx -t
```

```bash
sudo systemctl reload nginx
```

### 4.12 配置 HTTPS（Let's Encrypt）

```bash
sudo apt install certbot python3-certbot-nginx
```

```bash
sudo certbot --nginx -d <your-domain>
```

> Certbot 会自动修改 `/etc/nginx/sites-available/ai-radar`，加 `ssl_certificate` 等指令，并设置 80 端口跳转。
> 验证自动续期：
>
> ```bash
> sudo certbot renew --dry-run
> ```
>
> 续期 hook（Nginx 重载）：
>
> ```bash
> sudo systemctl reload nginx
> ```

### 4.13 启动并设置开机自启

```bash
sudo systemctl enable ai-radar-backend
```

```bash
sudo systemctl start ai-radar-backend
```

```bash
sudo systemctl status ai-radar-backend
```

```bash
sudo systemctl enable nginx
```

### 4.14 验证健康检查

```bash
curl -s https://<your-domain>/api/health
```

> 预期 `{"status":"ok",...,"environment":"production"}`。

### 4.15 验证登录

```bash
curl -i -X POST https://<your-domain>/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"<ADMIN_USERNAME>","password":"<plain-password>"}' \
  -c /tmp/cookies.txt
```

> 预期：
> - HTTP 200；
> - 响应头 `Set-Cookie: ai_radar_session=...; HttpOnly; SameSite=lax; Secure; Path=/; Max-Age=43200`；
> - 响应体 `{"username":"<ADMIN_USERNAME>","authenticated":true,"expires_in":43200}`。

使用 cookie 访问受保护端点：

```bash
curl -s -b /tmp/cookies.txt https://<your-domain>/api/scheduler/status
```

> 预期返回 `running`、`job_count`、`lock_held` 等字段。

### 4.16 验证 Scheduler 锁

```bash
sudo journalctl -u ai-radar-backend -n 200 | grep -i "Scheduler lock"
```

> 预期看到：
> - `Scheduler lock: attempting acquire path=... pid=...`
> - `Scheduler lock: acquired; scheduler started`
>
> 如果看到 `Scheduler lock: skipped (held by another instance)`，说明同一台机器上还有另一个 Scheduler 进程，请先 `systemctl stop` 或杀掉所有手动 `python -m app.main` 进程。

验证文件锁存在：

```bash
ls -l /opt/ai-radar/backend/data/.scheduler.lock
```

> 预期文件存在（第一个字节含 `ai-radar-scheduler-owner:<pid>` 标记）。

### 4.17 验证数据源 / 订阅 / 扫描 / 报告

1. 浏览器访问 `https://<your-domain>/login`，使用管理员账号登录。
2. 进入 `数据源 (Sources)` 页面，新增一个 RSS / TwitterAPI.io / Hacker News 数据源，**注意检查密钥是否被标记为 `***MASKED***`**。
3. 进入 `订阅 (Subscriptions)` 页面，新增一个订阅，确认 AI 自动生成 SearchStrategy 成功（需 `OPENROUTER_API_KEY` 真实有效）。
4. 点击订阅卡片 `扫描` 按钮，等待扫描完成，检查 `Hotspots` 页面出现新热点。
5. 进入 `报告 (Reports)` 页面，触发日报生成，验证内容渲染。
6. 退出登录后重登，验证 Cookie 仍然有效（同会话 12 小时内）。

### 4.18 验证通知配置

#### 4.18.1 飞书

在 `Settings` 页面配置飞书 Webhook，触发一次测试投递：

```bash
curl -s -X POST -b /tmp/cookies.txt https://<your-domain>/api/notifications/test-feishu
```

> 飞书测试端点存在与否以代码为准；如未提供测试端点，可手动创建一次报告触发飞书通知。
> 失败时检查 `journalctl -u ai-radar-backend` 中的脱敏日志关键字 `feishu` / `webhook=***MASKED***`。

#### 4.18.2 Email

在 `Settings` 页面配置 SMTP 并发送一次测试邮件（具体端点以 `backend/app/api/settings.py` 为准）。
失败时检查 `journalctl` 中关键字 `email` / `smtp` / `password=***MASKED***`。

---

## 5. systemd 服务契约

### 5.1 最小可用单元

见 §4.10 示例。关键点：

- `WorkingDirectory=/opt/ai-radar/backend`：Alembic 与 `SchedulerLock._resolve_lock_path` 都基于此目录解析相对路径。
- `EnvironmentFile=/opt/ai-radar/backend/.env`：pydantic-settings 自动从当前目录读取，但显式声明可避免歧义。
- `ExecStart`：`/opt/ai-radar/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000`。
  - **不要**带 `--reload`：开发用热重载会触发 lifespan 反复启动，损坏 `data/scheduler.db` 并导致锁状态异常。
- `Restart=always` + `RestartSec=5`：进程退出后 5 秒自动拉起。
- `TimeoutStopSec=20` + `KillSignal=SIGTERM`：Uvicorn 收到 SIGTERM 后会触发 FastAPI lifespan shutdown（释放锁、停止 Scheduler、关闭 DB 引擎）。
- `NoNewPrivileges=true` / `PrivateTmp=true` / `ProtectSystem=full` / `ReadWritePaths=...`：限制 systemd 越权。

### 5.2 不要做的事

| 操作 | 原因 |
|------|------|
| `ExecStart` 加 `--reload` | lifespan 反复启动会损坏 scheduler.db 与锁状态 |
| `ExecStart` 直接 `python -m app.main` | 当前 `app/main.py` 不包含 `if __name__ == "__main__"`；必须用 uvicorn |
| 同一服务器手工 `python -m app.main` | 与 systemd 进程争抢 Scheduler 锁 |
| 同一服务器启动第二个 systemd 实例（不同 service 名） | 同上 |
| 运行时手工 `rm data/.scheduler.lock` | 会导致两个进程同时认为自己是 owner；下一次启动前不要删 |
| 把 `.env` 软链到 `/etc` | 破坏 0640 权限隔离 |

### 5.3 日志策略

- `StandardOutput=journal` + `StandardError=journal` + `SyslogIdentifier=ai-radar-backend`：所有日志进入 journald。
- `app/core/logging.py` 内置 `SensitiveDataFilter`，对 `api_key / token / password / secret / webhook / authorization` 自动脱敏为 `***MASKED***`。
- **不需要**额外写文件日志；如需长期保留，使用 `journalctl` 持久化（`/var/log/journal/`）或外接 rsyslog。
- 实时跟踪：

```bash
sudo journalctl -u ai-radar-backend -f
```

- 自某时间起：

```bash
sudo journalctl -u ai-radar-backend --since "2026-06-13 09:00:00"
```

### 5.4 多 worker 行为（谨慎启用）

`uvicorn --workers N` 启用后：

1. **第一个抢到 `SCHEDULER_LOCK_PATH` 锁的 worker 才是真正的 Scheduler owner**。
2. 其余 worker 启动时 `SchedulerLock.acquire()` 返回 `False`，仅作为纯 API worker 跑 HTTP。
3. 所有 worker 共享同一 `data/ai_radar.db`（SQLite WAL）。
4. `data/scheduler.db` 由 owner worker 单写；非 owner 不写但会读取（用于 API 状态展示）。
5. 多 worker 间**不共享内存中的并发锁**（如订阅手动扫描的内存锁），跨进程重复触发由数据库唯一约束或 `running` 状态防重。

最小多 worker 单元改动（仅 `ExecStart`）：

```ini
ExecStart=/opt/ai-radar/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
```

> **不建议** `--workers > 4`：当前 MVP 单 SQLite 写并发有限。
> **不要**启用 `--workers` 后再启动第二个 systemd 单元；同机会导致两个 worker 集合争抢锁。

### 5.5 优雅关闭顺序

`systemctl stop` 流程：

1. systemd 发送 `SIGTERM`；
2. Uvicorn 收到信号后通过 FastAPI lifespan 触发 shutdown hook；
3. lifespan 调用 `scheduler.shutdown(wait=False)`（`main.py: lifespan`）；
4. owner worker 释放文件锁、关闭 APScheduler、关闭 DB 引擎；
5. Uvicorn 进程退出；
6. systemd 标记 `inactive (dead)`。

如进程未在 `TimeoutStopSec=20` 内退出，systemd 发送 `SIGKILL` 强杀；此时锁会随文件描述符关闭自动释放（`fcntl.flock` / `msvcrt.locking` 行为）。

### 5.6 当前未启用 Gunicorn

`pyproject.toml` 未引入 `gunicorn`；`uvicorn[standard]` 已是默认入口。
**不要**临时引入 Gunicorn 以免偏离官方文档与故障排查路径。

---

## 6. Nginx 与 HTTPS 详解

### 6.1 同源部署（推荐）

生产推荐：前端 + 后端共用一个域名，Nginx 托管静态 + 反代 `/api`。

- 前端 `VITE_API_BASE_URL` 留空，构建期不会硬编码 API 地址。
- 浏览器始终同源调用 `https://<your-domain>/api/*`。
- CORS：当前后端 `allow_credentials=True` + 明确 origin，仍可工作；同源部署下浏览器**根本不会触发 CORS 预检**。
- `FRONTEND_ORIGIN` 填 `https://<your-domain>` 即可。

### 6.2 分域部署（前后端不同子域）

仅当确实需要分域时使用：

1. `FRONTEND_ORIGIN=https://<frontend-domain>`（后端 CORS 白名单）；
2. 前端构建时设置 `VITE_API_BASE_URL=https://<api-domain>`；
3. 前端域名仍由 Nginx 托管 `dist/`，后端域名反代到 `127.0.0.1:8000`；
4. Cookie 在跨域场景下需要 `SameSite=None; Secure`，当前代码默认 `lax`，**生产分域请优先保持同源**。

> **禁止**：`allow_credentials=True` + 通配符 `*`（后端 CORS 中间件已避免，但运维不要通过环境变量引入）。

### 6.3 SPA fallback

`try_files $uri $uri/ /index.html;` 保证 Vue Router 的 history 模式（`/login`、`/subscriptions/...`）直出 `index.html`。
Nginx 不会代理 `/api/`（在前面的 `location /api/` 块内处理）。

### 6.4 WebSocket

当前 MVP 后端无 WebSocket 路由（`/api/*` 全部为 HTTP），Nginx 配置无需 `Upgrade` / `Connection` 转发。
未来若引入 WebSocket，需在 `/api/` `location` 加：

```nginx
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection "upgrade";
```

### 6.5 上传体积限制

`client_max_body_size 1m`：当前 API 无文件上传，1m 足够；如未来支持附件，按需上调。

### 6.6 静态资源保护

兜底规则（`location ~ /\.(env|git|db|sqlite|sqlite3|lock)`）防止误把敏感文件公开：

- `.env*`（虽然构建产物 `dist/` 不会包含，但兜底）；
- `*.db` / `*.sqlite*`（如果有人把数据目录链接到 web 根）；
- `*.lock`（锁文件）；
- `.git/`（如果有人把仓库根作为 web 根）。

实际部署中 `dist/` 不应包含这些文件，但兜底必要。

### 6.7 HTTPS 强制

HTTP 入口仅保留 ACME challenge 路径，其余 301 跳到 HTTPS：

```nginx
location ^~ /.well-known/acme-challenge/ { ... }
location / { return 301 https://$host$request_uri; }
```

### 6.8 Cookie 在 HTTPS 下的行为

`app/core/auth.py: cookie_settings` 中 `secure = _is_production(settings)`，即 `APP_ENV=production` 时 Cookie 自动 `Secure`。HTTPS 反代下浏览器接受 `Secure` Cookie；HTTP 访问会被忽略。

> **必须**用 HTTPS 访问登录页；否则浏览器拒绝写入 `Secure` Cookie，登录后下次请求无 Cookie。

---

## 7. 升级与回滚

### 7.1 安全升级流程（常规）

```bash
# 1. 备份数据库（手动或后续 T035 脚本）
sudo systemctl stop ai-radar-backend
sudo cp /opt/ai-radar/backend/data/ai_radar.db /opt/ai-radar/backend/data/ai_radar.db.bak.$(date +%Y%m%d-%H%M%S)
sudo cp /opt/ai-radar/backend/data/scheduler.db /opt/ai-radar/backend/data/scheduler.db.bak.$(date +%Y%m%d-%H%M%S)
```

```bash
sudo systemctl start ai-radar-backend
```

```bash
# 2. 拉取新代码
cd /opt/ai-radar
```

```bash
sudo -u ai-radar git fetch
```

```bash
sudo -u ai-radar git pull --ff-only
```

```bash
# 3. 查看本次变更是否需要新依赖
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar cat pyproject.toml | grep -A 20 "dependencies"
```

```bash
# 4. 安装 / 更新后端依赖
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/pip install -e ".[dev]"
```

```bash
# 5. 升级数据库（Alembic）
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic current
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic upgrade head
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic current
```

> 若新版本无新 migration，`alembic current` 仍显示 `9a1c2d3e4f50 (head)`，属正常。

```bash
# 6. 重新构建前端
cd /opt/ai-radar/frontend
```

```bash
sudo -u ai-radar npm ci
```

```bash
sudo -u ai-radar npm run build
```

```bash
# 7. 重启后端
sudo systemctl restart ai-radar-backend
```

```bash
# 8. 重新加载 Nginx（无需重启）
sudo nginx -t
```

```bash
sudo systemctl reload nginx
```

```bash
# 9. 验证
curl -s https://<your-domain>/api/health
```

```bash
sudo journalctl -u ai-radar-backend -n 50
```

```bash
curl -s -X POST https://<your-domain>/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"<ADMIN_USERNAME>","password":"<plain-password>"}' \
  -c /tmp/cookies.txt
```

```bash
curl -s -b /tmp/cookies.txt https://<your-domain>/api/scheduler/status
```

```bash
curl -s -b /tmp/cookies.txt https://<your-domain>/api/subscriptions
```

### 7.2 扫描与通知 smoke test

升级后**至少**做一次端到端验证：

1. 登录；
2. 触发一个启用订阅的"立即扫描"（前端 Subscriptions 卡片按钮或 `POST /api/subscriptions/{id}/scan`）；
3. 检查 `Hotspots` 页面出现新条目；
4. 生成一次日报（`POST /api/reports/generate`），确认飞书 / 邮件投递成功。

### 7.3 回滚

#### 7.3.1 代码回滚

```bash
# 仅在确认回滚比修复更快、风险更低时执行
cd /opt/ai-radar
```

```bash
sudo -u ai-radar git log --oneline -10
```

```bash
sudo -u ai-radar git checkout <previous-good-commit>
```

```bash
# 后端依赖若有变化，需要重新安装
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/pip install -e ".[dev]"
```

```bash
# 前端重新构建
cd /opt/ai-radar/frontend
```

```bash
sudo -u ai-radar npm ci
```

```bash
sudo -u ai-radar npm run build
```

```bash
sudo systemctl restart ai-radar-backend
```

```bash
sudo systemctl reload nginx
```

#### 7.3.2 前端静态文件回滚

前端是纯静态文件，回滚仅需把上一次构建的 `dist/` 重新放回：

```bash
# 升级前保留 dist 历史（建议流程）
sudo cp -r /opt/ai-radar/frontend/dist /opt/ai-radar/frontend/dist.bak.$(date +%Y%m%d-%H%M%S)
```

```bash
# 回滚
sudo rm -rf /opt/ai-radar/frontend/dist
```

```bash
sudo mv /opt/ai-radar/frontend/dist.bak.<timestamp> /opt/ai-radar/frontend/dist
```

```bash
sudo systemctl reload nginx
```

#### 7.3.3 数据库迁移回滚（**高风险**）

> **警告**：Alembic `downgrade` 会丢弃列或表。**没有完整备份时不要回滚数据库**。

```bash
# 必须先停止后端
sudo systemctl stop ai-radar-backend
```

```bash
# 必须有完整备份
sudo ls /opt/ai-radar/backend/data/*.bak.*
```

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic downgrade -1
```

> 或：

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic downgrade <revision_id>
```

> `downgrade base` 会清空所有表。

```bash
sudo systemctl start ai-radar-backend
```

#### 7.3.4 Scheduler JobStore 与主数据库

- `data/scheduler.db`（APScheduler SQLAlchemy JobStore）独立于 `data/ai_radar.db`（业务数据库）。
- `downgrade` **不会**影响 JobStore；但 `SchedulerService.startup_recovery` 会根据当前 active 订阅重建任务，未删除订阅的任务会被恢复，删除订阅的任务被清理。
- **回滚期间不要让两个版本同时跑 Scheduler**：同一时间只能有 **一个**版本的 systemd 单元在运行。
- **回滚后第一次启动**：owner 进程会尝试获取锁；若上次强杀留下脏文件，下次正常关闭即可自动清理。**不要**手工 `rm .scheduler.lock` 抢跑。

#### 7.3.5 回滚期间避免重复任务

- 回滚前 `systemctl stop ai-radar-backend`；
- 确认 `data/scheduler.db` 的 owner worker 进程已退出（`pgrep -f 'uvicorn app.main'` 无输出）；
- 此时所有定时任务不再触发；
- 回滚后 `systemctl start` 即可恢复。

### 7.4 不在本文档范围

- 数据库备份与恢复 CLI（T035 已交付，详见 §11）；
- **回滚到任意历史版本的脚本化**（当前仅手工 `git checkout`）；
- **蓝绿部署 / 金丝雀发布**（v0.1 不支持）；
- **多服务器回滚**（不支持多服务器）。

---

## 8. 首次上线最小排错

> 本节只覆盖首次上线高频问题。完整排错指南在 T037 中实现。

### 8.1 后端启动失败：`RuntimeError: AUTH_JWT_SECRET must be set to a strong value in production`

- **现象**：`systemctl status ai-radar-backend` 显示 `failed`；`journalctl -u ai-radar-backend` 含 `RuntimeError`。
- **查看位置**：`/opt/ai-radar/backend/.env`。
- **原因**：`APP_ENV=production` 但 `AUTH_JWT_SECRET` 缺失、为弱默认、长度 < 32。
- **修复**：

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

```bash
sudo -u ai-radar vim /opt/ai-radar/backend/.env
```

```bash
# 把输出写入 AUTH_JWT_SECRET=<输出>
```

```bash
sudo systemctl restart ai-radar-backend
```

### 8.2 后端启动失败：`RuntimeError: ADMIN_PASSWORD_HASH must be set to a real bcrypt hash in production`

- **现象**：`journalctl` 含 `RuntimeError` 关键字 `ADMIN_PASSWORD_HASH`。
- **查看位置**：`/opt/ai-radar/backend/.env`。
- **原因**：未生成或粘贴了非 bcrypt 格式。
- **修复**：

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.hash_password
```

```bash
# 写入 .env 的 ADMIN_PASSWORD_HASH=
sudo -u ai-radar vim /opt/ai-radar/backend/.env
```

```bash
sudo systemctl restart ai-radar-backend
```

### 8.3 登录总是 401

- **现象**：`POST /api/auth/login` 返回 `{"detail":{"code":"invalid_credentials",...}}`。
- **查看位置**：`journalctl -u ai-radar-backend | grep -i 'auth\|login'`，确认脱敏后的 `password=***MASKED***`。
- **常见原因**：
  1. `.env` 的 `ADMIN_PASSWORD_HASH` 与实际密码不匹配（重新生成并替换）；
  2. 用户名未匹配（默认 `admin`，若改了 `ADMIN_USERNAME` 用新值）；
  3. `.env` 中带 BOM 或前后空格（用 `sudo -u ai-radar vim` 确认无不可见字符）；
  4. 多个 `.env`（项目根 + backend 各一份）被错误读取：当前 `pydantic-settings` 仅从当前工作目录读 `.env`；systemd `WorkingDirectory=/opt/ai-radar/backend` 保证正确加载。

### 8.4 登录后 Cookie 不保存

- **现象**：登录响应有 `Set-Cookie`，但下次请求 `Cookie:` 头为空。
- **原因**：浏览器处于 HTTP 页面（HTTPS 反代配置错误 / 直接访问 `http://`）。
- **修复**：
  - 确认页面 URL 是 `https://<your-domain>/login`；
  - 确认 Nginx 80 端口 301 跳到 443；
  - 确认 `APP_ENV=production` 触发 `cookie_settings.secure=True`（`app/core/auth.py: cookie_settings`）。

### 8.5 登录限流 429 错误

- **现象**：`POST /api/auth/login` 返回 HTTP 429，`{"detail":{"code":"too_many_login_attempts",...}}`。
- **查看位置**：`journalctl | grep -i 'login.*rate\|rate.*limit\|login_attempt'`。
- **常见原因**：
  1. **正常触发**：单 IP 或用户名在 5 分钟内错误密码 ≥ 10 次（默认值）；
  2. **误封禁**：正确管理员在多设备 / 多浏览器上输错密码超过阈值；
  3. **NAT 共享 IP**：同一 IP 下有其他用户也在尝试登录；
  4. **攻击行为**：有人在持续撞库。
- **修复**：
  1. 等待 `Retry-After` 秒后重试（默认 600 秒 / 10 分钟）；
  2. 如需立即解除封禁（测试环境），停止后端，删除 `backend/data/ai_radar.db` 中 `login_attempts` 表记录后重启；
  3. 如使用 Nginx 层 `limit_req`，可通过 `nginx -s reload` 清除 Nginx 计数（但应用层限流仍可能阻断）；
  4. 调整阈值（开发 / 测试环境）：`.env` 中设置 `AUTH_LOGIN_MAX_FAILURES_PER_IP=100`，`AUTH_LOGIN_BLOCK_SECONDS=60`。
- **日志示例**（已脱敏）：
  ```
  login_failed ip_hash=a1b2c3d4e5f6 user_hash=7f8e9d0c1b2a
  ```
  其中 `ip_hash` / `user_hash` 为 SHA-256 前 12 位，不可逆。
- **注意**：`AUTH_TRUSTED_PROXY_IPS` 必须正确配置；否则应用只读取直连 IP，Nginx 转发的真实客户端 IP 不会被计入限流。

> **429 响应不区分维度**：不暴露是 IP 被封还是用户名被封，也不暴露管理员用户名是否存在。

### 8.6 CORS 拒绝（分域部署）

- **现象**：浏览器控制台 `No 'Access-Control-Allow-Origin' header`。
- **修复**：
  - `.env` 中 `FRONTEND_ORIGIN` 列出浏览器实际访问的 origin（含协议、域名、端口）；
  - 多个 origin 用逗号分隔：`https://a.com,https://b.com`；
  - **不要**用通配符。

### 8.6 Scheduler 未获得锁

- **现象**：`journalctl` 含 `Scheduler lock: skipped (held by another instance)`。
- **原因**：同机有另一个 Scheduler 进程持有锁（手工 `python -m app.main`、调试用 uvicorn、第二个 systemd 单元）。
- **修复**：

```bash
pgrep -af 'uvicorn|app.main'
```

```bash
sudo kill <pid>
```

```bash
sudo systemctl restart ai-radar-backend
```

### 8.7 Scheduler 获得锁但没有任务

- **现象**：`/api/scheduler/status` 返回 `running=true, job_count=0`。
- **原因**：当前没有 enabled 订阅。`SchedulerService.startup_recovery` 只为 `enabled=True` 订阅创建任务。
- **修复**：
  1. 在 Subscriptions 页面新建并启用订阅；
  2. 或调用 `POST /api/subscriptions/{id}/enable`；
  3. 触发一次重启会立即重建任务（可选）。

### 8.8 两个进程都认为自己是 owner

- **现象**：观察发现 `data/.scheduler.lock` 存在，但两个进程都在跑 APScheduler 任务。
- **原因**：极少见。**不要**在运行时手工 `rm .scheduler.lock`。
- **修复**：

```bash
sudo systemctl stop ai-radar-backend
```

```bash
pgrep -af 'uvicorn|app.main'
```

```bash
# 杀掉所有残留进程
sudo kill -9 <pid>
```

```bash
ls /opt/ai-radar/backend/data/.scheduler.lock
```

> 文件可保留。下次启动会自动覆盖 owner 标记。

```bash
sudo systemctl start ai-radar-backend
```

### 8.9 SQLite 锁等待 / 写入失败

- **现象**：`journalctl` 含 `database is locked`。
- **原因**：长事务或并发写超 `DATABASE_BUSY_TIMEOUT_MS`。
- **修复**：
  1. 检查是否有未完成的手动扫描（`/api/scan/runs` 状态）；
  2. 临时调大 `DATABASE_BUSY_TIMEOUT_MS=10000` 并重启；
  3. 长期方案是切到 PostgreSQL（T050）。

### 8.10 SQLite 权限问题

- **现象**：`journalctl` 含 `OperationalError: unable to open database file`。
- **原因**：`/opt/ai-radar/backend/data` 不可写。
- **修复**：

```bash
sudo chown -R ai-radar:ai-radar /opt/ai-radar/backend/data
```

```bash
sudo chmod 750 /opt/ai-radar/backend/data
```

```bash
sudo systemctl restart ai-radar-backend
```

### 8.11 Alembic head 不一致

- **现象**：`alembic current` 与 `alembic heads` 输出不同。
- **原因**：多分支 migration；当前项目 head 为 `9a1c2d3e4f50`（基线 `fed59b3d6108`），不应出现多 head。
- **修复**：

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic history
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic upgrade head
```

> 若冲突来自手工修改 migrations 文件，**立即回滚代码**到上一稳定版本。

### 8.12 前端 404

- **现象**：访问 `https://<your-domain>/subscriptions` 404。
- **原因**：`try_files` 未生效或 `dist/` 未构建。
- **修复**：

```bash
ls /opt/ai-radar/frontend/dist/index.html
```

```bash
sudo nginx -t
```

```bash
sudo systemctl reload nginx
```

### 8.13 API 502

- **现象**：`/api/*` 返回 502。
- **原因**：后端进程未运行 / 端口不匹配。
- **修复**：

```bash
sudo systemctl status ai-radar-backend
```

```bash
sudo journalctl -u ai-radar-backend -n 100
```

```bash
curl -s http://127.0.0.1:8000/api/health
```

> 修复后端后再 reload Nginx（无需重启）。

### 8.14 RSS / 数据源抓取失败

- **现象**：扫描 `ScanRun` 中 `error_message` 含 `timeout` / `403` / `404`。
- **查看位置**：`/api/scan/runs/{id}` 或后端日志。
- **常见原因**：
  1. RSS URL 失效 / 反爬；
  2. TwitterAPI.io Key 失效或超额；
  3. Hacker News 限流（当前默认实现无强限流，需关注 `HACKERNEWS_*` 变量，但 MVP 默认未启用该源）；
  4. 网络出站被防火墙拦截。
- **修复**：在 Sources 页面调整配置 / 替换 URL / 关闭该源。

### 8.15 飞书通知失败

- **现象**：`NotificationDelivery.status=failed`。
- **查看位置**：`journalctl | grep feishu`（已脱敏 `webhook=***MASKED***`）。
- **常见原因**：
  1. Webhook URL 错误；
  2. 签名校验失败（启用签名但 Secret 不匹配）；
  3. 飞书端限流；
  4. 网络出站被防火墙拦截。
- **修复**：在 Settings 页面用"测试发送"验证。

### 8.16 SMTP 失败

- **现象**：`NotificationDelivery.status=failed`，`error_message` 含 `SMTP` / `auth`。
- **常见原因**：
  1. 端口 / TLS 配置错误（465 SSL vs 587 STARTTLS）；
  2. 用户名密码错误（注意是 SMTP 授权码而非登录密码）；
  3. 发件邮箱未在 SMTP 服务端授权白名单。
- **修复**：在 Settings 页面用"测试发送"验证。

### 8.17 日报没有生成

- **现象**：`Reports` 页面无新条目。
- **常见原因**：
  1. 当前没有 enabled 订阅；
  2. Scheduler 未获得锁（§8.6）；
  3. `ScanOrchestrator` 因数据源问题连续失败，`reports` 触发生成时无候选热点。
- **修复**：手动调用 `POST /api/reports/generate` 验证；检查 `/api/scheduler/status` 任务数。

### 8.18 日报重复发送

- **现象**：同一窗口的日报被发送多次。
- **常见原因**：同机启动了多个 Scheduler 进程（违反 §5.2）。
- **修复**：

```bash
pgrep -af 'uvicorn|app.main'
```

```bash
sudo kill <duplicated-pid>
```

> 当前文件锁设计已能阻止多 owner，但**手工重复启动**会在 owner 切换间隙重复触发任务。

### 8.19 磁盘空间不足

- **现象**：`journalctl` 报 `No space left on device`。
- **常见原因**：`journald` 占用 `/var/log/journal` 过大。
- **修复**：

```bash
sudo journalctl --vacuum-size=200M
```

> 长期方案：配置 `journald.conf` `SystemMaxUse=` 限制大小（T047 日志轮转）。

### 8.20 日志增长

- **现象**：`/var/log/journal` 持续增长。
- **修复**：同上 `journalctl --vacuum-size`；或配置 `/etc/systemd/journald.conf` 的 `SystemMaxUse`。

### 8.21 服务重启后任务恢复

- **现象**：重启后 `job_count=0`，订阅未恢复。
- **查看位置**：`journalctl | grep "Startup recovery"`。
- **原因**：
  1. 数据库中无 enabled 订阅；
  2. `data/scheduler.db` 被破坏（不正确的多次启动）。
- **修复**：
  1. 确认订阅 enabled；
  2. 必要时从备份恢复 `data/scheduler.db`（**注意**：与 `data/ai_radar.db` 同步）；
  3. `systemctl restart` 触发 `startup_recovery` 重新创建任务。

---

## 9. 上线前安全检查清单

按顺序逐项确认，**全部通过后方可邀请用户**。

### 9.1 文件 / 仓库

- [ ] `.env` 未进入 Git（`git log -- .env` 应为空）。
- [ ] `data/ai_radar.db` / `data/scheduler.db` / `data/.scheduler.lock` 未进入 Git（`.gitignore` 已包含）。
- [ ] `frontend/dist` 未提交（`.gitignore` 已包含）。

### 9.2 凭据强度

- [ ] `AUTH_JWT_SECRET` 长度 ≥ 32，且非弱默认。
- [ ] `ADMIN_PASSWORD_HASH` 是合法 bcrypt（`$2a$` / `$2b$` / `$2y$` 开头）。
- [ ] 管理员密码 ≥ 12 字符，包含大小写、数字、符号。
- [ ] `ADMIN_USERNAME` 已改为非默认。
- [ ] `OPENROUTER_API_KEY` 是真实有效 Key。
- [ ] `TWITTERAPI_IO_API_KEY`（如启用）真实有效。
- [ ] 飞书 Webhook / SMTP 凭据真实有效。

### 9.3 应用配置

- [ ] `APP_ENV=production`。
- [ ] `APP_DEBUG=false`。
- [ ] `APP_HOST=127.0.0.1`（仅监听 loopback）。
- [ ] `AI_MOCK_MODE=false`。
- [ ] `SCHEDULER_ENABLED=true`。
- [ ] `FRONTEND_ORIGIN` 列出明确域名，**不含通配符**。

### 9.4 网络与端口

- [ ] 防火墙仅开放 80 / 443 / 22；后端 8000 不对外暴露。
- [ ] Nginx 80 端口 301 跳到 443。
- [ ] HTTPS 证书有效（`certbot certificates`）。
- [ ] 自动续期验证通过（`certbot renew --dry-run`）。
- [ ] 严格 TLS 配置（TLSv1.2+）。

### 9.5 文件与目录权限

- [ ] `/opt/ai-radar/backend/.env` 权限 `0640`，owner `ai-radar:ai-radar`。
- [ ] `/opt/ai-radar/backend/data` 权限 `0750`，owner `ai-radar:ai-radar`。
- [ ] `/opt/ai-radar/backend/.venv` owner `ai-radar`。
- [ ] `/var/log/ai-radar` owner `ai-radar`。
- [ ] Nginx 站点配置权限 `0644`，owner `root`。

### 9.6 运行时验证

- [ ] `systemctl status ai-radar-backend` 显示 `active (running)`。
- [ ] `journalctl -u ai-radar-backend -n 200` 无 `ERROR`。
- [ ] `/api/health` 返回 200 且 `environment=production`。
- [ ] 登录返回 200 + `Set-Cookie` 含 `HttpOnly; Secure; SameSite=Lax`。
- [ ] `/api/scheduler/status` `lock_held=true` 且 `running=true`。
- [ ] `data/.scheduler.lock` 文件存在且 owner 为 `ai-radar`。
- [ ] `/api/subscriptions` 列表能正常返回（首次为空）。
- [ ] 创建一条数据源 / 订阅后 `/api/scan/trigger` 成功。
- [ ] 飞书 / 邮件通知测试发送成功。
- [ ] Nginx 兜底规则下访问 `/.env`、`/data/...` 返回 404。

### 9.7 进程与备份

- [ ] 单一 systemd 单元（`ai-radar-backend.service`），无重复 unit。
- [ ] `pgrep -af uvicorn` 仅显示 `ai-radar` 用户的进程。
- [ ] **自动备份**：已交付 CLI（`backup_databases` / `restore_databases`）；运维按 §11 配置 cron / systemd timer / 异机复制。
- [ ] 至少保留 1 个异地副本（运维另行配置）。

### 9.8 安全响应头

- [ ] `X-Frame-Options: DENY`。
- [ ] `X-Content-Type-Options: nosniff`。
- [ ] `Referrer-Policy: strict-origin-when-cross-origin`。
- [ ] `Strict-Transport-Security: max-age=31536000; includeSubDomains`。

### 9.9 文档与流程

- [ ] `docs/production-deployment-guide.md` 已交付并可访问。
- [ ] 运维人员已知升级流程（§7.1）。
- [ ] 运维人员已知回滚流程（§7.3）。
- [ ] 运维人员已知最小排错（§8）。

### 9.10 不在首次上线要求

- ~~登录限流（T034）~~ ✅ 已完成（应用层 SQLite 持久化 + 进程内 LRU）；
- ~~数据库自动备份（T035）~~ ✅ 已完成（CLI + 校验 + 保留策略 + 恢复预检）；
- 生产 OpenAPI 关闭（T042）；
- 故障排错完整指南（T037）；
- 密钥轮换流程（T038）；
- 监控告警（T049）。

---

## 10. 文档自检

本节是文档交付前的自检结果摘要。

| 检查 | 结果 |
|------|------|
| 所有路径与变量来自真实代码 | ✅ `backend/app/core/config.py` / `auth.py` / `scheduler_lock.py` / `services/scheduler_service.py` / `services/database_backup_service.py` / `app/main.py` / `.env.example` |
| 命令可按顺序执行 | ✅ 每节逐条；不使用 `&&` / `;` |
| 没有真实凭据 | ✅ 仅示例结构，`<placeholder>` 与生成命令 |
| 没有声称多服务器 | ✅ §0 / §1.4 明示限制 |
| 没有声称 SQLite 适合大规模并发 | ✅ §1 / §3.2 明示 |
| 没有把文件锁说成分布式锁 | ✅ §0 / §1.4 明示 |
| 没有依赖 Windows 路径 | ✅ 全部 Ubuntu 路径 |
| 没有依赖 Claude 计划文件 | ✅ 独立交付 |
| 没有把未实现功能写成已完成 | ✅ §0 / 各任务明确标"不在本文档范围" |
| 没有提前完成 T034/T035/T037 | ✅ T034 / T035 / T036 已完成；T037 / T042 / T049 标"不在首次上线要求" |
| systemd / Nginx 与项目真实命令一致 | ✅ `app/main.py: lifespan` / `uvicorn` / `alembic` / `python -m app.scripts.hash_password` / `python -m app.scripts.backup_databases` / `python -m app.scripts.restore_databases` |

---

## 11. 数据库备份与恢复

> **任务编号**：T035
> **基线**：`b0fc60f`（T035 备份恢复 + T036 Alembic/安装一致性完成）
> **实现**：`backend/app/services/database_backup_service.py` + `app/scripts/backup_databases.py` + `app/scripts/restore_databases.py`
> **测试**：`backend/tests/test_database_backup_service.py`（42 个用例）+ `backend/scripts/e2e_backup_restore_drill.py`（隔离演练）

### 11.1 重要边界（先读）

1. **不是分布式备份**：单服务器本地备份，不替代整机快照；不跨地域容灾。
2. **不自动上传云端**：所有备份文件留在本机 `BACKUP_DIRECTORY`（默认 `./backups`）。**异机复制必须另行配置**（`rsync` / `restic` / `borg` / 云存储 SDK）。
3. **生产环境必须先停服**：恢复是破坏性操作；`restore_databases.py` 拒绝未指定 `--yes` 的请求，并且**强烈要求先停止后端与 Scheduler**（§11.5）。
4. **备份文件含全部业务数据**：订阅 / 数据源 / 热点 / 报告 / 通知规则 / 登录限流记录 / 登录凭据哈希。**视为敏感文件**：权限 `0640`，owner `ai-radar:ai-radar`，**不得**放置在 Web 根目录或公开链接中。
5. **当前不宣称为"自动云备份"或"异机复制"**。公开上线前必须配套异机复制或云归档方案。
6. **跨数据库非事务一致**：主业务库（`ai_radar.db`）与 Scheduler 库（`scheduler.db`）**各自**通过 SQLite `Connection.backup()` API 获取自身一致性快照；两次 `backup()` 调用之间存在极短时间差（毫秒级），**不提供跨数据库事务级一致性保证**。同一次备份目录与 manifest 仍视为单一原子操作。

### 11.2 备份内容

每次备份在 `BACKUP_DIRECTORY` 下创建一个独立目录：

```text
backups/
  20260614T103000Z_<short-id>/
    ai_radar.db          # 业务数据库（WAL 模式在线一致性快照）
    scheduler.db         # APScheduler JobStore（独立 SQLite）
    manifest.json        # 备份元数据：版本 / 时间 / Git commit / Alembic revision
    checksums.sha256     # 各 db 文件的 SHA-256
```

**绝对不记录**（manifest 白名单）：

- JWT Secret / 管理员密码 / 密码哈希
- API Key / Cookie / 完整 .env
- 通知凭据（飞书 Webhook Secret、SMTP 密码）

### 11.3 日常备份

#### 11.3.1 手工备份

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases
```

预期输出：

```text
2026-06-14 ... INFO ... Backup created: /opt/ai-radar/backend/backups/20260614T103000Z_xxxxxx
BACKUP_OK /opt/ai-radar/backend/backups/20260614T103000Z_xxxxxx
```

#### 11.3.2 列出已存在备份

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases list
```

#### 11.3.3 校验备份

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases verify /opt/ai-radar/backend/backups/20260614T103000Z_xxxxxx
```

预期：`VERIFY_OK dir=... files=2 revision=9a1c2d3e4f50`。

#### 11.3.4 定时备份（systemd timer 示例，**不要自动安装**）

> 以下是参考配置；运维按需启用。**不**作为默认 systemd 单元的一部分。

`/etc/systemd/system/ai-radar-backup.timer`：

```ini
[Unit]
Description=AI Hot Radar - Database backup timer

[Timer]
# 每天凌晨 3:17 触发；避免 :00 / :30 整点高峰
OnCalendar=*-*-* 03:17:00
Persistent=true
Unit=ai-radar-backup.service

[Install]
WantedBy=timers.target
```

`/etc/systemd/system/ai-radar-backup.service`：

```ini
[Unit]
Description=AI Hot Radar - Database backup
After=network-online.target

[Service]
Type=oneshot
User=ai-radar
Group=ai-radar
WorkingDirectory=/opt/ai-radar/backend
EnvironmentFile=/opt/ai-radar/backend/.env
ExecStart=/opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases
Nice=10
```

启用（**仅运维决定后**）：

```bash
sudo systemctl daemon-reload
```

```bash
sudo systemctl enable --now ai-radar-backup.timer
```

```bash
sudo systemctl list-timers ai-radar-backup.timer
```

#### 11.3.5 保留策略

`.env`（或 `environment.d`）配置：

```bash
BACKUP_DIRECTORY=./backups
BACKUP_RETENTION_DAYS=14
BACKUP_RETENTION_COUNT=30
BACKUP_INCLUDE_SCHEDULER_DB=true
BACKUP_VERIFY_AFTER_CREATE=true
```

按上述规则清理（dry-run 预览）：

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases clean --dry-run
```

实际清理：

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases clean --yes
```

清理规则：

- 至少保留**最近一个**通过校验的合法备份；
- 超过 `BACKUP_RETENTION_DAYS` 天的备份被删除（按时间）；
- 超过 `BACKUP_RETENTION_COUNT` 数量的备份被删除（按数量，时间最早的最先被删）；
- 非本工具格式的目录 / 符号链接 / 损坏 manifest 的目录**绝不**被自动删除；
- 清理失败不会让新备份失败。

#### 11.3.6 异机复制建议（运维另行配置）

> 本节**不**由 T035 自动化。

```bash
# 每天凌晨 5:00 用 rsync 把当天最新备份推到异机 / 对象存储
rsync -a --delete /opt/ai-radar/backend/backups/ backup@backup-host:/srv/ai-radar-backups/$(date +%Y%m%d)/
```

可考虑：

- `restic` / `borgbackup`：去重 + 加密 + 保留策略；
- AWS S3 / Aliyun OSS：boto3 / oss2 SDK + 服务端加密；
- 离线介质：周轮换加密 U 盘 / 移动硬盘。

### 11.4 备份安全要求

| 项 | 要求 |
|------|------|
| 权限 | `0640` / 目录 `0750`，owner `ai-radar:ai-radar` |
| 不进 Web 根 | `BACKUP_DIRECTORY` 不得在 `frontend/dist` 或 Nginx root |
| 不进 Git | `.gitignore` 已包含 `backups/`、`*.backup`、`*.pre-restore-*` |
| 不进聊天 / 工单 / 公开链接 | 含全部业务数据，**视为敏感** |
| 加密 | 推荐 `gpg` / `age` 加密后再异机复制 / 上云 |

### 11.5 恢复流程（破坏性操作）

**生产环境必须按顺序执行**。

#### 11.5.1 步骤总览

1. 通知用户即将停服；
2. 停止后端（systemd）；
3. 确认 Scheduler 已停；
4. 校验备份；
5. 执行恢复；
6. 验证 Alembic / 数据；
7. 启动后端；
8. Smoke test。

#### 11.5.2 详细命令

```bash
# 1) 停止后端
sudo systemctl stop ai-radar-backend
```

```bash
# 2) 确认 Scheduler 已停
sudo journalctl -u ai-radar-backend -n 50 | grep -i "Scheduler lock\|Scheduler shutdown"
```

```bash
pgrep -af uvicorn
```

> 预期：无输出。

```bash
# 3) 校验备份
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.backup_databases verify /opt/ai-radar/backend/backups/20260614T103000Z_xxxxxx
```

```bash
# 4) 执行恢复
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python -m app.scripts.restore_databases /opt/ai-radar/backend/backups/20260614T103000Z_xxxxxx --yes
```

> 工具自动：
> - 校验 manifest / checksum / integrity_check / schema；
> - 拒绝危险目标路径（前端 / 系统目录等）；
> - 恢复前在目标同目录保存 `.pre-restore-<timestamp>` rollback 副本；
> - 清理目标旁的 WAL/SHM；
> - 先恢复主库，成功后再恢复 Scheduler。

```bash
# 5) 验证 Alembic
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/alembic current
```

> 预期：`9a1c2d3e4f50 (head)`。

```bash
# 6) 启动后端
sudo systemctl start ai-radar-backend
```

```bash
# 7) Smoke test
curl -s http://127.0.0.1:8000/api/health
```

```bash
# 8) 登录验证
curl -i -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"<ADMIN_USERNAME>","password":"<plain-password>"}' \
  -c /tmp/cookies.txt
```

```bash
curl -s -b /tmp/cookies.txt http://127.0.0.1:8000/api/subscriptions
```

```bash
curl -s -b /tmp/cookies.txt http://127.0.0.1:8000/api/scheduler/status
```

```bash
sudo journalctl -u ai-radar-backend -n 50
```

#### 11.5.3 错误回滚

恢复过程中任何步骤失败：

1. **不要**再次执行 `restore_databases`；
2. 工具已自动在目标旁留下 `*.pre-restore-<UTC时间戳>` 文件，可手工恢复：
   ```bash
   cd /opt/ai-radar/backend/data
   ```

   ```bash
   ls ai_radar.db.pre-restore-*
   ```

   ```bash
   sudo -u ai-radar cp ai_radar.db.pre-restore-<timestamp> ai_radar.db
   ```

   ```bash
   sudo -u ai-radar cp scheduler.db.pre-restore-<timestamp> scheduler.db
   ```
3. 重新 `systemctl start ai-radar-backend`，按 §7.1 验证；
4. 如有 Alembic 异常，再次执行 `alembic upgrade head`；
5. 仍有问题则**停止服务**，回滚代码到 T035 之前 + 使用本工具**回滚到更早的备份**。

### 11.6 隔离端到端演练（CI / 验收）

```bash
cd /opt/ai-radar/backend
```

```bash
sudo -u ai-radar /opt/ai-radar/backend/.venv/bin/python scripts/e2e_backup_restore_drill.py
```

预期最后两行：

```text
[...] E2E drill SUCCESS
  cleaned: /tmp/ai_radar_e2e_drill_*
```

演练**绝不触碰**真实 `backend/data/`，全程在 `tempfile.mkdtemp` 隔离目录。

### 11.7 不在 T035 范围

- 自动云备份 / 异机复制（运维按 §11.3.6 另行配置）；
- PostgreSQL 切换与对应备份工具（T050）；
- 备份文件加密（运维按 §11.4 用 `gpg` / `age` 等）；
- 备份文件监控告警（T049）；
- Web 管理页面（v0.1 锁定：CLI only）；
- 自动跨服务器备份（不支持多服务器）；
- 跨数据库事务级一致性（仅在切换到 PostgreSQL 后由 DB 引擎提供）。

---

*文档交付时间：2026-06-13（更新：2026-06-14 T034 限流完成；2026-06-14 T035 备份恢复完成；2026-06-15 T036 Alembic/安装一致性完成）*
*任务编号：T036*
