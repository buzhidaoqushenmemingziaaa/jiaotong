import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/api'
import { toErrorBody } from '@/api/client'
import type { ConfigSchema } from '@/api/types'

/**
 * 后端的元数据：参数字段定义（describe_config）和错误码文案（describe_errors）。
 * 两样都是后端给的，前端只查表展示，不手抄字段、不自编文案。
 */
export const useMetaStore = defineStore('meta', () => {
  const schema = ref<ConfigSchema>({ groups: [] })
  const errorMap = ref<Record<string, string>>({})
  const schemaError = ref('')
  const errorsError = ref('')

  /** 拉参数字段定义。已加载过就不重复请求 */
  async function loadSchema(force = false): Promise<void> {
    if (!force && schema.value.groups.length) return
    schemaError.value = ''
    try {
      const res = await api.schema()
      schema.value = res.data ?? { groups: [] }
    } catch (e: unknown) {
      schemaError.value = toErrorBody(e).message
    }
  }

  /** 拉错误码文案。已加载过就不重复请求 */
  async function loadErrors(force = false): Promise<void> {
    if (!force && Object.keys(errorMap.value).length) return
    errorsError.value = ''
    try {
      const res = await api.errors()
      errorMap.value = res.data?.errors ?? {}
    } catch (e: unknown) {
      errorsError.value = toErrorBody(e).message
    }
  }

  /** 错误码对应的文案；表里没有就返回空串，由调用方决定怎么显示 */
  function errorText(code: string): string {
    return errorMap.value[code] ?? ''
  }

  return { schema, errorMap, schemaError, errorsError, loadSchema, loadErrors, errorText }
})
