/**
 * 热点 Pinia Store
 *
 * 管理：列表项、详情、加载/错误状态、分页、筛选、排序、活动请求。
 * - 快速连续筛选时取消旧请求（activeRequestController），旧结果不覆盖新结果。
 * - 筛选/排序/分页变更后重新拉取。
 * - 详情失败不清空列表。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  HotspotAbortError,
  HotspotApiError,
  fetchHotspotDetail,
  fetchHotspots,
} from '@/api/hotspots'
import type {
  HotspotDetailWithSources,
  HotspotListItem,
  HotspotQueryParams,
  HotspotSortField,
  SortOrder,
  VerificationStatus,
} from '@/types/hotspot'

export interface HotspotFilters {
  search: string
  verification_status: VerificationStatus | null
  min_relevance: number | null
  min_confidence: number | null
  min_heat: number | null
  min_priority: number | null
  official_only: boolean
  min_source_count: number | null
  published_from: string | null
  published_to: string | null
}

function createDefaultFilters(): HotspotFilters {
  return {
    search: '',
    verification_status: null,
    min_relevance: null,
    min_confidence: null,
    min_heat: null,
    min_priority: null,
    official_only: false,
    min_source_count: null,
    published_from: null,
    published_to: null,
  }
}

export const useHotspotsStore = defineStore('hotspots', () => {
  // --- 列表状态 ---
  const items = ref<HotspotListItem[]>([])
  const loading = ref(false)
  const error = ref<string>('')

  // --- 详情状态 ---
  const selectedHotspot = ref<HotspotDetailWithSources | null>(null)
  const detailLoading = ref(false)
  const detailError = ref<string>('')

  // --- 分页 ---
  const page = ref(1)
  const pageSize = ref(20)
  const total = ref(0)
  const totalPages = ref(0)

  // --- 筛选 ---
  const filters = ref<HotspotFilters>(createDefaultFilters())

  // --- 排序 ---
  const sortBy = ref<HotspotSortField>('priority')
  const sortOrder = ref<SortOrder>('desc')

  // --- 活动请求控制 ---
  // 当前列表请求的 controller，用于在新请求发出时取消旧请求
  let activeListController: AbortController | null = null
  // 用于识别请求新鲜度：仅最后一次发出的请求的结果会被采纳
  let lastListRequestId = 0

  // 记录最近一次成功拉取的响应里，是否有任何筛选条件（用于区分空状态类型）
  const hasActiveFilters = computed(() => {
    const f = filters.value
    return Boolean(
      f.search ||
        f.verification_status ||
        f.min_relevance !== null ||
        f.min_confidence !== null ||
        f.min_heat !== null ||
        f.min_priority !== null ||
        f.official_only ||
        f.min_source_count !== null ||
        f.published_from ||
        f.published_to,
    )
  })

  /**
   * 将当前 store 状态组装为 API 查询参数（仅包含有效值）。
   */
  function buildParams(): HotspotQueryParams {
    const f = filters.value
    const params: HotspotQueryParams = {
      page: page.value,
      page_size: pageSize.value,
      sort_by: sortBy.value,
      sort_order: sortOrder.value,
    }
    const trimmed = f.search.trim()
    if (trimmed) params.search = trimmed
    if (f.verification_status) params.verification_status = f.verification_status
    if (f.min_relevance !== null) params.min_relevance = f.min_relevance
    if (f.min_confidence !== null) params.min_confidence = f.min_confidence
    if (f.min_heat !== null) params.min_heat = f.min_heat
    if (f.min_priority !== null) params.min_priority = f.min_priority
    if (f.official_only) params.official_only = true
    if (f.min_source_count !== null) params.min_source_count = f.min_source_count
    if (f.published_from) params.published_from = f.published_from
    if (f.published_to) params.published_to = f.published_to
    return params
  }

  /**
   * 加载热点列表。可选 options.resetPage 在筛选/排序变更后回到第 1 页。
   */
  async function loadList(options: { resetPage?: boolean } = {}): Promise<void> {
    if (options.resetPage) {
      page.value = 1
    }

    // 取消上一次未完成的列表请求
    if (activeListController) {
      activeListController.abort()
    }
    const controller = new AbortController()
    activeListController = controller
    const requestId = ++lastListRequestId

    loading.value = true
    error.value = ''

    try {
      const data = await fetchHotspots(buildParams(), controller.signal)
      // 仅最后一次发出的请求的结果会被采纳，防止旧结果覆盖新结果
      if (requestId !== lastListRequestId) return

      items.value = data.items
      total.value = data.total
      totalPages.value = data.total_pages

      // 筛选后总页数减少时纠正当前页
      if (totalPages.value > 0 && page.value > totalPages.value) {
        page.value = totalPages.value
      }
    } catch (err) {
      if (err instanceof HotspotAbortError) {
        // 被取消：不修改状态
        return
      }
      if (requestId !== lastListRequestId) return
      if (err instanceof HotspotApiError) {
        error.value = err.message
      } else {
        error.value = '加载热点列表失败，请稍后重试'
      }
    } finally {
      if (requestId === lastListRequestId) {
        loading.value = false
        if (activeListController === controller) {
          activeListController = null
        }
      }
    }
  }

  /**
   * 加载热点详情。详情失败不清空列表。
   */
  async function loadDetail(hotspotId: string): Promise<void> {
    detailLoading.value = true
    detailError.value = ''
    selectedHotspot.value = null

    try {
      selectedHotspot.value = await fetchHotspotDetail(hotspotId)
    } catch (err) {
      if (err instanceof HotspotAbortError) return
      if (err instanceof HotspotApiError) {
        detailError.value = err.message
      } else {
        detailError.value = '加载热点详情失败，请稍后重试'
      }
    } finally {
      detailLoading.value = false
    }
  }

  function clearSelectedHotspot(): void {
    selectedHotspot.value = null
    detailError.value = ''
  }

  // --- 筛选操作 ---
  function updateFilters(patch: Partial<HotspotFilters>): void {
    filters.value = { ...filters.value, ...patch }
  }

  function resetFilters(): void {
    filters.value = createDefaultFilters()
  }

  // --- 排序操作 ---
  function updateSort(field: HotspotSortField, order: SortOrder): void {
    sortBy.value = field
    sortOrder.value = order
  }

  // --- 分页操作 ---
  function setPage(nextPage: number): void {
    page.value = nextPage
  }

  function setPageSize(nextSize: number): void {
    pageSize.value = nextSize
    page.value = 1
  }

  // 取消任何进行中的请求（组件卸载时调用）
  function cancelActiveRequests(): void {
    if (activeListController) {
      activeListController.abort()
      activeListController = null
    }
  }

  return {
    // 列表
    items,
    loading,
    error,
    // 详情
    selectedHotspot,
    detailLoading,
    detailError,
    // 分页
    page,
    pageSize,
    total,
    totalPages,
    // 筛选与排序
    filters,
    sortBy,
    sortOrder,
    hasActiveFilters,
    // actions
    loadList,
    loadDetail,
    clearSelectedHotspot,
    updateFilters,
    resetFilters,
    updateSort,
    setPage,
    setPageSize,
    cancelActiveRequests,
  }
})
