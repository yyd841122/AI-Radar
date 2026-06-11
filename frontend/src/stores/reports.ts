/**
 * 报告 Pinia Store
 *
 * 管理：列表项、详情、加载/错误状态、分页、筛选、活动请求。
 * - 快速连续筛选时取消旧请求（activeRequestController），旧结果不覆盖新结果。
 * - 筛选/分页变更后重新拉取。
 * - 详情失败不清空列表。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  ReportAbortError,
  ReportApiError,
  fetchReportDetail,
  fetchReports,
} from '@/api/reports'
import type {
  ReportDetail,
  ReportListItem,
  ReportQueryParams,
  ReportType,
} from '@/types/report'

export interface ReportFilters {
  subscription_id: string | null
  report_type: ReportType | null
  window_start: string | null
  window_end: string | null
}

function createDefaultFilters(): ReportFilters {
  return {
    subscription_id: null,
    report_type: null,
    window_start: null,
    window_end: null,
  }
}

export const useReportsStore = defineStore('reports', () => {
  // --- 列表状态 ---
  const items = ref<ReportListItem[]>([])
  const loading = ref(false)
  const error = ref<string>('')

  // --- 详情状态 ---
  const selectedReport = ref<ReportDetail | null>(null)
  const detailLoading = ref(false)
  const detailError = ref<string>('')

  // --- 分页 ---
  const page = ref(1)
  const pageSize = ref(20)
  const total = ref(0)
  const totalPages = computed(() => {
    if (total.value === 0) return 0
    return Math.ceil(total.value / pageSize.value)
  })

  // --- 筛选 ---
  const filters = ref<ReportFilters>(createDefaultFilters())

  // --- 活动请求控制 ---
  let activeListController: AbortController | null = null
  let lastListRequestId = 0

  // 记录最近一次成功拉取的响应里，是否有任何筛选条件（用于区分空状态类型）
  const hasActiveFilters = computed(() => {
    const f = filters.value
    return Boolean(f.subscription_id || f.report_type || f.window_start || f.window_end)
  })

  /**
   * 将当前 store 状态组装为 API 查询参数（仅包含有效值）。
   */
  function buildParams(): ReportQueryParams {
    const f = filters.value
    const params: ReportQueryParams = {
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    }
    if (f.subscription_id) params.subscription_id = f.subscription_id
    if (f.report_type) params.report_type = f.report_type
    if (f.window_start) params.window_start = f.window_start
    if (f.window_end) params.window_end = f.window_end
    return params
  }

  /**
   * 加载报告列表。可选 options.resetPage 在筛选/分页变更后回到第 1 页。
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
      const data = await fetchReports(buildParams(), controller.signal)
      // 仅最后一次发出的请求的结果会被采纳，防止旧结果覆盖新结果
      if (requestId !== lastListRequestId) return

      items.value = data.items
      total.value = data.total

      // 筛选后总页数减少时纠正当前页
      if (totalPages.value > 0 && page.value > totalPages.value) {
        page.value = totalPages.value
      }
    } catch (err) {
      if (err instanceof ReportAbortError) {
        // 被取消：不修改状态
        return
      }
      if (requestId !== lastListRequestId) return
      if (err instanceof ReportApiError) {
        error.value = err.message
      } else {
        error.value = '加载报告列表失败，请稍后重试'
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
   * 加载报告详情。详情失败不清空列表。
   */
  async function loadDetail(reportId: string): Promise<void> {
    detailLoading.value = true
    detailError.value = ''
    selectedReport.value = null

    try {
      selectedReport.value = await fetchReportDetail(reportId)
    } catch (err) {
      if (err instanceof ReportAbortError) return
      if (err instanceof ReportApiError) {
        detailError.value = err.message
      } else {
        detailError.value = '加载报告详情失败，请稍后重试'
      }
    } finally {
      detailLoading.value = false
    }
  }

  function clearSelectedReport(): void {
    selectedReport.value = null
    detailError.value = ''
  }

  // --- 筛选操作 ---
  function updateFilters(patch: Partial<ReportFilters>): void {
    filters.value = { ...filters.value, ...patch }
  }

  function resetFilters(): void {
    filters.value = createDefaultFilters()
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
    selectedReport,
    detailLoading,
    detailError,
    // 分页
    page,
    pageSize,
    total,
    totalPages,
    // 筛选
    filters,
    hasActiveFilters,
    // actions
    loadList,
    loadDetail,
    clearSelectedReport,
    updateFilters,
    resetFilters,
    setPage,
    setPageSize,
    cancelActiveRequests,
  }
})