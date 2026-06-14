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
        headers: { get: (_name: string) => null } as unknown as Headers,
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

    // === T034.2 追加：429 单元测试 ===
    it('throws AuthApiError on 429 with code=too_many_login_attempts and safe message', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 429,
        headers: { get: (_name: string) => null } as unknown as Headers,
        json: () => Promise.resolve({
          detail: { code: 'too_many_login_attempts', message: 'Too many login attempts. Please try again later.' },
        }),
      } as unknown as Response)

      let caught: unknown = null
      try {
        await login({ username: 'admin', password: 'wrong-pw-1234' })
      } catch (err) {
        caught = err
      }

      expect(caught).toBeInstanceOf(AuthApiError)
      expect((caught as AuthApiError).status).toBe(429)
      expect((caught as AuthApiError).code).toBe('too_many_login_attempts')
      // 安全文案（统一为"尝试次数过多"）
      expect((caught as AuthApiError).message).toBe('尝试次数过多，请稍后再试')
    })

    it('parses Retry-After header (numeric) into retryAfter on 429', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 429,
        headers: { get: (name: string) => (name.toLowerCase() === 'retry-after' ? '12' : null) } as unknown as Headers,
        json: () => Promise.resolve({
          detail: { code: 'too_many_login_attempts' },
        }),
      } as unknown as Response)

      let caught: unknown = null
      try {
        await login({ username: 'admin', password: 'wrong-pw-1234' })
      } catch (err) {
        caught = err
      }

      expect(caught).toBeInstanceOf(AuthApiError)
      expect((caught as AuthApiError).status).toBe(429)
      expect((caught as AuthApiError).retryAfter).toBe(12)
    })

    it('handles invalid Retry-After values (non-numeric / negative) without throwing', async () => {
      // 当前实现：非数字/负数→null；缺失→null
      for (const value of ['abc', '-5', '']) {
        mockFetch.mockResolvedValueOnce({
          ok: false,
          status: 429,
          headers: { get: (name: string) => (name.toLowerCase() === 'retry-after' ? value : null) } as unknown as Headers,
          json: () => Promise.resolve({ detail: { code: 'too_many_login_attempts' } }),
        } as unknown as Response)

        let caught: unknown = null
        try {
          await login({ username: 'admin', password: 'wrong-pw-1234' })
        } catch (err) {
          caught = err
        }
        expect(caught).toBeInstanceOf(AuthApiError)
        // 不抛错；非法值统一为 null（调用方走 600s 默认）
        expect((caught as AuthApiError).retryAfter).toBeNull()
      }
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
        headers: { get: (_name: string) => null } as unknown as Headers,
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
        headers: { get: (_name: string) => null } as unknown as Headers,
        json: () => Promise.resolve({ detail: { code: 'internal_error' } }),
      } as unknown as Response)
      await expect(fetchMe()).rejects.toThrow(AuthApiError)
    })
  })
})
