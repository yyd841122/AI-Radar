/**
 * 报告相关 TypeScript 类型
 *
 * 依据后端真实 Schema（backend/app/schemas/report.py）建立。
 */

// --- 报告类型枚举（后端 ReportType） ---
export type ReportType = 'daily' | 'morning' | 'evening' | 'window_summary'

// --- 报告列表项 ---
export interface ReportListItem {
  id: string
  subscription_id: string
  report_type: ReportType
  window_start: string | null
  window_end: string | null
  summary_language: string
  title: string | null
  content: string | null
  item_count: number
  generated_at: string
  markdown: string | null
  created_at: string
  updated_at: string
}

// --- 报告详情 ---
export interface ReportDetail extends ReportListItem {
  // 详情与列表结构相同，主要区别在于可能包含更完整的数据
}

// --- 列表响应 ---
export interface ReportListResponse {
  items: ReportListItem[]
  total: number
  limit: number
  offset: number
}

// --- 查询参数 ---
export interface ReportQueryParams {
  subscription_id?: string
  report_type?: ReportType
  window_start?: string
  window_end?: string
  limit?: number
  offset?: number
}

// --- 报告类型展示映射 ---
export interface ReportTypeMeta {
  label: string
  description: string
}

export const REPORT_TYPE_META: Record<ReportType, ReportTypeMeta> = {
  daily: {
    label: '日报',
    description: '每日热点汇总',
  },
  morning: {
    label: '早报',
    description: '早晨热点速递',
  },
  evening: {
    label: '晚报',
    description: '晚间热点回顾',
  },
  window_summary: {
    label: '汇总',
    description: '自定义时间窗口汇总',
  },
}

export function getReportTypeMeta(type: ReportType | string | null | undefined): ReportTypeMeta {
  if (type && type in REPORT_TYPE_META) {
    return REPORT_TYPE_META[type as ReportType]
  }
  return {
    label: type || '未知',
    description: '未知报告类型',
  }
}