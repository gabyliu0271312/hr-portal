<template>
  <section class="calibration-scope-analysis">
    <template v-if="tab === 'matrix'">
      <label v-if="indicators.length > 1" class="analysis-indicator">评估维度
        <PerformanceSearchSelect :model-value="activeIndicator ?? null" :options="indicators.map(indicator => ({ value: indicator.key, label: indicator.label }))" selection-style="plain" aria-label="校准矩阵评估维度" @update:model-value="selectIndicator" />
      </label>
      <ProjectPerformanceMatrix :key="scopeKey" v-model:filters="filters" stable-loading embedded :project-id="projectId" :cycle-id="cycleId" :scope-key="contextKey" :provider="matrixProvider" :people-provider="matrixPeopleProvider" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" @open-member="openMember" />
    </template>
    <ProjectStatisticsReportPanel v-else :key="scopeKey" v-model:filters="filters" :cache-scope="`calibration:${contextKey}`" stable-loading embedded :cycle-id="cycleId" :provider="statisticsProvider" :comparison-provider="comparisonProvider" :people-provider="reportPeopleProvider" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" :allow-examples="false" :allow-comments="false" @open-member="openMember" />
    <p v-if="memberError" role="alert">{{ memberError }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import type { PeoplePageQuery, PerformanceMemberFilters, PerformanceReviewMemberContext, PerformanceReviewNode, ProjectMember } from '@/api/performance'
import { performanceCalibrationApi, type CalibrationAnalysisScope, type CalibrationMember } from '@/api/performanceCalibration'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import ProjectPerformanceMatrix from '../ProjectPerformanceMatrix.vue'
import ProjectStatisticsReportPanel from '../ProjectStatisticsReportPanel.vue'
import PerformanceSearchSelect from '../PerformanceSearchSelect.vue'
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
const indicators = ref<Array<{ key: string; label: string }>>([])
const indicatorKey = ref<string>()
const responseIndicatorKey = ref<string>()
const activeIndicator = computed(() => indicatorKey.value ?? responseIndicatorKey.value)
const memberError = ref('')
const contextKey = computed(() => JSON.stringify([scopeKey.value, filters.value, projectContext?.cacheVersion, projectContext?.teamReviewVersion]))
const requestContext = computed(() => ({ scopes: scopes.value.map(scope => ({ ...scope })), cycleId: props.cycleId, filters: { logic: filters.value.logic, conditions: filters.value.conditions.map(condition => ({ ...condition, values: [...condition.values] })) }, key: contextKey.value }))
const matrixProvider = computed(() => {
  const context = requestContext.value, indicator = indicatorKey.value
  return async () => {
    const load = () => performanceCalibrationApi.scopeMatrix(context.scopes, context.cycleId, indicator, context.filters)
    const result = await (projectContext ? projectContext.loadTeamReview(['calibration', context.key, 'matrix', indicator], load) : load())
    if (context.key === contextKey.value && indicator === indicatorKey.value) {
      indicators.value = result.indicators || []
      responseIndicatorKey.value = result.indicatorKey
    }
    return result
  }
})
const matrixPeopleProvider = computed(() => {
  const context = requestContext.value, indicator = indicatorKey.value
  return (selection: { level: string; ratingKey: string; bu: string | null }, query: PeoplePageQuery) => performanceCalibrationApi.scopeMatrixPeople(context.scopes, context.cycleId, selection, query, indicator, context.filters)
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
function selectIndicator(value: string | string[] | null) {
  if (typeof value === 'string' && indicators.value.some(indicator => indicator.key === value)) indicatorKey.value = value
}
let memberRequest = 0
async function openMember(selected: { project_id?: number; employee_no: string; can_view_detail?: boolean }) {
  if (!selected.can_view_detail) return
  const context = requestContext.value, request = ++memberRequest
  memberError.value = ''
  try {
    for (let page = 1; ; page++) {
      const result = await performanceCalibrationApi.scopeMembers(context.scopes, context.cycleId, { keyword: selected.employee_no, page, pageSize: 100, filters: context.filters })
      if (request !== memberRequest || context.key !== contextKey.value) return
      const member = result.items.find(member => member.employee_no === selected.employee_no && member.project_id === (selected.project_id ?? projectId.value)) as (ProjectMember & Partial<CalibrationMember> & { task_id?: number }) | undefined
      const scope = member && context.scopes.find(scope => scope.project_id === member.project_id && scope.scope_key === member.scope_key && scope.node_id === member.node_id && scope.phase_id === member.phase_id)
      if (member?.task_id && member.can_view_detail && scope) {
        emit('open-member', { node: { ...scope, node_name: '绩效校准', node_type: 'calibration', task_kind: 'calibration', executor_label: '校准人', status: 'pending', start_at: null, end_at: null, action_url: '' }, member })
        return
      }
      if (!result.items.length || page * 100 >= result.total) break
    }
    memberError.value = '当前成员暂无可查看的校准任务，请刷新后重试'
  } catch {
    if (request === memberRequest && context.key === contextKey.value) memberError.value = '校准成员详情加载失败，请重试'
  }
}
watch(filters, () => { memberError.value = '' })
watch(scopeKey, () => { if (!props.filterOptionsProvider) filters.value = { logic: 'and', conditions: [] }; indicators.value = []; indicatorKey.value = undefined; responseIndicatorKey.value = undefined; memberError.value = ''; memberRequest++ }, { flush: 'sync' })
onBeforeUnmount(() => { memberRequest++ })
</script>

<style scoped>
.calibration-scope-analysis { min-width: 0; }
.analysis-indicator { display: flex; align-items: center; gap: var(--spacing-3); padding: var(--spacing-3) var(--spacing-5); color: var(--color-text-secondary); }
.analysis-indicator :deep(.perf-search-select) { max-width: calc(var(--spacing-8) * 7); }
</style>
