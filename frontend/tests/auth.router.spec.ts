/**
 * AI Hot Radar - Router Auth Guard Tests
 *
 * 验证：
 * - 未登录访问受保护路由 → /login?redirect=<原路径>
 * - 已登录访问 /login → 跳到目标或 /
 * - 已登录访问受保护路由 → 放行
 * - 公开路由 /login 即使未登录也可访问
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'

import * as authApi from '@/api/auth'

vi.mock('@/api/auth', () => ({
  login: vi.fn(),
  logout: vi.fn(),
  fetchMe: vi.fn(),
  AuthApiError: class AuthApiError extends Error {
    constructor(message: string, public status: number, public code: string) {
      super(message)
      this.name = 'AuthApiError'
    }
  },
}))

// 在 import router 之前必须先 mock auth 依赖
import router from '@/router'
import { useAuthStore } from '@/stores/auth'

async function _flush(): Promise<void> {
  // 让出 microtask 多次，确保 beforeEach 的 async 链路完成
  await Promise.resolve()
  await Promise.resolve()
  await new Promise((r) => setTimeout(r, 0))
}

describe('router guard: unauthenticated', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    sessionStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('redirects /subscriptions to /login when not authenticated', async () => {
    const authStore = useAuthStore()
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/subscriptions')
    await _flush()

    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/subscriptions')
    // auth store 状态
    expect(authStore.status).toBe('unauthenticated')
  })

  it('redirects /sources to /login when not authenticated', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/sources')
    await _flush()

    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/sources')
  })

  it('allows /login when not authenticated', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/login')
    await _flush()

    expect(router.currentRoute.value.name).toBe('login')
  })

  it('does NOT redirect when target is /login (no infinite loop)', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)
    await router.push('/login')
    await _flush()
    expect(router.currentRoute.value.name).toBe('login')
    // 不应再次跳到 /login
    expect(router.currentRoute.value.query.redirect).toBeUndefined()
  })
})

describe('router guard: authenticated', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    sessionStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('allows access to /subscriptions when authenticated', async () => {
    const authStore = useAuthStore()
    authStore.status = 'authenticated'
    authStore.username = 'admin'

    await router.push('/subscriptions')
    await _flush()

    expect(router.currentRoute.value.name).toBe('subscriptions')
  })

  it('redirects /login to / when already authenticated (no redirect param)', async () => {
    const authStore = useAuthStore()
    authStore.status = 'authenticated'
    authStore.username = 'admin'

    await router.push('/login')
    await _flush()

    expect(router.currentRoute.value.path).toBe('/')
  })

  it('redirects /login to ?redirect= target when authenticated', async () => {
    const authStore = useAuthStore()
    authStore.status = 'authenticated'
    authStore.username = 'admin'

    await router.push({ name: 'login', query: { redirect: '/settings' } })
    await _flush()

    expect(router.currentRoute.value.path).toBe('/settings')
  })
})

describe('router guard: state restoration', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    sessionStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('triggers fetchMe when status is idle and target is protected', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/subscriptions')
    await _flush()

    expect(authApi.fetchMe).toHaveBeenCalledTimes(1)
  })

  it('does not trigger fetchMe when target is /login', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/login')
    await _flush()

    expect(authApi.fetchMe).not.toHaveBeenCalled()
  })
})
