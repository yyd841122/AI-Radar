/**
 * AI Hot Radar - T034.2 登录限流 429 前端专项测试
 *
 * 覆盖：
 * 1. 429 时 AuthApiError 字段完整；
 * 2. LoginView 显示 429 warning 文案与剩余秒数；
 * 3. 倒计时期间按钮禁用 + 不触发 fetch；
 * 4. 用户名输入框值保留；
 * 5. 倒计时归零后按钮恢复可点；
 * 6. 归零后用户可再次主动提交；
 * 7. 组件 unmount 后 setInterval 句柄清理（无 setInterval 残留）；
 * 8. 普通 401 仍显示"用户名或密码错误"，不出现 429 警告；
 * 9. 抛 TypeError('NetworkError') 不被误判为 429；
 * 10. Retry-After: 0 不导致死循环（不启动 interval）。
 *
 * 全部使用 vi.useFakeTimers()，禁止真实等待数十秒。
 *
 * 注意：
 * - 本文件只验证"组件在 429 时的 UI 与交互行为"；
 * - 真实 `buildAuthError` 解析 Retry-After 的单元测试位于 auth.api.spec.ts。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { NMessageProvider } from 'naive-ui'

import * as authApi from '@/api/auth'
import router from '@/router'

vi.mock('@/api/auth', () => ({
  login: vi.fn(),
  logout: vi.fn(),
  fetchMe: vi.fn(),
  AuthApiError: class AuthApiError extends Error {
    readonly status: number
    readonly code: string
    readonly retryAfter: number | null
    constructor(
      message: string,
      status: number,
      code = 'auth_failed',
      retryAfter: number | null = null
    ) {
      super(message)
      this.name = 'AuthApiError'
      this.status = status
      this.code = code
      this.retryAfter = retryAfter
    }
  },
}))

import { useAuthStore } from '@/stores/auth'

const LoginWithProvider = {
  components: {
    LoginView: (await import('@/views/LoginView.vue')).default,
    NMessageProvider,
  },
  template: '<n-message-provider><login-view /></n-message-provider>',
}

function _flush(): Promise<void> {
  return flushPromises() as unknown as Promise<void>
}

type LoginWrapper = ReturnType<typeof mount>

async function _mountLoginView(): Promise<LoginWrapper> {
  const wrapper = mount(LoginWithProvider, {
    global: { plugins: [router] },
  })
  await nextTick()
  return wrapper
}

async function _gotoLogin(): Promise<void> {
  await router.push('/login')
  await _flush()
}

function _findLoginButton(wrapper: ReturnType<typeof mount>) {
  return wrapper.findAll('button').find((b) => (b.text() || '').trim() === '登录') as
    | ReturnType<typeof wrapper.findAll>[number]
    | undefined
}

function _fillUsernamePassword(
  wrapper: ReturnType<typeof mount>,
  username: string,
  password: string
) {
  const inputs = wrapper.findAll('input')
  const usernameInput = inputs[0]
  const passwordInput = inputs[1]
  void (usernameInput as unknown as { setValue(v: string): void }).setValue?.(username)
  void (passwordInput as unknown as { setValue(v: string): void }).setValue?.(password)
  usernameInput.trigger('input')
  passwordInput.trigger('input')
}

describe('T034.2 login rate limit (429) frontend', () => {
  beforeEach(async () => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    sessionStorage.clear()
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)
    await _gotoLogin()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  describe('AuthApiError 429 field invariants', () => {
    it('auth store 重抛 429 异常，且 lastError 包含"尝试次数过多"', async () => {
      vi.mocked(authApi.login).mockRejectedValue(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 12)
      )
      const authStore = useAuthStore()
      let caught: unknown = null
      try {
        await authStore.login({ username: 'admin', password: 'wrong-pw-1234' })
      } catch (err) {
        caught = err
      }
      // 429 必须在 store 层重抛，让 LoginView 能启动倒计时 UI
      expect(caught).toBeInstanceOf(authApi.AuthApiError)
      expect((caught as authApi.AuthApiError).status).toBe(429)
      expect(authStore.lastError).toContain('尝试次数过多')
    })
  })

  describe('LoginView 429 UI behavior (fake timers)', () => {
    beforeEach(() => {
      vi.useFakeTimers()
    })

    it('shows warning "尝试次数过多" and disables submit during rate limit', async () => {
      vi.mocked(authApi.login).mockRejectedValueOnce(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 12)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const html = wrapper.html()
      expect(html).toContain('尝试次数过多')
      expect(html).toContain('12 秒后重试')

      const btn = _findLoginButton(wrapper)
      expect(btn).toBeTruthy()
      expect(btn!.attributes('disabled')).toBeDefined()
    })

    it('does NOT call login() again while rate limited', async () => {
      const loginMock = vi.mocked(authApi.login)
      loginMock.mockRejectedValue(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 30)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')

      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const callsAfterFirst = loginMock.mock.calls.length
      expect(callsAfterFirst).toBeGreaterThanOrEqual(1)

      const btn = _findLoginButton(wrapper)
      await btn!.trigger('click')
      await _flush()
      await nextTick()

      expect(loginMock.mock.calls.length).toBe(callsAfterFirst)
    })

    it('preserves username input value after 429', async () => {
      vi.mocked(authApi.login).mockRejectedValueOnce(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 5)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin-keep', 'wrong-pw-1234')
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const inputs = wrapper.findAll('input')
      const usernameInput = inputs[0]
      expect((usernameInput.element as HTMLInputElement).value).toBe('admin-keep')
    })

    it('re-enables submit button after countdown reaches zero (fake timers)', async () => {
      vi.mocked(authApi.login).mockRejectedValueOnce(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 5)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')

      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const btn = _findLoginButton(wrapper)
      expect(btn!.attributes('disabled')).toBeDefined()

      await vi.advanceTimersByTimeAsync(5_000)
      await nextTick()

      const btn2 = _findLoginButton(wrapper)
      expect(btn2!.attributes('disabled')).toBeUndefined()
      expect(wrapper.html()).not.toContain('尝试次数过多')
    })

    it('allows user to submit again after countdown hits zero', async () => {
      const loginMock = vi.mocked(authApi.login)
      loginMock
        .mockRejectedValueOnce(
          new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 3)
        )
        .mockResolvedValueOnce({ username: 'admin', authenticated: true, expires_in: 3600 })

      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')

      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()
      expect(loginMock.mock.calls.length).toBe(1)

      await vi.advanceTimersByTimeAsync(3_000)
      await nextTick()

      const btn = _findLoginButton(wrapper)
      expect(btn!.attributes('disabled')).toBeUndefined()
      await btn!.trigger('click')
      await _flush()
      await nextTick()

      expect(loginMock.mock.calls.length).toBe(2)
    })

    it('clears interval when component unmounts (no orphan timers)', async () => {
      const clearSpy = vi.spyOn(globalThis, 'clearInterval')
      vi.mocked(authApi.login).mockRejectedValueOnce(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 10)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const callsBeforeUnmount = clearSpy.mock.calls.length
      wrapper.unmount()
      await nextTick()

      expect(clearSpy.mock.calls.length).toBeGreaterThan(callsBeforeUnmount)
    })

    it('does NOT start a timer when Retry-After is 0 (no infinite loop)', async () => {
      const setSpy = vi.spyOn(globalThis, 'setInterval')
      vi.mocked(authApi.login).mockRejectedValueOnce(
        new authApi.AuthApiError('尝试次数过多，请稍后再试', 429, 'too_many_login_attempts', 0)
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')

      const callsBefore = setSpy.mock.calls.length
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      expect(setSpy.mock.calls.length).toBe(callsBefore)
      expect(wrapper.html()).not.toContain('尝试次数过多')
      const btn = _findLoginButton(wrapper)
      expect(btn!.attributes('disabled')).toBeUndefined()
    })

    it('401 shows "用户名或密码错误" and does NOT show 429 warning', async () => {
      vi.mocked(authApi.login).mockRejectedValue(
        new authApi.AuthApiError('用户名或密码错误', 401, 'invalid_credentials')
      )
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const html = wrapper.html()
      expect(html).toContain('用户名或密码错误')
      expect(html).not.toContain('尝试次数过多')

      const btn = _findLoginButton(wrapper)
      expect(btn!.attributes('disabled')).toBeUndefined()
    })

    it('network error (TypeError) is NOT treated as 429', async () => {
      vi.mocked(authApi.login).mockRejectedValue(new TypeError('NetworkError'))
      const wrapper = await _mountLoginView()
      _fillUsernamePassword(wrapper, 'admin', 'wrong-pw-1234')
      await wrapper.find('form').trigger('submit.prevent')
      await _flush()
      await nextTick()

      const html = wrapper.html()
      expect(html).not.toContain('尝试次数过多')
      const btn = _findLoginButton(wrapper)
      expect(btn!.attributes('disabled')).toBeUndefined()
    })
  })
})
