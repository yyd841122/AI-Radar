/**
 * 订阅管理 API Client
 *
 * 真实路径（经 Vite /api proxy 转发到后端）：
 *   GET    /api/subscriptions           - 获取订阅列表
 *   GET    /api/subscriptions/{id}      - 获取单条订阅
 *   POST   /api/subscriptions           - 创建订阅
 *   PATCH  /api/subscriptions/{id}      - 更新订阅
 *   POST   /api/subscriptions/{id}/enable  - 启用订阅
 *   POST   /api/subscriptions/{id}/disable - 停用订阅
 *   DELETE /api/subscriptions/{id}      - 删除订阅
 */

import type {
  Subscription,
  SubscriptionCreateRequest,
  SubscriptionListResponse,
  SubscriptionQueryParams,
  SubscriptionUpdateRequest,
} from '@/types/subscription'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

import { emitAuthUnauthorized } from '@/utils/authEvents'

// --- 错误类型 ---

export class SubscriptionApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = 'request_failed') {
    super(message)
    this.name = 'SubscriptionApiError'
    this.status = status
    this.code = code
  }
}

export class SubscriptionAbortError extends Error {
  constructor() {
    super('Request aborted')
    this.name = 'SubscriptionAbortError'
  }
}

// --- 错误解析 ---

async function buildApiError(response: Response): Promise<SubscriptionApiError> {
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
    message = '未找到对应的订阅'
    code = 'not_found'
  }

  if (status === 401) {
    emitAuthUnauthorized({ reason: 'unauthenticated', source: 'subscriptions', url: response.url })
  }

  return new SubscriptionApiError(message, status, code)
}

// --- 请求封装 ---

async function requestJson<T>(
  url: string,
  options: RequestInit = {},
  signal?: AbortSignal,
): Promise<T> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const mergedOptions: RequestInit = {
      ...options,
      credentials: 'include',
      signal: signal || controller.signal,
      headers: {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        ...options.headers,
      },
    }

    const response = await fetch(url, mergedOptions)

    clearTimeout(timeoutId)

    if (!response.ok) {
      throw await buildApiError(response)
    }

    // 204 No Content
    if (response.status === 204) {
      return {} as T
    }

    return (await response.json()) as T
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new SubscriptionAbortError()
    }
    if (err instanceof SubscriptionApiError) {
      throw err
    }
    if (err instanceof TypeError) {
      throw new SubscriptionApiError('网络连接失败，请检查后端服务', 0, 'network_error')
    }
    throw new SubscriptionApiError('请求失败，请稍后重试', 0, 'request_failed')
  }
}

// --- 查询参数序列化 ---

export function buildQuery(params: Record<string, unknown>): URLSearchParams {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue
    if (typeof value === 'boolean') {
      sp.append(key, value ? 'true' : 'false')
    } else {
      sp.append(key, String(value))
    }
  }
  return sp
}

// --- API 函数 ---

/**
 * 获取订阅列表（分页、筛选、排序）
 */
export function fetchSubscriptions(
  params: SubscriptionQueryParams = {},
  signal?: AbortSignal,
): Promise<SubscriptionListResponse> {
  const query = buildQuery(params as Record<string, unknown>)
  const url = `${API_BASE_URL}/api/subscriptions${query.toString() ? `?${query}` : ''}`
  return requestJson<SubscriptionListResponse>(url, { method: 'GET' }, signal)
}

/**
 * 获取单条订阅
 */
export function fetchSubscription(
  subscriptionId: string,
  signal?: AbortSignal,
): Promise<Subscription> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}`
  return requestJson<Subscription>(url, { method: 'GET' }, signal)
}

/**
 * 创建订阅
 */
export function createSubscription(
  data: SubscriptionCreateRequest,
  signal?: AbortSignal,
): Promise<Subscription> {
  const url = `${API_BASE_URL}/api/subscriptions`
  return requestJson<Subscription>(url, { method: 'POST', body: JSON.stringify(data) }, signal)
}

/**
 * 更新订阅（部分更新）
 */
export function updateSubscription(
  subscriptionId: string,
  data: SubscriptionUpdateRequest,
  signal?: AbortSignal,
): Promise<Subscription> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}`
  return requestJson<Subscription>(url, { method: 'PATCH', body: JSON.stringify(data) }, signal)
}

/**
 * 启用订阅（幂等）
 */
export function enableSubscription(
  subscriptionId: string,
  signal?: AbortSignal,
): Promise<Subscription> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}/enable`
  return requestJson<Subscription>(url, { method: 'POST' }, signal)
}

/**
 * 停用订阅（幂等）
 */
export function disableSubscription(
  subscriptionId: string,
  signal?: AbortSignal,
): Promise<Subscription> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}/disable`
  return requestJson<Subscription>(url, { method: 'POST' }, signal)
}

/**
 * 删除订阅
 */
export function deleteSubscription(
  subscriptionId: string,
  signal?: AbortSignal,
): Promise<void> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}`
  return requestJson<void>(url, { method: 'DELETE' }, signal)
}