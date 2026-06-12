<template>
  <div class="subscriptions-page">
    <!-- 页面头部 -->
    <div class="subscriptions-header">
      <div>
        <h2 class="subscriptions-title">订阅管理</h2>
        <p class="subscriptions-subtitle">
          共 {{ store.total }} 个订阅
          <span v-if="store.loading" class="subscriptions-loading-hint">（刷新中…）</span>
        </p>
      </div>
      <n-button type="primary" size="small" @click="store.openCreateForm()">
        <template #icon>
          <n-icon><AddIcon /></n-icon>
        </template>
        新建订阅
      </n-button>
    </div>

    <!-- 搜索与筛选区 -->
    <n-card size="small" class="filter-card">
      <n-space vertical :size="12">
        <n-input
          v-model:value="searchModel"
          placeholder="搜索订阅名称或主题"
          clearable
          :loading="store.loading"
          @update:value="onSearchInput"
          @keydown.enter="applySearch"
        >
          <template #prefix>
            <n-icon><SearchIcon /></n-icon>
          </template>
        </n-input>

        <n-space :size="8" wrap>
          <n-select
            v-model:value="enabledFilterModel"
            :options="enabledOptions"
            placeholder="启用状态"
            clearable
            size="small"
            class="filter-control filter-control--select"
            @update:value="onFilterChange"
          />
          <n-select
            v-model:value="monitoringModeFilterModel"
            :options="monitoringModeOptions"
            placeholder="监控模式"
            clearable
            size="small"
            class="filter-control filter-control--select"
            @update:value="onFilterChange"
          />
        </n-space>

        <div v-if="hasActiveFilters" class="filter-actions">
          <n-button size="tiny" quaternary @click="clearFilters">清除筛选</n-button>
        </div>
      </n-space>
    </n-card>

    <!-- 列表区域 -->
    <div class="subscriptions-list">
      <!-- 加载中骨架屏 -->
      <template v-if="firstLoad && store.loading">
        <n-card v-for="n in 3" :key="`sk-${n}`" size="small" class="skeleton-card">
          <n-skeleton text :repeat="3" />
        </n-card>
      </template>

      <!-- 错误状态 -->
      <n-result
        v-else-if="store.error && store.items.length === 0"
        status="error"
        title="加载失败"
        :description="store.error"
      >
        <template #footer>
          <n-button size="small" @click="refresh">重试</n-button>
        </template>
      </n-result>

      <!-- 空状态：系统还没有订阅 -->
      <n-empty
        v-else-if="store.items.length === 0 && !hasActiveFilters"
        description="还没有订阅"
      >
        <template #extra>
          <n-text depth="3">点击"新建订阅"开始监控感兴趣的主题</n-text>
        </template>
      </n-empty>

      <!-- 空状态：筛选无结果 -->
      <n-empty
        v-else-if="store.items.length === 0 && hasActiveFilters"
        description="没有匹配的订阅"
      >
        <template #extra>
          <n-button size="small" @click="clearFilters">清除筛选</n-button>
        </template>
      </n-empty>

      <!-- 订阅卡片列表 -->
      <template v-else>
        <n-card
          v-for="item in store.items"
          :key="item.id"
          size="small"
          class="subscription-card"
        >
          <div class="subscription-card-content">
            <!-- 左侧：状态和基本信息 -->
            <div class="subscription-info">
              <div class="subscription-header">
                <n-tag :type="getStatusMeta(item.enabled).type" size="small" round>
                  {{ getStatusMeta(item.enabled).label }}
                </n-tag>
                <n-tag :type="getModeMeta(item.monitoring_mode).type" size="small">
                  {{ getModeMeta(item.monitoring_mode).label }}
                </n-tag>
              </div>

              <h3 class="subscription-name" @click="openEditForm(item.id)">
                {{ item.name }}
              </h3>

              <p class="subscription-topic">{{ item.topic }}</p>

              <!-- 关键词 -->
              <div v-if="item.include_keywords?.length" class="subscription-keywords">
                <n-tag
                  v-for="kw in item.include_keywords.slice(0, 5)"
                  :key="kw"
                  size="tiny"
                  :bordered="false"
                >
                  {{ kw }}
                </n-tag>
                <n-tag v-if="item.include_keywords.length > 5" size="tiny" :bordered="false">
                  +{{ item.include_keywords.length - 5 }}
                </n-tag>
              </div>

              <!-- 元信息 -->
              <div class="subscription-meta">
                <span class="meta-item">⏱ {{ getScanFrequencyLabel(item.scan_frequency) }}</span>
                <span class="meta-item">↕ {{ getSortModeLabel(item.sort_mode) }}</span>
                <span class="meta-item">🌐 {{ item.summary_language || 'original' }}</span>
              </div>
            </div>

            <!-- 右侧：操作按钮 -->
            <div class="subscription-actions">
              <!-- 立即扫描按钮 -->
              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    circle
                    :type="getScanButtonType(item)"
                    :loading="store.isScanningSubscription(item.id)"
                    :disabled="!item.enabled || store.isScanningSubscription(item.id)"
                    @click.stop="handleScan(item)"
                  >
                    <template #icon>
                      <n-icon>
                        <SpinnerIcon v-if="store.isScanningSubscription(item.id)" />
                        <ScanIcon v-else />
                      </n-icon>
                    </template>
                  </n-button>
                </template>
                {{ getScanButtonTooltip(item) }}
              </n-tooltip>

              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    :type="item.enabled ? 'warning' : 'primary'"
                    quaternary
                    circle
                    @click.stop="toggleEnabled(item)"
                  >
                    <template #icon>
                      <n-icon>
                        <PauseIcon v-if="item.enabled" />
                        <PlayIcon v-else />
                      </n-icon>
                    </template>
                  </n-button>
                </template>
                {{ item.enabled ? '停用订阅' : '启用订阅' }}
              </n-tooltip>

              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    circle
                    @click.stop="openEditForm(item.id)"
                  >
                    <template #icon>
                      <n-icon><EditIcon /></n-icon>
                    </template>
                  </n-button>
                </template>
                编辑订阅
              </n-tooltip>

              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    circle
                    type="error"
                    @click.stop="store.openDeleteConfirm(item)"
                  >
                    <template #icon>
                      <n-icon><DeleteIcon /></n-icon>
                    </template>
                  </n-button>
                </template>
                删除订阅
              </n-tooltip>
            </div>
          </div>

          <!-- 扫描结果展示 -->
          <div v-if="store.getScanResult(item.id)" class="scan-result">
            <div class="scan-result-header">
              <n-tag :type="getScanResultTagType(store.getScanResult(item.id)!.status)" size="small">
                {{ getScanResultLabel(store.getScanResult(item.id)!.status) }}
              </n-tag>
              <span class="scan-result-time">
                {{ formatScanTime(store.getScanResult(item.id)!) }}
              </span>
            </div>
            <div class="scan-result-stats">
              <span class="stat-item" title="抓取数据">
                📥 {{ store.getScanResult(item.id)!.fetched_count }}
              </span>
              <span class="stat-item" title="新增内容">
                ➕ {{ store.getScanResult(item.id)!.inserted_count }}
              </span>
              <span class="stat-item" v-if="store.getScanResult(item.id)!.failed_source_count > 0" title="失败数据源" style="color: #d03050">
                ⚠️ {{ store.getScanResult(item.id)!.failed_source_count }} 失败
              </span>
            </div>
          </div>
        </n-card>
      </template>
    </div>

    <!-- 分页 -->
    <div v-if="store.totalPages > 0" class="subscriptions-pagination">
      <n-pagination
        v-model:page="pageModel"
        :page-count="store.totalPages"
        :page-size="store.pageSize"
        :page-slot="isNarrow ? 5 : 7"
        show-size-picker
        :page-sizes="[10, 20, 50]"
        @update:page="onPageChange"
        @update:page-size="onPageSizeChange"
      />
    </div>

    <!-- 创建/编辑表单 Drawer -->
    <SubscriptionFormDrawer
      v-model:show="store.formVisible"
      :mode="store.formMode"
      :form-data="store.formData"
      :saving="store.formSaving"
      :error="store.formError"
      @update:form-data="store.updateFormData($event)"
      @submit="handleSubmit"
      @cancel="store.closeForm()"
    />

    <!-- 删除确认弹窗 -->
    <n-modal
      v-model:show="store.deleteConfirmVisible"
      preset="dialog"
      type="error"
      title="确认删除"
      :content="`确定要删除订阅「${store.deletingSubscriptionName}」吗？删除后将无法恢复。`"
      positive-text="删除"
      negative-text="取消"
      :loading="deleting"
      @positive-click="handleDelete"
      @negative-click="store.closeDeleteConfirm()"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, defineComponent, h } from 'vue'
import { useMessage } from 'naive-ui'
import {
  NCard,
  NSpace,
  NInput,
  NSelect,
  NButton,
  NTag,
  NIcon,
  NPagination,
  NEmpty,
  NResult,
  NSkeleton,
  NText,
  NTooltip,
  NModal,
} from 'naive-ui'
import type { Subscription, ScanRunResponse } from '@/types/subscription'
import {
  getSubscriptionStatusMeta,
  MONITORING_MODE_META,
  SCAN_FREQUENCY_OPTIONS,
  SORT_MODE_LABELS,
  type MonitoringMode,
} from '@/types/subscription'
import { useSubscriptionsStore } from '@/stores/subscriptions'
import SubscriptionFormDrawer from '@/components/SubscriptionFormDrawer.vue'

// 简单的 SVG 图标组件
const AddIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z' })
  ])
})

const SearchIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M15.5 14h-.79l-.28-.27a6.5 6.5 0 1 0-.7.7l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0A4.5 4.5 0 1 1 14 9.5 4.5 4.5 0 0 1 9.5 14z' })
  ])
})

const EditIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a.996.996 0 0 0 0-1.41l-2.34-2.34a.996.996 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z' })
  ])
})

const DeleteIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z' })
  ])
})

const PauseIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M6 19h4V5H6v14zm8-14v14h4V5h-4z' })
  ])
})

const PlayIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M8 5v14l11-7z' })
  ])
})

const ScanIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z' })
  ])
})

const SpinnerIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em;animation:spin 1s linear infinite' }, [
    h('path', { d: 'M12 4V2A10 10 0 0 0 2 12h2a8 8 0 0 1 8-8z' })
  ])
})

const store = useSubscriptionsStore()
const message = useMessage()

const firstLoad = ref(true)
const isNarrow = ref(window.innerWidth < 768)
const deleting = ref(false)

// 搜索 debounce
let searchTimer: ReturnType<typeof setTimeout> | null = null

// --- 模型 ---
const searchModel = ref('')
const enabledFilterModel = ref<string | null>(null)
const monitoringModeFilterModel = ref<string | null>(null)
const pageModel = ref(1)

// --- 选项 ---
const enabledOptions = [
  { label: '已启用', value: 'enabled' },
  { label: '已停用', value: 'disabled' },
]

const monitoringModeOptions = [
  { label: '精确监控', value: 'exact_monitoring' },
  { label: '领域发现', value: 'domain_discovery' },
]

// --- 计算属性 ---
const hasActiveFilters = computed(() => {
  return searchModel.value.trim() !== '' ||
    enabledFilterModel.value !== null ||
    monitoringModeFilterModel.value !== null
})

// --- 工具函数 ---
function getStatusMeta(enabled: boolean) {
  return getSubscriptionStatusMeta(enabled)
}

function getModeMeta(mode: MonitoringMode) {
  return MONITORING_MODE_META[mode]
}

function getScanFrequencyLabel(frequency: string): string {
  const option = SCAN_FREQUENCY_OPTIONS.find((o) => o.value === frequency)
  return option?.label || frequency
}

function getSortModeLabel(mode: string): string {
  return SORT_MODE_LABELS[mode as keyof typeof SORT_MODE_LABELS] || mode
}

// --- 扫描辅助函数 ---
function getScanButtonType(item: Subscription): 'primary' | 'info' | 'default' {
  if (!item.enabled) return 'default'
  if (store.isScanningSubscription(item.id)) return 'info'
  return 'primary'
}

function getScanButtonTooltip(item: Subscription): string {
  if (!item.enabled) return '请先启用订阅'
  if (store.isScanningSubscription(item.id)) return '扫描中...'
  return '立即扫描'
}

function getScanResultTagType(status: string): 'success' | 'warning' | 'error' | 'info' | 'default' {
  if (status === 'success') return 'success'
  if (status === 'partial_success') return 'warning'
  if (status === 'failed') return 'error'
  if (status === 'running') return 'info'
  return 'default'
}

function getScanResultLabel(status: string): string {
  const labels: Record<string, string> = {
    pending: '等待中',
    running: '扫描中',
    success: '成功',
    partial_success: '部分成功',
    failed: '失败',
    cancelled: '已取消',
  }
  return labels[status] || status
}

function formatScanTime(response: ScanRunResponse): string {
  if (response.finished_at) {
    const date = new Date(response.finished_at)
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  }
  if (response.started_at) {
    const date = new Date(response.started_at)
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) + ' 开始'
  }
  return ''
}

// --- 事件处理 ---
async function handleScan(item: Subscription) {
  if (!item.enabled) {
    message.warning('请先启用订阅')
    return
  }
  if (store.isScanningSubscription(item.id)) {
    return
  }

  try {
    await store.triggerScan(item.id)
    const result = store.getScanResult(item.id)
    if (result) {
      if (result.status === 'success') {
        message.success(`扫描完成：抓取 ${result.fetched_count} 条，新增 ${result.inserted_count} 条`)
      } else if (result.status === 'partial_success') {
        message.warning(`扫描部分成功：${result.success_source_count} 个数据源成功，${result.failed_source_count} 个失败`)
      } else if (result.status === 'failed') {
        message.error('扫描失败，请稍后重试')
      }
    }
  } catch (err) {
    const apiErr = err as { message?: string; code?: string }
    if (apiErr.code === 'scan_in_progress') {
      message.warning('扫描正在进行中，请稍后再试')
    } else {
      message.error(apiErr.message || '扫描启动失败')
    }
  }
}

function onSearchInput() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    applySearch()
  }, 400)
}

function applySearch() {
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
  store.updateSearch(searchModel.value)
  store.loadList({ resetPage: true })
}

function onFilterChange() {
  // 将 'enabled'/'disabled' 转换为 true/false/null
  const enabledValue = enabledFilterModel.value === 'enabled' ? true : enabledFilterModel.value === 'disabled' ? false : null
  store.updateFilterEnabled(enabledValue)
  store.updateFilterMonitoringMode(monitoringModeFilterModel.value)
  store.loadList({ resetPage: true })
}

function clearFilters() {
  searchModel.value = ''
  enabledFilterModel.value = null
  monitoringModeFilterModel.value = null
  store.updateSearch('')
  store.updateFilterEnabled(null)
  store.updateFilterMonitoringMode(null)
  store.loadList({ resetPage: true })
}

function onPageChange(nextPage: number) {
  pageModel.value = nextPage
  store.setPage(nextPage)
  store.loadList()
  scrollToTop()
}

function onPageSizeChange(nextSize: number) {
  pageModel.value = 1
  store.setPageSize(nextSize)
  store.loadList({ resetPage: true })
  scrollToTop()
}

function scrollToTop() {
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function refresh() {
  store.loadList()
}

async function openEditForm(subscriptionId: string) {
  await store.openEditForm(subscriptionId)
}

// --- 启停切换 ---
async function toggleEnabled(subscription: Subscription) {
  try {
    if (subscription.enabled) {
      await store.disableSubscription(subscription.id)
      message.success('订阅已停用')
    } else {
      await store.enableSubscription(subscription.id)
      message.success('订阅已启用')
    }
  } catch (err) {
    const apiErr = err as { message?: string }
    message.error(apiErr.message || (subscription.enabled ? '停用失败' : '启用失败'))
  }
}

// --- 表单提交 ---
async function handleSubmit() {
  const success = await store.submitForm()
  if (success) {
    message.success(store.formMode === 'create' ? '订阅创建成功' : '订阅更新成功')
  }
}

// --- 删除确认 ---
async function handleDelete() {
  deleting.value = true
  try {
    await store.confirmDelete()
    message.success('订阅已删除')
  } catch (err) {
    const apiErr = err as { message?: string }
    message.error(apiErr.message || '删除失败')
    throw err // 阻止弹窗关闭
  } finally {
    deleting.value = false
  }
}

// --- 生命周期 ---
let resizeHandler: (() => void) | null = null

onMounted(async () => {
  firstLoad.value = store.items.length === 0
  await store.loadList()
  firstLoad.value = false

  resizeHandler = () => {
    isNarrow.value = window.innerWidth < 768
  }
  window.addEventListener('resize', resizeHandler)
})

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer)
  store.cancelActiveRequests()
  store.cancelAllScans()
  if (resizeHandler) {
    window.removeEventListener('resize', resizeHandler)
  }
})
</script>

<style scoped>
.subscriptions-page {
  max-width: 960px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.subscriptions-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.subscriptions-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.subscriptions-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.subscriptions-loading-hint {
  color: var(--primary-color, #18a058);
}

.filter-card {
  border-radius: 8px;
}

.filter-actions {
  display: flex;
  justify-content: flex-end;
}

.filter-control {
  min-width: 0;
}
.filter-control--select {
  width: 140px;
}

.subscriptions-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
}

.subscription-card {
  border-radius: 8px;
  transition: box-shadow 0.2s ease;
}

.subscription-card:hover {
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.08);
}

.subscription-card-content {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.subscription-info {
  flex: 1;
  min-width: 0;
}

.subscription-header {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
}

.subscription-name {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  color: var(--text-color-1, #333);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.subscription-name:hover {
  color: var(--primary-color, #18a058);
}

.subscription-topic {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--text-color-3, #999);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.subscription-keywords {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 8px;
}

.subscription-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
}

.meta-item {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.subscription-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}

/* 扫描结果样式 */
.scan-result {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--border-color, #f0f0f0);
}

.scan-result-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.scan-result-time {
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.scan-result-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.stat-item {
  font-size: 12px;
  color: var(--text-color-2, #666);
}

/* 旋转动画 */
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.subscriptions-pagination {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

/* 移动端适配 */
@media (max-width: 767px) {
  .subscriptions-page {
    max-width: 100%;
  }

  .subscription-card-content {
    flex-direction: column;
  }

  .subscription-actions {
    width: 100%;
    justify-content: flex-end;
    padding-top: 8px;
    border-top: 1px solid var(--border-color, #f0f0f0);
  }

  .filter-control {
    width: 100% !important;
  }

  .subscriptions-pagination {
    flex-wrap: wrap;
    gap: 4px;
  }
}
</style>