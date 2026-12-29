<script setup lang="ts">
/**
 * 结果总览页
 *
 * 数据来源：useSolveStore 里保存的完整结果（/api/result/{id} 的返回）。本页不再请求后端。
 *
 * ★ 取数口径（以 v5 包 11_页面取数表.md 和真实响应为准）：
 *  - 五项 KPI 的权威来源是 reference_settlement；summary.objective 与它同口径。
 *    summary.engine_objective、cost_terms.*_raw 是引擎口径，只放在「引擎诊断」里。
 *  - 不读 summary.cost_wait / cost_crowd：前者是 wait_raw×60（人·min），后者没拆成两项。
 *  - 状态按 classifyResult 判定；字段缺失显示「未提供」，不补零。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { Check, Close } from '@element-plus/icons-vue'
import { useSolveStore } from '@/stores/solve'
import type { SolverInfo, Summary, WeightKey } from '@/api/types'
import { fmt, fmtInt, fmtRatioPct, fmtSeconds } from '@/domain/format'
import { classifyResult } from '@/domain/resultStatus'
import { EPS_COSTS, MINIMIZE_OPTIONS, WEIGHT_LABELS } from '@/domain/solveOptions'

const router = useRouter()
const solveStore = useSolveStore()
const { status, result, error, request } = storeToRefs(solveStore)

const hasResult = computed(() => status.value === 'done' && result.value !== null)
const r = computed(() => result.value)
/** 参考结算：KPI 的权威来源 */
const ref = computed(() => r.value?.reference_settlement)
const statusView = computed(() => classifyResult(r.value))
const isEps = computed(() => !!(r.value && (r.value.mode === 'eps' || r.value.eps_check)))

// ---------- KPI 卡 ----------
interface Kpi {
  key: 'objective' | 'wait' | 'crowd1' | 'crowd2' | 'km' | 'hold'
  label: string
  unit: string
  digits: number
  hint?: string
}

const KPIS: Kpi[] = [
  { key: 'objective', label: '目标值', unit: '', digits: 5, hint: '参考结算口径' },
  { key: 'wait', label: '等待成本', unit: '人·h', digits: 1 },
  { key: 'crowd1', label: '超定员缺口', unit: '人/h', digits: 1 },
  { key: 'crowd2', label: '超最大载客缺口', unit: '人/h', digits: 1 },
  { key: 'km', label: '车公里', unit: '列·km', digits: 1 },
  { key: 'hold', label: '待班及准备占用', unit: '列·步', digits: 1 },
]

const kpiCards = computed(() =>
  KPIS.map((k) => ({ ...k, value: ref.value?.[k.key] as number | undefined })),
)

/** 峰值在线时段各交路的在线列数 */
const peakAlloc = computed(() =>
  Object.entries(ref.value?.peak_alloc ?? {}).map(([rid, n]) => ({ rid, n })),
)

// ---------- 引擎诊断（引擎口径，只作参考） ----------

/** 后端没有随结果返回 summary / cost_terms 时（ε 结果就是这样），整张表都是「未提供」，不如直接说明 */
const hasEngine = computed(() => !!(r.value?.summary || r.value?.cost_terms))

const engineRows = computed(() => {
  const s: Partial<Summary> = r.value?.summary ?? {}
  const ct = (r.value?.cost_terms ?? {}) as Record<string, unknown>
  return [
    { label: '引擎自报目标值', value: fmt(s.engine_objective, 5) },
    { label: '唤醒总数（列）', value: fmtInt(s.total_wakeups) },
    { label: '最大待班（列）', value: fmtInt(s.max_standby) },
    { label: '交路调整（次）', value: fmtInt(s.structure_changes) },
    { label: '等待（人·h）', value: fmt(ct.wait_raw, 1) },
    { label: '超定员缺口（人/h）', value: fmt(ct.crowd1_raw, 1) },
    { label: '超最大载客缺口（人/h）', value: fmt(ct.crowd2_raw, 1) },
    { label: '车公里（列·km）', value: fmt(ct.km_raw, 1) },
    { label: '待班（列·步）', value: fmt(ct.hold_raw, 1) },
  ]
})

// ---------- 求解器 ----------
/** 很小的 gap 用科学计数法才看得出来 */
function fmtGap(v: unknown): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '未提供'
  return v !== 0 && Math.abs(v) < 1e-3 ? v.toExponential(2) : fmt(v, 6)
}

/** 普通结果和 ε 结果的字段名不同，两套都认 */
const solverRows = computed(() => {
  const sv: Partial<SolverInfo> = r.value?.solver ?? {}
  return [
    { label: '求解器', value: sv.name ?? '未提供' },
    { label: '求解状态', value: sv.status ?? '未提供' },
    { label: 'Gap', value: fmtGap(sv.gap) },
    { label: '下界', value: fmt(sv.lower_bound, 6) },
    { label: '内部求解目标', value: fmt(sv.objective, 6) },
    { label: '变量数', value: fmtInt(sv.variables ?? sv.nvars) },
    { label: '约束数', value: fmtInt(sv.constraints ?? sv.ncons) },
    { label: '求解耗时', value: fmtSeconds(sv.runtime_s ?? sv.elapsed) },
    { label: '最优性范围', value: (sv.optimality_scope as string) ?? '未提供' },
    { label: '时限口径', value: (sv.time_limit_scope as string) ?? '未提供' },
  ]
})

// ---------- 预测误差 ----------
const forecast = computed(() => r.value?.forecast ?? null)
const forecastRows = computed(() => {
  const f = forecast.value
  if (!f) return []
  const s: Partial<Summary> = r.value?.summary ?? {}
  return [
    { label: '请求的 MAPE', value: fmtRatioPct(f.mape_requested) },
    { label: '实测 MAPE', value: `${fmt(f.mape_realized_pct, 2)}%` },
    { label: '误差带半宽 η', value: fmt(f.eta, 2) },
    { label: '随机种子', value: fmtInt(f.seed) },
    { label: '按预测需求的目标值', value: fmt(s.forecast_objective, 5) },
    { label: '按真实需求的目标值', value: fmt(s.actual_objective, 5) },
    { label: '完美预测基准', value: fmt(s.perfect_information_objective, 5) },
    { label: '后悔值', value: fmtRatioPct(s.regret, 4) },
  ]
})

// ---------- ε 模式 ----------
/** ε 上限：按「等待成本 1,000,000.0 人·h」列出来；面板不认识的项目原样显示键名 */
function formatEpsCaps(eps: Record<string, unknown>): string {
  const parts = Object.entries(eps).map(([k, v]) => {
    const def = EPS_COSTS.find((c) => c.key === k)
    return def ? `${def.label} ${fmt(v, 1)} ${def.unit}` : `${k} ${fmt(v, 1)}`
  })
  return parts.length ? parts.join('；') : '未提供'
}

/** ε 的优化目标：用页面上的叫法，括号里带后端的键名 */
function minimizeLabel(v: unknown): string {
  const hit = MINIMIZE_OPTIONS.find((o) => o.value === v)
  return hit ? `${hit.label}（${hit.value}）` : String(v ?? '未提供')
}

const epsRows = computed(() => {
  const chk = r.value?.eps_check
  if (!chk) return []
  const pu = r.value?.params_used as Record<string, unknown>
  const eps = (pu.eps ?? {}) as Record<string, unknown>
  return [
    { label: '所设上限', value: formatEpsCaps(eps) },
    { label: '优化目标', value: minimizeLabel(pu.minimize) },
    { label: '认证', value: chk.certified ? '通过' : '未通过' },
    { label: '等待上限', value: fmt(chk.cap_w, 1) },
    { label: '精确等待成本', value: fmt(chk.exact_w, 1) },
    { label: '模型内等待成本', value: fmt(chk.model_w, 1) },
    { label: '超出上限', value: fmt(chk.overrun, 1) },
    { label: '补切线重解轮数', value: fmtInt(chk.rounds) },
  ]
})

// ---------- 配置校验 ----------
const validateItems = computed(() => {
  const items = r.value?.validate?.items
  return Array.isArray(items) ? items : []
})
const validateSummary = computed(() => {
  const items = validateItems.value
  if (items.length === 0 || !r.value?.validate) return null
  const passed = items.filter((i) => i.pass).length
  return { pass: !!r.value.validate.pass, total: items.length, passed, failed: items.length - passed }
})

// ---------- 本次生效参数 ----------
const paramRows = computed(() => {
  const p = (r.value?.params_used ?? {}) as Record<string, unknown>
  const tau = (p.tau_steps ?? {}) as Record<string, number>
  const umax = (p.u_max_tph ?? {}) as Record<string, number>
  const dids = Array.from(new Set([...Object.keys(tau), ...Object.keys(umax)]))
  return dids.map((d) => ({ d, tau: tau[d], umax: umax[d] }))
})
/** 成本权重：按「等待 0.3 · 超定员 0.2」这样列出来。后端原样回传浮点数，直接转字符串会带一长串小数 */
function formatWeights(w: unknown): string {
  if (!w || typeof w !== 'object' || Array.isArray(w)) return '未提供'
  const entries = Object.entries(w as Record<string, unknown>).map(([k, v]) => {
    const name = k in WEIGHT_LABELS ? WEIGHT_LABELS[k as WeightKey] : k
    return `${name} ${fmt(v, 4)}`
  })
  return entries.length ? entries.join(' · ') : '未提供'
}
const paramFacts = computed(() => {
  const p = (r.value?.params_used ?? {}) as Record<string, unknown>
  return [
    { label: '求解模式', value: String(p.mode ?? '未提供') },
    { label: '时段数', value: fmtInt(p.horizon_steps) },
    { label: '回段整备步数', value: fmtInt(p.reprep_steps) },
    { label: '成本权重', value: formatWeights(p.weights) },
  ]
})

// ---------- 来源与导出 ----------
const source = computed(() => ({
  case: r.value?.case_id ?? '—',
  peak: r.value?.peak ?? '—',
  tau: request.value?.tau_steps,
  timeLimit: request.value?.time_limit_s,
}))

/** 导出完整结果 JSON（前端生成，后端没有导出接口） */
function exportJson() {
  if (!r.value) return
  const blob = new Blob([JSON.stringify(r.value, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${r.value.case_id}_${r.value.peak}_${isEps.value ? 'eps' : 'single'}.json`
  a.click()
  URL.revokeObjectURL(url)
}

function go(path: string) {
  router.push(path)
}
</script>

<template>
  <div class="results-view">
    <!-- 没有结果：可能是没求解过、还在算、或者失败了 -->
    <el-card v-if="!hasResult" shadow="never" class="empty-card">
      <el-empty v-if="status === 'failed'" :description="error?.message || '上一次求解失败'">
        <el-button type="primary" @click="go('/solve')">回求解页</el-button>
      </el-empty>
      <el-empty v-else :description="status === 'running' ? '求解进行中，请稍候' : '暂无求解结果'">
        <el-button type="primary" @click="go('/solve')">去求解</el-button>
      </el-empty>
    </el-card>

    <template v-else>
      <!-- 来源信息：结果可复现、可追溯 -->
      <el-card shadow="never" class="source-card">
        <div class="source-bar">
          <div class="source-items">
            <span class="source-item"><span class="label">算例</span>{{ source.case }}</span>
            <span class="source-item"><span class="label">高峰时段</span>{{ source.peak }}</span>
            <span class="source-item">
              <span class="label">出库提前期</span>{{ fmtInt(source.tau, '未提供') }} 步
            </span>
            <span class="source-item">
              <span class="label">求解时限</span>{{ fmtInt(source.timeLimit, '未提供') }} 秒
            </span>
            <el-tag :type="statusView.tag" effect="light" round>{{ statusView.label }}</el-tag>
          </div>
          <div>
            <el-button @click="exportJson">导出 JSON</el-button>
            <el-button @click="go('/viz')">运行可视化</el-button>
            <el-button @click="go('/solve')">重新求解</el-button>
          </div>
        </div>
        <el-alert
          v-if="statusView.note"
          :type="statusView.tag === 'danger' ? 'error' : statusView.tag === 'warning' ? 'warning' : 'info'"
          :closable="false"
          show-icon
          class="status-note"
          :title="statusView.note"
        />
      </el-card>

      <!-- 后端没给参考结算时不拿引擎数字顶替 -->
      <el-alert
        v-if="!ref"
        type="warning"
        :closable="false"
        show-icon
        title="后端没有返回参考结算，五项指标未提供。"
      />

      <!-- KPI 卡片：参考结算口径 -->
      <div v-else class="kpi-grid">
        <div v-for="k in kpiCards" :key="k.key" class="kpi-card">
          <div class="kpi-label">{{ k.label }}</div>
          <div class="kpi-value">
            {{ fmt(k.value, k.digits) }}<span class="kpi-unit">{{ k.unit }}</span>
          </div>
          <div v-if="k.hint" class="kpi-hint">{{ k.hint }}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">峰值在线车底</div>
          <div class="kpi-value">{{ fmtInt(ref?.peak_online) }}<span class="kpi-unit">列</span></div>
        </div>
      </div>

      <el-row :gutter="16" class="row">
        <!-- 峰值时段各交路开多少车 -->
        <el-col :span="8">
          <el-card shadow="never" class="detail-card full">
            <template #header>峰值时段各交路在线列数</template>
            <el-table :data="peakAlloc" size="small" empty-text="未提供">
              <el-table-column prop="rid" label="交路" width="90" />
              <el-table-column label="在线列数">
                <template #default="{ row }">{{ fmtInt(row.n) }}</template>
              </el-table-column>
            </el-table>
            <div class="foot-note">合计 {{ fmtInt(ref?.peak_online) }} 列</div>
          </el-card>
        </el-col>

        <!-- 引擎诊断：引擎口径，和上面的参考结算不是同一把尺子 -->
        <el-col :span="8">
          <el-card shadow="never" class="detail-card full">
            <template #header>
              引擎诊断
              <span class="card-note">引擎口径，不与上方 KPI 混用</span>
            </template>
            <el-descriptions v-if="hasEngine" :column="1" size="small" border>
              <el-descriptions-item v-for="row in engineRows" :key="row.label" :label="row.label">
                {{ row.value }}
              </el-descriptions-item>
            </el-descriptions>
            <div v-else class="foot-note">后端没有随本次结果返回引擎诊断字段</div>
          </el-card>
        </el-col>

        <!-- 求解器 -->
        <el-col :span="8">
          <el-card shadow="never" class="detail-card full">
            <template #header>求解器</template>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item v-for="row in solverRows" :key="row.label" :label="row.label">
                {{ row.value }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>

      <el-row :gutter="16" class="row">
        <!-- ε 模式 -->
        <el-col v-if="epsRows.length" :span="12">
          <el-card shadow="never" class="detail-card">
            <template #header>
              ε 模式
              <span class="card-note">只有等待上限经过精确值复核</span>
            </template>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item v-for="row in epsRows" :key="row.label" :label="row.label">
                {{ row.value }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>

        <!-- 预测误差 -->
        <el-col v-if="forecastRows.length" :span="12">
          <el-card shadow="never" class="detail-card">
            <template #header>
              预测误差
              <span class="card-note">目标值与后悔值为引擎口径</span>
            </template>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item v-for="row in forecastRows" :key="row.label" :label="row.label">
                {{ row.value }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>

      <el-row :gutter="16" class="row">
        <!-- 本次生效参数 -->
        <el-col :span="12">
          <el-card shadow="never" class="detail-card">
            <template #header>本次生效参数（params_used）</template>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item v-for="row in paramFacts" :key="row.label" :label="row.label">
                {{ row.value }}
              </el-descriptions-item>
            </el-descriptions>
            <el-table :data="paramRows" size="small" class="params-table" empty-text="未提供">
              <el-table-column prop="d" label="车场" width="90" />
              <el-table-column label="出库提前期 τ（步）">
                <template #default="{ row }">{{ fmtInt(row.tau) }}</template>
              </el-table-column>
              <el-table-column label="出段能力（列/h）">
                <template #default="{ row }">{{ fmt(row.umax, 1) }}</template>
              </el-table-column>
            </el-table>
          </el-card>
        </el-col>

        <!-- 配置校验（V1-V8）。ε 结果没有这一块 -->
        <el-col :span="12">
          <el-card shadow="never" class="detail-card">
            <template #header>
              配置校验
              <span v-if="validateSummary" :class="['validate-badge', validateSummary.pass ? 'ok' : 'fail']">
                {{ validateSummary.pass ? `${validateSummary.passed}/${validateSummary.total} 全部通过` : `${validateSummary.failed} 项未通过` }}
              </span>
            </template>
            <el-table v-if="validateItems.length" :data="validateItems" size="small" border>
              <el-table-column label="状态" width="70" align="center">
                <template #default="{ row }">
                  <el-icon :color="row.pass ? '#22c55e' : '#ef4444'">
                    <Check v-if="row.pass" /><Close v-else />
                  </el-icon>
                </template>
              </el-table-column>
              <el-table-column prop="code" label="码" width="70" />
              <el-table-column prop="name" label="检查项" min-width="150" />
              <el-table-column label="详情" min-width="120">
                <template #default="{ row }">{{ row.detail || '—' }}</template>
              </el-table-column>
            </el-table>
            <div v-else class="foot-note">本次结果未提供</div>
          </el-card>
        </el-col>
      </el-row>

      <!-- 后端消息：W_ 开头的是口径警告 -->
      <el-card v-if="r?.messages?.length" shadow="never" class="detail-card">
        <template #header>
          后端消息
          <span class="card-note">引用数字前请留意口径说明</span>
        </template>
        <ul class="messages">
          <li v-for="(m, i) in r?.messages ?? []" :key="i">{{ m }}</li>
        </ul>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.results-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.empty-card {
  min-height: 40vh;
}
.source-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.source-items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 20px;
}
.source-item {
  font-size: 14px;
  color: var(--el-text-color-primary);
}
.source-item .label {
  margin-right: 8px;
  color: var(--el-text-color-secondary);
}
.status-note {
  margin-top: 12px;
}
/* KPI 卡片：自适应网格，不依赖断点 */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 16px;
}
.kpi-card {
  background: #fff;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 18px 20px;
}
.kpi-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.kpi-value {
  margin-top: 8px;
  font-size: 28px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--el-color-primary);
  font-variant-numeric: tabular-nums;
}
.kpi-unit {
  margin-left: 6px;
  font-size: 13px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
.kpi-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}
.row {
  margin: 0 !important;
}
.detail-card.full {
  height: 100%;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
.foot-note {
  margin-top: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.params-table {
  margin-top: 8px;
}
.validate-badge {
  margin-left: 8px;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: normal;
}
.validate-badge.ok {
  background: #f0fdf4;
  color: #16a34a;
}
.validate-badge.fail {
  background: #fef2f2;
  color: #dc2626;
}
.messages {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.9;
}
</style>
