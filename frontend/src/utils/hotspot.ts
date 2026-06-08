/**
 * 热点展示相关的纯工具函数（可单测，无副作用）。
 */

import type {
  HotspotDetail,
  HotspotListItem,
  VerificationStatus,
} from '@/types/hotspot'

/**
 * 将 ISO 时间字符串格式化为用户可读的本地时间。
 * - 保留原始 UTC 数据，仅在前端展示时转换为本地时间。
 * - 空值返回统一占位。
 */
export function formatTime(value: string | null | undefined): string {
  if (!value) return 'Unknown'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Unknown'
  // 使用浏览器本地化的日期时间格式
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/**
 * 相对时间描述（如 "2 小时前"）。
 * 无法计算时回退到 formatTime。
 */
export function formatRelativeTime(value: string | null | undefined): string {
  if (!value) return 'Unknown'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Unknown'
  const diffMs = date.getTime() - Date.now()
  const absSec = Math.abs(diffMs) / 1000
  const absMin = absSec / 60
  const absHour = absMin / 60
  const absDay = absHour / 24

  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
  if (absDay >= 1) return rtf.format(Math.round(diffMs / (1000 * 60 * 60 * 24)), 'day')
  if (absHour >= 1) return rtf.format(Math.round(diffMs / (1000 * 60 * 60)), 'hour')
  if (absMin >= 1) return rtf.format(Math.round(diffMs / (1000 * 60)), 'minute')
  return rtf.format(Math.round(diffMs / 1000), 'second')
}

/**
 * 将分数归一化到 0~100 用于进度条。
 * - 不把 0 当作缺失。
 * - null / NaN / 负数 视为 0（但调用方应优先按是否为 null 判断缺失）。
 */
export function normalizeScore(value: number | null | undefined): number {
  if (value === null || value === undefined || Number.isNaN(value)) return 0
  if (value < 0) return 0
  if (value > 100) return 100
  return value
}

export interface ScoreValue {
  key: 'relevance' | 'confidence' | 'heat' | 'freshness' | 'priority'
  value: number
}

/**
 * 从列表项中提取五维分数。
 */
export function extractScores(
  item: Pick<
    HotspotListItem,
    'relevance_score' | 'confidence_score' | 'heat_score' | 'freshness_score' | 'priority_score'
  >,
): ScoreValue[] {
  return [
    { key: 'relevance', value: item.relevance_score },
    { key: 'confidence', value: item.confidence_score },
    { key: 'heat', value: item.heat_score },
    { key: 'freshness', value: item.freshness_score },
    { key: 'priority', value: item.priority_score },
  ]
}

/**
 * 截断文本到指定行数（CSS 负责视觉截断，这里仅作长度保护）。
 */
export function truncate(text: string | null | undefined, max: number): string {
  if (!text) return ''
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

/**
 * 判断详情对象是否来自含来源数据的完整详情（用于类型收窄）。
 */
export function hasSources(
  detail: HotspotDetail,
): detail is HotspotDetail & { sources: unknown[]; subscription_matches: unknown[] } {
  return 'sources' in detail && 'subscription_matches' in detail
}

/**
 * 安全地把 score_reasons / match_reasons 这类未知结构降级为可读条目。
 * - 不使用 v-html。
 * - 仅渲染受控的字段（字符串、数字、布尔、以及字符串数组）。
 */
export interface ReasonEntry {
  label: string
  value: string
}

export function flattenReasons(
  data: Record<string, unknown> | null | undefined,
): ReasonEntry[] {
  if (!data || typeof data !== 'object') return []
  const entries: ReasonEntry[] = []
  for (const [key, raw] of Object.entries(data)) {
    const label = key.replace(/_/g, ' ')
    if (raw === null || raw === undefined) continue
    if (typeof raw === 'string' || typeof raw === 'number' || typeof raw === 'boolean') {
      entries.push({ label, value: String(raw) })
    } else if (Array.isArray(raw)) {
      const parts = raw
        .filter((p): p is string | number => typeof p === 'string' || typeof p === 'number')
        .map((p) => String(p))
      if (parts.length > 0) {
        entries.push({ label, value: parts.join(', ') })
      }
    }
    // 嵌套对象不递归展开，避免暴露技术内部结构
  }
  return entries
}

/**
 * engagement_metrics 只展示存在的受控数字字段。
 */
export function extractEngagement(
  metrics: Record<string, unknown> | null | undefined,
): ReasonEntry[] {
  if (!metrics || typeof metrics !== 'object') return []
  const controlled = ['likes', 'retweets', 'replies', 'points', 'comments', 'upvotes']
  const entries: ReasonEntry[] = []
  for (const key of controlled) {
    const v = metrics[key]
    if (typeof v === 'number') {
      entries.push({ label: key, value: String(v) })
    }
  }
  return entries
}

/**
 * 校验字符串是否为合法 URL（http/https），用于决定是否渲染外链。
 */
export function isSafeHttpUrl(value: string | null | undefined): boolean {
  if (!value) return false
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
  } catch {
    return false
  }
}

/**
 * 收集所有已知的 VerificationStatus 字面量，用于校验。
 */
export const KNOWN_VERIFICATION_STATUSES: VerificationStatus[] = [
  'confirmed',
  'likely_true',
  'needs_verification',
  'suspicious',
]
