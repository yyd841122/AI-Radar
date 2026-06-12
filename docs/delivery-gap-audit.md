# AI Hot Radar — 交付缺口审计报告

> **任务编号**: T026  
> **审计日期**: 2026-06-12  
> **基线 Commit**: ac9e898  
> **Alembic**: fed59b3d6108 (head)

---

## 一、Git 与未追踪文件审计

### 1.1 未追踪文件清单

| 文件/目录 | 大小 | 用途 | 决策 |
|-----------|------|------|------|
| `backend/scripts/` | 3 个脚本 | T024/T023 验收临时数据脚本 | **删除**（临时脚本，非正式工具） |
| `backend/uv.lock` | ~2KB | uv 包管理器锁文件 | **加入 .gitignore**（使用 pip 管理依赖） |

### 1.2 脚本分析

**cleanup_T0241_test_data.py** - T024.1 Reports 验收后清理脚本
- 用途：清理 T0241_ACCEPTANCE_* 前缀的测试数据
- 决策：验收任务完成后应删除

**create_T0241_test_data.py** - T024.1 Reports 验收数据创建脚本
- 用途：创建 2 个订阅 + 7 个报告的测试数据
- 决策：验收任务完成后应删除

**t0231_setup_and_trigger.py** - T023.1 验收脚本
- 用途：创建测试订阅、数据源、热点事件，并触发日报生成
- 决策：验收任务完成后应删除

### 1.3 uv.lock 来源分析

`backend/uv.lock` 表明有人使用 uv 包管理器执行了 `uv lock`，但项目使用 pip 管理依赖（`pyproject.toml` + `.env`）。`uv.lock` 是 uv 的锁文件，不应混入 pip 管理项目。

**决策**：将 `uv.lock` 加入 `.gitignore`，不提交。

### 1.4 .gitignore 当前规则

已正确包含：
- `.env`, `.env.*`（排除真实密钥）
- `*.db`, `*.sqlite*`（数据库文件）
- `node_modules/`, `.venv/`
- `.claude/settings.local.json`

**建议补充**：`backend/uv.lock`

---

## 二、前端页面审计

### 2.1 路由与导航菜单

| 路由 | 组件 | 状态 | 备注 |
|------|------|------|------|
| `/` | DashboardView.vue | ✅ 完整可用 | 有真实热点数据接入，浏览器验收完成 |
| `/subscriptions` | PlaceholderView.vue | ⚠️ 占位页面 | **无真实实现** |
| `/hotspots` | HotspotsView.vue | ✅ 完整可用 | 完整 CRUD + 筛选 + 排序 + 详情抽屉 |
| `/reports` | ReportsView.vue | ✅ 完整可用 | 完整列表 + 筛选 + 详情抽屉，浏览器验收完成 |
| `/sources` | PlaceholderView.vue | ⚠️ 占位页面 | **无真实实现** |
| `/settings` | SettingsView.vue | ✅ 完整可用 | 飞书 + 邮件配置，浏览器验收完成 |

### 2.2 API Client 盘点

| API 模块 | 文件 | 状态 |
|----------|------|------|
| Hotspots | `frontend/src/api/hotspots.ts` | ✅ 完整，AbortController 支持 |
| Reports | `frontend/src/api/reports.ts` | ✅ 完整，AbortController 支持 |
| Settings | `frontend/src/api/settings.ts` | ✅ 完整 |
| Health | `frontend/src/api/health.ts` | ✅ 完整 |
| **Subscriptions** | - | ❌ **缺失** |
| **Notifications** | - | ❌ **缺失** |
| **Search Strategies** | - | ❌ **缺失** |
| **Scan Runs** | - | ❌ **缺失** |

### 2.3 Pinia Stores 盘点

| Store | 文件 | 状态 |
|-------|------|------|
| Health | `frontend/src/stores/health.ts` | ✅ 完整 |
| Hotspots | `frontend/src/stores/hotspots.ts` | ✅ 完整 |
| Reports | `frontend/src/stores/reports.ts` | ✅ 完整 |
| Settings | `frontend/src/stores/settings.ts` | ✅ 完整 |
| **Subscriptions** | - | ❌ **缺失** |

### 2.4 前端组件盘点

| 组件 | 文件 | 状态 |
|------|------|------|
| HotspotCard | `components/HotspotCard.vue` | ✅ 完整 |
| HotspotDetailDrawer | `components/HotspotDetailDrawer.vue` | ✅ 完整 |
| ReportCard | `components/ReportCard.vue` | ✅ 完整 |
| ReportDetailDrawer | `components/ReportDetailDrawer.vue` | ✅ 完整 |
| ScoreBars | `components/ScoreBars.vue` | ✅ 完整 |

---

## 三、后端能力盘点

### 3.1 API 端点矩阵

| 路由文件 | 端点数量 | 有前端消费 | 无前端消费 | 备注 |
|----------|----------|------------|------------|------|
| `health.py` | 2 | ✅ | - | 健康检查 + 就绪检查 |
| `hotspots.py` | 5 | ✅ | - | 列表 + 详情 + 订阅热点 |
| `reports.py` | 6 | ✅ | - | CRUD + 触发生成 |
| `settings.py` | 4 | ✅ | - | 通知配置读写 |
| `subscriptions.py` | 7 | ❌ | ✅ | **无前端** |
| `scan.py` | 3 | ❌ | ✅ | **无前端** |
| `notifications.py` | 2 | ❌ | ✅ | **无前端** |
| `scheduler.py` | 3 | ❌ | ✅ | 内部调度器管理 |
| `search_strategies.py` | 7 | ❌ | ✅ | **无前端** |

### 3.2 服务层盘点

| 服务 | 文件 | 状态 | 备注 |
|------|------|------|------|
| SubscriptionService | `services/subscription.py` | ✅ | 订阅 CRUD |
| ScanOrchestrator | `services/scan_orchestrator.py` | ✅ | 扫描编排 |
| ScanExecutor | `services/scan_executor.py` | ✅ | 实际抓取执行 |
| HotspotScorer | `services/hotspot_scorer.py` | ✅ | 五维评分 |
| EventMerger | `services/event_merger.py` | ✅ | 事件合并 |
| HotspotQuery | `services/hotspot_query.py` | ✅ | 热点查询 |
| ReportService | `services/report_service.py` | ✅ | 报告生成 |
| NotificationService | `services/notification_service.py` | ✅ | 通知发送 |
| FeishuNotifier | `services/feishu_notifier.py` | ✅ | 飞书通知 |
| EmailNotifier | `services/email_notifier.py` | ✅ | 邮件通知 |
| SchedulerService | `services/scheduler_service.py` | ✅ | 定时调度 |
| NotificationConfigProvider | `services/notification_config_provider.py` | ✅ | 通知配置运行时注入 |

### 3.3 数据源适配器

| 适配器 | 文件 | 状态 |
|--------|------|------|
| TwitterAPI.io | `sources/twitter_api_io.py` | ✅ 完整 |
| Hacker News | `sources/hacker_news.py` | ✅ 完整 |
| RSS/Atom | `sources/rss.py` | ✅ 完整 |
| Base Adapter | `sources/base.py` | ✅ 完整 |
| Registry | `sources/registry.py` | ✅ 完整 |

### 3.4 数据库模型（15 个）

| 模型 | 状态 | 备注 |
|------|------|------|
| Subscription | ✅ | 核心模型 |
| DataSource | ✅ | 数据源配置 |
| RawContent | ✅ | 原始内容 |
| HotspotEvent | ✅ | 热点事件 |
| HotspotSource | ✅ | 热点-来源关联 |
| SubscriptionMatch | ✅ | 订阅-热点匹配 |
| ScanRun | ✅ | 扫描运行记录 |
| SearchStrategy | ✅ | 搜索策略 |
| SourceCursor | ✅ | 数据源游标 |
| NotificationRule | ✅ | 通知规则 |
| Report | ✅ | 报告 |
| SystemSetting | ✅ | 系统设置（密钥存储） |
| ApiUsageLog | ✅ | API 使用日志 |
| API 使用日志 | ✅ | - |

---

## 四、核心业务链路验证

### 4.1 完整链路状态

```
创建订阅 → AI 主题理解 → 搜索策略生成 → 定时扫描 → 数据抓取
    ↓
原始内容(RawContent) → 去重 → 事件合并 → 五维评分
    ↓
热点事件(HotspotEvent) → 匹配订阅 → 热点展示
    ↓
报告生成(Report) → 通知发送(飞书/邮件) → 定时调度
```

| 链路段 | 入口 | 出口 | DB 记录 | 测试覆盖 | 浏览器验收 |
|--------|------|------|---------|----------|------------|
| 创建订阅 | API `/api/subscriptions` | Subscription | ✅ | ✅ 679 tests | ❌ 前端缺失 |
| AI 主题理解 | 自动触发 | SearchStrategy | ✅ | ✅ | - |
| 搜索策略生成 | API + AI | SearchStrategy | ✅ | ✅ | - |
| 定时扫描 | APScheduler | ScanRun | ✅ | ✅ | - |
| 数据抓取 | ScanOrchestrator | RawContent | ✅ | ✅ | - |
| 事件合并 | EventMerger | HotspotEvent | ✅ | ✅ | - |
| 五维评分 | HotspotScorer | priority_score | ✅ | ✅ | - |
| 热点展示 | API `/api/hotspots` | HotspotList | ✅ | ✅ | ✅ |
| 报告生成 | API + 定时 | Report | ✅ | ✅ | ✅ |
| 飞书通知 | FeishuNotifier | NotificationDelivery | ✅ | ✅ | - |
| 邮件通知 | EmailNotifier | NotificationDelivery | ✅ | ✅ | - |
| 日报调度 | APScheduler | Report + Notification | ✅ | ✅ | ✅ |

### 4.2 链路完整性结论

**完整闭环**：热点发现 → 评分 → 展示 → 报告 → 通知，代码层面全部实现。

**缺失环节**：
- Subscriptions 前端页面（创建/管理订阅）
- Sources 前端页面（数据源配置）
- Notifications 历史前端查看
- 手动触发扫描前端入口

---

## 五、交付能力检查

### 5.1 文档完整性

| 文档 | 状态 | 备注 |
|------|------|------|
| `.env.example` | ✅ | 包含所有必需配置项 |
| `README.md` | ✅ | 本地启动说明 |
| `CLAUDE.md` | ✅ | 项目说明 |
| `docs/mvp-decision-lock.md` | ✅ | 决策锁定 |
| `docs/mvp-product-requirements.md` | ✅ | PRD |
| **生产构建说明** | ❌ | 缺失 |
| **部署方案文档** | ❌ | 缺失 |
| **数据库备份恢复** | ❌ | 缺失 |
| **日志排查指南** | ❌ | 缺失 |

### 5.2 配置完整性

| 配置项 | 状态 | 备注 |
|--------|------|------|
| 数据库 URL | ✅ | SQLite + WAL |
| Alembic Migration | ✅ | 27 个 migration |
| CORS | ✅ | FRONTEND_ORIGIN 可配置 |
| OpenRouter | ✅ | 模型角色配置 |
| 数据源 API Keys | ✅ | 环境变量 |
| 飞书 Webhook | ✅ | 环境变量 + 数据库 |
| 邮件 SMTP | ✅ | 环境变量 + 数据库 |
| Scheduler | ✅ | APScheduler 3.11.x |

---

## 六、安全与稳定性审计

### 6.1 安全问题分级

| 级别 | 问题 | 描述 | 影响 |
|------|------|------|------|
| **P0** | 无 API 鉴权 | 所有端点无需认证即可访问 | 任何人可管理订阅、修改设置 |
| **P0** | Settings 无访问控制 | 可任意修改飞书/邮件密钥 | 密钥泄露风险 |
| **P1** | 前端生产 CORS | 仅允许 localhost:3000 | 需配置真实前端域名 |
| **P2** | 日志可能泄露密钥 | 需检查日志脱敏 | 密钥可能出现在错误日志 |
| **P2** | 数据库无备份策略 | SQLite 文件需手动备份 | 数据丢失风险 |

### 6.2 稳定性问题

| 级别 | 问题 | 描述 |
|------|------|------|
| **P1** | 单实例限制未强制 | 多个 worker 会导致调度器重复执行 |
| **P1** | 抓取无全局速率限制 | 多订阅并发扫描可能触发数据源限流 |
| **P2** | 通知失败无死信队列 | 失败通知仅重试 N 次后丢弃 |
| **P2** | 数据库无 WAL 备份 | SQLite WAL 模式需定期 checkpoint |

### 6.3 API Key 安全

| 项目 | 状态 | 备注 |
|------|------|------|
| 环境变量存储 | ✅ | `.env` 不提交 |
| 数据库加密存储 | ✅ | SystemSetting 加密 |
| 日志脱敏 | ⚠️ | 需验证 |
| 前端回显 | ✅ | `***MASKED***` 格式 |

---

## 七、剩余任务路线

### 7.1 P0 阻断问题（必须先解决）

| 任务 ID | 任务名称 | 描述 | 建议模型 | 优先级原因 |
|---------|----------|------|----------|------------|
| **T027** | **前端订阅管理页面** | 实现 Subscriptions CRUD 完整前端体验 | MiniMax-M2.7 | MVP 核心功能缺失 |
| **T028** | **前端手动扫描触发** | 在订阅详情页添加手动扫描按钮 | MiniMax-M2.7 | 提升用户体验 |
| **T029** | **前端数据源管理** | 实现 Sources 页面查看数据源状态 | MiniMax-M2.7 | 运维需求 |

### 7.2 P1 上线前必须解决

| 任务 ID | 任务名称 | 描述 | 建议模型 |
|---------|----------|------|----------|
| **T030** | **API 鉴权机制** | 实现基础 API 密钥或 Token 认证 | MiniMax-M2.7 |
| **T031** | **生产 CORS 配置** | 支持配置化前端域名 | MiniMax-M2.7 |
| **T032** | **生产构建文档** | 补充前后端生产构建说明 | MiniMax-M2.7 |
| **T033** | **部署方案文档** | 补充部署步骤和注意事项 | MiniMax-M2.7 |
| **T034** | **数据库备份恢复** | 补充备份脚本和恢复流程 | MiniMax-M2.7 |

### 7.3 P2 上线后可迭代

| 任务 ID | 任务名称 | 描述 | 建议模型 |
|---------|----------|------|----------|
| **T035** | **前端通知历史** | 实现 Notifications 列表查看 | MiniMax-M2.7 |
| **T036** | **日志排查指南** | 补充常见错误排查文档 | MiniMax-M2.7 |
| **T037** | **搜索策略前端** | 实现搜索策略查看和管理 | MiniMax-M2.7 |
| **T038** | **数据源健康监控** | 在 Sources 页面显示数据源状态 | MiniMax-M2.7 |

### 7.4 清理任务

| 任务 ID | 任务名称 | 描述 | 类型 |
|---------|----------|------|------|
| **T039** | **清理临时脚本** | 删除 `backend/scripts/` 目录 | 清理 |
| **T040** | **更新 .gitignore** | 添加 `uv.lock` 忽略规则 | 清理 |

---

## 八、任务估算汇总

| 分类 | 数量 | 估算 |
|------|------|------|
| P0 阻断 | 3 | 3 个任务 |
| P1 上线前 | 4 | 4 个任务 |
| P2 可迭代 | 4 | 4 个任务 |
| 清理任务 | 2 | 2 个任务 |
| **总计** | **13** | **13 个任务** |

---

## 九、最终状态报告

```
TASK=T026_DELIVERY_GAP_AUDIT
IMPLEMENTATION_STATUS=代码层面核心链路完整，前端订阅管理缺失
BASELINE_COMMIT=ac9e898
CURRENT_PRODUCT_COMPLETION=后端 95%，前端 60%（占位页面未实现）
LOCAL_MVP_READINESS=50%（核心链路可跑通，但订阅管理缺失）
PRODUCTION_READINESS=20%（无鉴权、无生产文档）
COMPLETED_MODULES=Health, Hotspots, Reports, Settings, Scheduler, DataSources, All Services
PARTIAL_MODULES=Subscriptions (后端完整，前端缺失), Notifications (后端完整，前端缺失)
MISSING_MODULES=Subscriptions 前端, Sources 前端, API 鉴权, 生产部署文档
UNACCEPTED_PAGES=/subscriptions, /sources
DEAD_OR_UNUSED_CONFIGURATION=backend/scripts/ 临时脚本, backend/uv.lock 锁文件
P0_GAPS=前端订阅管理页面缺失, 无 API 鉴权机制
P1_GAPS=生产 CORS 配置, 生产构建/部署文档, 数据库备份恢复
P2_GAPS=通知历史前端, 日志排查指南, 搜索策略前端, 数据源健康监控
SECURITY_FINDINGS=无 API 鉴权(P0), Settings 无访问控制(P0), 日志可能泄露密钥(P2)
DEPLOYMENT_FINDINGS=单实例限制未强制, 缺少生产部署文档
DOCUMENTATION_FINDINGS=缺少生产构建说明, 缺少部署方案, 缺少数据库备份恢复文档
SCRIPTS_DIRECTORY_DECISION=删除 backend/scripts/（临时验收脚本）
UV_LOCK_DECISION=加入 .gitignore（使用 pip 管理依赖，uv.lock 不应提交）
REMAINING_TASK_COUNT_ESTIMATE=13
NEXT_TASK=T027
ROADMAP_CREATED=docs/delivery-gap-audit.md
FILES_CREATED=docs/delivery-gap-audit.md
FILES_MODIFIED=
ALEMBIC_CURRENT=fed59b3d6108
ALEMBIC_HEADS=fed59b3d6108 (head)
GIT_DIFF_CHECK=通过（无空白符错误）
COMMIT_STATUS=待创建提交
LAST_COMMIT=ac9e898 fix(settings): remove ineffective report scheduling controls
PUSH_STATUS=not_executed
TRACKED_WORKTREE_STATUS=干净
UNTRACKED_FILES=backend/scripts/, backend/uv.lock
OVERALL_WORKTREE_STATUS=2 个未追踪文件待处理
CHECK_RESULT=PASSED（核心链路完整，缺口明确，路线清晰）
```

---

## 十、审计结论

### 10.1 当前状态总结

**已完成**：
- ✅ 后端核心服务全部实现（订阅、扫描、评分、合并、通知、报告、调度）
- ✅ Hotspots 和 Reports 前后端完整，浏览器验收通过
- ✅ Settings 前后端完整，浏览器验收通过
- ✅ 679 个后端测试全部通过
- ✅ Alembic 27 个 migration 全部完成

**缺失**：
- ❌ Subscriptions 前端页面（占位页面，无真实实现）
- ❌ Sources 前端页面（占位页面，无真实实现）
- ❌ API 鉴权机制（任何人可访问所有 API）
- ❌ 生产部署文档

### 10.2 下一步行动

1. **立即清理**：删除 `backend/scripts/`，更新 `.gitignore`
2. **T027**：实现前端订阅管理页面（最高优先级 P0）
3. **T030**：实现 API 鉴权机制（P1 上线前必须）
4. **T032-T034**：补充生产部署文档（P1 上线前必须）

### 10.3 本地 MVP 最低完成标准

要达到"本地可演示 MVP"：
1. Subscriptions 前端完整（创建/编辑/启用/禁用订阅）
2. 手动扫描触发入口
3. 至少一个数据源正常工作
4. 热点列表可正常展示

---

*审计完成时间：2026-06-12*
*审计人：AI Delivery Audit Agent (T026)*