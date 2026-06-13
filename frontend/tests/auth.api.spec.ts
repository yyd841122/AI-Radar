/**
 * AI Hot Radar - Auth API Client Tests
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// 必须在 import 之前 mock fetch
const mockFetch = vi.fn()
vi.stubGlobal('fetch', mockFetch)

import { login, logout, fetchMe, AuthApiError } from '@/api/auth'

describe('auth api', () => {
  beforeEach(() => {
    mockFetch.mockReset()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  describe('login', () => {
    it('returns parsed response on 200', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: () => Promise.resolve({
          username: 'admin',
          authenticated: true,
          expires_in: 3600,
        }),
      } as unknown as Response)

      const result = await login({ username: 'admin', password: 'secret-pw-1234' })
      expect(result.username).toBe('admin')
      expect(result.authenticated).toBe(true)
      expect(mockFetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/auth/login'),
        expect.objectContaining({
          method: 'POST',
          credentials: 'include',
        }),
      )
    })

    it('throws AuthApiError on 401 with safe message', async () => {
      mockFetch.mockResolvedValue({
        ok: false,
        status: 401,
        json: () => Promise.resolve({
          detail: { code: 'invalid_credentials', message: 'Invalid username or password' },
        }),
      } as unknown as Response)

      let caught: unknown = null
      try {
        await login({ username: 'admin', password: 'wrong-pw-1234' })
      } catch (err) {
        caught = err
      }

      expect(caught).toBeInstanceOf(AuthApiError)
      expect((caught as AuthApiError).status).toBe(401)
      // 安全文案（不暴露原始后端消息）
      expect((caught as AuthApiError).message).toBe('用户名或密码错误')
      expect((caught as AuthApiError).code).toBe('invalid_credentials')
    })
  })

  describe('logout', () => {
    it('passes on 200', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        status: 200,
      } as unknown as Response)
      await expect(logout()).resolves.toBeUndefined()
    })

    it('passes on 401 (best-effort)', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 401,
        json: () => Promise.resolve({ detail: { code: 'unauthenticated' } }),
      } as unknown as Response)
      await expect(logout()).resolves.toBeUndefined()
    })

    it('throws on 500', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 500,
        json: () => Promise.resolve({ detail: { code: 'internal_error' } }),
      } as unknown as Response)
      await expect(logout()).rejects.toThrow(AuthApiError)
    })
  })

  describe('fetchMe', () => {
    it('returns MeResponse on 200', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ username: 'admin', authenticated: true }),
      } as unknown as Response)

      const me = await fetchMe()
      expect(me?.username).toBe('admin')
    })

    it('returns null on 401', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 401,
        json: () => Promise.resolve({ detail: { code: 'unauthenticated' } }),
      } as unknown as Response)

      const me = await fetchMe()
      expect(me).toBeNull()
    })

    it('throws on 500', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 500,
        json: () => Promise.resolve({ detail: { code: 'internal_error' } }),
      } as unknown as Response)
      await expect(fetchMe()).rejects.toThrow(AuthApiError)
    })
  })
})
