<script setup lang="ts">
/**
 * 调参面板：求解页上「算例 + 高峰」之外的所有可调项。
 *
 * 后端支持的覆盖项只有这些，面板不提供别的（传了也会被静默忽略）：
 *   求解时限、出库提前期 τ、成本权重、高峰断面客流、预测误差 MAPE + 种子、ε 模式。
 * 权重和高峰客流先摆出算例配置里的默认值，只有改动的项才会进请求。
 */
import { computed, ref, watch } from 'vue'
import { useCasesStore } from '@/stores/cases'
import { fmt } from '@/domain/format'
import { EPS_COSTS, MINIMIZE_OPTIONS, WEIGHT_KEYS, WEIGHT_LABELS, type SolveOptions } from '@/domain/solveOptions'
import type { EpsCostKey, EpsMinimize, WeightKey } from '@/api/types'

const model = defineModel<SolveOptions>({ required: true })

const props = defineProps<{
  caseId: string
  peak: string
  disabled?: boolean
  /** 上一次普通求解里、所选上限项目对应的结算值，用来带出 ε 上限的默认值 */
  suggestion: number | null
}>()

const casesStore = useCasesStore()
const cfg = computed(() => casesStore.configFor(props.caseId))

const dtMin = computed(() => cfg.value?.scenario.decision_period_min ?? 15)
const horizonSteps = computed(() => cfg.value?.scenario.horizon_steps ?? 16)
/** 引擎要求时段范围能覆盖出库提前期，所以 τ 最多比时段数少 1 */
const maxTau = computed(() => Math.max(0, horizonSteps.value - 1))

// ---------- 成本权重 ----------

const baselineWeights = computed<Record<string, number>>(() => cfg.value?.scenario.weights ?? {})
/** 算例里定义了、面板也认识的权重键 */
const knownWeights = computed<WeightKey[]>(() => WEIGHT_KEYS.filter((k) => k in baselineWeights.value))
/** 算例里定义了、但面板不认识怎么改的权重键（如 TOY6 的 beta），原样展示 */
const otherWeights = computed(() =>
  Object.entries(baselineWeights.value).filter(([k]) => !(WEIGHT_KEYS as string[]).includes(k)),
)
/** 面板上摆着的权重值；和算例默认值不同的键才会进请求 */
const weightValues = ref<Partial<Record<WeightKey, number>>>({})
const weightSum = computed(() =>
  knownWeights.value.reduce((s, k) => s + (weightValues.value[k] ?? 0), 0),
)

// ---------- 高峰断面客流 ----------

const baselinePeakFlow = computed<number | null>(
  () => cfg.value?.demand.peaks?.[props.peak]?.peak_section_flow_target ?? null,
)
const peakFlow = ref<number | null>(null)

/** 换算例或高峰时，权重和高峰客流回到该算例的默认值 */
function resetDerived() {
  weightValues.value = Object.fromEntries(knownWeights.value.map((k) => [k, baselineWeights.value[k]]))
  peakFlow.value = baselinePeakFlow.value
  model.value = { ...model.value, weights: {}, peak_section_flow_target: null }
}

watch([() => props.caseId, () => props.peak], resetDerived, { immediate: true })

watch(weightValues, (vals) => {
  const dirty: Partial<Record<WeightKey, number>> = {}
  for (const k of knownWeights.value) {
    const v = vals[k]
    if (typeof v === 'number' && v !== baselineWeights.value[k]) dirty[k] = v
  }
  model.value = { ...model.value, weights: dirty }
})

watch(peakFlow, (v) => {
  const changed = v != null && v !== baselinePeakFlow.value
  model.value = { ...model.value, peak_section_flow_target: changed ? v : null }
})

// ---------- 其余各项 ----------

const timeLimit = computed<number>({
  get: () => model.value.time_limit_s,
  set: (v: number | undefined) => (model.value = { ...model.value, time_limit_s: v ?? 0 }),
})
const tauSteps = computed<number>({
  get: () => model.value.tau_steps,
  set: (v: number | undefined) => (model.value = { ...model.value, tau_steps: v ?? 0 }),
})
const seed = computed<number>({
  get: () => model.value.seed,
  set: (v: number | undefined) => (model.value = { ...model.value, seed: v ?? 0 }),
})
const mape = computed<number>({
  get: () => model.value.mape,
  set: (v: number) => (model.value = { ...model.value, mape: v }),
})
/** 预测误差的百分数输入：后端要的是比例（0 到 0.5） */
const mapePct = computed<number | undefined>({
  get: () => Math.round(model.value.mape * 1000) / 10,
  set: (v: number | undefined) =>
    (model.value = { ...model.value, mape: Math.min(0.5, Math.max(0, (v ?? 0) / 100)) }),
})

const epsEnabled = computed<boolean>({
  get: () => model.value.epsEnabled,
  set: (v: boolean) => (model.value = { ...model.value, epsEnabled: v }),
})
const epsKey = computed<EpsCostKey>({
  get: () => model.value.epsKey,
  set: (v: EpsCostKey) => (model.value = { ...model.value, epsKey: v }),
})
const epsCap = computed<number | undefined>({
  get: () => model.value.epsCap ?? undefined,
  set: (v: number | undefined) => (model.value = { ...model.value, epsCap: v ?? null }),
})
const minimize = computed<EpsMinimize>({
  get: () => model.value.minimize,
  set: (v: EpsMinimize) => (model.value = { ...model.value, minimize: v }),
})

const cost = computed(() => EPS_COSTS.find((c) => c.key === model.value.epsKey) ?? EPS_COSTS[0])

// 开启 ε 或换上限项目时，如果还没填上限，就拿上一次普通求解的对应值带出来（用户不知道该填多少）
watch([epsEnabled, epsKey, () => props.suggestion], ([enabled]) => {
  if (enabled && model.value.epsCap == null && props.suggestion != null) {
    epsCap.value = Math.round(props.suggestion)
  }
})

// 换算例后旧上限没有意义
watch(
  () => props.caseId,
  () => (model.value = { ...model.value, epsCap: null }),
)
</script>

<template>
  <el-form label-width="136px" :disabled="disabled" class="param-panel" @submit.prevent>
    <el-row :gutter="16">
      <el-col :span="12">
        <el-form-item label="求解时限">
          <el-input-number v-model="timeLimit" :min="1" :max="3600" :step="30" controls-position="right" />
          <span class="unit">秒</span>
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item label="出库提前期 τ">
          <el-input-number v-model="tauSteps" :min="0" :max="maxTau" :step="1" controls-position="right" />
          <span class="unit">步（每步 {{ dtMin }} 分钟）</span>
        </el-form-item>
      </el-col>
    </el-row>

    <el-alert
      type="info"
      :closable="false"
      show-icon
      class="note"
      title="求解时限按单个子问题计。正式算例在本机约需 1 到 2 分钟；注入预测误差会解 2 次，ε 模式最多解 5 次。"
    />

    <el-collapse class="adv">
      <el-collapse-item name="demand">
        <template #title>
          成本权重与高峰客流
          <span class="title-note">只发送改动的项</span>
        </template>

        <el-form-item label="成本权重">
          <div class="weights">
            <div v-for="k in knownWeights" :key="k" class="weight">
              <span class="weight-label">{{ WEIGHT_LABELS[k] }}（{{ k }}）</span>
              <el-input-number
                v-model="weightValues[k]"
                :min="0"
                :max="1"
                :step="0.05"
                :precision="2"
                controls-position="right"
              />
            </div>
          </div>
          <div class="hint">
            算例默认：{{ knownWeights.map((k) => `${k} ${baselineWeights[k]}`).join('，') }}；五项合计
            {{ fmt(weightSum, 2) }}
            <span v-if="otherWeights.length">
              ；算例另定义了
              <el-tag v-for="[k, v] in otherWeights" :key="k" size="small" type="info">{{ k }} = {{ v }}</el-tag>
              （前端不提供修改）
            </span>
          </div>
        </el-form-item>

        <el-form-item label="高峰断面客流">
          <template v-if="baselinePeakFlow != null">
            <el-input-number v-model="peakFlow" :min="1" :step="500" :precision="0" controls-position="right" />
            <span class="unit">人/h</span>
            <span class="hint">算例默认 {{ fmt(baselinePeakFlow, 0) }}，改动后后端按比例缩放整条断面剖面</span>
          </template>
          <span v-else class="hint">该算例没有定义高峰断面客流，不能调整</span>
        </el-form-item>

        <el-form-item>
          <el-button @click="resetDerived">恢复算例默认</el-button>
        </el-form-item>
      </el-collapse-item>

      <el-collapse-item name="forecast" title="预测误差">
        <el-form-item label="预测误差 MAPE">
          <div class="mape">
            <el-slider v-model="mape" :min="0" :max="0.5" :step="0.01" class="slider" />
            <el-input-number v-model="mapePct" :min="0" :max="50" :step="1" :precision="1" controls-position="right" />
            <span class="unit">%</span>
          </div>
          <div class="hint">0 表示不注入预测误差（按真实需求求解）</div>
        </el-form-item>
        <el-form-item label="随机种子">
          <el-input-number v-model="seed" :min="0" :step="1" :precision="0" controls-position="right" />
          <span class="hint">同样的误差和种子得到同样的结果</span>
        </el-form-item>
      </el-collapse-item>
    </el-collapse>

    <el-divider />

    <el-form-item label="ε 模式">
      <el-switch v-model="epsEnabled" />
      <span class="hint">给某一项成本设上限，在这个前提下优化另一项</span>
    </el-form-item>

    <template v-if="model.epsEnabled">
      <el-row :gutter="16">
        <el-col :span="8">
          <el-form-item label="上限项目">
            <el-select v-model="epsKey">
              <el-option v-for="c in EPS_COSTS" :key="c.key" :value="c.key" :label="c.label" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="上限值">
            <el-input-number
              v-model="epsCap"
              :min="0"
              :step="1"
              :precision="1"
              controls-position="right"
              placeholder="请输入"
            />
            <span class="unit">{{ cost.unit }}</span>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="优化目标">
            <el-select v-model="minimize">
              <el-option v-for="o in MINIMIZE_OPTIONS" :key="o.value" :value="o.value" :label="o.label" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>

      <el-alert
        :type="cost.exact ? 'info' : 'warning'"
        :closable="false"
        show-icon
        class="note"
        :title="cost.exact ? '等待上限会被精确认证' : '这个上限只在模型内满足'"
        :description="
          cost.exact
            ? '后端会用精确值复核等待成本，超限时自动重解，最多 5 次求解，耗时会明显变长。'
            : '后端只对等待成本做精确值复核。选其它项目时，页面不会把结果标成「已认证」。'
        "
      />
      <div v-if="suggestion != null" class="hint suggestion">
        上一次普通求解的这一项是 {{ fmt(suggestion, 1) }} {{ cost.unit }}
        <el-button link type="primary" :disabled="disabled" @click="epsCap = Math.round(suggestion)">
          用它作为上限
        </el-button>
      </div>
      <div v-else class="hint suggestion">先做一次普通求解，这里会给出建议的上限值。</div>
    </template>
  </el-form>
</template>

<style scoped>
.param-panel {
  width: 100%;
}
.note {
  margin-bottom: 12px;
}
.adv {
  margin-bottom: 4px;
}
.title-note {
  margin-left: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.unit {
  margin-left: 8px;
  color: var(--el-text-color-secondary);
}
.hint {
  width: 100%;
  font-size: 12px;
  line-height: 1.8;
  color: var(--el-text-color-secondary);
}
.suggestion {
  margin: -8px 0 12px 136px;
}
.weights {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
}
.weight {
  display: flex;
  align-items: center;
  gap: 6px;
}
.weight-label {
  font-size: 13px;
  color: #606266;
}
.weight :deep(.el-input-number) {
  width: 110px;
}
.mape {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
}
.slider {
  flex: 1;
  min-width: 200px;
}
.mape :deep(.el-input-number) {
  width: 120px;
}
</style>
