/** AI Hot Radar - Data Source API Client */

import { emitAuthUnauthorized } from '@/utils/authEvents'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ""

// --- Types ---

export type SourceType = "social" | "forum" | "blog" | "code" | "search" | "news"

export interface DataSourceMasked {
  id: string
  code: string
  name: string
  source_type: SourceType
  enabled: boolean
  trust_level: number
  requires_api_key: boolean
  has_api_key_configured: boolean
  configuration_summary: string
  health_status: string | null
  last_success_at: string | null
  last_failure_at: string | null
}

export interface DataSourceDetail {
  id: string
  code: string
  name: string
  source_type: SourceType
  enabled: boolean
  trust_level: number
  requires_api_key: boolean
  configuration: Record<string, unknown> | null
  health_status: string | null
  last_success_at: string | null
  last_failure_at: string | null
  created_at: string
  updated_at: string
}

export interface DataSourceCreate {
  code: string
  name: string
  source_type: SourceType
  enabled: boolean
  trust_level?: number
  requires_api_key?: boolean
  configuration?: Record<string, unknown> | null
}

export interface DataSourceUpdate {
  name?: string
  enabled?: boolean
  trust_level?: number
  configuration?: Record<string, unknown> | null
}

export interface DataSourceListResponse {
  items: DataSourceMasked[]
  total: number
}

// --- API Error ---

export class DataSourceApiError extends Error {
  constructor(
    message: string,
    public statusCode?: number
  ) {
    super(message)
    this.name = "DataSourceApiError"
  }
}

// --- API Functions ---

export async function fetchDataSources(): Promise<DataSourceListResponse> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 10000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources`, {
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      throw new DataSourceApiError(`HTTP ${response.status}`, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }

    const data: unknown = await response.json()
    return data as DataSourceListResponse
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "获取数据源列表失败")
  }
}

export async function fetchDataSource(sourceId: string): Promise<DataSourceDetail> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 10000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources/${sourceId}`, {
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      if (response.status === 404) {
        throw new DataSourceApiError("数据源不存在", 404)
      }
      throw new DataSourceApiError(`HTTP ${response.status}`, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }

    const data: unknown = await response.json()
    return data as DataSourceDetail
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "获取数据源详情失败")
  }
}

export async function createDataSource(data: DataSourceCreate): Promise<DataSourceDetail> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(data),
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      const message = (errorData as { detail?: string }).detail || `HTTP ${response.status}`
      throw new DataSourceApiError(message, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }

    const result: unknown = await response.json()
    return result as DataSourceDetail
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "创建数据源失败")
  }
}

export async function updateDataSource(
  sourceId: string,
  data: DataSourceUpdate
): Promise<DataSourceDetail> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources/${sourceId}`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(data),
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      const message = (errorData as { detail?: string }).detail || `HTTP ${response.status}`
      throw new DataSourceApiError(message, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }

    const result: unknown = await response.json()
    return result as DataSourceDetail
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "更新数据源失败")
  }
}

export async function toggleDataSource(sourceId: string, enabled: boolean): Promise<DataSourceDetail> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources/${sourceId}/toggle?enabled=${enabled}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      const message = (errorData as { detail?: string }).detail || `HTTP ${response.status}`
      throw new DataSourceApiError(message, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }

    const result: unknown = await response.json()
    return result as DataSourceDetail
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "切换数据源状态失败")
  }
}

export async function deleteDataSource(sourceId: string): Promise<void> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/data-sources/${sourceId}`, {
      method: "DELETE",
      signal: controller.signal,
      credentials: 'include',
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      if (response.status === 404) {
        throw new DataSourceApiError("数据源不存在", 404)
      }
      const errorData = await response.json().catch(() => ({}))
      const message = (errorData as { detail?: string }).detail || `HTTP ${response.status}`
      throw new DataSourceApiError(message, response.status); if (response.status === 401) emitAuthUnauthorized({ reason: 'unauthenticated', source: 'sources', url: response.url })
    }
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DataSourceApiError) throw err
    if (err instanceof Error && err.name === "AbortError") {
      throw new DataSourceApiError("请求超时")
    }
    throw new DataSourceApiError(err instanceof Error ? err.message : "删除数据源失败")
  }
}

// --- Utility Types ---

export interface RSSConfiguration {
  feed_urls: string[]
  official?: boolean
  request_timeout_seconds?: number
  max_items_per_feed?: number
}

export interface HNConfiguration {
  base_url?: string
  tags?: string[]
  minimum_points?: number
  minimum_comments?: number
}

export function getSourceTypeLabel(type: SourceType): string {
  const labels: Record<SourceType, string> = {
    social: "社交媒体",
    forum: "技术论坛",
    blog: "博客",
    code: "代码社区",
    search: "搜索引擎",
    news: "新闻资讯",
  }
  return labels[type] || type
}

export function getSourceCodeLabel(code: string): string {
  const labels: Record<string, string> = {
    twitter: "Twitter/X",
    hackernews: "Hacker News",
    rss: "RSS Feed",
  }
  return labels[code] || code
}