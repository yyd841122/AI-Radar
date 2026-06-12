/**
 * 订阅相关 TypeScript 类型
 *
 * 依据后端真实 Schema（app/schemas/subscription.py）建立。
 * 所有可能为 null 的字段均显式声明。
 */

// --- 监控模式枚举（后端 MonitoringMode） ---
export type MonitoringMode = 'exact_monitoring' | 'domain_discovery'

export const MONITORING_MODE_LABELS: Record<MonitoringMode, string> = {
  exact_monitoring: '精确监控',
  domain_discovery: '领域发现',
}

// --- 排序模式枚举（后端 SortMode） ---
export type SortMode =
  | 'priority'
  | 'newest'
  | 'heat'
  | 'confidence'
  | 'relevance'
  | 'rising'
  | 'official_first'

export const SORT_MODE_LABELS: Record<SortMode, string> = {
  priority: '综合优先级',
  newest: '最新发布',
  heat: '热度最高',
  confidence: '可信度最高',
  relevance: '相关性最高',
  rising: '快速上升',
  official_first: '官方消息优先',
}

// --- 扫描频率选项 ---
export interface ScanFrequencyOption {
  value: string
  label: string
  description: string
}

export const SCAN_FREQUENCY_OPTIONS: ScanFrequencyOption[] = [
  { value: '30m', label: '每 30 分钟', description: '适合高时效性监控' },
  { value: '1h', label: '每小时', description: '适合实时监控' },
  { value: '3h', label: '每 3 小时', description: '适合常规监控（默认）' },
  { value: '6h', label: '每 6 小时', description: '适合低频监控' },
  { value: '24h', label: '每天一次', description: '适合低优先级主题' },
]

// --- 摘要语言选项 ---
export interface SummaryLanguageOption {
  value: string
  label: string
  description: string
}

export const SUMMARY_LANGUAGE_OPTIONS: SummaryLanguageOption[] = [
  { value: 'original', label: '保持原始语言', description: '不翻译，保留原文' },
  { value: 'zh', label: '中文摘要', description: 'AI 生成中文摘要' },
  { value: 'en', label: 'English 摘要', description: 'AI generates English summary' },
  { value: 'title_original_summary_zh', label: '原文标题 + 中文摘要', description: '保留原文标题，AI 生成中文摘要' },
  { value: 'title_original_summary_en', label: 'Original title + English summary', description: 'Keep original title, AI generates English summary' },
]

// --- 通知投递类型（后端 VALID_DELIVERY_TYPES） ---
export type DeliveryType = 'daily' | 'digest' | 'immediate' | 'scheduled' | 'hybrid'

export const DELIVERY_TYPE_LABELS: Record<DeliveryType, string> = {
  daily: '每日一次',
  digest: '摘要推送',
  immediate: '即时通知',
  scheduled: '定时通知',
  hybrid: '混合模式',
}

// --- 订阅创建请求 ---
export interface SubscriptionCreateRequest {
  name: string
  topic: string
  description?: string | null
  monitoring_mode: MonitoringMode
  enabled: boolean
  content_languages?: string[] | null
  summary_language: string
  regions?: string[] | null
  include_keywords?: string[] | null
  exclude_keywords?: string[] | null
  scan_frequency: string
  delivery_schedule?: Record<string, unknown> | null
  minimum_relevance_score: number
  minimum_confidence_score: number
  minimum_heat_score: number
  maximum_report_items: number
  sort_mode: SortMode
  immediate_alert_enabled: boolean
}

// --- 订阅更新请求 ---
export interface SubscriptionUpdateRequest {
  name?: string | null
  topic?: string | null
  description?: string | null
  monitoring_mode?: MonitoringMode | null
  enabled?: boolean | null
  content_languages?: string[] | null
  summary_language?: string | null
  regions?: string[] | null
  include_keywords?: string[] | null
  exclude_keywords?: string[] | null
  scan_frequency?: string | null
  delivery_schedule?: Record<string, unknown> | null
  minimum_relevance_score?: number | null
  minimum_confidence_score?: number | null
  minimum_heat_score?: number | null
  maximum_report_items?: number | null
  sort_mode?: SortMode | null
  immediate_alert_enabled?: boolean | null
}

// --- 订阅响应 ---
export interface Subscription {
  id: string
  name: string
  topic: string
  description: string | null
  monitoring_mode: MonitoringMode
  enabled: boolean
  content_languages: string[] | null
  summary_language: string
  regions: string[] | null
  include_keywords: string[] | null
  exclude_keywords: string[] | null
  scan_frequency: string
  delivery_schedule: Record<string, unknown> | null
  minimum_relevance_score: number
  minimum_confidence_score: number
  minimum_heat_score: number
  maximum_report_items: number
  sort_mode: SortMode
  immediate_alert_enabled: boolean
  created_at: string
  updated_at: string
}

// --- 订阅列表响应 ---
export interface SubscriptionListResponse {
  items: Subscription[]
  page: number
  page_size: number
  total: number
  total_pages: number
}

// --- 订阅查询参数 ---
export interface SubscriptionQueryParams {
  page?: number
  page_size?: number
  enabled?: boolean | null
  monitoring_mode?: MonitoringMode | null
  search?: string | null
  sort_by?: string
  sort_order?: 'asc' | 'desc'
}

// --- 订阅表单默认值 ---
export function getDefaultSubscriptionForm(): SubscriptionCreateRequest {
  return {
    name: '',
    topic: '',
    description: null,
    monitoring_mode: 'exact_monitoring',
    enabled: true,
    content_languages: null,
    summary_language: 'original',
    regions: null,
    include_keywords: null,
    exclude_keywords: null,
    scan_frequency: '3h',
    delivery_schedule: null,
    minimum_relevance_score: 50,
    minimum_confidence_score: 30,
    minimum_heat_score: 0,
    maximum_report_items: 20,
    sort_mode: 'priority',
    immediate_alert_enabled: false,
  }
}

// --- 订阅状态标签元信息 ---
export interface SubscriptionStatusMeta {
  label: string
  type: 'success' | 'warning' | 'error' | 'default'
  description: string
}

export function getSubscriptionStatusMeta(enabled: boolean): SubscriptionStatusMeta {
  return enabled
    ? { label: '已启用', type: 'success', description: '订阅正在运行，扫描任务已调度' }
    : { label: '已停用', type: 'warning', description: '订阅已暂停，扫描任务已移除' }
}

// --- 监控模式标签元信息 ---
export interface MonitoringModeMeta {
  label: string
  type: 'info' | 'warning'
  description: string
}

export const MONITORING_MODE_META: Record<MonitoringMode, MonitoringModeMeta> = {
  exact_monitoring: {
    label: '精确监控',
    type: 'info',
    description: '精确监控特定关键词、对象或主题，适合跟踪特定产品、人物、技术',
  },
  domain_discovery: {
    label: '领域发现',
    type: 'warning',
    description: '宽泛领域热点发现，适合探索性监控，可能产生更多结果',
  },
}

// ============================================================
// 扫描相关类型
// ============================================================

// --- 扫描状态枚举 ---
export type ScanStatus = 'pending' | 'running' | 'partial_success' | 'success' | 'failed' | 'cancelled'

// --- 扫描状态标签 ---
export const SCAN_STATUS_LABELS: Record<ScanStatus, string> = {
  pending: '等待中',
  running: '扫描中',
  partial_success: '部分成功',
  success: '成功',
  failed: '失败',
  cancelled: '已取消',
}

// --- 扫描状态颜色 ---
export const SCAN_STATUS_TYPES: Record<ScanStatus, 'info' | 'success' | 'warning' | 'error' | 'default'> = {
  pending: 'default',
  running: 'info',
  partial_success: 'warning',
  success: 'success',
  failed: 'error',
  cancelled: 'default',
}

// --- 单数据源扫描结果 ---
export interface ScanSourceRunBrief {
  source_id: string
  source_code: string
  source_name: string
  status: string
  items_fetched: number
  items_inserted: number
  error_code: string | null
}

// --- 扫描任务响应 ---
export interface ScanRunResponse {
  id: string
  subscription_id: string
  status: ScanStatus
  trigger_type: string
  started_at: string | null
  finished_at: string | null
  source_count: number
  success_source_count: number
  failed_source_count: number
  fetched_count: number
  inserted_count: number
  duplicate_count: number
  source_runs: ScanSourceRunBrief[]
  events_scored: number
  event_score_failed: number
  matches_scored: number
}

// --- 扫描触发接受响应（异步模式）---
export interface ScanTriggerAcceptedResponse {
  scan_run_id: string
  subscription_id: string
  status: ScanStatus
  message: string
}

// --- 扫描历史列表响应 ---
export interface ScanRunListResponse {
  items: ScanRunResponse[]
  page: number
  page_size: number
  total: number
  total_pages: number
}