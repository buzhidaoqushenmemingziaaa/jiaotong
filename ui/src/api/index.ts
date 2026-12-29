import { http, LONG_TIMEOUT_MS } from './client'
import type {
  CaseInfo,
  CompareRequest,
  CompareResponse,
  ConfigSchema,
  Health,
  SolveRequest,
  SolveResult,
  SweepRequest,
  SweepResponse,
  TaskSnapshot,
} from './types'

// 真实后端的 9 个端点（对照 04_后端服务/api_server.py 的 do_GET / do_POST）
// - 任务与结果分开：先轮询 /api/task/{id}，done 之后再取 /api/result/{id}
// - 不存在的端点不要再加回来：/api/meta/*、/api/task/{id}/series、/api/config/validate、/api/export/*
// - 各函数返回 axios 响应，数据在 res.data 里

export const api = {
  /** 服务与引擎状态 */
  health() {
    return http.get<Health>('/api/health')
  },
  /** 算例列表（只有计数，没有配置内容） */
  cases() {
    return http.get<{ cases: CaseInfo[] }>('/api/cases')
  },
  /** 参数字段定义（describe_config，只读展示用） */
  schema() {
    return http.get<ConfigSchema>('/api/describe_config')
  },
  /** 错误码 → 中文文案（describe_errors）。外面包了一层 {errors} */
  errors() {
    return http.get<{ errors: Record<string, string> }>('/api/describe_errors')
  },
  /** 提交求解（异步）→ { task_id } */
  solve(payload: SolveRequest) {
    return http.post<{ task_id: string; status: string; mode?: string }>('/api/solve', payload)
  },
  /** 任务状态 + 进度 + 日志，不带结果 */
  task(id: string) {
    return http.get<TaskSnapshot>(`/api/task/${id}`)
  },
  /** 完整结果。任务没完成时后端返回 E4005 */
  result(id: string) {
    return http.get<SolveResult>(`/api/result/${id}`)
  },
  /** 方案对比（同步执行，耗时长） */
  compare(payload: CompareRequest) {
    return http.post<CompareResponse>('/api/compare', payload, { timeout: LONG_TIMEOUT_MS })
  },
  /** 敏感性扫描（同步执行，耗时长） */
  sweep(payload: SweepRequest) {
    return http.post<SweepResponse>('/api/sweep', payload, { timeout: LONG_TIMEOUT_MS })
  },
}

export type Api = typeof api
