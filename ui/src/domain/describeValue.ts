import type { CaseConfig } from './caseConfig'

/** 按点分路径取配置里的值，如 "line.stations"、"demand.profile_params.temporal_shape"。取不到返回 undefined */
export function getByPath(obj: unknown, path: string): unknown {
  return path.split('.').reduce<unknown>((acc, k) => {
    if (acc === null || acc === undefined || typeof acc !== 'object') return undefined
    return (acc as Record<string, unknown>)[k]
  }, obj)
}

export interface ValueView {
  /** 一行以内的摘要 */
  text: string
  /** 内容太长时，完整内容放这里，用悬浮提示展示 */
  full?: string
}

const MAX_INLINE = 6

function round(n: number, digits = 3): string {
  return String(Number(n.toFixed(digits)))
}

/** 把配置里的任意一个值变成一行摘要；数组和对象另给完整内容 */
export function describeValue(v: unknown): ValueView {
  if (v === undefined) return { text: '未提供' }
  if (v === null) return { text: 'null' }
  if (typeof v === 'number' || typeof v === 'boolean') return { text: String(v) }
  if (typeof v === 'string') {
    return v.length > 80 ? { text: `${v.slice(0, 80)}…`, full: v } : { text: v }
  }
  if (Array.isArray(v)) {
    if (v.length === 0) return { text: '（空数组）' }
    if (v.every((x) => typeof x === 'number')) {
      if (v.length <= MAX_INLINE) return { text: v.map((x) => round(x)).join('，') }
      const min = Math.min(...v)
      const max = Math.max(...v)
      const sum = v.reduce<number>((s, x) => s + x, 0)
      return { text: `${v.length} 项，${round(min)} 到 ${round(max)}，合计 ${round(sum)}`, full: v.map((x) => round(x)).join('，') }
    }
    if (v.every((x) => typeof x === 'string')) {
      return v.length <= MAX_INLINE
        ? { text: v.join('、') }
        : { text: `${v.length} 项：${v.slice(0, 4).join('、')} …`, full: v.join('、') }
    }
    // 对象数组：只列出每项的标识，完整内容放悬浮提示
    const labels = v.map((item) => {
      if (item && typeof item === 'object' && !Array.isArray(item)) {
        const o = item as Record<string, unknown>
        const id = o.id ?? o.key ?? o.name
        return typeof id === 'string' || typeof id === 'number' ? String(id) : '{…}'
      }
      return String(item)
    })
    return { text: `${v.length} 项：${labels.join('、')}`, full: JSON.stringify(v, null, 1) }
  }
  if (typeof v === 'object') {
    const keys = Object.keys(v as object)
    return {
      text: `${keys.length} 个键：${keys.slice(0, MAX_INLINE).join('、')}${keys.length > MAX_INLINE ? ' …' : ''}`,
      full: JSON.stringify(v, null, 1),
    }
  }
  return { text: String(v) }
}

/**
 * 参数说明页每个字段的取值。多数字段走通用摘要；
 * 几个结构复杂、但页面最关心的字段（车场、交路、断面客流、站名）单独写得好读一些。
 */
export function describeField(cfg: CaseConfig | undefined, key: string): ValueView {
  if (!cfg) return { text: '未提供' }

  if (key.startsWith('depots[].')) {
    const prop = key.slice('depots[].'.length)
    return {
      text: (cfg.depots ?? []).map((d) => `${d.id}：${String(d[prop] ?? 'null')}`).join('；'),
    }
  }
  if (key === 'routings') {
    return {
      text: (cfg.routings ?? [])
        .map((r) => `${r.id}（${r.origin_name ?? r.origin} 至 ${r.terminus_name ?? r.terminus}，周期 ${r.cycle_time_min} 分钟）`)
        .join('；'),
      full: JSON.stringify(cfg.routings, null, 1),
    }
  }
  if (key === 'line.stations') {
    const stations = cfg.line?.stations ?? []
    return stations.length <= MAX_INLINE
      ? { text: stations.join('、') }
      : { text: `${stations.length} 站：${stations.slice(0, 4).join('、')} …`, full: stations.join('、') }
  }
  // {peak: number[]} 这种形状：每个高峰给项数和最大值
  const raw = getByPath(cfg, key)
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const entries = Object.entries(raw as Record<string, unknown>)
    if (entries.length && entries.every(([, v]) => Array.isArray(v) && v.every((x) => typeof x === 'number'))) {
      return {
        text: entries.map(([pk, v]) => `${pk}：${(v as number[]).length} 项，最大 ${Math.max(...(v as number[]))}`).join('；'),
        full: JSON.stringify(raw, null, 1),
      }
    }
  }
  return describeValue(raw)
}
