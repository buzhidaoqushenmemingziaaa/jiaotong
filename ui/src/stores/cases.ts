import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/api'
import { toErrorBody } from '@/api/client'
import type { CaseInfo } from '@/api/types'
import type { CaseConfig } from '@/domain/caseConfig'

/**
 * 算例 store：后端的算例列表 + 打包进前端的算例配置副本。
 *
 * 后端没有任何接口返回线路、交路、需求这些配置内容（/api/cases 只有计数），
 * 所以配置用 npm run sync:cases 从交付包 06_配套文件 复制进 src/data/cases/。
 * 副本会过期：运行时拿 /api/cases 的站数、总里程等计数和副本对一下，
 * 对不上就在页面上提示，见 issues。
 */

// 打包进来的配置（构建时就定下来）。_manifest.json 是同步清单，不是算例
const modules = import.meta.glob('@/data/cases/*.json', { eager: true, import: 'default' }) as Record<
  string,
  unknown
>
const localConfigs: CaseConfig[] = Object.entries(modules)
  .filter(([path]) => !path.includes('/_'))
  .map(([, cfg]) => cfg as CaseConfig)
const localById = new Map(localConfigs.map((c) => [c.meta.case_id, c]))

/** 副本和后端算例对不对得上。只比 /api/cases 暴露的计数，比不出的改动（如运行时分）发现不了 */
function compare(cfg: CaseConfig, info: CaseInfo): string[] {
  const diffs: string[] = []
  const stations = cfg.line?.stations?.length ?? 0
  if (stations !== info.stations) diffs.push(`站数 ${stations} 对 ${info.stations}`)
  if (typeof cfg.line?.total_length_km === 'number' && Math.abs(cfg.line.total_length_km - info.length_km) > 0.01) {
    diffs.push(`总里程 ${cfg.line.total_length_km} 对 ${info.length_km} km`)
  }
  const routings = cfg.routings?.length ?? 0
  if (routings !== info.routings) diffs.push(`交路数 ${routings} 对 ${info.routings}`)
  if (cfg.scenario?.max_fleet_total !== undefined && cfg.scenario.max_fleet_total !== info.fleet) {
    diffs.push(`车底上界 ${cfg.scenario.max_fleet_total} 对 ${info.fleet}`)
  }
  return diffs
}

export const useCasesStore = defineStore('cases', () => {
  /** /api/cases 返回的算例列表 */
  const list = ref<CaseInfo[]>([])
  const error = ref('')

  let inflight: Promise<void> | null = null

  /** 拉算例列表。已加载过就不重复请求；正在进行中的请求直接复用 */
  function load(force = false): Promise<void> {
    if (inflight) return force ? inflight.then(() => load(true)) : inflight
    if (!force && list.value.length) return Promise.resolve()
    inflight = (async () => {
      try {
        const res = await api.cases()
        list.value = res.data?.cases ?? []
        error.value = ''
      } catch (e: unknown) {
        error.value = toErrorBody(e).message
      } finally {
        inflight = null
      }
    })()
    return inflight
  }

  function configFor(caseId: string): CaseConfig | undefined {
    return localById.get(caseId)
  }

  /** 副本校验结果。空数组表示后端的每个算例都能在前端找到一致的副本 */
  const issues = computed(() =>
    list.value.flatMap((info) => {
      const cfg = localById.get(info.case_id)
      if (!cfg) return [`${info.case_id}：后端有这个算例，前端没有打包它的配置。运行 npm run sync:cases`]
      const d = compare(cfg, info)
      return d.length
        ? [`${info.case_id}：前端副本与后端不一致（${d.join('；')}），图可能画错。运行 npm run sync:cases`]
        : []
    }),
  )

  /** 前端打包了的算例 id（诊断页用来找「前端有、后端没有」的算例） */
  const localCaseIds: string[] = localConfigs.map((c) => c.meta.case_id)

  return { list, error, issues, localCaseIds, load, configFor }
})
