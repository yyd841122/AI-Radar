import { defineStore } from "pinia"
import { ref } from "vue"
import {
  fetchDataSources,
  fetchDataSource,
  createDataSource,
  updateDataSource,
  toggleDataSource,
  deleteDataSource,
  type DataSourceMasked,
  type DataSourceDetail,
  type DataSourceCreate,
  type DataSourceUpdate,
  DataSourceApiError,
} from "@/api/sources"

export type SourcesStatus = "idle" | "loading" | "saving" | "deleting" | "success" | "error"

export const useSourcesStore = defineStore("sources", () => {
  // State
  const status = ref<SourcesStatus>("idle")
  const sources = ref<DataSourceMasked[]>([])
  const total = ref(0)
  const currentSource = ref<DataSourceDetail | null>(null)
  const error = ref("")
  const saveError = ref("")
  const deleteError = ref("")

  // Actions

  async function loadSources() {
    status.value = "loading"
    error.value = ""

    try {
      const response = await fetchDataSources()
      sources.value = response.items
      total.value = response.total
      status.value = "idle"
    } catch (err) {
      status.value = "error"
      error.value = err instanceof DataSourceApiError ? err.message : "加载数据源列表失败"
    }
  }

  async function loadSource(sourceId: string) {
    status.value = "loading"
    error.value = ""

    try {
      currentSource.value = await fetchDataSource(sourceId)
      status.value = "idle"
    } catch (err) {
      status.value = "error"
      error.value = err instanceof DataSourceApiError ? err.message : "加载数据源详情失败"
    }
  }

  async function addSource(data: DataSourceCreate) {
    status.value = "saving"
    saveError.value = ""

    try {
      const newSource = await createDataSource(data)
      // 更新列表
      sources.value = [...sources.value, {
        id: newSource.id,
        code: newSource.code,
        name: newSource.name,
        source_type: newSource.source_type,
        enabled: newSource.enabled,
        trust_level: newSource.trust_level,
        requires_api_key: newSource.requires_api_key,
        has_api_key_configured: false,
        configuration_summary: "",
        health_status: newSource.health_status,
        last_success_at: newSource.last_success_at,
        last_failure_at: newSource.last_failure_at,
      }]
      total.value += 1
      status.value = "success"
      // 3秒后清除成功状态
      setTimeout(() => {
        if (status.value === "success") {
          status.value = "idle"
        }
      }, 3000)
      return newSource
    } catch (err) {
      status.value = "error"
      saveError.value = err instanceof DataSourceApiError ? err.message : "创建数据源失败"
      throw err
    }
  }

  async function editSource(sourceId: string, data: DataSourceUpdate) {
    status.value = "saving"
    saveError.value = ""

    try {
      const updated = await updateDataSource(sourceId, data)
      // 更新列表中的项
      const index = sources.value.findIndex((s) => s.id === sourceId)
      if (index >= 0) {
        sources.value[index] = {
          ...sources.value[index],
          name: updated.name,
          enabled: updated.enabled,
          trust_level: updated.trust_level,
          health_status: updated.health_status,
          last_success_at: updated.last_success_at,
          last_failure_at: updated.last_failure_at,
        }
      }
      currentSource.value = updated
      status.value = "success"
      setTimeout(() => {
        if (status.value === "success") {
          status.value = "idle"
        }
      }, 3000)
      return updated
    } catch (err) {
      status.value = "error"
      saveError.value = err instanceof DataSourceApiError ? err.message : "更新数据源失败"
      throw err
    }
  }

  async function toggleSource(sourceId: string, enabled: boolean) {
    status.value = "saving"
    saveError.value = ""

    try {
      const updated = await toggleDataSource(sourceId, enabled)
      // 更新列表中的项
      const index = sources.value.findIndex((s) => s.id === sourceId)
      if (index >= 0) {
        sources.value[index] = {
          ...sources.value[index],
          enabled: updated.enabled,
        }
      }
      status.value = "success"
      setTimeout(() => {
        if (status.value === "success") {
          status.value = "idle"
        }
      }, 3000)
      return updated
    } catch (err) {
      status.value = "error"
      saveError.value = err instanceof DataSourceApiError ? err.message : "切换数据源状态失败"
      throw err
    }
  }

  async function removeSource(sourceId: string) {
    status.value = "deleting"
    deleteError.value = ""

    try {
      await deleteDataSource(sourceId)
      // 从列表中移除
      sources.value = sources.value.filter((s) => s.id !== sourceId)
      total.value -= 1
      if (currentSource.value?.id === sourceId) {
        currentSource.value = null
      }
      status.value = "idle"
    } catch (err) {
      status.value = "error"
      deleteError.value = err instanceof DataSourceApiError ? err.message : "删除数据源失败"
      throw err
    }
  }

  function clearError() {
    error.value = ""
    saveError.value = ""
    deleteError.value = ""
    if (status.value === "error") {
      status.value = "idle"
    }
  }

  function reset() {
    status.value = "idle"
    sources.value = []
    total.value = 0
    currentSource.value = null
    error.value = ""
    saveError.value = ""
    deleteError.value = ""
  }

  return {
    // State
    status,
    sources,
    total,
    currentSource,
    error,
    saveError,
    deleteError,
    // Actions
    loadSources,
    loadSource,
    addSource,
    editSource,
    toggleSource,
    removeSource,
    clearError,
    reset,
  }
})