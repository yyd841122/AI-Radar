/**
 * 订阅 Pinia Store
 *
 * 管理：订阅列表、加载/错误状态、分页、筛选、排序、活动请求、扫描状态。
 * - 快速连续操作时取消旧请求。
 * - 启停、删除操作失败时恢复正确状态。
 * - 不使用原生 alert 作为主要反馈。
 * - 支持手动触发扫描和状态轮询。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  SubscriptionAbortError,
  SubscriptionApiError,
  deleteSubscription as apiDeleteSubscription,
  enableSubscription as apiEnableSubscription,
  disableSubscription as apiDisableSubscription,
  fetchSubscription as apiFetchSubscription,
  fetchSubscriptions as apiFetchSubscriptions,
  updateSubscription as apiUpdateSubscription,
  createSubscription as apiCreateSubscription,
} from '@/api/subscriptions'
import {
  pollScanStatus,
  triggerManualScan,
  type ScanRunResponse,
} from '@/api/scan'
import type {
  Subscription,
  SubscriptionCreateRequest,
  SubscriptionQueryParams,
  SubscriptionUpdateRequest,
} from '@/types/subscription'
import { getDefaultSubscriptionForm } from '@/types/subscription'

export type SubscriptionsStatus = 'idle' | 'loading' | 'saving' | 'deleting' | 'error'
export type FormMode = 'create' | 'edit'

export interface SubscriptionFormData extends SubscriptionCreateRequest {
  // 表单专用字段
  include_keywords_text: string
  exclude_keywords_text: string
  content_languages_text: string
}

function getDefaultFormData(): SubscriptionFormData {
  const defaults = getDefaultSubscriptionForm()
  return {
    ...defaults,
    include_keywords_text: '',
    exclude_keywords_text: '',
    content_languages_text: '',
  }
}

export const useSubscriptionsStore = defineStore('subscriptions', () => {
  // --- 列表状态 ---
  const items = ref<Subscription[]>([])
  const loading = ref(false)
  const error = ref<string>('')

  // --- 分页 ---
  const page = ref(1)
  const pageSize = ref(20)
  const total = ref(0)
  const totalPages = ref(0)

  // --- 筛选 ---
  const search = ref('')
  const filterEnabled = ref<boolean | null>(null)
  const filterMonitoringMode = ref<string | null>(null)

  // --- 排序 ---
  const sortBy = ref('created_at')
  const sortOrder = ref<'asc' | 'desc'>('desc')

  // --- 表单状态 ---
  const formVisible = ref(false)
  const formMode = ref<FormMode>('create')
  const formData = ref<SubscriptionFormData>(getDefaultFormData())
  const formSaving = ref(false)
  const formError = ref<string>('')
  const editingSubscriptionId = ref<string | null>(null)

  // --- 删除确认 ---
  const deleteConfirmVisible = ref(false)
  const deletingSubscriptionId = ref<string | null>(null)
  const deletingSubscriptionName = ref('')

  // --- 扫描状态 ---
  // 正在扫描的订阅 ID 集合
  const scanningSubscriptions = ref<Set<string>>(new Set())
  // 扫描结果缓存（subscription_id -> 最新结果）
  const scanResults = ref<Map<string, ScanRunResponse>>(new Map())
  // 扫描轮询 AbortController
  let pollingControllers = ref<Map<string, AbortController>>(new Map())

  // --- 活动请求控制 ---
  let activeListController: AbortController | null = null
  let lastListRequestId = 0

  // --- 计算属性 ---
  const hasSubscriptions = computed(() => items.value.length > 0)
  const isLoading = computed(() => loading.value)
  const isFormSaving = computed(() => formSaving.value)

  // --- 请求参数构建 ---
  function buildParams(): SubscriptionQueryParams {
    const params: SubscriptionQueryParams = {
      page: page.value,
      page_size: pageSize.value,
      sort_by: sortBy.value,
      sort_order: sortOrder.value,
    }
    if (search.value.trim()) {
      params.search = search.value.trim()
    }
    if (filterEnabled.value !== null) {
      params.enabled = filterEnabled.value
    }
    if (filterMonitoringMode.value) {
      params.monitoring_mode = filterMonitoringMode.value as 'exact_monitoring' | 'domain_discovery'
    }
    return params
  }

  // --- 加载列表 ---
  async function loadList(options: { resetPage?: boolean } = {}): Promise<void> {
    if (options.resetPage) {
      page.value = 1
    }

    if (activeListController) {
      activeListController.abort()
    }
    const controller = new AbortController()
    activeListController = controller
    const requestId = ++lastListRequestId

    loading.value = true
    error.value = ''

    try {
      const data = await apiFetchSubscriptions(buildParams(), controller.signal)
      if (requestId !== lastListRequestId) return

      items.value = data.items
      total.value = data.total
      totalPages.value = data.total_pages

      if (totalPages.value > 0 && page.value > totalPages.value) {
        page.value = totalPages.value
      }
    } catch (err) {
      if (err instanceof SubscriptionAbortError) return
      if (requestId !== lastListRequestId) return
      if (err instanceof SubscriptionApiError) {
        error.value = err.message
      } else {
        error.value = '加载订阅列表失败，请稍后重试'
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

  // --- 打开创建表单 ---
  function openCreateForm(): void {
    formMode.value = 'create'
    formData.value = getDefaultFormData()
    formError.value = ''
    editingSubscriptionId.value = null
    formVisible.value = true
  }

  // --- 打开编辑表单 ---
  async function openEditForm(subscriptionId: string): Promise<void> {
    formMode.value = 'edit'
    formError.value = ''
    editingSubscriptionId.value = subscriptionId

    try {
      const sub = await apiFetchSubscription(subscriptionId)
      formData.value = {
        name: sub.name,
        topic: sub.topic,
        description: sub.description,
        monitoring_mode: sub.monitoring_mode,
        enabled: sub.enabled,
        content_languages: sub.content_languages,
        summary_language: sub.summary_language,
        regions: sub.regions,
        include_keywords: sub.include_keywords,
        exclude_keywords: sub.exclude_keywords,
        scan_frequency: sub.scan_frequency,
        delivery_schedule: sub.delivery_schedule,
        minimum_relevance_score: sub.minimum_relevance_score,
        minimum_confidence_score: sub.minimum_confidence_score,
        minimum_heat_score: sub.minimum_heat_score,
        maximum_report_items: sub.maximum_report_items,
        sort_mode: sub.sort_mode,
        immediate_alert_enabled: sub.immediate_alert_enabled,
        include_keywords_text: sub.include_keywords?.join(', ') || '',
        exclude_keywords_text: sub.exclude_keywords?.join(', ') || '',
        content_languages_text: sub.content_languages?.join(', ') || '',
      }
      formVisible.value = true
    } catch (err) {
      formError.value = err instanceof SubscriptionApiError ? err.message : '加载订阅详情失败'
    }
  }

  // --- 关闭表单 ---
  function closeForm(): void {
    formVisible.value = false
    formError.value = ''
    editingSubscriptionId.value = null
  }

  // --- 更新表单数据（从 Drawer 同步） ---
  function updateFormData(data: SubscriptionFormData): void {
    formData.value = data
  }

  // --- 提交表单 ---
  async function submitForm(): Promise<boolean> {
    if (!validateForm()) {
      return false
    }

    formSaving.value = true
    formError.value = ''

    // 解析关键词文本
    const include_keywords = parseKeywordsText(formData.value.include_keywords_text)
    const exclude_keywords = parseKeywordsText(formData.value.exclude_keywords_text)
    const content_languages = parseKeywordsText(formData.value.content_languages_text)

    const payload: SubscriptionCreateRequest | SubscriptionUpdateRequest = {
      name: formData.value.name,
      topic: formData.value.topic,
      description: formData.value.description || null,
      monitoring_mode: formData.value.monitoring_mode,
      enabled: formData.value.enabled,
      content_languages: content_languages.length > 0 ? content_languages : null,
      summary_language: formData.value.summary_language,
      regions: formData.value.regions,
      include_keywords: include_keywords.length > 0 ? include_keywords : null,
      exclude_keywords: exclude_keywords.length > 0 ? exclude_keywords : null,
      scan_frequency: formData.value.scan_frequency,
      delivery_schedule: formData.value.delivery_schedule,
      minimum_relevance_score: formData.value.minimum_relevance_score,
      minimum_confidence_score: formData.value.minimum_confidence_score,
      minimum_heat_score: formData.value.minimum_heat_score,
      maximum_report_items: formData.value.maximum_report_items,
      sort_mode: formData.value.sort_mode,
      immediate_alert_enabled: formData.value.immediate_alert_enabled,
    }

    try {
      if (formMode.value === 'create') {
        await apiCreateSubscription(payload as SubscriptionCreateRequest)
      } else if (editingSubscriptionId.value) {
        await apiUpdateSubscription(editingSubscriptionId.value, payload as SubscriptionUpdateRequest)
      }

      formSaving.value = false
      closeForm()
      await loadList()
      return true
    } catch (err) {
      formSaving.value = false
      formError.value = err instanceof SubscriptionApiError ? err.message : '保存订阅失败'
      return false
    }
  }

  // --- 验证表单 ---
  function validateForm(): boolean {
    if (!formData.value.name.trim()) {
      formError.value = '订阅名称不能为空'
      return false
    }
    if (!formData.value.topic.trim()) {
      formError.value = '监控主题不能为空'
      return false
    }
    return true
  }

  // --- 解析关键词文本（逗号分隔） ---
  function parseKeywordsText(text: string): string[] {
    if (!text.trim()) return []
    return text
      .split(',')
      .map((k) => k.trim())
      .filter((k) => k.length > 0)
  }

  // --- 启用订阅 ---
  async function enableSubscription(subscriptionId: string): Promise<boolean> {
    const originalIndex = items.value.findIndex((s) => s.id === subscriptionId)
    if (originalIndex === -1) return false

    // 乐观更新
    const originalEnabled = items.value[originalIndex].enabled
    items.value[originalIndex] = { ...items.value[originalIndex], enabled: true }

    try {
      const updated = await apiEnableSubscription(subscriptionId)
      // 更新为服务端返回的最新数据
      items.value[originalIndex] = updated
      return true
    } catch (err) {
      // 恢复原状态
      items.value[originalIndex] = { ...items.value[originalIndex], enabled: originalEnabled }
      throw err
    }
  }

  // --- 停用订阅 ---
  async function disableSubscription(subscriptionId: string): Promise<boolean> {
    const originalIndex = items.value.findIndex((s) => s.id === subscriptionId)
    if (originalIndex === -1) return false

    // 乐观更新
    const originalEnabled = items.value[originalIndex].enabled
    items.value[originalIndex] = { ...items.value[originalIndex], enabled: false }

    try {
      const updated = await apiDisableSubscription(subscriptionId)
      items.value[originalIndex] = updated
      return true
    } catch (err) {
      // 恢复原状态
      items.value[originalIndex] = { ...items.value[originalIndex], enabled: originalEnabled }
      throw err
    }
  }

  // --- 打开删除确认 ---
  function openDeleteConfirm(subscription: Subscription): void {
    deletingSubscriptionId.value = subscription.id
    deletingSubscriptionName.value = subscription.name
    deleteConfirmVisible.value = true
  }

  // --- 关闭删除确认 ---
  function closeDeleteConfirm(): void {
    deleteConfirmVisible.value = false
    deletingSubscriptionId.value = null
    deletingSubscriptionName.value = ''
  }

  // --- 确认删除 ---
  async function confirmDelete(): Promise<boolean> {
    if (!deletingSubscriptionId.value) return false

    const originalItems = [...items.value]
    const deleteId = deletingSubscriptionId.value

    // 乐观更新：从列表移除
    items.value = items.value.filter((s) => s.id !== deleteId)

    try {
      await apiDeleteSubscription(deleteId)
      closeDeleteConfirm()
      await loadList()
      return true
    } catch (err) {
      // 恢复列表
      items.value = originalItems
      throw err
    }
  }

  // --- 分页操作 ---
  function setPage(nextPage: number): void {
    page.value = nextPage
  }

  function setPageSize(nextSize: number): void {
    pageSize.value = nextSize
    page.value = 1
  }

  // --- 筛选操作 ---
  function updateSearch(value: string): void {
    search.value = value
  }

  function updateFilterEnabled(value: boolean | null): void {
    filterEnabled.value = value
  }

  function updateFilterMonitoringMode(value: string | null): void {
    filterMonitoringMode.value = value
  }

  // --- 排序操作 ---
  function updateSort(field: string, order: 'asc' | 'desc'): void {
    sortBy.value = field
    sortOrder.value = order
  }

  // --- 取消请求 ---
  function cancelActiveRequests(): void {
    if (activeListController) {
      activeListController.abort()
      activeListController = null
    }
  }

  // --- 扫描操作 ---
  function isScanningSubscription(subscriptionId: string): boolean {
    return scanningSubscriptions.value.has(subscriptionId)
  }

  function getScanResult(subscriptionId: string): ScanRunResponse | undefined {
    return scanResults.value.get(subscriptionId)
  }

  function clearScanResult(subscriptionId: string): void {
    scanResults.value.delete(subscriptionId)
  }

  async function triggerScan(subscriptionId: string): Promise<boolean> {
    // 检查是否已在扫描
    if (scanningSubscriptions.value.has(subscriptionId)) {
      return false
    }

    // 标记为扫描中
    scanningSubscriptions.value.add(subscriptionId)
    scanResults.value.delete(subscriptionId)

    try {
      // 触发扫描
      const response = await triggerManualScan(subscriptionId)

      // 开始轮询状态
      await _pollScanStatus(subscriptionId, response.scan_run_id)

      return true
    } catch (err) {
      // 清理扫描状态
      scanningSubscriptions.value.delete(subscriptionId)
      throw err
    }
  }

  async function _pollScanStatus(subscriptionId: string, scanRunId: string): Promise<void> {
    // 创建 AbortController 用于取消轮询
    const controller = new AbortController()
    pollingControllers.value.set(subscriptionId, controller)

    try {
      const finalResponse = await pollScanStatus(
        scanRunId,
        (_status, response) => {
          // 更新缓存的最新状态
          scanResults.value.set(subscriptionId, response)
        },
        {
          intervalMs: 2000,
          maxAttempts: 120, // 最多 4 分钟
          signal: controller.signal,
        },
      )

      // 轮询完成，更新最终状态
      scanResults.value.set(subscriptionId, finalResponse)
    } finally {
      // 清理
      scanningSubscriptions.value.delete(subscriptionId)
      pollingControllers.value.delete(subscriptionId)
    }
  }

  function cancelScan(subscriptionId: string): void {
    const controller = pollingControllers.value.get(subscriptionId)
    if (controller) {
      controller.abort()
      pollingControllers.value.delete(subscriptionId)
    }
    scanningSubscriptions.value.delete(subscriptionId)
  }

  function cancelAllScans(): void {
    pollingControllers.value.forEach((controller) => {
      controller.abort()
    })
    pollingControllers.value.clear()
    scanningSubscriptions.value.clear()
  }

  return {
    // 列表
    items,
    loading,
    error,
    hasSubscriptions,
    isLoading,
    // 分页
    page,
    pageSize,
    total,
    totalPages,
    // 筛选
    search,
    filterEnabled,
    filterMonitoringMode,
    // 排序
    sortBy,
    sortOrder,
    // 表单
    formVisible,
    formMode,
    formData,
    formSaving,
    formError,
    editingSubscriptionId,
    isFormSaving,
    // 删除确认
    deleteConfirmVisible,
    deletingSubscriptionId,
    deletingSubscriptionName,
    // 扫描状态
    scanningSubscriptions,
    scanResults,
    // 方法
    loadList,
    openCreateForm,
    openEditForm,
    closeForm,
    updateFormData,
    submitForm,
    enableSubscription,
    disableSubscription,
    openDeleteConfirm,
    closeDeleteConfirm,
    confirmDelete,
    setPage,
    setPageSize,
    updateSearch,
    updateFilterEnabled,
    updateFilterMonitoringMode,
    updateSort,
    cancelActiveRequests,
    // 扫描方法
    isScanningSubscription,
    getScanResult,
    clearScanResult,
    triggerScan,
    cancelScan,
    cancelAllScans,
  }
})