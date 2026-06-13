/**
 * 订阅扫描 API Client
 *
 * 真实路径（经 Vite /api proxy 转发到后端）：
 *   POST /api/subscriptions/{id}/scan  - 触发手动扫描（异步模式）
 *   GET  /api/scan-runs/{id}          - 查询扫描状态
 *   GET  /api/subscriptions/{id}/scan-runs - 查询扫描历史
 */

import type {
  ScanRunResponse,
  ScanRunListResponse,
  ScanTriggerAcceptedResponse,
  ScanStatus,
} from '@/types/subscription'
import { emitAuthUnauthorized } from '@/utils/authEvents'

export type {
  ScanRunResponse,
  ScanRunListResponse,
  ScanTriggerAcceptedResponse,
  ScanStatus,
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

// --- 错误类型 ---

export class ScanApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = 'request_failed') {
    super(message)
    this.name = 'ScanApiError'
    this.status = status
    this.code = code
  }
}

export class ScanConflictError extends ScanApiError {
  constructor(message: string = '扫描正在进行中，请稍后再试') {
    super(message, 409, 'scan_in_progress')
    this.name = 'ScanConflictError'
  }
}

export class SubscriptionNotFoundError extends ScanApiError {
  constructor(message: string = '订阅不存在') {
    super(message, 404, 'not_found')
    this.name = 'SubscriptionNotFoundError'
  }
}

// --- 错误解析 ---

async function buildApiError(response: Response): Promise<ScanApiError> {
  const status = response.status
  let message = '扫描请求失败，请稍后重试'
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

  if (status === 409) {
    message = '扫描正在进行中，请稍后再试'
    code = 'scan_in_progress'
  } else if (status === 404) {
    message = '未找到对应的订阅'
    code = 'not_found'
  } else if (status === 400) {
    message = '无法执行扫描：订阅未启用或缺少搜索策略'
    code = 'bad_request'
  } else if (status === 401) {
    emitAuthUnauthorized({ reason: 'unauthenticated', source: 'scan', url: response.url })
  }

  return new ScanApiError(message, status, code)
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

    return (await response.json()) as T
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof TypeError) {
      throw new ScanApiError('网络连接失败，请检查后端服务', 0, 'network_error')
    }
    if (err instanceof ScanApiError) {
      throw err
    }
    throw new ScanApiError('请求失败，请稍后重试', 0, 'request_failed')
  }
}

// --- API 函数 ---

/**
 * 触发订阅手动扫描（异步模式）
 * 立即返回 scan_run_id，前端轮询查询状态
 */
export function triggerManualScan(
  subscriptionId: string,
  signal?: AbortSignal,
): Promise<ScanTriggerAcceptedResponse> {
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}/scan`
  return requestJson<ScanTriggerAcceptedResponse>(
    url,
    { method: 'POST' },
    signal,
  )
}

/**
 * 查询扫描任务状态
 */
export function getScanRunStatus(
  scanRunId: string,
  signal?: AbortSignal,
): Promise<ScanRunResponse> {
  const url = `${API_BASE_URL}/api/scan-runs/${encodeURIComponent(scanRunId)}`
  return requestJson<ScanRunResponse>(
    url,
    { method: 'GET' },
    signal,
  )
}

/**
 * 查询订阅扫描历史
 */
export function getScanRunHistory(
  subscriptionId: string,
  page: number = 1,
  pageSize: number = 20,
  signal?: AbortSignal,
): Promise<ScanRunListResponse> {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  const url = `${API_BASE_URL}/api/subscriptions/${encodeURIComponent(subscriptionId)}/scan-runs?${query}`
  return requestJson<ScanRunListResponse>(
    url,
    { method: 'GET' },
    signal,
  )
}

// --- 轮询辅助 ---

/**
 * 轮询扫描状态直到完成
 * @param scanRunId 扫描任务 ID
 * @param onStatusChange 状态变化回调
 * @param options 配置选项
 * @returns 最终扫描状态
 */
export async function pollScanStatus(
  scanRunId: string,
  onStatusChange: (status: ScanStatus, response: ScanRunResponse) => void,
  options: {
    intervalMs?: number
    maxAttempts?: number
    signal?: AbortSignal
  } = {},
): Promise<ScanRunResponse> {
  const { intervalMs = 2000, maxAttempts = 60, signal } = options

  let attempts = 0

  return new Promise((resolve, reject) => {
    const intervalId = setInterval(async () => {
      // 检查是否已取消
      if (signal?.aborted) {
        clearInterval(intervalId)
        reject(new Error('Polling cancelled'))
        return
      }

      attempts++

      try {
        const response = await getScanRunStatus(scanRunId, signal)
        onStatusChange(response.status, response)

        // 检查是否已完成
        if (response.status === 'success' ||
            response.status === 'failed' ||
            response.status === 'partial_success' ||
            response.status === 'cancelled') {
          clearInterval(intervalId)
          resolve(response)
          return
        }

        // 超时检查
        if (attempts >= maxAttempts) {
          clearInterval(intervalId)
          reject(new Error('Polling timeout'))
          return
        }
      } catch (err) {
        clearInterval(intervalId)
        reject(err)
      }
    }, intervalMs)
  })
}

// --- 扫描状态判断辅助 ---

/**
 * 判断扫描是否在执行中
 */
export function isScanRunning(status: ScanStatus): boolean {
  return status === 'pending' || status === 'running'
}

/**
 * 判断扫描是否完成（成功、失败、部分成功、取消）
 */
export function isScanFinished(status: ScanStatus): boolean {
  return ['success', 'failed', 'partial_success', 'cancelled'].includes(status)
}

/**
 * 判断扫描是否成功
 */
export function isScanSuccessful(status: ScanStatus): boolean {
  return status === 'success' || status === 'partial_success'
}
