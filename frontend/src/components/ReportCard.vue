<template>
  <n-card
    class="report-card"
    :class="{ active: selected }"
    size="small"
    hoverable
    :focusable="true"
    tabindex="0"
    @click="$emit('select', item.id)"
    @keydown.enter="$emit('select', item.id)"
  >
    <template #header>
      <div class="report-card__title-row">
        <n-tooltip v-if="item.title" trigger="hover">
          <template #trigger>
            <span class="report-card__title" :title="item.title">{{ item.title }}</span>
          </template>
          {{ item.title }}
        </n-tooltip>
        <span v-else class="report-card__title report-card__title--muted">(无标题)</span>
        <n-tag size="small" round>{{ typeMeta.label }}</n-tag>
      </div>
    </template>

    <div class="report-card__body">
      <div class="report-card__tags">
        <n-tag v-if="item.subscription_id" size="tiny" :bordered="false" type="info">
          订阅 ID：{{ shortId(item.subscription_id) }}
        </n-tag>
        <n-tag size="tiny" :bordered="false">
          {{ item.item_count }} 条热点
        </n-tag>
      </div>

      <div v-if="timeRangeText" class="report-card__meta">
        <span class="report-card__meta-label">时间范围：</span>
        <span class="report-card__meta-value">{{ timeRangeText }}</span>
      </div>

      <div class="report-card__footer">
        <span class="report-card__time">
          生成：{{ formatRelativeTime(item.generated_at) }}
        </span>
        <n-button text size="tiny" type="primary" :focusable="false">
          查看详情
        </n-button>
      </div>
    </div>
  </n-card>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { NCard, NTag, NTooltip, NButton } from 'naive-ui'
import { formatRelativeTime } from '@/utils/hotspot'
import { getReportTypeMeta, type ReportListItem } from '@/types/report'

const props = defineProps<{
  item: ReportListItem
  selected?: boolean
}>()

defineEmits<{
  select: [id: string]
}>()

const typeMeta = computed(() => getReportTypeMeta(props.item.report_type))

const timeRangeText = computed(() => {
  if (!props.item.window_start && !props.item.window_end) return null
  const start = formatDate(props.item.window_start)
  const end = formatDate(props.item.window_end)
  if (start && end) return `${start} ~ ${end}`
  if (start) return `从 ${start}`
  if (end) return `至 ${end}`
  return null
})

function formatDate(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString(undefined, { month: '2-digit', day: '2-digit' })
}

function shortId(id: string): string {
  if (id.length > 8) return `${id.slice(0, 8)}...`
  return id
}
</script>

<style scoped>
.report-card {
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.report-card:focus-visible {
  outline: 2px solid var(--primary-color, #18a058);
  outline-offset: 2px;
}

.report-card.active {
  border-color: var(--primary-color, #18a058);
}

.report-card__title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.report-card__title {
  font-weight: 600;
  font-size: 15px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: inline-block;
  max-width: 100%;
}

.report-card__title--muted {
  color: var(--text-color-3, #999);
  font-weight: 400;
  font-style: italic;
}

.report-card__body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.report-card__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.report-card__meta {
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-color-2, #555);
}

.report-card__meta-label {
  color: var(--text-color-3, #999);
}

.report-card__meta-value {
  color: var(--text-color-2, #555);
}

.report-card__footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.report-card__time {
  font-variant-numeric: tabular-nums;
}
</style>