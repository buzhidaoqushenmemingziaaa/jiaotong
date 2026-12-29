<script setup lang="ts">
/**
 * 方案对比页
 *
 * POST /api/compare 是同步接口：后端逐个方案求解，全部算完才返回。
 * 正式算例在本机每个方案约 1 到 2 分钟，所以限制方案数量，并显示等待计时。
 *
 * 结果口径（后端说明）：
 *  - 所有方案共用同一套归一化基准（refs_frozen），目标值才是同一把尺子量出来的。
 *  - relative_pct 以第一个方案为零点，可以用页面上的目标值直接复算。
 *  - ★ 两个方案目标值接近，不代表短交路没启用，要看峰值时段各交路的在线列数。
 */
import { computed, nextTick, ref, watch } from 'vue'
import type { EChartsCoreOption } from 'echarts/core'
import { Delete, Plus } from '@element-plus/icons-vue'
import { api } from '@/api'
import { toErrorBody } from '@/api/client'
import type { CompareRequest, CompareResponse, CompareRow } from '@/api/types'
import { useCasesStore } from '@/stores/cases'
import { fmt, fmtInt, fmtPct } from '@/domain/format'
import { useEChart } from '@/composables/useEChart'
import { useElapsed } from '@/composables/useElapsed'
import CasePick from '@/components/solve/CasePick.vue'

/** 方案数上限：每个方案都要完整求解一次 */
const MAX_VARIANTS = 4

const casesStore = useCasesStore()
const caseId = ref('')
const peak = ref('')
const timeLimit = ref(120)

interface Variant {
  name: string
  /** 保留哪些交路；为空表示全部 */
  routings: string[]
}
const variants = ref<Variant[]>([])

const routingOptions = computed(() =>
  (casesStore.configFor(caseId.value)?.routings ?? []).map(
    (r) => `${r.id}（${r.origin_name ?? r.origin}–${r.terminus_name ?? r.terminus}）`,
  ),
)
const routingIds = computed(() => (casesStore.configFor(caseId.value)?.routings ?? []).map((r) => r.id))

/** 换算例时重置为两个默认方案：全部交路、仅第一条交路 */
watch(caseId, resetVariants, { immediate: true })

function resetVariants() {
  const ids = routingIds.value
  const next: Variant[] = [{ name: '全部交路', routings: [...ids] }]
  if (ids.length > 1) next.push({ name: `仅 ${ids[0]}`, routings: [ids[0]] })
  variants.value = next
}

function addVariant() {
  if (variants.value.length >= MAX_VARIANTS) return
  variants.value.push({ name: `方案 ${variants.value.length + 1}`, routings: [...routingIds.value] })
}

function removeVariant(i: number) {
  variants.value.splice(i, 1)
}

// ---------- 请求与结果 ----------

const running = ref(false)
const error = ref('')
const data = ref<CompareResponse | null>(null)
const { seconds, start: startTimer, stop: stopTimer } = useElapsed()
const chartEl = ref<HTMLElement>()
const { render } = useEChart()

function buildPayload(): CompareRequest {
  const payload: CompareRequest = {
    case: caseId.value,
    peak: peak.value,
    time_limit_s: timeLimit.value,
  }
  // 没有打包这个算例的配置时不知道有哪些交路，不传 variants，由后端用默认方案
  if (routingIds.value.length) {
    payload.variants = variants.value.map((v, i) => ({
      variant_id: `v${i}`,
      name: v.name,
      routings: v.routings.length ? v.routings : null,
    }))
  }
  return payload
}

async function onCompare() {
  if (running.value || !caseId.value || !peak.value) return
  running.value = true
  startTimer()
  error.value = ''
  data.value = null
  try {
    const res = await api.compare(buildPayload())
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

function tooltipRow(r: CompareRow): string {
  return [
    `目标值 <b>${fmt(r.objective, 5)}</b>（相对基准 ${fmtPct(r.relative_pct)}）`,
    `等待 ${fmt(r.wait_raw, 1)} 人·h`,
    `超定员缺口 ${fmt(r.crowd1_raw, 1)} 人/h`,
    `超最大载客缺口 ${fmt(r.crowd2_raw, 1)} 人/h`,
    `车公里 ${fmt(r.km_raw, 1)} 列·km`,
    `待班 ${fmt(r.hold_raw, 1)} 列·步`,
    `峰值在线 ${fmtInt(r.peak_online)} 列`,
  ].join('<br/>')
}

function renderChart() {
  const rows = data.value?.rows ?? []
  const opt: EChartsCoreOption = {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (ps: any) => {
        const r = rows[ps?.[0]?.dataIndex]
        return r ? `${r.name}<br/>${tooltipRow(r)}` : ''
      },
    },
    grid: { left: 64, right: 30, top: 40, bottom: 40 },
    xAxis: { type: 'category', data: rows.map((r) => r.name), axisLabel: { interval: 0 } },
    // 纵轴不从 0 开始，否则方案之间的差别看不出来
    yAxis: { type: 'value', scale: true, name: '目标值' },
    series: [
      {
        type: 'bar',
        barMaxWidth: 64,
        data: rows.map((r, i) => ({
          value: r.objective,
          itemStyle: { color: i === 0 ? '#3b82f6' : '#94a3b8' },
        })),
        label: {
          show: true,
          position: 'top',
          formatter: (p: any) => fmtPct(rows[p.dataIndex]?.relative_pct),
        },
      },
    ],
  }
  render(chartEl.value, opt)
}
</script>

<template>
  <div class="compare-view">
    <el-card shadow="never">
      <template #header>方案对比</template>
      <el-form label-width="96px" :disabled="running" @submit.prevent>
        <CasePick v-model:case-id="caseId" v-model:peak="peak" />
        <el-form-item label="求解时限">
          <el-input-number v-model="timeLimit" :min="1" :max="3600" :step="30" controls-position="right" />
          <span class="unit">秒 / 每个方案</span>
        </el-form-item>

        <el-form-item label="对比方案">
          <div class="variants">
            <div v-for="(v, i) in variants" :key="i" class="variant">
              <el-input v-model="v.name" class="variant-name" placeholder="方案名" />
              <el-select v-model="v.routings" multiple collapse-tags collapse-tags-tooltip class="variant-routings">
                <el-option v-for="r in routingIds" :key="r" :value="r" :label="r" />
              </el-select>
              <el-button
                :icon="Delete"
                circle
                size="small"
                plain
                :disabled="variants.length <= 1"
                @click="removeVariant(i)"
              />
            </div>
            <el-button :icon="Plus" :disabled="variants.length >= MAX_VARIANTS" @click="addVariant">
              添加方案（最多 {{ MAX_VARIANTS }} 个）
            </el-button>
          </div>
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="running" :disabled="!caseId || !peak" @click="onCompare">
            {{ running ? `对比中，已等待 ${seconds} 秒` : '开始对比' }}
          </el-button>
          <span class="hint">
            后端逐个方案同步求解，全部算完才返回。正式算例每个方案在本机约 1 到 2 分钟，请不要关闭页面。
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />

    <template v-if="data">
      <el-card shadow="never">
        <template #header>
          各方案目标值
          <span class="card-note">柱上的数字是相对第一个方案的百分比；纵轴不从 0 开始</span>
        </template>
        <div ref="chartEl" class="chart" />
      </el-card>

      <el-card shadow="never">
        <template #header>
          明细
          <span class="card-note">{{ data.case }} · {{ data.peak }} · 耗时 {{ seconds }} 秒左右</span>
        </template>
        <el-table :data="data.rows" size="small" border stripe>
          <el-table-column prop="name" label="方案" min-width="110" fixed />
          <el-table-column label="目标值" width="110">
            <template #default="{ row }"><b>{{ fmt(row.objective, 5) }}</b></template>
          </el-table-column>
          <el-table-column label="相对基准" width="100">
            <template #default="{ row }">{{ fmtPct(row.relative_pct) }}</template>
          </el-table-column>
          <el-table-column label="等待（人·h）" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.wait_raw, 1) }}</template>
          </el-table-column>
          <el-table-column label="超定员缺口（人/h）" width="140" align="right">
            <template #default="{ row }">{{ fmt(row.crowd1_raw, 1) }}</template>
          </el-table-column>
          <el-table-column label="车公里（列·km）" width="130" align="right">
            <template #default="{ row }">{{ fmt(row.km_raw, 1) }}</template>
          </el-table-column>
          <el-table-column label="待班（列·步）" width="120" align="right">
            <template #default="{ row }">{{ fmt(row.hold_raw, 1) }}</template>
          </el-table-column>
          <el-table-column label="峰值在线（列）" width="120" align="right">
            <template #default="{ row }">{{ fmtInt(row.peak_online) }}</template>
          </el-table-column>
          <el-table-column label="峰值时段各交路在线列数" min-width="200">
            <template #default="{ row }">
              <el-tag v-for="(n, rid) in row.peak_alloc" :key="rid" size="small" effect="plain" class="alloc">
                {{ rid }} × {{ n }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div class="foot-note">
          {{ data.note }}
          <template v-if="data.refs_frozen">
            共同归一化基准：W {{ fmt(data.refs_frozen.W, 1) }}，C {{ fmt(data.refs_frozen.C, 1) }}，K
            {{ fmt(data.refs_frozen.K, 1) }}，H {{ fmt(data.refs_frozen.H, 1) }}。
          </template>
          目标值接近不代表短交路没启用，要看最后一列。
        </div>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.compare-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.unit,
.hint {
  margin-left: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.variants {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}
.variant {
  display: flex;
  align-items: center;
  gap: 8px;
}
.variant-name {
  width: 200px;
}
.variant-routings {
  width: 360px;
}
.chart {
  width: 100%;
  height: 360px;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
.alloc {
  margin-right: 6px;
}
.foot-note {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
</style>
