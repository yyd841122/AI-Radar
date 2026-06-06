# AI Hot Radar — MVP 产品需求文档 (PRD)

> **文档版本**: v0.1
> **创建日期**: 2026-06-06
> **文档状态**: 初稿
> **适用阶段**: MVP (v0.1)

---

## 目录

1. [产品定位](#1-产品定位)
2. [目标用户与使用场景](#2-目标用户与使用场景)
3. [核心概念](#3-核心概念)
4. [用户流程设计](#4-用户流程设计)
5. [数据源评估与能力矩阵](#5-数据源评估与能力矩阵)
6. [AI 主题理解与搜索策略](#6-ai-主题理解与搜索策略)
7. [原始内容处理](#7-原始内容处理)
8. [热点事件生成与合并](#8-热点事件生成与合并)
9. [AI 审核与评分体系](#9-ai-审核与评分体系)
10. [筛选与排序](#10-筛选与排序)
11. [扫描与通知分离机制](#11-扫描与通知分离机制)
12. [页面与交互规划](#12-页面与交互规划)
13. [数据模型设计](#13-数据模型设计)
14. [技术架构](#14-技术架构)
15. [成本控制设计](#15-成本控制设计)
16. [可靠性与异常处理](#16-可靠性与异常处理)
17. [隐私与安全边界](#17-隐私与安全边界)
18. [MVP 范围定义](#18-mvp-范围定义)
19. [验收标准](#19-验收标准)
20. [开发阶段拆分](#20-开发阶段拆分)
21. [关键决策记录](#21-关键决策记录)
22. [附录：术语表](#22-附录术语表)

---

## 1. 产品定位

### 1.1 一句话定义

AI Hot Radar 是一个由**用户自定义主题、扫描频率、数据来源、筛选条件、排序方式和通知渠道**的智能热点订阅平台。

### 1.2 系统职责

系统负责以下完整链路：

1. 根据用户主题自动生成搜索策略
2. 从多个信息源采集候选内容
3. 判断候选内容是否与用户主题相关
4. 识别同一事件的重复报道和重复推文
5. 将多条原始内容合并成一个热点事件
6. 根据证据判断可信程度
7. 计算热度、新鲜度和相关度
8. 根据用户要求筛选和排序
9. 最终通过 Web、Email 或 Feishu Bot 展示和发送

### 1.3 产品核心不是

- **不是翻译工具**：保留原始内容的语言、标题、链接和来源
- **不是强制中文日报**：AI 摘要语言由用户决定
- **不是关键词固定的新闻工具**：用户可输入任意监控主题
- **不是 AI 新闻生成器**：所有内容必须来自真实数据源，不允许 AI 编造内容

### 1.4 摘要语言支持

AI 摘要语言由用户配置，支持以下选项：

| 选项 | 说明 |
|------|------|
| `original` | 保持原始语言，不翻译 |
| `zh` | 中文摘要 |
| `en` | English 摘要 |
| `title_original_summary_custom` | 原文标题 + 指定语言摘要 |

### 1.5 主题灵活性

用户可以输入任意监控主题，例如：

- 科技
- 艺术
- 运动
- 艺术与运动（系统识别多主题并建议拆分）
- Claude Code
- 某款游戏
- 某家公司
- 某位人物
- 某项技术

系统根据用户输入的主题**自动生成**适合搜索的查询策略，而不是只搜索用户输入的原始文字。

例如：用户输入"科技"，系统可以扩展为人工智能、芯片、机器人、消费电子、太空科技、网络安全等相关子主题。

---

## 2. 目标用户与使用场景

### 2.1 MVP 目标用户

- **单人用户**：本地或 VPS 部署
- 技术背景的个人开发者或研究者
- 需要跟踪特定领域热点的信息工作者

### 2.2 典型使用场景

| 场景 | 描述 |
|------|------|
| 技术跟踪 | 订阅"Rust 语言"主题，每日获取相关讨论和版本更新 |
| 竞品监控 | 订阅某家公司或产品名称，获取官方公告和社区讨论 |
| 领域发现 | 订阅"人工智能"宽泛领域，发现新兴热点和趋势 |
| 人物跟踪 | 订阅某位关键人物的动态和被讨论情况 |
| 跨领域综合 | 订阅"艺术与科技"，系统自动理解并搜索相关交叉内容 |

---

## 3. 核心概念

### 3.1 关键实体关系

```
Subscription (订阅)
    │
    ├── SearchStrategy (搜索策略) ─── 由 AI 生成
    │
    ├── ScanRun (扫描执行记录)
    │       │
    │       └── RawContent (原始内容) ─── 来自数据源
    │               │
    │               └── HotspotEvent (热点事件) ─── 合并后
    │                       │
    │                       └── SubscriptionMatch (匹配记录)
    │                               │
    │                               └── NotificationDelivery (通知记录)
    │
    └── NotificationRule (通知规则)
```

### 3.2 监控模式

| 模式 | 标识 | 说明 |
|------|------|------|
| 精确监控 | `exact_monitoring` | 精确关键词或对象监控，适合跟踪特定产品、人物、技术 |
| 领域发现 | `domain_discovery` | 宽泛领域热点发现，适合探索性监控 |

### 3.3 热点状态

| 状态 | 标识 | 说明 |
|------|------|------|
| 已确认 | `confirmed` | 存在官方来源或多独立来源确认 |
| 大概率真实 | `likely_true` | 多来源一致，但缺乏官方确认 |
| 待验证 | `needs_verification` | 信息来源单一或存在矛盾 |
| 可疑 | `suspicious` | 存在明显矛盾或不可靠信号 |

---

## 4. 用户流程设计

### 4.1 创建订阅

用户需要填写以下字段：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `name` | string | 是 | 订阅名称，用户自定义 |
| `topic` | string | 是 | 监控主题，自由文本 |
| `topic_description` | string | 否 | 主题补充说明，帮助 AI 理解 |
| `monitor_mode` | enum | 是 | `exact_monitoring` 或 `domain_discovery` |
| `data_sources` | string[] | 是 | 选择数据来源列表 |
| `scan_frequency` | enum | 是 | 扫描频率档位 |
| `delivery_schedule` | string | 是 | 通知时间规则 |
| `notification_channels` | string[] | 是 | 通知渠道列表 |
| `content_language` | string | 否 | 内容语言过滤（`any` / `en` / `zh`） |
| `summary_language` | enum | 是 | AI 摘要语言 |
| `min_relevance_score` | float | 否 | 最低相关度阈值（0-100，默认 50） |
| `min_confidence_score` | float | 否 | 最低可信度阈值（0-100，默认 30） |
| `exclude_keywords` | string[] | 否 | 排除关键词列表 |

**创建流程**：

1. 用户填写订阅表单
2. 系统调用 OpenRouter 对主题进行 AI 理解
3. 系统生成结构化 `SearchStrategy`（JSON 格式）
4. 向用户展示 AI 扩展结果，用户可：
   - 确认并保存
   - 手动修改后保存
   - 要求 AI 重新生成
5. 订阅创建成功，状态为 `active`

### 4.2 AI 主题理解

系统通过 OpenRouter 调用大模型，将用户输入转换为结构化搜索策略。详见 [第 6 节](#6-ai-主题理解与搜索策略)。

### 4.3 数据采集

系统按照扫描频率自动或手动触发采集，详见 [第 5 节](#5-数据源评估与能力矩阵) 和 [第 7 节](#7-原始内容处理)。

### 4.4 内容处理与评分

采集内容经过标准化、去重、合并、评分后形成热点事件，详见 [第 7-9 节](#7-原始内容处理)。

### 4.5 通知与报告

系统根据通知规则向用户推送热点报告，详见 [第 11 节](#11-扫描与通知分离机制)。

---

## 5. 数据源评估与能力矩阵

### 5.1 评估方法说明

- **已确认事实**：来自官方文档或已验证的公开信息
- **当前假设**：基于经验推断，尚未实测验证
- **待确认**：需要进一步调研或实测确认

### 5.2 数据源能力矩阵

| 数据源 | 类型 | 地区/语言 | 官方 API | API Key | 收费情况 | 关键词搜索 | 时间过滤 | 热度指标 | 增量能力 | 稳定性 | 合规风险 | MVP 优先级 | 推荐状态 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Twitter/X (TwitterAPI.io) | 社交媒体 | 全球/多语言 | 是（第三方合规 API） | 是 | 按量付费 $0.15/1K 推文 | 是（Advanced Search） | 是（Unix 时间戳） | 是（viewCount, likeCount, retweetCount） | 是（cursor 分页） | 声称 99.99%（待独立验证） | 低 | v0.1 必接 | `mvp_required` |
| Hacker News (Algolia) | 技术社区 | 全球/英文为主 | 是（Algolia Search API） | 否 | 免费 | 是（全文搜索） | 是（numericFilters） | 是（points, num_comments） | 是（时间过滤+分页） | 高（Algolia 基础设施） | 无 | v0.1 必接 | `mvp_required` |
| GitHub Release | 代码仓库 | 全球/英文为主 | 是（GitHub REST API） | 是（Token 推荐） | 免费（有速率限制） | 是（Search API） | 是（时间范围） | 是（stars, forks） | 是（If-Modified-Since） | 高 | 低 | v0.1 可选 | `mvp_optional` |
| RSS/Atom (官方 Blog) | 博客/新闻 | 全球/多语言 | N/A（标准协议） | 否 | 免费 | 需客户端过滤 | 需客户端过滤 | 否 | 是（ETag/If-Modified-Since） | 取决于源站 | 无 | v0.1 必接 | `mvp_required` |
| Reddit | 社交论坛 | 全球/多语言 | 是（OAuth2） | 是 | 免费（有速率限制） | 是 | 是（时间戳） | 是（score, num_comments） | 是 | 中 | 低 | 第二阶段 | `phase_2` |
| Google Search | 搜索引擎 | 全球/多语言 | 是（Custom Search JSON API） | 是 | 免费 100 次/天，超出收费 | 是 | 是（dateRestrict） | 否 | 否 | 高 | 低 | 第二阶段 | `phase_2` |
| Bing Search | 搜索引擎 | 全球/多语言 | 是（Bing Search API） | 是 | 免费 1000 次/月 | 是 | 是（freshness） | 否 | 否 | 高 | 低 | 第二阶段 | `phase_2` |
| DuckDuckGo | 搜索引擎 | 全球/多语言 | 无官方 API | 否 | 免费 | 是（非官方库） | 有限 | 否 | 否 | 中 | 中（非官方接口） | 暂缓 | `deferred` |
| YouTube | 视频平台 | 全球/多语言 | 是（YouTube Data API v3） | 是 | 免费（有配额） | 是 | 是 | 是（viewCount 等） | 是 | 高 | 低 | 第二阶段 | `phase_2` |
| Product Hunt | 产品发布 | 全球/英文为主 | 是（GraphQL API） | 是（OAuth2 Token） | 免费 | 是 | 有限 | 是（votes, comments） | 有限 | 中 | 低 | 第二阶段 | `phase_2` |
| Hugging Face | AI 模型库 | 全球/英文为主 | 是（REST API） | 是（Token） | 免费 | 是 | 有限 | 是（likes, downloads） | 有限 | 高 | 低 | 第二阶段 | `phase_2` |
| arXiv | 学术论文 | 全球/英文为主 | 是（Atom API） | 否 | 免费 | 是 | 是（时间范围） | 是（引用数，需额外获取） | 是 | 高 | 无 | 第二阶段 | `phase_2` |
| Steam | 游戏平台 | 全球/多语言 | 是（Steam Store API / Web API） | 是（Key） | 免费 | 有限 | 有限 | 是（players, reviews） | 有限 | 中 | 低 | 第二阶段 | `phase_2` |
| 微博 | 社交媒体 | 中国/中文 | 有开放 API（需企业认证） | 是 | 审批制 | 是 | 是 | 是（转发、评论、点赞） | 是 | 中 | 中（认证门槛高） | 暂缓 | `deferred` |
| Bilibili | 视频平台 | 中国/中文 | 无完整官方 API | 否 | 免费 | 非官方接口 | 有限 | 是（播放、弹幕、点赞） | 有限 | 低 | 高（无官方 API） | 暂缓 | `deferred` |
| 搜狗 | 搜索引擎 | 中国/中文 | 无公开 API | N/A | N/A | N/A | N/A | N/A | N/A | 低 | 高（无公开 API） | 不推荐 | `unsupported` |

### 5.3 v0.1 数据源推荐

#### v0.1 必接数据源

| 数据源 | 接入方式 | 职责 | 理由 |
|--------|---------|------|------|
| **Twitter/X (TwitterAPI.io)** | Advanced Search API | 热点发现 | 数据量大、支持精确搜索和时间过滤、发现最新社交信号和讨论增长 |
| **Hacker News (Algolia)** | Algolia Search API | 热点发现 | 完全免费、无需 API Key、发现技术社区讨论 |
| **官方 RSS / Atom** | HTTP + feedparser | 事实确认 | 提供高可信原始来源，用于事实验证和可信度加权 |

**数据源职责说明**：
- **Twitter** 和 **Hacker News** 主要用于**热点发现**：发现最新社交信号、讨论增长趋势、社区热议话题
- **官方 RSS / Atom** 主要用于**事实确认**：提供官方博客、Newsroom、Changelog 等高可信原始来源，为热点事件提供可信度加权和事实验证依据

#### v0.1 可选数据源

| 数据源 | 接入方式 | 说明 |
|--------|---------|------|
| **GitHub Release** | REST API + Atom Feed | 适合技术类订阅的补充来源，Token 增加速率限制；如果开发进度允许再接入，不得阻塞 v0.1 最小闭环 |

#### 第二阶段数据源

Reddit、Google Search、YouTube、Product Hunt、arXiv、Hugging Face、Steam

#### 暂缓或高风险数据源

DuckDuckGo（无官方 API）、微博（企业认证门槛）、Bilibili（无官方 API）、搜狗（无公开 API）

### 5.4 数据源接入原则

只允许使用以下合规方式：

- 官方 API
- 合规第三方 API（如 TwitterAPI.io）
- RSS / Atom 公开订阅
- 公开页面的正常 HTTP 获取
- 用户合法提供的 API Key

**禁止使用的方式**：

- 绕过登录或验证码
- 使用不明来源 Cookie
- 调用未授权私有接口
- 高频抓取搜索结果页
- 绕过 robots.txt、反爬或访问控制

---

## 6. AI 主题理解与搜索策略

### 6.1 目标

将用户输入的自由文本主题转换为结构化、可执行的搜索策略，覆盖多语言和多角度。

### 6.2 输入

```json
{
  "topic": "科技",
  "topic_description": "主要关注人工智能和芯片领域的最新动态",
  "monitor_mode": "domain_discovery",
  "content_language": "any"
}
```

### 6.3 AI 生成结构化输出（JSON Schema）

系统要求 OpenRouter 模型返回严格 JSON，使用 `response_format` 的 `json_schema` 模式。输出结构：

```json
{
  "original_topic": "科技",
  "normalized_topic": "Technology - AI & Semiconductors",
  "topic_language": "zh",
  "sub_topics": [
    {
      "name": "人工智能",
      "name_en": "Artificial Intelligence",
      "keywords_zh": ["AI", "大模型", "机器学习", "深度学习", "LLM"],
      "keywords_en": ["AI", "LLM", "machine learning", "deep learning", "GPT", "transformer"]
    },
    {
      "name": "芯片",
      "name_en": "Semiconductors",
      "keywords_zh": ["芯片", "GPU", "NVIDIA", "半导体", "制程"],
      "keywords_en": ["chip", "GPU", "NVIDIA", "semiconductor", "fabrication process", "TSMC"]
    }
  ],
  "synonyms": {
    "科技": ["technology", "tech", "技术"],
    "人工智能": ["AI", "artificial intelligence", "智能"]
  },
  "search_queries": {
    "en_broad": ["AI breakthrough", "new GPU release", "semiconductor industry news"],
    "en_exact": ["NVIDIA H100", "OpenAI GPT", "TSMC 3nm"],
    "zh_broad": ["人工智能 最新进展", "芯片 产业动态"],
    "zh_exact": ["英伟达 新品发布", "大模型 训练"]
  },
  "exclude_terms": ["招聘", "course", "tutorial", "广告"],
  "ambiguities": [
    {
      "term": "科技",
      "note": "过于宽泛，建议关注特定子领域",
      "suggestion": "可考虑拆分为'人工智能'和'芯片'两个独立订阅"
    }
  ],
  "suggested_sources": ["twitter", "hackernews", "github", "rss"],
  "split_suggestion": {
    "should_split": true,
    "reason": "该主题涵盖多个独立领域，拆分后搜索精确度更高",
    "suggested_splits": ["人工智能", "芯片"]
  }
}
```

### 6.4 处理流程

1. 用户提交主题
2. 系统调用 OpenRouter（使用 `AI_FAST_MODEL` 角色），要求返回上述 JSON
3. 系统验证返回的 JSON 结构完整性
4. 如果返回非结构化数据或 JSON 解析失败，重试一次（最多 2 次）
5. 向用户展示搜索策略结果
6. 用户可：确认 / 手动编辑 / 要求重新生成
7. 保存到 `SearchStrategy` 表

### 6.5 搜索策略与数据源适配

系统将 `SearchStrategy` 中的搜索词翻译为各数据源的查询语法：

| 数据源 | 查询构造方式 |
|--------|-------------|
| TwitterAPI.io | 组合 `keywords_en` + `keywords_zh` 为 Advanced Search query，附加 `since_time` / `until_time` |
| HN Algolia | 使用 `keywords_en` 构造 `query` 参数，配合 `tags=story` 和 `numericFilters=created_at_i>xxx` |
| GitHub | 使用 `keywords_en` 构造 Search API query |
| RSS | 拉取全量后客户端用关键词过滤 |

---

## 7. 原始内容处理

### 7.1 字段标准化

每个数据源返回的内容统一映射为 `RawContent` 标准字段：

| 标准字段 | 类型 | 说明 |
|---------|------|------|
| `source_id` | string | 数据源标识（`twitter`, `hackernews`, `github`, `rss`） |
| `external_id` | string | 来源平台原始 ID |
| `url` | string | 原始链接 |
| `title` | string | 标题 |
| `body` | text | 正文/摘要 |
| `author` | string | 作者 |
| `published_at` | datetime | 发布时间（UTC） |
| `collected_at` | datetime | 采集时间（UTC） |
| `language` | string | 内容语言（ISO 639-1） |
| `raw_metadata` | JSON | 原始元数据（各平台特有字段） |
| `engagement_metrics` | JSON | 互动数据（likes, shares, comments 等） |
| `content_hash` | string | 内容指纹（SHA-256） |

### 7.2 去重规则

按优先级执行：

| 步骤 | 方法 | 说明 |
|------|------|------|
| 1 | URL 去重 | 相同 URL（去除 tracking 参数后）视为同一内容 |
| 2 | `external_id` 去重 | 同一数据源的相同 `external_id` 跳过 |
| 3 | 内容指纹去重 | `content_hash`（对 title + body 归一化后 SHA-256）相同视为重复 |
| 4 | 标题近似去重 | 标题 Jaccard 相似度 > 0.85 且同一数据源视为重复（保留热度更高的） |
| 5 | 转发识别 | 推文的 `retweeted_status` / `quoted_status_id` 标记为转发，引用原内容 |

### 7.3 内容过滤

| 过滤类型 | 规则 |
|---------|------|
| 时间窗口 | 仅保留 `published_at` 在当前扫描时间窗口内的内容 |
| 关键词排除 | 包含 `exclude_keywords` 中任一关键词的内容排除 |
| 垃圾内容 | 内容长度 < 20 字符、全是链接、重复字符等标记为 `spam` |
| 营销内容 | 包含典型营销模式（"buy now", "discount", "限时优惠"）降低权重 |

### 7.4 语言识别

- 使用 `langdetect` 或 `lingua-py` 库自动识别内容语言
- 存入 `language` 字段
- 如果用户设置了 `content_language` 过滤，非目标语言内容降权或排除

---

## 8. 热点事件生成与合并

### 8.1 核心概念

必须区分两个层级：

| 实体 | 说明 |
|------|------|
| `RawContent` | 原始推文、文章、Release、HN 帖子 |
| `HotspotEvent` | 由多条相关原始内容**合并**形成的热点事件 |

例如：五条推文和一篇官方公告都在讨论同一次产品更新，最终应形成**一个**热点事件，而不是六条独立热点。

### 8.2 v0.1 合并方法：基于规则的多阶段合并

v0.1 不使用复杂机器学习聚类，采用以下规则链：

#### 第一阶段：精确匹配

| 规则 | 条件 | 动作 |
|------|------|------|
| URL 匹配 | 多条内容指向相同 URL（去除 query 参数后） | 合并为同一事件 |
| 官方来源关联 | 某条内容被其他内容引用或转发 | 合并为同一事件 |
| `external_id` 关联 | 推文的 `quoted_status_id` / `in_reply_to` 指向已有内容 | 合并为同一事件 |

#### 第二阶段：标题相似度匹配

| 规则 | 条件 | 动作 |
|------|------|------|
| 高相似度 | 标题 Jaccard 相似度 > 0.75 且包含相同核心实体 | 合并为同一事件 |
| URL 域名相同 | 来自同一域名且标题相关 | 合并为同一事件 |

#### 第三阶段：关键词 + 实体匹配

| 规则 | 条件 | 动作 |
|------|------|------|
| 共同实体 | 标题和正文中提取的命名实体重叠率 > 60% | 合并为同一事件 |
| 关键词重叠 | 关键词集合重叠率 > 50% | 合并为同一事件 |

#### 合并冲突处理

- 当一条内容可以匹配多个事件时，选择相似度最高的
- 如果相似度差异 < 5%，保留为独立内容，等待后续更多证据
- 合并后的事件保留所有原始内容作为 `HotspotSource`

### 8.3 事件属性

合并后的事件自动生成：

| 属性 | 生成规则 |
|------|---------|
| `title` | 取最早的高可信来源标题，或 AI 生成 |
| `summary` | AI 基于所有原始内容生成 |
| `first_seen_at` | 所有来源中最早的 `published_at` |
| `last_seen_at` | 所有来源中最晚的 `published_at` |
| `source_count` | 关联的原始内容数量 |
| `official_source_count` | 官方来源数量 |
| `max_engagement` | 所有来源中最大的互动指标 |

---

## 9. AI 审核与评分体系

### 9.1 设计原则

- **禁止**把大模型的单次回答直接当作真假结论
- AI 输出只能作为辅助判断的一个信号
- 最终判断综合来源类型、官方来源、原始链接、多源一致性等

### 9.2 独立评分维度

| 评分 | 字段 | 范围 | 说明 |
|------|------|------|------|
| 相关性 | `relevance_score` | 0-100 | 与用户订阅主题的相关程度 |
| 可信度 | `confidence_score` | 0-100 | 证据和来源的可信程度 |
| 热度 | `heat_score` | 0-100 | 传播与讨论热度 |
| 新鲜度 | `freshness_score` | 0-100 | 内容新鲜程度 |
| 优先级 | `priority_score` | 0-100 | 最终排序优先级（综合计算） |

**禁止**将真实性、热度和相关性混成一个无法解释的总分。

### 9.3 评分规则（v0.1）

#### relevance_score（相关性）

| 因素 | 权重 | 计算方式 |
|------|------|---------|
| 关键词匹配度 | 40% | 内容中出现搜索策略关键词的比例 |
| AI 相关性判断 | 40% | OpenRouter 模型评分 0-100 |
| 主题实体匹配 | 20% | 内容中的命名实体与主题实体重叠率 |

#### confidence_score（可信度）

| 因素 | 权重 | 计算方式 |
|------|------|---------|
| 来源类型 | 25% | 官方来源 +40、权威媒体 +30、个人账号 +10 |
| 是否有官方来源 | 20% | 至少一个官方来源 +30 |
| 多源独立确认 | 20% | 2 个独立来源 +20，3+ 个 +30 |
| 是否有原始链接 | 15% | 有原始链接 +20 |
| 多源一致性 | 10% | 核心事实一致 +20，矛盾 -20 |
| AI 分析结果 | 10% | AI 判断可信 +15 |

#### heat_score（热度）

| 因素 | 权重 | 计算方式 |
|------|------|---------|
| 互动指标 | 40% | 基于各平台 likes/shares/comments 归一化计算 |
| 来源数量 | 30% | 1 个来源 +10，2-3 个 +20，4+ 个 +30 |
| 讨论增长速度 | 20% | 互动指标在时间窗口内的增长斜率 |
| AI 热度判断 | 10% | AI 评估讨论热度 |

#### freshness_score（新鲜度）

| 因素 | 权重 | 计算方式 |
|------|------|---------|
| 发布时间 | 70% | 距当前时间的衰减函数：< 1h = 100, < 6h = 80, < 24h = 60, < 72h = 40, > 72h = 20 |
| 是否为首次报道 | 30% | 事件首次发现时间越近分数越高 |

#### priority_score（最终排序优先级）

```
priority_score = relevance_score * 0.30
               + confidence_score * 0.25
               + heat_score * 0.25
               + freshness_score * 0.20
```

**权重说明**：以上权重为 v0.1 默认值，后续可通过配置调整。

### 9.4 状态映射

| 条件 | 状态 |
|------|------|
| `confidence_score` >= 80 且有官方来源 | `confirmed` |
| `confidence_score` >= 60 且有 2+ 独立来源 | `likely_true` |
| `confidence_score` >= 40 | `needs_verification` |
| `confidence_score` < 40 或存在矛盾信号 | `suspicious` |

### 9.5 AI 审核流程

1. **初步筛选**：规则过滤 + 关键词匹配（不调用 AI）
2. **候选内容**：通过初步筛选的内容进入 AI 审核
3. **批量分析**：将同一事件的所有原始内容打包发送给 OpenRouter
4. **AI 任务**：
   - 相关性分析
   - 核心事实提取
   - 来源一致性比较
   - 可疑信号识别
   - 摘要生成（按用户指定的语言）
   - 标签生成
   - "为什么值得关注"说明
5. **结果整合**：AI 输出作为评分的一个因子，不替代规则评分

### 9.6 模型分层

**设计原则**：不得把具体模型 ID 永久写死在业务架构中。通过逻辑角色配置，具体模型 ID 由环境变量或系统设置提供。

#### 逻辑角色

| 角色标识 | 环境变量 | 用途 | 初始推荐值（可随时替换） |
|---------|---------|------|----------------------|
| `AI_FAST_MODEL` | `AI_FAST_MODEL` | 分类、语言识别、初步相关性、简单摘要 | `google/gemini-2.0-flash-001` |
| `AI_ANALYSIS_MODEL` | `AI_ANALYSIS_MODEL` | 多源对比、证据分析、热点总结、报告生成 | `google/gemini-3.5-flash` |

| 任务 | 使用角色 | 说明 |
|------|---------|------|
| 分类、语言识别 | `AI_FAST_MODEL` | 便宜模型，快速处理 |
| 初步相关性判断 | `AI_FAST_MODEL` | 同上 |
| 简单摘要 | `AI_FAST_MODEL` | 同上 |
| 多来源对比分析 | `AI_ANALYSIS_MODEL` | 较强模型，深度分析 |
| 真假证据分析 | `AI_ANALYSIS_MODEL` | 同上 |
| 最终热点总结 | `AI_ANALYSIS_MODEL` | 同上 |
| 报告生成 | `AI_ANALYSIS_MODEL` | 同上 |

#### Fallback 与降级策略

| 配置 | 环境变量 | 说明 |
|------|---------|------|
| `AI_FALLBACK_MODELS` | `AI_FALLBACK_MODELS` | JSON 数组格式的备选模型列表，主模型失败时按顺序尝试 |

**降级流程**：
1. 尝试 `AI_FAST_MODEL` 或 `AI_ANALYSIS_MODEL`
2. 如果主模型调用失败（超时、429、502、503），依次尝试 `AI_FALLBACK_MODELS` 列表中的模型
3. 如果所有模型均失败，跳过 AI 审核，仅使用规则评分

#### 模型管理要求

| 要求 | 说明 |
|------|------|
| 模型可用性检查 | 启动时验证配置的模型 ID 是否有效（通过 OpenRouter models API 检查） |
| 模型配置校验 | 校验模型 ID 格式、必填字段完整性 |
| 结构化输出兼容性 | 启动时检查模型是否支持 `json_schema` 结构化输出，不支持则记录警告并切换到 prompt-based JSON |
| 实际使用模型记录 | 每次 AI 调用记录实际使用的模型 ID 到 `SearchStrategy.model_used` 或 `ScanRun.api_calls_log` |
| Token 和成本记录 | 每次 AI 调用记录 prompt_tokens、completion_tokens、预估成本 |
| 配置变更热加载 | 通过 Settings 页面修改模型配置后，无需重启即可生效 |

---

## 10. 筛选与排序

### 10.1 筛选维度

MVP Web 页面支持以下筛选条件：

| 筛选项 | 类型 | 说明 |
|--------|------|------|
| 订阅主题 | select | 按 subscription 筛选 |
| 数据来源 | multi-select | 按数据源类型筛选 |
| 内容语言 | select | 按原始内容语言筛选 |
| 发布时间 | date range | 时间范围选择 |
| 可信度状态 | multi-select | confirmed / likely_true / needs_verification / suspicious |
| 最低相关度 | slider | 0-100 |
| 最低热度 | slider | 0-100 |
| 是否官方来源 | toggle | 仅显示包含官方来源的事件 |
| 是否已通知 | toggle | 已通知 / 未通知 |
| 是否已读 | toggle | 已读 / 未读 |

### 10.2 排序方式

| 排序 | 计算方式 |
|------|---------|
| 综合推荐 | 按 `priority_score` 降序 |
| 最新发布 | 按 `last_seen_at` 降序 |
| 热度最高 | 按 `heat_score` 降序 |
| 可信度最高 | 按 `confidence_score` 降序 |
| 相关性最高 | 按 `relevance_score` 降序 |
| 快速上升 | 按 `heat_score` 增长速度降序 |
| 官方消息优先 | 有官方来源的排在前面，同组内按 `priority_score` 降序 |

---

## 11. 扫描与通知分离机制

### 11.1 核心原则

**`scan_frequency`（扫描频率）和 `delivery_schedule`（通知时间）是两个独立概念。**

| 概念 | 说明 |
|------|------|
| `scan_frequency` | 系统多久采集一次数据 |
| `delivery_schedule` | 系统多久向用户发送一次通知 |

### 11.2 扫描频率档位

MVP 提供固定档位：

| 档位 | 标识 | 间隔 |
|------|------|------|
| 每 30 分钟 | `30min` | 1800 秒 |
| 每 1 小时 | `1h` | 3600 秒 |
| 每 3 小时 | `3h` | 10800 秒 |
| 每 6 小时 | `6h` | 21600 秒 |
| 每天一次 | `1d` | 86400 秒 |

### 11.3 通知模式

| 模式 | 标识 | 说明 |
|------|------|------|
| 即时通知 | `immediate` | 每次扫描后，高优先级热点立即通知 |
| 定时汇总 | `scheduled` | 在指定时间发送汇总报告 |
| 混合模式 | `hybrid` | 高优先级即时通知 + 普通热点进入定时汇总 |

### 11.4 通知频率配置

用户可以指定通知时间，例如：

- 每天 20:00 汇总发送
- 每天 08:00 和 20:00 各发送一次
- 高优先级即时通知，普通热点每天 20:00 汇总

### 11.5 通知渠道

**v0.1 通知渠道优先级（已锁定）**：

| 优先级 | 渠道 | 标识 | v0.1 状态 | 说明 |
|--------|------|------|----------|------|
| **第一** | Feishu Bot | `feishu_bot` | v0.1 必须先真实跑通 | 配置简单（Webhook URL）、支持富文本卡片、即时送达 |
| **第二** | Email | `email` | v0.1 实现统一接口，Feishu 完成后实现 | 保留统一通知接口，通用性强 |

#### Feishu Bot 说明

- 飞书自定义机器人 Webhook 是向**飞书群**发送消息
- 不等于给个人账号发送私聊
- 不等于写入飞书文档
- 飞书文档自动写入**不属于** v0.1 范围
- 支持消息类型：纯文本 (`text`)、富文本 (`post`)、消息卡片 (`interactive`)
- 推荐使用富文本或消息卡片发送结构化热点报告

### 11.6 防重复通知机制

- 每个热点事件对每个订阅只发送一次通知
- 通过 `NotificationDelivery` 表记录已发送的热点-订阅对
- 发送前检查：如果该热点已发送给该订阅的用户，跳过
- 状态标记：`pending` → `sent` / `failed`

---

## 12. 页面与交互规划

### 12.1 信息架构

```
/ (Dashboard)
/subscriptions (订阅管理)
  /subscriptions/new (创建订阅)
  /subscriptions/:id (编辑订阅 / 查看搜索策略)
/hotspots (热点列表)
  /hotspots/:id (热点详情)
/reports (报告与通知历史)
/settings (系统设置)
```

### 12.2 Dashboard

**路径**: `/`

展示内容：

| 区域 | 内容 |
|------|------|
| 统计卡片 | 最近 24h 热点数、今日扫描次数、高可信热点数、待验证事件数 |
| 热点列表 | 最新热点（最近 10 条） |
| 下次扫描 | 显示最近一个订阅的下一次扫描时间 |
| 最近通知 | 最近 5 条通知状态 |

### 12.3 Subscriptions

**路径**: `/subscriptions`

支持操作：

| 操作 | 说明 |
|------|------|
| 创建订阅 | 填写表单 → AI 生成策略 → 确认保存 |
| 编辑订阅 | 修改配置字段 |
| 启用/停用 | 切换 `status` 字段 |
| 删除订阅 | 软删除 |
| 查看搜索策略 | 展示 AI 生成的结构化策略 |
| 重新生成策略 | 手动触发 AI 重新生成搜索策略 |
| 立即扫描 | 手动触发一次扫描 |

### 12.4 Hotspots

**路径**: `/hotspots`

每个热点卡片/列表项至少展示：

| 字段 | 说明 |
|------|------|
| 事件标题 | 合并后的标题 |
| 原始标题 | 最早来源的原始标题 |
| 原始语言 | 内容语言标识 |
| AI 摘要 | 用户指定语言的摘要 |
| 数据来源 | 图标 + 来源名称 |
| 来源数量 | 多少条原始内容合并 |
| 发布时间 | `first_seen_at` |
| 首次发现时间 | 系统首次采集时间 |
| 相关度 | `relevance_score` |
| 可信度 | `confidence_score` + 状态标签 |
| 热度 | `heat_score` |
| 新鲜度 | `freshness_score` |
| 当前状态 | confirmed / likely_true / needs_verification / suspicious |
| 原文链接 | 可点击跳转 |
| 是否已通知 | 已通知 / 未通知标记 |

### 12.5 Hotspot Detail

**路径**: `/hotspots/:id`

展示内容：

| 区域 | 内容 |
|------|------|
| 核心事实 | AI 提取的关键事实列表 |
| AI 分析 | 综合分析文本 |
| 为什么值得关注 | AI 生成的说明 |
| 可信度证据 | 支持可信的证据列表 |
| 可疑因素 | 存在的风险信号 |
| 关联原始内容 | 所有 RawContent 列表（标题 + 来源 + 链接） |
| 来源时间线 | 按时间排列的来源发布时间轴 |
| 各项评分 | relevance / confidence / heat / freshness / priority |
| 原始链接 | 所有来源的直接链接 |

### 12.6 Reports / Notifications

**路径**: `/reports`

展示内容：

| 字段 | 说明 |
|------|------|
| 报告时间 | 生成时间 |
| 通知渠道 | email / feishu_bot |
| 发送时间 | 实际发送时间 |
| 发送状态 | success / failed / pending / retrying |
| 失败原因 | 错误信息 |
| 重试次数 | 已重试次数 |
| 包含热点 | 报告中的热点列表 |

### 12.7 Settings

**路径**: `/settings`

配置项：

| 配置 | 说明 | 安全要求 |
|------|------|---------|
| OpenRouter API Key | 用于 AI 分析 | 不回显完整密钥，显示 `sk-***xxxx` |
| TwitterAPI.io API Key | 用于 Twitter 数据采集 | 不回显完整密钥 |
| Email SMTP 配置 | SMTP 服务器、端口、用户名、密码 | 密码不回显 |
| Feishu Bot Webhook URL | 飞书机器人地址 | 校验 URL 格式 |
| 飞书签名密钥 | 可选，用于 HMAC 签名校验 | 不回显 |
| 默认时区 | 用户所在时区 | — |
| 默认摘要语言 | 新建订阅时的默认值 | — |
| 测试连接 | 测试 API Key 和通知渠道 | — |

---

## 13. 数据模型设计

### 13.1 实体总览

```
Subscription ──< SearchStrategy
Subscription ──< ScanRun ──< RawContent
Subscription ──< NotificationRule
Subscription ──< SubscriptionMatch

RawContent ──< HotspotSource >── HotspotEvent

HotspotEvent ──< SubscriptionMatch ──< NotificationDelivery

NotificationRule ──< NotificationDelivery

HotspotEvent ──< Report >── NotificationDelivery

SystemSetting
DataSource
```

### 13.2 Subscription（订阅）

**用途**：用户创建的监控订阅

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `name` | VARCHAR(200) | 订阅名称 |
| `topic` | TEXT | 监控主题 |
| `topic_description` | TEXT | 主题补充说明 |
| `monitor_mode` | VARCHAR(30) | `exact_monitoring` / `domain_discovery` |
| `data_sources` | JSON | 数据来源列表 `["twitter", "hackernews"]` |
| `scan_frequency` | VARCHAR(10) | `30min` / `1h` / `3h` / `6h` / `1d` |
| `delivery_mode` | VARCHAR(20) | `immediate` / `scheduled` / `hybrid` |
| `delivery_schedule` | JSON | 通知时间规则 `{"times": ["08:00", "20:00"], "timezone": "Asia/Shanghai"}` |
| `notification_channels` | JSON | `["email", "feishu_bot"]` |
| `content_language` | VARCHAR(10) | `any` / `en` / `zh` |
| `summary_language` | VARCHAR(30) | `original` / `zh` / `en` / `title_original_summary_custom` |
| `min_relevance_score` | FLOAT | 最低相关度（默认 50） |
| `min_confidence_score` | FLOAT | 最低可信度（默认 30） |
| `exclude_keywords` | JSON | 排除关键词列表 |
| `status` | VARCHAR(20) | `active` / `paused` / `deleted` |
| `last_scan_at` | DATETIME | 上次扫描时间 |
| `next_scan_at` | DATETIME | 下次计划扫描时间 |
| `created_at` | DATETIME | 创建时间 |
| `updated_at` | DATETIME | 更新时间 |

### 13.3 SearchStrategy（搜索策略）

**用途**：AI 生成的结构化搜索策略

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `subscription_id` | INTEGER FK | 关联订阅 |
| `strategy_json` | JSON | 完整的策略 JSON（见第 6.3 节） |
| `is_user_modified` | BOOLEAN | 用户是否手动修改过 |
| `model_used` | VARCHAR(100) | 生成时使用的模型标识 |
| `generated_at` | DATETIME | 生成时间 |
| `created_at` | DATETIME | 创建时间 |

**关系**：每个 Subscription 可以有多个 SearchStrategy（保留历史版本），当前生效的是最新一条。

### 13.4 DataSource（数据源）

**用途**：数据源配置和状态

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `name` | VARCHAR(50) | 数据源标识 `twitter`, `hackernews` |
| `display_name` | VARCHAR(100) | 显示名称 |
| `source_type` | VARCHAR(30) | `social` / `forum` / `blog` / `code` / `search` |
| `is_active` | BOOLEAN | 是否启用 |
| `api_key_required` | BOOLEAN | 是否需要 API Key |
| `config` | JSON | 数据源特有配置 |
| `last_error` | TEXT | 最近一次错误信息 |
| `last_success_at` | DATETIME | 最近一次成功采集时间 |

### 13.5 ScanRun（扫描执行记录）

**用途**：记录每次扫描的执行状态

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `subscription_id` | INTEGER FK | 关联订阅 |
| `status` | VARCHAR(20) | `running` / `completed` / `failed` / `partial` |
| `trigger_type` | VARCHAR(20) | `scheduled` / `manual` |
| `started_at` | DATETIME | 开始时间 |
| `completed_at` | DATETIME | 完成时间 |
| `time_window_start` | DATETIME | 扫描时间窗口起始 |
| `time_window_end` | DATETIME | 扫描时间窗口结束 |
| `raw_content_count` | INTEGER | 采集到的原始内容数 |
| `hotspot_count` | INTEGER | 生成的热点数 |
| `error_summary` | TEXT | 错误摘要 |
| `api_calls_log` | JSON | API 调用记录（次数、耗时、状态） |

**关系**：每个 ScanRun 产生多个 RawContent。

### 13.6 RawContent（原始内容）

**用途**：从数据源采集的原始内容

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `scan_run_id` | INTEGER FK | 关联扫描记录 |
| `source_id` | VARCHAR(50) | 数据源标识 |
| `external_id` | VARCHAR(200) | 来源平台原始 ID |
| `url` | TEXT | 原始链接 |
| `title` | TEXT | 标题 |
| `body` | TEXT | 正文/摘要 |
| `author` | VARCHAR(200) | 作者 |
| `published_at` | DATETIME | 发布时间（UTC） |
| `collected_at` | DATETIME | 采集时间（UTC） |
| `language` | VARCHAR(10) | 内容语言 |
| `content_hash` | VARCHAR(64) | 内容指纹 SHA-256 |
| `raw_metadata` | JSON | 原始元数据 |
| `engagement_metrics` | JSON | 互动数据 |
| `is_retweet` | BOOLEAN | 是否为转发 |
| `is_quotation` | BOOLEAN | 是否为引用 |
| `parent_external_id` | VARCHAR(200) | 转发/引用的原始内容 ID |
| `is_official` | BOOLEAN | 是否为官方来源 |
| `duplicate_of_id` | INTEGER FK | 重复内容指向的原始记录 |
| `status` | VARCHAR(20) | `new` / `processed` / `duplicate` / `spam` |
| `created_at` | DATETIME | 入库时间 |

**索引**：
- `UNIQUE(source_id, external_id)` — 防止同一数据源同一内容重复入库
- `INDEX(content_hash)` — 快速去重
- `INDEX(published_at)` — 时间窗口查询

### 13.7 HotspotEvent（热点事件）

**用途**：合并后的热点事件

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `title` | TEXT | 事件标题 |
| `summary` | TEXT | AI 摘要 |
| `summary_language` | VARCHAR(10) | 摘要语言 |
| `core_facts` | JSON | AI 提取的核心事实列表 |
| `ai_analysis` | TEXT | AI 分析文本 |
| `why_noteworthy` | TEXT | 为什么值得关注 |
| `credibility_evidence` | JSON | 可信度证据 |
| `suspicious_signals` | JSON | 可疑因素 |
| `tags` | JSON | AI 生成的标签 |
| `first_seen_at` | DATETIME | 最早来源发布时间 |
| `last_seen_at` | DATETIME | 最新来源发布时间 |
| `source_count` | INTEGER | 来源数量 |
| `official_source_count` | INTEGER | 官方来源数量 |
| `max_engagement` | JSON | 最大互动指标 |
| `relevance_score` | FLOAT | 相关性评分 |
| `confidence_score` | FLOAT | 可信度评分 |
| `heat_score` | FLOAT | 热度评分 |
| `freshness_score` | FLOAT | 新鲜度评分 |
| `priority_score` | FLOAT | 最终优先级 |
| `status` | VARCHAR(30) | `confirmed` / `likely_true` / `needs_verification` / `suspicious` |
| `merge_method` | VARCHAR(30) | 合并使用的方法 |
| `created_at` | DATETIME | 创建时间 |
| `updated_at` | DATETIME | 更新时间 |

### 13.8 HotspotSource（热点-原始内容关联）

**用途**：多对多关联，记录事件包含哪些原始内容

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `hotspot_event_id` | INTEGER FK | 关联热点事件 |
| `raw_content_id` | INTEGER FK | 关联原始内容 |
| `merge_reason` | VARCHAR(50) | 合并原因（`url_match` / `title_similarity` / `entity_overlap`） |
| `similarity_score` | FLOAT | 相似度分数 |
| `created_at` | DATETIME | 关联时间 |

### 13.9 SubscriptionMatch（订阅-热点匹配）

**用途**：记录哪个热点匹配了哪个订阅

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `subscription_id` | INTEGER FK | 关联订阅 |
| `hotspot_event_id` | INTEGER FK | 关联热点事件 |
| `relevance_score` | FLOAT | 针对该订阅的相关性评分 |
| `is_notified` | BOOLEAN | 是否已通知 |
| `is_read` | BOOLEAN | 是否已读 |
| `matched_at` | DATETIME | 匹配时间 |

**关系**：一个热点可以匹配多个订阅（多对多）。

### 13.10 NotificationRule（通知规则）

**用途**：订阅的通知配置

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `subscription_id` | INTEGER FK | 关联订阅 |
| `channel` | VARCHAR(20) | `email` / `feishu_bot` |
| `delivery_mode` | VARCHAR(20) | `immediate` / `scheduled` / `hybrid` |
| `schedule_config` | JSON | 时间配置 |
| `min_priority_for_immediate` | FLOAT | 混合模式下即时通知的最低优先级 |
| `is_active` | BOOLEAN | 是否启用 |
| `created_at` | DATETIME | 创建时间 |

### 13.11 NotificationDelivery（通知发送记录）

**用途**：记录每次通知的发送状态

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `notification_rule_id` | INTEGER FK | 关联通知规则 |
| `subscription_match_id` | INTEGER FK | 关联订阅匹配 |
| `channel` | VARCHAR(20) | 发送渠道 |
| `status` | VARCHAR(20) | `pending` / `sent` / `failed` / `retrying` |
| `content_preview` | TEXT | 发送内容预览 |
| `sent_at` | DATETIME | 发送时间 |
| `error_message` | TEXT | 失败原因 |
| `retry_count` | INTEGER | 重试次数 |
| `max_retries` | INTEGER | 最大重试次数（默认 3） |
| `created_at` | DATETIME | 创建时间 |

### 13.12 Report（报告）

**用途**：汇总报告记录

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `subscription_id` | INTEGER FK | 关联订阅 |
| `title` | VARCHAR(300) | 报告标题 |
| `time_window_start` | DATETIME | 报告覆盖时间窗口起始 |
| `time_window_end` | DATETIME | 报告覆盖时间窗口结束 |
| `hotspot_count` | INTEGER | 包含热点数 |
| `content` | TEXT | 报告内容（Markdown） |
| `generated_at` | DATETIME | 生成时间 |

### 13.13 SystemSetting（系统设置）

**用途**：存储 API Key 等系统级配置

**MVP 必须**：是

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `key` | VARCHAR(100) UNIQUE | 设置键名 |
| `value` | TEXT | 加密存储的值 |
| `value_type` | VARCHAR(20) | `string` / `json` / `encrypted` |
| `description` | TEXT | 说明 |
| `updated_at` | DATETIME | 更新时间 |

**安全要求**：
- API Key 类型的值必须加密存储（AES-256）
- 加密密钥从环境变量读取，不写入数据库或代码

### 13.14 关键设计决策

| 问题 | 解决方案 |
|------|---------|
| 一个热点匹配多个订阅 | `SubscriptionMatch` 多对多表 |
| 同一原始内容不重复入库 | `UNIQUE(source_id, external_id)` 约束 |
| 同一事件包含多个来源 | `HotspotSource` 多对多表 |
| 扫描失败可重试 | `ScanRun` 状态机 + 新建重试记录 |
| 已通知内容不重复发送 | `NotificationDelivery` + `is_notified` 双重保障 |
| 数据源抓取一次复用 | `RawContent` 与 `Subscription` 通过 `ScanRun` 关联，相同时间窗口的不同订阅可共享原始数据 |
| 多用户预留 | 所有主要实体预留 `user_id` 字段位置（v0.1 填默认值 1），后续迁移无需改表结构 |

---

## 14. 技术架构

### 14.1 推荐技术栈

| 层级 | 技术 | 版本要求 | 推荐理由 |
|------|------|---------|---------|
| **Backend** | FastAPI | >= 0.115 | Python 异步 Web 框架，自动 API 文档，类型安全 |
| **ORM** | SQLAlchemy | >= 2.0 | 行业标准 ORM，Alembic 迁移成熟，PostgreSQL 迁移无缝 |
| **Database** | SQLite + WAL | >= 3.40 | 零配置，单用户足够，WAL 模式读写并发 |
| **Migration** | Alembic | >= 1.13 | SQLAlchemy 官方迁移工具，batch mode 支持 SQLite |
| **Scheduler** | APScheduler | 3.11.x | AsyncIOScheduler，单实例运行，与 FastAPI 同进程 |
| **Frontend** | Vue 3 + Vite | Vue >= 3.4, Vite >= 5 | 学习曲线低、bundle 小、Naive UI 表格组件强 |
| **UI Library** | Naive UI | >= 2.38 | 全 TS 编写、Tree-shakeable、DataTable 强大 |
| **AI** | OpenRouter | - | OpenAI 兼容 API、支持 JSON Schema 输出、多模型选择 |
| **Twitter/X** | TwitterAPI.io | - | 合规第三方 API、按量付费、Advanced Search |
| **HN** | Algolia Search API | - | 免费、无需 Key、全文搜索 |
| **Email** | SMTP (aiosmtplib) | - | 标准 SMTP 发送 |
| **Feishu** | Webhook (httpx) | - | POST JSON 到 Webhook URL |
| **Config** | pydantic-settings | >= 2.0 | 类型安全的 .env 管理 |

### 14.2 为什么选择 Vue 3 而非 React

| 维度 | Vue 3 | React |
|------|-------|-------|
| 学习曲线 | 更低，模板语法直观 | Hooks 规则、闭包陷阱多 |
| Bundle 大小 | ~13KB gzip | ~42KB gzip |
| 单人开发效率 | 更高（`<script setup>` 简洁） | 需要更多样板代码 |
| Dashboard 组件 | Naive UI 表格/筛选/卡片成熟 | shadcn/ui / Ant Design 也强 |
| 构建速度 | 相同（都用 Vite） | 相同 |

**结论**：单人 MVP 开发，Vue 3 上手更快、代码更简洁、Bundle 更小。React 生态更大但对本项目无显著优势。

### 14.3 前后端分离

**推荐方案**：前后端分离，开发阶段独立运行，通过 Vite proxy 解决跨域。

| 层 | 运行方式 | 端口 |
|----|---------|------|
| FastAPI Backend | `uvicorn` | 8000 |
| Vue 3 Frontend | `vite dev` | 3000 |

**部署方式**：
- 开发阶段：Vite dev server + Vite proxy → FastAPI
- 生产部署：`vite build` 输出静态文件 → FastAPI 的 `StaticFiles` 中间件托管
- 最终只需运行一个 FastAPI 进程

### 14.4 项目目录结构

```
ai-radar/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                 # FastAPI 实例 + lifespan
│   │   ├── config.py               # pydantic-settings 配置
│   │   ├── dependencies.py         # 公共依赖注入
│   │   ├── api/                    # 路由层
│   │   │   ├── v1/
│   │   │   │   ├── subscriptions.py
│   │   │   │   ├── hotspots.py
│   │   │   │   ├── reports.py
│   │   │   │   ├── settings.py
│   │   │   │   └── scan.py
│   │   │   └── router.py
│   │   ├── schemas/                # Pydantic 请求/响应模型
│   │   │   ├── subscription.py
│   │   │   ├── hotspot.py
│   │   │   ├── report.py
│   │   │   └── settings.py
│   │   ├── models/                 # SQLAlchemy ORM 模型
│   │   │   ├── base.py
│   │   │   ├── subscription.py
│   │   │   ├── search_strategy.py
│   │   │   ├── data_source.py
│   │   │   ├── scan_run.py
│   │   │   ├── raw_content.py
│   │   │   ├── hotspot_event.py
│   │   │   ├── hotspot_source.py
│   │   │   ├── subscription_match.py
│   │   │   ├── notification.py
│   │   │   ├── report.py
│   │   │   └── system_setting.py
│   │   ├── crud/                   # 数据库 CRUD
│   │   │   ├── base.py
│   │   │   ├── subscription.py
│   │   │   ├── raw_content.py
│   │   │   └── hotspot.py
│   │   ├── services/               # 业务逻辑
│   │   │   ├── topic_analyzer.py   # AI 主题理解
│   │   │   ├── collector.py        # 数据采集调度
│   │   │   ├── content_processor.py # 内容处理/去重
│   │   │   ├── event_merger.py     # 事件合并
│   │   │   ├── scorer.py           # 评分
│   │   │   ├── ai_reviewer.py      # AI 审核
│   │   │   ├── notifier.py         # 通知发送
│   │   │   ├── report_generator.py # 报告生成
│   │   │   └── scan_scheduler.py   # 扫描调度
│   │   ├── sources/                # 数据源适配器
│   │   │   ├── base.py             # DataSourceAdapter 基类
│   │   │   ├── twitter.py          # TwitterAPI.io 适配器
│   │   │   ├── hackernews.py       # HN Algolia 适配器
│   │   │   ├── github.py           # GitHub 适配器
│   │   │   └── rss.py              # RSS 适配器
│   │   └── core/
│   │       ├── database.py         # Engine + Session
│   │       ├── security.py         # 加密/密钥管理
│   │       └── exceptions.py       # 自定义异常
│   ├── alembic/                    # 数据库迁移
│   ├── alembic.ini
│   ├── requirements.txt
│   ├── pyproject.toml
│   ├── .env.example
│   └── README.md
├── frontend/
│   ├── src/
│   │   ├── views/                  # 页面
│   │   ├── components/             # 组件
│   │   ├── composables/            # 组合式函数
│   │   ├── stores/                 # Pinia 状态管理
│   │   ├── api/                    # API 调用
│   │   ├── router/                 # 路由
│   │   ├── types/                  # TypeScript 类型
│   │   └── utils/                  # 工具函数
│   ├── package.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── README.md
├── docs/
│   └── mvp-product-requirements.md # 本文档
├── .gitignore
└── README.md
```

### 14.5 定时任务运行方式

**方案**：APScheduler 3.11.x AsyncIOScheduler，作为 FastAPI 进程的一部分运行。

**关键约束**：
- 调度器只能以**单实例**方式运行
- 不允许 FastAPI 多 worker 分别启动调度器
- APScheduler 4.x 目前仅作为后续评估项，v0.1 不依赖 4.x 的任何预发布 API

```python
# app/main.py (lifespan)
from contextlib import asynccontextmanager
from apscheduler.schedulers.asyncio import AsyncIOScheduler

scheduler = AsyncIOScheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：初始化调度器，加载所有 active 订阅的定时任务
    load_subscription_schedules(scheduler)
    scheduler.start()
    yield
    # 关闭时：停止调度器
    scheduler.shutdown(wait=False)

app = FastAPI(lifespan=lifespan)
```

**为什么不用系统 cron**：
- APScheduler 与 FastAPI 同进程，共享数据库连接和配置
- 支持动态添加/删除/修改调度任务（无需改 crontab）
- `coalesce=True` + `max_instances=1` 防止同一任务并发执行
- `misfire_grace_time` 允许迟到任务补执行

**为什么选择 3.11.x 而非 4.x**：
- 3.11.x 是长期稳定版本，文档和社区实践成熟
- 4.x 是重大重构版本，API 变化大，部分功能尚未稳定
- v0.1 需要稳定可控的调度基础，不应承担预发布版本的风险
- 4.x 作为后续版本评估项，不阻塞 v0.1

### 14.6 SQLite 持久化方案

```python
# app/core/database.py
from sqlalchemy import create_engine, event

engine = create_engine(
    "sqlite:///./data/ai_radar.db",
    connect_args={"check_same_thread": False},
)

@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()
```

- 数据库文件存放在 `backend/data/ai_radar.db`
- 定期备份通过 SQLite backup API 或文件拷贝
- WAL 文件定期 checkpoint 防止无限增长

### 14.7 迁移到 PostgreSQL 的路径

1. **代码层面**：SQLAlchemy 抽象层已隔离 SQL 方言，只需改连接字符串
2. **迁移工具**：Alembic revision 历史保持不变
3. **数据迁移**：使用 `pgloader` 工具或导出/导入
4. **注意事项**：
   - SQLite 的 `AUTOINCREMENT` → PostgreSQL 的 `SERIAL`
   - 松散类型 → 严格类型
   - 日期函数差异
   - Alembic batch mode → 标准 migration

### 14.8 API Key 安全存储

| 措施 | 说明 |
|------|------|
| 环境变量 | API Key 通过 `.env` 文件加载，`.env` 加入 `.gitignore` |
| 加密存储 | 数据库中的 API Key 使用 AES-256 加密，加密密钥从环境变量读取 |
| 不回显 | Web API 返回 API Key 时仅显示 `sk-***xxxx`（前 3 后 4） |
| 日志脱敏 | 日志中不记录完整 API Key |
| `.env.example` | 只包含变量名和示例占位符 |

### 14.9 防重复调度

| 措施 | 说明 |
|------|------|
| APScheduler `coalesce=True` | 积累的触发只执行最近一次 |
| APScheduler `max_instances=1` | 同一任务最多 1 个并发实例 |
| APScheduler `misfire_grace_time` | 允许迟到 60 秒内仍执行 |
| `ScanRun` 状态检查 | 开始扫描前检查是否已有同一订阅的 `running` 状态扫描 |
| 文件锁 | SQLite WAL 模式 + `busy_timeout` 确保单写入者 |
| 单进程 | MVP 仅运行一个 FastAPI 进程，不启动多个实例 |
| 禁止多 worker 调度 | `uvicorn` 不使用 `--workers > 1`，或仅在主 worker 启动调度器 |

### 14.10 OpenRouter 调用成本控制

详见 [第 15 节](#15-成本控制设计)。

---

## 15. 成本控制设计

### 15.1 核心原则

不对所有原始内容直接调用大模型，先做规则过滤和去重，只对候选内容调用 OpenRouter。

### 15.2 分层过滤流水线

```
原始采集（可能数百条）
  │
  ├── 第 1 层：规则过滤（关键词排除 + 时间窗口 + 垃圾过滤）
  │   → 剩余约 30-50%
  │
  ├── 第 2 层：去重（URL + 内容指纹 + 标题近似）
  │   → 剩余约 20-30%
  │
  ├── 第 3 层：AI_FAST_MODEL（相关性初筛 + 语言识别 + 简单摘要）
  │   → 剩余约 10-20%
  │
  └── 第 4 层：AI_ANALYSIS_MODEL（多源对比 + 证据分析 + 最终总结）
      → 每次扫描约 5-15 条进入此层
```

### 15.3 限制参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `max_results_per_source` | 50 | 每个数据源每次扫描最大获取条数 |
| `max_ai_analysis_per_scan` | 30 | 每次扫描最大 AI 分析条数 |
| `max_hotspots_per_report` | 20 | 每份报告最大热点数 |
| `max_retry_count` | 3 | API 失败重试上限 |
| `ai_request_timeout` | 30s | 单次 AI 请求超时 |

### 15.4 搜索结果复用

- 同一时间窗口内，相同搜索词的结果缓存并复用
- 不同订阅如果包含重叠的搜索词，共享采集结果
- `RawContent` 与 `Subscription` 解耦，通过 `SubscriptionMatch` 关联

### 15.5 模型成本估算

基于 OpenRouter 当前价格（2026-06），以下为初始推荐模型的估算（具体模型可通过配置替换）：

| 场景 | 模型角色 | 初始推荐模型 | 预估 tokens/次 | 单次成本 |
|------|---------|-------------|---------------|---------|
| 主题理解 | `AI_FAST_MODEL` | Gemini 2.0 Flash | ~2000 | ~$0.001 |
| 初步相关性 | `AI_FAST_MODEL` | Gemini 2.0 Flash | ~500 | ~$0.0003 |
| 深度分析 | `AI_ANALYSIS_MODEL` | Gemini 3.5 Flash | ~3000 | ~$0.03 |
| 报告生成 | `AI_ANALYSIS_MODEL` | Gemini 3.5 Flash | ~2000 | ~$0.02 |

**每日预估成本**（假设 4 个订阅，每 3 小时扫描一次）：

| 项目 | 每日成本 |
|------|---------|
| TwitterAPI.io 数据采集 | ~$0.10-0.30 |
| OpenRouter AI 分析 | ~$0.30-0.80 |
| **合计** | **~$0.40-1.10/天** |

### 15.6 用量监控

- 每次 API 调用记录到 `ScanRun.api_calls_log`
- OpenRouter 余额查询：`GET https://openrouter.ai/api/v1/key`
- 页面展示每日/每周用量统计
- 超过预算阈值时警告

---

## 16. 可靠性与异常处理

### 16.1 异常场景与处理策略

| 异常场景 | 处理策略 |
|---------|---------|
| 数据源超时 | 单个请求 15s 超时，整体采集 60s 超时；记录失败，不阻塞其他来源 |
| TwitterAPI.io 失败 | 记录错误到 `ScanRun`，状态标为 `partial`，其他来源继续 |
| OpenRouter 失败 | 重试 2 次（间隔 5s、15s）；尝试 `AI_FALLBACK_MODELS` 列表中的备选模型；全部失败则跳过 AI 审核，仅使用规则评分 |
| OpenRouter 返回非 JSON | 解析失败重试 1 次；使用 `json_schema` 模式强制结构化 |
| RSS 格式异常 | `feedparser` 容错解析；解析失败的条目标记并跳过 |
| 重复内容 | 去重规则自动处理（见第 7.2 节） |
| 部分来源失败 | `ScanRun` 状态标为 `partial`，成功来源的结果正常处理 |
| 调度重复执行 | APScheduler `conflict_policy` + `coalesce` + `ScanRun` 状态检查 |
| 通知失败 | 记录到 `NotificationDelivery`，重试最多 3 次（间隔 1min、5min、15min） |
| Email 发送失败 | 记录错误信息，标记为 `failed`，等待下次重试或手动触发 |
| Feishu Webhook 失败 | 同上；检查 Webhook URL 有效性、签名校验 |
| API 限额 | TwitterAPI.io 超限时暂停该来源，下次扫描继续 |
| API Key 无效 | 标记 `DataSource.last_error`，页面提示用户检查配置 |
| 网络中断 | 所有 HTTP 请求使用 `httpx` + retry，整体网络不可用时记录并等待下次调度 |
| 时区和夏令时 | 所有时间以 UTC 存储，展示时按用户时区转换；使用 `pytz` / `zoneinfo` |
| 无合格热点 | 输出空报告，标注"本时间窗口未发现符合条件的高价值热点" |

### 16.2 空报告处理

如果某段时间没有高质量热点：

- **不允许**为了凑数量生成垃圾内容
- **不允许**降低标准自动填充低质量内容
- 报告正常输出，标注：

```
本时间窗口未发现符合条件的高价值热点。

可能原因：
- 该主题近期无重大动态
- 可尝试调整搜索策略或降低筛选阈值
```

---

## 17. 隐私与安全边界

### 17.1 必须遵守

| 规则 | 说明 |
|------|------|
| API Key 不写入 Git | `.env` 和 `*.db` 加入 `.gitignore` |
| API Key 不记录日志 | 日志中只记录 API 调用成功/失败，不记录 Key |
| Web 不完整回显密钥 | 设置页面仅显示 `sk-***xxxx` |
| `.env.example` 安全 | 只包含变量名和占位符，不含真实值 |
| 不绕过平台限制 | 不绕过登录、验证码、反爬、访问控制 |
| 不采集隐私信息 | 不采集用户个人信息，仅采集公开内容 |
| URL 校验 | 用户输入的 Webhook URL 需校验格式，防止 SSRF |
| AI 输出辅助 | AI 分析仅作辅助参考，不作为事实依据 |
| 用户可访问原始来源 | 每个热点必须保留原始链接 |

### 17.2 安全措施

| 措施 | 说明 |
|------|------|
| 数据库加密 | API Key 使用 AES-256 加密存储 |
| CSRF 防护 | FastAPI 内建支持 |
| CORS 配置 | 开发环境仅允许 localhost |
| 输入校验 | Pydantic schema 严格校验所有用户输入 |
| SSRF 防护 | Webhook URL 白名单校验，禁止内网地址 |
| 日志级别 | 生产环境 INFO 级别，不记录敏感数据 |

---

## 18. MVP 范围定义

### 18.1 v0.1 必须实现

| # | 功能 | 说明 |
|---|------|------|
| 1 | 订阅 CRUD | 创建、编辑、启用、停用、删除主题订阅 |
| 2 | 扫描频率设置 | 用户从固定档位选择扫描频率 |
| 3 | 通知配置 | 用户设置通知时间和通知渠道 |
| 4 | AI 主题理解 | OpenRouter 自动扩词和搜索策略生成 |
| 5 | TwitterAPI.io 接入 | 通过 Advanced Search API 采集推文（热点发现） |
| 6 | HN Algolia 接入 | 通过 Algolia Search API 采集 HN 内容（热点发现） |
| 7 | 官方 RSS / Atom 接入 | 通过 HTTP + feedparser 采集官方博客/Changelog（事实确认） |
| 8 | 原始内容标准化 | 统一字段映射 |
| 9 | 基础去重 | URL + 外部 ID + 内容指纹 + 标题近似 |
| 10 | 基础事件合并 | 规则链：URL 匹配 → 标题相似 → 关键词重叠 |
| 11 | 评分体系 | relevance / confidence / heat / freshness / priority |
| 12 | 热点列表 | 展示合并后的热点事件 |
| 13 | 筛选和排序 | 按来源/语言/状态/评分等筛选和排序 |
| 14 | 手动立即扫描 | 用户触发即时扫描 |
| 15 | 定时自动扫描 | APScheduler 3.11.x AsyncIOScheduler 定时调度 |
| 16 | Feishu Bot 通知 | v0.1 第一优先通知渠道，必须真实跑通 |
| 17 | Email 通知 | v0.1 第二优先通知渠道，Feishu 完成后实现 |
| 18 | 报告与通知历史 | 展示历史记录和发送状态 |
| 19 | API 失败记录 | 记录每次 API 调用的状态和错误 |
| 20 | 基础重试 | API 失败自动重试（最多 3 次），含模型 fallback |
| 21 | 模型配置管理 | 逻辑角色 + 环境变量 + fallback + 使用记录 + 成本记录 |

### 18.2 v0.1 暂不实现

| 排除项 | 原因 |
|--------|------|
| 真实订阅支付 | 商业化功能，MVP 不需要 |
| 完整多租户 | 单用户场景 |
| 手机 App | 前端成本高 |
| 浏览器插件 | 非核心 |
| 复杂机器学习聚类 | 规则合并已足够 |
| 大规模分布式爬虫 | 单机部署 |
| 绕过平台限制 | 合规要求 |
| 飞书文档自动写入 | 非 v0.1 核心价值 |
| 任意分钟级自由调度 | 固定档位足够 |
| 大量中文内容平台 | API 合规难度大 |
| Agent Skill 封装 | 后期优化 |

### 18.3 后续版本规划（不实施）

| 版本 | 功能 |
|------|------|
| v0.2 | 多用户账号系统、Reddit / GitHub 接入 |
| v0.3 | 在线订阅收费、套餐和额度 |
| v0.4 | 多语言 UI、用户个性化排序学习 |
| v0.5 | 热点趋势曲线、高级事件聚类 |
| v0.6 | Telegram / Discord / Webhook 通知 |
| v0.7 | Agent Skill 封装、API 对外开放 |
| v0.8 | 团队协作、收藏标签共享 |

---

## 19. 验收标准

### 19.1 创建订阅

```
Given 系统已启动且用户已配置 OpenRouter API Key
When 用户填写订阅名称"AI 芯片动态"、主题"AI芯片"、选择精确监控模式、选择 Twitter + HN 数据源
Then 系统调用 OpenRouter 生成搜索策略
And 系统返回结构化 JSON 包含英文/中文搜索词、子主题、排除词
And 用户确认后订阅创建成功，状态为 active
```

### 19.2 AI 主题扩展

```
Given 用户输入主题"科技"
When 系统调用 OpenRouter 进行主题理解
Then 返回 JSON 包含 sub_topics（至少 3 个子主题）
And 包含 search_queries（en_broad, en_exact, zh_broad, zh_exact）
And 包含 ambiguities（标注"科技"过于宽泛）
And 包含 split_suggestion（建议拆分）
And JSON 格式严格符合预期 schema
```

### 19.3 TwitterAPI.io 数据采集

```
Given 用户已配置 TwitterAPI.io API Key 并创建了包含 Twitter 数据源的订阅
When 触发手动扫描
Then 系统调用 TwitterAPI.io Advanced Search API
And 返回至少包含 title, url, author, published_at 的标准化内容
And 每条内容有唯一 external_id
And 内容时间在扫描时间窗口内
```

### 19.4 Hacker News 数据采集

```
Given 用户创建了包含 HN 数据源的订阅
When 触发手动扫描
Then 系统调用 HN Algolia Search API
And 返回包含 title, url, author, published_at, points 的标准化内容
And 内容时间在扫描时间窗口内
```

### 19.5 官方 RSS / Atom 数据采集

```
Given 用户创建了包含 RSS 数据源的订阅并配置了 Feed URL
When 触发手动扫描
Then 系统通过 HTTP 获取 RSS/Atom Feed
And 使用 feedparser 解析内容
And 返回包含 title, url, author, published_at 的标准化内容
And 支持 ETag / If-Modified-Since 增量获取
And RSS 来源的内容在可信度评分中获得加权
```

### 19.6 时间窗口扫描

```
Given 订阅的扫描频率为 1 小时
When 系统执行扫描
Then time_window_start = 上次扫描时间
And time_window_end = 当前时间
And 仅采集 published_at 在时间窗口内的内容
```

### 19.6 内容去重

```
Given 系统采集了 100 条原始内容
When 执行去重流程
Then 相同 URL 的内容只保留一条
Then 相同 source_id + external_id 的内容只保留一条
Then 内容指纹相同的内容只保留热度更高的
Then 标题相似度 > 0.85 的同源内容只保留热度更高的
```

### 19.7 热点事件合并

```
Given 存在 5 条推文和 1 篇 HN 帖子讨论同一次产品更新
When 执行事件合并
Then 这 6 条内容合并为 1 个 HotspotEvent
And HotspotEvent 的 source_count = 6
And 保留所有原始内容作为 HotspotSource 关联
```

### 19.8 评分

```
Given 一个热点事件有 3 条独立来源、其中 1 条为官方来源
When 系统计算评分
Then relevance_score 在 0-100 之间
And confidence_score 反映了多来源 + 官方来源的加分
And heat_score 反映了互动指标和来源数量
And freshness_score 反映了发布时间的衰减
And priority_score 是各分数的加权组合
And 状态映射为 confirmed / likely_true / needs_verification / suspicious 之一
```

### 19.9 筛选与排序

```
Given 系统中有 50 个热点事件
When 用户选择"仅显示 Twitter 来源"筛选
Then 仅展示 source_id 包含 twitter 的事件
When 用户选择"热度最高"排序
Then 列表按 heat_score 降序排列
```

### 19.10 手动扫描

```
Given 用户创建了订阅并配置了数据源
When 用户点击"立即扫描"按钮
Then 系统立即触发一次扫描
And ScanRun 记录 trigger_type = "manual"
And 扫描完成后页面更新热点列表
```

### 19.11 定时扫描

```
Given 订阅的 scan_frequency 为 "3h"
When 系统启动并加载调度配置
Then APScheduler 注册每 3 小时执行一次的定时任务
And 每次执行创建 ScanRun 记录 trigger_type = "scheduled"
And 进程重启后调度任务自动恢复
```

### 19.13 Email 通知

```
Given 用户配置了 SMTP 邮件设置并创建了包含 email 通知的订阅
When 扫描完成且发现符合条件的热点
Then 系统发送邮件到指定邮箱
And 邮件包含热点标题、摘要、评分、原始链接
And NotificationDelivery 记录 status = "sent"
```

### 19.14 Feishu Bot 通知（v0.1 第一优先渠道）

```
Given 用户配置了飞书 Webhook URL 并创建了包含 feishu_bot 通知的订阅
When 扫描完成且发现符合条件的热点
Then 系统发送富文本消息到飞书群
And 消息包含热点标题、摘要、链接
And NotificationDelivery 记录 status = "sent"
And 此渠道为 v0.1 首先必须真实跑通的渠道
```

### 19.14 失败重试

```
Given OpenRouter API 调用第一次返回 429
When 系统检测到失败
Then 等待 Retry-After 时间后重试
And 最多重试 2 次
And 如果 3 次均失败，记录错误并跳过 AI 审核，使用规则评分
```

### 19.15 历史记录

```
Given 系统已运行 3 天
When 用户访问 Reports 页面
Then 展示所有报告历史
And 每条报告显示发送渠道、状态、包含热点数
And 可以查看失败通知的错误信息
```

### 19.16 原始语言保留

```
Given 一条推文原始内容为英文
When 系统采集并处理该推文
Then 保留原始英文标题和正文
And language 字段标记为 "en"
And 用户配置 summary_language = "zh" 时，AI 摘要为中文
And 原始英文标题在热点详情中可见
```

### 19.17 空报告处理

```
Given 某次扫描未发现任何合格热点
When 系统生成报告
Then 报告标题标注"未发现高价值热点"
And 报告正文说明可能原因
And 不生成虚假内容填充
```

### 19.18 防重复通知

```
Given 热点事件 A 已在昨天的报告中通知过用户
When 今天再次生成报告
Then 热点 A 不再次出现在通知中
And NotificationDelivery 存在 hotspot_event_id + subscription_id 的已发送记录
```

---

## 20. 开发阶段拆分

### T002：项目技术骨架初始化

| 项 | 内容 |
|----|------|
| **目标** | 初始化后端 FastAPI 项目、前端 Vue 3 项目、目录结构、依赖管理 |
| **前置依赖** | 无 |
| **主要产物** | `backend/` 完整骨架、`frontend/` 完整骨架、`.gitignore`、`.env.example`、`README.md` |
| **验收方式** | `uvicorn app.main:app` 启动成功、`npm run dev` 启动成功、前后端 proxy 连通 |
| **风险** | Python/Node 版本兼容性 |
| **涉及真实外部 API** | 否 |

### T003：数据库模型与基础配置

| 项 | 内容 |
|----|------|
| **目标** | 实现所有 ORM 模型、数据库初始化、Alembic 迁移配置、配置管理 |
| **前置依赖** | T002 |
| **主要产物** | 所有 models/ 文件、`database.py`、`config.py`、Alembic 配置、`.env.example` 更新 |
| **验收方式** | `alembic upgrade head` 成功创建所有表 |
| **风险** | SQLite batch mode 配置 |
| **涉及真实外部 API** | 否 |

### T004：订阅管理

| 项 | 内容 |
|----|------|
| **目标** | 实现订阅 CRUD API 和前端页面 |
| **前置依赖** | T003 |
| **主要产物** | `api/v1/subscriptions.py`、`crud/subscription.py`、`schemas/subscription.py`、前端 Subscriptions 页面 |
| **验收方式** | 通过 API 或页面完成创建/编辑/启用/停用/删除订阅 |
| **风险** | 低 |
| **涉及真实外部 API** | 否 |

### T005：OpenRouter 主题理解与搜索策略

| 项 | 内容 |
|----|------|
| **目标** | 实现 AI 主题理解、结构化搜索策略生成、模型配置管理（逻辑角色 + fallback + 校验 + 记录） |
| **前置依赖** | T004 |
| **主要产物** | `services/topic_analyzer.py`、`services/ai_client.py`（统一 AI 调用层）、`models/search_strategy.py`、前端搜索策略展示 |
| **验收方式** | 创建订阅时 AI 成功生成结构化 JSON 搜索策略；模型 ID 从环境变量读取；记录实际使用模型和 Token 用量 |
| **风险** | OpenRouter API 返回格式不稳定、JSON 解析失败、模型 ID 配置错误 |
| **涉及真实外部 API** | 是（OpenRouter） |

### T006：数据源统一接口

| 项 | 内容 |
|----|------|
| **目标** | 定义 DataSourceAdapter 基类、统一采集接口、统一标准化输出 |
| **前置依赖** | T003 |
| **主要产物** | `sources/base.py`、`schemas/raw_content.py` |
| **验收方式** | 基类可被具体适配器继承，接口定义清晰 |
| **风险** | 低 |
| **涉及真实外部 API** | 否 |

### T007：TwitterAPI.io 接入

| 项 | 内容 |
|----|------|
| **目标** | 实现 Twitter 数据源适配器 |
| **前置依赖** | T006 |
| **主要产物** | `sources/twitter.py` |
| **验收方式** | 手动触发扫描，成功采集推文并标准化入库 |
| **风险** | API Key 配置、费用控制、查询语法 |
| **涉及真实外部 API** | 是（TwitterAPI.io） |

### T008：Hacker News Algolia 接入

| 项 | 内容 |
|----|------|
| **目标** | 实现 HN 数据源适配器 |
| **前置依赖** | T006 |
| **主要产物** | `sources/hackernews.py` |
| **验收方式** | 手动触发扫描，成功采集 HN 帖子并标准化入库 |
| **风险** | 低（免费无 Key） |
| **涉及真实外部 API** | 是（HN Algolia） |

### T008b：官方 RSS / Atom 接入

| 项 | 内容 |
|----|------|
| **目标** | 实现 RSS/Atom 数据源适配器，用于高可信官方来源采集 |
| **前置依赖** | T006 |
| **主要产物** | `sources/rss.py` |
| **验收方式** | 手动触发扫描，成功采集 RSS Feed 内容并标准化入库；支持 ETag/If-Modified-Since 增量获取 |
| **风险** | Feed 格式差异大、内容截断 |
| **涉及真实外部 API** | 否（标准 HTTP + feedparser） |

### T009：原始内容标准化与去重

| 项 | 内容 |
|----|------|
| **目标** | 实现内容字段标准化、URL 去重、指纹去重、标题近似去重、转发识别 |
| **前置依赖** | T007、T008、T008b |
| **主要产物** | `services/content_processor.py` |
| **验收方式** | 重复内容被正确标记和去重 |
| **风险** | 去重阈值需要调优 |
| **涉及真实外部 API** | 否 |

### T010：基础事件合并

| 项 | 内容 |
|----|------|
| **目标** | 实现规则链事件合并：URL 匹配 → 标题相似 → 关键词重叠 |
| **前置依赖** | T009 |
| **主要产物** | `services/event_merger.py` |
| **验收方式** | 同一事件的多条内容被正确合并为一个 HotspotEvent |
| **风险** | 合并阈值需要调优 |
| **涉及真实外部 API** | 否 |

### T011：AI 审核与评分

| 项 | 内容 |
|----|------|
| **目标** | 实现 AI 审核（使用 `AI_FAST_MODEL` 初筛 + `AI_ANALYSIS_MODEL` 深度分析）、多维度评分、状态映射 |
| **前置依赖** | T010 |
| **主要产物** | `services/ai_reviewer.py`、`services/scorer.py` |
| **验收方式** | 热点事件有完整的五维评分和状态；模型调用失败时自动 fallback 并记录 |
| **风险** | AI 调用失败、评分权重需要调优 |
| **涉及真实外部 API** | 是（OpenRouter） |

### T012：热点列表、筛选和排序

| 项 | 内容 |
|----|------|
| **目标** | 实现热点列表 API、筛选和排序逻辑、前端 Hotspots 页面 |
| **前置依赖** | T011 |
| **主要产物** | `api/v1/hotspots.py`、前端 Hotspots 页面 |
| **验收方式** | 页面展示热点卡片、筛选和排序正常工作 |
| **风险** | 低 |
| **涉及真实外部 API** | 否 |

### T013：手动扫描闭环

| 项 | 内容 |
|----|------|
| **目标** | 实现手动触发扫描的完整闭环：触发 → 采集 → 去重 → 合并 → 评分 → 展示 |
| **前置依赖** | T012 |
| **主要产物** | `api/v1/scan.py`、`services/collector.py`、前端"立即扫描"按钮 |
| **验收方式** | 点击"立即扫描"后，页面展示新采集和评分的热点 |
| **风险** | 整体链路耗时可能较长 |
| **涉及真实外部 API** | 是 |

### T014：定时调度

| 项 | 内容 |
|----|------|
| **目标** | 实现 APScheduler 3.11.x AsyncIOScheduler 定时调度、动态加载/卸载调度任务 |
| **前置依赖** | T013 |
| **主要产物** | `services/scan_scheduler.py`、APScheduler 3.11.x 集成 |
| **验收方式** | 订阅创建后自动注册调度任务，定时执行扫描；单实例运行，无重复执行 |
| **风险** | 调度重复执行、进程重启恢复 |
| **涉及真实外部 API** | 是（间接） |

### T015：Feishu Bot 与 Email 通知

| 项 | 内容 |
|----|------|
| **目标** | 实现 Feishu Bot（第一优先）和 Email（第二优先）通知发送 |
| **前置依赖** | T014 |
| **主要产物** | `services/notifier.py`、`api/v1/settings.py`（通知配置部分） |
| **验收方式** | Feishu Bot 必须首先真实跑通；Email 保留统一接口，Feishu 完成后实现 |
| **风险** | 飞书签名校验、SMTP 配置差异 |
| **涉及真实外部 API** | 是（飞书 Webhook、SMTP） |

### T016：报告和通知历史

| 项 | 内容 |
|----|------|
| **目标** | 实现报告生成、通知历史记录、前端 Reports 页面 |
| **前置依赖** | T015 |
| **主要产物** | `services/report_generator.py`、前端 Reports 页面 |
| **验收方式** | 页面展示历史报告和通知状态 |
| **风险** | 低 |
| **涉及真实外部 API** | 否 |

### T017：可靠性、重试和成本控制

| 项 | 内容 |
|----|------|
| **目标** | 完善异常处理、重试机制、成本控制、用量监控 |
| **前置依赖** | T016 |
| **主要产物** | 各 service 的异常处理增强、用量统计 API |
| **验收方式** | 模拟 API 失败场景，验证重试和降级行为 |
| **风险** | 边界条件可能遗漏 |
| **涉及真实外部 API** | 否（模拟测试） |

### T018：MVP 集成验收

| 项 | 内容 |
|----|------|
| **目标** | 端到端集成测试、修复遗留问题、性能调优 |
| **前置依赖** | T017 |
| **主要产物** | 验收报告 |
| **验收方式** | 完整执行第 19 节所有验收标准 |
| **风险** | 发现集成问题 |
| **涉及真实外部 API** | 是 |

### 依赖关系图

```
T002 ─→ T003 ─→ T004 ─→ T005
              │         │
              └→ T006 ─→ T007 ─→ T009 ─→ T010 ─→ T011 ─→ T012 ─→ T013 ─→ T014 ─→ T015 ─→ T016 ─→ T017 ─→ T018
                       └→ T008 ─→┘
                       └→ T008b ─→┘
```

---

## 21. 关键决策记录

### D1：前端选择 Vue 3

| 项 | 内容 |
|----|------|
| **决策** | Vue 3 + Vite + Naive UI |
| **原因** | 学习曲线低、Bundle 小、单人开发效率高、Naive UI 的 DataTable/Filter 适合 Dashboard |
| **风险** | 生态比 React 小，部分第三方库可能只有 React 版本 |
| **调整条件** | 如果发现 Naive UI 无法满足复杂交互需求 |

### D2：前后端分离

| 项 | 内容 |
|----|------|
| **决策** | 开发阶段前后端分离（Vite dev + FastAPI），部署时前端编译为静态文件由 FastAPI 托管 |
| **原因** | 开发效率高（HMR），部署简单（单进程） |
| **风险** | 低 |

### D3：选择 APScheduler 3.11.x

| 项 | 内容 |
|----|------|
| **决策** | APScheduler 3.11.x AsyncIOScheduler，单实例运行 |
| **原因** | 3.11.x 是长期稳定版本、文档成熟、社区实践丰富、AsyncIOScheduler 适配 FastAPI |
| **约束** | 调度器单实例运行，不允许 FastAPI 多 worker 分别启动调度器 |
| **风险** | 低 |
| **APScheduler 4.x** | 仅作为后续版本评估项，v0.1 不依赖 4.x 预发布 API |

### D4：SQLite 足够

| 项 | 内容 |
|----|------|
| **决策** | SQLite + WAL 模式 |
| **原因** | 零配置、单用户完全够用、WAL 模式读写并发、迁移路径清晰 |
| **风险** | 大量数据后性能下降、无法多实例部署 |
| **调整条件** | 数据量超过 10GB 或需要多实例部署时迁移到 PostgreSQL |

### D5：v0.1 必接三个数据源

| 项 | 内容 |
|----|------|
| **决策** | TwitterAPI.io（热点发现）+ HN Algolia（热点发现）+ 官方 RSS/Atom（事实确认） |
| **原因** | Twitter 和 HN 负责发现最新社交信号和讨论趋势，RSS/Atom 负责提供高可信官方来源用于事实验证和可信度加权 |
| **风险** | RSS/Atom 内容截断、更新频率不固定 |
| **调整条件** | 不调整，三个来源互补构成最小闭环 |

### D6：通知渠道顺序锁定

| 项 | 内容 |
|----|------|
| **决策** | v0.1 第一优先 Feishu Bot，第二优先 Email，必须先真实跑通 Feishu Bot |
| **原因** | Feishu Bot 配置简单（只需 Webhook URL）、支持富文本卡片、即时送达 |
| **风险** | 低 |
| **调整条件** | 不调整，顺序已锁定 |

### D7：OpenRouter 模型通过逻辑角色配置

| 项 | 内容 |
|----|------|
| **决策** | 不写死具体模型 ID，通过 `AI_FAST_MODEL` / `AI_ANALYSIS_MODEL` 逻辑角色配置，模型 ID 从环境变量读取 |
| **初始推荐** | Fast: `google/gemini-2.0-flash-001`，Analysis: `google/gemini-3.5-flash` |
| **原因** | 模型价格和能力频繁变化，写死模型 ID 会导致后续维护困难 |
| **要求** | 支持 fallback 模型列表、模型可用性检查、结构化输出兼容性检查、使用模型记录、Token/成本记录 |
| **风险** | 配置错误导致调用失败，需启动时校验 |
| **调整条件** | 不调整，架构原则已锁定 |

### D8：事件合并采用规则方案

| 项 | 内容 |
|----|------|
| **决策** | 基于规则的多阶段合并（URL → 标题相似 → 关键词重叠） |
| **原因** | 简单可解释、不依赖 ML 模型、MVP 阶段够用 |
| **风险** | 误合并或漏合并，阈值需要调优 |
| **调整条件** | 如果合并效果不理想，引入 TF-IDF / sentence embedding 辅助 |

### D9：用户需要确认 AI 扩展结果

| 项 | 内容 |
|----|------|
| **决策** | 展示 AI 扩展结果，用户可确认/编辑/重新生成，但不强制确认 |
| **原因** | 让用户了解搜索策略、有机会修正 AI 误解，同时不阻塞流程 |
| **风险** | 用户可能忽略确认步骤 |
| **调整条件** | 如果用户反馈流程过慢，改为自动确认 + 后续可修改 |

### D10：扫描频率与通知频率分离

| 项 | 内容 |
|----|------|
| **决策** | 完全分离，扫描频率控制数据采集间隔，通知频率控制报告发送时间 |
| **原因** | 核心需求，用户可能高频扫描低频通知 |
| **风险** | 概念复杂度增加，需要清晰 UI 说明 |
| **调整条件** | 不调整 |

### D11：v0.1 必须进入的功能

| 项 | 内容 |
|----|------|
| **决策** | 见第 18.1 节 18 项功能 |
| **原因** | 构成完整闭环：订阅 → 采集 → 处理 → 评分 → 展示 → 通知 |

### D12：v0.1 坚决推迟的功能

| 项 | 内容 |
|----|------|
| **决策** | 支付、多租户、App、插件、ML 聚类、大规模爬虫、飞书文档、中文平台抓取、Agent Skill |
| **原因** | 避免 MVP 膨胀，确保核心闭环快速交付 |

---

## 22. 附录：术语表

| 术语 | 说明 |
|------|------|
| `Subscription` | 用户创建的监控订阅 |
| `SearchStrategy` | AI 生成的结构化搜索策略 |
| `ScanRun` | 一次扫描执行的完整记录 |
| `RawContent` | 从数据源采集的原始内容 |
| `HotspotEvent` | 多条相关原始内容合并形成的热点事件 |
| `HotspotSource` | 热点事件与原始内容的关联 |
| `SubscriptionMatch` | 热点事件与订阅的匹配关系 |
| `NotificationDelivery` | 通知发送记录 |
| `exact_monitoring` | 精确监控模式 |
| `domain_discovery` | 领域发现模式 |
| `TwitterAPI.io` | Twitter/X 第三方合规 API 服务 |
| `HN Algolia` | Hacker News 的 Algolia 搜索 API |
| `OpenRouter` | AI 模型聚合 API 服务 |
| `WAL` | Write-Ahead Logging，SQLite 的日志模式 |
| `APScheduler` | Advanced Python Scheduler |
| `Feishu Bot Webhook` | 飞书自定义机器人 Webhook |

---

> **文档结束**
> 本文档为 AI Hot Radar MVP 的第一版 PRD，后续开发过程中根据实际情况迭代更新。
