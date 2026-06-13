/**
 * AI Hot Radar - T030.3 登录页空白回归测试
 *
 * 该测试覆盖以下场景：
 * 1. 未登录访问 /sources 跳转到 /login?redirect=/sources；
 * 2. LoginView 渲染时能正确显示用户名 / 密码 / 登录按钮（关键 UI 元素）；
 * 3. /api/auth/me 返回 401 时页面不挂起（auth store 状态能收敛到 unauthenticated）；
 * 4. 不出现重定向循环。
 *
 * 这些测试同时也是 T030.3 修复根因的回归用例：
 * App.vue 不应在 setup 顶层直接调用 useMessage()（naive-ui 要求在
 * <n-message-provider /> 子树内调用，否则会抛错并导致整页不挂载，
 * 表现为 #app 为空、LoginView 不显示）。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { NMessageProvider } from 'naive-ui'

import * as authApi from '@/api/auth'

// Mock auth API（必须在 import router 之前）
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

// 复用真实 router（与 auth.router.spec.ts 同样的导入方式）
import router from '@/router'
import { useAuthStore } from '@/stores/auth'

async function _flush(): Promise<void> {
  await Promise.resolve()
  await Promise.resolve()
  await new Promise((r) => setTimeout(r, 0))
  await nextTick()
}

describe('T030.3 login page blank fix', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    sessionStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('redirects /sources -> /login?redirect=/sources when fetchMe returns null (401)', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/sources')
    await _flush()

    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/sources')
  })

  it('LoginView exposes username, password, and submit button UI elements', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/login?redirect=/sources')
    await _flush()

    const LoginView = (await import('@/views/LoginView.vue')).default
    // 真实运行时 LoginView 通过 router-view 渲染，父链中是 <n-message-provider>。
    // 单测中显式提供该 provider 以模拟上下文。
    const LoginWithProvider = {
      components: { LoginView, NMessageProvider },
      template: '<n-message-provider><login-view /></n-message-provider>',
    }
    const wrapper = mount(LoginWithProvider, {
      global: {
        plugins: [router],
      },
    })
    await nextTick()

    // 关键 UI 元素（基于渲染后的 HTML 文本与 input 数量断言，
    // 避免对 naive-ui 内部结构产生不必要耦合）：
    const html = wrapper.html()
    expect(html).toContain('用户名')
    expect(html).toContain('密码')
    expect(html).toContain('登录')
    // 至少 2 个 input 元素（用户名 / 密码）
    const inputs = wrapper.findAll('input')
    expect(inputs.length).toBeGreaterThanOrEqual(2)
    // 至少 1 个 button 元素（登录按钮）
    const buttons = wrapper.findAll('button')
    expect(buttons.length).toBeGreaterThanOrEqual(1)
  })

  it('does not produce a redirect loop when visiting /login while unauthenticated', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)

    await router.push('/login')
    await _flush()

    expect(router.currentRoute.value.name).toBe('login')
    // 不应在 query 中再加 redirect
    expect(router.currentRoute.value.query.redirect).toBeUndefined()
  })

  it('auth store converges to unauthenticated after fetchMe returns null (no hang)', async () => {
    vi.mocked(authApi.fetchMe).mockResolvedValue(null)
    const authStore = useAuthStore()

    await router.push('/sources')
    await _flush()

    // 关键：auth store 状态已收敛，未登录、不在 loading / idle
    expect(authStore.status).toBe('unauthenticated')
    expect(authStore.isRestoring).toBe(false)
    expect(authStore.isAuthenticated).toBe(false)
  })

  it('App.vue no longer calls useMessage() at setup top-level (regression check)', async () => {
    // 该测试通过静态扫描保证 App.vue 在 setup 顶层（去除 import 与注释后）
    // 不再出现 useMessage(，防止因 useMessage 抛错导致 <n-message-provider />
    // 子树不挂载、#app 为空。
    const fs = await import('node:fs/promises')
    const path = await import('node:path')
    const appVuePath = path.join(process.cwd(), 'src', 'App.vue')
    const source = await fs.readFile(appVuePath, 'utf-8')

    const scriptMatch = source.match(/<script setup[^>]*>([\s\S]*?)<\/script>/)
    expect(scriptMatch).not.toBeNull()
    if (!scriptMatch) return
    const scriptBody = scriptMatch[1]

    const codeLines = scriptBody.split('\n')
    const withoutImportsAndComments = codeLines
      .filter((line) => !/^\s*import\b/.test(line))
      .filter((line) => !/^\s*(?:\/\/|\*|\/\*)/.test(line))
      .join('\n')

    expect(withoutImportsAndComments).not.toMatch(/\buseMessage\s*\(/)
  })
})
