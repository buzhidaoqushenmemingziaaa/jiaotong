import axios, { AxiosInstance } from 'axios'
import type { ApiErrorBody } from './types'

// baseURL 约定：留空，各接口函数自带 /api 前缀
// dev：Vite proxy 把 /api 转到真实后端 :8017
// 部署：前端静态服务 + 后端 8017，base 指向后端根（如 http://127.0.0.1:8017），前缀仍由接口函数提供
// 诊断页上换过的地址记在浏览器里，优先级高于构建时的 VITE_API_BASE
const BASE_KEY = 'rail:apiBase'
const DEFAULT_BASE = readSavedBase() || import.meta.env.VITE_API_BASE || ''

/** 上次在诊断页上切换到的后端地址；存储不可用时返回空串 */
function readSavedBase(): string {
  try {
    return localStorage.getItem(BASE_KEY) ?? ''
  } catch {
    return ''
  }
}

/** 普通请求（元数据、任务轮询）的超时。求解是异步任务，每次轮询都很短 */
const DEFAULT_TIMEOUT_MS = 30000

/**
 * 同步长请求（compare / sweep）的超时。
 * 后端同步执行，且与 solve 共用一把串行锁；正式算例一次求解就要几十秒，扫描多个点会到分钟级。
 */
export const LONG_TIMEOUT_MS = 10 * 60 * 1000

/**
 * 后端错误统一成 ApiError：页面直接显示 code 与 message。
 * 文案一律来自后端，前端不自编业务提示。
 */
export class ApiError extends Error {
  code: string
  status?: number

  constructor(code: string, message: string, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

/** 把任意异常转成 {code, message}，给只需要展示的地方用 */
export function toErrorBody(e: unknown): ApiErrorBody {
  if (e instanceof ApiError) return { code: e.code, message: e.message }
  return { code: 'E_CLIENT', message: e instanceof Error ? e.message : String(e) }
}

export const http: AxiosInstance = axios.create({
  baseURL: DEFAULT_BASE,
  timeout: DEFAULT_TIMEOUT_MS,
})

// 响应拦截器：后端出错时返回 HTTP 400/404/500 + {error:{code,message}}，这里解包成 ApiError
http.interceptors.response.use(
  (res) => res,
  (err: unknown) => {
    if (axios.isAxiosError(err)) {
      const e = (err.response?.data as { error?: ApiErrorBody } | undefined)?.error
      if (e?.code) {
        throw new ApiError(String(e.code), String(e.message ?? ''), err.response?.status)
      }
      if (err.response) {
        throw new ApiError('E_HTTP', `后端返回 HTTP ${err.response.status}`, err.response.status)
      }
      const reason = err.code === 'ECONNABORTED' ? '请求超时，后端没有在限定时间内返回' : '无法连接后端服务'
      throw new ApiError('E_NETWORK', `${reason}（${err.message}）`)
    }
    throw err
  },
)

// 运行时切换 baseURL：换后端地址时用。记到浏览器里，刷新后还连同一个后端
export function setBaseURL(base: string) {
  http.defaults.baseURL = base
  try {
    if (base) localStorage.setItem(BASE_KEY, base)
    else localStorage.removeItem(BASE_KEY)
  } catch {
    /* 存不了就算了 */
  }
}

export function getBaseURL(): string {
  return http.defaults.baseURL || ''
}
