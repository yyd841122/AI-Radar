<template>
  <div class="dashboard">
    <n-grid :cols="2" :x-gap="16" :y-gap="16" responsive="screen" item-responsive>
      <n-gi span="2">
        <n-card title="AI Hot Radar Dashboard" size="small">
          <n-space vertical>
            <n-text>项目：{{ healthStore.healthData?.service || 'AI Hot Radar' }}</n-text>
            <n-text>版本：{{ healthStore.healthData?.version || '0.1.0' }}</n-text>
            <n-text>环境：{{ healthStore.healthData?.environment || 'Not available yet' }}</n-text>
            <n-text>MVP 状态：开发中 (T002 骨架初始化)</n-text>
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
            <n-text depth="3">TwitterAPI.io — Not configured</n-text>
            <n-text depth="3">Hacker News — Not available yet</n-text>
            <n-text depth="3">RSS / Atom — Not available yet</n-text>
          </n-space>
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
        <n-card title="热点统计" size="small">
          <n-space vertical>
            <n-statistic label="最近热点" :value="0" />
            <n-text depth="3">No data yet</n-text>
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
import { computed } from 'vue'
import { NCard, NGrid, NGi, NText, NTag, NButton, NSpace, NStatistic } from 'naive-ui'
import { useHealthStore, type ConnectionStatus } from '@/stores/health'

const healthStore = useHealthStore()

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
</script>

<style scoped>
.dashboard {
  max-width: 1200px;
}
</style>
