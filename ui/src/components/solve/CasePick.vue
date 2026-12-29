<script setup lang="ts">
/**
 * 「算例 + 高峰」选择器：对比页、敏感性页共用。
 * 算例列表来自 /api/cases，高峰选项跟着算例走；默认选中上一次求解过的算例。
 * 放在父页面的 el-form 里使用，自己不带 el-form。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useCasesStore } from '@/stores/cases'
import { useSolveStore } from '@/stores/solve'
import { peakLabel } from '@/domain/format'

const caseId = defineModel<string>('caseId', { required: true })
const peak = defineModel<string>('peak', { required: true })

const casesStore = useCasesStore()
const solveStore = useSolveStore()
const loading = ref(false)

const caseInfo = computed(() => casesStore.list.find((c) => c.case_id === caseId.value))
const peaks = computed(() => caseInfo.value?.peaks ?? [])

// 换算例后，当前高峰不在新算例的列表里就换成它的第一个高峰
watch(caseId, (id) => {
  const ps = casesStore.list.find((c) => c.case_id === id)?.peaks ?? []
  if (!ps.includes(peak.value)) peak.value = ps[0] ?? ''
})

onMounted(async () => {
  if (!casesStore.list.length) {
    loading.value = true
    try {
      await casesStore.load(true)
    } finally {
      loading.value = false
    }
  }
  if (caseId.value && casesStore.list.some((c) => c.case_id === caseId.value)) return
  const pick =
    casesStore.list.find((c) => c.case_id === solveStore.request?.case) ?? casesStore.list[0]
  caseId.value = pick?.case_id ?? ''
  peak.value = pick?.peaks?.[0] ?? ''
})
</script>

<template>
  <el-form-item label="算例">
    <el-select v-model="caseId" :loading="loading" class="case-select" placeholder="选择算例">
      <el-option
        v-for="c in casesStore.list"
        :key="c.case_id"
        :value="c.case_id"
        :label="`${c.name}（${c.case_id}）`"
      />
    </el-select>
  </el-form-item>
  <el-form-item label="高峰时段">
    <el-radio-group v-model="peak">
      <el-radio v-for="p in peaks" :key="p" :value="p">{{ peakLabel(p) }}</el-radio>
    </el-radio-group>
  </el-form-item>
</template>

<style scoped>
.case-select {
  width: 360px;
}
</style>
