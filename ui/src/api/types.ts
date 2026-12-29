/**
 * 真实后端（v5 包 04_后端服务/api_server.py）的请求与响应类型。
 *
 * 字段以包内 10_前端示例/*.json 的真实响应为准：
 *  - 普通结果与 ε 结果的字段不完全一致（ε 结果没有 F/g1/g2/q_hat/q_true，
 *    solver、summary 的字段名也不同），所以随模式变化的字段一律标成可选。
 *  - 后端以后多返回字段不会破坏类型，这里只声明前端会读的字段。
 */

// ---------- 元数据 ----------

/** GET /api/health。cases 是算例个数，不是数组 */
export interface Health {
  ok: boolean
  engine: string
  engine_dir: string
  engine_error: string | null
  cases: number
  tasks: number
  version: string
  time: string
}

/** GET /api/cases → cases[]。只有计数，没有配置内容 */
export interface CaseInfo {
  case_id: string
  name: string
  file: string
  peaks: string[]
  stations: number
  length_km: number
  fleet: number
  routings: number
  error?: string
}

/** GET /api/describe_config 的字段定义。没有 default、enum */
export interface FieldDef {
  key: string
  label: string
  type: string
  unit?: string
  required?: boolean
  editable?: boolean
  doc?: string
}

export interface GroupDef {
  id: string
  title: string
  fields: FieldDef[]
}

export interface ConfigSchema {
  groups: GroupDef[]
}

// ---------- 任务与错误 ----------

/** 后端统一错误体；出错时是 HTTP 400/404/500 + {error:{code,message}} */
export interface ApiErrorBody {
  code: string
  message: string
}

export type TaskStatus = 'queued' | 'running' | 'done' | 'failed'

export interface TaskLog {
  /** 距任务创建的秒数 */
  t: number
  msg: string
}

/** GET /api/task/{id}。只带任务状态，不带结果 */
export interface TaskSnapshot {
  task_id: string
  kind: string
  status: TaskStatus
  /** 0 到 100 */
  progress: number
  stage: string
  logs: TaskLog[]
  error: ApiErrorBody | null
  params: Record<string, unknown>
  created: number
  finished: number | null
}

// ---------- 求解请求 ----------

/** ε 模式可以设上限的成本（键名与契约一致） */
export type EpsCostKey = 'cost_wait' | 'cost_crowd1' | 'cost_crowd2' | 'cost_hold' | 'cost_km'

export type EpsMinimize = 'cost_km' | 'cost_wait' | 'cost_hold'

export type WeightKey = 'alpha' | 'beta1' | 'beta2' | 'gamma' | 'delta'

/**
 * POST /api/solve 的请求体：算例 + 少量顶层覆盖参数。
 *
 * ★ 后端只认识下面这些键，其它不认识的键会被静默忽略（既不报错也不生效），
 *   所以不要往里塞别的字段。整份 config 会整体替换算例配置，前端不用。
 */
export interface SolveRequest {
  case: string
  peak: string
  time_limit_s: number
  /** 出库提前期（步）。算例配置里默认为 null，即按 0 步求解 */
  tau_steps?: number
  weights?: Partial<Record<WeightKey, number>>
  /** 高峰断面客流目标（人/h），后端按比例缩放整条断面剖面 */
  peak_section_flow_target?: number
  /** 预测误差，取 0 到 0.5 */
  forecast_error_mape?: number
  forecast_error_seed?: number
  /** ε 模式：mode="eps"，另加 eps 与 minimize */
  mode?: 'eps'
  eps?: Partial<Record<EpsCostKey, number>>
  minimize?: EpsMinimize
}

// ---------- 求解结果 ----------

/** 按交路 / 车场 / 区段索引的等长数组，如 a["r0"][t-1] */
export type Series = Record<string, number[]>

export interface Timeseries {
  /** 普通模式从 1 起；ε 模式从 0 起。按数组下标取值即可，不要拿 t 的值当键 */
  t: number[]
  a: Series
  w: Series
  x: Series
  u: Series
  b: Series
  s: Series
  a_total: number[]
  z: number[]
  /** 以下字段 ε 结果没有 */
  F?: Series
  g1?: Series
  g2?: Series
  q_hat?: Series
  q_true?: Series
  qg_hat?: Series
  qg_true?: Series
  g?: Series
}

/** 参考结算：五项 KPI 的权威来源 */
export interface ReferenceSettlement {
  basis: string
  objective: number
  /** 人·h */
  wait: number
  /** 人/h */
  crowd1: number
  /** 人/h */
  crowd2: number
  /** 列·km */
  km: number
  /** 列·步 */
  hold: number
  peak_alloc: Record<string, number>
  peak_online: number
  refs: { W: number; C: number; K: number; H: number }
  note: string
}

export interface ValidateItem {
  code: string
  name: string
  pass: boolean
  detail: string
}

export interface SolverInfo {
  name: string
  status: string
  /** 普通模式：gap / objective / lower_bound / variables / constraints / runtime_s */
  gap?: number | null
  objective?: number | null
  lower_bound?: number | null
  variables?: number
  constraints?: number
  runtime_s?: number
  /** ε 模式：proven / elapsed / nvars / ncons */
  proven?: boolean
  elapsed?: number
  nvars?: number
  ncons?: number
  optimality_scope?: string
  time_limit_scope?: string
  [k: string]: unknown
}

export interface Summary {
  /** 参考结算口径的目标值，与 reference_settlement.objective 相同 */
  objective: number | null
  /** 引擎自报目标值，只作诊断 */
  engine_objective?: number | null
  peak_online?: number
  solve_time_s?: number
  total_wakeups?: number
  max_standby?: number
  structure_changes?: number
  forecast_objective?: number | null
  actual_objective?: number | null
  perfect_information_objective?: number | null
  regret?: number | null
  /** ε 模式才有 */
  model_wait?: number | null
  /**
   * cost_wait 等于 wait_raw×60（人·min），cost_crowd 是速率且没拆成两项。
   * ★ 不要拿 summary.cost_* 做卡片，KPI 一律读 reference_settlement
   */
  [k: string]: unknown
}

export interface ForecastMeta {
  mape_requested: number
  mape_realized_pct: number | null
  eta: number
  seed: number
  distribution: string
  mape_unit: string
  realized_unit: string
  scope?: string
}

/** ε 模式的认证信息。只有等待上限经过精确值复核 */
export interface EpsCheck {
  cap_w: number | null
  certified: boolean
  rounds: number
  model_w?: number
  exact_w?: number
  overrun?: number
  overrun_pct?: number
  history?: unknown[]
  note?: string
  reason?: string
}

/** 已重建好的库存序列：P 准备中、E 整备中、b 待班 */
export interface Inventory {
  P: Series
  E: Series
  b: Series
}

export type StatusClass =
  | 'optimal_proven'
  | 'feasible_unproven'
  | 'infeasible_proven'
  | 'eps_certified'
  | 'eps_violated'
  | 'not_solved'

/** GET /api/result/{id} */
export interface SolveResult {
  /** optimal / timeout / eps_violated */
  status: string
  case_id: string
  peak: string
  mode?: string
  summary: Summary
  timeseries: Timeseries
  solver: SolverInfo
  /** ε 结果没有 validate */
  validate?: { pass: boolean; items: ValidateItem[] }
  params_used: Record<string, unknown>
  messages: string[]
  reference_settlement?: ReferenceSettlement
  /** 可选字段：后端计算失败时会静默省略 */
  status_detail?: { class: StatusClass; note: string }
  inventory?: Inventory
  forecast?: ForecastMeta | null
  eps_check?: EpsCheck
  [k: string]: unknown
}

// ---------- 方案对比 ----------

export interface CompareVariant {
  variant_id: string
  name: string
  /** 为 null 或缺省表示保留全部交路 */
  routings?: string[] | null
}

export interface CompareRequest {
  case: string
  peak?: string
  time_limit_s?: number
  variants?: CompareVariant[]
}

export interface CompareRow {
  variant_id: string
  name: string
  objective: number | null
  engine_objective?: number | null
  wait_raw: number
  crowd1_raw: number
  crowd2_raw: number
  km_raw: number
  hold_raw: number
  peak_online: number
  peak_alloc?: Record<string, number>
  /** 以第一行为零点 */
  relative_pct: number | null
}

export interface CompareResponse {
  case: string
  peak: string
  base_variant: string
  refs_frozen: { W: number; C: number; K: number; H: number }
  note: string
  rows: CompareRow[]
}

// ---------- 敏感性扫描 ----------

export type SweepParam = 'mape' | 'tau_steps' | 'umax_tph' | 'alpha'

export interface SweepRequest {
  case: string
  peak?: string
  param: SweepParam
  values: number[]
  time_limit_s?: number
  forecast_error_seed?: number
}

/** 单点求解失败时只有 x 和 error */
export interface SweepPoint {
  x: number
  objective?: number | null
  engine_objective?: number | null
  cost_km?: number
  cost_wait?: number
  peak_online?: number
  forecast?: ForecastMeta | null
  regret?: number | null
  error?: ApiErrorBody
}

export interface SweepResponse {
  case: string
  param: SweepParam
  peak: string
  points: SweepPoint[]
}
