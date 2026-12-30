import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/api'
import { toErrorBody } from '@/api/client'
import type { ApiErrorBody, ReferenceSettlement, SolveRequest, SolveResult, TaskLog, TaskSnapshot } from '@/api/types'

/**
 * 求解任务 store + 轮询器
 *
 * 关键设计：
 *  1. 状态机 idle → running → done/failed，转换收敛在 submit / applySnapshot / loadResult / reset。
 *  2. 任务和结果分两步取（真实后端的约定）：轮询 /api/task/{id} 只拿状态、进度、日志；
 *     看到 done 之后再取 /api/result/{id}。任务失败时没有结果，只有 error{code,message}。
 *  3. 轮询器内置于 store：setTimeout 递归（不用 setInterval，响应慢也不会重叠），
 *     约 1s 一跳，done/failed 即止；防重入靠 polling 开关。
 *     轮询跟着任务走：submit 成功、或启动时接回正在跑的任务，就自动开始；
 *     离开求解页也不停，这样结果页、可视化页才能等到任务完成。
 *  4. 进度是 0~100（后端按百分数给）；日志是 {t,msg} 对象数组。
 *  5. 任务号存在浏览器里：正式算例一次求解要一两分钟，误刷新页面后能接回正在跑的任务，
 *     或把已完成的结果从后端重新取回来（后端重启后任务会丢，那就回到 idle）。
 */

/** 任务状态机：idle → running → done / failed */
export type SolveStatus = 'idle' | 'running' | 'done' | 'failed'

const POLL_INTERVAL_MS = 1000
const MAX_POLL_FAILURES = 3
const STORAGE_KEY = 'rail:lastTask'
/** 最近提交过求解的算例 id：任务失败后 lastTask 会被清掉，这个单独留着，回页时还选中它 */
const LAST_CASE_KEY = 'rail:lastCase'

interface SavedTask {
  taskId: string
  request: SolveRequest | null
  status: 'running' | 'done'
}

export const useSolveStore = defineStore('solve', () => {
  // ---------- 状态机 ----------
  const status = ref<SolveStatus>('idle')
  const taskId = ref('')

  // ---------- 进度快照（/api/task/{id}） ----------
  /** 0~100 */
  const progress = ref(0)
  const stage = ref('')
  const logs = ref<TaskLog[]>([])

  // ---------- 结果与错误 ----------
  /** done 时落 store 的完整结果，供结果页、可视化页直接用 */
  const result = ref<SolveResult | null>(null)
  /** failed 时的后端错误，或网络层错误 */
  const error = ref<ApiErrorBody | null>(null)
  /** 最近一次提交的请求参数（溯源、重跑、给 ε 上限带默认值） */
  const request = ref<SolveRequest | null>(null)

  const isRunning = computed(() => status.value === 'running')
  const hasResult = computed(() => status.value === 'done' && result.value !== null)
  /** 当前结果对应的算例：优先结果自带的 case_id */
  const caseId = computed(() => result.value?.case_id || request.value?.case || '')
  const peak = computed(() => result.value?.peak || request.value?.peak || '')
  /** 日志文本行（后端日志是 {t,msg} 对象） */
  const logLines = computed(() => logs.value.map((l) => `[${Number(l.t).toFixed(1)}s] ${l.msg}`))

  /**
   * 最近一次普通求解（非 ε）的参考结算，供求解页给 ε 上限带默认值。
   * 单独存一份，是因为做完 ε 求解后 result 就换成 ε 的结果了。
   */
  const lastPlain = ref<{ caseId: string; peak: string; settlement: ReferenceSettlement } | null>(null)

  // ---------- 浏览器持久化 ----------
  // 非响应式实现细节，不暴露给视图。存储不可用（隐私模式等）时静默跳过，不影响求解
  function persist() {
    try {
      if (status.value === 'running' || status.value === 'done') {
        const saved: SavedTask = {
          taskId: taskId.value,
          request: request.value,
          status: status.value,
        }
        localStorage.setItem(STORAGE_KEY, JSON.stringify(saved))
      } else {
        localStorage.removeItem(STORAGE_KEY)
      }
    } catch {
      /* 存不了就算了 */
    }
  }

  /** 记住最近一次普通求解的参考结算（给 ε 上限带默认值用） */
  function rememberPlain(r: SolveResult) {
    if (r.mode === 'eps' || r.eps_check || !r.reference_settlement) return
    lastPlain.value = { caseId: r.case_id, peak: r.peak, settlement: r.reference_settlement }
  }

  /** 启动时接回上次的任务：正在跑的接着轮询；已完成的直接把结果取回来 */
  async function restore() {
    let saved: SavedTask | null = null
    try {
      const raw = localStorage.getItem(STORAGE_KEY)
      saved = raw ? (JSON.parse(raw) as SavedTask) : null
    } catch {
      saved = null
    }
    if (!saved?.taskId) return
    taskId.value = saved.taskId
    request.value = saved.request ?? null
    if (saved.status === 'running') {
      status.value = 'running'
      stage.value = '接回上次的任务'
      startPolling()
      return
    }
    try {
      const res = await api.result(saved.taskId)
      result.value = res.data
      rememberPlain(res.data)
      progress.value = 100
      stage.value = '完成'
      status.value = 'done'
    } catch {
      // 后端重启后任务没了：回到 idle，不弹错误
      taskId.value = ''
      request.value = null
      persist()
    }
  }

  /**
   * 提交 /api/solve 建任务，成功后自动开始轮询。成功 → running + taskId；网络层失败或被后端拒绝 → failed。
   * running 中拒绝重复提交（按钮禁用之外的第二道保险）。
   * 返回是否成功进入 running。
   */
  async function submit(params: SolveRequest): Promise<boolean> {
    if (status.value === 'running') return false
    resetResult()
    request.value = { ...params }
    try {
      localStorage.setItem(LAST_CASE_KEY, params.case)
    } catch {
      /* 存不了就算了 */
    }
    stage.value = '排队中'
    try {
      const res = await api.solve(params)
      const tid = res.data?.task_id
      if (!tid) throw new Error('后端没有返回 task_id')
      taskId.value = tid
      status.value = 'running'
      persist()
      startPolling()
      return true
    } catch (e: unknown) {
      status.value = 'failed'
      taskId.value = ''
      error.value = toErrorBody(e)
      persist()
      return false
    }
  }

  /**
   * 应用一次 /api/task/{id} 快照。非本任务 / 非 running 期的快照直接丢弃（防轮询串包）。
   * 这里只处理排队、运行、失败三种；done 要再取一次结果，见 loadResult。
   */
  function applySnapshot(d: TaskSnapshot) {
    if (!d || status.value !== 'running') return
    if (d.task_id && d.task_id !== taskId.value) return
    progress.value = Math.max(0, Math.min(100, Number(d.progress) || 0))
    stage.value = d.stage ?? stage.value
    if (Array.isArray(d.logs)) logs.value = d.logs
    if (d.status === 'failed') {
      status.value = 'failed'
      error.value = d.error ?? { code: 'E_UNKNOWN', message: '求解失败，后端没有给出原因' }
      persist()
      stopPolling()
    }
  }

  /** 任务 done 后取完整结果；取不到（E4005、网络抖动）按失败处理 */
  async function loadResult() {
    try {
      const res = await api.result(taskId.value)
      result.value = res.data
      rememberPlain(res.data)
      progress.value = 100
      stage.value = '完成'
      status.value = 'done'
    } catch (e: unknown) {
      status.value = 'failed'
      error.value = toErrorBody(e)
    } finally {
      persist()
      stopPolling()
    }
  }

  // ---------- 轮询器 ----------
  // 非响应式实现细节：定时器句柄 / 轮询开关 / 连续失败计数，不暴露给视图
  let timer: ReturnType<typeof setTimeout> | null = null
  let polling = false
  let failCount = 0

  /**
   * 开始轮询 /api/task/{id}。防重入：已在轮询 / 非 running / 无 taskId 直接返回。
   * 终止条件：done / failed / 连续失败超限 / stopPolling()。
   */
  function startPolling(intervalMs = POLL_INTERVAL_MS) {
    if (polling || status.value !== 'running' || !taskId.value) return
    polling = true
    failCount = 0
    const tick = async () => {
      if (!polling) return
      try {
        const res = await api.task(taskId.value)
        failCount = 0
        if (res.data?.status === 'done') {
          // done 的状态转换在 loadResult 里发生
          await loadResult()
        } else {
          applySnapshot(res.data)
        }
      } catch (e: unknown) {
        // 偶发抖动不杀任务；连续超限才判 failed（如后端重启把任务丢了）
        if (++failCount >= MAX_POLL_FAILURES) {
          status.value = 'failed'
          error.value = toErrorBody(e)
          persist()
        }
      }
      if (polling && status.value === 'running') {
        timer = setTimeout(tick, intervalMs)
      } else {
        stopPolling()
      }
    }
    void tick() // 立即第一跳，不等 1s
  }

  /** 停止轮询（组件卸载 / reset / 任务终止时调用；幂等） */
  function stopPolling() {
    polling = false
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  function resetResult() {
    result.value = null
    error.value = null
    logs.value = []
    progress.value = 0
    stage.value = ''
  }

  /** 回到 idle 并清空任务（开始新一次求解 / 用户主动重置时用）；先停轮询防泄漏 */
  function reset() {
    stopPolling()
    status.value = 'idle'
    taskId.value = ''
    request.value = null
    resetResult()
    persist()
  }

  /** 上次提交过求解的算例 id（任务失败后也还在）；没有返回空串。页面进来时用它作默认选中项 */
  function lastCaseId(): string {
    if (request.value?.case) return request.value.case
    try {
      return localStorage.getItem(LAST_CASE_KEY) ?? ''
    } catch {
      return ''
    }
  }

  void restore()

  return {
    status,
    taskId,
    progress,
    stage,
    logs,
    logLines,
    result,
    error,
    request,
    lastPlain,
    isRunning,
    hasResult,
    caseId,
    peak,
    submit,
    applySnapshot,
    startPolling,
    stopPolling,
    reset,
    lastCaseId,
  }
})
