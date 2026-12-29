/**
 * 结果导出（前端生成）。后端没有导出接口，word/pdf 报告不在这一版范围里。
 *
 * CSV 规则：
 *  - 数字按后端原值输出，不做千分位、不四舍五入（Excel 里再格式化）。
 *  - 缺失字段留空，不写 0。
 *  - 带 BOM、逗号分隔、CRLF 换行，Excel 直接打开中文不乱码。
 */
import type { SolveResult } from '@/api/types'

/** CSV 单元格转义：含逗号、引号、换行时加引号 */
function cell(v: unknown): string {
  if (v === undefined || v === null) return ''
  const s = typeof v === 'number' ? String(v) : String(v)
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

export function toCsv(rows: unknown[][]): string {
  return `\uFEFF${rows.map((r) => r.map(cell).join(',')).join('\r\n')}\r\n`
}

export function download(filename: string, text: string, mime: string): void {
  const blob = new Blob([text], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/** 求解模式：结果里带 eps_check 或 mode=eps 的按 ε 算 */
function modeOf(r: SolveResult): string {
  return r.mode === 'eps' || r.eps_check ? 'eps' : 'single'
}

/** 导出文件名的前缀：算例_高峰_模式 */
export function exportStem(r: SolveResult): string {
  return `${r.case_id}_${r.peak}_${modeOf(r)}`
}

/** 指标表：参考结算的 KPI、峰值时段各交路在线列数、求解器信息 */
export function kpiRows(r: SolveResult): unknown[][] {
  const rs = r.reference_settlement
  const sv = r.solver ?? ({} as SolveResult['solver'])
  return [
    ['指标', '数值', '单位'],
    ['算例', r.case_id, ''],
    ['高峰', r.peak, ''],
    ['求解模式', modeOf(r), ''],
    ['结果状态', r.status, ''],
    ['目标值（参考结算）', rs?.objective, ''],
    ['等待成本', rs?.wait, '人·h'],
    ['超定员缺口', rs?.crowd1, '人/h'],
    ['超最大载客缺口', rs?.crowd2, '人/h'],
    ['车公里', rs?.km, '列·km'],
    ['待班及准备占用', rs?.hold, '列·步'],
    ['峰值在线车底', rs?.peak_online, '列'],
    ...Object.entries(rs?.peak_alloc ?? {}).map(([rid, n]) => [`峰值时段在线列数 ${rid}`, n, '列']),
    ['求解器', sv.name, ''],
    ['求解器状态', sv.status, ''],
    ['求解耗时', sv.runtime_s ?? sv.elapsed, '秒'],
    ['最优性范围', sv.optimality_scope, ''],
  ]
}

type Series = Record<string, number[]>

/** 字典键按数值排序（区段 "1".."M"），非数值键保持原顺序 */
function sortedKeys(s: Series | undefined): string[] {
  if (!s) return []
  return Object.keys(s).sort((x, y) => Number(x) - Number(y) || x.localeCompare(y))
}

/**
 * 时序宽表：一行一个时段。列名用后端 timeseries 的键名，中括号里是交路 / 车场 / 区段的编号。
 * 区段的键是 "1".."M"，普通模式的 t 从 1 起，ε 模式从 0 起。
 */
export function timeseriesRows(r: SolveResult): unknown[][] {
  const ts = r.timeseries
  if (!ts) return [['后端没有返回 timeseries']]
  const T = ts.t?.length ?? ts.a_total?.length ?? 0

  const cols: { name: string; get: (i: number) => unknown }[] = []
  const push = (name: string, get: (i: number) => unknown) => cols.push({ name, get })
  const bySeries = (key: string, s: Series | undefined) => {
    for (const k of sortedKeys(s)) push(`${key}[${k}]`, (i) => s?.[k]?.[i])
  }

  push('t', (i) => ts.t?.[i])
  push('a_total', (i) => ts.a_total?.[i])
  bySeries('a', ts.a)
  bySeries('w', ts.w)
  bySeries('x', ts.x)
  bySeries('u', ts.u)
  bySeries('b', ts.b)
  bySeries('s', ts.s)
  if (ts.z) push('z', (i) => ts.z?.[i])
  bySeries('F', ts.F)
  bySeries('q_hat', ts.q_hat)
  bySeries('q_true', ts.q_true)
  bySeries('g1', ts.g1)
  bySeries('g2', ts.g2)
  bySeries('qg_hat', ts.qg_hat)
  bySeries('qg_true', ts.qg_true)
  bySeries('g', ts.g)

  const header = cols.map((c) => c.name)
  const body = Array.from({ length: T }, (_, i) => cols.map((c) => c.get(i)))
  return [header, ...body]
}

/** 库存表：一行一个时段，每个车场的待班 b、准备中 P、整备中 E（列） */
export function inventoryRows(r: SolveResult): unknown[][] {
  const inv = r.inventory
  if (!inv) return [['后端没有返回 inventory']]
  const t = r.timeseries?.t ?? []
  const T = Object.values(inv.b ?? {})[0]?.length ?? t.length
  const cols: { name: string; get: (i: number) => unknown }[] = []
  for (const k of ['b', 'P', 'E'] as const) {
    for (const d of Object.keys(inv[k] ?? {})) cols.push({ name: `${k}[${d}]`, get: (i) => inv[k]?.[d]?.[i] })
  }
  return [
    ['t', ...cols.map((c) => c.name)],
    ...Array.from({ length: T }, (_, i) => [t[i] ?? i + 1, ...cols.map((c) => c.get(i))]),
  ]
}
