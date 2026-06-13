/**
 * 热点查询 API Client
 *
 * 真实路径（经 Vite /api proxy 转发到后端）：
 *   GET /api/hotspots
 *   GET /api/hotspots/{hotspotId}
 *   GET /api/hotspots/subscriptions/{subscriptionId}/hotspots
 *
 * - 不写死 localhost，复用 Vite proxy（API_BASE_URL 为空即走相对路径）。
 * - 支持 AbortController（signal 由调用方传入，便于快速连续筛选时取消旧请求）。
 * - HTTP 非 2xx / 网络错误转为安全的前端错误，不暴露后端 traceback。
 */

import type {
  HotspotDetailWithSources,
  HotspotListResponse,
  HotspotQueryParams,
  SubscriptionHotspotQueryParams,
} from '@/types/hotspot'
import { emitAuthUnauthorized } from '@/utils/authEvents'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

// 前端安全错误：仅暴露有限的、面向用户的错误信息
export class HotspotApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = 'request_failed') {
    super(message)
    this.name = 'HotspotApiError'
    this.status = status
    this.code = code
  }
}

// 请求被取消（旧请求被新请求 abort）
export class HotspotAbortError extends Error {
  constructor() {
    super('Request aborted')
    this.name = 'HotspotAbortError'
  }
}

/**
 * 将后端错误响应体转换为面向用户的安全错误。
 * 后端 detail 可能是 {"code": "...", "message": "..."} 或字符串。
 */
async function buildApiError(response: Response): Promise<HotspotApiError> {
  const status = response.status
  let message = '请求失败，请稍后重试'
  let code = 'request_failed'

  try {
    const body: unknown = await response.json()
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail
      if (typeof detail === 'object' && detail !== null && 'message' in detail) {
        const m = (detail as { message?: unknown }).message
        if (typeof m === 'string' && m) {
          message = m
        }
        const c = (detail as { code?: unknown }).code
        if (typeof c === 'string' && c) {
          code = c
        }
      } else if (typeof detail === 'string' && detail) {
        message = detail
      }
    }
  } catch {
    // 解析失败时使用默认安全文案
  }

  if (status === 404) {
    message = '未找到对应的热点'
    code = 'not_found'
  }

  if (status === 401) {
    emitAuthUnauthorized({ reason: 'unauthenticated', source: 'hotspots', url: response.url })
  }

  return new HotspotApiError(message, status, code)
}

/**
 * 通用请求封装：处理 abort 与 HTTP 非 2xx。
 * 仅返回已类型化的 JSON，调用方负责结构校验。
 */
async function requestJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  try {
    const response = await fetch(url, {
      signal,
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (!response.ok) {
      throw await buildApiError(response)
    }

    return (await response.json()) as T
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new HotspotAbortError()
    }
    if (err instanceof HotspotApiError) {
      throw err
    }
    // 其它网络/解析错误：转为安全文案，不暴露原始堆栈
    if (err instanceof TypeError) {
      throw new HotspotApiError('网络连接失败，请检查后端服务', 0, 'network_error')
    }
    throw new HotspotApiError('请求失败，请稍后重试', 0, 'request_failed')
  }
}

/**
 * 将查询参数序列化为 URLSearchParams。
 * - 跳过 undefined / null / 空字符串。
 * - boolean 序列化为 "true"/"false"。
 * - 数字直接转字符串。
 */
export function buildQuery(params: Record<string, unknown>): URLSearchParams {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    if (typeof value === 'boolean') {
      sp.append(key, value ? 'true' : 'false')
    } else {
      sp.append(key, String(value))
    }
  }
  return sp
}

/**
 * 获取全局热点列表。
 * @param params 查询参数
 * @param signal AbortSignal，用于取消请求
 */
export function fetchHotspots(
  params: HotspotQueryParams = {},
  signal?: AbortSignal,
): Promise<HotspotListResponse> {
  const query = buildQuery(params as Record<string, unknown>)
  const url = `${API_BASE_URL}/api/hotspots${query.toString() ? `?${query}` : ''}`
  return requestJson<HotspotListResponse>(url, signal)
}

/**
 * 获取特定订阅的热点列表。
 * 真实路径：/api/hotspots/subscriptions/{subscriptionId}/hotspots
 */
export function fetchSubscriptionHotspots(
  subscriptionId: string,
  params: SubscriptionHotspotQueryParams = {},
  signal?: AbortSignal,
): Promise<HotspotListResponse> {
  const query = buildQuery(params as Record<string, unknown>)
  const base = `${API_BASE_URL}/api/hotspots/subscriptions/${encodeURIComponent(subscriptionId)}/hotspots`
  const url = query.toString() ? `${base}?${query}` : base
  return requestJson<HotspotListResponse>(url, signal)
}

/**
 * 获取热点详情（含来源证据和订阅匹配）。
 */
export function fetchHotspotDetail(
  hotspotId: string,
  signal?: AbortSignal,
): Promise<HotspotDetailWithSources> {
  const url = `${API_BASE_URL}/api/hotspots/${encodeURIComponent(hotspotId)}`
  return requestJson<HotspotDetailWithSources>(url, signal)
}
