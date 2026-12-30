/**
 * 运行图（时空图）逐列车时刻表还原
 *
 * 数据 = /api/result/{id} 返回的 timeseries.a（各交路逐步在线车底数）
 *      + 算例配置（交路周期 routings[].cycle_time_min、区间运行时分 line.run_time_min、停站时间 line.dwell_time_s）。
 * 前端据此算出每趟车的始发时刻和到发时刻，算法对照 v5 包里的只读文件
 * `给C_接口包_v5_20261110gai00/03_可视化算法/viz_rail.py`：
 *   reconstruct()      —— 由聚合 a(t)/T_r 积分还原每趟车始发时刻
 *   route_profile()    —— 单程时间 = 区间运行时分 + 停站时间
 *   train_positions()  —— 每趟车只跑一个往返 [t_d, t_d + T_r]，跑完交给下一趟
 * 与参考算法只在画法上不同：每站分成到点和发点两个时刻（中间是停站平段），终点折返也画成平线。
 *
 * 时间关系（和算例配置一致）：交路周期 = 2 × 单程（运行时分 + 停站）+ 2 × 折返停时。
 *
 * ★ 铁律：不能让每趟车无限循环（ph % T），否则在途车数虚高（memory.md §9 踩坑记录）。
 * ★ 本模块只做"把 a(t) 变成列车轨迹"，不造任何客流/成本数据。
 * ★ 这是近似还原：后端不返回逐列车轨迹，开段初期的在线数与 a(t) 有过渡差，稳态后一致。
 */

/** 交路（来自 config.routings） */
export interface RoutingSpec {
  id: string
  /** 起点站，1 起 */
  origin: number
  /** 终点站，1 起，必须 > origin */
  terminus: number
  /** 往返周期 T_r，min */
  cycleMin: number
  /** 中文名（config.routings.name，仅用于图例标签） */
  name?: string
}

/** 视图侧已算好的线路拓扑 */
export interface TopoLike {
  M: number
  fullKm: number
  stations: string[]
  cumKm: number[]
}

export interface TimetableRoute extends RoutingSpec {
  /** 单程时间：区间运行时分 + 中途停站，到终点站为止（min） */
  oneWayMin: number
  /** 终点站的停留时间（min），含终点站停站和折返。周期 = 2·单程 + 2·停留 */
  turnbackMin: number
  /** 覆盖站序号（0 起），从起点站到终点站，连续 */
  stationIdx: number[]
  /** 各覆盖站的累计里程（km，自线路起点起），与 stationIdx 一一对应 */
  km: number[]
  /** 各覆盖站的到点时刻（相对始发，min），起点站为 0 */
  arriveMin: number[]
  /** 各覆盖站的发点时刻（相对始发，min）；终点站没有发点，这里记的是它的到点时刻 */
  departMin: number[]
}

export interface Trip {
  rid: string
  /** 该交路的第几趟（1 起） */
  seq: number
  /** 还原时生成的编号（如 r0·03），不是真实车次 */
  code: string
  /** 始发时刻（min，自时段起点起） */
  dep: number
  /** 在线区间的结束时刻 = dep + 交路周期 */
  end: number
  /** 回到起点站的时刻 */
  homeMin: number
  /**
   * 轨迹折线点 [时刻（min，自时段起点起）, 站序号（0 起）]，
   * 去程、终点折返、回程连成一条线；同一站相邻的两个点之间是停站（或终点折返）平段
   */
  pts: [number, number][]
}

export interface Timetable {
  routes: TimetableRoute[]
  trips: Trip[]
}

/** 配置里没有逐区间运行时分时的假定折返停时（min） */
const DEFAULT_TURNBACK_MIN = 5
/** 积分步长，与包内 viz_rail.reconstruct(fine=0.25) 一致 */
const FINE_MIN = 0.25
/** 单交路最多还原趟数（防异常数据把图拖垮） */
const MAX_TRIPS_PER_ROUTE = 400

/** 由 a(t) 累计积分还原始发时刻：λ(τ) = a(τ)/T_r（列/min） */
function reconstructDeps(
  aSeries: number[],
  cycleMin: number,
  horizonMin: number,
  dtMin: number,
): number[] {
  if (cycleMin <= 0 || aSeries.length === 0) return []
  const T = aSeries.length
  const lamAt = (x: number) => {
    const i = Math.min(Math.max(Math.floor(x / dtMin), 0), T - 1)
    return (aSeries[i] ?? 0) / cycleMin
  }
  const deps: number[] = []
  const n = Math.floor(horizonMin / FINE_MIN)
  let acc = 0
  let prev = lamAt(0)
  let k = 1
  for (let i = 1; i <= n; i++) {
    const cur = lamAt(i * FINE_MIN)
    const accPrev = acc
    acc += 0.5 * (prev + cur) * FINE_MIN
    prev = cur
    while (acc >= k && deps.length < MAX_TRIPS_PER_ROUTE) {
      // 在 [i-1, i] 这一小段内线性插值出第 k 趟的发车时刻
      const frac = acc > accPrev ? (k - accPrev) / (acc - accPrev) : 0
      deps.push((i - 1) * FINE_MIN + Math.min(1, Math.max(0, frac)) * FINE_MIN)
      k++
    }
    if (deps.length >= MAX_TRIPS_PER_ROUTE) break
  }
  return deps
}

/**
 * 还原时刻表。a 为 timeseries.a（{rid: [T]}），dtMin 为决策周期 Δ。
 * sectionRunMin 是逐区间运行时分（下标 = 左侧站序号），sectionDwellMin 是各站停站时间（下标 = 站序号），单位都是 min。
 */
export function buildTimetable(opts: {
  routes: RoutingSpec[]
  a: Record<string, number[]>
  T: number
  dtMin: number
  topo: TopoLike
  sectionRunMin?: number[]
  sectionDwellMin?: number[]
}): Timetable {
  const { routes, a, T, dtMin, topo, sectionRunMin, sectionDwellMin } = opts
  const horizonMin = T * dtMin
  const out: Timetable = { routes: [], trips: [] }
  const seqOf: Record<string, number> = {}

  for (const r of routes) {
    const aSeries = a[r.id]
    if (!Array.isArray(aSeries)) continue
    if (r.cycleMin <= 0) continue
    const oi = Math.max(0, r.origin - 1)
    const ti = Math.min(topo.cumKm.length - 1, Math.max(oi + 1, r.terminus - 1))

    const stationIdx: number[] = []
    for (let s = oi; s <= ti; s++) stationIdx.push(s)
    const n = stationIdx.length

    // 中途各站的停站时间；起点站发出即走，终点站的停站并入折返停留
    const dwell = stationIdx.map((s, k) => {
      const v = k >= 1 && k < n - 1 ? sectionDwellMin?.[s] : undefined
      return typeof v === 'number' && v >= 0 ? v : 0
    })

    // 逐区间运行时分：配置齐全就用配置，否则把「周期的一半 − 假定折返 − 停站」按里程摊开
    const runUsable =
      !!sectionRunMin &&
      sectionRunMin.length >= ti &&
      sectionRunMin.slice(oi, ti).every((v) => typeof v === 'number' && v > 0)
    let secRun: number[]
    if (runUsable) {
      const run = sectionRunMin as number[]
      secRun = stationIdx.slice(0, -1).map((s) => run[s])
    } else {
      const km = stationIdx.map((s) => topo.cumKm[s] ?? 0)
      const lenKm = km[n - 1] - km[0]
      const budget = Math.max(0.01, r.cycleMin / 2 - DEFAULT_TURNBACK_MIN - dwell.reduce((x, y) => x + y, 0))
      secRun = km.slice(0, -1).map((k, i) => (lenKm > 0 ? ((km[i + 1] - k) / lenKm) * budget : budget / (n - 1)))
    }

    // 到点 = 上一站发点 + 区间运行时分；发点 = 到点 + 停站
    const arriveMin = [0]
    const departMin = [0]
    for (let k = 1; k < n; k++) {
      arriveMin.push(departMin[k - 1] + secRun[k - 1])
      departMin.push(arriveMin[k] + (k < n - 1 ? dwell[k] : 0))
    }
    const oneWayMin = arriveMin[n - 1]
    const turnbackMin = Math.max(0, (r.cycleMin - 2 * oneWayMin) / 2)

    // 相对始发的折线：去程每个站是「到点、发点」两个点，回程是去程的时刻镜像，终点折返是一条平线
    const relPts: [number, number][] = [[0, stationIdx[0]]]
    for (let k = 1; k < n; k++) {
      relPts.push([arriveMin[k], stationIdx[k]])
      if (departMin[k] > arriveMin[k]) relPts.push([departMin[k], stationIdx[k]])
    }
    const backOffset = oneWayMin + turnbackMin
    for (let k = relPts.length - 1; k >= 0; k--) {
      const [t, s] = relPts[k]
      const bt = backOffset + oneWayMin - t
      if (bt > relPts[relPts.length - 1][0]) relPts.push([bt, s])
    }
    const homeRel = backOffset + oneWayMin

    out.routes.push({
      ...r,
      oneWayMin,
      turnbackMin,
      stationIdx,
      km: stationIdx.map((s) => topo.cumKm[s] ?? 0),
      arriveMin,
      departMin,
    })

    for (const dep of reconstructDeps(aSeries, r.cycleMin, horizonMin, dtMin)) {
      const seq = (seqOf[r.id] = (seqOf[r.id] ?? 0) + 1)
      out.trips.push({
        rid: r.id,
        seq,
        code: `${r.id}·${String(seq).padStart(2, '0')}`,
        dep,
        end: dep + r.cycleMin,
        homeMin: dep + homeRel,
        pts: relPts.map(([t, s]) => [dep + t, s]),
      })
    }
  }
  return out
}

export type TripState = 'run' | 'dwell' | 'turnback'

/** 某一时刻一辆在线列车的位置 */
export interface TrainPos {
  trip: Trip
  route: TimetableRoute
  /** 里程位置（km，自线路起点起） */
  km: number
  /** +1 沿线路向终点站，-1 向起点站；停站时取进站的方向 */
  dir: 1 | -1
  state: TripState
  /** 正在停站或折返的站序号（0 起）；运行中为 null */
  station: number | null
  /** 下一站的站序号（0 起）；折返中或已回到起点站时为 null */
  next: number | null
}

/**
 * nowMin 这一时刻在线的列车（dep ≤ nowMin < end）及其位置。rid 不为空时只取该交路。
 * 一趟车回到起点站之后、周期结束之前的那段停留也算在线，车停在起点站上。
 */
export function trainsAt(tm: Timetable, nowMin: number, rid: string | null = null): TrainPos[] {
  const routeOf = new Map(tm.routes.map((r) => [r.id, r]))
  const out: TrainPos[] = []
  for (const trip of tm.trips) {
    if (rid && trip.rid !== rid) continue
    if (nowMin < trip.dep || nowMin >= trip.end) continue
    const route = routeOf.get(trip.rid)
    if (!route) continue
    // stationIdx 是连续的站序号，所以可以用首站做下标换算
    const kmOf = (s: number) => route.km[s - route.stationIdx[0]] ?? 0
    const pts = trip.pts
    const last = pts[pts.length - 1]
    if (!last) continue

    if (nowMin >= last[0]) {
      out.push({ trip, route, km: kmOf(last[1]), dir: -1, state: 'turnback', station: last[1], next: null })
      continue
    }

    // 找到包含 nowMin 的折线段 [pts[i-1], pts[i])
    let i = 1
    while (i < pts.length && pts[i][0] <= nowMin) i++
    const [t0, s0] = pts[i - 1]
    const [t1, s1] = pts[i]
    if (s0 === s1) {
      // 平段：停站，或终点折返
      const prev = pts[i - 2]?.[1]
      const dir: 1 | -1 = prev === undefined || s0 >= prev ? 1 : -1
      const terminus = route.stationIdx[route.stationIdx.length - 1]
      out.push({
        trip,
        route,
        km: kmOf(s0),
        dir,
        state: s0 === terminus ? 'turnback' : 'dwell',
        station: s0,
        next: null,
      })
      continue
    }

    // 运行中：在两站之间按时间线性插值
    const f = t1 > t0 ? (nowMin - t0) / (t1 - t0) : 1
    const k0 = kmOf(s0)
    const k1 = kmOf(s1)
    out.push({ trip, route, km: k0 + (k1 - k0) * f, dir: s1 > s0 ? 1 : -1, state: 'run', station: null, next: s1 })
  }
  return out
}

export interface StopRow {
  /** 站序号（0 起） */
  station: number
  /** 到点（min，自时段起点起）；始发站没有 */
  arrive: number | null
  /** 发点（min，自时段起点起）；终到站没有 */
  depart: number | null
  /** depart：始发；pass：到发同一时刻；dwell：停站；turnback：终点折返；arrive：终到 */
  kind: 'depart' | 'pass' | 'dwell' | 'turnback' | 'arrive'
}

/** 一趟车的逐站到发时刻，按时间顺序（先去程后回程，所以同一站会出现两次） */
export function tripStops(trip: Trip): StopRow[] {
  let terminus = -1
  for (const [, s] of trip.pts) if (s > terminus) terminus = s
  const rows: StopRow[] = []
  let i = 0
  while (i < trip.pts.length) {
    const s = trip.pts[i][1]
    let j = i
    while (j + 1 < trip.pts.length && trip.pts[j + 1][1] === s) j++
    const first = trip.pts[i][0]
    const last = trip.pts[j][0]
    const firstGroup = i === 0
    const lastGroup = j === trip.pts.length - 1
    let kind: StopRow['kind']
    if (firstGroup) kind = 'depart'
    else if (lastGroup) kind = 'arrive'
    else if (last > first) kind = s === terminus ? 'turnback' : 'dwell'
    else kind = 'pass'
    rows.push({ station: s, arrive: firstGroup ? null : first, depart: lastGroup ? null : last, kind })
    i = j + 1
  }
  return rows
}
