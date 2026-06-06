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
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

后端启动后访问：http://localhost:8000/api/health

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
# 查看 Migration 当前版本
alembic current

# 执行 Migration upgrade
alembic upgrade head

# 执行 Migration downgrade（回退到 base）
alembic downgrade base

# 创建新的 Migration（修改 ORM 模型后）
alembic revision --autogenerate -m "描述"

# 数据库测试
pytest tests/test_database.py -v

# 全部测试
pytest tests/ -v
```

### 数据库注意事项

- **SQLite WAL 模式**：通过引擎 connect 事件自动设置，所有连接生效
- **foreign_keys=ON**：通过 PRAGMA 在每个连接上启用，SQLite 默认关闭
- **禁止启动时自动 Migration**：`main.py` lifespan 不执行 `create_all()`，Migration 由 Alembic CLI 管理
- **禁止提交数据库文件**：`*.db` 已在 `.gitignore` 中排除
- **PostgreSQL 迁移**：ORM 模型和 Migration 兼容 PostgreSQL，修改 `DATABASE_URL` 即可切换
- **SQLite ALTER 限制**：Alembic 使用 `render_as_batch=True` 处理 SQLite 的 ALTER TABLE 限制

## 当前尚未实现

- [ ] 订阅 CRUD
- [ ] OpenRouter AI 主题理解
- [ ] 数据源接入（TwitterAPI.io / HN Algolia / RSS）
- [ ] 原始内容处理和去重
- [ ] 热点事件合并
- [ ] AI 审核和评分
- [ ] 定时扫描调度
- [ ] 飞书 / Email 通知
- [ ] 报告和通知历史

## 下一任务

T004：Subscription CRUD API
