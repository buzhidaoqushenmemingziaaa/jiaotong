/**
 * 数值与文案的格式化工具。
 * 页面取数表的规则：字段缺失显示「未提供」，不可默认为零。
 */

/** 数值格式化：缺失或非有限数一律显示占位符，绝不显示 NaN、undefined，也不默认成 0 */
export function fmt(v: unknown, digits = 2, placeholder = '未提供'): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return placeholder
  return v.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

/** 整数格式化（列数、变量数等） */
export function fmtInt(v: unknown, placeholder = '未提供'): string {
  return fmt(v, 0, placeholder)
}

/** 入参已经是百分数（relative_pct、mape_realized_pct） */
export function fmtPct(v: unknown, digits = 2, placeholder = '未提供'): string {
  const s = fmt(v, digits, placeholder)
  return s === placeholder ? s : `${s}%`
}

/** 入参是比例（0.2 → 20%），如 forecast_error_mape */
export function fmtRatioPct(v: unknown, digits = 1, placeholder = '未提供'): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return placeholder
  return `${(v * 100).toFixed(digits)}%`
}

/** 秒 → "1 分 50 秒" 这类好读的耗时 */
export function fmtSeconds(v: unknown, placeholder = '未提供'): string {
  if (typeof v !== 'number' || !Number.isFinite(v) || v < 0) return placeholder
  if (v < 60) return `${v.toFixed(1)} 秒`
  const m = Math.floor(v / 60)
  const s = Math.round(v - m * 60)
  return s ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

const PEAK_LABELS: Record<string, string> = { morning: '早高峰', evening: '晚高峰' }

/** 高峰名 → 「早高峰（morning）」；不认识的名字原样返回 */
export function peakLabel(p: string): string {
  return PEAK_LABELS[p] ? `${PEAK_LABELS[p]}（${p}）` : p
}
