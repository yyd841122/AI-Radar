/**
 * AI Hot Radar - 统一 401 拦截总线
 *
 * 所有 API 客户端在收到 401 时，通过该总线发布事件；
 * auth store 订阅事件后清理状态 + 跳转到 /login。
 *
 * 这样不需要改所有 fetch 调用点，也避免每个 store 各自实现清理逻辑。
 */

export type AuthUnauthorizedReason = 'expired' | 'invalid' | 'unauthenticated' | 'unknown'

export interface AuthUnauthorizedEvent {
  reason: AuthUnauthorizedReason
  source: string // 哪个 API client 触发（便于调试）
  url?: string
}

type Listener = (event: AuthUnauthorizedEvent) => void

const listeners = new Set<Listener>()

export function onAuthUnauthorized(listener: Listener): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function emitAuthUnauthorized(event: AuthUnauthorizedEvent): void {
  for (const listener of listeners) {
    try {
      listener(event)
    } catch {
      // 防御性：监听器异常不应影响其他监听器
    }
  }
}

/** 用于 fetch 包装层的辅助：判断一个 status 是不是 401 */
export function isUnauthorizedStatus(status: number): boolean {
  return status === 401
}
