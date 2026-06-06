import { defineStore } from 'pinia'
import { ref } from 'vue'
import { fetchHealth, type HealthResponse } from '@/api/health'

export type ConnectionStatus = 'loading' | 'connected' | 'disconnected'

export const useHealthStore = defineStore('health', () => {
  const status = ref<ConnectionStatus>('loading')
  const healthData = ref<HealthResponse | null>(null)
  const lastError = ref<string>('')

  async function checkHealth() {
    status.value = 'loading'
    try {
      healthData.value = await fetchHealth()
      status.value = 'connected'
      lastError.value = ''
    } catch (err) {
      status.value = 'disconnected'
      healthData.value = null
      lastError.value = err instanceof Error ? err.message : 'Unknown error'
    }
  }

  return { status, healthData, lastError, checkHealth }
})
