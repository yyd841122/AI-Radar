<template>
  <n-config-provider>
    <n-message-provider>
      <n-layout has-sider style="height: 100vh">
      <!-- 桌面端固定侧边栏（≥768px） -->
      <n-layout-sider
        v-if="!isNarrow"
        bordered
        collapse-mode="width"
        :collapsed-width="64"
        :width="220"
        show-trigger
      >
        <div class="logo">
          <span class="logo-icon">&#9678;</span>
          <span class="logo-text">AI Hot Radar</span>
        </div>
        <n-menu :options="menuOptions" :value="currentRoute" @update:value="navigate" />
      </n-layout-sider>

      <n-layout>
        <n-layout-header bordered class="app-header">
          <div class="app-header__left">
            <!-- 移动端菜单按钮 -->
            <n-button
              v-if="isNarrow"
              quaternary
              circle
              aria-label="打开导航菜单"
              @click="navDrawerVisible = true"
            >
              <template #icon>
                <span class="menu-icon" aria-hidden="true">&#9776;</span>
              </template>
            </n-button>
            <span class="app-title">{{ pageTitle }}</span>
          </div>
          <n-tag :type="statusTagType" size="small">
            {{ statusLabel }}
          </n-tag>
        </n-layout-header>

        <n-layout-content class="app-content">
          <router-view />
        </n-layout-content>
      </n-layout>
    </n-layout>

    <!-- 移动端导航 Drawer -->
    <n-drawer v-model:show="navDrawerVisible" :width="240" placement="left">
      <n-drawer-content title="AI Hot Radar" closable>
        <n-menu
          :options="menuOptions"
          :value="currentRoute"
          @update:value="onMobileNavigate"
        />
      </n-drawer-content>
    </n-drawer>
  </n-message-provider>
  </n-config-provider>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import {
  NConfigProvider,
  NLayout,
  NLayoutSider,
  NLayoutHeader,
  NLayoutContent,
  NMenu,
  NTag,
  NButton,
  NDrawer,
  NDrawerContent,
  NMessageProvider,
} from 'naive-ui'
import type { MenuOption } from 'naive-ui'
import { useHealthStore, type ConnectionStatus } from '@/stores/health'

const router = useRouter()
const route = useRoute()
const healthStore = useHealthStore()

const isNarrow = ref(window.innerWidth < 768)
const navDrawerVisible = ref(false)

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

// 移动端选中后自动关闭 Drawer
function onMobileNavigate(key: string) {
  router.push({ name: key })
  navDrawerVisible.value = false
}

function handleResize() {
  isNarrow.value = window.innerWidth < 768
}

onMounted(() => {
  healthStore.checkHealth()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
})
</script>

<style scoped>
.app-header {
  height: 48px;
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.app-header__left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.app-title {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-content {
  padding: 24px;
  overflow: auto;
}

.menu-icon {
  font-size: 18px;
  line-height: 1;
}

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

/* 移动端：减小内容内边距，主内容占满宽度 */
@media (max-width: 767px) {
  .app-header {
    padding: 0 12px;
  }

  .app-content {
    padding: 12px;
  }
}
</style>
