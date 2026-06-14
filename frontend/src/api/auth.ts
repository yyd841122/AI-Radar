/**
 * AI Hot Radar - Auth API Client
 *
 * 通过 HttpOnly Cookie 管理会话；前端从不接触 token。
 * - login: 成功后将 cookie 由浏览器自动管理
 * - logout: 由后端清除 cookie
 * - me: 探测当前登录状态（受 401 拦截）
 */

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  username: string
  authenticated: true
  expires_in: number
}

export interface MeResponse {
  username: string
  authenticated: true
}

export class AuthApiError extends Error {
  readonly status: number
  readonly code: string
  /** 后端 Retry-After 头（秒）。仅 429 时由后端提供。 */
  readonly retryAfter: number | null

  constructor(message: string, status: number, code = 'auth_failed', retryAfter: number | null = null) {
    super(message)
    this.name = 'AuthApiError'
    this.status = status
    this.code = code
    this.retryAfter = retryAfter
  }
}

function _parseRetryAfter(value: string | null): number | null {
  if (!value) return null
  const n = Number(value)
  if (!Number.isFinite(n) || n < 0) return null
  return Math.max(0, Math.floor(n))
}

async function buildAuthError(response: Response): Promise<AuthApiError> {
  const status = response.status
  let message = '请求失败，请稍后重试'
  let code = 'auth_failed'
  const retryAfter = _parseRetryAfter(response.headers.get('retry-after'))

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

  // 401 统一文案（不区分"密码错误"和"未认证"）
  if (status === 401) {
    message = '用户名或密码错误'
    code = 'invalid_credentials'
  }
  // 429 统一文案（不区分 IP / 用户名维度，不暴露原因）
  if (status === 429) {
    message = '尝试次数过多，请稍后再试'
    code = 'too_many_login_attempts'
  }
  return new AuthApiError(message, status, code, retryAfter)
}

export async function login(payload: LoginRequest): Promise<LoginResponse> {
  const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw await buildAuthError(response)
  }
  return (await response.json()) as LoginResponse
}

export async function logout(): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/auth/logout`, {
    method: 'POST',
    credentials: 'include',
  })
  // 忽略 401（已经未登录），其它错误也不抛（前端登出应该是 best-effort）
  if (!response.ok && response.status !== 401) {
    // 留作可选：仍要通知用户时
    throw await buildAuthError(response)
  }
}

/**
 * 探测当前登录状态。
 * - 200：已登录，返回用户名
 * - 401：未登录（不抛错，返回 null）
 * - 其它错误：抛错
 */
export async function fetchMe(signal?: AbortSignal): Promise<MeResponse | null> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 5000)
  try {
    const response = await fetch(`${API_BASE_URL}/api/auth/me`, {
      method: 'GET',
      credentials: 'include',
      signal: signal || controller.signal,
    })
    if (response.status === 401) {
      return null
    }
    if (!response.ok) {
      throw await buildAuthError(response)
    }
    return (await response.json()) as MeResponse
  } finally {
    clearTimeout(timeoutId)
  }
}
