import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  fetchNotificationSettings,
  updateNotificationSettings,
  type NotificationSettingsResponse,
  type NotificationSettingsUpdateRequest,
  SettingsApiError,
} from '@/api/settings'

export type SettingsStatus = 'idle' | 'loading' | 'saving' | 'success' | 'error'

export const useSettingsStore = defineStore('settings', () => {
  //状态
  const status = ref<SettingsStatus>('idle')
  const settings = ref<NotificationSettingsResponse | null>(null)
  const error = ref<string>('')
  const saveError = ref<string>('')

  // 加载配置
  async function loadSettings() {
    status.value = 'loading'
    error.value = ''

    try {
      settings.value = await fetchNotificationSettings()
      status.value = 'idle'
    } catch (err) {
      status.value = 'error'
      error.value = err instanceof SettingsApiError ? err.message : '加载配置失败'
    }
  }

  // 保存配置
  async function saveSettings(request: NotificationSettingsUpdateRequest) {
    status.value = 'saving'
    saveError.value = ''

    try {
      settings.value = await updateNotificationSettings(request)
      status.value = 'success'
      // 3秒后清除成功状态
      setTimeout(() => {
        if (status.value === 'success') {
          status.value = 'idle'
        }
      }, 3000)
    } catch (err) {
      status.value = 'error'
      saveError.value = err instanceof SettingsApiError ? err.message : '保存配置失败'
      throw err
    }
  }

  // 清除错误
  function clearError() {
    error.value = ''
    saveError.value = ''
    if (status.value === 'error') {
      status.value = 'idle'
    }
  }

  // 重置状态
  function reset() {
    status.value = 'idle'
    settings.value = null
    error.value = ''
    saveError.value = ''
  }

  return {
    status,
    settings,
    error,
    saveError,
    loadSettings,
    saveSettings,
    clearError,
    reset,
  }
})