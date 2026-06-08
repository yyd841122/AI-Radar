/**
 * 热点相关 TypeScript 类型
 *
 * 依据后端真实 Schema（app/schemas/hotspot.py）与 T017.1 真实响应字段建立。
 * 所有可能为 null 的字段均显式声明，不使用 any。
 */

// --- 验证状态枚举（后端 VerificationStatus） ---
export type VerificationStatus =
  | 'confirmed'
  | 'likely_true'
  | 'needs_verification'
  | 'suspicious'

// --- 排序字段（后端 SORT_COLUMN_MAP + 订阅模式 match_* 字段） ---
// 全局热点列表支持的排序字段
export type HotspotSortField =
  | 'priority'
  | 'relevance'
  | 'confidence'
  | 'heat'
  | 'freshness'
  | 'source_count'
  | 'official_source_count'
  | 'first_published_at'
  | 'first_discovered_at'
  | 'last_updated_at'
  | 'created_at'

// 订阅热点列表额外支持的排序字段
export type SubscriptionSortField = HotspotSortField | 'match_priority' | 'match_relevance'

export type SortOrder = 'asc' | 'desc'

// 后端返回的 ISO 时间字符串（UTC），Date 也可，统一以 string 表示原始值
export type IsoDateString = string

// --- 来源证据 ---
export interface HotspotSourceEvidence {
  hotspot_source_id: string
  raw_content_id: string
  source_id: string | null
  source_code: string | null
  source_name: string | null
  source_type: string | null
  relationship_type: string | null
  is_primary: boolean
  evidence_weight: number
  title: string | null
  source_url: string | null
  author_name: string | null
  published_at: IsoDateString | null
  language: string | null
  region: string | null
  engagement_metrics: Record<string, unknown> | null
  is_official: boolean
}

// --- 订阅匹配信息 ---
export interface HotspotSubscriptionMatch {
  subscription_id: string
  subscription_name: string | null
  relevance_score: number
  priority_score: number
  match_reasons: Record<string, unknown> | null
  created_at: IsoDateString
  updated_at: IsoDateString
}

// --- 热点列表项 ---
export interface HotspotListItem {
  id: string
  title: string | null
  original_title: string | null
  summary: string | null
  first_published_at: IsoDateString | null
  first_discovered_at: IsoDateString | null
  last_updated_at: IsoDateString | null
  source_count: number
  official_source_count: number
  relevance_score: number
  confidence_score: number
  heat_score: number
  freshness_score: number
  priority_score: number
  verification_status: VerificationStatus
  primary_source: string | null
  primary_url: string | null
  primary_source_type: string | null
  // 订阅匹配信息（仅在订阅列表或指定订阅时存在）
  match_relevance_score: number | null
  match_priority_score: number | null
  match_reasons: Record<string, unknown> | null
  created_at: IsoDateString
  updated_at: IsoDateString
}

// --- 热点详情（基础） ---
export interface HotspotDetail {
  id: string
  title: string | null
  original_title: string | null
  summary: string | null
  first_published_at: IsoDateString | null
  first_discovered_at: IsoDateString | null
  last_updated_at: IsoDateString | null
  source_count: number
  official_source_count: number
  relevance_score: number
  confidence_score: number
  heat_score: number
  freshness_score: number
  priority_score: number
  verification_status: VerificationStatus
  score_reasons: Record<string, unknown> | null
  created_at: IsoDateString
  updated_at: IsoDateString
}

// --- 热点详情（含来源和订阅匹配） ---
export interface HotspotDetailWithSources extends HotspotDetail {
  sources: HotspotSourceEvidence[]
  subscription_matches: HotspotSubscriptionMatch[]
}

// --- 分页响应 ---
export interface HotspotListResponse {
  items: HotspotListItem[]
  page: number
  page_size: number
  total: number
  total_pages: number
}

// --- 查询参数 ---
export interface HotspotQueryParams {
  page?: number
  page_size?: number
  verification_status?: VerificationStatus
  search?: string
  min_relevance?: number
  min_confidence?: number
  min_heat?: number
  min_freshness?: number
  min_priority?: number
  min_source_count?: number
  official_only?: boolean
  published_from?: string
  published_to?: string
  discovered_from?: string
  discovered_to?: string
  sort_by?: HotspotSortField
  sort_order?: SortOrder
}

// 订阅热点查询参数（排序字段可使用 match_*）
export interface SubscriptionHotspotQueryParams extends Omit<HotspotQueryParams, 'sort_by'> {
  sort_by?: SubscriptionSortField
}

// --- 五维评分维度元信息（前端展示用） ---
export interface ScoreDimensionMeta {
  key: 'relevance' | 'confidence' | 'heat' | 'freshness' | 'priority'
  label: string
  // 大白话解释，用于 tooltip
  description: string
}

export const SCORE_DIMENSIONS: ScoreDimensionMeta[] = [
  { key: 'relevance', label: '相关性', description: '与订阅主题有多匹配' },
  { key: 'confidence', label: '可信度', description: '来源是否可靠、是否有多源或官方确认' },
  { key: 'heat', label: '热度', description: '当前传播和讨论强度' },
  { key: 'freshness', label: '新鲜度', description: '内容距离现在有多久' },
  { key: 'priority', label: '优先级', description: '综合排序分数' },
]

// --- 验证状态展示映射 ---
export interface VerificationStatusMeta {
  label: string
  // Naive UI tag type
  type: 'default' | 'success' | 'warning' | 'error' | 'info'
  description: string
}

export const VERIFICATION_STATUS_META: Record<VerificationStatus, VerificationStatusMeta> = {
  confirmed: {
    label: '已确认',
    type: 'success',
    description: '有官方或多源交叉确认',
  },
  likely_true: {
    label: '可能属实',
    type: 'info',
    description: '初步判断较可信，但仍需更多确认',
  },
  needs_verification: {
    label: '待核实',
    type: 'warning',
    description: '信息尚未得到充分验证',
  },
  suspicious: {
    label: '存疑',
    type: 'error',
    description: '存在可疑或不一致之处',
  },
}

// 未知验证状态的安全 fallback
export const UNKNOWN_VERIFICATION_META: VerificationStatusMeta = {
  label: '未知',
  type: 'default',
  description: '未知验证状态',
}

export function getVerificationStatusMeta(
  status: VerificationStatus | string | null | undefined,
): VerificationStatusMeta {
  if (status && status in VERIFICATION_STATUS_META) {
    return VERIFICATION_STATUS_META[status as VerificationStatus]
  }
  return UNKNOWN_VERIFICATION_META
}
