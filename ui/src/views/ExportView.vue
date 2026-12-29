<script setup lang="ts">
/**
 * 报告导出页
 *
 * 后端没有导出接口，这里的文件都由前端从当前求解结果生成：
 *  - 完整结果 JSON：后端 /api/result/{id} 的原样返回
 *  - 指标 CSV、时序 CSV、库存 CSV
 * word / pdf 版报告模板还没有做。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import { useSolveStore } from '@/stores/solve'
import { fmt, fmtSeconds } from '@/domain/format'
import { classifyResult, solveSeconds } from '@/domain/resultStatus'
import { download, exportStem, inventoryRows, kpiRows, timeseriesRows, toCsv } from '@/domain/exportCsv'

const router = useRouter()
const solveStore = useSolveStore()

const r = computed(() => solveStore.result)
const hasResult = computed(() => solveStore.status === 'done' && r.value !== null)
const statusView = computed(() => classifyResult(r.value))

interface ExportItem {
  key: string
  /** 文件名后缀 */
  suffix: string
  label: string
  desc: string
  mime: string
  build: () => string
}

const items = computed<ExportItem[]>(() => {
  const res = r.value
  if (!res) return []
  return [
    {
      key: 'json',
      suffix: 'result.json',
      label: '完整结果 JSON',
      desc: '后端 /api/result 的原样返回，含 timeseries、params_used、validate、messages 等',
      mime: 'application/json',
      build: () => JSON.stringify(res, null, 2),
    },
    {
      key: 'kpi',
      suffix: 'kpi.csv',
      label: '指标表 CSV',
      desc: '参考结算的目标值与五项成本、峰值时段各交路在线列数、求解器信息',
      mime: 'text/csv;charset=utf-8',
      build: () => toCsv(kpiRows(res)),
    },
    {
      key: 'ts',
      suffix: 'timeseries.csv',
      label: '时序 CSV',
      desc: '一行一个时段；列名用后端 timeseries 的键名，中括号里是交路 / 车场 / 区段编号。ε 结果没有断面客流列',
      mime: 'text/csv;charset=utf-8',
      build: () => toCsv(timeseriesRows(res)),
    },
    {
      key: 'inv',
      suffix: 'inventory.csv',
      label: '库存 CSV',
      desc: '每个车场的待班 b、准备中 P、整备中 E（列）',
      mime: 'text/csv;charset=utf-8',
      build: () => toCsv(inventoryRows(res)),
    },
  ]
})

function filename(it: ExportItem): string {
  return `${exportStem(r.value!)}_${it.suffix}`
}

function exportOne(it: ExportItem) {
  if (!r.value) return
  download(filename(it), it.build(), it.mime)
  ElMessage.success(`已导出 ${filename(it)}`)
}

function exportAll() {
  if (!r.value) return
  for (const it of items.value) download(filename(it), it.build(), it.mime)
  ElMessage.success(`已导出 ${items.value.length} 个文件`)
}
</script>

<template>
  <div class="export-view">
    <el-card v-if="!hasResult" shadow="never" class="empty-card">
      <el-empty :description="solveStore.status === 'running' ? '求解进行中，完成后才能导出' : '还没有可导出的求解结果'">
        <el-button type="primary" @click="router.push('/solve')">去求解</el-button>
      </el-empty>
    </el-card>

    <template v-else>
      <el-card shadow="never">
        <template #header>
          导出当前结果
          <el-button type="primary" :icon="Download" class="head-btn" @click="exportAll">全部导出</el-button>
        </template>
        <div class="summary-line">
          <el-tag :type="statusView.tag" size="small" effect="light">{{ statusView.label }}</el-tag>
          <span>
            {{ r?.case_id }} · {{ r?.peak }} · 目标值 {{ fmt(r?.reference_settlement?.objective, 5) }} ·
            求解耗时 {{ fmtSeconds(solveSeconds(r)) }}
          </span>
        </div>
        <div v-if="statusView.note" class="hint">{{ statusView.note }}</div>

        <el-table :data="items" size="small" class="table">
          <el-table-column label="文件" min-width="260">
            <template #default="{ row }"><code>{{ filename(row) }}</code></template>
          </el-table-column>
          <el-table-column prop="label" label="内容" width="140" />
          <el-table-column prop="desc" label="说明" min-width="320" />
          <el-table-column width="110" align="right">
            <template #default="{ row }">
              <el-button link type="primary" :icon="Download" @click="exportOne(row)">导出</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="后端没有导出接口，以上文件均由前端按当前结果生成；word / pdf 版报告还没有做。"
      />
    </template>
  </div>
</template>

<style scoped>
.export-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.empty-card {
  min-height: 40vh;
}
.head-btn {
  float: right;
  margin-top: -4px;
}
.summary-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.table {
  margin-top: 14px;
}
code {
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: #177cff;
}
</style>
