<template>
  <div class="hotspots-page">
    <div class="hotspots-header">
      <div>
        <h2 class="hotspots-title">热点浏览</h2>
        <p class="hotspots-subtitle">
          共 {{ store.total }} 条热点
          <span v-if="store.loading" class="hotspots-loading-hint">（刷新中…）</span>
        </p>
      </div>
      <n-button size="small" :loading="store.loading" @click="refresh">刷新</n-button>
    </div>

    <!-- 搜索与筛选区 -->
    <n-card size="small" class="filter-card">
      <n-space vertical :size="12">
        <n-input
          v-model:value="searchModel"
          placeholder="搜索标题（支持中英文）"
          clearable
          :loading="store.loading"
          @update:value="onSearchInput"
          @keydown.enter="applySearch"
        >
          <template #suffix>
            <n-button text size="tiny" @click="applySearch">搜索</n-button>
          </template>
        </n-input>

        <n-space :size="8" wrap>
          <n-select
            v-model:value="verificationModel"
            :options="verificationOptions"
            placeholder="验证状态"
            clearable
            size="small"
            class="filter-control filter-control--select"
            @update:value="onFilterChange"
          />
          <n-input-number
            v-model:value="minPriorityModel"
            placeholder="最低优先级"
            :min="0"
            :max="100"
            size="small"
            class="filter-control filter-control--num"
            @update:value="onFilterChange"
          />
          <n-input-number
            v-model:value="minConfidenceModel"
            placeholder="最低可信度"
            :min="0"
            :max="100"
            size="small"
            class="filter-control filter-control--num"
            @update:value="onFilterChange"
          />
          <n-checkbox v-model:checked="officialOnlyModel" @update:checked="onFilterChange">
            仅官方来源
          </n-checkbox>

          <n-button text size="small" @click="showMoreFilters = !showMoreFilters">
            {{ showMoreFilters ? '收起更多筛选' : '更多筛选' }}
          </n-button>
        </n-space>

        <!-- 更多筛选（折叠区） -->
        <n-collapse-transition :show="showMoreFilters">
          <n-space :size="8" wrap style="padding-top: 4px">
            <n-input-number
              v-model:value="minRelevanceModel"
              placeholder="最低相关性"
              :min="0"
              :max="100"
              size="small"
              class="filter-control filter-control--num"
              @update:value="onFilterChange"
            />
            <n-input-number
              v-model:value="minHeatModel"
              placeholder="最低热度"
              :min="0"
              :max="100"
              size="small"
              class="filter-control filter-control--num"
              @update:value="onFilterChange"
            />
            <n-input-number
              v-model:value="minSourceCountModel"
              placeholder="最少来源数"
              :min="0"
              size="small"
              class="filter-control filter-control--num"
              @update:value="onFilterChange"
            />
            <n-date-picker
              v-model:value="publishedFromModel"
              type="datetime"
              placeholder="发布起"
              size="small"
              clearable
              class="filter-control filter-control--date"
              @update:value="onFilterChange"
            />
            <n-date-picker
              v-model:value="publishedToModel"
              type="datetime"
              placeholder="发布止"
              size="small"
              clearable
              class="filter-control filter-control--date"
              @update:value="onFilterChange"
            />
          </n-space>
        </n-collapse-transition>

        <div class="filter-actions">
          <n-button size="tiny" quaternary @click="clearAllFilters">清空筛选</n-button>
        </div>
      </n-space>
    </n-card>

    <!-- 排序与视图控制 -->
    <div class="sort-row">
      <n-space :size="8" align="center">
        <span class="sort-label">排序</span>
        <n-select
          v-model:value="sortByModel"
          :options="sortFieldOptions"
          size="small"
          class="sort-control sort-control--by"
          @update:value="onSortChange"
        />
        <n-select
          v-model:value="sortOrderModel"
          :options="sortOrderOptions"
          size="small"
          class="sort-control sort-control--order"
          @update:value="onSortChange"
        />
      </n-space>

      <n-select
        v-model:value="pageSizeModel"
        :options="pageSizeOptions"
        size="small"
        class="sort-control sort-control--size"
        @update:value="onPageSizeChange"
      />
    </div>

    <!-- 列表区域 -->
    <div ref="listAnchor" class="hotspots-list">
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

      <!-- 空状态：系统还没有热点 -->
      <n-empty
        v-else-if="store.items.length === 0 && !store.hasActiveFilters"
        description="系统还没有热点"
      >
        <template #extra>
          <n-text depth="3">热点数据会在扫描任务运行后出现</n-text>
        </template>
      </n-empty>

      <!-- 空状态：当前筛选/搜索无结果 -->
      <n-empty
        v-else-if="store.items.length === 0 && store.hasActiveFilters"
        description="没有匹配的热点"
      >
        <template #extra>
          <n-button size="small" @click="clearAllFilters">清除筛选</n-button>
        </template>
      </n-empty>

      <!-- 正常列表 -->
      <template v-else>
        <HotspotCard
          v-for="item in store.items"
          :key="item.id"
          :item="item"
          :selected="item.id === selectedId"
          @select="openDetail"
        />
      </template>
    </div>

    <!-- 分页 -->
    <div v-if="store.totalPages > 0" class="hotspots-pagination">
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
    <HotspotDetailDrawer
      v-model:show="drawerVisible"
      :hotspot="store.selectedHotspot"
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
  NInput,
  NInputNumber,
  NSelect,
  NCheckbox,
  NButton,
  NDatePicker,
  NCollapseTransition,
  NPagination,
  NEmpty,
  NResult,
  NSkeleton,
  NText,
} from 'naive-ui'
import HotspotCard from '@/components/HotspotCard.vue'
import HotspotDetailDrawer from '@/components/HotspotDetailDrawer.vue'
import { useHotspotsStore } from '@/stores/hotspots'
import type { HotspotSortField, SortOrder, VerificationStatus } from '@/types/hotspot'

const store = useHotspotsStore()

const selectedId = ref<string>('')
const drawerVisible = ref(false)
const showMoreFilters = ref(false)
const isNarrow = ref(window.innerWidth < 768)
const listAnchor = ref<HTMLElement | null>(null)

const firstLoad = ref(true)

// 搜索 debounce 句柄
let searchTimer: ReturnType<typeof setTimeout> | null = null

// --- 双向绑定模型（来自 store） ---
const searchModel = ref(store.filters.search)
const verificationModel = ref<VerificationStatus | null>(store.filters.verification_status)
const minRelevanceModel = ref<number | null>(store.filters.min_relevance)
const minConfidenceModel = ref<number | null>(store.filters.min_confidence)
const minHeatModel = ref<number | null>(store.filters.min_heat)
const minPriorityModel = ref<number | null>(store.filters.min_priority)
const minSourceCountModel = ref<number | null>(store.filters.min_source_count)
const officialOnlyModel = ref<boolean>(store.filters.official_only)
const publishedFromModel = ref<number | null>(toTimestamp(store.filters.published_from))
const publishedToModel = ref<number | null>(toTimestamp(store.filters.published_to))

const sortByModel = ref<HotspotSortField>(store.sortBy)
const sortOrderModel = ref<SortOrder>(store.sortOrder)
const pageModel = ref<number>(store.page)
const pageSizeModel = ref<number>(store.pageSize)

// --- 选项 ---
const verificationOptions = [
  { label: '已确认', value: 'confirmed' as VerificationStatus },
  { label: '可能属实', value: 'likely_true' as VerificationStatus },
  { label: '待核实', value: 'needs_verification' as VerificationStatus },
  { label: '存疑', value: 'suspicious' as VerificationStatus },
]

const sortFieldOptions: { label: string; value: HotspotSortField }[] = [
  { label: '优先级', value: 'priority' },
  { label: '相关性', value: 'relevance' },
  { label: '可信度', value: 'confidence' },
  { label: '热度', value: 'heat' },
  { label: '新鲜度', value: 'freshness' },
  { label: '来源数', value: 'source_count' },
  { label: '官方来源数', value: 'official_source_count' },
  { label: '首次发布时间', value: 'first_published_at' },
  { label: '最后更新时间', value: 'last_updated_at' },
]

const sortOrderOptions = [
  { label: '降序', value: 'desc' as SortOrder },
  { label: '升序', value: 'asc' as SortOrder },
]

const pageSizeOptions = [
  { label: '10 条/页', value: 10 },
  { label: '20 条/页', value: 20 },
  { label: '50 条/页', value: 50 },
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
function onSearchInput() {
  // debounce 400ms，避免每次按键都请求；快速输入不会产生旧结果覆盖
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
  store.updateFilters({ search: searchModel.value })
  store.loadList({ resetPage: true })
}

function onFilterChange() {
  syncFiltersToStore()
  store.loadList({ resetPage: true })
}

function onSortChange() {
  store.updateSort(sortByModel.value, sortOrderModel.value)
  store.loadList({ resetPage: true })
}

function onPageChange(nextPage: number) {
  store.setPage(nextPage)
  store.loadList()
  scrollToTop()
}

function onPageSizeChange(nextSize: number) {
  store.setPageSize(nextSize)
  pageSizeModel.value = nextSize
  store.loadList({ resetPage: true })
  scrollToTop()
}

function syncFiltersToStore() {
  store.updateFilters({
    verification_status: verificationModel.value,
    min_relevance: minRelevanceModel.value,
    min_confidence: minConfidenceModel.value,
    min_heat: minHeatModel.value,
    min_priority: minPriorityModel.value,
    min_source_count: minSourceCountModel.value,
    official_only: officialOnlyModel.value,
    published_from: timestampToIso(publishedFromModel.value),
    published_to: timestampToIso(publishedToModel.value),
  })
}

function clearAllFilters() {
  store.resetFilters()
  searchModel.value = ''
  verificationModel.value = null
  minRelevanceModel.value = null
  minConfidenceModel.value = null
  minHeatModel.value = null
  minPriorityModel.value = null
  minSourceCountModel.value = null
  officialOnlyModel.value = false
  publishedFromModel.value = null
  publishedToModel.value = null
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
      store.clearSelectedHotspot()
      selectedId.value = ''
    }
  },
)

// 生命周期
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
  if (resizeHandler) {
    window.removeEventListener('resize', resizeHandler)
  }
})
</script>

<style scoped>
.hotspots-page {
  max-width: 960px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.hotspots-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.hotspots-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.hotspots-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.hotspots-loading-hint {
  color: var(--primary-color, #18a058);
}

.filter-card {
  border-radius: 8px;
}

.filter-actions {
  display: flex;
  justify-content: flex-end;
}

.sort-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.sort-label {
  font-size: 13px;
  color: var(--text-color-3, #999);
}

/*
 * 筛选/排序控件宽度统一通过 class 管理（不再用内联 style）。
 * scoped class 直接作用于 Naive UI 组件根元素，无内联 style 冲突，
 * 移动端用 media query 覆盖为 100%，根除裁切。
 */
.filter-control {
  min-width: 0;
}
.filter-control--select {
  width: 150px;
}
.filter-control--num {
  width: 130px;
}
.filter-control--date {
  width: 180px;
}
.sort-control {
  min-width: 0;
}
.sort-control--by {
  width: 150px;
}
.sort-control--order {
  width: 100px;
}
.sort-control--size {
  width: 110px;
}

.hotspots-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 200px;
}

.skeleton-card {
  border-radius: 8px;
}

.hotspots-pagination {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

/* 移动端：紧凑、不溢出 */
@media (max-width: 767px) {
  .hotspots-page {
    max-width: 100%;
  }

  .sort-row {
    flex-direction: column;
    align-items: stretch;
  }

  /* 移动端所有筛选/排序控件占满可用宽度，避免 390px 下被裁切 */
  .filter-control,
  .sort-control {
    width: 100% !important;
  }

  .hotspots-list {
    min-width: 0;
  }

  .hotspots-pagination {
    flex-wrap: wrap;
    gap: 4px;
  }
}


</style>
