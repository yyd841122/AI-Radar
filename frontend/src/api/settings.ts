const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

export interface FeishuConfigMasked {
  enabled: boolean
  webhook_url: string
  webhook_secret_masked: string
  timeout_seconds: number
  max_retries: number
}

export interface EmailConfigMasked {
  enabled: boolean
  host: string
  port: number
  username: string
  password_masked: string
  from_email: string
  from_name: string
  use_tls: boolean
  timeout_seconds: number
}

export interface DailyReportConfig {
  enabled: boolean
  send_time: string
  feishu_enabled: boolean
  email_enabled: boolean
  send_empty_report: boolean
}

export interface NotificationSettingsResponse {
  feishu: FeishuConfigMasked
  email: EmailConfigMasked
  daily_report: DailyReportConfig
}

export interface FeishuConfigInput {
  enabled: boolean
  webhook_url: string
  webhook_secret: string
  timeout_seconds: number
  max_retries: number
}

export interface EmailConfigInput {
  enabled: boolean
  host: string
  port: number
  username: string
  password: string
  from_email: string
  from_name: string
  use_tls: boolean
  timeout_seconds: number
}

export interface DailyReportConfigInput {
  enabled: boolean
  send_time: string
  feishu_enabled: boolean
  email_enabled: boolean
  send_empty_report: boolean
}

export interface NotificationSettingsUpdateRequest {
  feishu?: FeishuConfigInput | null
  email?: EmailConfigInput | null
  daily_report?: DailyReportConfigInput | null
}

export class SettingsApiError extends Error {
  constructor(
    message: string,
    public statusCode?: number
  ) {
    super(message)
    this.name = 'SettingsApiError'
  }
}

export async function fetchNotificationSettings(): Promise<NotificationSettingsResponse> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 10000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/settings/notifications`, {
      signal: controller.signal,
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      throw new SettingsApiError(`HTTP ${response.status}`, response.status)
    }

    const data: unknown = await response.json()
    return data as NotificationSettingsResponse
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof SettingsApiError) throw err
    if (err instanceof Error && err.name === 'AbortError') {
      throw new SettingsApiError('请求超时')
    }
    throw new SettingsApiError(err instanceof Error ? err.message : '获取通知配置失败')
  }
}

export async function updateNotificationSettings(
  request: NotificationSettingsUpdateRequest
): Promise<NotificationSettingsResponse> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 15000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/settings/notifications`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
      signal: controller.signal,
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      const message = errorData.detail || `HTTP ${response.status}`
      throw new SettingsApiError(message, response.status)
    }

    const data: unknown = await response.json()
    return data as NotificationSettingsResponse
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof SettingsApiError) throw err
    if (err instanceof Error && err.name === 'AbortError') {
      throw new SettingsApiError('请求超时')
    }
    throw new SettingsApiError(err instanceof Error ? err.message : '更新通知配置失败')
  }
}