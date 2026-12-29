<script setup lang="ts">
/**
 * 线路资料页（只读）
 *
 * 后端没有线路建模接口，算例配置随交付包提供（06_配套文件/*.json），后端也不返回配置内容。
 * 这里展示的是前端打包的算例配置副本（npm run sync:cases 同步），和求解页下拉里的算例一一对应。
 * 字段缺失显示「未提供」，不补零；带下划线的说明键（_note）不展示。
 */
import { computed, onMounted, ref } from 'vue'
import { useCasesStore } from '@/stores/cases'
import { useSolveStore } from '@/stores/solve'
import { fmt, fmtInt, peakLabel } from '@/domain/format'
import { WEIGHT_LABELS } from '@/domain/solveOptions'
import type { CaseConfig } from '@/domain/caseConfig'

const casesStore = useCasesStore()
const solveStore = useSolveStore()
const caseId = ref('')

onMounted(async () => {
  if (!casesStore.list.length) await casesStore.load(true)
  if (caseId.value) return
  // 默认选中上次求解过的算例，没有就选第一个
  const last = solveStore.lastCaseId()
  const pick = casesStore.list.find((c) => c.case_id === last) ?? casesStore.list[0]
  if (pick) caseId.value = pick.case_id
})

const cfg = computed<CaseConfig | undefined>(() => casesStore.configFor(caseId.value))
const info = computed(() => casesStore.list.find((c) => c.case_id === caseId.value))

// ---------- 概况 ----------

const facts = computed(() => {
  const c = cfg.value
  if (!c) return []
  const m = c.meta ?? ({} as CaseConfig['meta'])
  const L = c.line
  return [
    { label: '线路', value: m.line_name || '未提供' },
    { label: '城市', value: m.city ?? '未提供' },
    { label: '车站数', value: fmtInt(L.stations?.length) },
    { label: '总里程', value: `${fmt(L.total_length_km, 2)} km` },
    { label: '列车类型', value: L.train_type ?? '未提供' },
    { label: '编组', value: fmtInt(L.cars_per_train) },
    { label: '定员', value: `${fmt(L.capacity_pax, 0)} 人/列` },
    { label: '最大载客量', value: `${fmt(L.capacity_max_pax, 0)} 人/列` },
    { label: '自动化等级', value: m.automation_level ?? '未提供' },
    { label: '配置版本', value: m.config_version ?? '未提供' },
    { label: '数据来源', value: `${m.data_provenance ?? '未提供'}；${m.station_source ?? '站名来源未提供'}` },
  ]
})

// ---------- 车站 ----------

const stationRows = computed(() => {
  const L = cfg.value?.line
  const names = L?.stations ?? []
  const len = L?.section_length_km ?? []
  const run = L?.run_time_min ?? []
  const dwell = L?.dwell_time_s ?? []
  let cum = 0
  return names.map((name, i) => {
    const row = {
      idx: i + 1,
      name,
      cumKm: cum,
      // 最后一站没有下游区间
      secKm: i < len.length ? len[i] : undefined,
      runMin: i < run.length ? run[i] : undefined,
      dwellS: dwell[i],
    }
    cum += len[i] ?? 0
    return row
  })
})

// ---------- 交路、折返站、车场 ----------

const routingRows = computed(() =>
  (cfg.value?.routings ?? []).map((r) => ({
    id: r.id,
    name: r.name ?? r.short_name,
    origin: r.origin_name ?? String(r.origin),
    terminus: r.terminus_name ?? String(r.terminus),
    stationCount: r.station_count,
    oneWayMin: r.run_time_min,
    cycleMin: r.cycle_time_min,
  })),
)

interface TurnbackDef {
  station?: number
  name?: string
  type?: string
  min_time_s?: number
  capacity_tph?: number
  tracks?: number
}
const turnbacks = computed<TurnbackDef[]>(() => (cfg.value?.turnbacks as TurnbackDef[] | undefined) ?? [])

const depotRows = computed(() =>
  (cfg.value?.depots ?? []).map((d) => ({
    id: d.id,
    name: d.name ?? '未提供',
    station: d.station_name ?? (d.station != null ? String(d.station) : '未提供'),
    tau: d.tau_steps ?? null,
    umax: d.u_max_tph,
    fleet: d.fleet_size,
  })),
)

// ---------- 运营场景 ----------

const scenarioFacts = computed(() => {
  const s = cfg.value?.scenario
  if (!s) return []
  return [
    { label: '决策周期', value: `${fmtInt(s.decision_period_min)} 分钟` },
    { label: '时段数', value: fmtInt(s.horizon_steps) },
    { label: '高峰', value: (s.peaks ?? []).map(peakLabel).join('，') },
    { label: '车底总数上限', value: `${fmtInt(s.max_fleet_total)} 列` },
    { label: '回段整备步数', value: fmtInt(s.reprep_steps) },
    { label: '拥挤下断点', value: fmt(s.crowding_rho_lower, 3) },
    { label: '拥挤上断点', value: fmt(s.crowding_rho_upper, 3) },
    {
      label: '成本权重',
      value: Object.entries(s.weights ?? {})
        .map(([k, v]) => `${WEIGHT_LABELS[k as keyof typeof WEIGHT_LABELS] ?? k} ${fmt(v, 2)}`)
        .join('，'),
    },
  ]
})

const peakRows = computed(() =>
  (cfg.value?.scenario?.peaks ?? []).map((p) => {
    const d = cfg.value?.demand?.peaks?.[p]
    const plan = (cfg.value?.scenario as Record<string, unknown> | undefined)?.target_peak_plan
    return {
      peak: p,
      flowTarget: d?.peak_section_flow_target,
      totalPax: d?.peak_total_pax_per_hour,
      direction: d?.direction,
      plan: plan && typeof plan === 'object' ? (plan as Record<string, unknown>)[p] : undefined,
    }
  }),
)

function planText(plan: unknown): string {
  if (!plan || typeof plan !== 'object') return '未提供'
  return Object.entries(plan as Record<string, unknown>).map(([k, v]) => `${k}×${fmtInt(v)}`).join('，')
}
</script>

<template>
  <div class="line-view">
    <el-alert
      type="info"
      :closable="false"
      show-icon
      title="后端没有线路建模接口。这里展示的是前端打包的算例配置副本，与求解页的算例一一对应；更新副本用 npm run sync:cases。"
    />

    <el-card shadow="never">
      <div class="bar">
        <span class="label">算例</span>
        <el-select v-model="caseId" class="case-select" placeholder="选择算例">
          <el-option v-for="c in casesStore.list" :key="c.case_id" :value="c.case_id" :label="`${c.name}（${c.case_id}）`" />
        </el-select>
        <span v-if="info" class="hint">
          {{ info.stations }} 站 · {{ info.length_km }} km · 交路 {{ info.routings }} 条 · 车底上限 {{ info.fleet }} 列
        </span>
      </div>
      <el-alert
        v-if="caseId && !cfg"
        type="warning"
        :closable="false"
        show-icon
        class="missing"
        :title="`前端没有打包算例 ${caseId} 的配置。运行 npm run sync:cases`"
      />
    </el-card>

    <template v-if="cfg">
      <el-card shadow="never">
        <template #header>概况</template>
        <el-descriptions :column="3" size="small" border>
          <el-descriptions-item v-for="f in facts" :key="f.label" :label="f.label">{{ f.value }}</el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-card shadow="never">
        <template #header>车站与区间</template>
        <el-table :data="stationRows" size="small" border stripe>
          <el-table-column prop="idx" label="序号" width="70" align="center" />
          <el-table-column prop="name" label="车站" min-width="120" />
          <el-table-column label="距起点（km）" width="130" align="right">
            <template #default="{ row }">{{ fmt(row.cumKm, 2) }}</template>
          </el-table-column>
          <el-table-column label="与下一站间距（km）" width="170" align="right">
            <template #default="{ row }">{{ fmt(row.secKm, 2) }}</template>
          </el-table-column>
          <el-table-column label="运行时分（min）" width="140" align="right">
            <template #default="{ row }">{{ fmt(row.runMin, 2) }}</template>
          </el-table-column>
          <el-table-column label="停站（s）" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.dwellS, 0) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-row :gutter="16">
        <el-col :span="14">
          <el-card shadow="never" class="full">
            <template #header>交路</template>
            <el-table :data="routingRows" size="small" border stripe>
              <el-table-column prop="id" label="交路" width="70" />
              <el-table-column prop="name" label="名称" min-width="100" />
              <el-table-column label="起点 → 终点" min-width="150">
                <template #default="{ row }">{{ row.origin }} → {{ row.terminus }}</template>
              </el-table-column>
              <el-table-column label="站数" width="70" align="right">
                <template #default="{ row }">{{ fmtInt(row.stationCount) }}</template>
              </el-table-column>
              <el-table-column label="单程（min）" width="110" align="right">
                <template #default="{ row }">{{ fmt(row.oneWayMin, 1) }}</template>
              </el-table-column>
              <el-table-column label="周期（min）" width="110" align="right">
                <template #default="{ row }">{{ fmt(row.cycleMin, 1) }}</template>
              </el-table-column>
            </el-table>
          </el-card>
        </el-col>
        <el-col :span="10">
          <el-card shadow="never" class="full">
            <template #header>车场</template>
            <el-table :data="depotRows" size="small" border stripe>
              <el-table-column prop="id" label="车场" width="70" />
              <el-table-column prop="name" label="名称" min-width="110" />
              <el-table-column prop="station" label="所在站" min-width="90" />
              <el-table-column label="出库提前期（步）" width="130" align="right">
                <template #default="{ row }">{{ row.tau === null ? '未设定' : fmtInt(row.tau) }}</template>
              </el-table-column>
              <el-table-column label="出段能力（列/h）" width="130" align="right">
                <template #default="{ row }">{{ fmtInt(row.umax) }}</template>
              </el-table-column>
              <el-table-column label="配属（列）" width="100" align="right">
                <template #default="{ row }">{{ fmtInt(row.fleet) }}</template>
              </el-table-column>
            </el-table>
          </el-card>
        </el-col>
      </el-row>

      <el-card v-if="turnbacks.length" shadow="never">
        <template #header>折返站</template>
        <el-table :data="turnbacks" size="small" border stripe>
          <el-table-column label="车站" min-width="120">
            <template #default="{ row }">{{ row.station }} {{ row.name }}</template>
          </el-table-column>
          <el-table-column prop="type" label="折返方式" width="110" />
          <el-table-column label="最小折返时间（s）" width="160" align="right">
            <template #default="{ row }">{{ fmt(row.min_time_s, 0) }}</template>
          </el-table-column>
          <el-table-column label="折返能力（列/h）" width="150" align="right">
            <template #default="{ row }">{{ fmt(row.capacity_tph, 1) }}</template>
          </el-table-column>
          <el-table-column label="折返线数量" width="120" align="right">
            <template #default="{ row }">{{ fmtInt(row.tracks) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-row :gutter="16">
        <el-col :span="12">
          <el-card shadow="never" class="full">
            <template #header>运营场景</template>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item v-for="f in scenarioFacts" :key="f.label" :label="f.label">{{ f.value }}</el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
        <el-col :span="12">
          <el-card shadow="never" class="full">
            <template #header>
              各高峰
              <span class="card-note">参考高峰开行方案是配置里的校验基线，不是求解结果</span>
            </template>
            <el-table :data="peakRows" size="small" border>
              <el-table-column label="高峰" width="100">
                <template #default="{ row }">{{ peakLabel(row.peak) }}</template>
              </el-table-column>
              <el-table-column label="高峰断面客流（人/h）" width="170" align="right">
                <template #default="{ row }">{{ fmt(row.flowTarget, 0) }}</template>
              </el-table-column>
              <el-table-column label="高峰总客流（人/h）" width="160" align="right">
                <template #default="{ row }">{{ fmt(row.totalPax, 0) }}</template>
              </el-table-column>
              <el-table-column label="方向" width="90">
                <template #default="{ row }">{{ row.direction ?? '未提供' }}</template>
              </el-table-column>
              <el-table-column label="参考高峰开行方案（交路×在线列数）" min-width="190">
                <template #default="{ row }">{{ planText(row.plan) }}</template>
              </el-table-column>
            </el-table>
          </el-card>
        </el-col>
      </el-row>
    </template>
  </div>
</template>

<style scoped>
.line-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.bar {
  display: flex;
  align-items: center;
  gap: 12px;
}
.label {
  font-size: 14px;
  color: #606266;
}
.case-select {
  width: 380px;
}
.hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.missing {
  margin-top: 12px;
}
.full {
  height: 100%;
}
.card-note {
  margin-left: 8px;
  font-size: 12px;
  font-weight: normal;
  color: var(--el-text-color-secondary);
}
</style>
