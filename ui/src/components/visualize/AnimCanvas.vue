<script setup lang="ts">
/**
 * 列车在线动画（线路条）
 *
 * 画一条线路，往返两个方向的列车块分别在线路的上方和下方移动。
 * 位置来自 timetable.ts 还原出的逐列车轨迹：每站停站、到终点折返。后端不返回逐列车的轨迹，
 * 这里的位置和编号都是前端按 timeseries.a 和算例配置还原的，不是真实车次。
 * 配色按方向分（照参考视频的做法）：上方蓝色是开往终点站方向，下方橙色是开往起点站方向。
 * 交路靠编号前缀（r0、r1…）和页面上方的交路筛选区分。
 */
import { ref, watch, onMounted, onUnmounted } from 'vue'
import type { TrainPos } from '@/components/visualize/timetable'

const props = defineProps<{
  /** 当前时刻在线的列车，由父组件用 trainsAt() 算好传入 */
  trains: TrainPos[]
  topology: { M: number; fullKm: number; stations: string[]; cumKm: number[] }
  /** 各交路的起点站和终点站（0 起），画成大圆点 */
  turnStations: number[]
  /** 交路名，悬停提示里用 */
  routeNames: Record<string, string>
  /** 选中的列车 key（`${rid}-${seq}`），没有为 null */
  selectedKey: string | null
  /** 分钟数 → 时刻文字 */
  timeLabel: (min: number) => string
}>()
const emit = defineEmits<{ (e: 'select', key: string | null): void }>()

const DIR_COLOR: Record<1 | -1, string> = { 1: '#2f6fd6', [-1]: '#e8862d' }
const FONT = '11px "PingFang SC", "Microsoft YaHei", sans-serif'
const CHIP_FONT = '600 11px "PingFang SC", "Microsoft YaHei", sans-serif'
const CHIP_H = 17
/** 列车块重叠时向上（向下）错开的行高 */
const LANE_H = 20
const MAX_LANES = 3
/** 站名最多排两层，相邻站名放不下时放第二层 */
const NAME_TIERS = 2
const NAME_GAP = 15
const PAD_X = 26

const wrap = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
const hover = ref<{ key: string; x: number; y: number; train: TrainPos } | null>(null)

type Rect = { key: string; x: number; y: number; w: number; h: number; train: TrainPos }
/** 上一帧画过的列车块，用于鼠标命中判断 */
let hitRects: Rect[] = []

const keyOf = (t: TrainPos) => `${t.trip.rid}-${t.trip.seq}`

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

function stationName(i: number | null): string {
  if (i === null) return ''
  return props.topology.stations[i] ?? `S${i + 1}`
}

function stateText(t: TrainPos): string {
  if (t.state === 'run') return `运行中 → 下一站 ${stationName(t.next)}`
  if (t.state === 'turnback') return `折返：${stationName(t.station)}`
  return `停站：${stationName(t.station)}`
}

function drawChip(ctx: CanvasRenderingContext2D, r: Rect) {
  const t = r.train
  const color = DIR_COLOR[t.dir]
  // 停站和折返中的车画成空心的
  const hollow = t.state !== 'run'
  const isHover = hover.value?.key === r.key
  const isSelected = props.selectedKey === r.key
  const cy = r.y + r.h / 2

  roundRect(ctx, r.x, r.y, r.w, r.h, r.h / 2)
  ctx.fillStyle = hollow ? '#fff' : color
  ctx.fill()
  ctx.lineWidth = isSelected ? 2 : isHover ? 1.8 : hollow ? 1.5 : 1
  ctx.strokeStyle = isHover || isSelected ? '#111827' : hollow ? color : 'rgba(255,255,255,0.9)'
  ctx.stroke()

  ctx.font = CHIP_FONT
  ctx.fillStyle = hollow ? color : '#fff'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  const tw = ctx.measureText(t.trip.code).width
  // 方向小箭头：向右开画在编号后面，向左开画在编号前面
  if (t.dir === 1) {
    ctx.fillText(t.trip.code, r.x + 7, cy + 0.5)
    const ax = r.x + 7 + tw + 4
    ctx.beginPath()
    ctx.moveTo(ax, cy - 3)
    ctx.lineTo(ax + 5, cy)
    ctx.lineTo(ax, cy + 3)
    ctx.closePath()
    ctx.fill()
  } else {
    const ax = r.x + 7
    ctx.beginPath()
    ctx.moveTo(ax + 5, cy - 3)
    ctx.lineTo(ax, cy)
    ctx.lineTo(ax + 5, cy + 3)
    ctx.closePath()
    ctx.fill()
    ctx.fillText(t.trip.code, r.x + 16, cy + 0.5)
  }
}

function draw() {
  const c = canvas.value
  if (!c) return
  const ctx = c.getContext('2d')
  const topo = props.topology
  if (!ctx || !topo) return

  const dpr = window.devicePixelRatio || 1
  const W = c.clientWidth
  const H = c.clientHeight
  if (W === 0 || H === 0) return
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
    c.width = Math.round(W * dpr)
    c.height = Math.round(H * dpr)
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, W, H)

  const fullKm = topo.fullKm > 0 ? topo.fullKm : 1
  const x0 = PAD_X
  const x1 = W - PAD_X
  const xOf = (km: number) => x0 + (km / fullKm) * (x1 - x0)
  const lineY = Math.round(H / 2)
  const cum = topo.cumKm
  const stations = topo.stations

  // 线路
  ctx.lineCap = 'round'
  ctx.strokeStyle = '#9aa3b2'
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.moveTo(x0 - 10, lineY)
  ctx.lineTo(x1 + 10, lineY)
  ctx.stroke()

  // 车站和站名：站名上下交替，放不下时上第二层
  const tierEnd: number[][] = [
    [-Infinity, -Infinity],
    [-Infinity, -Infinity],
  ]
  for (let i = 0; i < stations.length; i++) {
    const x = xOf(cum[i] ?? 0)
    const isTurn = props.turnStations.includes(i)
    ctx.beginPath()
    ctx.arc(x, lineY, isTurn ? 4.5 : 3, 0, Math.PI * 2)
    ctx.fillStyle = '#fff'
    ctx.fill()
    ctx.lineWidth = isTurn ? 1.8 : 1.2
    ctx.strokeStyle = isTurn ? '#4b5563' : '#9aa3b2'
    ctx.stroke()

    const name = stations[i] ?? `S${i + 1}`
    ctx.font = isTurn ? `600 ${FONT}` : FONT
    const half = ctx.measureText(name).width / 2 + 2
    const side = i % 2 === 0 ? 0 : 1 // 0 上方，1 下方
    let tier = 0
    while (tier < NAME_TIERS && x - half < tierEnd[side][tier] + 2) tier++
    if (tier >= NAME_TIERS) tier = 0 // 两层都放不下，就挤在第一层
    tierEnd[side][tier] = x + half
    const dist = 9 + LANE_H * MAX_LANES + 8 + tier * NAME_GAP
    ctx.fillStyle = isTurn ? '#303133' : '#606266'
    ctx.textAlign = 'center'
    ctx.textBaseline = side === 0 ? 'bottom' : 'top'
    ctx.fillText(name, x, side === 0 ? lineY - dist : lineY + dist)
  }

  // 列车块：上方 = 向终点站开，下方 = 向起点站开；同一侧里重叠的错到下一行
  const rects: Rect[] = []
  const bySide: TrainPos[][] = [[], []]
  for (const t of props.trains) bySide[t.dir === 1 ? 0 : 1].push(t)
  ctx.font = CHIP_FONT
  for (let side = 0; side < 2; side++) {
    const list = bySide[side].sort((a, b) => a.km - b.km)
    const laneEnd: number[] = new Array(MAX_LANES).fill(-Infinity)
    for (const t of list) {
      const w = ctx.measureText(t.trip.code).width + 22
      const cx = xOf(t.km)
      let lane = 0
      while (lane < MAX_LANES && cx - w / 2 < laneEnd[lane] + 3) lane++
      if (lane >= MAX_LANES) lane = MAX_LANES - 1
      laneEnd[lane] = cx + w / 2
      const h = CHIP_H
      const cy = side === 0 ? lineY - 9 - h / 2 - lane * LANE_H : lineY + 9 + h / 2 + lane * LANE_H
      rects.push({ key: keyOf(t), x: cx - w / 2, y: cy - h / 2, w, h, train: t })
    }
  }
  hitRects = rects

  // 鼠标下面的和选中的最后画，压在最上层
  const rank = (r: Rect) => (props.selectedKey === r.key ? 2 : hover.value?.key === r.key ? 1 : 0)
  for (const r of [...rects].sort((a, b) => rank(a) - rank(b))) drawChip(ctx, r)

  // 播放时悬停的车可能已经开走了，清掉悬停
  if (hover.value && !rects.some((r) => r.key === hover.value?.key)) hover.value = null
}

let raf = 0
let fallback = 0

/**
 * 安排一次重画。有的内嵌浏览器在页面可见时也不触发 requestAnimationFrame，
 * 所以留一个定时器兜底：谁先到谁画。
 */
function scheduleDraw() {
  if (raf || fallback) return
  raf = requestAnimationFrame(() => {
    if (fallback) {
      clearTimeout(fallback)
      fallback = 0
    }
    raf = 0
    draw()
  })
  fallback = window.setTimeout(() => {
    if (raf) {
      cancelAnimationFrame(raf)
      raf = 0
    }
    fallback = 0
    draw()
  }, 50)
}

function onMove(e: MouseEvent) {
  const c = canvas.value
  if (!c) return
  const box = c.getBoundingClientRect()
  const x = e.clientX - box.left
  const y = e.clientY - box.top
  const hit = [...hitRects]
    .reverse()
    .find((r) => x >= r.x - 2 && x <= r.x + r.w + 2 && y >= r.y - 2 && y <= r.y + r.h + 2)
  if (hit) {
    // 提示框别超出画布两边
    const tipX = Math.max(90, Math.min(hit.x + hit.w / 2, c.clientWidth - 90))
    hover.value = { key: hit.key, x: tipX, y: hit.y, train: hit.train }
  } else {
    hover.value = null
  }
  c.style.cursor = hit ? 'pointer' : 'default'
}

function onLeave() {
  hover.value = null
  if (canvas.value) canvas.value.style.cursor = 'default'
}

function onClick() {
  emit('select', hover.value?.key ?? null)
}

watch(() => [props.trains, props.selectedKey, props.turnStations, props.topology], scheduleDraw)
watch(hover, scheduleDraw)

let observer: ResizeObserver | null = null
onMounted(() => {
  observer = new ResizeObserver(scheduleDraw)
  if (wrap.value) observer.observe(wrap.value)
  scheduleDraw()
})
onUnmounted(() => {
  observer?.disconnect()
  if (raf) cancelAnimationFrame(raf)
  if (fallback) clearTimeout(fallback)
})
</script>

<template>
  <div ref="wrap" class="anim-wrap">
    <canvas ref="canvas" class="anim-canvas" @mousemove="onMove" @mouseleave="onLeave" @click="onClick" />
    <div v-if="hover" class="anim-tip" :style="{ left: `${hover.x}px`, top: `${hover.y - 8}px` }">
      <b>{{ hover.train.trip.code }}</b>
      <template v-if="routeNames[hover.train.trip.rid]"> · {{ routeNames[hover.train.trip.rid] }}</template>
      <br />
      始发 {{ timeLabel(hover.train.trip.dep) }}　{{ stateText(hover.train) }}
    </div>
  </div>
</template>

<style scoped>
.anim-wrap {
  position: relative;
  width: 100%;
}
.anim-canvas {
  display: block;
  width: 100%;
  height: 230px;
  background: #fbfcfe;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
}
.anim-tip {
  position: absolute;
  transform: translate(-50%, -100%);
  pointer-events: none;
  z-index: 2;
  padding: 6px 9px;
  background: rgba(17, 24, 39, 0.92);
  color: #fff;
  font-size: 12px;
  line-height: 1.5;
  border-radius: 4px;
  white-space: nowrap;
}
</style>
