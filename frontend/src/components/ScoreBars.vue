<template>
  <div class="score-bars" :class="{ compact }">
    <div v-for="dim in dimensions" :key="dim.key" class="score-bar">
      <div class="score-bar__label">
        <n-tooltip trigger="hover">
          <template #trigger>
            <span class="score-bar__label-text" :class="{ emphasis: dim.key === 'priority' }">
              {{ dim.label }}
            </span>
          </template>
          {{ dim.description }}
        </n-tooltip>
        <span class="score-bar__value" :class="{ emphasis: dim.key === 'priority' }">
          {{ formatScoreValue(dim.value) }}
        </span>
      </div>
      <n-progress
        :percentage="normalizeScore(dim.value)"
        :type="compact ? 'line' : 'line'"
        :height="compact ? 6 : 8"
        :show-indicator="false"
        :color="progressColor(dim.key, dim.value)"
        :border-radius="3"
        :fill-border-radius="3"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { NProgress, NTooltip } from 'naive-ui'
import { normalizeScore } from '@/utils/hotspot'
import { SCORE_DIMENSIONS, type ScoreDimensionMeta } from '@/types/hotspot'

const props = withDefaults(
  defineProps<{
    scores: Partial<Record<'relevance' | 'confidence' | 'heat' | 'freshness' | 'priority', number>>
    compact?: boolean
  }>(),
  { compact: false },
)

const dimensions = SCORE_DIMENSIONS.map((dim: ScoreDimensionMeta) => ({
  key: dim.key,
  label: dim.label,
  description: dim.description,
  value: props.scores[dim.key] ?? 0,
}))

// 分数显示：保留整数，不把 0 当缺失（0 是有效分）
function formatScoreValue(value: number | undefined | null): string {
  if (value === null || value === undefined) return '0'
  return Math.round(value).toString()
}

function progressColor(
  key: 'relevance' | 'confidence' | 'heat' | 'freshness' | 'priority',
  value: number,
): string {
  // priority 使用强调色，其余按分值渐变（颜色不是唯一信息载体，文字始终存在）
  if (key === 'priority') {
    return '#18a058'
  }
  const v = normalizeScore(value)
  if (v >= 80) return '#2080f0'
  if (v >= 50) return '#f0a020'
  return '#d03050'
}
</script>

<style scoped>
.score-bars {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.score-bars.compact {
  gap: 4px;
}

.score-bar__label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--text-color-2, #666);
}

.score-bar__label-text {
  cursor: help;
}

.score-bar__label-text.emphasis {
  font-weight: 600;
}

.score-bar__value {
  font-variant-numeric: tabular-nums;
}

.score-bar__value.emphasis {
  font-weight: 700;
  color: var(--primary-color, #18a058);
}
</style>
