import type { Series, SolveResult } from '@/api/types'
import type { CaseConfig } from './caseConfig'

export interface InventoryView {
  /** 准备中：已唤醒、还没到岗 */
  P: Series
  /** 整备中：已回段、还没回到待班 */
  E: Series
  /** 待班：步末库存 */
  b: Series
  /** backend = 后端的 inventory 字段；rebuilt = 后端没给，前端按公式重建 */
  source: 'backend' | 'rebuilt'
}

/**
 * 车底库存序列。优先用后端返回的 inventory；后端计算失败时会静默省略这个字段，
 * 那就按页面取数表给的公式，用 timeseries 的操作量重建：
 *   P[d,t] = P0[d] + Σ x[d,j]，j 从 max(0, t−τ+1) 到 t；τ=0 时为空
 *   E[d,t] = E0[d] + Σ s[d,j]，j 从 max(0, t−r) 到 t，r 为回段整备步数
 *
 * ★ timeseries 的 x、u、s 是每步操作量，不是库存，不能直接拿来画。
 */
export function inventoryOf(r: SolveResult | null | undefined, cfg: CaseConfig | undefined): InventoryView | null {
  const ts = r?.timeseries
  if (!ts?.x || !ts?.s || !ts?.b) return null

  const inv = r?.inventory
  if (inv?.P && inv?.E && inv?.b) return { P: inv.P, E: inv.E, b: inv.b, source: 'backend' }

  const sc = cfg?.scenario
  const P0 = sc?.preparing_per_depot ?? {}
  const E0 = sc?.maintaining_per_depot ?? {}
  const pu = (r?.params_used ?? {}) as Record<string, unknown>
  // 生效的 τ：含本次请求的覆盖值，比读配置可靠
  const tau = (pu.tau_steps ?? {}) as Record<string, number>
  const rep = Number(pu.reprep_steps ?? sc?.reprep_steps ?? 0)

  const P: Series = {}
  const E: Series = {}
  for (const d of Object.keys(ts.x)) {
    const xs = ts.x[d] ?? []
    const ss = ts.s[d] ?? []
    const t0 = Number(tau[d] ?? 0)
    P[d] = xs.map((_, t) => (P0[d] ?? 0) + xs.slice(Math.max(0, t - t0 + 1), t + 1).reduce((a, b) => a + b, 0))
    E[d] = ss.map((_, t) => (E0[d] ?? 0) + ss.slice(Math.max(0, t - rep), t + 1).reduce((a, b) => a + b, 0))
  }
  return { P, E, b: { ...ts.b }, source: 'rebuilt' }
}
