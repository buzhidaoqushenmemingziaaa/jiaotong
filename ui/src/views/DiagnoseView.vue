<script setup lang="ts">
/**
 * 诊断与帮助页
 *
 * 把排查前后端联调问题时要看的东西放在一起，全部是后端或本地副本的真实状态，不做推测性的「瓶颈定位」：
 *  1. 后端连接：/api/health 的原始结果，可以换后端地址重新连。
 *  2. 算例副本校验：前端打包的算例配置副本和 /api/cases 对不对得上。
 *  3. 最近一次求解：状态、失败原因、配置校验（V1-V8）、后端消息。
 *  4. 错误码表：/api/describe_errors 原样列出。它和后端的实际用法并不一致，出错时以后端返回的 message 为准。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Check, Close, Refresh } from '@element-plus/icons-vue'
import { useAppStore } from '@/stores/app'
import { useCasesStore } from '@/stores/cases'
import { useMetaStore } from '@/stores/meta'
import { useSolveStore } from '@/stores/solve'
import { getBaseURL } from '@/api/client'
import { fmt, fmtSeconds } from '@/domain/format'
import { classifyResult, solveSeconds } from '@/domain/resultStatus'

const router = useRouter()
const app = useAppStore()
const casesStore = useCasesStore()
const metaStore = useMetaStore()
const solveStore = useSolveStore()

// ---------- 后端连接 ----------

const newBase = ref('')
const checking = ref(false)

const healthRows = computed(() => {
  const h = app.health
  if (!h) return []
  return [
    { label: 'ok', value: String(h.ok) },
    { label: '引擎', value: h.engine === 'available' ? '可用（available）' : `不可用：${h.engine_error ?? '后端没有说明原因'}` },
    { label: '算例数', value: String(h.cases) },
    { label: '后端内存中的任务数', value: String(h.tasks) },
    { label: '后端版本', value: h.version },
    { label: '后端应答时间', value: h.time },
  ]
})

async function recheck() {
  checking.value = true
  try {
    await Promise.all([app.checkHealth(), casesStore.load(true)])
  } finally {
    checking.value = false
  }
}

/** 换后端地址：清掉旧后端的算例列表和错误码表，再重新连 */
async function applyBase() {
  const base = newBase.value.trim().replace(/\/+$/, '')
  casesStore.list = []
  metaStore.errorMap = {}
  app.switchBackend(base)
  await casesStore.load(true)
  metaStore.loadErrors(true)
}

// ---------- 算例副本 ----------

interface CaseRow {
  case_id: string
  name: string
  file: string
  peaks: string
  stations: number
  length_km: number
  fleet: number
  routings: number
  /** 前端是否打包了这个算例的配置副本 */
  local: '有' | '无'
  error?: string
}
const caseRows = computed<CaseRow[]>(() =>
  casesStore.list.map((c) => ({
    ...c,
    peaks: c.peaks.join('、'),
    local: casesStore.configFor(c.case_id) ? '有' : '无',
  })),
)
const localOnly = computed(() => {
  const remote = new Set(casesStore.list.map((c) => c.case_id))
  return casesStore.localCaseIds.filter((id) => !remote.has(id))
})

// ---------- 最近一次求解 ----------

const last = computed(() => solveStore.result)
const statusView = computed(() => classifyResult(last.value))
const validateItems = computed(() => {
  const items = last.value?.validate?.items
  return Array.isArray(items) ? items : []
})
const requestText = computed(() =>
  solveStore.request ? JSON.stringify(solveStore.request, null, 1) : '',
)

// ---------- 错误码表 ----------

const errorRows = computed(() =>
  Object.entries(metaStore.errorMap).map(([code, text]) => ({ code, text })),
)

onMounted(() => {
  newBase.value = app.baseURL
  if (!metaStore.errorMap || !Object.keys(metaStore.errorMap).length) metaStore.loadErrors()
  casesStore.load()
})
</script>

<template>
  <div class="diag-view">
    <!-- 1. 后端连接 -->
    <el-card shadow="never">
      <template #header>
        后端连接
        <el-tag :type="app.online ? 'success' : 'danger'" size="small" effect="dark" class="head-tag">
          {{ app.online ? '正常' : '未连接' }}
        </el-tag>
      </template>

      <el-alert v-if="app.lastError" type="error" :closable="false" show-icon :title="app.lastError" class="mb" />

      <el-descriptions v-if="healthRows.length" :column="2" size="small" border class="mb">
        <el-descriptions-item v-for="row in healthRows" :key="row.label" :label="row.label">{{ row.value }}</el-descriptions-item>
      </el-descriptions>

      <div class="bar">
        <span class="label">当前后端地址</span>
        <el-tag type="info" effect="plain">{{ app.baseURL || '（同源，开发时走 Vite 代理）' }}</el-tag>
        <el-button :icon="Refresh" :loading="checking" @click="recheck">重新检测</el-button>
      </div>
      <div class="bar">
        <span class="label">换后端</span>
        <el-input v-model="newBase" class="base-input" placeholder="如 http://127.0.0.1:8017，留空表示同源" @keyup.enter="applyBase" />
        <el-button type="primary" @click="applyBase">切换并重连</el-button>
        <span class="hint">填后端根地址，不要带 /api</span>
      </div>
    </el-card>

    <!-- 2. 算例副本校验 -->
    <el-card shadow="never">
      <template #header>
        算例副本校验
        <span class="card-note">后端 /api/cases 的算例 ↔ 前端打包的配置副本（src/data/cases）</span>
      </template>
      <el-alert v-if="casesStore.error" type="error" :closable="false" show-icon :title="casesStore.error" class="mb" />
      <el-alert v-for="issue in casesStore.issues" :key="issue" type="warning" :closable="false" show-icon :title="issue" class="mb" />
      <el-alert
        v-for="id in localOnly"
        :key="id"
        type="warning"
        :closable="false"
        show-icon
        class="mb"
        :title="`${id}：前端打包了这个算例的配置，但后端当前没有提供这个算例。`"
      />
      <el-table :data="caseRows" size="small" border>
        <el-table-column prop="case_id" label="case_id" width="150" />
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column prop="peaks" label="高峰" width="120" />
        <el-table-column prop="stations" label="站数" width="70" align="right" />
        <el-table-column prop="length_km" label="里程（km）" width="110" align="right" />
        <el-table-column prop="routings" label="交路" width="70" align="right" />
        <el-table-column prop="fleet" label="车底上限" width="90" align="right" />
        <el-table-column label="前端副本" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.local === '有' ? 'success' : 'danger'" size="small" effect="plain">{{ row.local }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="文件" min-width="200">
          <template #default="{ row }">{{ row.error ?? row.file }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 3. 最近一次求解 -->
    <el-card shadow="never">
      <template #header>
        最近一次求解
        <el-button link type="primary" class="head-link" @click="router.push('/solve')">去求解页</el-button>
      </template>

      <template v-if="solveStore.status === 'running'">
        <div>任务 {{ solveStore.taskId }} 运行中：{{ Math.round(solveStore.progress) }}% · {{ solveStore.stage || '等待后端进度' }}</div>
      </template>

      <template v-else-if="solveStore.status === 'failed'">
        <div class="error-line">
          <el-tag type="danger" effect="plain" size="small">{{ solveStore.error?.code ?? '—' }}</el-tag>
          <span>{{ solveStore.error?.message ?? '没有取得可用方案' }}</span>
        </div>
        <pre v-if="requestText" class="code">{{ requestText }}</pre>
      </template>

      <template v-else-if="last">
        <div class="summary-line">
          <el-tag :type="statusView.tag" size="small" effect="light">{{ statusView.label }}</el-tag>
          <span>
            {{ last.case_id }} · {{ last.peak }} · 目标值 {{ fmt(last.reference_settlement?.objective, 5) }} ·
            求解耗时 {{ fmtSeconds(solveSeconds(last)) }}
          </span>
        </div>
        <div v-if="statusView.note" class="hint">{{ statusView.note }}</div>

        <div class="sub-title">配置校验（后端 validate）</div>
        <el-table v-if="validateItems.length" :data="validateItems" size="small" border>
          <el-table-column label="状态" width="70" align="center">
            <template #default="{ row }">
              <el-icon :color="row.pass ? '#22c55e' : '#ef4444'"><Check v-if="row.pass" /><Close v-else /></el-icon>
            </template>
          </el-table-column>
          <el-table-column prop="code" label="码" width="80" />
          <el-table-column prop="name" label="检查项" min-width="180" />
          <el-table-column label="详情" min-width="160">
            <template #default="{ row }">{{ row.detail || '—' }}</template>
          </el-table-column>
        </el-table>
        <div v-else class="hint">本次结果未提供（ε 模式的结果不带 validate）</div>

        <template v-if="last.messages?.length">
          <div class="sub-title">后端消息</div>
          <ul class="messages">
            <li v-for="(m, i) in last.messages" :key="i">{{ m }}</li>
          </ul>
        </template>
      </template>

      <div v-else class="hint">还没有求解过，或后端重启后任务已丢失。</div>
    </el-card>

    <!-- 4. 错误码表 -->
    <el-card shadow="never">
      <template #header>
        错误码表
        <span class="card-note">来自后端 /api/describe_errors；和后端的实际用法有出入，出错时以后端返回的 message 为准</span>
      </template>
      <el-alert v-if="metaStore.errorsError" type="error" :closable="false" show-icon :title="metaStore.errorsError" />
      <el-table v-else :data="errorRows" size="small" border>
        <el-table-column prop="code" label="错误码" width="120" />
        <el-table-column prop="text" label="文案" />
      </el-table>
    </el-card>

    <!-- 5. 使用说明 -->
    <el-card shadow="never">
      <template #header>使用说明</template>
      <ul class="messages">
        <li>求解是异步任务：提交后在后端排队执行，页面轮询进度，完成后取结果。离开求解页任务照跑，回来会自动接上。</li>
        <li>任务和结果只保存在后端内存里，后端重启后会丢失；页面刷新不会丢，刷新后会按任务号把结果取回来。</li>
        <li>方案对比和敏感性分析是同步接口：后端算完所有方案才返回，期间页面要一直开着，所以限制了方案数和扫描点数。</li>
        <li>正式算例在本机求解较慢，单个子问题约 1 到 2 分钟；注入预测误差要解 2 次，ε 模式最多解 5 次。</li>
        <li>ε 模式由 A 的参考实现求解，结果里没有断面客流和发车频率，也没有配置校验。</li>
      </ul>
    </el-card>
  </div>
</template>

<style scoped>
.diag-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.mb {
  margin-bottom: 12px;
}
.bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.label {
  font-size: 14px;
  color: #606266;
}
.base-input {
  width: 380px;
}
.hint {
  font-size: 12px;
  line-height: 1.8;
  color: var(--el-text-color-secondary);
}
.head-tag,
.head-link {
  margin-left: 8px;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
.error-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.summary-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.code {
  margin: 10px 0 0;
  padding: 10px 12px;
  max-width: 520px;
  background: #111827;
  color: #d1d5db;
  border-radius: 4px;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.6;
  overflow: auto;
}
.sub-title {
  margin: 14px 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.messages {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.9;
}
</style>
