<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    placement="right"
    @update:show="(v) => $emit('update:show', v)"
  >
    <n-drawer-content
      title="热点详情"
      closable
      :native-scrollbar="false"
    >
      <!-- 加载状态 -->
      <div v-if="detailLoading" class="detail-state">
        <n-spin size="medium" />
        <p class="detail-state__text">加载中…</p>
      </div>

      <!-- 错误状态：仅 Drawer 内显示错误，不影响列表 -->
      <div v-else-if="detailError" class="detail-state">
        <n-result status="error" :title="detailError" description="无法加载该热点详情">
          <template #footer>
            <n-button size="small" @click="$emit('retry')">重试</n-button>
          </template>
        </n-result>
      </div>

      <!-- 详情内容 -->
      <template v-else-if="hotspot">
        <n-space vertical :size="16">
          <!-- 基础信息 -->
          <div>
            <h2 class="detail-title">{{ hotspot.title || '(无标题)' }}</h2>
            <div class="detail-status-row">
              <n-tag :type="statusMeta.type" size="small" round>{{ statusMeta.label }}</n-tag>
              <n-tooltip trigger="hover">
                <template #trigger>
                  <n-tag size="tiny" :bordered="false">{{ statusMeta.description }}</n-tag>
                </template>
                {{ statusMeta.description }}
              </n-tooltip>
            </div>
            <p v-if="hotspot.original_title && hotspot.original_title !== hotspot.title" class="detail-original">
              原标题：{{ hotspot.original_title }}
            </p>
          </div>

          <n-divider style="margin: 4px 0" />

          <!-- 摘要 -->
          <div>
            <div class="detail-section-title">摘要</div>
            <p class="detail-summary">{{ hotspot.summary || '暂无摘要' }}</p>
          </div>

          <!-- 五维评分 -->
          <div>
            <div class="detail-section-title">五维评分</div>
            <ScoreBars
              :scores="{
                relevance: hotspot.relevance_score,
                confidence: hotspot.confidence_score,
                heat: hotspot.heat_score,
                freshness: hotspot.freshness_score,
                priority: hotspot.priority_score,
              }"
            />
          </div>

          <!-- 评分解释 -->
          <div v-if="scoreReasonEntries.length > 0">
            <div class="detail-section-title">评分解释</div>
            <n-space vertical :size="4">
              <div v-for="(entry, idx) in scoreReasonEntries" :key="`sr-${idx}`" class="detail-reason">
                <span class="detail-reason__label">{{ entry.label }}</span>
                <span class="detail-reason__value">{{ entry.value }}</span>
              </div>
            </n-space>
          </div>

          <!-- 基础元信息 -->
          <div class="detail-meta-grid">
            <div class="detail-meta-item">
              <span class="detail-meta-label">来源数</span>
              <span class="detail-meta-value">{{ hotspot.source_count }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">官方来源数</span>
              <span class="detail-meta-value">{{ hotspot.official_source_count }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">首次发布</span>
              <span class="detail-meta-value">{{ formatTime(hotspot.first_published_at) }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">首次发现</span>
              <span class="detail-meta-value">{{ formatTime(hotspot.first_discovered_at) }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">最后更新</span>
              <span class="detail-meta-value">{{ formatTime(hotspot.last_updated_at) }}</span>
            </div>
          </div>

          <!-- 来源证据 -->
          <div v-if="hotspot.sources && hotspot.sources.length > 0">
            <div class="detail-section-title">来源证据</div>
            <n-space vertical :size="10">
              <n-card
                v-for="source in sortedSources"
                :key="source.hotspot_source_id"
                size="small"
                :bordered="true"
              >
                <template #header>
                  <div class="detail-source-header">
                    <span class="detail-source-name">{{ source.source_name || '未知来源' }}</span>
                    <n-space :size="4">
                      <n-tag v-if="source.is_primary" size="tiny" type="primary" round>主要来源</n-tag>
                      <n-tag v-if="source.is_official" size="tiny" type="success" round>官方</n-tag>
                      <n-tag v-if="source.source_type" size="tiny" :bordered="false">{{ source.source_type }}</n-tag>
                    </n-space>
                  </div>
                </template>

                <p v-if="source.title" class="detail-source-title">{{ source.title }}</p>

                <n-space :size="4" style="flex-wrap: wrap">
                  <n-tag v-if="source.relationship_type" size="tiny" :bordered="false">
                    关系：{{ source.relationship_type }}
                  </n-tag>
                  <n-tag v-if="source.author_name" size="tiny" :bordered="false">
                    作者：{{ source.author_name }}
                  </n-tag>
                  <n-tag v-if="source.published_at" size="tiny" :bordered="false">
                    发布：{{ formatTime(source.published_at) }}
                  </n-tag>
                  <n-tag
                    v-for="eng in extractEngagement(source.engagement_metrics)"
                    :key="`eng-${source.hotspot_source_id}-${eng.label}`"
                    size="tiny"
                    :bordered="false"
                    type="info"
                  >
                    {{ eng.label }}：{{ eng.value }}
                  </n-tag>
                </n-space>

                <div v-if="hasSafeSourceUrl(source.source_url)" style="margin-top: 8px">
                  <n-button
                    text
                    size="small"
                    type="primary"
                    @click="openUrl(source.source_url as string)"
                  >
                    查看原文
                  </n-button>
                </div>
              </n-card>
            </n-space>
          </div>

          <!-- 订阅匹配 -->
          <div v-if="hotspot.subscription_matches && hotspot.subscription_matches.length > 0">
            <div class="detail-section-title">订阅匹配</div>
            <n-space vertical :size="10">
              <n-card
                v-for="match in hotspot.subscription_matches"
                :key="match.subscription_id"
                size="small"
                :bordered="true"
              >
                <template #header>
                  <span class="detail-source-name">{{ match.subscription_name || match.subscription_id }}</span>
                </template>
                <div class="detail-match-scores">
                  <span>相关性：{{ Math.round(match.relevance_score) }}</span>
                  <span>优先级：{{ Math.round(match.priority_score) }}</span>
                </div>
                <n-space v-if="flattenReasons(match.match_reasons).length > 0" :size="4" style="margin-top: 6px; flex-wrap: wrap">
                  <n-tag
                    v-for="(reason, idx) in flattenReasons(match.match_reasons)"
                    :key="`mr-${match.subscription_id}-${idx}`"
                    size="tiny"
                    :bordered="false"
                  >
                    {{ reason.label }}：{{ reason.value }}
                  </n-tag>
                </n-space>
              </n-card>
            </n-space>
          </div>
        </n-space>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  NDrawer,
  NDrawerContent,
  NSpace,
  NTag,
  NTooltip,
  NSpin,
  NResult,
  NButton,
  NCard,
  NDivider,
} from 'naive-ui'
import ScoreBars from '@/components/ScoreBars.vue'
import {
  extractEngagement,
  flattenReasons,
  formatTime,
  isSafeHttpUrl,
} from '@/utils/hotspot'
import {
  getVerificationStatusMeta,
  type HotspotDetailWithSources,
  type HotspotSourceEvidence,
} from '@/types/hotspot'

const props = defineProps<{
  show: boolean
  hotspot: HotspotDetailWithSources | null
  detailLoading: boolean
  detailError: string
}>()

defineEmits<{
  'update:show': [value: boolean]
  retry: []
}>()

// 响应式 Drawer 宽度：桌面适中，移动全屏
const drawerWidth = computed(() => {
  return window.innerWidth < 768 ? '100%' : 520
})

// 仅用于触发响应式（窗口尺寸变化时重算），无需在 SSR 下使用
const _windowWidth = ref(window.innerWidth)
window.addEventListener('resize', () => {
  _windowWidth.value = window.innerWidth
})

const statusMeta = computed(() =>
  getVerificationStatusMeta(props.hotspot?.verification_status ?? null),
)

const scoreReasonEntries = computed(() =>
  props.hotspot ? flattenReasons(props.hotspot.score_reasons) : [],
)

// primary 置顶，其余保持顺序
const sortedSources = computed<HotspotSourceEvidence[]>(() => {
  if (!props.hotspot?.sources) return []
  const list = [...props.hotspot.sources]
  return list.sort((a, b) => {
    if (a.is_primary === b.is_primary) return 0
    return a.is_primary ? -1 : 1
  })
})

function hasSafeSourceUrl(url: string | null | undefined): boolean {
  return isSafeHttpUrl(url)
}

function openUrl(url: string) {
  window.open(url, '_blank', 'noopener,noreferrer')
}
</script>

<style scoped>
.detail-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 48px 0;
  gap: 12px;
}

.detail-state__text {
  color: var(--text-color-3, #999);
  font-size: 13px;
}

.detail-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  line-height: 1.3;
}

.detail-status-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
  flex-wrap: wrap;
}

.detail-original {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--text-color-3, #999);
}

.detail-section-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-color-1, #333);
  margin-bottom: 8px;
}

.detail-summary {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--text-color-2, #555);
}

.detail-meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 8px 16px;
}

.detail-meta-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.detail-meta-label {
  font-size: 11px;
  color: var(--text-color-3, #999);
}

.detail-meta-value {
  font-size: 13px;
  color: var(--text-color-1, #333);
  word-break: break-word;
}

.detail-reason {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}

.detail-reason__label {
  color: var(--text-color-3, #999);
  text-transform: capitalize;
}

.detail-reason__value {
  color: var(--text-color-1, #333);
  text-align: right;
  word-break: break-word;
}

.detail-source-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.detail-source-name {
  font-weight: 600;
  font-size: 14px;
}

.detail-source-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--text-color-2, #555);
}

.detail-match-scores {
  display: flex;
  gap: 16px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

/* 移动端：来源 header / 评分原因行竖排，meta-grid 单列，防止窄屏挤压溢出 */
@media (max-width: 767px) {
  .detail-source-header {
    flex-direction: column;
    align-items: flex-start;
  }

  .detail-reason {
    flex-direction: column;
    gap: 2px;
  }

  .detail-reason__value {
    text-align: left;
  }

  .detail-meta-grid {
    grid-template-columns: 1fr;
  }

  .detail-match-scores {
    flex-wrap: wrap;
    gap: 8px 16px;
  }
}

</style>
