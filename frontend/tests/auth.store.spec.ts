/**
 * AI Hot Radar - Auth Store Tests
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'

import * as authApi from '@/api/auth'

// Mock the auth API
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

describe('useAuthStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  describe('initial state', () => {
    it('starts with idle status and no username', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      expect(store.status).toBe('idle')
      expect(store.username).toBeNull()
      expect(store.lastError).toBe('')
      expect(store.isAuthenticated).toBe(false)
    })
  })

  describe('restoreSession', () => {
    it('restores authenticated state from a valid cookie', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      vi.mocked(authApi.fetchMe).mockResolvedValue({ username: 'admin', authenticated: true })

      await store.restoreSession()

      expect(store.status).toBe('authenticated')
      expect(store.username).toBe('admin')
      expect(store.isAuthenticated).toBe(true)
    })

    it('restores unauthenticated state when no cookie', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      vi.mocked(authApi.fetchMe).mockResolvedValue(null)

      await store.restoreSession()

      expect(store.status).toBe('unauthenticated')
      expect(store.username).toBeNull()
      expect(store.isAuthenticated).toBe(false)
    })

    it('handles network error as unauthenticated', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      vi.mocked(authApi.fetchMe).mockRejectedValue(new Error('network down'))

      await store.restoreSession()

      expect(store.status).toBe('unauthenticated')
      expect(store.username).toBeNull()
    })

    it('does not run twice concurrently', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      type MeOk = { username: string; authenticated: true }
      type MeNull = null
      type Me = MeOk | MeNull
      const captured: { resolve: ((v: Me) => void) | null } = { resolve: null }
      vi.mocked(authApi.fetchMe).mockImplementation(
        () => new Promise<Me>((resolve) => { captured.resolve = resolve })
      )

      const p1 = store.restoreSession()
      const p2 = store.restoreSession() // should be no-op while p1 pending
      const fn = captured.resolve
      if (fn) fn({ username: 'admin', authenticated: true })
      await Promise.all([p1, p2])

      expect(authApi.fetchMe).toHaveBeenCalledTimes(1)
    })
  })

  describe('login', () => {
    it('succeeds and sets authenticated', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      vi.mocked(authApi.login).mockResolvedValue({
        username: 'admin',
        authenticated: true,
        expires_in: 3600,
      })

      const ok = await store.login({ username: 'admin', password: 'secret-pw-1234' })
      expect(ok).toBe(true)
      expect(store.status).toBe('authenticated')
      expect(store.username).toBe('admin')
      expect(store.lastError).toBe('')
    })

    it('fails and sets error on invalid credentials', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      vi.mocked(authApi.login).mockRejectedValue(
        new authApi.AuthApiError('用户名或密码错误', 401, 'invalid_credentials')
      )

      const ok = await store.login({ username: 'admin', password: 'wrong-pw-1234' })
      expect(ok).toBe(false)
      expect(store.status).toBe('unauthenticated')
      expect(store.username).toBeNull()
      expect(store.lastError).toBe('用户名或密码错误')
    })

    it('clears lastError on success', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      store.lastError = 'previous error'
      vi.mocked(authApi.login).mockResolvedValue({
        username: 'admin',
        authenticated: true,
        expires_in: 3600,
      })

      await store.login({ username: 'admin', password: 'secret-pw-1234' })
      expect(store.lastError).toBe('')
    })
  })

  describe('logout', () => {
    it('clears state on logout', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      store.status = 'authenticated'
      store.username = 'admin'
      store.lastError = 'old error'
      vi.mocked(authApi.logout).mockResolvedValue()

      await store.logout()

      expect(store.status).toBe('unauthenticated')
      expect(store.username).toBeNull()
      expect(store.lastError).toBe('')
    })

    it('clears state even if backend logout fails', async () => {
      const { useAuthStore } = await import('@/stores/auth')
      const store = useAuthStore()
      store.status = 'authenticated'
      store.username = 'admin'
      vi.mocked(authApi.logout).mockRejectedValue(new Error('network'))

      await store.logout()

      expect(store.status).toBe('unauthenticated')
      expect(store.username).toBeNull()
    })
  })

  describe('redirect helpers', () => {
    it('stores and consumes redirect target', async () => {
      sessionStorage.clear()
      const { rememberLoginRedirect, consumeLoginRedirect } = await import('@/stores/auth')
      rememberLoginRedirect('/sources')
      expect(consumeLoginRedirect()).toBe('/sources')
      // second call: should be null
      expect(consumeLoginRedirect()).toBeNull()
    })
  })
})
