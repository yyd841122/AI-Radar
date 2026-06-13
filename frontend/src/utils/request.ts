/**
 * AI Hot Radar - 统一 Fetch 包装
 *
 * 1. 自动添加 credentials: 'include'（允许发送/接收 HttpOnly Cookie）
 * 2. 自动 15s timeout
 * 3. 401 统一通过 authEvents 总线发布（auth store 负责清理状态+跳转）
 * 4. 不在本模块强制 alert；具体错误文案由调用方决定
 *
 * 业务层可继续在 catch 块中处理"业务级错误"。
 */

import {
  emitAuthUnauthorized,
  isUnauthorizedStatus,
  type AuthUnauthorizedReason,
} from '@/utils/authEvents'

export interface ApiError extends Error {
  readonly status: number
  readonly code: string
}

export class ApiRequestError extends Error implements ApiError {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = 'request_failed') {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.code = code
  }
}

export class ApiAbortError extends Error {
  constructor() {
    super('Request aborted')
    this.name = 'ApiAbortError'
  }
}

const DEFAULT_TIMEOUT_MS = 15000

async function buildError(response: Response, source: string): Promise<ApiRequestError> {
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

  if (isUnauthorizedStatus(status)) {
    // 触发统一清理 + 跳转
    const reason = _reasonFromCode(code)
    emitAuthUnauthorized({ reason, source, url: response.url })
  }

  return new ApiRequestError(message, status, code)
}

function _reasonFromCode(code: string): AuthUnauthorizedReason {
  if (code === 'token_expired') return 'expired'
  if (code === 'token_invalid' || code === 'token_invalid_subject' || code === 'auth_invalid_algorithm') {
    return 'invalid'
  }
  if (code === 'missing_credentials' || code === 'unauthenticated' || code === 'invalid_credentials') {
    return 'unauthenticated'
  }
  return 'unknown'
}

export interface RequestJsonOptions extends Omit<RequestInit, 'signal'> {
  /** 业务来源标识，用于 401 拦截调试 */
  source?: string
  /** 透传 AbortSignal */
  signal?: AbortSignal
  /** 自定义超时（毫秒） */
  timeoutMs?: number
}

export async function requestJson<T>(url: string, options: RequestJsonOptions = {}): Promise<T> {
  const { source = 'unknown', signal: externalSignal, timeoutMs = DEFAULT_TIMEOUT_MS, headers, ...rest } = options

  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs)

  // 如果传入了外部 signal，则也监听它
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort()
    } else {
      externalSignal.addEventListener('abort', () => controller.abort(), { once: true })
    }
  }

  try {
    const mergedOptions: RequestInit = {
      ...rest,
      credentials: 'include',
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        ...(rest.body ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
    }

    const response = await fetch(url, mergedOptions)
    clearTimeout(timeoutId)

    if (isUnauthorizedStatus(response.status)) {
      // 先触发清理再 throw
      await buildError(response, source)
    }

    if (!response.ok) {
      throw await buildError(response, source)
    }

    if (response.status === 204) {
      return {} as T
    }
    return (await response.json()) as T
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiAbortError()
    }
    if (err instanceof ApiRequestError) {
      throw err
    }
    if (err instanceof TypeError) {
      throw new ApiRequestError('网络连接失败，请检查后端服务', 0, 'network_error')
    }
    throw new ApiRequestError('请求失败，请稍后重试', 0, 'request_failed')
  } finally {
    if (externalSignal) {
      externalSignal.removeEventListener('abort', () => controller.abort())
    }
  }
}
