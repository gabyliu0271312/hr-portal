<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { PerformanceDistributionTips, PerformanceMemberFilters, PerformanceReviewMemberContext, PerformanceReviewNode } from '@/api/performance'
import { performanceFilterPresetApi } from '@/api/performance'
import { performanceCalibrationApi, calibrationReviewNode, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import { distributionTrace } from '@/api/client'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { providePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'
import UiButton from '@/components/ui/UiButton.vue'
import ProjectMemberListPanel from '../ProjectMemberListPanel.vue'
import PerformanceDistributionTipsPanel from '../PerformanceDistributionTips.vue'
import PerformanceLineTabs from '../PerformanceLineTabs.vue'
import PerformanceLoadingIndicator from '../PerformanceLoadingIndicator.vue'
import CalibrationScopeLink from './CalibrationScopeLink.vue'
import CalibrationTaskCompletion from './CalibrationTaskCompletion.vue'
import CalibrationContentSurface from './CalibrationContentSurface.vue'
import CalibrationState from './CalibrationState.vue'
const props = defineProps<{ scope: PerformanceCalibrationTaskScope; cycleId: number; tab: string }>()
const emit = defineEmits<{
  'update:tab': [value: string]
  completed: []
  busy: [value: boolean]
  'open-member': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext }]
  'remind-evaluate': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext; pendingCount: number }]
}>()
const tips = ref<PerformanceDistributionTips | null>(null), tipsLoading = ref(false), tipsError = ref(''), memberVersion = ref(0)
let sequence = 0
const node = computed(() => calibrationReviewNode(props.scope))
const provider = computed(() => { const scopes = [props.scope], cycleId = props.cycleId; return (query: Parameters<typeof performanceCalibrationApi.scopeMembers>[2]) => performanceCalibrationApi.scopeMembers(scopes, cycleId, query) })
const filterOptionsProvider = computed(() => { const scopes = [props.scope], cycleId = props.cycleId; return (key?: string, keyword?: string) => performanceCalibrationApi.scopeFilterOptions(scopes, cycleId, key, keyword) })
const filterScopeKey = computed(() => JSON.stringify([props.cycleId, props.scope.project_id, props.scope.node_id, props.scope.phase_id, props.scope.scope_key, employeeSwitchEpoch.value]))
providePerformanceFilterPreparation(() => props.cycleId ? filterScopeKey.value : null, () => filterOptionsProvider.value)
const filters = ref<PerformanceMemberFilters>({ logic: 'and', conditions: [] })
function setFilters(value: PerformanceMemberFilters) { filters.value = value }
watch(filterScopeKey, () => { filters.value = { logic: 'and', conditions: [] } })
const presetProvider = computed(() => {
  const scope = { cycle_id: props.cycleId, source: 'calibration' as const, scope_keys: JSON.stringify([props.scope.scope_key]) }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, value: PerformanceMemberFilters) => performanceFilterPresetApi.save(scope, name, value),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
})
const tabs = [{ key: 'members', label: '成员列表' }, { key: 'matrix', label: '矩阵分析' }, { key: 'report', label: '统计报表' }]
const traceDistribution = distributionTrace()
async function loadTips(retry = false) {
  const request = ++sequence, scope = props.scope
  tips.value = null; tipsError.value = ''; tipsLoading.value = true
  try { const result = await traceDistribution(() => performanceCalibrationApi.distribution(scope), () => request !== sequence, retry === true); if (request === sequence) tips.value = result }
  catch (cause: any) { if (request === sequence) tipsError.value = cause?.response?.status === 403 ? '无权查看当前任务的分布。' : '分布提示加载失败，请重试。' }
  finally { if (request === sequence) tipsLoading.value = false }
}
function completed() { ++memberVersion.value; loadTips(); emit('completed') }
watch(filterScopeKey, () => loadTips(), { immediate: true })
onBeforeUnmount(() => { ++sequence })
</script>
<template>
  <CalibrationContentSurface class="calibration-scope-content">
    <template #heading><header class="calibration-scope-content__header">
      <div><h1><span>校准 {{ scope.task_number }}：</span><CalibrationScopeLink :scope="scope" snapshot /><span v-if="scope.status === 'completed'"> 已校准</span></h1>
        <p class="calibration-scope-content__pending">待校准：{{ scope.status === 'completed' ? 0 : scope.member_count }} 人</p>
      </div>
      <CalibrationTaskCompletion :scope="scope" :distribution-tips="tips" @completed="completed" @busy="emit('busy', $event)" @refresh-distribution="loadTips" />
    </header></template>
    <p v-if="scope.read_only" class="calibration-scope-content__notice">当前任务只读，不能完成校准。</p>
    <PerformanceLoadingIndicator v-if="tipsLoading" label="正在加载分布提示" />
    <p v-else-if="tipsError" role="alert">{{ tipsError }} <UiButton variant="text" @click="loadTips(true)">重试</UiButton></p>
    <PerformanceDistributionTipsPanel v-else :tips="tips" />
    <PerformanceLineTabs :model-value="tab" :tabs="tabs" flush sticky embedded @update:model-value="emit('update:tab', $event)">
      <ProjectMemberListPanel v-if="tab === 'members'" :key="`${scope.scope_key}:${memberVersion}`" stable-loading variant="embedded" member-picker v-model:filters="filters" :project-id="scope.project_id" :show-export="false" :readonly="scope.read_only" :review-context="{ nodeId: scope.node_id, state: 'all', phaseId: scope.phase_id }" :provider="provider" :cycle-id="cycleId" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="presetProvider" :preference-scope="{ cycle_ref: cycleId, scene: 'evaluation', project_id: scope.project_id, node_id: scope.node_id, role_key: 'assessment.calibrator' }" @select-member="emit('open-member', { node, member: $event })" @remind-evaluate="emit('remind-evaluate', { node, ...$event })">
        <template #empty><CalibrationState /></template>
      </ProjectMemberListPanel>
      <template v-else-if="tab === 'matrix'"><slot v-if="$slots.matrix" name="matrix" :scope="scope" :filters="filters" :set-filters="setFilters" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="presetProvider" /><p v-else role="status">矩阵分析尚未接入当前校准任务。</p></template>
      <template v-else-if="tab === 'report'"><slot v-if="$slots.report" name="report" :scope="scope" :filters="filters" :set-filters="setFilters" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="presetProvider" /><p v-else role="status">统计报表尚未接入当前校准任务。</p></template>
    </PerformanceLineTabs>
  </CalibrationContentSurface>
</template>
<style scoped>
.calibration-scope-content__header { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: var(--spacing-4); padding: var(--performance-calibration-content-inset); }
h1 { display: flex; align-items: center; min-width: 0; max-width: 100%; flex: 1; margin: 0; font-size: var(--font-size-xl); line-height: var(--performance-page-title-line-height); }
h1 > span { flex: none; }
.calibration-scope-content__notice { color: var(--color-text-secondary); }
.calibration-scope-content__pending { margin: 0; color: var(--color-text-tertiary); font-size: var(--font-size-xs); }
</style>
