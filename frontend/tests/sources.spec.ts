/**
 * AI Hot Radar - Sources Store Tests
 */

import { setActivePinia, createPinia } from 'pinia'
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest'
import { useSourcesStore } from '@/stores/sources'
import * as sourcesApi from '@/api/sources'

// Mock API functions
vi.mock('@/api/sources', () => ({
  fetchDataSources: vi.fn(),
  fetchDataSource: vi.fn(),
  createDataSource: vi.fn(),
  updateDataSource: vi.fn(),
  toggleDataSource: vi.fn(),
  deleteDataSource: vi.fn(),
  DataSourceApiError: class DataSourceApiError extends Error {
    constructor(message: string, public statusCode?: number) {
      super(message)
      this.name = 'DataSourceApiError'
    }
  },
}))

describe('useSourcesStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  describe('loadSources', () => {
    it('should load sources successfully', async () => {
      const mockResponse = {
        items: [
          {
            id: '1',
            code: 'rss',
            name: 'Test RSS',
            source_type: 'news' as const,
            enabled: true,
            trust_level: 50,
            requires_api_key: false,
            has_api_key_configured: false,
            configuration_summary: '1 个 Feed',
            health_status: 'healthy' as const,
            last_success_at: '2026-06-12T10:00:00Z',
            last_failure_at: null,
          },
        ],
        total: 1,
      }

      vi.mocked(sourcesApi.fetchDataSources).mockResolvedValue(mockResponse)

      const store = useSourcesStore()
      await store.loadSources()

      expect(store.sources).toHaveLength(1)
      expect(store.total).toBe(1)
      expect(store.status).toBe('idle')
      expect(store.error).toBe('')
    })

    it('should handle load error', async () => {
      vi.mocked(sourcesApi.fetchDataSources).mockRejectedValue(
        new sourcesApi.DataSourceApiError('加载失败', 500)
      )

      const store = useSourcesStore()
      await store.loadSources()

      expect(store.status).toBe('error')
      expect(store.error).toBe('加载失败')
    })
  })

  describe('addSource', () => {
    it('should create source successfully', async () => {
      const newSource = {
        id: '2',
        code: 'rss',
        name: 'New RSS',
        source_type: 'news' as const,
        enabled: true,
        trust_level: 50,
        requires_api_key: false,
        configuration: { feed_urls: ['https://example.com/feed.xml'] },
        health_status: null,
        last_success_at: null,
        last_failure_at: null,
        created_at: '2026-06-12T10:00:00Z',
        updated_at: '2026-06-12T10:00:00Z',
      }

      vi.mocked(sourcesApi.createDataSource).mockResolvedValue(newSource)

      const store = useSourcesStore()
      const result = await store.addSource({
        code: 'rss',
        name: 'New RSS',
        source_type: 'news',
        enabled: true,
      })

      expect(store.sources).toHaveLength(1)
      expect(store.total).toBe(1)
      expect(result.name).toBe('New RSS')
    })

    it('should handle create error', async () => {
      vi.mocked(sourcesApi.createDataSource).mockRejectedValue(
        new sourcesApi.DataSourceApiError('创建失败', 400)
      )

      const store = useSourcesStore()
      await expect(
        store.addSource({
          code: 'rss',
          name: 'Test',
          source_type: 'news',
          enabled: true,
        })
      ).rejects.toThrow()

      expect(store.saveError).toBe('创建失败')
    })
  })

  describe('toggleSource', () => {
    it('should toggle source enabled status', async () => {
      const store = useSourcesStore()
      store.sources = [
        {
          id: '1',
          code: 'rss',
          name: 'Test',
          source_type: 'news' as const,
          enabled: true,
          trust_level: 50,
          requires_api_key: false,
          has_api_key_configured: false,
          configuration_summary: '',
          health_status: null,
          last_success_at: null,
          last_failure_at: null,
        },
      ]

      const updatedSource = {
        id: '1',
        code: 'rss',
        name: 'Test',
        source_type: 'news' as const,
        enabled: false,
        trust_level: 50,
        requires_api_key: false,
        configuration: null,
        health_status: null,
        last_success_at: null,
        last_failure_at: null,
        created_at: '2026-06-12T10:00:00Z',
        updated_at: '2026-06-12T10:00:00Z',
      }

      vi.mocked(sourcesApi.toggleDataSource).mockResolvedValue(updatedSource)

      await store.toggleSource('1', false)

      expect(store.sources[0].enabled).toBe(false)
    })
  })

  describe('removeSource', () => {
    it('should remove source successfully', async () => {
      const store = useSourcesStore()
      store.sources = [
        {
          id: '1',
          code: 'rss',
          name: 'Test',
          source_type: 'news' as const,
          enabled: true,
          trust_level: 50,
          requires_api_key: false,
          has_api_key_configured: false,
          configuration_summary: '',
          health_status: null,
          last_success_at: null,
          last_failure_at: null,
        },
      ]
      store.total = 1

      vi.mocked(sourcesApi.deleteDataSource).mockResolvedValue()

      await store.removeSource('1')

      expect(store.sources).toHaveLength(0)
      expect(store.total).toBe(0)
    })
  })

  describe('failure paths must not produce fake state', () => {
    it('addSource: API failure does not insert temporary object', async () => {
      const store = useSourcesStore()
      store.sources = []
      store.total = 0

      vi.mocked(sourcesApi.createDataSource).mockRejectedValue(
        new sourcesApi.DataSourceApiError('后端拒绝创建', 400)
      )

      await expect(
        store.addSource({
          code: 'rss',
          name: 'Fake',
          source_type: 'news',
          enabled: true,
        })
      ).rejects.toThrow()

      // 关键断言：失败时 store 中没有假数据
      expect(store.sources).toHaveLength(0)
      expect(store.total).toBe(0)
      expect(store.saveError).toBe('后端拒绝创建')
      expect(store.status).toBe('error')
    })

    it('editSource: API failure keeps original name', async () => {
      const store = useSourcesStore()
      store.sources = [
        {
          id: '1',
          code: 'rss',
          name: 'Original',
          source_type: 'news' as const,
          enabled: true,
          trust_level: 50,
          requires_api_key: false,
          has_api_key_configured: false,
          configuration_summary: '',
          health_status: null,
          last_success_at: null,
          last_failure_at: null,
        },
      ]

      vi.mocked(sourcesApi.updateDataSource).mockRejectedValue(
        new sourcesApi.DataSourceApiError('后端拒绝更新', 400)
      )

      await expect(
        store.editSource('1', { name: 'Fake Update' })
      ).rejects.toThrow()

      // 关键断言：失败时原 name 不被覆盖
      expect(store.sources[0].name).toBe('Original')
      expect(store.saveError).toBe('后端拒绝更新')
    })

    it('toggleSource: API failure reverts enabled state', async () => {
      const store = useSourcesStore()
      store.sources = [
        {
          id: '1',
          code: 'rss',
          name: 'Test',
          source_type: 'news' as const,
          enabled: true,
          trust_level: 50,
          requires_api_key: false,
          has_api_key_configured: false,
          configuration_summary: '',
          health_status: null,
          last_success_at: null,
          last_failure_at: null,
        },
      ]

      vi.mocked(sourcesApi.toggleDataSource).mockRejectedValue(
        new sourcesApi.DataSourceApiError('后端拒绝切换', 500)
      )

      await expect(store.toggleSource('1', false)).rejects.toThrow()

      // 关键断言：失败时 enabled 不变
      expect(store.sources[0].enabled).toBe(true)
      expect(store.saveError).toBe('后端拒绝切换')
    })

    it('removeSource: API failure keeps item in list', async () => {
      const store = useSourcesStore()
      store.sources = [
        {
          id: '1',
          code: 'rss',
          name: 'Test',
          source_type: 'news' as const,
          enabled: true,
          trust_level: 50,
          requires_api_key: false,
          has_api_key_configured: false,
          configuration_summary: '',
          health_status: null,
          last_success_at: null,
          last_failure_at: null,
        },
      ]
      store.total = 1

      vi.mocked(sourcesApi.deleteDataSource).mockRejectedValue(
        new sourcesApi.DataSourceApiError('后端拒绝删除', 409)
      )

      await expect(store.removeSource('1')).rejects.toThrow()

      // 关键断言：失败时记录仍存在
      expect(store.sources).toHaveLength(1)
      expect(store.total).toBe(1)
      expect(store.deleteError).toBe('后端拒绝删除')
    })
  })

  describe('clearError', () => {
    it('should clear all errors', () => {
      const store = useSourcesStore()
      store.error = 'Test error'
      store.saveError = 'Save error'
      store.deleteError = 'Delete error'
      store.status = 'error'

      store.clearError()

      expect(store.error).toBe('')
      expect(store.saveError).toBe('')
      expect(store.deleteError).toBe('')
      expect(store.status).toBe('idle')
    })
  })

  describe('reset', () => {
    it('should reset all state', () => {
      const store = useSourcesStore()
      store.status = 'loading'
      store.sources = [{ id: '1' } as any]
      store.total = 1
      store.currentSource = { id: '1' } as any
      store.error = 'Error'
      store.saveError = 'Save error'
      store.deleteError = 'Delete error'

      store.reset()

      expect(store.status).toBe('idle')
      expect(store.sources).toEqual([])
      expect(store.total).toBe(0)
      expect(store.currentSource).toBeNull()
      expect(store.error).toBe('')
      expect(store.saveError).toBe('')
      expect(store.deleteError).toBe('')
    })
  })
})