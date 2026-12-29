<script setup lang="ts">
/**
 * 敏感性分析页
 *
 * POST /api/sweep 是同步接口：每个扫描点完整求解一次，全部算完才返回。
 * 正式算例在本机每个点约 1 到 2 分钟（预测误差要解 2 次），所以限制点数，并显示等待计时。
 *
 * 后端只支持四个扫描参数：mape、tau_steps、umax_tph、alpha。cbd_scale 已不再支持。
 * 单个点求解失败时后端返回 {x, error}，表格里标红，曲线上留空。
 */
import { computed, nextTick, ref, watch } from 'vue'
import type { EChartsCoreOption } from 'echarts/core'
import { api } from '@/api'
import { toErrorBody } from '@/api/client'
import type { SweepParam, SweepPoint, SweepResponse } from '@/api/types'
import { fmt, fmtInt, fmtRatioPct } from '@/domain/format'
import { useEChart } from '@/composables/useEChart'
import { useElapsed } from '@/composables/useElapsed'
import CasePick from '@/components/solve/CasePick.vue'

/** 扫描点数上限：每个点都要完整求解一次 */
const MAX_POINTS = 6

const PARAMS: { value: SweepParam; label: string; unit: string; presets: number[]; hint: string }[] = [
  { value: 'tau_steps', label: '出库提前期 τ', unit: '步', presets: [0, 1, 2, 3], hint: '非负整数' },
  { value: 'umax_tph', label: '出段能力', unit: '列/h', presets: [8, 16, 24, 32], hint: '须为决策周期换算系数的整数倍；15 分钟周期时就是 4 的倍数' },
  { value: 'mape', label: '预测误差 MAPE', unit: '', presets: [0.05, 0.1, 0.2, 0.3], hint: '取 0 到 0.5；每个点要解 2 次，比较慢' },
  { value: 'alpha', label: '等待权重 α', unit: '', presets: [0.2, 0.3, 0.4, 0.5], hint: '其它权重保持算例默认' },
]

const METRICS: { value: 'objective' | 'cost_wait' | 'cost_km' | 'peak_online'; label: string }[] = [
  { value: 'objective', label: '目标值' },
  { value: 'cost_wait', label: '等待成本' },
  { value: 'cost_km', label: '车公里' },
  { value: 'peak_online', label: '峰值在线' },
]

const caseId = ref('')
const peak = ref('')
const param = ref<SweepParam>('tau_steps')
const valuesText = ref('')
const timeLimit = ref(120)
const seed = ref(0)
const metric = ref<(typeof METRICS)[number]['value']>('objective')

const paramDef = computed(() => PARAMS.find((p) => p.value === param.value) ?? PARAMS[0])
const metricDef = computed(() => METRICS.find((m) => m.value === metric.value) ?? METRICS[0])

// 换参数时把预设值填进去
watch(param, (p) => (valuesText.value = (PARAMS.find((x) => x.value === p) ?? PARAMS[0]).presets.join(', ')), {
  immediate: true,
})

/** 把输入框的文字解析成数列：去重、排序。不合法返回 null */
function parseValues(): number[] | null {
  const nums = valuesText.value
    .split(/[\s,，;；]+/)
    .filter(Boolean)
    .map(Number)
  if (!nums.length || nums.some((n) => !Number.isFinite(n))) return null
  return Array.from(new Set(nums)).sort((a, b) => a - b)
}

const parsed = computed(() => parseValues())
const tooMany = computed(() => (parsed.value?.length ?? 0) > MAX_POINTS)

// ---------- 请求与结果 ----------

const running = ref(false)
const error = ref('')
const data = ref<SweepResponse | null>(null)
const { seconds, start: startTimer, stop: stopTimer } = useElapsed()
const chartEl = ref<HTMLElement>()
const { render } = useEChart()

async function onSweep() {
  if (running.value || !caseId.value || !peak.value) return
  const values = parsed.value
  if (!values || tooMany.value) return
  running.value = true
  startTimer()
  error.value = ''
  data.value = null
  try {
    const res = await api.sweep({
      case: caseId.value,
      peak: peak.value,
      param: param.value,
      values,
      time_limit_s: timeLimit.value,
      forecast_error_seed: seed.value,
    })
    data.value = res.data
    await nextTick()
    renderChart()
  } catch (e: unknown) {
    error.value = toErrorBody(e).message
  } finally {
    running.value = false
    stopTimer()
  }
}

function xLabel(x: number): string {
  return param.value === 'mape' ? fmtRatioPct(x, 0) : String(x)
}

/** 指标值的显示格式：峰值在线是整数，其余保留 5 位 */
function fmtMetric(v: unknown): string {
  return metric.value === 'peak_online' ? fmtInt(v) : fmt(v, 5)
}

function tooltip(p: SweepPoint): string {
  const lines = [`参数值 <b>${xLabel(p.x)}${paramDef.value.unit}</b>`]
  if (p.error) {
    lines.push(`求解失败：${p.error.code} ${p.error.message}`)
    return lines.join('<br/>')
  }
  lines.push(
    `目标值 <b>${fmt(p.objective, 5)}</b>`,
    `等待 ${fmt(p.cost_wait, 1)} 人·h`,
    `车公里 ${fmt(p.cost_km, 1)} 列·km`,
    `峰值在线 ${fmtInt(p.peak_online)} 列`,
  )
  if (p.forecast) {
    lines.push(`实测 MAPE ${fmt(p.forecast.mape_realized_pct, 2)}%（请求 ${fmtRatioPct(p.forecast.mape_requested, 0)}）`)
  }
  return lines.join('<br/>')
}

function renderChart() {
  const pts = data.value?.points ?? []
  const opt: EChartsCoreOption = {
    tooltip: { trigger: 'axis', formatter: (ps: any) => tooltip(pts[ps?.[0]?.dataIndex]) },
    grid: { left: 64, right: 30, top: 40, bottom: 44 },
    xAxis: {
      type: 'category',
      name: `${paramDef.value.label}${paramDef.value.unit ? `（${paramDef.value.unit}）` : ''}`,
      nameLocation: 'middle',
      nameGap: 28,
      data: pts.map((p) => xLabel(p.x)),
      axisLabel: { interval: 0 },
    },
    yAxis: { type: 'value', scale: true, name: metricDef.value.label },
    series: [
      {
        type: 'line',
        connectNulls: false,
        symbol: 'circle',
        symbolSize: 8,
        lineStyle: { width: 2, color: '#3b82f6' },
        itemStyle: { color: '#3b82f6' },
        label: { show: true, position: 'top', formatter: (p: any) => fmtMetric(pts[p.dataIndex]?.[metric.value]) },
        // 求解失败的点留空，不连线
        data: pts.map((p) => (p.error ? null : p[metric.value])),
      },
    ],
  }
  render(chartEl.value, opt)
}

watch([metric, data], () => void nextTick(renderChart))
</script>

<template>
  <div class="sweep-view">
    <el-card shadow="never">
      <template #header>敏感性分析</template>
      <el-form label-width="96px" :disabled="running" @submit.prevent>
        <CasePick v-model:case-id="caseId" v-model:peak="peak" />
        <el-form-item label="扫描参数">
          <el-select v-model="param" class="param-select">
            <el-option v-for="p in PARAMS" :key="p.value" :value="p.value" :label="p.label" />
          </el-select>
          <span class="hint">{{ paramDef.hint }}</span>
        </el-form-item>
        <el-form-item label="扫描值">
          <el-input v-model="valuesText" class="values-input" placeholder="用逗号或空格分隔" />
          <div class="presets">
            <span class="hint">快捷填入：</span>
            <el-button size="small" plain @click="valuesText = paramDef.presets.join(', ')">
              {{ paramDef.presets.map(xLabel).join('，') }}
            </el-button>
          </div>
          <div v-if="parsed" class="hint">
            共 {{ parsed.length }} 个点：{{ parsed.map(xLabel).join('，') }}
            <span v-if="tooMany" class="warn">（超过 {{ MAX_POINTS }} 个，不会提交）</span>
          </div>
          <div v-else class="warn">请填写至少一个数值，用逗号或空格分隔。</div>
        </el-form-item>
        <el-form-item label="求解时限">
          <el-input-number v-model="timeLimit" :min="1" :max="3600" :step="30" controls-position="right" />
          <span class="unit">秒 / 每个点</span>
        </el-form-item>
        <el-form-item v-if="param === 'mape'" label="随机种子">
          <el-input-number v-model="seed" :min="0" :step="1" :precision="0" controls-position="right" />
          <span class="hint">同样的误差和种子得到同样的结果</span>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="running"
            :disabled="!caseId || !peak || !parsed || tooMany"
            @click="onSweep"
          >
            {{ running ? `扫描中，已等待 ${seconds} 秒` : '开始扫描' }}
          </el-button>
          <span class="hint">
            后端逐点同步求解，全部算完才返回。正式算例每个点在本机约 1 到 2 分钟，最多 {{ MAX_POINTS }} 个点。
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />

    <template v-if="data">
      <el-card shadow="never">
        <template #header>
          <div class="chart-head">
            <span>{{ paramDef.label }}对各指标的影响</span>
            <el-radio-group v-model="metric" size="small">
              <el-radio-button v-for="m in METRICS" :key="m.value" :value="m.value">{{ m.label }}</el-radio-button>
            </el-radio-group>
          </div>
        </template>
        <div ref="chartEl" class="chart" />
      </el-card>

      <el-card shadow="never">
        <template #header>
          明细
          <span class="card-note">{{ data.case }} · {{ data.peak }}</span>
        </template>
        <el-table :data="data.points" size="small" border stripe>
          <el-table-column :label="paramDef.label" width="130">
            <template #default="{ row }"><b>{{ xLabel(row.x) }}</b>{{ paramDef.unit }}</template>
          </el-table-column>
          <el-table-column label="目标值" width="120">
            <template #default="{ row }">{{ fmt(row.objective, 5) }}</template>
          </el-table-column>
          <el-table-column label="等待（人·h）" width="130" align="right">
            <template #default="{ row }">{{ fmt(row.cost_wait, 1) }}</template>
          </el-table-column>
          <el-table-column label="车公里（列·km）" width="140" align="right">
            <template #default="{ row }">{{ fmt(row.cost_km, 1) }}</template>
          </el-table-column>
          <el-table-column label="峰值在线（列）" width="130" align="right">
            <template #default="{ row }">{{ fmtInt(row.peak_online) }}</template>
          </el-table-column>
          <el-table-column v-if="param === 'mape'" label="实测 MAPE" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.forecast?.mape_realized_pct, 2) }}%</template>
          </el-table-column>
          <el-table-column label="说明" min-width="200">
            <template #default="{ row }">
              <span v-if="row.error" class="warn">{{ row.error.code }}：{{ row.error.message }}</span>
              <span v-else>—</span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.sweep-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.param-select {
  width: 220px;
}
.values-input {
  width: 420px;
}
.presets {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  width: 100%;
}
.unit,
.hint {
  margin-left: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.hint {
  line-height: 1.8;
}
.warn {
  font-size: 12px;
  color: #dc2626;
}
.chart {
  width: 100%;
  height: 380px;
}
.chart-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
</style>
