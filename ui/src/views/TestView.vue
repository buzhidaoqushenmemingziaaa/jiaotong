<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { getBaseURL, toErrorBody } from '@/api/client'
import type { ConfigSchema } from '@/api/types'

// 自检项：逐个调用后端的元数据端点，验证「接口层 → proxy → 后端」链路是否通。
// 只测快端点；求解流程在求解页里验证。
type CheckItem = {
  name: string
  path: string
  status: 'pending' | 'running' | 'ok' | 'fail'
  detail: string
}

const baseURL = ref(getBaseURL())
const running = ref(false)
const checks = ref<CheckItem[]>([
  { name: '健康自检', path: 'GET /api/health', status: 'pending', detail: '' },
  { name: '算例列表', path: 'GET /api/cases', status: 'pending', detail: '' },
  { name: '参数定义', path: 'GET /api/describe_config', status: 'pending', detail: '' },
  { name: '错误码文案', path: 'GET /api/describe_errors', status: 'pending', detail: '' },
])

const schemas = ref<ConfigSchema | null>(null)
const errorMap = ref<Record<string, string>>({})
/** 错误码表是 {码: 文案}，转成数组给 el-table */
const errorRows = computed(() =>
  Object.entries(errorMap.value).map(([code, text]) => ({ code, text })),
)

function reset() {
  checks.value.forEach((c) => {
    c.status = 'pending'
    c.detail = ''
  })
  schemas.value = null
  errorMap.value = {}
}

async function run(name: string, fn: () => Promise<any>, summarize: (d: any) => string) {
  const item = checks.value.find((c) => c.name === name)!
  item.status = 'running'
  try {
    const res = await fn()
    item.status = 'ok'
    item.detail = summarize(res?.data)
  } catch (e: any) {
    item.status = 'fail'
    // 后端的错误原文（{error:{code,message}}），不自己编提示
    item.detail = toErrorBody(e).message
  }
}

async function runAll() {
  if (running.value) return
  running.value = true
  reset()
  baseURL.value = getBaseURL()
  const started = Date.now()

  await run('健康自检', () => api.health(), (d) =>
    d?.engine === 'available'
      ? `引擎可用 · 算例 ${d.cases} 个 · 任务 ${d.tasks} 个 · ${d.version}`
      : `引擎不可用：${d?.engine_error ?? '后端没有说明原因'}`,
  )
  await run('算例列表', () => api.cases(), (d) => {
    const arr = d?.cases || []
    return `共 ${arr.length} 个：${arr.map((x: any) => x.case_id).join(', ')}`
  })
  await run(
    '参数定义',
    () => api.schema(),
    (d) => {
      schemas.value = d
      const n = (d?.groups || []).reduce((s: number, g: any) => s + (g.fields?.length || 0), 0)
      return `${d?.groups?.length ?? 0} 组 · ${n} 个字段`
    },
  )
  await run('错误码文案', () => api.errors(), (d) => {
    errorMap.value = d?.errors || {}
    return `${Object.keys(errorMap.value).length} 条错误码`
  })

  running.value = false
  const passed = checks.value.filter((c) => c.status === 'ok').length
  if (passed === checks.value.length) {
    ElMessage.success(`全部通过（${Date.now() - started} ms）`)
  } else {
    ElMessage.warning(`通过 ${passed}/${checks.value.length}`)
  }
}

onMounted(() => {
  baseURL.value = getBaseURL()
  runAll()
})

const tagType = (s: CheckItem['status']) =>
  ({ pending: 'info', running: 'warning', ok: 'success', fail: 'danger' }[s] as any)
const tagText = (s: CheckItem['status']) =>
  ({ pending: '待运行', running: '运行中', ok: '通过', fail: '失败' }[s])
</script>

<template>
  <div class="test-page">
    <el-card shadow="never">
      <div class="bar">
        <div class="bar-left">
          <span class="label">当前 baseURL</span>
          <el-tag type="info" effect="plain">{{ baseURL || '(同源 / 走 Vite proxy)' }}</el-tag>
        </div>
        <el-button type="primary" :loading="running" @click="runAll">运行自检</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="mt">
      <el-table :data="checks" stripe>
        <el-table-column prop="name" label="检查项" width="160" />
        <el-table-column prop="path" label="端点" width="260">
          <template #default="{ row }">
            <code>{{ row.path }}</code>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="tagType(row.status)" size="small">{{ tagText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="detail" label="结果" />
      </el-table>
    </el-card>

    <el-card v-if="schemas" shadow="never" class="mt">
      <template #header>参数定义（describe_config 动态返回）</template>
      <el-collapse>
        <el-collapse-item
          v-for="g in schemas.groups"
          :key="g.id"
          :title="`${g.title}（${g.fields?.length || 0} 字段）`"
          :name="g.id"
        >
          <el-table :data="g.fields" size="small" stripe>
            <el-table-column prop="key" label="key" width="220" />
            <el-table-column prop="label" label="label" width="180" />
            <el-table-column prop="type" label="type" width="120" />
            <el-table-column prop="unit" label="unit" width="80" />
            <el-table-column label="必填" width="70">
              <template #default="{ row }">{{ row.required ? '是' : '否' }}</template>
            </el-table-column>
            <el-table-column label="可编辑" width="80">
              <template #default="{ row }">{{ row.editable ? '是' : '只读' }}</template>
            </el-table-column>
            <el-table-column prop="doc" label="说明" />
          </el-table>
        </el-collapse-item>
      </el-collapse>
    </el-card>

    <el-card v-if="Object.keys(errorMap).length" shadow="never" class="mt">
      <template #header>
        错误码文案（describe_errors）
        <span class="card-note">文案由后端提供；实际出错时页面以后端返回的 message 为准</span>
      </template>
      <el-table :data="errorRows" size="small" stripe>
        <el-table-column prop="code" label="错误码" width="120" />
        <el-table-column prop="text" label="文案" />
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.test-page {
  display: flex;
  flex-direction: column;
}
.mt {
  margin-top: 16px;
}
.bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.bar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}
.label {
  color: #606266;
  font-size: 14px;
}
code {
  font-family: Consolas, Monaco, monospace;
  color: #177cff;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
</style>
