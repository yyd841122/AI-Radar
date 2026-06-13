<!--
  AI Hot Radar - UserMenuHost

  该组件存在的目的：naive-ui 的 useMessage() 必须在 <n-message-provider />
  子树中调用。App.vue 本身是 <n-config-provider /> 的根节点，不在
  <n-message-provider /> 内部，因此不能在 App.vue 的 setup 顶层直接
  useMessage()（会抛错并导致整页不挂载 —— 表现为 #app 为空）。

  修复方式：把 useMessage() 的使用下沉到本组件。本组件挂在
  <n-message-provider /> 内部，且仅在已登录时挂载（v-if），故可安全调用。
  App.vue 通过 window 'ai-radar:user-menu-logout' 事件触发登出，
  本组件在挂载期间监听并执行 logout + message + redirect。
-->
<template>
  <!-- 仅作为 message API 的宿主，不渲染任何 DOM -->
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'

import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()
const message = useMessage()

async function _onLogout(): Promise<void> {
  try {
    await authStore.logout()
    message.info('已退出登录')
    router.replace({ name: 'login' })
  } catch (err) {
    message.error(err instanceof Error ? err.message : '退出失败')
  }
}

function _handle(_event: Event): void {
  void _onLogout()
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('ai-radar:user-menu-logout', _handle)
  }
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('ai-radar:user-menu-logout', _handle)
  }
})
</script>
