<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    :placement="isNarrow ? 'bottom' : 'right'"
    :height="isNarrow ? '80vh' : undefined"
    @update:show="handleUpdateShow"
  >
    <n-drawer-content :title="title" closable>
      <n-scrollbar style="max-height: calc(100vh - 80px)">
        <n-form
          ref="formRef"
          :model="localFormData"
          label-placement="top"
          require-mark-placement="right-hanging"
        >
          <!-- 基本信息 -->
          <n-divider title="基本信息" />

          <n-form-item label="订阅名称" required path="name">
            <n-input
              v-model:value="localFormData.name"
              placeholder="给订阅起个名字，方便识别"
              maxlength="120"
              show-count
            />
          </n-form-item>

          <n-form-item label="监控主题" required path="topic">
            <n-input
              v-model:value="localFormData.topic"
              placeholder="想监控什么主题？例如：AI芯片、科技动态"
              maxlength="500"
              show-count
            />
          </n-form-item>

          <n-form-item label="描述说明">
            <n-input
              v-model:value="localFormData.description"
              type="textarea"
              placeholder="补充说明，帮助 AI 更好地理解监控范围"
              :rows="2"
              maxlength="2000"
              show-count
            />
          </n-form-item>

          <n-form-item label="监控模式">
            <n-radio-group v-model:value="localFormData.monitoring_mode">
              <n-space>
                <n-radio value="exact_monitoring">
                  精确监控
                  <n-text depth="3" style="margin-left: 4px; font-size: 12px">
                    精确关键词或对象监控，适合跟踪特定产品、人物、技术
                  </n-text>
                </n-radio>
                <n-radio value="domain_discovery">
                  领域发现
                  <n-text depth="3" style="margin-left: 4px; font-size: 12px">
                    宽泛领域热点发现，适合探索性监控
                  </n-text>
                </n-radio>
              </n-space>
            </n-radio-group>
          </n-form-item>

          <n-form-item label="是否启用">
            <n-switch v-model:value="localFormData.enabled" />
            <n-text depth="3" style="margin-left: 8px">
              {{ localFormData.enabled ? '启用后将自动调度扫描任务' : '停用后暂停扫描' }}
            </n-text>
          </n-form-item>

          <!-- 关键词配置 -->
          <n-divider title="关键词配置" />

          <n-form-item label="包含关键词（逗号分隔）">
            <n-input
              v-model:value="localFormData.include_keywords_text"
              type="textarea"
              placeholder="想要监控的关键词，例如：AI, 大模型, NVIDIA（逗号分隔）"
              :rows="2"
            />
            <n-text depth="3" style="font-size: 12px; margin-top: 4px">
              不填写则根据监控主题自动分析
            </n-text>
          </n-form-item>

          <n-form-item label="排除关键词（逗号分隔）">
            <n-input
              v-model:value="localFormData.exclude_keywords_text"
              type="textarea"
              placeholder="想排除的关键词，例如：招聘, 广告, 推广（逗号分隔）"
              :rows="2"
            />
          </n-form-item>

          <n-form-item label="内容语言">
            <n-input
              v-model:value="localFormData.content_languages_text"
              placeholder="留空表示所有语言，可填写：en, zh（逗号分隔）"
            />
          </n-form-item>

          <!-- 扫描配置 -->
          <n-divider title="扫描配置" />

          <n-form-item label="扫描频率">
            <n-select
              v-model:value="localFormData.scan_frequency"
              :options="scanFrequencyOptions"
              placeholder="选择扫描频率"
            />
          </n-form-item>

          <!-- 通知配置 -->
          <n-divider title="通知配置" />

          <n-form-item label="摘要语言">
            <n-select
              v-model:value="localFormData.summary_language"
              :options="summaryLanguageOptions"
              placeholder="选择摘要语言"
            />
          </n-form-item>

          <n-form-item label="排序方式">
            <n-select
              v-model:value="localFormData.sort_mode"
              :options="sortModeOptions"
              placeholder="选择排序方式"
            />
          </n-form-item>

          <n-form-item label="报告最大条数">
            <n-input-number
              v-model:value="localFormData.maximum_report_items"
              :min="1"
              :max="100"
              style="width: 100%"
            />
            <n-text depth="3" style="font-size: 12px; margin-top: 4px">
              每份报告最多包含的热点数量
            </n-text>
          </n-form-item>

          <n-form-item label="即时告警">
            <n-switch v-model:value="localFormData.immediate_alert_enabled" />
            <n-text depth="3" style="margin-left: 8px">
              高优先级热点立即通知，不等待定时报告
            </n-text>
          </n-form-item>

          <!-- 过滤条件 -->
          <n-divider title="过滤条件" />

          <n-form-item label="最低相关性阈值">
            <n-slider
              v-model:value="localFormData.minimum_relevance_score"
              :min="0"
              :max="100"
              :step="5"
            />
            <n-text depth="3" style="font-size: 12px">
              {{ localFormData.minimum_relevance_score }}
            </n-text>
          </n-form-item>

          <n-form-item label="最低可信度阈值">
            <n-slider
              v-model:value="localFormData.minimum_confidence_score"
              :min="0"
              :max="100"
              :step="5"
            />
            <n-text depth="3" style="font-size: 12px">
              {{ localFormData.minimum_confidence_score }}
            </n-text>
          </n-form-item>

          <n-form-item label="最低热度阈值">
            <n-slider
              v-model:value="localFormData.minimum_heat_score"
              :min="0"
              :max="100"
              :step="5"
            />
            <n-text depth="3" style="font-size: 12px">
              {{ localFormData.minimum_heat_score }}
            </n-text>
          </n-form-item>
        </n-form>
      </n-scrollbar>

      <template #footer>
        <div class="drawer-footer">
          <n-button @click="handleCancel">取消</n-button>
          <n-button
            type="primary"
            :loading="saving"
            :disabled="!!error"
            @click="handleSubmit"
          >
            {{ mode === 'create' ? '创建' : '保存' }}
          </n-button>
        </div>

        <!-- 错误提示 -->
        <div v-if="error" class="drawer-error">
          <n-alert type="error" :show-icon="true">
            {{ error }}
          </n-alert>
        </div>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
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
  NRadio,
  NRadioGroup,
  NSpace,
  NDivider,
  NButton,
  NText,
  NAlert,
  NScrollbar,
} from 'naive-ui'
import type { SubscriptionFormData, FormMode } from '@/stores/subscriptions'
import {
  SCAN_FREQUENCY_OPTIONS,
  SUMMARY_LANGUAGE_OPTIONS,
  SORT_MODE_LABELS,
  type SortMode,
} from '@/types/subscription'

interface Props {
  show: boolean
  mode: FormMode
  formData: SubscriptionFormData
  saving: boolean
  error: string
}

interface Emits {
  (e: 'update:show', value: boolean): void
  (e: 'update:formData', value: SubscriptionFormData): void
  (e: 'submit'): void
  (e: 'cancel'): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const formRef = ref()
const isNarrow = ref(window.innerWidth < 768)

// 本地表单数据副本（避免直接修改 prop）
const localFormData = ref<SubscriptionFormData>({ ...props.formData })

// 监听 props.formData 变化，同步到本地
watch(
  () => props.formData,
  (newData) => {
    localFormData.value = { ...newData }
  },
  { deep: true },
)

// 更新 isNarrow
if (typeof window !== 'undefined') {
  window.addEventListener('resize', () => {
    isNarrow.value = window.innerWidth < 768
  })
}

// --- 计算属性 ---
const title = computed(() => (props.mode === 'create' ? '新建订阅' : '编辑订阅'))
const drawerWidth = computed(() => (isNarrow.value ? '100%' : 480))

// --- 选项 ---
const scanFrequencyOptions = SCAN_FREQUENCY_OPTIONS.map((opt) => ({
  label: opt.label,
  value: opt.value,
}))

const summaryLanguageOptions = SUMMARY_LANGUAGE_OPTIONS.map((opt) => ({
  label: opt.label,
  value: opt.value,
}))

const sortModeOptions = Object.entries(SORT_MODE_LABELS).map(([value, label]) => ({
  label,
  value: value as SortMode,
}))

// --- 事件处理 ---
function handleUpdateShow(value: boolean) {
  emit('update:show', value)
}

async function handleSubmit() {
  // 验证本地数据
  if (!localFormData.value.name?.trim()) {
    return
  }
  if (!localFormData.value.topic?.trim()) {
    return
  }

  // 同步数据到父组件
  emit('update:formData', { ...localFormData.value })
  emit('submit')
}

function handleCancel() {
  emit('cancel')
}
</script>

<style scoped>
.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  padding: 16px;
  border-top: 1px solid var(--border-color, #f0f0f0);
}

.drawer-error {
  padding: 12px 16px 0;
}

:deep(.n-form-item) {
  margin-bottom: 16px;
}

:deep(.n-divider) {
  margin: 24px 0 16px;
}
</style>