<template>
  <section class="calibration-scope-analysis">
    <ProjectPerformanceMatrix v-if="tab === 'matrix'" :key="scopeKey" v-model:filters="filters" stable-loading embedded :project-id="projectId" :cycle-id="cycleId" :scope-key="contextKey" :provider="matrixProvider" :people-provider="matrixPeopleProvider" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" @open-member="openMember" />
    <ProjectStatisticsReportPanel v-else :key="scopeKey" v-model:filters="filters" :cache-scope="`calibration:${contextKey}`" stable-loading embedded hide-empty-rows :cycle-id="cycleId" :provider="statisticsProvider" :comparison-provider="comparisonProvider" :people-provider="reportPeopleProvider" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" :allow-examples="false" :allow-comments="false" @open-member="openMember" />
    <p v-if="memberError" role="alert">{{ memberError }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import type { MatrixPeopleSelection, PeoplePageQuery, PerformanceMemberFilters, PerformanceReviewMemberContext, PerformanceReviewNode } from '@/api/performance'
import { performanceCalibrationApi, type CalibrationAnalysisScope, type CalibrationMember } from '@/api/performanceCalibration'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import ProjectPerformanceMatrix from '../ProjectPerformanceMatrix.vue'
import ProjectStatisticsReportPanel from '../ProjectStatisticsReportPanel.vue'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from '../performanceFilterTypes'
import { providePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'
import type { ProjectReportComparisonProvider, ProjectReportProvider } from '../projectStatisticsReport'

const props = defineProps<{ scope?: CalibrationAnalysisScope; scopes?: CalibrationAnalysisScope[]; cycleId: number; tab: 'matrix' | 'report'; filterOptionsProvider?: PerformanceFilterOptionsProvider; filterPresetProvider?: PerformanceFilterPresetProvider }>()
const emit = defineEmits<{ 'open-member': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext }] }>()
const scopes = computed(() => props.scopes ?? (props.scope ? [props.scope] : []))
const projectId = computed(() => props.scopes ? 0 : props.scope?.project_id ?? 0)
const pinia = getActivePinia()
const projectContext = pinia && usePerformanceProjectContextStore(pinia)
const scopeKey = computed(() => JSON.stringify([props.cycleId, employeeSwitchEpoch.value, scopes.value.map(({ project_id, node_id, phase_id, scope_key }) => [project_id, node_id, phase_id, scope_key])]))
const filters = defineModel<PerformanceMemberFilters>('filters', { default: () => ({ logic: 'and', conditions: [] }) })
const memberError = ref('')
const contextKey = computed(() => JSON.stringify([scopeKey.value, filters.value, projectContext?.cacheVersion, projectContext?.teamReviewVersion]))
const requestContext = computed(() => ({ scopes: scopes.value.map(scope => ({ ...scope })), cycleId: props.cycleId, filters: { logic: filters.value.logic, conditions: filters.value.conditions.map(condition => ({ ...condition, values: [...condition.values] })) }, key: contextKey.value }))
const matrixProvider = computed(() => {
  const context = requestContext.value
  return (indicatorKey?: string) => {
    const load = () => performanceCalibrationApi.scopeMatrix(context.scopes, context.cycleId, indicatorKey, context.filters)
    return projectContext ? projectContext.loadTeamReview(['calibration', context.key, 'matrix', indicatorKey], load) : load()
  }
})
const matrixPeopleProvider = computed(() => {
  const context = requestContext.value
  return ({ indicatorKey, ...selection }: MatrixPeopleSelection, query: PeoplePageQuery) => performanceCalibrationApi.scopeMatrixPeople(context.scopes, context.cycleId, selection, query, indicatorKey, context.filters)
})
const statisticsProvider = computed((): ProjectReportProvider => {
  const context = requestContext.value
  return async ({ dimension = 'department', indicatorKey }) => {
    const report = await performanceCalibrationApi.scopeStatistics(context.scopes, context.cycleId, dimension, indicatorKey, context.filters)
    return { ...report, ratings: report.ratings.map(rating => ({ ...rating, color: rating.color ?? undefined })) }
  }
})
const comparisonProvider = computed((): ProjectReportComparisonProvider => {
  const context = requestContext.value
  return async query => {
    const report = await performanceCalibrationApi.scopeComparison(context.scopes, context.cycleId, query, context.filters)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})
const reportPeopleProvider = computed(() => {
  const context = requestContext.value
  return (selection: Parameters<typeof performanceCalibrationApi.scopeReportPeople>[2], query: PeoplePageQuery) => performanceCalibrationApi.scopeReportPeople(context.scopes, context.cycleId, selection, query, context.filters)
})
const filterOptionsProvider = computed(() => {
  if (props.filterOptionsProvider) return props.filterOptionsProvider
  const selectedScopes = scopes.value, cycleId = props.cycleId
  return (key?: string, keyword?: string) => performanceCalibrationApi.scopeFilterOptions(selectedScopes, cycleId, key, keyword)
})
if (!props.filterOptionsProvider) providePerformanceFilterPreparation(() => props.cycleId && scopes.value.length ? scopeKey.value : null, () => filterOptionsProvider.value)
let memberRequest = 0
async function openMember(selected: Partial<CalibrationAnalysisScope> & { employee_no: string; task_id?: number | null; can_view_detail?: boolean }) {
  const context = requestContext.value, request = ++memberRequest
  memberError.value = ''
  if (!selected.can_view_detail || !selected.employee_no) return
  const scope = context.scopes.find(scope => scope.project_id === selected.project_id && scope.scope_key === selected.scope_key && scope.node_id === selected.node_id && scope.phase_id === selected.phase_id)
  const unavailable = '当前成员暂无可查看的校准任务，请刷新后重试'
  if (!scope || !selected.task_id || selected.task_id < 1) { memberError.value = unavailable; return }
  try {
    const result = await performanceCalibrationApi.scopeMembers([scope], context.cycleId, { employeeNo: selected.employee_no, page: 1, pageSize: 1, filters: context.filters })
    if (request !== memberRequest || context.key !== contextKey.value) return
    const member = result.items[0] as CalibrationMember | undefined
    if (result.total === 1 && member?.can_view_detail && member.employee_no === selected.employee_no && member.task_id === selected.task_id && member.project_id === scope.project_id && member.node_id === scope.node_id && member.phase_id === scope.phase_id && member.scope_key === scope.scope_key) {
      emit('open-member', { node: { ...scope, node_name: '绩效校准', node_type: 'calibration', task_kind: 'calibration', executor_label: '校准人', status: 'pending', start_at: null, end_at: null, action_url: '' }, member })
      return
    }
    memberError.value = unavailable
  } catch {
    if (request === memberRequest && context.key === contextKey.value) memberError.value = '校准成员详情加载失败，请重试'
  }
}
watch([contextKey, () => props.tab], () => { memberRequest++; memberError.value = '' }, { flush: 'sync' })
watch(scopeKey, () => { if (!props.filterOptionsProvider) filters.value = { logic: 'and', conditions: [] } }, { flush: 'sync' })
onBeforeUnmount(() => { memberRequest++ })
</script>

<style scoped>
.calibration-scope-analysis { min-width: 0; }
</style>
