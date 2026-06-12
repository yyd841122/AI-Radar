<template>
  <div class="settings-page">
    <div class="settings-header">
      <div>
        <h2 class="settings-title">通知设置</h2>
        <p class="settings-subtitle">配置通知渠道和发送规则</p>
      </div>
    </div>

    <!-- 加载中 -->
    <n-spin v-if="store.status === 'loading' && !store.settings" description="加载配置…" />

    <!-- 加载失败 -->
    <n-result
      v-else-if="store.status === 'error' && !store.settings"
      status="error"
      title="加载失败"
      :description="store.error"
    >
      <template #footer>
        <n-button @click="store.loadSettings">重试</n-button>
      </template>
    </n-result>

    <!-- 配置表单 -->
    <template v-else-if="store.settings">
      <n-form
        ref="formRef"
        :model="formData"
        label-placement="top"
        require-mode="asterisk"
      >
        <!-- 通知总览 -->
        <n-card title="通知渠道总览" size="small" class="settings-card">
          <n-grid :cols="2" :x-gap="16" :y-gap="12" responsive="screen" item-responsive>
            <n-gi span="2 m:1">
              <div class="channel-status">
                <n-badge :dot="feishuEnabled" :type="feishuEnabled ? 'success' : 'default'">
                  <n-space vertical :size="4">
                    <n-text strong>飞书机器人</n-text>
                    <n-text depth="3" style="font-size: 12px">
                      {{ feishuEnabled ? '已配置' : '未启用' }}
                    </n-text>
                  </n-space>
                </n-badge>
              </div>
            </n-gi>
            <n-gi span="2 m:1">
              <div class="channel-status">
                <n-badge :dot="emailEnabled" :type="emailEnabled ? 'success' : 'default'">
                  <n-space vertical :size="4">
                    <n-text strong>邮件通知</n-text>
                    <n-text depth="3" style="font-size: 12px">
                      {{ emailEnabled ? '已配置' : '未启用' }}
                    </n-text>
                  </n-space>
                </n-badge>
              </div>
            </n-gi>
          </n-grid>
        </n-card>

        <!-- 飞书配置 -->
        <n-card title="飞书机器人配置" size="small" class="settings-card">
          <n-form-item label="启用飞书通知" path="feishu.enabled">
            <n-switch v-model:value="formData.feishu.enabled" />
          </n-form-item>

          <n-form-item
            v-if="formData.feishu.enabled"
            label="Webhook URL"
            path="feishu.webhook_url"
            :rule="webhookUrlRule"
          >
            <n-input
              v-model:value="formData.feishu.webhook_url"
              placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/xxx"
              clearable
            />
          </n-form-item>

          <n-form-item
            v-if="formData.feishu.enabled"
            label="签名密钥 (Secret)"
            path="feishu.webhook_secret"
          >
            <n-input
              v-model:value="formData.feishu.webhook_secret"
              type="password"
              show-password-on="click"
              placeholder="留空则保持现有密钥不变"
              clearable
            />
            <template #feedback>
              <n-text depth="3" style="font-size: 12px">
                如需修改请输入新密钥，留空则保持现有配置
              </n-text>
            </template>
          </n-form-item>

          <n-form-item
            v-if="formData.feishu.enabled"
            label="请求超时 (秒)"
            path="feishu.timeout_seconds"
          >
            <n-input-number
              v-model:value="formData.feishu.timeout_seconds"
              :min="1"
              :max="60"
              style="width: 120px"
            />
          </n-form-item>

          <n-form-item
            v-if="formData.feishu.enabled"
            label="最大重试次数"
            path="feishu.max_retries"
          >
            <n-input-number
              v-model:value="formData.feishu.max_retries"
              :min="0"
              :max="5"
              style="width: 120px"
            />
          </n-form-item>
        </n-card>

        <!-- 邮件配置 -->
        <n-card title="邮件通知配置" size="small" class="settings-card">
          <n-form-item label="启用邮件通知" path="email.enabled">
            <n-switch v-model:value="formData.email.enabled" />
          </n-form-item>

          <template v-if="formData.email.enabled">
            <n-grid :cols="2" :x-gap="16" :y-gap="12" responsive="screen" item-responsive>
              <n-gi span="2 m:1">
                <n-form-item label="SMTP 服务器" path="email.host" :rule="requiredRule">
                  <n-input v-model:value="formData.email.host" placeholder="smtp.example.com" clearable />
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="SMTP 端口" path="email.port" :rule="portRule">
                  <n-input-number
                    v-model:value="formData.email.port"
                    :min="1"
                    :max="65535"
                    style="width: 120px"
                  />
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="用户名" path="email.username" :rule="requiredRule">
                  <n-input v-model:value="formData.email.username" placeholder="your@email.com" clearable />
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="密码/授权码" path="email.password">
                  <n-input
                    v-model:value="formData.email.password"
                    type="password"
                    show-password-on="click"
                    placeholder="留空则保持现有密码不变"
                    clearable
                  />
                  <template #feedback>
                    <n-text depth="3" style="font-size: 12px">
                      如需修改请输入新密码，留空则保持现有配置
                    </n-text>
                  </template>
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="发件人邮箱" path="email.from_email" :rule="emailRule">
                  <n-input v-model:value="formData.email.from_email" placeholder="noreply@example.com" clearable />
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="发件人名称" path="email.from_name">
                  <n-input v-model:value="formData.email.from_name" placeholder="AI Hot Radar" clearable />
                </n-form-item>
              </n-gi>
             <n-gi span="2">
                <n-form-item label="使用 TLS" path="email.use_tls">
                  <n-switch v-model:value="formData.email.use_tls" />
                </n-form-item>
              </n-gi>
             <n-gi span="2 m:1">
                <n-form-item label="连接超时 (秒)" path="email.timeout_seconds">
                  <n-input-number
                    v-model:value="formData.email.timeout_seconds"
                    :min="1"
                    :max="60"
                    style="width: 120px"
                  />
                </n-form-item>
              </n-gi>
            </n-grid>
          </template>
        </n-card>

        <!-- 日报发送设置 -->
        <n-card title="日报发送设置" size="small" class="settings-card">
          <n-form-item label="启用日报" path="daily_report.enabled">
            <n-switch v-model:value="formData.daily_report.enabled" />
          </n-form-item>

          <template v-if="formData.daily_report.enabled">
            <n-form-item
              label="发送时间"
              path="daily_report.send_time"
              :rule="sendTimeRule"
            >
              <n-time-picker
                v-model:value="sendTimeValue"
                format="HH:mm"
                :minutes="timePickerMinutes"
                style="width: 120px"
                @update:value="onSendTimeChange"
              />
             <template #feedback>
                <n-text depth="3" style="font-size: 12px">
                 每日自动发送热点汇总报告的时间
                </n-text>
              </template>
            </n-form-item>

            <n-grid :cols="2" :x-gap="16" :y-gap="12" responsive="screen" item-responsive>
              <n-gi span="2 m:1">
                <n-form-item label="飞书日报" path="daily_report.feishu_enabled">
                  <n-switch v-model:value="formData.daily_report.feishu_enabled" />
                </n-form-item>
              </n-gi>
              <n-gi span="2 m:1">
                <n-form-item label="邮件日报" path="daily_report.email_enabled">
                  <n-switch v-model:value="formData.daily_report.email_enabled" />
                </n-form-item>
              </n-gi>
              <n-gi span="2">
                <n-form-item label="无热点时发送空日报" path="daily_report.send_empty_report">
                  <n-switch v-model:value="formData.daily_report.send_empty_report" />
                </n-form-item>
              </n-gi>
            </n-grid>
          </template>
        </n-card>

        <!-- 保存按钮 -->
        <div class="settings-actions">
          <n-button
            type="primary"
            :loading="store.status === 'saving'"
            :disabled="store.status === 'saving'"
            @click="handleSave"
          >
            {{ store.status === 'saving' ? '保存中…' : '保存配置' }}
          </n-button>
        </div>
      </n-form>
    </template>

    <!-- 全局保存反馈 -->
    <n-modal
      v-model:show="successModalVisible"
      preset="card"
      title="保存成功"
      style="max-width: 400px"
      :mask-closable="true"
    >
      <n-text>通知配置已成功保存。</n-text>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  NCard,
  NForm,
  NFormItem,
  NSwitch,
  NInput,
  NInputNumber,
  NTimePicker,
  NGrid,
  NGi,
  NButton,
  NSpace,
  NText,
  NSpin,
  NResult,
  NBadge,
  NModal,
  type FormItemRule,
} from 'naive-ui'
import { useSettingsStore } from '@/stores/settings'
import type { FeishuConfigInput, EmailConfigInput, DailyReportConfigInput } from '@/api/settings'

const store = useSettingsStore()
const formRef = ref<InstanceType<typeof NForm> | null>(null)
const successModalVisible = ref(false)

// 表单数据（本地状态）
const formData = ref<{
  feishu: FeishuConfigInput
  email: EmailConfigInput
  daily_report: DailyReportConfigInput
}>({
  feishu: {
    enabled: false,
    webhook_url: '',
    webhook_secret: '',
    timeout_seconds: 10,
    max_retries: 2,
  },
  email: {
    enabled: false,
    host: '',
    port: 587,
    username: '',
    password: '',
    from_email: '',
    from_name: 'AI Hot Radar',
    use_tls: true,
    timeout_seconds: 10,
  },
  daily_report: {
    enabled: true,
    send_time: '08:00',
    feishu_enabled: true,
    email_enabled: false,
    send_empty_report: true,
  },
})

// 计算属性
const feishuEnabled = computed(() => {
  const s = store.settings
  return s?.feishu.enabled === true && !!s?.feishu.webhook_url
})

const emailEnabled = computed(() => {
  const s = store.settings
  return s?.email.enabled === true && !!s?.email.host
})

// 发送时间（用于 TimePicker）
const sendTimeValue = ref<number | null>(null)

const timePickerMinutes = computed(() => {
  const minutes: number[] = []
  for (let m = 0; m < 60; m += 5) {
    minutes.push(m)
  }
  return minutes
})

function onSendTimeChange(value: number | null) {
  if (value !== null) {
    const hours = Math.floor(value / 3600000) % 24
    const minutes = Math.floor(value / 60000) % 60
    formData.value.daily_report.send_time = `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
  }
}

// 验证规则
const requiredRule: FormItemRule = {
  required: true,
  message: '请填写此字段',
  trigger: 'blur',
}

const webhookUrlRule: FormItemRule = {
  required: true,
  message: '请输入有效的 Webhook URL',
  trigger: 'input',
  validator: (_rule, value: string) => {
    if (!value) {
      return new Error('请输入 Webhook URL')
    }
    if (!value.startsWith('http://') && !value.startsWith('https://')) {
      return new Error('Webhook URL 必须以 http:// 或 https:// 开头')
    }
    return true
  },
}

const portRule: FormItemRule = {
  required: true,
  type: 'number',
  message: '请输入有效端口 (1-65535)',
  trigger: 'blur',
}

const emailRule: FormItemRule = {
  required: true,
  message: '请输入有效的邮箱地址',
  trigger: 'blur',
  validator: (_rule, value: string) => {
    if (!value || !value.includes('@')) {
      return new Error('请输入有效的邮箱地址')
    }
    return true
  },
}

const sendTimeRule: FormItemRule = {
  required: true,
  message: '请设置发送时间',
  trigger: 'change',
}

// 同步 store -> formData
function syncFromStore() {
  const s = store.settings
  if (!s) return

  formData.value.feishu = {
    enabled: s.feishu.enabled,
    webhook_url: s.feishu.webhook_url || '',
    webhook_secret: '', // 不显示现有密钥
    timeout_seconds: s.feishu.timeout_seconds || 10,
    max_retries: s.feishu.max_retries || 2,
  }

  formData.value.email = {
    enabled: s.email.enabled,
    host: s.email.host || '',
    port: s.email.port || 587,
    username: s.email.username || '',
    password: '', // 不显示现有密码
    from_email: s.email.from_email || '',
    from_name: s.email.from_name || 'AI Hot Radar',
    use_tls: s.email.use_tls !== false,
    timeout_seconds: s.email.timeout_seconds || 10,
  }

  formData.value.daily_report = {
    enabled: s.daily_report.enabled,
    send_time: s.daily_report.send_time || '08:00',
    feishu_enabled: s.daily_report.feishu_enabled,
    email_enabled: s.daily_report.email_enabled,
    send_empty_report: s.daily_report.send_empty_report,
  }

  // 解析发送时间
  const timeParts = (s.daily_report.send_time || '08:00').split(':')
  if (timeParts.length === 2) {
    const hours = parseInt(timeParts[0], 10)
    const minutes = parseInt(timeParts[1], 10)
    if (!Number.isNaN(hours) && !Number.isNaN(minutes)) {
      sendTimeValue.value = (hours * 3600 + minutes * 60) * 1000
    }
  }
}

// 构建更新请求（只包含非空字段）
function buildUpdateRequest(): {
  feishu?: FeishuConfigInput | null
  email?: EmailConfigInput | null
  daily_report?: DailyReportConfigInput | null
} {
  const req: {
    feishu?: FeishuConfigInput | null
    email?: EmailConfigInput | null
    daily_report?: DailyReportConfigInput | null
  } = {}

  // 飞书：webhook_secret 为空时不更新
  if (formData.value.feishu.webhook_secret) {
    req.feishu = formData.value.feishu
  } else {
    req.feishu = {
      ...formData.value.feishu,
      webhook_secret: '', //保持空字符串
    }
  }

  // 邮件：password 为空时不更新
  if (formData.value.email.password) {
    req.email = formData.value.email
  } else {
    req.email = {
      ...formData.value.email,
      password: '',
    }
  }

  req.daily_report = formData.value.daily_report

  return req
}

// 保存
async function handleSave() {
  try {
    await formRef.value?.validate()
    const request = buildUpdateRequest()
    await store.saveSettings(request)
    successModalVisible.value = true
  } catch {
    // 验证失败，无需处理
  }
}

// 监听 store.settings 变化
watch(
  () => store.settings,
  () => {
    if (store.settings) {
      syncFromStore()
    }
  },
  { immediate: true },
)

// 生命周期
onMounted(() => {
  store.loadSettings()
})
</script>

<style scoped>
.settings-page {
  max-width: 800px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.settings-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.settings-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.settings-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-color-3, #999);
}

.settings-card {
  border-radius: 8px;
}

.channel-status {
  padding: 8px;
  background: var(--n-color-hover, #f5f5f5);
  border-radius: 6px;
}

.settings-actions {
  display: flex;
  justify-content: flex-end;
  padding: 8px 0;
}

/* 移动端 */
@media (max-width: 767px) {
  .settings-page {
    max-width: 100%;
  }

  .settings-actions {
    justify-content: stretch;
  }

  .settings-actions .n-button {
    width: 100%;
  }
}
</style>