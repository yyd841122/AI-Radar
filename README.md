# AI Hot Radar

智能热点订阅平台 — 用户自定义主题，系统自动从多个信息源发现、去重、合并、评分热点内容，并通过 Web、飞书或 Email 通知用户。

## 当前阶段

MVP 开发阶段（v0.1）。已完成项目骨架初始化（T002）。

## 技术栈

| 层级 | 技术 |
|------|------|
| Backend | Python 3.12 + FastAPI + SQLAlchemy 2.0 + SQLite |
| Frontend | Vue 3 + TypeScript + Vite + Naive UI + Pinia |
| AI | OpenRouter |
| Scheduler | APScheduler 3.11.x |
| Config | pydantic-settings |

## 目录结构

```
Ai-radar/
├── backend/           # FastAPI 后端
├── frontend/          # Vue 3 前端
├── docs/              # PRD 和决策文档
├── .gitignore
├── .env.example
├── CLAUDE.md
└── README.md
```

## Windows 本地环境要求

- Python >= 3.12
- Node.js >= 20
- npm >= 10

## 后端安装和启动

```bash
cd backend
```

```bash
python -m venv .venv
```

```bash
.venv\Scripts\activate
```

```bash
pip install -e ".[dev]"
```

```bash
cp .env.example .env
```

> 编辑 `backend/.env` 填写必要配置。MVP 骨架阶段不依赖外部 API Key 即可启动。

```bash
# 首次安装：执行 Alembic Migration 建表（当前 head：9a1c2d3e4f50）
alembic current
```

```bash
alembic upgrade head
```

> 验证：`alembic current` 应显示 `9a1c2d3e4f50 (head)`。
> 数据库与 Scheduler DB 的边界：
> - 主业务库（`data/ai_radar.db`）由 Alembic 管理；
> - Scheduler JobStore（`data/scheduler.db`）由 APScheduler 自建，**不**走 Alembic；
> - 首次安装不需要手工 `create_all`；`main.py` lifespan 不会自动建表。

```bash
# 可选：生成管理员密码 bcrypt 哈希（写入 .env 的 ADMIN_PASSWORD_HASH=）
python -m app.scripts.hash_password
```

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

后端启动后访问：http://localhost:8000/api/health

> **Scheduler 单实例保护**：同一台机器上仅首个启动的进程会获得文件锁并真正运行 APScheduler；其余进程仍可作为纯 API worker 处理 HTTP 请求。可通过 `SCHEDULER_ENABLED=false` 在测试环境旁路该机制。锁文件默认位于 `backend/data/.scheduler.lock`（可通过 `SCHEDULER_LOCK_PATH` 覆盖）。当前方案仅支持单服务器 / 本地文件系统，**不**支持 NFS / 多服务器部署。

## 前端安装和启动

```bash
cd frontend
```

```bash
npm install
```

```bash
cp .env.example .env
```

```bash
npm run dev
```

前端启动后访问：http://localhost:3000

## 健康检查方式

后端启动后，直接访问：

```
http://localhost:8000/api/health
```

预期响应：

```json
{
  "status": "ok",
  "service": "ai-hot-radar-backend",
  "version": "0.1.0",
  "environment": "development"
}
```

前端 Dashboard 页面会自动检测后端连接状态并显示 Connected / Disconnected。

## 生产部署

完整的生产部署与运行指南（systemd / Nginx / HTTPS / 升级 / 回滚 / 排错）：

- [docs/production-deployment-guide.md](docs/production-deployment-guide.md)

主要内容：

- 单服务器 Ubuntu 22.04/24.04 部署架构
- 生产环境变量清单与启动安全自检
- 首次部署流程（创建用户、构建、Alembic、systemd、Nginx、HTTPS）
- systemd 服务契约与多 worker 行为
- Nginx + Let's Encrypt + Cookie Secure
- 升级与回滚流程
- 首次上线最小排错（21 个常见问题）
- 上线前安全检查清单（9 大类）

**重要边界**：当前仅支持**单服务器**部署（Scheduler 基于本地文件锁），**不支持多服务器 / NFS / 容器集群**。SQLite 仅适合 MVP 单管理员低并发场景。

## 测试方式

### 后端测试

```bash
cd backend
```

```bash
.venv\Scripts\activate
```

```bash
pytest tests/ -v
```

### 后端 Lint

```bash
cd backend
```

```bash
.venv\Scripts\activate
```

```bash
ruff check app/
```

### 前端类型检查

```bash
cd frontend
```

```bash
npm run type-check
```

### 前端构建

```bash
cd frontend
```

```bash
npm run build
```

## 环境变量说明

| 文件 | 用途 |
|------|------|
| `backend/.env.example` | 后端配置（数据库、AI 模型、数据源 API Key、通知渠道） |
| `frontend/.env.example` | 前端配置（API 地址，开发环境留空即可） |
| `.env.example` | 根目录说明文件 |

所有 `.env.example` 只包含变量名和占位符，不含真实密钥。

## 当前已实现

- [x] 后端 FastAPI 项目骨架
- [x] 健康检查接口 `GET /api/health`
- [x] 前端 Vue 3 + Vite + TypeScript + Naive UI 骨架
- [x] Dashboard 占位页面（后端状态、数据源状态、统计占位）
- [x] 路由占位（Dashboard / Subscriptions / Hotspots / Reports / Sources / Settings）
- [x] 前后端健康检查连接
- [x] 环境变量模板
- [x] 日志配置（含敏感信息脱敏）
- [x] 后端健康检查测试（4 个测试用例）
- [x] Ruff Lint 配置
- [x] TypeScript 类型检查
- [x] Vite 构建通过
- [x] 数据库基础设施（异步引擎、Session 管理、PRAGMA 配置）
- [x] 15 个 ORM 模型（Subscription、SearchStrategy、DataSource、SourceCursor、RawContent、ScanRun、ScanSourceRun、HotspotEvent、HotspotSource、SubscriptionMatch、NotificationRule、NotificationDelivery、Report、ApiUsageLog、SystemSetting）
- [x] Alembic Migration 配置和初始 Migration
- [x] 数据库测试（29 个测试用例：引擎、PRAGMA、Migration、唯一约束、分数约束、外键级联、JSON、UTC 时间、安全）
- [x] Subscription CRUD API（7 个端点：创建、列表、查询、更新、启用、停用、删除）
- [x] Subscription API 测试（47 个测试用例：创建校验、分页筛选排序、更新、启停、删除、安全）
- [x] OpenRouter Client（HTTP 请求、重试、fallback、Mock 模式）
- [x] SearchStrategy CRUD API（6 个端点：生成、历史列表、active、查询、编辑、激活）
- [x] SearchStrategy 测试（62 个测试用例：Mock 生成、版本管理、查询编辑、结构化校验、安全回归）

## 数据库技术栈

| 组件 | 说明 |
|------|------|
| ORM | SQLAlchemy 2.0 异步（async_sessionmaker + AsyncSession） |
| 数据库 | SQLite + WAL 模式，foreign_keys=ON |
| Migration | Alembic（async 模式，render_as_batch=True 支持 SQLite ALTER） |
| 驱动 | aiosqlite |

### 数据模型概览（15 张表）

```
data_sources          ← 系统可用的数据源（Twitter、HN、RSS 等）
subscriptions         ← 用户创建的监控订阅
 ├── search_strategies  ← AI 生成的结构化搜索策略
 ├── source_cursors     ← 增量扫描游标
 ├── scan_runs          ← 扫描任务记录
 │    └── scan_source_runs ← 单数据源扫描记录
 ├── notification_rules ← 通知策略
 │    └── notification_deliveries ← 通知投递记录
 ├── subscription_matches ← 订阅-热点匹配
 └── reports            ← 报告
raw_contents          ← 原始采集内容
hotspot_events        ← 去重合并后的热点事件
 ├── hotspot_sources    ← 热点-原始内容关联
 └── subscription_matches ← 订阅-热点匹配
api_usage_logs        ← API 调用量和成本记录
system_settings       ← 系统配置（含加密存储）
```

### 数据库常用命令

以下命令均在 `backend/` 目录下执行：

```bash
# 查看 Migration 当前版本（当前 head：9a1c2d3e4f50）
alembic current
```

```bash
# 执行 Migration upgrade
alembic upgrade head
```

```bash
# 执行 Migration downgrade（回退到 base）
alembic downgrade base
```

```bash
# 创建新的 Migration（修改 ORM 模型后）
alembic revision --autogenerate -m "描述"
```

```bash
# 数据库测试
pytest tests/test_database.py -v
```

```bash
# 全部测试
pytest tests/ -v
```

### 数据库注意事项

- **当前 Alembic head**：`9a1c2d3e4f50`（T034 登录限流 + T035 备份恢复后）；首个 head 为 `fed59b3d6108`（v0.1 初始 schema）。
- **主业务库由 Alembic 管理**：`data/ai_radar.db` 的全部 schema 变更走 `alembic upgrade head`；`main.py` lifespan **不**调用 `create_all` 静默建表。
- **Scheduler JobStore 由 APScheduler 自管**：`data/scheduler.db` 包含 `apscheduler_jobs` 表，由 `SQLAlchemyJobStore` 在首次 `scheduler.start()` 时创建；**不**走 Alembic，**不要**给它写 migration。
- **首次安装流程**：克隆 → venv → `pip install -e ".[dev]"` → `cp .env.example .env` → `alembic upgrade head` → `uvicorn ...`。
- **downgrade 风险**：`alembic downgrade` 会丢弃 T034 引入的 `login_attempts` 表（含限流计数），生产环境**必须**先备份再操作；建议仅在 CI / 测试环境演练。
- **SQLite WAL 模式**：通过引擎 connect 事件自动设置，所有连接生效
- **foreign_keys=ON**：通过 PRAGMA 在每个连接上启用，SQLite 默认关闭
- **禁止启动时自动 Migration**：`main.py` lifespan 不执行 `create_all()`，Migration 由 Alembic CLI 管理
- **禁止提交数据库文件**：`*.db` 已在 `.gitignore` 中排除
- **PostgreSQL 迁移**：ORM 模型和 Migration 兼容 PostgreSQL，修改 `DATABASE_URL` 即可切换
- **SQLite ALTER 限制**：Alembic 使用 `render_as_batch=True` 处理 SQLite 的 ALTER TABLE 限制

## Subscription API

后端分层架构：Router → Service → Repository → SQLAlchemy AsyncSession。

### API 端点

| 方法 | 路径 | 说明 | 状态码 |
|------|------|------|--------|
| POST | `/api/subscriptions` | 创建订阅 | 201 |
| GET | `/api/subscriptions` | 订阅列表（分页、筛选、排序） | 200 |
| GET | `/api/subscriptions/{id}` | 查询单条订阅 | 200 / 404 |
| PATCH | `/api/subscriptions/{id}` | 部分更新订阅 | 200 / 404 |
| DELETE | `/api/subscriptions/{id}` | 删除订阅 | 204 / 404 |
| POST | `/api/subscriptions/{id}/enable` | 启用订阅（幂等） | 200 / 404 |
| POST | `/api/subscriptions/{id}/disable` | 停用订阅（幂等） | 200 / 404 |

### 列表查询参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `page` | int | 1 | 页码（≥1） |
| `page_size` | int | 20 | 每页数量（1–100） |
| `enabled` | bool | - | 按启用状态筛选 |
| `monitoring_mode` | string | - | 按监控模式筛选 |
| `search` | string | - | 搜索 name 和 topic |
| `sort_by` | string | created_at | 排序字段白名单 |
| `sort_order` | string | desc | asc / desc |

### 创建请求示例

```bash
curl -X POST http://localhost:8000/api/subscriptions \
  -H "Content-Type: application/json" \
  -d '{
    "name": "AI 热点监控",
    "topic": "人工智能和大语言模型最新进展",
    "scan_frequency": "1h",
    "content_languages": ["en", "zh"],
    "summary_language": "zh-CN"
  }'
```

### 受控扫描频率

`30m` / `1h` / `3h` / `6h` / `24h`

### 字段校验规则

- `name`: 1–120 字符，去除首尾空格
- `topic`: 1–500 字符，接受中文/英文/Unicode
- `summary_language`: 不强制中文，支持 `original`、`en`、`zh-CN` 等
- 数组字段：自动去空项、去首尾空格、去重
- 评分阈值：0–100 范围
- `maximum_report_items`: 1–100
- `delivery_schedule`: JSON 配置，校验 type/times/timezone 结构
- 扫描频率与通知时间保持分离

### 当前尚未实现

> 注意：Subscription API 当前仅管理订阅规则，以下功能将在后续任务实现。

- SearchStrategy 自动生成
- 定时扫描调度
- 数据源接入
- 通知规则

## 当前尚未实现

- [ ] OpenRouter AI 主题理解
- [ ] 数据源接入（TwitterAPI.io / HN Algolia / RSS）
- [ ] 原始内容处理和去重
- [ ] 热点事件合并
- [ ] AI 审核和评分
- [ ] 定时扫描调度
- [ ] 飞书 / Email 通知
- [ ] 报告和通知历史

## SearchStrategy API

通过 OpenRouter AI 将用户订阅主题转换为结构化搜索策略。

### API 端点

| 方法 | 路径 | 说明 | 状态码 |
|------|------|------|--------|
| POST | `/api/subscriptions/{id}/search-strategies/generate` | 生成搜索策略 | 201 / 404 / 502 / 503 |
| GET | `/api/subscriptions/{id}/search-strategies` | 策略历史列表 | 200 |
| GET | `/api/subscriptions/{id}/search-strategies/active` | 当前 active 策略 | 200 / 404 |
| GET | `/api/search-strategies/{id}` | 查询指定策略 | 200 / 404 |
| PATCH | `/api/search-strategies/{id}` | 编辑策略（创建 user_edit 版本） | 200 / 404 / 422 |
| POST | `/api/search-strategies/{id}/activate` | 激活历史策略（幂等） | 200 / 404 |

### 版本管理

- 每次生成创建新版本，版本号递增
- 新版本自动成为 active，旧版本停用
- 同一订阅同一时间只有一个 active 策略
- 用户编辑基于现有策略创建 `user_edit` 新版本
- 生成失败时旧 active 策略保持不变

### AI 配置

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `OPENROUTER_API_KEY` | OpenRouter API Key | 空（必填） |
| `OPENROUTER_BASE_URL` | API 基础 URL | `https://openrouter.ai/api/v1` |
| `AI_FAST_MODEL` | 快速模型角色 | `google/gemini-2.0-flash-001` |
| `AI_ANALYSIS_MODEL` | 分析模型角色 | `google/gemini-3.5-flash` |
| `AI_FALLBACK_MODELS` | 备选模型列表 | `[]` |
| `AI_REQUEST_TIMEOUT_SECONDS` | 请求超时 | `60` |
| `AI_MAX_RETRIES` | 最大重试次数 | `2` |
| `AI_MOCK_MODE` | Mock 模式（不访问网络） | `false` |
| `AI_MAX_PROMPT_CHARS` | 最大 Prompt 字符数 | `8000` |
| `AI_MAX_RESPONSE_TOKENS` | 最大响应 token | `2000` |

### Mock 模式

设置 `AI_MOCK_MODE=true` 可在不调用 OpenRouter 的情况下测试完整流程。

## 下一任务

T006：数据源管理（DataSource API 或 TwitterAPI.io 接入）
