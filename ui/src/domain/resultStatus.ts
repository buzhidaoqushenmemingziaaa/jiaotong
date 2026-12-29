import type { SolveResult } from '@/api/types'

/**
 * 求解结果的状态判定（页面取数表「状态映射」）。
 *
 * 任务态（queued / running / done / failed）在 solve store 里处理，这里只管「拿到了结果之后怎么称呼它」。
 *
 * ★ 不盲信 status_detail.class：后端判定函数检查的求解状态是 "timelimit"，
 *   而引擎超时返回的是 "timeout"，对不上就被归成 not_solved（实测 SZ14 超时时就会出现，
 *   明明有完整方案却显示「未取得解」）。所以这里按结果自身的事实重新判定，
 *   status_detail 只在它说得更明确时采用。
 */

export type StatusTag = 'success' | 'warning' | 'danger' | 'info'

export interface ResultStatusView {
  kind: 'optimal' | 'feasible' | 'timeout' | 'eps_certified' | 'eps_violated' | 'unsolved'
  label: string
  tag: StatusTag
  note: string
}

const EPS_CHECK_TOL = 1e-9

/** 结果里是否带完整方案：五类序列齐全且等长。没有完整方案就不能说「有可行解」 */
export function hasCompletePlan(r: SolveResult | null | undefined): boolean {
  const ts = r?.timeseries
  if (!ts) return false
  const T = ts.a_total?.length ?? 0
  if (T === 0) return false
  const full = (s: Record<string, number[]> | undefined) =>
    !!s && Object.keys(s).length > 0 && Object.values(s).every((arr) => Array.isArray(arr) && arr.length === T)
  return ['a', 'x', 'u', 'b', 's'].every((k) => full(ts[k as 'a']))
}

function isEps(r: SolveResult): boolean {
  return !!r.eps_check || r.mode === 'eps' || r.status === 'eps_violated'
}

/**
 * 求解耗时（秒）：普通结果用 summary.solve_time_s；ε 结果没有 summary，只有 solver.elapsed。
 * 都没有返回 undefined，页面显示「未提供」。
 */
export function solveSeconds(r: SolveResult | null | undefined): number | undefined {
  const pick = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : undefined)
  return pick(r?.summary?.solve_time_s) ?? pick(r?.solver?.runtime_s) ?? pick(r?.solver?.elapsed)
}

export function classifyResult(r: SolveResult | null | undefined): ResultStatusView {
  if (!r) return { kind: 'unsolved', label: '未取得解', tag: 'info', note: '' }

  const cls = r.status_detail?.class
  const solverStatus = String(r.solver?.status ?? '').toLowerCase()
  const complete = hasCompletePlan(r)

  // 1. ε 模式：只看认证结果
  if (isEps(r)) {
    const chk = r.eps_check
    const violated = r.status === 'eps_violated' || cls === 'eps_violated' || chk?.certified !== true
    if (violated) {
      return {
        kind: 'eps_violated',
        label: '未通过 ε 认证',
        tag: 'danger',
        note: r.status_detail?.note || '精确值超出上限，不可作为可行方案使用。',
      }
    }
    // 只有等待上限（cap_w 非空）经过精确值复核；其它上限只是「模型内满足」
    if (chk?.cap_w == null) {
      return {
        kind: 'eps_certified',
        label: '上限在模型内满足（未做精确复核）',
        tag: 'warning',
        note: '后端只对等待成本上限做精确值复核，其它上限未经复核。',
      }
    }
    const proven = r.solver?.proven === true
    return {
      kind: 'eps_certified',
      label: proven ? 'ε 已认证，内部模型已证最优' : 'ε 已认证，最优性未确认',
      tag: proven ? 'success' : 'warning',
      note: r.status_detail?.note || '',
    }
  }

  // 2. 超时：有完整方案才敢说「有可行解」
  if (r.status === 'timeout' || solverStatus === 'timeout' || solverStatus === 'timelimit') {
    if (complete) {
      return {
        kind: 'timeout',
        label: '达到时限，返回当前最好方案（未证最优）',
        tag: 'warning',
        note: r.solver?.gap != null ? `求解器报告的 gap 为 ${r.solver.gap.toExponential(2)}` : '',
      }
    }
    return { kind: 'unsolved', label: '求解未完成或候选待核验', tag: 'danger', note: r.status_detail?.note || '' }
  }

  // 3. 已证最优：以 gap≈0 或后端分类为证据（普通 B 响应没有 solver.proven）
  const gap = typeof r.solver?.gap === 'number' ? r.solver.gap : null
  if (cls === 'optimal_proven' || (solverStatus === 'optimal' && gap != null && Math.abs(gap) <= EPS_CHECK_TOL)) {
    return {
      kind: 'optimal',
      label: '已求得最优（内部模型）',
      tag: 'success',
      note: '引擎内部模型达到最优判据，不等于参考评价目标已最优。',
    }
  }

  // 4. 其余：有完整方案就是可行解，否则当作没解出来
  if (complete) {
    return { kind: 'feasible', label: '可行解，未证最优', tag: 'warning', note: r.status_detail?.note || '' }
  }
  return { kind: 'unsolved', label: '未取得解', tag: 'danger', note: r.status_detail?.note || '' }
}
