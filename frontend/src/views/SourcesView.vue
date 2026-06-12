<template>
  <div class="sources-page">
    <!-- 页面头部 -->
    <div class="sources-header">
      <div>
        <h2 class="sources-title">数据源管理</h2>
        <p class="sources-subtitle">
          共 {{ store.total }} 个数据源
          <span v-if="store.status === 'loading'" class="sources-loading-hint">（加载中…）</span>
        </p>
      </div>
      <n-button type="primary" size="small" @click="openCreateDrawer">
        <template #icon>
          <n-icon><AddIcon /></n-icon>
        </template>
        新建数据源
      </n-button>
    </div>

    <!-- 说明卡片 -->
    <n-card size="small" class="info-card">
      <n-text depth="3" style="font-size: 13px">
        数据源定义系统从哪里获取热点内容。RSS 需要配置 Feed URL，Hacker News 使用 Algolia Search API，
        Twitter 需要在设置页面配置 API Key。
      </n-text>
    </n-card>

    <!-- 列表区域 -->
    <div class="sources-list">
      <!-- 加载中骨架屏 -->
      <template v-if="firstLoad && store.status === 'loading'">
        <n-card v-for="n in 3" :key="`sk-${n}`" size="small" class="skeleton-card">
          <n-skeleton text :repeat="3" />
        </n-card>
      </template>

      <!-- 错误状态 -->
      <n-result
        v-else-if="store.error && store.sources.length === 0"
        status="error"
        title="加载失败"
        :description="store.error"
      >
        <template #footer>
          <n-button size="small" @click="refresh">重试</n-button>
        </template>
      </n-result>

      <!-- 空状态 -->
      <n-empty
        v-else-if="store.sources.length === 0"
        description="还没有数据源"
      >
        <template #extra>
          <n-text depth="3">点击"新建数据源"添加可用的数据源</n-text>
        </template>
      </n-empty>

      <!-- 数据源卡片列表 -->
      <template v-else>
        <n-card
          v-for="item in store.sources"
          :key="item.id"
          size="small"
          class="source-card"
        >
          <div class="source-card-content">
            <!-- 左侧：状态和基本信息 -->
            <div class="source-info">
              <div class="source-header">
                <n-tag :type="item.enabled ? 'success' : 'default'" size="small" round>
                  {{ item.enabled ? '已启用' : '已停用' }}
                </n-tag>
                <n-tag :type="getSourceTypeColor(item.source_type)" size="small">
                  {{ getSourceTypeLabel(item.source_type) }}
                </n-tag>
                <n-tag v-if="item.requires_api_key" size="small" type="warning">
                  需要 API Key
                </n-tag>
              </div>

              <h3 class="source-name" @click="openEditDrawer(item.id)">
                {{ item.name }}
              </h3>

              <p class="source-code">{{ getSourceCodeLabel(item.code) }}</p>

              <!-- 配置摘要 -->
              <div class="source-config-summary">
                <span v-if="item.has_api_key_configured" class="config-badge config-badge--success">
                  🔑 API Key 已配置
                </span>
                <span v-else-if="item.requires_api_key" class="config-badge config-badge--warning">
                  ⚠️ API Key 未配置
                </span>
                <span class="config-text">{{ item.configuration_summary || '未配置' }}</span>
              </div>

              <!-- 健康状态 -->
              <div v-if="item.health_status || item.last_success_at || item.last_failure_at" class="source-health">
                <n-tag
                  v-if="item.health_status"
                  :type="getHealthStatusColor(item.health_status)"
                  size="tiny"
                >
                  {{ getHealthStatusLabel(item.health_status) }}
                </n-tag>
                <span v-if="item.last_success_at" class="health-time">
                  最近成功: {{ formatTime(item.last_success_at) }}
                </span>
                <span v-if="item.last_failure_at" class="health-time health-time--error">
                  最近失败: {{ formatTime(item.last_failure_at) }}
                </span>
              </div>
            </div>

            <!-- 右侧：操作按钮 -->
            <div class="source-actions">
              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    :type="item.enabled ? 'warning' : 'primary'"
                    quaternary
                    circle
                    @click.stop="handleToggle(item)"
                  >
                    <template #icon>
                      <n-icon>
                        <PauseIcon v-if="item.enabled" />
                        <PlayIcon v-else />
                      </n-icon>
                    </template>
                  </n-button>
                </template>
                {{ item.enabled ? '停用数据源' : '启用数据源' }}
              </n-tooltip>

              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    circle
                    @click.stop="openEditDrawer(item.id)"
                  >
                    <template #icon>
                      <n-icon><EditIcon /></n-icon>
                    </template>
                  </n-button>
                </template>
                编辑数据源
              </n-tooltip>

              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    circle
                    type="error"
                    @click.stop="openDeleteConfirm(item)"
                  >
                    <template #icon>
                      <n-icon><DeleteIcon /></n-icon>
                    </template>
                  </n-button>
                </template>
                删除数据源
              </n-tooltip>
            </div>
          </div>
        </n-card>
      </template>
    </div>

    <!-- 创建/编辑 Drawer -->
    <SourceFormDrawer
      v-model:show="drawerVisible"
      :mode="drawerMode"
      :source-id="currentSourceId"
      :initial-data="drawerInitialData"
      :saving="store.status === 'saving'"
      :error="store.saveError"
      @submit="handleSubmit"
      @cancel="closeDrawer"
    />

    <!-- 删除确认弹窗 -->
    <n-modal
      v-model:show="deleteConfirmVisible"
      preset="dialog"
      type="error"
      title="确认删除"
      :content="`确定要删除数据源「${deletingSourceName}」吗？删除后将无法恢复。`"
      positive-text="删除"
      negative-text="取消"
      :loading="deleting"
      @positive-click="handleDelete"
      @negative-click="closeDeleteConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, defineComponent, h } from 'vue'
import { useMessage } from 'naive-ui'
import {
  NCard,
  NButton,
  NTag,
  NIcon,
  NEmpty,
  NResult,
  NSkeleton,
  NText,
  NTooltip,
  NModal,
} from 'naive-ui'
import {
  useSourcesStore,
} from '@/stores/sources'
import {
  getSourceTypeLabel,
  getSourceCodeLabel,
  type DataSourceMasked,
  type SourceType,
  type DataSourceCreate,
  type DataSourceUpdate,
} from '@/api/sources'
import SourceFormDrawer from '@/components/SourceFormDrawer.vue'

// 简单的 SVG 图标组件
const AddIcon = defineComponent({
  render: () => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', fill: 'currentColor', style: 'width:1em;height:1em' }, [
    h('path', { d: 'M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z' })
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

const store = useSourcesStore()
const message = useMessage()

const firstLoad = ref(true)

// Drawer 状态
const drawerVisible = ref(false)
const drawerMode = ref<'create' | 'edit'>('create')
const currentSourceId = ref<string | null>(null)
const drawerInitialData = ref<Record<string, unknown> | null>(null)

// 删除确认状态
const deleteConfirmVisible = ref(false)
const deletingSourceId = ref<string | null>(null)
const deletingSourceName = ref('')
const deleting = ref(false)

// --- 工具函数 ---
function getSourceTypeColor(type: SourceType): 'success' | 'info' | 'warning' | 'error' | 'default' {
  const colors: Record<SourceType, 'success' | 'info' | 'warning' | 'error' | 'default'> = {
    social: 'info',
    forum: 'success',
    blog: 'warning',
    code: 'default',
    search: 'default',
    news: 'success',
  }
  return colors[type] || 'default'
}

function getHealthStatusColor(status: string): 'success' | 'warning' | 'error' | 'default' {
  if (status === 'healthy' || status === 'ok') return 'success'
  if (status === 'degraded' || status === 'warning') return 'warning'
  if (status === 'unhealthy' || status === 'error') return 'error'
  return 'default'
}

function getHealthStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    healthy: '健康',
    ok: '正常',
    degraded: '降级',
    warning: '警告',
    unhealthy: '异常',
    error: '错误',
    unknown: '未知',
  }
  return labels[status] || status
}

function formatTime(isoString: string): string {
  const date = new Date(isoString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)

  if (diffMins < 1) return '刚刚'
  if (diffMins < 60) return `${diffMins} 分钟前`
  if (diffHours < 24) return `${diffHours} 小时前`
  if (diffDays < 7) return `${diffDays} 天前`
  return date.toLocaleDateString('zh-CN')
}

// --- Drawer 操作 ---
function openCreateDrawer() {
  drawerMode.value = 'create'
  currentSourceId.value = null
  drawerInitialData.value = null
  drawerVisible.value = true
}

async function openEditDrawer(sourceId: string) {
  drawerMode.value = 'edit'
  currentSourceId.value = sourceId

  // 加载数据源详情
  try {
    await store.loadSource(sourceId)
    const source = store.currentSource
    if (source) {
      drawerInitialData.value = {
        name: source.name,
        code: source.code,
        source_type: source.source_type,
        enabled: source.enabled,
        trust_level: source.trust_level,
        requires_api_key: source.requires_api_key,
        configuration: source.configuration,
      }
    }
  } catch {
    message.error('加载数据源详情失败')
    return
  }

  drawerVisible.value = true
}

function closeDrawer() {
  drawerVisible.value = false
  store.clearError()
}

// --- 启停切换 ---
async function handleToggle(item: DataSourceMasked) {
  try {
    if (item.enabled) {
      await store.toggleSource(item.id, false)
      message.success('数据源已停用')
    } else {
      await store.toggleSource(item.id, true)
      message.success('数据源已启用')
    }
  } catch (err) {
    const apiErr = err as { message?: string }
    message.error(apiErr.message || '切换状态失败')
  }
}

// --- 删除确认 ---
function openDeleteConfirm(item: DataSourceMasked) {
  deletingSourceId.value = item.id
  deletingSourceName.value = item.name
  deleteConfirmVisible.value = true
}

function closeDeleteConfirm() {
  deleteConfirmVisible.value = false
  deletingSourceId.value = null
  deletingSourceName.value = ''
}

async function handleDelete() {
  if (!deletingSourceId.value) return

  deleting.value = true
  try {
    await store.removeSource(deletingSourceId.value)
    message.success('数据源已删除')
    closeDeleteConfirm()
  } catch (err) {
    const apiErr = err as { message?: string }
    message.error(apiErr.message || '删除失败')
    throw err // 阻止弹窗关闭
  } finally {
    deleting.value = false
  }
}

// --- 表单提交 ---
async function handleSubmit(data: Record<string, unknown>) {
  try {
    if (drawerMode.value === 'create') {
      await store.addSource(data as unknown as DataSourceCreate)
      message.success('数据源创建成功')
    } else if (currentSourceId.value) {
      await store.editSource(currentSourceId.value, data as unknown as DataSourceUpdate)
      message.success('数据源更新成功')
    }
    closeDrawer()
  } catch {
    // 错误已由 store 处理
  }
}

// --- 刷新 ---
function refresh() {
  store.loadSources()
}

// --- 生命周期 ---
onMounted(async () => {
  firstLoad.value = store.sources.length === 0
  await store.loadSources()
  firstLoad.value = false
})
</script>

<style scoped>
.sources-page {
  max-width: 960px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.sources-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.sources-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.sources-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.sources-loading-hint {
  color: var(--primary-color, #18a058);
}

.info-card {
  border-radius: 8px;
  background: var(--n-color-hover, #f5f5f5);
}

.sources-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
}

.source-card {
  border-radius: 8px;
  transition: box-shadow 0.2s ease;
}

.source-card:hover {
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.08);
}

.source-card-content {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.source-info {
  flex: 1;
  min-width: 0;
}

.source-header {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.source-name {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  color: var(--text-color-1, #333);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-name:hover {
  color: var(--primary-color, #18a058);
}

.source-code {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.source-config-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.config-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
}

.config-badge--success {
  background: rgba(24, 160, 88, 0.1);
  color: #18a058;
}

.config-badge--warning {
  background: rgba(208, 58, 80, 0.1);
  color: #d03a50;
}

.config-text {
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.source-health {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.health-time {
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.health-time--error {
  color: #d03a50;
}

.source-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}

/* 移动端适配 */
@media (max-width: 767px) {
  .sources-page {
    max-width: 100%;
  }

  .source-card-content {
    flex-direction: column;
  }

  .source-actions {
    width: 100%;
    justify-content: flex-end;
    padding-top: 8px;
    border-top: 1px solid var(--border-color, #f0f0f0);
  }

  .source-header {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>