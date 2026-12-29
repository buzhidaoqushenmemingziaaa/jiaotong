<script setup lang="ts">
/**
 * 参数说明页（只读）
 *
 * 原来这里是按 describe_config 自动生成的可编辑表单。真实后端上那条路走不通：
 * 没有配置校验接口、字段没有默认值、也没有接口能取到算例配置来预填。
 * 所以这一页改成「参数说明书」：
 *  - 字段的名称、类型、单位、说明全部来自后端 describe_config，不手抄。
 *  - 「当前取值」一列读的是前端打包的算例配置副本（src/data/cases）。
 *  - 能调的那几个参数在求解页的调参面板里。
 */
import { computed, onMounted, ref } from 'vue'
import { useCasesStore } from '@/stores/cases'
import { useMetaStore } from '@/stores/meta'
import { useSolveStore } from '@/stores/solve'
import { describeField, type ValueView } from '@/domain/describeValue'

const metaStore = useMetaStore()
const casesStore = useCasesStore()
const solveStore = useSolveStore()

const caseId = ref('')
/** 展开的分组 id；默认全展开 */
const openGroups = ref<string[]>([])

const cfg = computed(() => casesStore.configFor(caseId.value))
const fieldCount = computed(() => metaStore.schema.groups.reduce((s, g) => s + g.fields.length, 0))

function valueOf(key: string): ValueView {
  return describeField(cfg.value, key)
}

onMounted(async () => {
  await Promise.all([metaStore.loadSchema(), casesStore.load()])
  if (!openGroups.value.length) openGroups.value = metaStore.schema.groups.map((g) => g.id)
  // 默认看上次求解过的算例，没有就看第一个
  caseId.value =
    casesStore.list.find((c) => c.case_id === solveStore.caseId)?.case_id ?? casesStore.list[0]?.case_id ?? ''
})
</script>

<template>
  <div v-loading="metaStore.schema.groups.length === 0" class="config-view">
    <el-alert
      v-if="metaStore.schemaError"
      type="error"
      :closable="false"
      show-icon
      :title="`参数定义拉取失败：${metaStore.schemaError}`"
    />

    <el-alert
      v-else-if="fieldCount > 0"
      type="info"
      :closable="false"
      show-icon
      :title="`共 ${metaStore.schema.groups.length} 组、${fieldCount} 个字段，名称、类型和说明均由后端 describe_config 动态生成。本页只读；可调的参数在求解页。`"
    />

    <el-card v-if="casesStore.list.length" shadow="never">
      <span class="pick-label">查看哪个算例的取值</span>
      <el-select v-model="caseId" class="case-select">
        <el-option
          v-for="c in casesStore.list"
          :key="c.case_id"
          :value="c.case_id"
          :label="`${c.name}（${c.case_id}）`"
        />
      </el-select>
      <span v-if="!cfg" class="pick-note">前端没有打包这个算例的配置，取值无法显示。运行 npm run sync:cases</span>
      <span v-else class="pick-note">{{ cfg.meta.line_name }}</span>
    </el-card>

    <el-card shadow="never">
      <el-collapse v-model="openGroups" class="cfg-collapse">
        <el-collapse-item v-for="g in metaStore.schema.groups" :key="g.id" :name="g.id">
          <template #title>
            <span class="group-title">{{ g.title }}</span>
            <span class="group-count">{{ g.fields.length }} 项</span>
          </template>

          <el-table :data="g.fields" size="small" stripe>
            <el-table-column label="参数" min-width="180">
              <template #default="{ row }">
                <div>{{ row.label }}</div>
                <code class="key">{{ row.key }}</code>
              </template>
            </el-table-column>
            <el-table-column prop="type" label="类型" width="110" />
            <el-table-column label="单位" width="90">
              <template #default="{ row }">{{ row.unit || '—' }}</template>
            </el-table-column>
            <el-table-column label="必填" width="64" align="center">
              <template #default="{ row }">{{ row.required ? '是' : '否' }}</template>
            </el-table-column>
            <el-table-column :label="`当前取值（${caseId || '未选择算例'}）`" min-width="260">
              <template #default="{ row }">
                <el-tooltip
                  v-if="valueOf(row.key).full"
                  :content="valueOf(row.key).full"
                  placement="top"
                  popper-class="value-popper"
                >
                  <span class="value has-full">{{ valueOf(row.key).text }}</span>
                </el-tooltip>
                <span v-else class="value">{{ valueOf(row.key).text }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="doc" label="说明" min-width="220" />
          </el-table>
        </el-collapse-item>
      </el-collapse>

      <el-empty v-if="!metaStore.schemaError && fieldCount === 0" description="后端返回的参数定义为空" />
    </el-card>
  </div>
</template>

<style scoped>
.config-view {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
}

.pick-label {
  margin-right: 8px;
  font-size: 14px;
  color: #606266;
}
.case-select {
  width: 360px;
}
.pick-note {
  margin-left: 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.group-title {
  font-weight: 600;
  color: #303133;
}
.group-count {
  margin-left: 8px;
  font-size: 12px;
  font-weight: 400;
  color: #909399;
}

.key {
  font-family: Consolas, Monaco, monospace;
  font-size: 12px;
  color: #909399;
}
.value {
  font-size: 13px;
  word-break: break-all;
}
.value.has-full {
  color: #177cff;
  cursor: help;
}
</style>

<style>
/* 完整取值的悬浮层：等宽、限高可滚动（popper 挂在 body 下，不能用 scoped） */
.value-popper {
  max-width: 560px;
  max-height: 360px;
  overflow: auto;
  font-family: Consolas, Monaco, monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
}
</style>
