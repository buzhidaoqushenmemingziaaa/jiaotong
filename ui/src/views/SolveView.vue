<script setup lang="ts">
/**
 * 方案求解页
 *
 * 流程：选算例和高峰 →（可选）调参 → 运行 → 轮询进度 → done 后取结果。
 *  - 算例下拉读 /api/cases 的 case_id，高峰选项跟着算例走（TOY6 只有早高峰）。
 *  - 调参都在 ParamPanel 里：时限、τ、权重、高峰客流、预测误差、ε 模式。
 *  - 提交 → store.submit() 成功 → store.startPolling()。任务和结果分两步取，见 stores/solve.ts。
 *  - 失败：只显示后端返回的 error.code 和 error.message，不附带错误码表的文案
 *    （后端的错误码表和它的实际用法并不一致，查表可能给出相反的解释）。
 *
 * 生命周期约定：卸载 stopPolling()（后端任务照跑）；回页 onMounted 见 running 重新 startPolling() 续上。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useCasesStore } from '@/stores/cases'
import { useSolveStore } from '@/stores/solve'
import ParamPanel from '@/components/solve/ParamPanel.vue'
import { fmt, fmtSeconds, peakLabel } from '@/domain/format'
import { classifyResult, solveSeconds } from '@/domain/resultStatus'
import { EPS_COSTS, buildRequest, defaultOptions, type SolveOptions } from '@/domain/solveOptions'

const router = useRouter()
const solveStore = useSolveStore()
const casesStore = useCasesStore()
const { status, taskId, progress, stage, logLines, result, error, isRunning } = storeToRefs(solveStore)

/** el-progress 的状态映射：done→success、failed→exception、其余走默认色 */
const progressStatus = computed(() => {
  if (status.value === 'done') return 'success' as const
  if (status.value === 'failed') return 'exception' as const
  return undefined
})

/** 后端进度是 0~100 的数，这里只做取整和夹取 */
const progressPct = computed(() => Math.max(0, Math.min(100, Math.round(progress.value))))

/** 日志容器：新日志到达后自动滚到底（nextTick 等 DOM 先更新） */
const logBox = ref<HTMLElement>()
watch(
  () => logLines.value.length,
  async () => {
    await nextTick()
    const el = logBox.value
    if (el) el.scrollTop = el.scrollHeight
  },
)

// ---------- 表单 ----------
const caseId = ref('')
const peak = ref('')
const options = ref<SolveOptions>(defaultOptions())
const loadingCases = ref(false)

const caseInfo = computed(() => casesStore.list.find((c) => c.case_id === caseId.value))
const peakOptions = computed(() => caseInfo.value?.peaks ?? [])
const canRun = computed(() => !!caseId.value && !!peak.value && !isRunning.value)

/** 选算例时把高峰同步为该算例的第一个高峰 */
function onCaseChange(id: string) {
  caseId.value = id
  const c = casesStore.list.find((x) => x.case_id === id)
  peak.value = c?.peaks?.[0] ?? ''
}

/** ε 上限的建议值：同一算例、同一高峰的上一次普通求解里，所选那项成本的结算值 */
const epsSuggestion = computed<number | null>(() => {
  const last = solveStore.lastPlain
  if (!last || last.caseId !== caseId.value || last.peak !== peak.value) return null
  const def = EPS_COSTS.find((c) => c.key === options.value.epsKey)
  const v = def ? last.settlement[def.field] : undefined
  return typeof v === 'number' && Number.isFinite(v) ? v : null
})

const resultStatus = computed(() => classifyResult(result.value))
/** 后端结果里的目标值：参考结算口径 */
const resultObjective = computed(() => result.value?.reference_settlement?.objective ?? result.value?.summary?.objective)

// 失败原因只显示后端实际返回的 error.code + error.message。
// 后端的错误码表（/api/describe_errors）和它的实际用法对不上（E3002 表里写「超时」，实际是无解），
// 所以不在失败卡上附带查表文案，免得给出相反的解释。码表本身放在诊断页供查阅。

const submitting = ref(false)

async function onRun() {
  if (!canRun.value || submitting.value) return
  submitting.value = true
  try {
    const ok = await solveStore.submit(buildRequest(caseId.value, peak.value, options.value))
    if (ok) solveStore.startPolling()
    // 失败路径：store 已转 failed，错误渲染归下方的失败卡
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  if (!casesStore.list.length) {
    loadingCases.value = true
    try {
      await casesStore.load(true)
    } finally {
      loadingCases.value = false
    }
  }
  // 默认选中上次求解过的算例，没有就选第一个
  const lastCase = solveStore.lastCaseId()
  const pick = casesStore.list.find((c) => c.case_id === lastCase) ?? casesStore.list[0]
  if (pick && !caseId.value) {
    onCaseChange(pick.case_id)
    const lastPeak = solveStore.request?.peak
    peak.value = lastPeak && pick.peaks.includes(lastPeak) ? lastPeak : peak.value
  }
  // 回页续轮询：任务在后端仍在跑，store 里状态还是 running
  if (isRunning.value) solveStore.startPolling()
})

/** 回到 idle 重新发起（清掉摘要、失败卡与旧进度） */
function onReset() {
  solveStore.reset()
}

onUnmounted(() => {
  solveStore.stopPolling()
})
</script>

<template>
  <div class="solve-view">
    <!-- 副本校验 / 算例列表的问题先说清楚，再让用户求解 -->
    <el-alert
      v-for="issue in casesStore.issues"
      :key="issue"
      type="warning"
      :closable="false"
      show-icon
      :title="issue"
    />
    <el-alert v-if="casesStore.error" type="error" :closable="false" show-icon :title="casesStore.error" />

    <el-card shadow="never" class="submit-card">
      <template #header>提交求解</template>

      <el-form label-width="96px" :disabled="isRunning" @submit.prevent>
        <el-form-item label="算例">
          <el-select
            v-model="caseId"
            placeholder="选择算例"
            :loading="loadingCases"
            class="case-select"
            @change="onCaseChange"
          >
            <el-option
              v-for="c in casesStore.list"
              :key="c.case_id"
              :value="c.case_id"
              :label="`${c.name}（${c.case_id}）`"
            />
          </el-select>
          <span v-if="caseInfo" class="hint">
            {{ caseInfo.stations }} 站 · {{ caseInfo.length_km }} km · 交路 {{ caseInfo.routings }} 条 ·
            车底上限 {{ caseInfo.fleet }} 列
          </span>
        </el-form-item>

        <el-form-item label="高峰时段">
          <el-radio-group v-model="peak">
            <el-radio v-for="p in peakOptions" :key="p" :value="p">{{ peakLabel(p) }}</el-radio>
          </el-radio-group>
        </el-form-item>

        <ParamPanel
          v-model="options"
          :case-id="caseId"
          :peak="peak"
          :disabled="isRunning"
          :suggestion="epsSuggestion"
        />

        <el-form-item>
          <el-button type="primary" :disabled="!canRun" :loading="submitting" @click="onRun">
            {{ isRunning ? '求解中…' : '运行求解' }}
          </el-button>
          <span v-if="isRunning" class="hint">
            任务 {{ taskId }} 运行中，可以切到别的页面，回来会自动接上进度
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 运行进度卡：任务建立（非 idle）后出现 -->
    <el-card v-if="status !== 'idle'" shadow="never" class="wide-card">
      <template #header>
        <div class="progress-header">
          <span>运行进度</span>
          <span class="stage-text">当前阶段：{{ stage || '—' }}</span>
        </div>
      </template>

      <el-progress :percentage="progressPct" :status="progressStatus" :stroke-width="16" />

      <div ref="logBox" class="log-box">
        <div v-for="(line, i) in logLines" :key="i" class="log-line">{{ line }}</div>
        <div v-if="logLines.length === 0" class="log-empty">（等待任务日志…）</div>
      </div>
    </el-card>

    <!-- 完成卡：按结果状态给结论，完整指标在结果总览 -->
    <el-card v-if="status === 'done' && result" shadow="never" class="wide-card">
      <template #header>求解完成</template>
      <el-alert :type="resultStatus.tag" :closable="false" show-icon :title="resultStatus.label">
        <div v-if="resultStatus.note">{{ resultStatus.note }}</div>
        <div>
          目标值 {{ fmt(resultObjective, 5) }} · 求解耗时 {{ fmtSeconds(solveSeconds(result)) }}
          <span v-if="result.mode === 'eps' || result.eps_check"> · ε 模式</span>
        </div>
      </el-alert>
      <div class="actions">
        <el-button type="primary" @click="router.push('/results')">查看结果总览</el-button>
        <el-button @click="router.push('/viz')">运行可视化</el-button>
        <el-button @click="onReset">重新求解</el-button>
      </div>
    </el-card>

    <!-- 失败卡：后端的错误码和原文，不查错误码表 -->
    <el-card v-if="status === 'failed'" shadow="never" class="wide-card">
      <template #header>求解失败</template>
      <el-alert type="error" :closable="false" show-icon title="没有取得可用方案">
        <div v-if="error" class="error-line">
          <el-tag type="danger" effect="plain" size="small">{{ error.code }}</el-tag>
          <span>{{ error.message }}</span>
        </div>
      </el-alert>
      <div class="actions">
        <el-button @click="onReset">重新求解</el-button>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.solve-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.submit-card,
.wide-card {
  max-width: 960px;
}
.progress-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.stage-text {
  font-size: 13px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
/* 日志区：等宽字体 + 固定高度滚动，新日志由 watch 自动滚底 */
.log-box {
  margin-top: 14px;
  height: 220px;
  overflow-y: auto;
  padding: 8px 12px;
  border-radius: 4px;
  background: #111827;
  color: #d1d5db;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.7;
}
.log-line {
  white-space: pre-wrap;
  word-break: break-all;
}
.log-empty {
  color: #6b7280;
}
.actions {
  margin-top: 12px;
}
.error-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.case-select {
  width: 380px;
}
.hint {
  margin-left: 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
