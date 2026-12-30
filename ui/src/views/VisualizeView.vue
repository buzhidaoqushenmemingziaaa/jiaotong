<script setup lang="ts">
/**
 * 运行可视化 —— 运行图、列车动画、车底运用、客流 vs 运力、满载率热力
 *
 * ★ 数据来源分两块：
 *   - 求解结果（timeseries / inventory）来自后端；
 *   - 线路本身的数据（站名、区间里程、运行时分、定员、交路周期、步长）来自前端打包的算例配置副本，
 *     因为后端不返回这些。没有这个算例的配置时，线路相关的图不画，也不拿假数据顶替。
 * ★ 验收硬标准：动画在线车底数与 timeseries.a_total 一致。
 * ★ ε 结果没有断面客流和发车频率，客流、满载率两张图显示「未提供」。
 */
import { computed, ref, watch, nextTick, onUnmounted } from 'vue'
import { storeToRefs } from 'pinia'
import * as echarts from 'echarts/core'
import { LineChart, BarChart, HeatmapChart } from 'echarts/charts'
import {
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  VisualMapComponent,
  DataZoomComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsCoreOption } from 'echarts/core'
import { VideoPlay, VideoPause, RefreshLeft } from '@element-plus/icons-vue'
import { useSolveStore } from '@/stores/solve'
import { useCasesStore } from '@/stores/cases'
import AnimCanvas from '@/components/visualize/AnimCanvas.vue'
import {
  buildTimetable,
  trainsAt,
  tripStops,
  type HeadwaySpec,
  type RoutingSpec,
  type StopRow,
  type TimetableRoute,
} from '@/components/visualize/timetable'
import { inventoryOf } from '@/domain/inventory'
import { fmt } from '@/domain/format'

echarts.use([
  LineChart,
  BarChart,
  HeatmapChart,
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  VisualMapComponent,
  DataZoomComponent,
  CanvasRenderer,
])

const solveStore = useSolveStore()
const casesStore = useCasesStore()
const { status, result } = storeToRefs(solveStore)

const hasResult = computed(() => status.value === 'done' && result.value !== null)
const ts = computed<Record<string, any>>(() => result.value?.timeseries ?? {})
const T = computed<number>(() => ts.value.t?.length ?? 0)

/** 本结果的线路配置（前端打包的算例配置副本） */
const lineCfg = computed(() => casesStore.configFor(solveStore.caseId))
const hasLine = computed(() => !!lineCfg.value)

const dtMin = computed<number>(() => lineCfg.value?.scenario.decision_period_min ?? 0)

/**
 * 时段起点按 06:00 显示。高峰的起始时刻不在算例配置里，这只是展示用的假定值。
 */
const START_HOUR = 6

function timeLabel(t: number): string {
  const m = (t - 1) * dtMin.value + START_HOUR * 60
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

/** 分钟数（自起始时刻起）→ "HH:MM" */
function minLabel(min: number): string {
  const m = Math.round(Math.max(0, min)) + START_HOUR * 60
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

// ---------- 线路与交路（来自算例配置） ----------

const topology = computed(() => {
  const L = lineCfg.value?.line
  const stations = L?.stations ?? []
  const sectionLen = L?.section_length_km ?? []
  const M = sectionLen.length || Math.max(stations.length - 1, 1)
  const fullKm = sectionLen.reduce((a, b) => a + b, 0) || L?.total_length_km || 0
  // 区间里程缺失的个别区间按均值摊
  const cumKm: number[] = [0]
  for (let i = 0; i < M; i++) cumKm.push(cumKm[i] + (sectionLen[i] ?? fullKm / M))
  return {
    M,
    fullKm: cumKm[M],
    stations,
    cumKm,
    sectionMid: cumKm.slice(0, -1).map((v, i) => v + (cumKm[i + 1] - v) / 2),
  }
})

const sectionIds = computed<string[]>(() =>
  Object.keys(ts.value.F ?? ts.value.q_hat ?? {}).sort((a, b) => Number(a) - Number(b)),
)

/** 第 i 个区间的名字：序号 + 两端站名 */
function sectionLabel(i: number): string {
  const s = topology.value.stations
  const a = s[i]
  const b = s[i + 1]
  return a && b ? `${i + 1} ${a}–${b}` : `区间 ${i + 1}`
}

/** 交路定义：只保留结果里真实存在的交路 */
const routingSpecs = computed<RoutingSpec[]>(() =>
  (lineCfg.value?.routings ?? [])
    .filter((r) => Object.prototype.hasOwnProperty.call(ts.value.a ?? {}, r.id))
    .map((r) => ({ id: r.id, origin: r.origin, terminus: r.terminus, cycleMin: r.cycle_time_min, name: r.name })),
)

/** 逐区间纯运行时分，用于运行图的精确斜率；配置里没有就返回 undefined，由还原算法按里程摊 */
const sectionRunMin = computed<number[] | undefined>(() => {
  const v = lineCfg.value?.line.run_time_min
  return Array.isArray(v) && v.length === topology.value.M && v.every((x) => typeof x === 'number' && x > 0)
    ? v
    : undefined
})

/** 各站停站时间（min），运行图上每站的平段；配置里没有就返回 undefined，按不停站画 */
const sectionDwellMin = computed<number[] | undefined>(() => {
  const v = lineCfg.value?.line.dwell_time_s
  return Array.isArray(v) && v.length === topology.value.stations.length && v.every((x) => typeof x === 'number' && x >= 0)
    ? v.map((x) => x / 60)
    : undefined
})

/** 最小行车间隔（min），用来把各交路的列车在区间上错开；配置里没有就不做 */
const headway = computed<HeadwaySpec | undefined>(() => {
  const h = lineCfg.value?.line.min_headway_s
  if (!h || typeof h !== 'object') return undefined
  const min = (v: unknown) => (typeof v === 'number' && v > 0 ? v / 60 : undefined)
  const spec: HeadwaySpec = {
    sharedMin: min(h.shared),
    exclusiveMin: min(h.exclusive),
    sharedSections: Array.isArray(h.shared_sections) ? h.shared_sections : [],
  }
  return spec.sharedMin === undefined && spec.exclusiveMin === undefined ? undefined : spec
})

const timetable = computed(() =>
  buildTimetable({
    routes: routingSpecs.value,
    a: (ts.value.a ?? {}) as Record<string, number[]>,
    T: T.value,
    dtMin: dtMin.value,
    topo: topology.value,
    sectionRunMin: sectionRunMin.value,
    sectionDwellMin: sectionDwellMin.value,
    headway: headway.value,
  }),
)

/** 停站时间的说明：配置里各站相同就说秒数，不同就说「各站不同」 */
const dwellNote = computed(() => {
  const v = sectionDwellMin.value
  if (!v) return '未提供'
  const secs = [...new Set(v.map((x) => Math.round(x * 60)))]
  return secs.length === 1 ? `各站统一 ${secs[0]} 秒` : '各站不同'
})

/** 图例名：配置里的交路名优先，否则「rid 起点–终点」 */
function legendName(r: TimetableRoute): string {
  if (r.name) return r.name
  const a = topology.value.stations[r.origin - 1] ?? `S${r.origin}`
  const b = topology.value.stations[r.terminus - 1] ?? `S${r.terminus}`
  return `${r.id} ${a}–${b}`
}
const nameOfRid = computed<Record<string, string>>(() =>
  Object.fromEntries(timetable.value.routes.map((r) => [r.id, legendName(r)])),
)

const routeIds = computed<string[]>(() => Object.keys(ts.value.a ?? {}).sort())

const routeColors: Record<string, string> = {
  r0: '#1f77b4', r1: '#d62728', r2: '#2ca02c', r3: '#9467bd',
}
function routeColor(rid: string): string {
  if (routeColors[rid]) return routeColors[rid]
  let h = 0
  for (let i = 0; i < rid.length; i++) h = (h * 31 + rid.charCodeAt(i)) | 0
  return `hsl(${Math.abs(h) % 360}, 60%, 55%)`
}

// ---------- 客流与满载率 ----------

/** 列车定员（人/列） */
const capacityC = computed<number>(() => lineCfg.value?.line.capacity_pax ?? 0)

/** 最大载客与定员之比。没有最大载客量时退回配置里的拥挤上断点 */
const rhoMax = computed<number>(() => {
  const L = lineCfg.value?.line
  if (L?.capacity_pax && L.capacity_max_pax) return L.capacity_max_pax / L.capacity_pax
  return lineCfg.value?.scenario.crowding_rho_upper ?? 0
})

/** 断面客流与发车频率。ε 结果没有这两组字段 */
const hasFlow = computed(() => !!ts.value.F && !!ts.value.q_hat && capacityC.value > 0)

/** 是否注入了预测误差（q_hat 与 q_true 不同） */
const hasForecastError = computed(() => {
  const qh = ts.value.q_hat
  const qt = ts.value.q_true
  if (!qh || !qt) return false
  return sectionIds.value.some((m) => (qh[m] ?? []).some((v: number, i: number) => v !== qt[m]?.[i]))
})

const stepLabels = computed(() => Array.from({ length: T.value }, (_, i) => timeLabel(i + 1)))

// ---------- 车底运用 ----------

const inventory = computed(() => inventoryOf(result.value, lineCfg.value))
const depotIds = computed<string[]>(() => Object.keys(inventory.value?.b ?? {}))

// ---------- 图表实例 ----------

const charts = new Map<string, echarts.ECharts>()

/**
 * 按容器 id 取图，没有就建。Tab 懒渲染时容器还不存在，返回 undefined。
 * 没有结果时整块图表被 v-if 卸载，结果回来后容器是新建的 DOM；
 * 这时旧实例还连着已销毁的元素，沿用它会画到看不见的地方（页面空白），必须重建
 */
function chartOf(id: string) {
  const el = document.getElementById(id)
  if (!el) return undefined
  let c = charts.get(id)
  if (c && c.getDom() !== el) {
    c.dispose()
    c = undefined
  }
  if (!c || c.isDisposed()) {
    c = echarts.init(el)
    charts.set(id, c)
  }
  // 从别的 Tab 切回来时容器刚显示，尺寸要重新量
  c.resize()
  return c
}

type Cell = [number, number, number | '-']

/** 把 sectionIds × 时步 铺成热力图数据；pick 返回 null 的格子留空 */
function heatData(pick: (m: string, t: number) => number | null): Cell[] {
  const out: Cell[] = []
  sectionIds.value.forEach((m, yi) => {
    for (let t = 0; t < T.value; t++) {
      const v = pick(m, t)
      out.push([t, yi, v == null ? '-' : Number(v.toFixed(3))])
    }
  })
  return out
}

/** 热力图的公共骨架：横轴时刻、纵轴区间 */
function heatOption(
  title: string,
  data: Cell[],
  visualMap: Record<string, unknown>,
  tip: (v: number) => string,
): EChartsCoreOption {
  return {
    title: { text: title, left: 'center', textStyle: { fontSize: 13, fontWeight: 'normal' } },
    tooltip: {
      position: 'top',
      formatter: (p: any) => {
        const v = p.value?.[2]
        if (v === '-') return ''
        return `${sectionLabel(p.value[1])}<br/>${stepLabels.value[p.value[0]]}：<b>${tip(v)}</b>`
      },
    },
    grid: { left: 180, right: 30, top: 48, bottom: 76 },
    xAxis: {
      type: 'category',
      data: stepLabels.value,
      axisLabel: { fontSize: 10, interval: Math.max(0, Math.ceil(T.value / 12) - 1) },
      splitArea: { show: true },
    },
    yAxis: {
      type: 'category',
      data: sectionIds.value.map((_, i) => sectionLabel(i)),
      axisLabel: { fontSize: 10 },
      inverse: true,
      splitArea: { show: true },
    },
    visualMap: { ...visualMap, orient: 'horizontal', left: 'center', bottom: 4 },
    series: [{ type: 'heatmap', data, emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.3)' } } }],
  }
}

// ---------- Tab 1：时空图（运行图） ----------

/** 运行图默认显示的分钟数。停站平段很短，铺满全程看不清，所以先看前一段，可缩放到全程 */
const VIEW_MIN = 120

// ---------- 时间轴：动画播放、运行图的「现在」线和「当前时段」共用 ----------

/** 当前时刻：自时段起点起的分钟数。动画按它连续播放，其它图按它所在的时段走 */
const nowMin = ref(0)
const totalMin = computed(() => (hasResult.value ? T.value * dtMin.value : 0))
/** 当前时刻所在的时段序号（0 起） */
const animStep = computed(() =>
  dtMin.value > 0 ? Math.max(0, Math.min(T.value - 1, Math.floor(nowMin.value / dtMin.value))) : 0,
)

const animPlaying = ref(false)
/** 倍速：1 秒真实时间走多少秒模拟时间。60× 时 1 秒走 1 分钟，4 小时的窗口 4 分钟播完 */
const speed = ref(60)
const SPEED_OPTIONS = [10, 30, 60, 120, 300]
const TICK_MS = 33
let animTimer: number | null = null
let lastTickAt = 0

/**
 * 用定时器推进时钟，不用 requestAnimationFrame：有的内嵌浏览器在页面可见时也不触发 rAF
 * （实测 ZCode 内置浏览器就是这样，只有截图时才画一帧），那样动画会一动不动。
 * 每秒 30 次对这个动画足够平滑。
 */
function tick() {
  if (!animPlaying.value) return
  const now = performance.now()
  // 两拍之间最多按 1 秒算：页面从后台回来时不要一步跳很远；
  // 定时器被节流到每秒一拍的环境里（有的内嵌浏览器就是这样），速度也还是对的
  const dt = lastTickAt ? Math.min(now - lastTickAt, 1000) : 0
  lastTickAt = now
  const total = totalMin.value
  nowMin.value = total > 0 ? (nowMin.value + (dt / 60000) * speed.value) % total : 0
  animTimer = window.setTimeout(tick, TICK_MS)
}

function playAnim() {
  if (animPlaying.value || totalMin.value <= 0) return
  animPlaying.value = true
  lastTickAt = 0
  tick()
}

function pauseAnim() {
  animPlaying.value = false
  if (animTimer !== null) {
    clearTimeout(animTimer)
    animTimer = null
  }
  updateNowLine(true)
}

/** 播放按钮：先把页面带到动画 Tab，再开始播 */
function startAnim() {
  if (activeTab.value !== 'anim') {
    activeTab.value = 'anim'
    nextTick(playAnim)
    return
  }
  playAnim()
}

function resetAnim() {
  pauseAnim()
  nowMin.value = 0
}

/** 运行图上的「当前时刻」竖线跟着走（只更新这一条 series，不重绘整图） */
let lastNowLineAt = 0
function updateNowLine(force = false) {
  if (activeTab.value !== 'space' || !hasResult.value || !hasLine.value) return
  const chart = charts.get('chart-space')
  const el = document.getElementById('chart-space')
  if (!chart || chart.getDom() !== el) return
  // 播放时每秒变几十次，竖线 100 毫秒更新一次就够了
  const t = Date.now()
  if (!force && t - lastNowLineAt < 100) return
  lastNowLineAt = t

  // 运行图默认只显示前一段，现在线走出可视范围时把时间窗口平移过去（窗口宽度不变）
  const total = totalMin.value
  if (total > 0) {
    const pct = (nowMin.value / total) * 100
    const zooms = (chart.getOption().dataZoom ?? []) as { start?: number; end?: number }[]
    const start = zooms[0]?.start ?? 0
    const end = zooms[0]?.end ?? 100
    if (pct < start || pct > end) {
      const width = Math.max(1, end - start)
      const newStart = Math.max(0, Math.min(100 - width, pct - width * 0.1))
      const next = { start: newStart, end: newStart + width }
      chart.setOption({ dataZoom: [next, next] })
    }
  }
  chart.setOption({ series: [nowLineSeries()] })
}
watch(nowMin, () => updateNowLine())

/** 换了结果（时段数变了）：停下播放，时间拨回起点 */
watch(totalMin, (total) => {
  if (nowMin.value >= total) nowMin.value = 0
})

// ---------- Tab 2：列车在线动画 ----------

const ridFilterRaw = ref('')
const ridFilter = computed(() => ridFilterRaw.value || null)
/** 当前时刻在线的列车和位置 */
const trains = computed(() => (hasLine.value ? trainsAt(timetable.value, nowMin.value, ridFilter.value) : []))
/** 当前时段后端的在线车底合计，和画面上的车数对照 */
const aTotalNow = computed<number | null>(() => ts.value.a_total?.[animStep.value] ?? null)
/** 各交路的起点站和终点站（0 起） */
const turnStations = computed<number[]>(() => [
  ...new Set(timetable.value.routes.flatMap((r) => [r.stationIdx[0], r.stationIdx[r.stationIdx.length - 1]])),
])

const selectedKey = ref<string | null>(null)
const selectedTrip = computed(
  () => timetable.value.trips.find((t) => `${t.rid}-${t.seq}` === selectedKey.value) ?? null,
)
const selectedRows = computed(() => (selectedTrip.value ? tripStops(selectedTrip.value) : []))

const KIND_TEXT: Record<StopRow['kind'], string> = {
  depart: '始发',
  pass: '—',
  dwell: '停站',
  turnback: '折返',
  arrive: '终到',
}

/** 停留时长，按秒显示；只有到点或只有发点的显示「—」 */
function dwellText(row: StopRow): string {
  return row.arrive !== null && row.depart !== null ? `${Math.round((row.depart - row.arrive) * 60)} 秒` : '—'
}

function nowLineSeries(): any {
  const n = Math.max(1, topology.value.stations.length)
  return {
    id: 'nowline',
    name: '当前时刻',
    type: 'line',
    silent: true,
    tooltip: { show: false },
    showSymbol: false,
    data: [
      [nowMin.value, 0],
      [nowMin.value, n - 1],
    ],
    lineStyle: { color: '#dc2626', width: 1.5, type: 'dashed' },
    z: 10,
  }
}

function renderSpaceTime() {
  const chart = hasLine.value ? chartOf('chart-space') : undefined
  if (!chart) return

  const stations = topology.value.stations
  const yLabels = stations.map((s, i) => `${i + 1} ${s}`)
  const totalMin = T.value * dtMin.value
  const tm = timetable.value
  const zoomEnd = Math.min(100, (VIEW_MIN / totalMin) * 100)

  // 每条折线 = 一列车一个往返（去程 → 终点折返 → 回程），连成一条线。
  // 换站的点是到点，画一个小圆点；同一站相邻两点之间是停站平段。
  // 点不能大：30 秒的停站在两小时窗口里只有 3 个像素宽，点大了线会变成一串珠子
  const codeOf = new Map(tm.trips.map((t) => [`${t.rid}-${t.seq}`, t.code]))
  const series: any[] = tm.trips.map((trip) => {
    let prevStation = trip.pts[0]?.[1]
    const data = trip.pts.map(([t, s]) => {
      const isArrival = prevStation !== undefined && s !== prevStation
      prevStation = s
      return { value: [t, s], symbol: isArrival ? 'circle' : 'none', symbolSize: 2 }
    })
    return {
      id: `${trip.rid}-${trip.seq}`,
      name: nameOfRid.value[trip.rid] ?? trip.rid,
      type: 'line',
      data,
      showSymbol: true,
      symbol: 'none',
      lineStyle: { width: 1.3, color: routeColor(trip.rid), opacity: 0.8 },
      itemStyle: { color: routeColor(trip.rid) },
      emphasis: { focus: 'series', lineStyle: { width: 2.2 } },
      z: 2,
    }
  })
  series.push(nowLineSeries())

  const opt: EChartsCoreOption = {
    title: tm.trips.length === 0
      ? { text: '当前结果没有在线车底，无法还原运行图', left: 'center', top: 'middle', textStyle: { fontSize: 14, color: '#909399', fontWeight: 'normal' } }
      : undefined,
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => {
        const v = p.value
        if (!Array.isArray(v) || v.length < 2) return ''
        const idx = Math.round(v[1])
        const code = codeOf.get(p.seriesId)
        return `${p.marker} ${p.seriesName}<br/>${code ? `编号 <b>${code}</b>（还原时生成，不是真实车次）<br/>` : ''}时刻 <b>${minLabel(v[0])}</b><br/>车站 ${yLabels[idx] ?? ''}`
      },
    },
    legend: {
      top: 0,
      data: tm.routes.map((r) => nameOfRid.value[r.id] ?? r.id),
      textStyle: { fontSize: 11 },
    },
    grid: { left: 130, right: 30, top: 36, bottom: 58 },
    xAxis: {
      type: 'value',
      min: 0,
      max: totalMin,
      name: '时刻',
      nameLocation: 'middle',
      nameGap: 28,
      axisLabel: { fontSize: 11, formatter: (v: number) => minLabel(v) },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'category',
      data: yLabels,
      inverse: false,
      axisLabel: { fontSize: 10, interval: 0, margin: 8 },
      axisTick: { show: false },
      splitLine: { show: true, lineStyle: { color: '#f2f3f5' } },
    },
    // 默认只看前 VIEW_MIN 分钟，停站平段才看得清；滑块和滚轮可以缩放到全程
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, filterMode: 'none', start: 0, end: zoomEnd },
      { type: 'slider', xAxisIndex: 0, height: 18, bottom: 8, filterMode: 'none', start: 0, end: zoomEnd },
    ],
    series,
  }
  chart.setOption(opt, true)
  // 当前时刻可能不在默认窗口里，补一次现在线（必要时窗口会平移过去）
  updateNowLine(true)
}

/** 在线车底校核副图（各交路堆叠 + a_total 红线，验收硬标准用） */
function renderLoadChart() {
  const chart = chartOf('chart-load')
  if (!chart) return
  const a = ts.value.a as Record<string, number[]>
  const aTotal = ts.value.a_total as number[]
  if (!aTotal || aTotal.length === 0) return

  const seriesStacked: any[] = routeIds.value.map((rid) => ({
    name: nameOfRid.value[rid] ?? rid,
    type: 'line',
    step: 'middle',
    stack: 'total',
    data: a[rid] ?? new Array(T.value).fill(0),
    lineStyle: { width: 1.5, color: routeColor(rid) },
    itemStyle: { color: routeColor(rid), opacity: 0.8 },
    areaStyle: { color: routeColor(rid), opacity: 0.25 },
    symbol: 'none',
    emphasis: { focus: 'series' },
  }))

  const opt: EChartsCoreOption = {
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        let html = `<b>${params[0]?.axisValue ?? ''}</b>`
        for (const p of params) {
          html += `<br/>${p.marker} ${p.seriesName}: <b>${p.data ?? 0}</b> 列`
        }
        return html
      },
    },
    legend: { top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 55, right: 30, top: 32, bottom: 34 },
    xAxis: { type: 'category', data: stepLabels.value, axisLabel: { fontSize: 10 } },
    yAxis: { type: 'value', name: '在线车底（列）', nameGap: 16, minInterval: 1, axisLabel: { fontSize: 10 } },
    dataZoom: [{ type: 'inside' }, { type: 'slider', height: 16, bottom: 4 }],
    series: [
      ...seriesStacked,
      {
        name: '在线合计 a_total',
        type: 'line',
        data: aTotal,
        lineStyle: { width: 2.5, color: '#dc2626' },
        itemStyle: { color: '#dc2626' },
        symbol: 'circle',
        symbolSize: 5,
        emphasis: { focus: 'series' },
      },
    ],
  }
  chart.setOption(opt, true)
}

// ---------- Tab 3：车底运用（库存） ----------

function renderFleetChart() {
  const chart = chartOf('chart-fleet')
  if (!chart || !inventory.value) return
  const inv = inventory.value
  const stateColors: Record<string, string> = { b: '#60a5fa', P: '#f59e0b', E: '#a3e635' }
  const stateNames: Record<string, string> = { b: '待班', P: '准备中', E: '整备中' }
  const series: any[] = []
  for (const d of depotIds.value) {
    for (const k of ['b', 'P', 'E'] as const) {
      series.push({
        name: `${d} ${stateNames[k]}`,
        type: 'line',
        step: 'end',
        showSymbol: false,
        data: inv[k][d] ?? [],
        lineStyle: { width: 1.6, color: stateColors[k], opacity: d === depotIds.value[0] ? 1 : 0.55 },
        itemStyle: { color: stateColors[k] },
        emphasis: { focus: 'series' },
      })
    }
  }
  chart.setOption(
    {
      tooltip: { trigger: 'axis', valueFormatter: (v: any) => `${v} 列` },
      legend: { top: 0, textStyle: { fontSize: 11 } },
      grid: { left: 55, right: 30, top: 36, bottom: 34 },
      xAxis: { type: 'category', data: stepLabels.value, axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', name: '车底（列）', nameGap: 16, minInterval: 1, axisLabel: { fontSize: 10 } },
      series,
    },
    true,
  )
}

// ---------- Tab 4：客流 vs 运力 ----------

/** 当前播放时段各断面：客流柱 + 运力折线，随上方时刻滑块联动 */
function renderSectionChart() {
  const chart = hasFlow.value ? chartOf('chart-section') : undefined
  if (!chart) return
  const t = Math.max(0, Math.min(animStep.value, T.value - 1))
  const C = capacityC.value
  const flow = sectionIds.value.map((m) => ts.value.q_hat[m]?.[t] ?? null)
  const cap = sectionIds.value.map((m) => {
    const f = ts.value.F[m]?.[t] ?? 0
    return f > 0 ? f * C : null
  })

  chart.setOption(
    {
      title: {
        text: `第 ${t + 1} 步（${timeLabel(t + 1)}）各断面：客流与运力`,
        left: 'center',
        textStyle: { fontSize: 13, fontWeight: 'normal' },
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (ps: any) => {
          const i = ps?.[0]?.dataIndex ?? 0
          const q = flow[i]
          const c = cap[i]
          const rate = q != null && c ? q / c : null
          return `${sectionLabel(i)}<br/>断面客流：<b>${fmt(q, 0)}</b> 人/h<br/>运力：<b>${fmt(c, 0)}</b> 人/h<br/>满载率：<b>${
            rate == null ? '未提供' : `${(rate * 100).toFixed(0)}%`
          }</b>`
        },
      },
      legend: { top: 26, textStyle: { fontSize: 11 } },
      grid: { left: 180, right: 40, top: 66, bottom: 30 },
      xAxis: { type: 'value', name: '人/h' },
      yAxis: {
        type: 'category',
        data: sectionIds.value.map((_, i) => sectionLabel(i)),
        inverse: true,
        axisLabel: { fontSize: 10 },
      },
      series: [
        {
          name: '断面客流',
          type: 'bar',
          // 超过运力的断面标红
          data: flow.map((v, i) => ({
            value: v,
            itemStyle: { color: v != null && cap[i] != null && v > cap[i] ? '#dc2626' : '#3b82f6' },
          })),
        },
        {
          name: '运力（定员 × 发车频率）',
          type: 'line',
          data: cap,
          showSymbol: true,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 2, color: '#f59e0b' },
          itemStyle: { color: '#f59e0b' },
        },
      ],
    },
    true,
  )
}

function renderFlowHeat() {
  const chart = hasFlow.value ? chartOf('chart-flow') : undefined
  if (!chart) return
  const data = heatData((m, t) => ts.value.q_hat[m]?.[t] ?? null)
  const max = Math.max(1, ...data.map((c) => (c[2] === '-' ? 0 : c[2])))
  chart.setOption(
    heatOption('各断面客流随时间演变（人/h）', data, {
      type: 'continuous',
      min: 0,
      max,
      calculable: true,
      text: ['客流高', '低'],
      inRange: { color: ['#eff6ff', '#bfdbfe', '#60a5fa', '#2563eb', '#1e3a8a'] },
    }, (v) => `${fmt(v, 0)} 人/h`),
    true,
  )
}

/** 预测误差分布：(预测 − 真实) ÷ 真实。只在注入了预测误差时出现 */
function renderErrorHeat() {
  const chart = chartOf('chart-error')
  if (!chart || !hasForecastError.value) return
  const data = heatData((m, t) => {
    const q = ts.value.q_true[m]?.[t]
    if (!q) return null
    return ((ts.value.q_hat[m]?.[t] - q) / q) * 100
  })
  const bound = Math.max(1, ...data.map((c) => (c[2] === '-' ? 0 : Math.abs(c[2]))))
  chart.setOption(
    heatOption('预测误差分布：（预测 − 真实）÷ 真实', data, {
      type: 'continuous',
      min: -bound,
      max: bound,
      calculable: true,
      inRange: { color: ['#2563eb', '#dbeafe', '#ffffff', '#fee2e2', '#dc2626'] },
    }, (v) => `${v >= 0 ? '+' : ''}${fmt(v, 1)}%`),
    true,
  )
}

// ---------- Tab 5：满载率热力 ----------

function renderLoadHeat() {
  const chart = hasFlow.value ? chartOf('chart-heat') : undefined
  if (!chart) return
  const C = capacityC.value
  const rho = rhoMax.value
  const data = heatData((m, t) => {
    const f = ts.value.F[m]?.[t] ?? 0
    return f > 0 ? ts.value.q_hat[m]?.[t] / (C * f) : null
  })
  const rhoPct = Math.round(rho * 100)
  chart.setOption(
    heatOption('断面满载率 = 客流 ÷（定员 × 发车频率）', data, {
      type: 'piecewise',
      pieces: [
        { lte: 0.85, label: '85% 以下', color: '#dbeafe' },
        { gt: 0.85, lte: 1, label: '85% 到 100%', color: '#fde68a' },
        rho > 1 ? { gt: 1, lte: rho, label: `100% 到 ${rhoPct}%（最大载客）`, color: '#fb923c' } : { gt: 1, label: '超过定员', color: '#fb923c' },
        { gt: Math.max(1, rho), label: rho > 1 ? `超过 ${rhoPct}%` : '超过 100%', color: '#dc2626' },
      ].filter(Boolean),
    }, (v) => `${(v * 100).toFixed(0)}%`),
    true,
  )
}

// ---------- 渲染调度 ----------

const activeTab = ref('space')

const TAB_RENDERERS: Record<string, () => void> = {
  space: () => {
    renderSpaceTime()
    renderLoadChart()
  },
  fleet: renderFleetChart,
  flow: () => {
    renderSectionChart()
    renderFlowHeat()
    renderErrorHeat()
  },
  heat: renderLoadHeat,
}

/** 渲染当前 Tab 的图。等 DOM 更新后再画（Tab 懒渲染，切过去时容器才出现） */
function renderActiveTab() {
  if (!hasResult.value || !hasLine.value) return
  void nextTick(() => TAB_RENDERERS[activeTab.value]?.())
}

watch([activeTab, hasResult, result, lineCfg], renderActiveTab, { immediate: true })

function onResize() {
  charts.forEach((c) => c.resize())
}
window.addEventListener('resize', onResize)
onUnmounted(() => {
  window.removeEventListener('resize', onResize)
  if (animTimer !== null) clearTimeout(animTimer)
  charts.forEach((c) => c.dispose())
  charts.clear()
})

/** 客流 vs 运力的断面图跟着当前时段走 */
watch(animStep, () => {
  if (activeTab.value === 'flow') renderSectionChart()
})
</script>

<template>
  <div class="visualize-view">
    <el-alert
      v-if="!hasResult"
      type="info"
      :closable="false"
      show-icon
      title="先去求解页跑一次求解，再来看可视化"
    />

    <template v-else>
      <!-- 前端没有打包这个算例的线路配置：线路相关的图不画，也不拿假数据顶替 -->
      <el-alert
        v-if="!hasLine"
        type="warning"
        :closable="false"
        show-icon
        :title="`前端没有打包算例 ${solveStore.caseId} 的线路配置，无法绘制线路相关的图。运行 npm run sync:cases`"
      />

      <!-- 时间轴控制条：动画按它连续播放，运行图的「现在」线和客流图也跟着它走 -->
      <div class="anim-bar">
        <div class="anim-info">
          时刻 <b>{{ minLabel(nowMin) }}</b>（第 {{ animStep + 1 }} / {{ T }} 步）
          <span class="anim-note">起始时刻按 0{{ START_HOUR }}:00 显示；倍速是 1 秒走多少秒</span>
        </div>
        <div class="anim-controls">
          <el-select v-model="speed" size="small" class="speed-select" aria-label="播放倍速">
            <el-option v-for="s in SPEED_OPTIONS" :key="s" :label="`${s}×`" :value="s" />
          </el-select>
          <el-button :icon="VideoPause" circle size="small" @click="pauseAnim" />
          <el-button :icon="VideoPlay" type="primary" circle size="small" @click="startAnim" />
          <el-button :icon="RefreshLeft" circle size="small" @click="resetAnim" />
          <el-slider
            v-model="nowMin"
            :min="0"
            :max="totalMin"
            :step="1"
            :show-tooltip="false"
            class="time-slider"
            @input="pauseAnim"
          />
        </div>
      </div>

      <el-tabs v-model="activeTab" type="border-card">
        <!-- Tab 1：时空图 -->
        <el-tab-pane label="时空图（运行图）" name="space">
          <div class="st-hint">
            横轴时刻、纵轴车站；<b>每条折线 = 一列车一个往返</b>（去程 → 终点折返 → 回程），颜色区分交路，红色虚线是当前时段。
            <b>小圆点是到站，同一站上的平段是停站</b>。默认显示前两小时，拖动下方滑块或用滚轮缩放可以看全程。
          </div>
          <div id="chart-space" class="echart-box st-box" />
          <div class="sub-title">在线车底校核（红色 a_total 与后端 timeseries 精确一致）</div>
          <div id="chart-load" class="echart-box load-box" />
          <div class="tab-note">
            运行图由 <b>timeseries.a(t) 与交路周期</b> 还原：对发车速率积分得到各趟车的始发时刻，每趟车只跑一个往返。
            站间斜率取自算例配置的区间运行时分，停站平段取自配置的停站时间（{{ dwellNote }}），
            各交路的列车按配置的最小行车间隔错开。
            悬停看到的编号是还原时生成的序号，不是真实车次。
          </div>
        </el-tab-pane>

        <!-- Tab 2：列车动画 -->
        <el-tab-pane label="列车在线动画" name="anim">
          <template v-if="hasLine">
            <div class="anim-toolbar">
              <div class="anim-readout">
                <span>在线 <b>{{ trains.length }}</b> 列<template v-if="ridFilter">（已筛选交路）</template></span>
                <span>后端本时段 a_total：<b>{{ aTotalNow ?? '未提供' }}</b> 列</span>
                <span class="anim-legend">
                  <i class="swatch" :style="{ background: '#2f6fd6' }" />上方：开往终点站方向
                  <i class="swatch" :style="{ background: '#e8862d' }" />下方：开往起点站方向
                  <i class="swatch hollow" />空心 = 停站或折返中
                </span>
              </div>
              <el-select v-model="ridFilterRaw" size="small" clearable placeholder="全部交路" class="rid-select">
                <el-option v-for="r in timetable.routes" :key="r.id" :label="nameOfRid[r.id] ?? r.id" :value="r.id" />
              </el-select>
            </div>

            <AnimCanvas
              :trains="trains"
              :topology="topology"
              :turn-stations="turnStations"
              :route-names="nameOfRid"
              :selected-key="selectedKey"
              :time-label="minLabel"
              @select="selectedKey = $event"
            />

            <el-alert
              v-if="timetable.trips.length === 0"
              type="info"
              :closable="false"
              show-icon
              class="warn-alert"
              title="当前结果没有在线车底（timeseries.a），还原不出列车。ε 模式的结果就是这样。"
            />

            <div class="tab-note">
              列车位置由 <b>timeseries.a(t)、交路周期、区间运行时分和停站时间</b> 还原，不是后端返回的逐列车轨迹；
              编号（如 r0·03）是还原时生成的序号，不是真实车次。每趟车只跑一个往返。
              高峰开始时已经在线的车不在结果里，所以<b>开头车数比 a_total 少</b>，大约一个交路周期后才对上。
              悬停看状态，点击列车块可以看它的到发时刻表。
            </div>

            <template v-if="selectedTrip">
              <div class="sub-title">
                {{ selectedTrip.code }} · {{ nameOfRid[selectedTrip.rid] ?? selectedTrip.rid }}　的到发时刻表
                <el-button link size="small" @click="selectedKey = null">收起</el-button>
              </div>
              <el-table :data="selectedRows" size="small" border max-height="320">
                <el-table-column label="车站" min-width="150">
                  <template #default="{ row }">{{ row.station + 1 }} {{ topology.stations[row.station] }}</template>
                </el-table-column>
                <el-table-column label="到点" width="90">
                  <template #default="{ row }">{{ row.arrive === null ? '—' : minLabel(row.arrive) }}</template>
                </el-table-column>
                <el-table-column label="发点" width="90">
                  <template #default="{ row }">{{ row.depart === null ? '—' : minLabel(row.depart) }}</template>
                </el-table-column>
                <el-table-column label="停留" width="90">
                  <template #default="{ row }">{{ dwellText(row) }}</template>
                </el-table-column>
                <el-table-column label="说明" width="80">
                  <template #default="{ row }">{{ KIND_TEXT[row.kind as StopRow['kind']] }}</template>
                </el-table-column>
              </el-table>
            </template>
          </template>
        </el-tab-pane>

        <!-- Tab 3：车底运用 -->
        <el-tab-pane label="车底运用（库存）" name="fleet">
          <div class="st-hint">
            <b>待班</b>是每个时段末的库存；<b>准备中</b>是已唤醒还没到岗的车；<b>整备中</b>是已回段还没回到待班的车。
            <template v-if="inventory?.source === 'backend'">数据来自后端的 inventory 字段。</template>
            <template v-else-if="inventory">后端没有返回 inventory，这里按页面取数表的公式由 timeseries 重建。</template>
          </div>
          <div id="chart-fleet" class="echart-box box" />
        </el-tab-pane>

        <!-- Tab 4：客流 vs 运力 -->
        <el-tab-pane label="客流 vs 运力" name="flow">
          <el-alert
            v-if="!hasFlow"
            type="info"
            :closable="false"
            show-icon
            class="warn-alert"
            title="未提供：这次结果没有断面客流或发车频率字段（ε 模式的结果就是这样）。"
          />
          <template v-else>
            <div class="st-hint">
              上图是<b>当前时段</b>各断面的客流与运力，随上方时段滑块联动；超过运力的断面标红。定员取自算例配置：
              {{ capacityC }} 人/列。
            </div>
            <div id="chart-section" class="echart-box box" />
            <div id="chart-flow" class="echart-box box" />
            <div v-if="hasForecastError" id="chart-error" class="echart-box box" />
          </template>
        </el-tab-pane>

        <!-- Tab 5：满载率热力 -->
        <el-tab-pane label="满载率热力" name="heat">
          <el-alert
            v-if="!hasFlow"
            type="info"
            :closable="false"
            show-icon
            class="warn-alert"
            title="未提供：这次结果没有断面客流或发车频率字段（ε 模式的结果就是这样）。"
          />
          <template v-else>
            <div class="st-hint">
              满载率 = 断面客流 ÷（定员 × 发车频率）。100% 是定员；{{ Math.round(rhoMax * 100) }}% 是最大载客量。
            </div>
            <div id="chart-heat" class="echart-box box" />
          </template>
        </el-tab-pane>
      </el-tabs>
    </template>
  </div>
</template>

<style scoped>
.visualize-view {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.anim-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 14px;
  background: #f8fafc;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
}
.anim-info {
  font-size: 14px;
  color: var(--el-text-color-primary);
}
.anim-note {
  margin-left: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.anim-controls {
  display: flex;
  align-items: center;
  gap: 10px;
}
.speed-select {
  width: 84px;
}
.time-slider {
  width: 280px;
}
.anim-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 8px;
}
.anim-readout {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 16px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.anim-legend {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.swatch {
  display: inline-block;
  width: 14px;
  height: 8px;
  margin: 0 2px 0 8px;
  border-radius: 4px;
}
.swatch.hollow {
  background: #fff;
  border: 1.5px solid #909399;
}
.rid-select {
  width: 260px;
}
.echart-box {
  width: 100%;
  height: 420px;
}
.st-hint {
  font-size: 12px;
  line-height: 1.6;
  margin-bottom: 8px;
  color: var(--el-text-color-secondary);
}
.st-box {
  height: 480px;
}
.box {
  height: 400px;
  margin-bottom: 8px;
}
.sub-title {
  margin: 14px 0 6px;
  font-size: 12px;
  color: var(--el-text-color-regular);
}
.load-box {
  height: 190px;
}
.tab-note {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}
.warn-alert {
  margin-bottom: 10px;
}
</style>
