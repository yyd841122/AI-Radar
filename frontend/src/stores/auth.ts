/**
 * AI Hot Radar - Auth Pinia Store
 *
 * 状态：
 * - status: 'idle' | 'loading' | 'authenticated' | 'unauthenticated' | 'error'
 * - username: 当前登录用户名
 * - lastError: 最近一次失败的错误信息（用于 UI 提示）
 * - isRestoring: 启动时正在探测会话（避免期间出现登录/未登录闪烁）
 *
 * 关键行为：
 * 1. 启动时调用 fetchMe() 探测 cookie 是否仍然有效；
 * 2. 401 事件触发自动 cleanup 状态 + 跳转到 /login（带 redirect 参数）；
 * 3. 登出成功后清理状态 + 跳转到 /login。
 *
 * 注意：token / cookie 由浏览器 HttpOnly 管理，前端 Store 永远不存 token。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { fetchMe, login as apiLogin, logout as apiLogout, AuthApiError } from '@/api/auth'
import { onAuthUnauthorized, type AuthUnauthorizedEvent } from '@/utils/authEvents'

export type AuthStatus = 'idle' | 'loading' | 'authenticated' | 'unauthenticated' | 'error'

const LOGIN_REDIRECT_KEY = 'ai_radar_login_redirect'

export function rememberLoginRedirect(target: string): void {
  // 仅在浏览器侧存储"目标 URL"（不含任何凭据），用于登录后回跳
  try {
    sessionStorage.setItem(LOGIN_REDIRECT_KEY, target)
  } catch {
    // sessionStorage 可能被禁用，忽略
  }
}

export function consumeLoginRedirect(): string | null {
  try {
    const v = sessionStorage.getItem(LOGIN_REDIRECT_KEY)
    if (v) sessionStorage.removeItem(LOGIN_REDIRECT_KEY)
    return v
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const status = ref<AuthStatus>('idle')
  const username = ref<string | null>(null)
  const lastError = ref<string>('')
  const isRestoring = ref<boolean>(false)

  // 防止 401 死循环：已处于 unauthenticated 时不再处理新事件
  let _onUnauthorizedBound = false

  const isAuthenticated = computed(() => status.value === 'authenticated' && username.value !== null)

  async function restoreSession(): Promise<void> {
    if (isRestoring.value) return
    isRestoring.value = true
    status.value = 'loading'
    try {
      const me = await fetchMe()
      if (me && me.authenticated && me.username) {
        status.value = 'authenticated'
        username.value = me.username
      } else {
        status.value = 'unauthenticated'
        username.value = null
      }
    } catch (err) {
      // 探测接口不应 401（如果发生说明 fetchMe 实现有 bug），
      // 但保险起见：网络/超时等错误视为 unauthenticated，不阻塞 UI
      if (err instanceof AuthApiError && err.status === 0) {
        // 网络错误：保守认为未登录
        status.value = 'unauthenticated'
      } else if (err instanceof Error) {
        status.value = 'unauthenticated'
      } else {
        status.value = 'unauthenticated'
      }
      username.value = null
    } finally {
      isRestoring.value = false
    }
  }

  async function login(creds: { username: string; password: string }): Promise<boolean> {
    status.value = 'loading'
    lastError.value = ''
    try {
      const resp = await apiLogin(creds)
      username.value = resp.username
      status.value = 'authenticated'
      return true
    } catch (err) {
      username.value = null
      status.value = 'unauthenticated'
      // 429：必须重抛，让调用方（LoginView）能启动倒计时 UI
      if (err instanceof AuthApiError && err.status === 429) {
        lastError.value = err.message
        throw err
      }
      if (err instanceof AuthApiError) {
        lastError.value = err.message
      } else if (err instanceof Error) {
        lastError.value = err.message || '登录失败'
      } else {
        lastError.value = '登录失败'
      }
      return false
    }
  }

  async function logout(): Promise<void> {
    try {
      await apiLogout()
    } catch {
      // best-effort：即使后端 logout 失败也清前端状态
    } finally {
      username.value = null
      status.value = 'unauthenticated'
      lastError.value = ''
    }
  }

  function clearError(): void {
    lastError.value = ''
  }

  function _handleUnauthorized(_event: AuthUnauthorizedEvent): void {
    if (status.value === 'unauthenticated') {
      return // 已经在未登录状态，避免重复跳转
    }
    username.value = null
    status.value = 'unauthenticated'
    lastError.value = ''

    // 跳转交给 router guard 统一处理：router 会通过 store 状态识别未认证
    // 但我们也主动 push 一次，确保用户立即看到登录页
    if (typeof window !== 'undefined' && window.location.pathname !== '/login') {
      // 写入 redirect 目标（仅路径，不含 hash/敏感信息）
      const target = window.location.pathname + window.location.search
      rememberLoginRedirect(target)
      // 通过延迟到下一个 tick 避免循环依赖：router 不会在导入时执行
      setTimeout(() => {
        import('@/router').then(({ default: router }) => {
          if (router.currentRoute.value.path !== '/login') {
            router.push({ name: 'login', query: { reason: 'unauthorized' } })
          }
        }).catch(() => {
          // router 不可用：直接重定向
          window.location.assign('/login')
        })
      }, 0)
    }
  }

  function _bindUnauthorizedListener(): void {
    if (_onUnauthorizedBound) return
    _onUnauthorizedBound = true
    onAuthUnauthorized(_handleUnauthorized)
  }

  return {
    status,
    username,
    lastError,
    isRestoring,
    isAuthenticated,
    restoreSession,
    login,
    logout,
    clearError,
    _bindUnauthorizedListener,
  }
})
