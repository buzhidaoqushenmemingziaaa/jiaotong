import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/api'
import { getBaseURL, setBaseURL, toErrorBody } from '@/api/client'
import type { Health } from '@/api/types'

// 全局状态：后端地址 + 健康自检结果。算例列表在 stores/cases.ts
export const useAppStore = defineStore('app', () => {
  /** 当前 baseURL：留空表示走 Vite proxy 或同源；指向别的后端时填后端根地址 */
  const baseURL = ref(getBaseURL())
  const health = ref<Health | null>(null)
  const lastError = ref('')

  /** 后端可用 = /api/health 返回 ok 且引擎 available */
  const online = computed(() => health.value?.ok === true && health.value.engine === 'available')

  async function checkHealth() {
    try {
      const res = await api.health()
      health.value = res.data
      lastError.value = ''
    } catch (e: unknown) {
      health.value = null
      lastError.value = toErrorBody(e).message
    }
  }

  function switchBackend(base: string) {
    setBaseURL(base)
    baseURL.value = base
    void checkHealth()
  }

  return { baseURL, health, online, lastError, checkHealth, switchBackend }
})
