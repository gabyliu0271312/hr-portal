<template>
  <ProjectPerformanceMatrix v-if="tab === 'matrix'" v-model:filters="filters" :key="scopeKey" :stable-loading="stableLoading" embedded readonly :project-id="projectId" :cycle-id="cycleId" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" :provider="matrixProvider" :people-provider="matrixPeopleProvider" @open-member="openMember" />
  <ProjectStatisticsReportPanel v-else v-model:filters="filters" :key="scopeKey" :stable-loading="stableLoading" :cache-scope="stableLoading ? `evaluation:${scopeKey}` : undefined" embedded :hide-empty-classification-rows="node.node_type === 'evaluation'" :cycle-id="cycleId" :filter-context-key="scopeKey" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" :provider="statisticsProvider" :comparison-provider="comparisonProvider" :people-provider="peopleProvider" :allow-examples="false" :allow-comments="false" @open-member="openMember" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceFilterPresetApi, performanceWorkbenchApi, type MatrixPeopleSelection, type PeoplePageQuery, type PerformanceMemberFilters, type PerformanceReviewMemberContext, type PerformanceReviewNode, type ReportPeopleQuery } from '@/api/performance'
import { getActivePinia } from 'pinia'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import ProjectPerformanceMatrix from './ProjectPerformanceMatrix.vue'
import ProjectStatisticsReportPanel from './ProjectStatisticsReportPanel.vue'
import type { ProjectReportComparisonProvider, ProjectReportProvider } from './projectStatisticsReport'

const props = defineProps<{ projectId: number; cycleId: number; node: PerformanceReviewNode; tab: 'matrix' | 'reports'; stableLoading?: boolean; filterOptionsProvider?: (key?: string, keyword?: string) => ReturnType<typeof performanceWorkbenchApi.taskAnalysisFilterOptions> }>()
const pinia = getActivePinia()
const projectContext = pinia && usePerformanceProjectContextStore(pinia)
const filters = defineModel<PerformanceMemberFilters>('filters', { default: () => ({ logic: 'and', conditions: [] }) })
const emit = defineEmits<{ 'open-member': [member: PerformanceReviewMemberContext] }>()
const scopeKey = computed(() => JSON.stringify([props.projectId, props.cycleId, props.node.node_id, props.node.phase_id, employeeSwitchEpoch.value]))
const scope = computed(() => {
  const key = scopeKey.value
  const projectId = props.projectId, nodeId = props.node.node_id, phaseId = props.node.phase_id
  return { key, projectId, nodeId, phaseId }
})
const filterOptionsProvider = computed(() => {
  if (props.filterOptionsProvider) return props.filterOptionsProvider
  const { projectId, nodeId, phaseId } = scope.value
  return (key?: string, keyword?: string) => performanceWorkbenchApi.taskAnalysisFilterOptions(projectId, nodeId, phaseId, key, keyword)
})
const filterPresetProvider = computed(() => {
  const { projectId, nodeId, phaseId } = scope.value
  const presetScope = { cycle_id: props.cycleId, source: 'review' as const, project_id: projectId, node_id: nodeId, ...(phaseId ? { phase_id: phaseId } : {}) }
  return {
    list: () => performanceFilterPresetApi.list(presetScope),
    save: (name: string, value: PerformanceMemberFilters) => performanceFilterPresetApi.save(presetScope, name, value),
    remove: (id: number) => performanceFilterPresetApi.remove(presetScope, id),
  }
})
const matrixProvider = computed(() => {
  const { key, projectId, nodeId, phaseId } = scope.value
  return (indicatorKey?: string) => {
    const activeFilters = filters.value.conditions.length ? filters.value : undefined
    const load = () => indicatorKey ? performanceWorkbenchApi.taskAnalysisMatrix(projectId, nodeId, phaseId, activeFilters, indicatorKey)
      : activeFilters ? performanceWorkbenchApi.taskAnalysisMatrix(projectId, nodeId, phaseId, activeFilters)
        : performanceWorkbenchApi.taskAnalysisMatrix(projectId, nodeId, phaseId)
    return props.stableLoading && projectContext ? projectContext.loadTeamReview(['evaluation', key, 'matrix', activeFilters, indicatorKey], load) : load()
  }
})
const matrixPeopleProvider = computed(() => {
  const { projectId, nodeId, phaseId } = scope.value
  return (selection: MatrixPeopleSelection, query: PeoplePageQuery) => performanceWorkbenchApi.taskAnalysisMatrixPeople(projectId, nodeId, selection, query, phaseId, filters.value)
})
const statisticsProvider = computed<ProjectReportProvider>(() => {
  const { projectId, nodeId, phaseId } = scope.value
  return async ({ dimension, indicatorKey }) => {
    const report = filters.value.conditions.length
      ? await performanceWorkbenchApi.taskAnalysisStatistics(projectId, nodeId, dimension, indicatorKey, phaseId, filters.value)
      : await performanceWorkbenchApi.taskAnalysisStatistics(projectId, nodeId, dimension, indicatorKey, phaseId)
    return { ...report, ratings: report.ratings.map(rating => ({ ...rating, color: rating.color ?? undefined })) }
  }
})
const comparisonProvider = computed<ProjectReportComparisonProvider>(() => {
  const { projectId, nodeId, phaseId } = scope.value
  return async query => {
    const report = filters.value.conditions.length
      ? await performanceWorkbenchApi.taskAnalysisComparison(projectId, nodeId, query, phaseId, filters.value)
      : await performanceWorkbenchApi.taskAnalysisComparison(projectId, nodeId, query, phaseId)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})
const peopleProvider = computed(() => {
  const { projectId, nodeId, phaseId } = scope.value
  return (selection: ReportPeopleQuery, query: PeoplePageQuery) => filters.value.conditions.length
    ? performanceWorkbenchApi.taskAnalysisPeople(projectId, nodeId, selection, query, phaseId, filters.value)
    : performanceWorkbenchApi.taskAnalysisPeople(projectId, nodeId, selection, query, phaseId)
})
let memberRequest = 0
watch([scopeKey, filters, () => props.tab], () => { memberRequest++ }, { deep: true, flush: 'sync' })
onBeforeUnmount(() => { memberRequest++ })
async function openMember(member: { employee_no: string; project_id?: number; can_view_detail?: boolean }) {
  const request = ++memberRequest
  if (!member.can_view_detail || !member.employee_no || member.project_id !== props.projectId) return
  const { projectId, nodeId, phaseId } = scope.value
  const current = () => request === memberRequest
  try {
    const result = await performanceWorkbenchApi.taskPeople(projectId, nodeId, 'all', undefined, phaseId, 1, 1, undefined, undefined, filters.value.conditions.length ? filters.value : undefined, member.employee_no)
    if (!current()) return
    const person = result.items[0]
    if (result.total === 1 && person?.employee_no === member.employee_no && (person.phase_id ?? null) === (phaseId ?? null) && person.task_id > 0) {
      emit('open-member', { ...person, project_id: projectId })
      return
    }
    ElMessage.warning('当前成员暂无可查看的评估任务')
  } catch {
    if (current()) ElMessage.error('评估任务加载失败，请重试')
  }
}
</script>
