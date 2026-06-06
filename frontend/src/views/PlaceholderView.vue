<template>
  <n-card :title="pageTitle">
    <n-empty description="此页面尚未实现，将在后续任务中开发。" />
  </n-card>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { NCard, NEmpty } from 'naive-ui'

const route = useRoute()

const pageTitles: Record<string, string> = {
  subscriptions: 'Subscriptions',
  hotspots: 'Hotspots',
  reports: 'Reports',
  sources: 'Data Sources',
  settings: 'Settings',
}

const pageTitle = computed(() => pageTitles[String(route.name)] || 'Page')
</script>
