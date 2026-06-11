<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    placement="right"
    @update:show="(v) => $emit('update:show', v)"
  >
    <n-drawer-content
      :title="reportTitle"
      closable
      :native-scrollbar="false"
    >
      <!-- 加载状态 -->
      <div v-if="detailLoading" class="detail-state">
        <n-spin size="medium" />
        <p class="detail-state__text">加载中…</p>
      </div>

      <!-- 错误状态 -->
      <div v-else-if="detailError" class="detail-state">
        <n-result status="error" :title="detailError" description="无法加载该报告详情">
          <template #footer>
            <n-button size="small" @click="$emit('retry')">重试</n-button>
          </template>
        </n-result>
      </div>

      <!-- 报告内容 -->
      <template v-else-if="report">
        <n-space vertical :size="16">
          <!-- 基础信息 -->
          <div class="detail-meta-grid">
            <div class="detail-meta-item">
              <span class="detail-meta-label">报告类型</span>
              <span class="detail-meta-value">{{ typeMeta.label }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">热点数量</span>
              <span class="detail-meta-value">{{ report.item_count }}</span>
            </div>
            <div class="detail-meta-item">
              <span class="detail-meta-label">生成时间</span>
              <span class="detail-meta-value">{{ formatTime(report.generated_at) }}</span>
            </div>
            <div v-if="report.window_start || report.window_end" class="detail-meta-item">
              <span class="detail-meta-label">时间范围</span>
              <span class="detail-meta-value">{{ timeRangeText }}</span>
            </div>
          </div>

          <!-- 统计数据（从 Markdown 中提取） -->
          <div v-if="statistics.length > 0">
            <div class="detail-section-title">统计数据</div>
            <n-space vertical :size="8">
              <div v-for="(stat, idx) in statistics" :key="`stat-${idx}`" class="detail-stat">
                <span class="detail-stat__label">{{ stat.label }}</span>
                <span class="detail-stat__value">{{ stat.value }}</span>
              </div>
            </n-space>
          </div>

          <!-- 热点列表（从 Markdown 中提取） -->
          <div v-if="topHotspots.length > 0">
            <div class="detail-section-title">Top 热点</div>
            <n-space vertical :size="10">
              <n-card
                v-for="(hotspot, idx) in topHotspots"
                :key="`hotspot-${idx}`"
                size="small"
                :bordered="true"
              >
                <template #header>
                  <div class="detail-hotspot-header">
                    <span class="detail-hotspot-title">{{ hotspot.title }}</span>
                  </div>
                </template>
                <p v-if="hotspot.summary" class="detail-hotspot-summary">{{ hotspot.summary }}</p>
                <n-space :size="4" style="flex-wrap: wrap">
                  <n-tag v-if="hotspot.source" size="tiny" :bordered="false" type="info">
                    {{ hotspot.source }}
                  </n-tag>
                  <n-tag v-if="hotspot.priority" size="tiny" :bordered="false" type="warning">
                    优先级：{{ hotspot.priority }}
                  </n-tag>
                </n-space>
                <div v-if="hotspot.url" style="margin-top: 8px">
                  <n-button
                    text
                    size="small"
                    type="primary"
                    @click="openUrl(hotspot.url)"
                  >
                    查看原文
                  </n-button>
                </div>
              </n-card>
            </n-space>
          </div>

          <!-- Markdown 内容（安全渲染） -->
          <div v-if="report.markdown" class="detail-markdown-section">
            <div class="detail-section-title">报告正文</div>
            <div class="detail-markdown">
              <template v-for="(block, idx) in parsedMarkdown" :key="`md-${idx}`">
                <!--标题 -->
                <h1 v-if="block.type === 'h1'" class="md-h1">{{ block.content }}</h1>
                <h2 v-else-if="block.type === 'h2'" class="md-h2">{{ block.content }}</h2>
                <h3 v-else-if="block.type === 'h3'" class="md-h3">{{ block.content }}</h3>
                <h4 v-else-if="block.type === 'h4'" class="md-h4">{{ block.content }}</h4>

                <!-- 段落 -->
                <p v-else-if="block.type === 'p'" class="md-p">{{ block.content }}</p>

                <!-- 列表项 -->
                <li v-else-if="block.type === 'li'" class="md-li">
                  <template v-if="block.url">
                    <n-button text size="small" type="primary" @click="openUrl(block.url)">
                      {{ block.content }}
                    </n-button>
                  </template>
                  <template v-else>{{ block.content }}</template>
                </li>

                <!-- 有序列表项 -->
                <template v-else-if="block.type === 'ol'">
                  <div class="md-ol-item">
                    <span class="md-ol-number">{{ block.number }}.</span>
                    <template v-if="block.url">
                      <n-button text size="small" type="primary" @click="openUrl(block.url)">
                        {{ block.content }}
                      </n-button>
                    </template>
                    <template v-else>{{ block.content }}</template>
                  </div>
                </template>

                <!-- 引用 -->
                <blockquote v-else-if="block.type === 'blockquote'" class="md-blockquote">
                  {{ block.content }}
                </blockquote>

                <!-- 代码块 -->
                <pre v-else-if="block.type === 'code'" class="md-code"><code>{{ block.content }}</code></pre>
              </template>
            </div>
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
  NSpin,
  NResult,
  NButton,
  NCard,
} from 'naive-ui'
import { formatTime, isSafeHttpUrl } from '@/utils/hotspot'
import { getReportTypeMeta, type ReportDetail } from '@/types/report'

const props = defineProps<{
  show: boolean
  report: ReportDetail | null
  detailLoading: boolean
  detailError: string
}>()

defineEmits<{
  'update:show': [value: boolean]
  retry: []
}>()

// 响应式 Drawer 宽度
const drawerWidth = computed(() => {
  return window.innerWidth < 768 ? '100%' : 560
})

const _windowWidth = ref(window.innerWidth)
window.addEventListener('resize', () => {
  _windowWidth.value = window.innerWidth
})

const reportTitle = computed(() => props.report?.title || '报告详情')

const typeMeta = computed(() => getReportTypeMeta(props.report?.report_type))

const timeRangeText = computed(() => {
  if (!props.report) return ''
  const start = formatTime(props.report.window_start || '')
  const end = formatTime(props.report.window_end || '')
  if (start && end) return `${start} ~ ${end}`
  if (start) return `从 ${start}`
  if (end) return `至 ${end}`
  return ''
})

interface StatItem {
  label: string
  value: string
}

interface HotspotItem {
  title: string
  summary?: string
  source?: string
  priority?: string
  url?: string
}

interface MarkdownBlock {
  type: 'h1' | 'h2' | 'h3' | 'h4' | 'p' | 'li' | 'ol' | 'blockquote' | 'code' | 'hr'
  content?: string
  url?: string
  number?: number
}

// 解析 Markdown 文本为可渲染的安全块
function parseMarkdown(text: string): MarkdownBlock[] {
  if (!text) return []
  const blocks: MarkdownBlock[] = []
  const lines = text.split('\n')
  let olCounter = 0
  let inCodeBlock = false
  let codeContent: string[] = []

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    // 代码块开始/结束
    if (line.startsWith('```')) {
      if (!inCodeBlock) {
        inCodeBlock = true
        codeContent = []
      } else {
        blocks.push({ type: 'code', content: codeContent.join('\n') })
        inCodeBlock = false
        codeContent = []
      }
      continue
    }

    if (inCodeBlock) {
      codeContent.push(line)
      continue
    }

    // 空行
    if (line.trim() === '') continue

    // 标题
    const headingMatch = line.match(/^(#{1,4})\s+(.+)/)
    if (headingMatch) {
      const level = headingMatch[1].length
      const content = headingMatch[2].trim()
      blocks.push({ type: `h${level}` as MarkdownBlock['type'], content })
      continue
    }

    // 有序列表
    const olMatch = line.match(/^\d+\.\s+(.+)/)
    if (olMatch) {
      olCounter++
      const content = olMatch[1].trim()
      const url = extractUrl(content)
      blocks.push({
        type: 'ol',
        content: stripUrl(content),
        url,
        number: olCounter,
      })
      continue
    }

    // 无序列表
    const liMatch = line.match(/^[-*]\s+(.+)/)
    if (liMatch) {
      olCounter = 0
      const content = liMatch[1].trim()
      const url = extractUrl(content)
      blocks.push({
        type: 'li',
        content: stripUrl(content),
        url,
      })
      continue
    }

    // 引用
    if (line.startsWith('>')) {
      blocks.push({ type: 'blockquote', content: line.replace(/^>\s*/, '').trim() })
      continue
    }

    // 水平线
    if (/^[-*_]{3,}$/.test(line.trim())) {
      blocks.push({ type: 'hr' })
      continue
    }

    // 普通段落
    blocks.push({ type: 'p', content: line })
  }

  return blocks
}

// 从文本中提取安全 URL
function extractUrl(text: string): string | undefined {
  const urlRegex = /\[([^\]]+)\]\(([^)]+)\)/g
  const match = urlRegex.exec(text)
  if (match) {
    const url = match[2]
    if (isSafeHttpUrl(url)) return url
  }
  // 尝试直接匹配 URL
  const httpMatch = text.match(/https?:\/\/[^\s\)]+/)
  if (httpMatch && isSafeHttpUrl(httpMatch[0])) return httpMatch[0]
  return undefined
}

// 移除 Markdown链接标记，保留文本
function stripUrl(text: string): string {
  return text.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').trim()
}

// 提取统计数据（简单模式匹配）
function extractStatistics(markdown: string): StatItem[] {
  const stats: StatItem[] = []
  const lines = markdown.split('\n')
  const statPatterns = [
    /^(?:总计|总数|Total)\s*[：:]\s*(\d+)/i,
    /^(?:热点数|热点数量|Hotspots?)\s*[：:]\s*(\d+)/i,
    /^(?:报告时间|时间范围|Date|Range)\s*[：:]\s*(.+)/i,
  ]

  for (const line of lines) {
    for (const pattern of statPatterns) {
      const match = line.match(pattern)
      if (match) {
        const label = line.split(/[：:]/)[0].replace(/^[-*>\s]+/, '').trim()
        stats.push({ label, value: match[1].trim() })
        break
      }
    }
  }
  return stats
}

// 提取 Top 热点（从列表中提取）
function extractTopHotspots(markdown: string): HotspotItem[] {
  const hotspots: HotspotItem[] = []
  const lines = markdown.split('\n')
  let currentHotspot: Partial<HotspotItem> | null = null

  for (const line of lines) {
    // 检测热点标题（通常是 ## 或 ### 开头的标题，或列表项）
    const headingMatch = line.match(/^#{2,3}\s+(.+)/)
    const liMatch = line.match(/^[*-]\s+(.+)/)
    const olMatch = line.match(/^\d+\.\s+(.+)/)

    if (headingMatch) {
      if (currentHotspot && currentHotspot.title) {
        hotspots.push(currentHotspot as HotspotItem)
      }
      currentHotspot = { title: headingMatch[1].trim() }
    } else if (liMatch || olMatch) {
      const liOrOl = liMatch ?? olMatch
      if (!liOrOl) continue
      const content = liOrOl[1].trim()
      if (!currentHotspot?.title) {
        currentHotspot = { title: content }
      } else {
        // 提取额外信息
        const urlMatch = content.match(/\[([^\]]+)\]\(([^)]+)\)/)
        if (urlMatch && urlMatch[2] && isSafeHttpUrl(urlMatch[2])) {
          currentHotspot.url = urlMatch[2]
        }
        const priorityMatch = content.match(/优先级[：:]?\s*(\d+)/i)
        if (priorityMatch) {
          currentHotspot.priority = priorityMatch[1]
        }
      }
    } else if (line.startsWith('>')) {
      if (currentHotspot) {
        const summary = line.replace(/^>\s*/, '').trim()
        if (!currentHotspot.summary) {
          currentHotspot.summary = summary
        } else {
          currentHotspot.summary += ' ' + summary
        }
      }
    } else if (currentHotspot && !line.startsWith('#') && line.trim()) {
      // 描述性文本
      const text = line.replace(/^[-*>\s]+/, '').trim()
      if (text && !text.match(/^\d+\./)) {
        currentHotspot.summary = (currentHotspot.summary || '') + ' ' + text
      }
    }
  }

  if (currentHotspot?.title) {
    hotspots.push(currentHotspot as HotspotItem)
  }

  // 只保留前10 个
  return hotspots.slice(0, 10)
}

const parsedMarkdown = computed(() => {
  if (!props.report?.markdown) return []
  return parseMarkdown(props.report.markdown)
})

const statistics = computed(() => {
  if (!props.report?.markdown) return []
  return extractStatistics(props.report.markdown)
})

const topHotspots = computed(() => {
  if (!props.report?.markdown) return []
  return extractTopHotspots(props.report.markdown)
})

function openUrl(url: string) {
  if (isSafeHttpUrl(url)) {
    window.open(url, '_blank', 'noopener,noreferrer')
  }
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

.detail-section-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-color-1, #333);
  margin-bottom: 8px;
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

.detail-stat {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}

.detail-stat__label {
  color: var(--text-color-3, #999);
}

.detail-stat__value {
  color: var(--text-color-1, #333);
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.detail-hotspot-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.detail-hotspot-title {
  font-weight: 600;
  font-size: 14px;
}

.detail-hotspot-summary {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--text-color-2, #555);
  line-height: 1.5;
}

/* Markdown 渲染样式 */
.detail-markdown {
  font-size: 14px;
  line-height: 1.6;
  color: var(--text-color-2, #555);
}

.md-h1 {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-color-1, #333);
  margin: 0 0 12px;
  line-height: 1.3;
}

.md-h2 {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-color-1, #333);
  margin: 20px 0 10px;
  line-height: 1.3;
}

.md-h3 {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-color-1, #333);
  margin: 16px 0 8px;
  line-height: 1.3;
}

.md-h4 {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-color-1, #333);
  margin: 12px 0 6px;
}

.md-p {
  margin: 0 0 10px;
}

.md-li {
  list-style: disc;
  margin-left: 20px;
  margin-bottom: 4px;
}

.md-ol-item {
  display: flex;
  gap: 8px;
  margin-bottom: 4px;
}

.md-ol-number {
  color: var(--text-color-3, #999);
  min-width: 20px;
}

.md-blockquote {
  margin: 8px 0;
  padding: 8px 12px;
  border-left: 3px solid var(--primary-color, #18a058);
  background: var(--hover-color, #f5f5f5);
  color: var(--text-color-3, #999);
  font-style: italic;
}

.md-code {
  background: var(--hover-color, #f5f5f5);
  padding: 12px;
  border-radius: 4px;
  overflow-x: auto;
  font-size: 13px;
}

.md-hr {
  border: none;
  border-top: 1px solid var(--border-color, #e0e0e0);
  margin: 16px 0;
}

/* 移动端 */
@media (max-width: 767px) {
  .detail-meta-grid {
    grid-template-columns: 1fr;
  }

  .detail-stat {
    flex-direction: column;
    gap: 2px;
  }

  .detail-stat__value {
    text-align: left;
  }
}
</style>