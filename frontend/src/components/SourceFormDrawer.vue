<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    placement="right"
    to="body"
    class="source-form-drawer"
    @update:show="onDrawerUpdate"
  >
    <n-drawer-content :title="drawerTitle" :native-scrollbar="false" closable>
      <n-form
        ref="formRef"
        :model="formData"
        label-placement="top"
        require-mode="asterisk"
      >
        <!-- 数据源类型 -->
        <n-form-item
          v-if="mode === 'create'"
          label="数据源类型"
          path="code"
          :rule="codeRule"
        >
          <n-select
            v-model:value="formData.code"
            :options="sourceTypeOptions"
            placeholder="选择数据源类型"
            @update:value="onSourceTypeChange"
          />
        </n-form-item>

        <!-- 已有类型显示（编辑模式） -->
        <n-form-item v-else label="数据源类型">
          <n-input :value="getSourceCodeLabel(formData.code as string)" disabled />
        </n-form-item>

        <!-- 名称 -->
        <n-form-item label="显示名称" path="name" :rule="nameRule">
          <n-input
            v-model:value="formData.name"
            placeholder="例如：我的技术博客"
            clearable
          />
        </n-form-item>

        <!-- 信任级别 -->
        <n-form-item label="信任级别" path="trust_level">
          <n-slider
            v-model:value="formData.trust_level"
            :min="0"
            :max="100"
            :step="10"
            :marks="trustLevelMarks"
          />
          <n-text depth="3" style="margin-left: 12px">
            {{ formData.trust_level }}
          </n-text>
        </n-form-item>

        <!-- RSS 配置 -->
        <template v-if="formData.code === 'rss'">
          <n-divider>RSS 配置</n-divider>

          <n-form-item label="Feed URLs" path="feed_urls" :rule="feedUrlsRule">
            <n-dynamic-input
              v-model:value="formData.feed_urls"
              preset="pair"
              placeholder="https://example.com/feed.xml"
              :min="1"
            />
            <template #feedback>
              <n-text depth="3" style="font-size: 12px">
                输入 RSS/Atom Feed 的完整 URL
              </n-text>
            </template>
          </n-form-item>

          <n-form-item label="是否为官方来源" path="official">
            <n-switch v-model:value="formData.official" />
          </n-form-item>

          <n-form-item label="请求超时 (秒)" path="request_timeout_seconds">
            <n-input-number
              v-model:value="formData.request_timeout_seconds"
              :min="1"
              :max="60"
              style="width: 120px"
            />
          </n-form-item>

          <n-form-item label="每个 Feed 最大条目数" path="max_items_per_feed">
            <n-input-number
              v-model:value="formData.max_items_per_feed"
              :min="1"
              :max="500"
              style="width: 120px"
            />
          </n-form-item>
        </template>

        <!-- HackerNews 配置 -->
        <template v-if="formData.code === 'hackernews'">
          <n-divider>Hacker News 配置</n-divider>

          <n-form-item label="API 基础 URL" path="base_url">
            <n-input
              v-model:value="formData.base_url"
              placeholder="https://hn.algolia.com/api/v1"
              clearable
            />
            <template #feedback>
              <n-text depth="3" style="font-size: 12px">
                默认使用 Hacker News Algolia API，留空使用默认值
              </n-text>
            </template>
          </n-form-item>

          <n-form-item label="Tags" path="tags">
            <n-select
              v-model:value="formData.tags"
              multiple
              :options="hnTagsOptions"
              placeholder="选择 HN tags"
            />
          </n-form-item>

          <n-form-item label="最小分数" path="minimum_points">
            <n-input-number
              v-model:value="formData.minimum_points"
              :min="0"
              style="width: 120px"
            />
          </n-form-item>

          <n-form-item label="最小评论数" path="minimum_comments">
            <n-input-number
              v-model:value="formData.minimum_comments"
              :min="0"
              style="width: 120px"
            />
          </n-form-item>
        </template>

        <!-- Twitter 配置 -->
        <template v-if="formData.code === 'twitter'">
          <n-divider>Twitter 配置</n-divider>

          <n-alert type="info" :show-icon="true">
            Twitter API Key 在
            <n-a href="/settings" @click="closeDrawer">设置页面</n-a>
            中配置。
          </n-alert>
        </template>

        <!-- 启用状态 -->
        <n-form-item label="启用数据源" path="enabled">
          <n-switch v-model:value="formData.enabled" />
          <template #feedback>
            <n-text depth="3" style="font-size: 12px">
              停用的数据源不会参与扫描
            </n-text>
          </template>
        </n-form-item>
      </n-form>

      <!-- 错误提示 -->
      <n-alert v-if="error" type="error" style="margin-top: 16px">
        {{ error }}
      </n-alert>

      <template #footer>
        <n-space justify="end">
          <n-button @click="handleCancel">取消</n-button>
          <n-button
            type="primary"
            :loading="saving"
            :disabled="saving"
            @click="handleSubmit"
          >
            {{ saving ? '保存中…' : '保存' }}
          </n-button>
        </n-space>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  NDrawer,
  NDrawerContent,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NSelect,
  NSwitch,
  NSlider,
  NText,
  NButton,
  NSpace,
  NDivider,
  NAlert,
  NDynamicInput,
  NA,
  type FormItemRule,
  type FormInst,
} from 'naive-ui'
import { getSourceCodeLabel } from '@/api/sources'

interface Props {
  show: boolean
  mode: 'create' | 'edit'
  sourceId: string | null
  initialData: Record<string, unknown> | null
  saving: boolean
  error: string
}

interface Emits {
  (e: 'update:show', value: boolean): void
  (e: 'submit', data: Record<string, unknown>): void
  (e: 'cancel'): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const formRef = ref<FormInst | null>(null)

// Form data interface
interface FormData {
  code: string
  name: string
  trust_level: number
  enabled: boolean
  // RSS - supports both string[] and n-dynamic-input pair format [{key, value}]
  feed_urls: (string | { key: string; value: string })[]
  official: boolean
  request_timeout_seconds: number
  max_items_per_feed: number
  // HN
  base_url: string
  tags: string[]
  minimum_points: number
  minimum_comments: number
}

// 表单数据
const formData = ref<FormData>({
  code: '',
  name: '',
  trust_level: 50,
  enabled: true,
  feed_urls: [],
  official: false,
  request_timeout_seconds: 20,
  max_items_per_feed: 100,
  base_url: '',
  tags: ['story'],
  minimum_points: 0,
  minimum_comments: 0,
})

// 验证规则
const codeRule: FormItemRule = {
  required: true,
  message: '请选择数据源类型',
  trigger: 'change',
}

const nameRule: FormItemRule = {
  required: true,
  message: '请输入显示名称',
  trigger: 'blur',
}

const feedUrlsRule: FormItemRule = {
  required: true,
  message: '请至少输入一个 Feed URL',
  trigger: 'blur',
  validator: (_rule: unknown, value: unknown) => {
    if (!value || !Array.isArray(value)) {
      return new Error('请至少输入一个 Feed URL')
    }
    // n-dynamic-input preset="pair" returns [{key, value}], check if any has non-empty value
    const hasValidUrl = value.some((item: unknown) => {
      if (typeof item === 'object' && item !== null && 'value' in item) {
        const val = (item as { value: unknown }).value
        return typeof val === 'string' && val.trim().length > 0
      }
      return typeof item === 'string' && item.trim().length > 0
    })
    if (!hasValidUrl) {
      return new Error('请至少输入一个 Feed URL')
    }
    return true
  },
}

// 选项
const sourceTypeOptions = [
  { label: 'RSS Feed', value: 'rss' },
  { label: 'Hacker News', value: 'hackernews' },
  { label: 'Twitter/X', value: 'twitter' },
]

const hnTagsOptions = [
  { label: 'Story (文章)', value: 'story' },
  { label: 'Comment (评论)', value: 'comment' },
  { label: 'Ask HN', value: 'ask_hn' },
  { label: 'Show HN', value: 'show_hn' },
  { label: 'Poll (投票)', value: 'poll' },
  { label: 'Poll Options', value: 'pollopt' },
]

const trustLevelMarks = {
  0: '0',
  50: '50',
  100: '100',
}

// 计算属性
const drawerWidth = computed(() => {
  // 移动端使用 100% 宽度（在样式层用 100vw 兜底），桌面端固定 480px
  return window.innerWidth <= 767 ? '100%' : 480
})

const drawerTitle = computed(() => {
  return props.mode === 'create' ? '新建数据源' : '编辑数据源'
})

// 监听 initialData 变化
watch(
  () => props.initialData,
  (newData) => {
    if (newData) {
      const config = newData.configuration as Record<string, unknown> || {}
      formData.value = {
        code: String(newData.code || ''),
        name: String(newData.name || ''),
        trust_level: typeof newData.trust_level === 'number' ? newData.trust_level : 50,
        enabled: Boolean(newData.enabled ?? true),
        // 配置
        feed_urls: Array.isArray(config.feed_urls) ? config.feed_urls : [],
        official: Boolean(config.official),
        request_timeout_seconds: typeof config.request_timeout_seconds === 'number' ? config.request_timeout_seconds : 20,
        max_items_per_feed: typeof config.max_items_per_feed === 'number' ? config.max_items_per_feed : 100,
        base_url: String(config.base_url || ''),
        tags: Array.isArray(config.tags) ? config.tags : ['story'],
        minimum_points: typeof config.minimum_points === 'number' ? config.minimum_points : 0,
        minimum_comments: typeof config.minimum_comments === 'number' ? config.minimum_comments : 0,
      }
    } else if (props.mode === 'create') {
      // 重置为默认值
      formData.value = {
        code: '',
        name: '',
        trust_level: 50,
        enabled: true,
        feed_urls: [],
        official: false,
        request_timeout_seconds: 20,
        max_items_per_feed: 100,
        base_url: '',
        tags: ['story'],
        minimum_points: 0,
        minimum_comments: 0,
      }
    }
  },
  { immediate: true }
)

// 监听 show 变化，切换 body overflow 防止 100vw + 滚动条引发 1px 横向溢出
let prevBodyOverflowX = ''
watch(
  () => props.show,
  (visible) => {
    if (typeof document === 'undefined') return
    if (visible) {
      const body = document.body
      if (prevBodyOverflowX === '') {
        prevBodyOverflowX = body.style.overflowX
      }
      body.style.overflowX = 'hidden'
    } else {
      if (prevBodyOverflowX !== '') {
        document.body.style.overflowX = prevBodyOverflowX
        prevBodyOverflowX = ''
      }
    }
  }
)

onBeforeUnmount(() => {
  if (typeof document === 'undefined') return
  if (prevBodyOverflowX !== '') {
    document.body.style.overflowX = prevBodyOverflowX
    prevBodyOverflowX = ''
  }
})

// 方法
function onDrawerUpdate(value: boolean) {
  emit('update:show', value)
}

function onSourceTypeChange(value: string) {
  // 切换类型时重置相关配置
  if (value === 'rss') {
    formData.value.feed_urls = []
    formData.value.official = false
    formData.value.request_timeout_seconds = 20
    formData.value.max_items_per_feed = 100
  } else if (value === 'hackernews') {
    formData.value.base_url = ''
    formData.value.tags = ['story']
    formData.value.minimum_points = 0
    formData.value.minimum_comments = 0
  }
}

async function handleSubmit() {
  try {
    if (!formRef.value) {
      return
    }

    await formRef.value.validate()

    // 构建提交数据
    const submitData: Record<string, unknown> = {
      name: formData.value.name,
      enabled: formData.value.enabled,
      trust_level: formData.value.trust_level,
    }

    // 创建模式需要 code 和 source_type
    // 使用类型名 + UUID 生成唯一 code，避免时间戳碰撞
    if (props.mode === 'create') {
      const baseCode = formData.value.code
      // 使用 UUID 的前 8 位作为唯一后缀，降低碰撞风险
      const uniqueSuffix = crypto.randomUUID().replace(/-/g, '').slice(0, 8)
      const uniqueCode = `${baseCode}_${uniqueSuffix}`
      submitData.code = uniqueCode
      submitData.source_type = getSourceTypeForCode(baseCode)
    }

    // 构建 configuration
    const config: Record<string, unknown> = {}
    if (formData.value.code === 'rss') {
      // n-dynamic-input preset="pair" 返回 [{key, value}]，需要转换为 string[]
      config.feed_urls = formData.value.feed_urls
        .map(item => {
          // 处理 pair 格式 {key, value} 或直接字符串
          if (typeof item === 'object' && item !== null && 'value' in item) {
            return String(item.value).trim()
          }
          return String(item)
        })
        .filter(url => url.length > 0)
      if (formData.value.official) config.official = true
      if (formData.value.request_timeout_seconds) {
        config.request_timeout_seconds = formData.value.request_timeout_seconds
      }
      if (formData.value.max_items_per_feed) {
        config.max_items_per_feed = formData.value.max_items_per_feed
      }
    } else if (formData.value.code === 'hackernews') {
      if (formData.value.base_url) config.base_url = formData.value.base_url
      if (formData.value.tags?.length) config.tags = formData.value.tags
      if (formData.value.minimum_points > 0) config.minimum_points = formData.value.minimum_points
      if (formData.value.minimum_comments > 0) config.minimum_comments = formData.value.minimum_comments
    }

    if (Object.keys(config).length > 0) {
      submitData.configuration = config
    }

    emit('submit', submitData)
  } catch {
    // 验证失败
  }
}

function handleCancel() {
  emit('cancel')
}

function closeDrawer() {
  emit('update:show', false)
}

function getSourceTypeForCode(code: string): string {
  const mapping: Record<string, string> = {
    rss: 'news',
    hackernews: 'forum',
    twitter: 'social',
  }
  return mapping[code] || 'news'
}
</script>

<style>
/* 移动端适配：Drawer 占满视口、输入项可换行、footer 按钮可点击。
   这里使用非 scoped 选择器配合父级 .source-form-drawer 钩子来覆盖 naive-ui 内部样式。 */
@media (max-width: 767px) {
  .source-form-drawer .n-drawer {
    width: 100vw !important;
    max-width: 100vw !important;
  }
  .source-form-drawer .n-drawer-container {
    width: 100vw !important;
    max-width: 100vw !important;
  }
  .source-form-drawer .n-drawer-content {
    padding-left: 12px !important;
    padding-right: 12px !important;
  }
  .source-form-drawer .n-drawer-body-content-wrapper {
    padding: 12px !important;
  }
  .source-form-drawer .n-dynamic-input-item {
    flex-wrap: wrap !important;
  }
  .source-form-drawer .n-dynamic-input-item > * {
    width: 100% !important;
    min-width: 0 !important;
    margin-bottom: 6px !important;
  }
  .source-form-drawer .n-drawer-footer {
    flex-wrap: wrap !important;
    gap: 8px !important;
    padding: 8px 12px !important;
  }
  .source-form-drawer .n-drawer-footer .n-button {
    flex: 1 1 auto !important;
    min-width: 0 !important;
  }
  .source-form-drawer .n-form-item .n-input,
  .source-form-drawer .n-form-item .n-input-number,
  .source-form-drawer .n-form-item .n-select,
  .source-form-drawer .n-form-item .n-switch {
    width: 100% !important;
  }
}
</style>