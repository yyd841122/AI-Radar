<template>
  <div class="dashboard">
    <n-grid :cols="2" :x-gap="16" :y-gap="16" responsive="screen" item-responsive>
      <n-gi span="2">
        <n-card title="AI Hot Radar Dashboard" size="small">
          <n-space vertical>
            <n-text>项目：{{ healthStore.healthData?.service || 'AI Hot Radar' }}</n-text>
            <n-text>版本：{{ healthStore.healthData?.version || '0.1.0' }}</n-text>
            <n-text>环境：{{ healthStore.healthData?.environment || 'Not available yet' }}</n-text>
            <n-text>MVP 状态：开发中（热点采集与查询已接入）</n-text>
          </n-space>
        </n-card>
      </n-gi>

      <n-gi span="2" sm="1">
        <n-card title="后端服务状态" size="small">
          <n-space vertical align="start">
            <n-tag :type="statusTagType" size="medium">
              {{ statusLabel }}
            </n-tag>
            <n-text v-if="healthStore.lastError" type="error" depth="3">
              {{ healthStore.lastError }}
            </n-text>
            <n-text v-if="healthStore.healthData" depth="3">
              {{ healthStore.healthData.service }} v{{ healthStore.healthData.version }}
            </n-text>
            <n-button size="small" @click="healthStore.checkHealth" :loading="healthStore.status === 'loading'">
              刷新状态
            </n-button>
          </n-space>
        </n-card>
      </n-gi>

      <n-gi span="2" sm="1">
        <n-card title="数据源状态" size="small">
          <n-space vertical>
            <n-text depth="3">TwitterAPI.io — 已接入</n-text>
            <n-text depth="3">Hacker News — 已接入</n-text>
            <n-text depth="3">RSS / Atom — 已接入</n-text>
          </n-space>
        </n-card>
      </n-gi>

      <!-- 热点统计：真实接入（替换原占位） -->
      <n-gi span="2">
        <n-card size="small">
          <template #header>
            <div class="card-header">
              <span>热点统计</span>
              <n-button text size="small" type="primary" @click="goToHotspots">查看全部</n-button>
            </div>
          </template>

          <!-- 加载中 -->
          <div v-if="summaryLoading" class="hotspot-summary-state">
            <n-spin size="small" />
            <n-text depth="3">加载中…</n-text>
          </div>

          <!-- 错误状态 -->
          <div v-else-if="summaryError" class="hotspot-summary-state">
            <n-text type="error" depth="3">{{ summaryError }}</n-text>
            <n-button size="tiny" @click="loadSummary">重试</n-button>
          </div>

          <!-- 空状态 -->
          <div v-else-if="totalHotspots === 0 && summaryItems.length === 0">
            <n-statistic label="最近热点" :value="0" />
            <n-text depth="3">No data yet</n-text>
          </div>

          <!-- 真实数据 -->
          <template v-else>
            <n-space :size="16" style="margin-bottom: 12px; flex-wrap: wrap">
              <n-statistic label="热点总数" :value="totalHotspots" />
              <n-statistic label="高优先级 (≥80)" :value="highPriorityCount" />
              <n-statistic label="官方确认" :value="officialConfirmedCount" />
            </n-space>

            <div v-if="summaryItems.length > 0">
              <n-text depth="3" style="font-size: 12px">最高优先级热点前 {{ summaryItems.length }} 条</n-text>
              <n-list bordered size="small" style="margin-top: 6px">
                <n-list-item v-for="item in summaryItems" :key="item.id">
                  <n-thing>
                    <template #header>
                      <span class="summary-item-title" @click="goToHotspots">
                        {{ item.title || '(无标题)' }}
                      </span>
                    </template>
                    <template #description>
                      <n-space :size="4">
                        <n-tag :type="statusMeta(item.verification_status).type" size="tiny" round>
                          {{ statusMeta(item.verification_status).label }}
                        </n-tag>
                        <n-tag size="tiny" :bordered="false">优先级 {{ Math.round(item.priority_score) }}</n-tag>
                        <n-tag v-if="item.official_source_count > 0" size="tiny" type="success" :bordered="false">
                          官方
                        </n-tag>
                      </n-space>
                    </template>
                  </n-thing>
                </n-list-item>
              </n-list>
            </div>
          </template>
        </n-card>
      </n-gi>

      <n-gi span="2" sm="1">
        <n-card title="订阅统计" size="small">
          <n-space vertical>
            <n-statistic label="活跃订阅" :value="0" />
            <n-text depth="3">Waiting for setup</n-text>
          </n-space>
        </n-card>
      </n-gi>

      <n-gi span="2" sm="1">
        <n-card title="下一次扫描" size="small">
          <n-text depth="3">Not scheduled yet</n-text>
        </n-card>
      </n-gi>

      <n-gi span="2" sm="1">
        <n-card title="最近通知" size="small">
          <n-text depth="3">No notifications yet</n-text>
        </n-card>
      </n-gi>
    </n-grid>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  NCard,
  NGrid,
  NGi,
  NText,
  NTag,
  NButton,
  NSpace,
  NStatistic,
  NSpin,
  NList,
  NListItem,
  NThing,
} from 'naive-ui'
import { useRouter } from 'vue-router'
import { useHealthStore, type ConnectionStatus } from '@/stores/health'
import { fetchHotspots, HotspotAbortError, HotspotApiError } from '@/api/hotspots'
import {
  getVerificationStatusMeta,
  type HotspotListItem,
  type VerificationStatus,
} from '@/types/hotspot'

const router = useRouter()
const healthStore = useHealthStore()

// --- 热点摘要（最小真实接入） ---
// 仅拉取前 5 条高优先级，不为统计拉取全量
const summaryItems = ref<HotspotListItem[]>([])
const summaryLoading = ref(false)
const summaryError = ref('')
const totalHotspots = ref(0)
let summaryController: AbortController | null = null

const statusLabel = computed(() => {
  const labels: Record<ConnectionStatus, string> = {
    loading: 'Loading...',
    connected: 'Connected',
    disconnected: 'Disconnected',
  }
  return labels[healthStore.status]
})

const statusTagType = computed(() => {
  const types: Record<ConnectionStatus, 'success' | 'error' | 'warning'> = {
    loading: 'warning',
    connected: 'success',
    disconnected: 'error',
  }
  return types[healthStore.status]
})

function statusMeta(status: VerificationStatus | string | null | undefined) {
  return getVerificationStatusMeta(status)
}

// 基于 summaryItems 的本地派生统计（不额外拉全量）
const highPriorityCount = computed(() => summaryItems.value.filter((i) => i.priority_score >= 80).length)
const officialConfirmedCount = computed(
  () =>
    summaryItems.value.filter(
      (i) => i.official_source_count > 0 && i.verification_status === 'confirmed',
    ).length,
)

async function loadSummary() {
  // 取消上一次未完成的请求
  if (summaryController) {
    summaryController.abort()
  }
  const controller = new AbortController()
  summaryController = controller
  summaryLoading.value = true
  summaryError.value = ''

  try {
    // 仅拉取前 5 条最高优先级
    const data = await fetchHotspots(
      { page: 1, page_size: 5, sort_by: 'priority', sort_order: 'desc' },
      controller.signal,
    )
    summaryItems.value = data.items
    totalHotspots.value = data.total
  } catch (err) {
    if (err instanceof HotspotAbortError) return
    if (err instanceof HotspotApiError) {
      summaryError.value = err.message
    } else {
      summaryError.value = '加载热点摘要失败'
    }
  } finally {
    if (summaryController === controller) {
      summaryLoading.value = false
      summaryController = null
    }
  }
}

function goToHotspots() {
  router.push({ name: 'hotspots' })
}

onMounted(() => {
  loadSummary()
})

onBeforeUnmount(() => {
  if (summaryController) {
    summaryController.abort()
  }
})
</script>

<style scoped>
.dashboard {
  max-width: 1200px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.hotspot-summary-state {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}

.summary-item-title {
  cursor: pointer;
  font-weight: 600;
  color: var(--primary-color, #18a058);
  /* 长标题（含中文/英文）在窄屏正常换行，不撑破卡片 */
  overflow-wrap: anywhere;
  word-break: break-word;
}

.summary-item-title:hover {
  text-decoration: underline;
}

/* 移动端：统计与列表更紧凑，不横向溢出 */
@media (max-width: 767px) {
  .dashboard {
    max-width: 100%;
  }
}
</style>
