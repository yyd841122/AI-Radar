# AI Hot Radar — MVP 决策锁定文档

> **版本**: v1.0
> **日期**: 2026-06-06
> **状态**: 已锁定
> **用途**: 供后续开发任务优先阅读的关键决策摘要

---

## 1. 项目定位

用户自定义主题、扫描频率、数据来源、筛选条件、排序方式和通知渠道的智能热点订阅平台。系统负责发现、去重、合并、评分和推送。

## 2. v0.1 用户范围

- **单人用户**，本地或 VPS 部署
- 无注册、无支付、无多租户

## 3. 最终技术栈

| 层级 | 技术 | 版本 |
|------|------|------|
| Backend | FastAPI | >= 0.115 |
| ORM | SQLAlchemy | >= 2.0 |
| Database | SQLite + WAL | >= 3.40 |
| Migration | Alembic | >= 1.13 |
| Scheduler | **APScheduler 3.11.x** | AsyncIOScheduler |
| Frontend | Vue 3 + Vite + Naive UI | Vue >= 3.4, Vite >= 5, Naive UI >= 2.38 |
| AI | OpenRouter | 逻辑角色配置，不写死模型 ID |
| Config | pydantic-settings | >= 2.0 |

## 4. APScheduler 版本决定

- **锁定**: APScheduler 3.11.x AsyncIOScheduler
- **约束**: 调度器单实例运行，不允许 FastAPI 多 worker 分别启动调度器
- **APScheduler 4.x**: 仅作为后续版本评估项，v0.1 不依赖 4.x 预发布 API

## 5. v0.1 必接数据源

| 数据源 | 职责 |
|--------|------|
| **TwitterAPI.io** | 热点发现 — 发现最新社交信号和讨论增长 |
| **HN Algolia** | 热点发现 — 发现技术社区讨论 |
| **官方 RSS / Atom** | 事实确认 — 提供高可信原始来源，用于事实验证和可信度加权 |

## 6. v0.1 可选数据源

| 数据源 | 说明 |
|--------|------|
| **GitHub Release** | 适合技术类订阅补充，开发进度允许时接入，不得阻塞 v0.1 最小闭环 |

## 7. OpenRouter 模型配置原则

**不写死具体模型 ID**。通过逻辑角色配置：

| 角色标识 | 环境变量 | 用途 | 初始推荐值 |
|---------|---------|------|-----------|
| `AI_FAST_MODEL` | `AI_FAST_MODEL` | 分类、初筛、简单摘要 | `google/gemini-2.0-flash-001` |
| `AI_ANALYSIS_MODEL` | `AI_ANALYSIS_MODEL` | 深度分析、总结、报告 | `google/gemini-3.5-flash` |
| `AI_FALLBACK_MODELS` | `AI_FALLBACK_MODELS` | 备选模型列表（JSON 数组） | 由用户配置 |

**必须实现**：
- 模型可用性检查（启动时校验）
- 模型配置校验
- Fallback 模型列表 + 降级策略
- 结构化输出兼容性检查
- 实际使用模型记录
- Token 和成本记录

## 8. 通知渠道顺序

| 优先级 | 渠道 | 说明 |
|--------|------|------|
| **第一** | Feishu Bot Webhook | v0.1 必须先真实跑通 |
| **第二** | Email | 保留统一接口，Feishu 完成后实现 |

## 9. RawContent 与 HotspotEvent 的区别

- **RawContent**: 从数据源采集的原始推文、文章、帖子
- **HotspotEvent**: 多条相关 RawContent 合并形成的热点事件

五条推文 + 一篇官方公告讨论同一次产品更新 → 一个 HotspotEvent，不是六条独立热点。

## 10. 五维评分

| 评分 | 范围 | 说明 |
|------|------|------|
| `relevance_score` | 0-100 | 与用户订阅主题的相关程度 |
| `confidence_score` | 0-100 | 证据和来源的可信程度 |
| `heat_score` | 0-100 | 传播与讨论热度 |
| `freshness_score` | 0-100 | 内容新鲜程度 |
| `priority_score` | 0-100 | 最终排序优先级（加权计算） |

**禁止**混成一个无法解释的总分。

## 11. 扫描频率与通知频率分离

- `scan_frequency`: 系统多久采集一次数据（30min / 1h / 3h / 6h / 1d）
- `delivery_schedule`: 系统多久向用户发送一次通知（immediate / scheduled / hybrid）

这是两个独立概念，不允许混为一体。

## 12. 原始语言保留原则

- 保留原始内容的语言、标题、链接和来源
- AI 摘要语言由用户决定（original / zh / en / title_original_summary_custom）
- 不强制中文报告
- 不翻译原始标题

## 13. v0.1 必做范围（21 项）

1. 订阅 CRUD
2. 扫描频率设置
3. 通知配置
4. AI 主题理解
5. TwitterAPI.io 接入（热点发现）
6. HN Algolia 接入（热点发现）
7. 官方 RSS/Atom 接入（事实确认）
8. 原始内容标准化
9. 基础去重
10. 基础事件合并
11. 五维评分体系
12. 热点列表
13. 筛选和排序
14. 手动立即扫描
15. 定时自动扫描（APScheduler 3.11.x）
16. Feishu Bot 通知（第一优先）
17. Email 通知（第二优先）
18. 报告与通知历史
19. API 失败记录
20. 基础重试 + 模型 fallback
21. 模型配置管理

## 14. 明确推迟的范围

以下功能 **不得** 在 v0.1 中实现：

- 用户注册、多租户
- 订阅支付、套餐额度
- 手机 App、浏览器插件
- 复杂 ML 聚类
- 大规模分布式爬虫
- 绕过平台限制
- 飞书文档自动写入
- Telegram、Discord
- Agent Skill
- Redis、消息队列
- 微服务架构
- 大量中文内容平台抓取
- 任意分钟级自由调度

## 15. 开发严格限制

- 前后端分离开发，部署时前端编译为静态文件由 FastAPI 托管
- API Key 不写入 Git，不记录日志，Web 不完整回显
- 不绕过登录、验证码、反爬、访问控制
- AI 输出只作辅助判断，不作为事实依据
- 不允许为凑数量生成垃圾内容
- 空报告正常输出"未发现高价值热点"
- 所有时间以 UTC 存储
- 单进程运行，不启动多个 FastAPI 实例

---

> 本文档与 `docs/mvp-product-requirements.md` 保持一致。如两者冲突，以本文档的锁定决策为准。
