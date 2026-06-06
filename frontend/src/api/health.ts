const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

export interface HealthResponse {
  status: string
  service: string
  version: string
  environment: string
}

export async function fetchHealth(): Promise<HealthResponse> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 5000)

  try {
    const response = await fetch(`${API_BASE_URL}/api/health`, {
      signal: controller.signal,
    })

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }

    const data: unknown = await response.json()

    if (
      typeof data === 'object' &&
      data !== null &&
      'status' in data &&
      'service' in data
    ) {
      return data as HealthResponse
    }

    throw new Error('Invalid response format')
  } finally {
    clearTimeout(timeoutId)
  }
}
