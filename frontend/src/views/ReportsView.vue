<template>
  <div class="reports-page">
    <div class="reports-header">
      <div>
        <h2 class="reports-title">热点报告</h2>
        <p class="reports-subtitle">
          共 {{ store.total }} 份报告
          <span v-if="store.loading" class="reports-loading-hint">（刷新中…）</span>
        </p>
      </div>
      <n-button size="small" :loading="store.loading" @click="refresh">刷新</n-button>
    </div>

    <!-- 筛选区 -->
    <n-card size="small" class="filter-card">
      <n-space vertical :size="12">
        <n-space :size="8" wrap>
          <n-select
            v-model:value="typeModel"
            :options="reportTypeOptions"
            placeholder="报告类型"
            clearable
            size="small"
            class="filter-control filter-control--select"
            @update:value="onFilterChange"
          />
          <n-date-picker
            v-model:value="windowStartModel"
            type="datetime"
            placeholder="开始时间"
            size="small"
            clearable
            class="filter-control filter-control--date"
            @update:value="onFilterChange"
          />
          <n-date-picker
            v-model:value="windowEndModel"
            type="datetime"
            placeholder="结束时间"
            size="small"
            clearable
            class="filter-control filter-control--date"
            @update:value="onFilterChange"
          />
        </n-space>

        <div class="filter-actions">
          <n-button size="tiny" quaternary @click="clearAllFilters">清空筛选</n-button>
        </div>
      </n-space>
    </n-card>

    <!-- 列表区域 -->
    <div ref="listAnchor" class="reports-list">
      <!-- 首次加载 Skeleton -->
      <template v-if="firstLoad && store.loading">
        <n-card v-for="n in 4" :key="`sk-${n}`" size="small" class="skeleton-card">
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

      <!-- 空状态：系统还没有报告 -->
      <n-empty
        v-else-if="store.items.length === 0 && !store.hasActiveFilters"
        description="系统还没有报告"
      >
        <template #extra>
          <n-text depth="3">报告会在订阅扫描任务运行后自动生成</n-text>
        </template>
      </n-empty>

      <!-- 空状态：当前筛选无结果 -->
      <n-empty
        v-else-if="store.items.length === 0 && store.hasActiveFilters"
        description="没有匹配的报告"
      >
        <template #extra>
          <n-button size="small" @click="clearAllFilters">清除筛选</n-button>
        </template>
      </n-empty>

      <!-- 正常列表 -->
      <template v-else>
        <ReportCard
          v-for="item in store.items"
          :key="item.id"
          :item="item"
          :selected="item.id === selectedId"
          @select="openDetail"
        />
      </template>
    </div>

    <!-- 分页 -->
    <div v-if="store.totalPages > 0" class="reports-pagination">
      <n-pagination
        v-model:page="pageModel"
        :page-count="store.totalPages"
        :page-size="store.pageSize"
        :page-slot="isNarrow ? 5 : 9"
        show-size-picker
        :page-sizes="[10, 20, 50]"
        @update:page="onPageChange"
        @update:page-size="onPageSizeChange"
      />
    </div>

    <!-- 详情 Drawer -->
    <ReportDetailDrawer
      v-model:show="drawerVisible"
      :report="store.selectedReport"
      :detail-loading="store.detailLoading"
      :detail-error="store.detailError"
      @retry="retryDetail"
    />
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  NCard,
  NSpace,
  NSelect,
  NDatePicker,
  NButton,
  NPagination,
  NEmpty,
  NResult,
  NSkeleton,
  NText,
} from 'naive-ui'
import ReportCard from '@/components/ReportCard.vue'
import ReportDetailDrawer from '@/components/ReportDetailDrawer.vue'
import { useReportsStore } from '@/stores/reports'
import type { ReportType } from '@/types/report'

const store = useReportsStore()

const selectedId = ref<string>('')
const drawerVisible = ref(false)
const isNarrow = ref(window.innerWidth < 768)
const listAnchor = ref<HTMLElement | null>(null)

const firstLoad = ref(true)

// --- 双向绑定模型 ---
const typeModel = ref<ReportType | null>(store.filters.report_type)
const windowStartModel = ref<number | null>(
  store.filters.window_start ? toTimestamp(store.filters.window_start) : null,
)
const windowEndModel = ref<number | null>(
  store.filters.window_end ? toTimestamp(store.filters.window_end) : null,
)

// --- 选项 ---
const reportTypeOptions = [
  { label: '日报', value: 'daily' as ReportType },
  { label: '早报', value: 'morning' as ReportType },
  { label: '晚报', value: 'evening' as ReportType },
  { label: '汇总', value: 'window_summary' as ReportType },
]

// --- 工具函数 ---
function toTimestamp(iso: string | null): number | null {
  if (!iso) return null
  const t = new Date(iso).getTime()
  return Number.isNaN(t) ? null : t
}

function timestampToIso(ts: number | null): string | null {
  if (ts === null) return null
  return new Date(ts).toISOString()
}

// --- 事件处理 ---
function onFilterChange() {
  syncFiltersToStore()
  store.loadList({ resetPage: true })
}

function onPageChange(nextPage: number) {
  store.setPage(nextPage)
  store.loadList()
  scrollToTop()
}

function onPageSizeChange(nextSize: number) {
  store.setPageSize(nextSize)
  pageModel.value = nextSize
  store.loadList({ resetPage: true })
  scrollToTop()
}

function syncFiltersToStore() {
  store.updateFilters({
    report_type: typeModel.value,
    window_start: timestampToIso(windowStartModel.value),
    window_end: timestampToIso(windowEndModel.value),
  })
}

function clearAllFilters() {
  store.resetFilters()
  typeModel.value = null
  windowStartModel.value = null
  windowEndModel.value = null
  store.loadList({ resetPage: true })
}

function refresh() {
  store.loadList()
}

function scrollToTop() {
  if (listAnchor.value) {
    listAnchor.value.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

// --- 详情 ---
function openDetail(id: string) {
  selectedId.value = id
  drawerVisible.value = true
  store.loadDetail(id)
}

function retryDetail() {
  if (selectedId.value) {
    store.loadDetail(selectedId.value)
  }
}

// 关闭 Drawer 时清理选中
watch(
  () => drawerVisible.value,
  (visible) => {
    if (!visible) {
      store.clearSelectedReport()
      selectedId.value = ''
    }
  },
)

//生命周期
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
  store.cancelActiveRequests()
  if (resizeHandler) {
    window.removeEventListener('resize', resizeHandler)
  }
})

// 分页 v-model
const pageModel = ref(store.page)
watch(() => store.page, (p) => { pageModel.value = p })
</script>

<style scoped>
.reports-page {
  max-width: 960px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.reports-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.reports-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.reports-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.reports-loading-hint {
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
  width: 150px;
}

.filter-control--date {
  width: 180px;
}

.reports-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 200px;
}

.skeleton-card {
  border-radius: 8px;
}

.reports-pagination {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

/* 移动端 */
@media (max-width: 767px) {
  .reports-page {
    max-width: 100%;
  }

  .reports-list {
    min-width: 0;
  }

  .reports-pagination {
    flex-wrap: wrap;
    gap: 4px;
  }

  .filter-control {
    width: 100% !important;
  }
}
</style>