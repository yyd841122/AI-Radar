<template>
  <n-config-provider>
    <n-layout has-sider style="height: 100vh">
      <n-layout-sider
        bordered
        collapse-mode="width"
        :collapsed-width="64"
        :width="220"
        show-trigger
        :default-collapsed="isNarrow"
      >
        <div class="logo">
          <span class="logo-icon">&#9678;</span>
          <span class="logo-text">AI Hot Radar</span>
        </div>
        <n-menu :options="menuOptions" :value="currentRoute" @update:value="navigate" />
      </n-layout-sider>

      <n-layout>
        <n-layout-header bordered style="height: 48px; padding: 0 24px; display: flex; align-items: center; justify-content: space-between">
          <span style="font-weight: 600">{{ pageTitle }}</span>
          <n-tag :type="statusTagType" size="small">
            {{ statusLabel }}
          </n-tag>
        </n-layout-header>

        <n-layout-content style="padding: 24px; overflow: auto">
          <router-view />
        </n-layout-content>
      </n-layout>
    </n-layout>
  </n-config-provider>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { NConfigProvider, NLayout, NLayoutSider, NLayoutHeader, NLayoutContent, NMenu, NTag } from 'naive-ui'
import type { MenuOption } from 'naive-ui'
import { useHealthStore, type ConnectionStatus } from '@/stores/health'

const router = useRouter()
const route = useRoute()
const healthStore = useHealthStore()

const isNarrow = ref(window.innerWidth < 768)

const menuOptions: MenuOption[] = [
  { label: 'Dashboard', key: 'dashboard' },
  { label: 'Subscriptions', key: 'subscriptions' },
  { label: 'Hotspots', key: 'hotspots' },
  { label: 'Reports', key: 'reports' },
  { label: 'Sources', key: 'sources' },
  { label: 'Settings', key: 'settings' },
]

const currentRoute = computed(() => String(route.name || 'dashboard'))

const pageTitle = computed(() => {
  const names: Record<string, string> = {
    dashboard: 'Dashboard',
    subscriptions: 'Subscriptions',
    hotspots: 'Hotspots',
    reports: 'Reports',
    sources: 'Data Sources',
    settings: 'Settings',
  }
  return names[String(route.name)] || 'AI Hot Radar'
})

const statusLabel = computed(() => {
  const labels: Record<ConnectionStatus, string> = {
    loading: 'Loading...',
    connected: 'Connected',
    disconnected: 'Disconnected',
  }
  return labels[healthStore.status]
})

const statusTagType = computed(() => {
  const types: Record<ConnectionStatus, 'default' | 'success' | 'error' | 'warning'> = {
    loading: 'warning',
    connected: 'success',
    disconnected: 'error',
  }
  return types[healthStore.status]
})

function navigate(key: string) {
  router.push({ name: key })
}

onMounted(() => {
  healthStore.checkHealth()
  window.addEventListener('resize', () => {
    isNarrow.value = window.innerWidth < 768
  })
})
</script>

<style scoped>
.logo {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  font-weight: 700;
  font-size: 16px;
  white-space: nowrap;
  overflow: hidden;
}

.logo-icon {
  font-size: 24px;
  flex-shrink: 0;
}

.logo-text {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
