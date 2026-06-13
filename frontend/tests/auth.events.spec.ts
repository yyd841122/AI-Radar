/**
 * AI Hot Radar - Auth Events / 401 Interception Tests
 *
 * 验证：所有受保护 API 收到 401 时，统一通过 authEvents 总线发布事件，
 * auth store 订阅后清理状态。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'

import { emitAuthUnauthorized, onAuthUnauthorized, isUnauthorizedStatus } from '@/utils/authEvents'

describe('auth events bus', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('isUnauthorizedStatus detects 401', () => {
    expect(isUnauthorizedStatus(401)).toBe(true)
    expect(isUnauthorizedStatus(200)).toBe(false)
    expect(isUnauthorizedStatus(403)).toBe(false)
  })

  it('emitAuthUnauthorized invokes listeners', () => {
    const listener = vi.fn()
    const off = onAuthUnauthorized(listener)
    emitAuthUnauthorized({ reason: 'expired', source: 'test' })
    expect(listener).toHaveBeenCalledTimes(1)
    expect(listener).toHaveBeenCalledWith({ reason: 'expired', source: 'test' })
    off()
  })

  it('off unsubscribe works', () => {
    const listener = vi.fn()
    const off = onAuthUnauthorized(listener)
    off()
    emitAuthUnauthorized({ reason: 'expired', source: 'test' })
    expect(listener).not.toHaveBeenCalled()
  })

  it('listener exceptions do not break other listeners', () => {
    const l1 = vi.fn(() => { throw new Error('boom') })
    const l2 = vi.fn()
    onAuthUnauthorized(l1)
    onAuthUnauthorized(l2)
    emitAuthUnauthorized({ reason: 'expired', source: 'test' })
    expect(l2).toHaveBeenCalledTimes(1)
  })
})
