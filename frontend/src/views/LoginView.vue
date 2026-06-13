<template>
  <div class="login-page">
    <div class="login-card" role="main">
      <div class="login-header">
        <div class="logo-icon" aria-hidden="true">&#9678;</div>
        <h1 class="login-title">AI Hot Radar</h1>
        <p class="login-subtitle">管理员登录</p>
      </div>

      <n-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-placement="top"
        size="large"
        @submit.prevent="onSubmit"
      >
        <n-form-item label="用户名" path="username">
          <n-input
            v-model:value="form.username"
            placeholder="请输入管理员用户名"
            autocomplete="username"
            :disabled="isSubmitting"
            @keydown.enter.prevent="onSubmit"
          />
        </n-form-item>
        <n-form-item label="密码" path="password">
          <n-input
            v-model:value="form.password"
            type="password"
            show-password-on="click"
            placeholder="请输入密码"
            autocomplete="current-password"
            :disabled="isSubmitting"
            @keydown.enter.prevent="onSubmit"
          />
        </n-form-item>

        <n-alert
          v-if="errorMessage"
          type="error"
          :show-icon="true"
          :title="errorMessage"
          class="login-error"
          role="alert"
        />

        <n-button
          type="primary"
          size="large"
          block
          :loading="isSubmitting"
          @click="onSubmit"
        >
          登录
        </n-button>
      </n-form>

      <p class="login-hint">仅管理员可登录；登录后会话将通过 HttpOnly Cookie 维持。</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  NForm,
  NFormItem,
  NInput,
  NButton,
  NAlert,
  useMessage,
  type FormInst,
  type FormRules,
} from 'naive-ui'

import { useAuthStore, consumeLoginRedirect } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const message = useMessage()

const formRef = ref<FormInst | null>(null)
const form = ref({
  username: '',
  password: '',
})

const isSubmitting = ref(false)
const errorMessage = ref<string>('')

const rules: FormRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: ['blur', 'input'] },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: ['blur', 'input'] },
    { min: 8, message: '密码长度至少 8 位', trigger: ['blur', 'input'] },
  ],
}

const redirectedFromQuery = computed<string | null>(() => {
  const r = route.query.redirect
  if (typeof r === 'string' && r) return r
  return null
})

onMounted(() => {
  // 如果 store 已经知道用户已登录，直接跳走
  if (authStore.isAuthenticated) {
    _navigateAfterLogin()
  }
})

async function onSubmit(): Promise<void> {
  if (isSubmitting.value) return
  errorMessage.value = ''
  authStore.clearError()

  try {
    await formRef.value?.validate()
  } catch {
    return // naive-ui 表单校验失败
  }

  isSubmitting.value = true
  try {
    const ok = await authStore.login({
      username: form.value.username,
      password: form.value.password,
    })
    if (ok) {
      message.success('登录成功')
      _navigateAfterLogin()
    } else {
      errorMessage.value = authStore.lastError || '登录失败'
    }
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '登录失败'
  } finally {
    isSubmitting.value = false
  }
}

function _navigateAfterLogin(): void {
  // 优先级：路由 query 的 redirect > sessionStorage 的 redirect > dashboard
  const target = redirectedFromQuery.value || consumeLoginRedirect() || '/'
  // 防止重定向到登录页
  if (target === '/login') {
    router.replace({ name: 'dashboard' })
    return
  }
  router.replace(target).catch(() => {
    router.replace({ name: 'dashboard' })
  })
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(135deg, #f0f4ff 0%, #f7f9fc 100%);
}

.login-card {
  width: 100%;
  max-width: 420px;
  background: #ffffff;
  border-radius: 12px;
  box-shadow: 0 10px 30px rgba(20, 40, 90, 0.08);
  padding: 32px 28px 24px;
}

.login-header {
  text-align: center;
  margin-bottom: 24px;
}

.logo-icon {
  font-size: 40px;
  color: #3a6df0;
  line-height: 1;
}

.login-title {
  font-size: 22px;
  font-weight: 700;
  margin: 8px 0 4px;
  color: #1a1f36;
}

.login-subtitle {
  font-size: 14px;
  color: #6b7280;
  margin: 0;
}

.login-error {
  margin: 12px 0 16px;
}

.login-hint {
  margin: 16px 0 0;
  text-align: center;
  color: #9aa3b2;
  font-size: 12px;
  line-height: 1.6;
}

/* 移动端 */
@media (max-width: 480px) {
  .login-page {
    padding: 12px;
    align-items: stretch;
  }

  .login-card {
    max-width: 100%;
    padding: 24px 18px 18px;
    border-radius: 10px;
  }

  .login-title {
    font-size: 20px;
  }
}
</style>
