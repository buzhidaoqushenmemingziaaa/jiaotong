import type { EpsCostKey, EpsMinimize, SolveRequest, WeightKey } from '@/api/types'

/**
 * 求解页的调参面板 → /api/solve 请求体。
 *
 * 后端支持的顶层覆盖只有这几项：tau_steps、weights、peak_section_flow_target、forecast_error_mape（+ seed），
 * 外加 ε 模式的 mode / eps / minimize。其它键会被静默忽略，所以这里只拼这些。
 */

/**
 * 默认求解时限（秒）。时限按单个子问题计；
 * 本机实测 SZ14 约 110 秒达到最优（B 的机器 19 秒），180 也是后端的默认值。
 */
export const DEFAULT_TIME_LIMIT_S = 180

/** 默认出库提前期。算例配置里都是 null（即 0 步），不显式传就看不到时滞效果 */
export const DEFAULT_TAU_STEPS = 1

export const WEIGHT_KEYS: WeightKey[] = ['alpha', 'beta1', 'beta2', 'gamma', 'delta']

/** 五项权重各自对应哪一项成本（顺序与目标函数一致） */
export const WEIGHT_LABELS: Record<WeightKey, string> = {
  alpha: '等待',
  beta1: '超定员',
  beta2: '超最大载客',
  gamma: '车公里',
  delta: '待班',
}

export interface EpsCostDef {
  key: EpsCostKey
  label: string
  unit: string
  /** reference_settlement 里对应的那一项 */
  field: 'wait' | 'crowd1' | 'crowd2' | 'hold' | 'km'
  /** 后端是否对这一项的上限做精确值复核 */
  exact: boolean
}

/** ε 可以设上限的五项成本。只有等待成本经过精确认证，其余只是「模型内满足」 */
export const EPS_COSTS: EpsCostDef[] = [
  { key: 'cost_wait', label: '等待成本', unit: '人·h', field: 'wait', exact: true },
  { key: 'cost_crowd1', label: '超定员缺口', unit: '人/h', field: 'crowd1', exact: false },
  { key: 'cost_crowd2', label: '超最大载客缺口', unit: '人/h', field: 'crowd2', exact: false },
  { key: 'cost_hold', label: '待班及准备占用', unit: '列·步', field: 'hold', exact: false },
  { key: 'cost_km', label: '车公里', unit: '列·km', field: 'km', exact: false },
]

export const MINIMIZE_OPTIONS: { value: EpsMinimize; label: string }[] = [
  { value: 'cost_km', label: '车公里最少' },
  { value: 'cost_wait', label: '等待成本最少' },
  { value: 'cost_hold', label: '待班及准备占用最少' },
]

export interface SolveOptions {
  time_limit_s: number
  tau_steps: number
  /** 只放和算例默认值不同的权重键 */
  weights: Partial<Record<WeightKey, number>>
  /** 只在用户改过时才有值 */
  peak_section_flow_target: number | null
  /** 预测误差 MAPE，取 0 到 0.5；0 表示不注入 */
  mape: number
  seed: number
  epsEnabled: boolean
  epsKey: EpsCostKey
  /** 上限值；为 null 时 ε 模式不提交 */
  epsCap: number | null
  minimize: EpsMinimize
}

export function defaultOptions(): SolveOptions {
  return {
    time_limit_s: DEFAULT_TIME_LIMIT_S,
    tau_steps: DEFAULT_TAU_STEPS,
    weights: {},
    peak_section_flow_target: null,
    mape: 0,
    seed: 0,
    epsEnabled: false,
    epsKey: 'cost_wait',
    epsCap: null,
    minimize: 'cost_km',
  }
}

/**
 * 面板选项 → 请求体。只拼后端认识的键，没改动的项不带。
 * ε 开着但没填上限时不进 ε 模式，照普通模式求解。
 */
export function buildRequest(caseId: string, peak: string, o: SolveOptions): SolveRequest {
  const req: SolveRequest = {
    case: caseId,
    peak,
    time_limit_s: o.time_limit_s,
    tau_steps: o.tau_steps,
  }
  if (Object.keys(o.weights).length) req.weights = o.weights
  if (o.peak_section_flow_target != null) req.peak_section_flow_target = o.peak_section_flow_target
  if (o.mape > 0) {
    req.forecast_error_mape = o.mape
    req.forecast_error_seed = o.seed
  }
  if (o.epsEnabled && o.epsCap != null) {
    req.mode = 'eps'
    req.eps = { [o.epsKey]: o.epsCap }
    req.minimize = o.minimize
  }
  return req
}
