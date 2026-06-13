# AI Hot Radar — 项目 CLAUDE.md

## 项目概览

AI Hot Radar 是一个智能热点订阅平台。用户可以创建自定义监控主题，系统自动从 Twitter/X、Hacker News、官方 RSS/Atom 等来源发现热点内容，通过 OpenRouter AI 完成主题理解、内容分析、事件合并和多维评分，最终通过 Web 页面、飞书机器人或 Email 通知用户。

当前阶段：MVP 开发（v0.1）。

## 当前技术栈

| 层级 | 技术 |
|------|------|
| Backend | Python 3.12 + FastAPI + SQLAlchemy 2.0 + SQLite |
| Frontend | Vue 3 + TypeScript + Vite + Naive UI + Pinia |
| AI | OpenRouter（逻辑角色配置，不写死模型 ID） |
| Scheduler | APScheduler 3.11.x AsyncIOScheduler（单实例） |
| Config | pydantic-settings + .env |

## 当前目录结构

```
Ai-radar/
├── backend/           # FastAPI 后端
│   ├── alembic/       # Alembic Migration（env.py, versions/）
│   ├── alembic.ini    # Alembic 配置
│   ├── app/
│   │   ├── api/       # 路由（health, subscriptions, hotspots, ...）
│   │   ├── core/      # 配置、日志
│   │   ├── db/        # 数据库基础设施（base, session, init_db）
│   │   ├── models/    # SQLAlchemy ORM 模型（15 个模型）
│   │   ├── schemas/   # Pydantic 请求/响应模型
│   │   ├── services/  # 业务逻辑
│   │   ├── sources/   # 数据源适配器（twitter, hackernews, rss）
│   │   └── main.py    # FastAPI 入口
│   ├── tests/         # 后端测试
│   └── pyproject.toml
├── frontend/          # Vue 3 前端
│   ├── src/
│   │   ├── api/       # API 调用
│   │   ├── views/     # 页面组件
│   │   ├── stores/    # Pinia 状态
│   │   ├── router/    # Vue Router
│   │   └── main.ts    # 入口
│   └── package.json
├── docs/              # 项目文档
│   ├── mvp-product-requirements.md  # MVP PRD
│   └── mvp-decision-lock.md         # 决策锁定（最高优先级）
├── .gitignore
├── .env.example
├── CLAUDE.md          # 本文件
└── README.md
```

## 本地启动命令

### 后端

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate    # Windows
pip install -e ".[dev]"
cp .env.example .env      # 编辑 .env 填写配置
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 前端

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

## 测试命令

```bash
# 后端测试
cd backend
.venv\Scripts\activate
pytest tests/ -v

# 后端 Lint
cd backend
.venv\Scripts\activate
ruff check app/

# 前端类型检查
cd frontend
npm run type-check

# 前端构建
cd frontend
npm run build
```

## 代码规范

- Python：Ruff 检查，target py312，line-length 120
- TypeScript：strict 模式
- 命名：Python 使用 snake_case，TypeScript 使用 camelCase，数据库字段使用 snake_case
- 所有时间以 UTC 存储

## 安全规则

- API Key 不写入 Git，不记录日志，Web 不完整回显
- `.env.example` 只保留变量名和安全占位符
- 不绕过登录、验证码、反爬、访问控制
- AI 输出只作辅助判断，不作为事实依据

## API Key 规则

- 所有 API Key 通过环境变量或 Settings 页面配置
- 存储到数据库时加密（AES-256）
- 日志中自动脱敏
- 前端只显示 `***MASKED***` 格式

## Git 操作规则

- 未经用户明确授权，不执行 `git add`、`git commit`、`git push`
- 不创建远程仓库
- 不修改远程地址
- `.env` 文件不提交到 Git

## 命令执行规则（严格）

- 所有命令逐条执行
- **禁止**使用 `&&`
- **禁止**使用 `;`
- **禁止**使用 `||`
- **禁止**使用 `|` 连接命令
- **禁止**将 `cd` 与 `git`、`python`、`npm` 等命令合并
- 如果需要切换目录，先单独执行 `cd`，等待完成后再执行下一条命令

## Claude 在本项目中的工作边界

- 不访问当前项目之外的任何旧项目
- 不扩大 MVP 范围
- 不修改 `docs/mvp-product-requirements.md` 和 `docs/mvp-decision-lock.md`（除非用户明确要求）
- 不在未授权的情况下执行 git 操作
- 不调用真实外部 API（除非开发任务明确要求）
- 不创建业务数据库或执行数据库迁移（除非对应任务明确要求）

## 后续任务须知

**每个新任务开始前必须优先阅读 `docs/mvp-decision-lock.md`。**

如果 PRD 与决策锁定文档存在冲突，以 `docs/mvp-decision-lock.md` 为准，并在输出中报告冲突，不得擅自选择第三套方案。

## 认证与访问控制（v0.1 锁定）

**方案**：单管理员 + HttpOnly Cookie + 服务端 JWT 签名。

- 登录接口：`POST /api/auth/login`（公开）
- 登出接口：`POST /api/auth/logout`（公开）
- 当前状态：`GET /api/auth/me`（公开；未登录返回 401）
- 公开接口：`/api/health`、上述 3 个 auth 端点
- 受保护接口：所有其他 `/api/...` 管理 API
- Cookie 名称：`ai_radar_session`（可由 `AUTH_COOKIE_NAME` 覆盖）
- 签名算法：HS256（锁定）
- 默认有效期：12 小时（`AUTH_SESSION_MAX_AGE_SECONDS`）
- SameSite：lax（默认，dev / prod 一致）
- Secure：生产环境 True，开发环境 False
- 密码哈希：bcrypt（`bcrypt>=4,<5`）
- 启动校验：生产环境拒绝弱默认 Secret（`AUTH_JWT_SECRET`）与默认 Hash（`ADMIN_PASSWORD_HASH`）
- 内部 Scheduler / 通知 / 扫描走 Service，不通过 HTTP 调用自身 API，不受 401 保护影响

**管理员凭据来源**：

- `ADMIN_USERNAME`（默认 `admin`）
- `ADMIN_PASSWORD_HASH`（bcrypt 哈希）
- 通过 `python -m app.scripts.hash_password` 生成哈希

**前端**：

- `LoginView`（`/login`）
- 路由 `meta.public=true` 标记公开页面
- 路由 guard 拦截未登录访问管理页面
- `authEvents` 事件总线统一拦截 401
- 401 时清理状态 + 跳 `/login?redirect=...`
- 健康检查接口 `fetchHealth` 失败不触发认证跳转
- 登出按钮在头部右上角下拉菜单
- 移动端登录页适配（响应式 + 大屏间距）
