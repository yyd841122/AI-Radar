<template>
  <n-card
    class="hotspot-card"
    :class="{ active: selected }"
    size="small"
    hoverable
    :focusable="true"
    tabindex="0"
    @click="$emit('select', item.id)"
    @keydown.enter="$emit('select', item.id)"
  >
    <template #header>
      <div class="hotspot-card__title-row">
        <n-tooltip v-if="item.title" trigger="hover">
          <template #trigger>
            <span class="hotspot-card__title" :title="item.title">{{ item.title }}</span>
          </template>
          {{ item.title }}
        </n-tooltip>
        <span v-else class="hotspot-card__title hotspot-card__title--muted">(无标题)</span>
        <n-tag :type="statusMeta.type" size="small" round>
          {{ statusMeta.label }}
        </n-tag>
      </div>
    </template>

    <div class="hotspot-card__body">
      <p v-if="item.summary" class="hotspot-card__summary">{{ item.summary }}</p>
      <p v-else class="hotspot-card__summary hotspot-card__summary--muted">暂无摘要</p>

      <div class="hotspot-card__tags">
        <n-tag size="tiny" :bordered="false" type="info">
          {{ item.source_count }} 个来源
        </n-tag>
        <n-tag v-if="item.official_source_count > 0" size="tiny" :bordered="false" type="success">
          {{ item.official_source_count }} 个官方来源
        </n-tag>
        <n-tag v-if="item.primary_source" size="tiny" :bordered="false">
          {{ item.primary_source }}
        </n-tag>
      </div>

      <ScoreBars
        compact
        :scores="{
          relevance: item.relevance_score,
          confidence: item.confidence_score,
          heat: item.heat_score,
          freshness: item.freshness_score,
          priority: item.priority_score,
        }"
      />

      <div class="hotspot-card__footer">
        <span class="hotspot-card__time">
          发布：{{ formatRelativeTime(item.first_published_at) }}
        </span>
        <n-button
          v-if="hasSafeUrl"
          text
          size="tiny"
          type="primary"
          :focusable="false"
          @click.stop="openPrimaryUrl"
        >
          查看原文
        </n-button>
      </div>
    </div>
  </n-card>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { NCard, NTag, NTooltip, NButton } from 'naive-ui'
import ScoreBars from '@/components/ScoreBars.vue'
import { formatRelativeTime, isSafeHttpUrl } from '@/utils/hotspot'
import { getVerificationStatusMeta, type HotspotListItem } from '@/types/hotspot'

const props = defineProps<{
  item: HotspotListItem
  selected?: boolean
}>()

defineEmits<{
  select: [id: string]
}>()

const statusMeta = computed(() => getVerificationStatusMeta(props.item.verification_status))

const hasSafeUrl = computed(() => isSafeHttpUrl(props.item.primary_url))

function openPrimaryUrl() {
  const url = props.item.primary_url
  if (url) {
    // 安全外链：新标签打开，防止 window.opener 攻击
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}
</script>

<style scoped>
.hotspot-card {
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.hotspot-card:focus-visible {
  outline: 2px solid var(--primary-color, #18a058);
  outline-offset: 2px;
}

.hotspot-card.active {
  border-color: var(--primary-color, #18a058);
}

.hotspot-card__title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.hotspot-card__title {
  font-weight: 600;
  font-size: 15px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: inline-block;
  max-width: 100%;
}

.hotspot-card__title--muted {
  color: var(--text-color-3, #999);
  font-weight: 400;
  font-style: italic;
}

.hotspot-card__summary {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-color-2, #555);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 0;
}

.hotspot-card__summary--muted {
  color: var(--text-color-3, #999);
  font-style: italic;
}

.hotspot-card__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 8px;
}

.hotspot-card__footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.hotspot-card__time {
  font-variant-numeric: tabular-nums;
}
</style>
