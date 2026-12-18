<template>
  <section class="result-view-page" :class="{ 'result-view-page--team': kind === 'team' }" aria-live="polite">
    <PerformancePageTitle :title="title" />
    <PerformanceTabbedSurface :model-value="activeTab" :tabs="tabs" @update:model-value="selectTab">
      <template v-if="activeTab === 'overview'">
        <div v-if="error" class="result-view-state result-view-state--error" role="alert"><p>{{ error }}</p><button type="button" @click="load">重新加载</button></div>
        <CompletionRatePanel v-else :embedded="true" :loading="loading || !overview" :nodes="completionNodes" :cycle-id="cycleId" v-model:view-mode="completionViewMode" v-model:filters="overviewFilters" :filter-context-key="`${filterContextKey}:overview`" :filter-options-provider="overviewOptionsProvider" :filter-preset-provider="overviewPresetProvider" :department-provider="departmentProvider" @action="handleCompletionAction" />
      </template>
      <ProjectMemberListPanel v-else-if="activeTab === 'members'" :key="filterContextKey" v-model:filters="analysisFilters" variant="review" stable-loading member-picker :project-id="0" :cycle-id="cycleId" readonly :provider="memberProvider" :notice-key="noticeKey" :filter-options-provider="analysisOptionsProvider" :filter-preset-provider="analysisPresetProvider" @clear-notice-filter="clearNoticeFilter" @select-member="openMember" />
      <ProjectPerformanceMatrix v-else-if="activeTab === 'matrix'" stable-loading v-model:filters="analysisFilters" embedded :project-id="0" :cycle-id="cycleId" :filter-context-key="`${filterContextKey}:analysis`" :filter-options-provider="analysisOptionsProvider" :filter-preset-provider="analysisPresetProvider" :cycle-name="cycleName" readonly :provider="matrixProvider" :people-provider="matrixPeopleProvider" @open-member="openMember" />
      <ProjectStatisticsReportPanel v-else :cache-scope="filterContextKey" stable-loading v-model:filters="analysisFilters" embedded hide-empty-rows :cycle-id="cycleId" :filter-context-key="`${filterContextKey}:analysis`" :filter-options-provider="analysisOptionsProvider" :filter-preset-provider="analysisPresetProvider" :cycle-name="cycleName" :provider="statisticsProvider" :self-final-provider="selfFinalProvider" :comparison-provider="comparisonProvider" :people-provider="peopleProvider" :note-scope="{ result_kind: kind }" @open-member="openMember" />
    </PerformanceTabbedSurface>
    <PerformanceReviewEvaluationDrawer
      v-if="drawerMember"
      v-model="drawerOpen"
      :employee-no="drawerMember.employee_no"
      :project-id="drawerMember.project_id"
      :detail-loader="detailLoader"
      :active-tab="drawerTab"
      :member="drawerMember"
      :show-result-notices="kind === 'team'"
      :locked-final-notice-scope="kind === 'team' && activeTab === 'members' ? 'team' : undefined"
      readonly
      @update:active-tab="updateDrawerTab"
      @close="closeDrawer"
      @closed="finishClosingDrawer"
      @edit="editTask"
      @remind="remindReconsideration"
    />
    <PerformanceMemberReminderDialog v-model="reminderOpen" :context="reminderContext" />
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import { resultViewApi, projectManagementApi, performanceFilterPresetApi, type MatrixPeopleSelection, type PeoplePageQuery, type PerformanceMemberFilters, type PerformanceReferenceTab, type PerformanceResultViewOverview, type ProjectMember, type ReportPeopleQuery } from '@/api/performance'
import { providePerformanceFilterPreparation, usePerformanceWorkspaceFilters } from '@/composables/usePerformanceWorkspaceFilters'
import PerformanceMemberReminderDialog from './PerformanceMemberReminderDialog.vue'
import { usePerformanceMemberReminder } from '@/composables/usePerformanceMemberReminder'
import type { ProjectReportComparisonQuery, ProjectReportDimension } from '@/components/performance/projectStatisticsReport'
import PerformanceTabbedSurface, { performanceAnalysisTabs } from './PerformanceTabbedSurface.vue'
import PerformancePageTitle from '@/components/performance/PerformancePageTitle.vue'
import CompletionRatePanel from '@/components/performance/CompletionRatePanel.vue'
import type { CompletionNode } from '@/components/performance/CompletionNodeCard.vue'
import ProjectMemberListPanel from '@/components/performance/ProjectMemberListPanel.vue'
import ProjectPerformanceMatrix from '@/components/performance/ProjectPerformanceMatrix.vue'
import ProjectStatisticsReportPanel from '@/components/performance/ProjectStatisticsReportPanel.vue'
import PerformanceReviewEvaluationDrawer from '@/components/performance/PerformanceReviewEvaluationDrawer.vue'
import { performanceTaskEntryRoute } from './performanceTaskEntry'

const props = defineProps<{ kind: 'team' | 'focus'; cycleId: number; cycleName?: string }>()
const router = useRouter()
const route = useRoute()
const pinia = getActivePinia()
const projectContext = pinia && usePerformanceProjectContextStore(pinia)
const filterScope = computed(() => JSON.stringify([props.kind, props.cycleId, employeeSwitchEpoch.value]))
const { analysisFilters, overviewFilters, analysisFiltersKey, overviewFiltersKey } = usePerformanceWorkspaceFilters(filterScope)
const filterContextKey = computed(() => `result:${filterScope.value}`)
const analysisOptionsProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return (key?: string, keyword?: string) => resultViewApi.filterOptions(kind, cycleId, false, key, keyword)
})
const overviewOptionsProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return (key?: string, keyword?: string) => resultViewApi.filterOptions(kind, cycleId, true, key, keyword)
})
function resultPresetProvider(overview: boolean) {
  const scope = { cycle_id: props.cycleId, source: 'result' as const, result_kind: props.kind, overview }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, filters: typeof analysisFilters.value) => performanceFilterPresetApi.save(scope, name, filters),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
}
const analysisPresetProvider = computed(() => resultPresetProvider(false))
const overviewPresetProvider = computed(() => resultPresetProvider(true))
const overview = ref<PerformanceResultViewOverview | null>(null)
const loading = ref(false)
const error = ref('')
const completionViewMode = ref('by-person')
const departmentProvider = computed(() => {
  const kind = props.kind
  return (cycleId: number) => {
    const filters = overviewFilters.value.conditions.length ? overviewFilters.value : undefined
    const load = () => filters ? resultViewApi.departmentCompletion(kind, cycleId, filters) : resultViewApi.departmentCompletion(kind, cycleId)
    return projectContext ? projectContext.loadTeamReview(['result', kind, cycleId, 'department-completion', filters], load) : load()
  }
})
const activeTab = computed(() => tabs.value.some(tab => tab.key === route.query.tab) ? String(route.query.tab) : props.kind === 'team' ? 'overview' : 'members')
function selectTab(tab: string) {
  if (!tabs.value.some(item => item.key === tab)) return
  void router.push({ query: { cycle_id: String(props.cycleId), node: props.kind === 'team' ? '__team-results__' : '__focus-results__', tab } })
}
const title = computed(() => props.kind === 'team' ? '查看团队绩效结果' : '关注人员的绩效结果')
const tabs = computed(() => [
  ...(props.kind === 'team' ? [{ key: 'overview', label: '总览' }] : []),
  ...performanceAnalysisTabs,
])
providePerformanceFilterPreparation(() => props.cycleId && activeTab.value !== 'overview' ? filterContextKey.value : null, () => analysisOptionsProvider.value)
providePerformanceFilterPreparation(() => props.cycleId && activeTab.value === 'overview' ? `${filterContextKey.value}:overview` : null, () => overviewOptionsProvider.value, false)
const completionNodes = computed<CompletionNode[]>(() => (overview.value?.completion_nodes || []).map(node => ({
  key: node.key,
  title: node.title,
  status: node.status,
  progress: node.completion_rate == null ? '--' : `${node.completion_rate.toFixed(2)}%`,
  completionStatus: `${node.completed_count}/${node.total_count}`,
  deadline: node.deadline_at,
  canRemind: node.can_remind,
  canOpenResult: false,
  openableCount: 0,
  openedProgress: node.completion_rate == null ? '--' : `${node.completion_rate.toFixed(2)}%`,
  openedCompletionStatus: `${node.completed_count}/${node.total_count}`,
  reconsideredProgress: `${(node.completed_count ? (node.reconsidered_count || 0) / node.completed_count * 100 : 0).toFixed(2)}%`,
  reconsideredCompletionStatus: `${node.reconsidered_count || 0}/${node.completed_count}`,
  reminderTitle: node.reminder_title,
  reminderDescription: node.reminder_description,
})))

let request = 0
async function load() {
  const id = ++request
  loading.value = true
  error.value = ''
  try {
    const { kind, cycleId } = props
    const filters = overviewFilters.value.conditions.length ? overviewFilters.value : undefined
    const fetchOverview = () => filters ? resultViewApi.overview(kind, cycleId, filters) : resultViewApi.overview(kind, cycleId)
    const value = await (projectContext ? projectContext.loadTeamReview(['result', kind, cycleId, 'overview', filters], fetchOverview) : fetchOverview())
    if (id === request) overview.value = value
  } catch {
    if (id === request) { overview.value = null; error.value = '绩效结果加载失败，请稍后重试' }
  } finally { if (id === request) loading.value = false }
}
const noticeKey = computed(() => props.kind === 'team' && typeof route.query.notice === 'string' ? route.query.notice : undefined)
function clearNoticeFilter() {
  const { notice: _notice, ...query } = route.query
  void router.replace({ query })
}
const memberProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId, notice = noticeKey.value
  return (query: { keyword?: string; employeeNo?: string; page: number; pageSize: number; sortBy?: string; sortOrder?: 'asc' | 'desc'; filters?: PerformanceMemberFilters }) => {
    const args = [kind, cycleId, query.keyword, query.page, query.pageSize, query.sortBy, query.sortOrder] as const
    if (notice) return resultViewApi.members(...args, query.filters, query.employeeNo, notice)
    if (query.employeeNo) return resultViewApi.members(...args, query.filters, query.employeeNo)
    return query.filters ? resultViewApi.members(...args, query.filters) : resultViewApi.members(...args)
  }
})
const matrixProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return (indicatorKey?: string) => {
    const filters = analysisFilters.value.conditions.length ? analysisFilters.value : undefined
    const load = () => indicatorKey ? resultViewApi.matrix(kind, cycleId, filters, indicatorKey)
      : filters ? resultViewApi.matrix(kind, cycleId, filters) : resultViewApi.matrix(kind, cycleId)
    return projectContext ? projectContext.loadTeamReview(['result', kind, cycleId, 'matrix', filters, indicatorKey], load) : load()
  }
})
const matrixPeopleProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return (selection: MatrixPeopleSelection, query: PeoplePageQuery) => resultViewApi.matrixPeople(kind, cycleId, selection, query, analysisFilters.value)
})
const statisticsProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return async ({ dimension = 'department', indicatorKey }: { cycleId: number; dimension?: ProjectReportDimension; indicatorKey?: string }) => {
    const report = analysisFilters.value.conditions.length
      ? await resultViewApi.statistics(kind, cycleId, dimension, indicatorKey, analysisFilters.value)
      : await resultViewApi.statistics(kind, cycleId, dimension, indicatorKey)
    return { ...report, ratings: report.ratings.map(rating => ({ ...rating, color: rating.color ?? undefined })) }
  }
})
const selfFinalProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return async () => {
    const report = analysisFilters.value.conditions.length
      ? await resultViewApi.selfFinalComparison(kind, cycleId, analysisFilters.value)
      : await resultViewApi.selfFinalComparison(kind, cycleId)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})
const comparisonProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return async (query: ProjectReportComparisonQuery) => {
    const report = analysisFilters.value.conditions.length
      ? await resultViewApi.comparison(kind, cycleId, query, analysisFilters.value)
      : await resultViewApi.comparison(kind, cycleId, query)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})
const peopleProvider = computed(() => {
  const kind = props.kind, cycleId = props.cycleId
  return (selection: ReportPeopleQuery, query: PeoplePageQuery) => analysisFilters.value.conditions.length
    ? projectManagementApi.reportPeople(cycleId, selection, query, { result_kind: kind }, analysisFilters.value)
    : projectManagementApi.reportPeople(cycleId, selection, query, { result_kind: kind })
})

const drawerMember = ref<(ProjectMember & { project_id: number }) | null>(null)
const drawerOpen = ref(false)
const drawerTab = ref('')
const detailLoader = computed(() => drawerMember.value ? (tab?: string) => resultViewApi.detail(props.kind, props.cycleId, Number(drawerMember.value!.project_id), drawerMember.value!.employee_no, drawerMember.value!.root_review_id, tab ?? '') : undefined)
async function openMember(member: ProjectMember | { project_id?: number; employee_no: string; root_review_id?: number; can_view_detail?: boolean }) {
  if (!member.can_view_detail || !member.project_id) return
  drawerMember.value = member as ProjectMember & { project_id: number }
  drawerTab.value = ''
  drawerOpen.value = true
  await router.replace({ query: memberQuery() })
}
function memberQuery() {
  const { member_project_id: _project, employee_no: _employee, rootReviewId: _root, activeTab: _tab, ...query } = route.query
  return { ...query, ...(drawerOpen.value && drawerMember.value ? {
    member_project_id: String(drawerMember.value.project_id), employee_no: drawerMember.value.employee_no,
    rootReviewId: drawerMember.value.root_review_id ? String(drawerMember.value.root_review_id) : undefined,
    activeTab: drawerTab.value || undefined,
  } : {}) }
}
async function updateDrawerTab(tab: string) {
  drawerTab.value = tab
  if (drawerOpen.value) await router.replace({ query: memberQuery() })
}
async function closeDrawer() {
  drawerOpen.value = false
  await router.replace({ query: memberQuery() })
}
function finishClosingDrawer() { if (!drawerOpen.value) drawerMember.value = null }
function restoreDrawer() {
  const projectId = Number(route.query.member_project_id)
  const rootId = Number(route.query.rootReviewId)
  const employeeNo = String(route.query.employee_no || '')
  if (!Number.isSafeInteger(projectId) || projectId <= 0 || !Number.isSafeInteger(rootId) || rootId <= 0 || !employeeNo) { drawerOpen.value = false; return }
  if (drawerMember.value?.project_id !== projectId || drawerMember.value?.employee_no !== employeeNo || drawerMember.value?.root_review_id !== rootId) {
    drawerMember.value = { project_id: projectId, employee_no: employeeNo, root_review_id: rootId } as ProjectMember & { project_id: number }
  }
  drawerTab.value = String(route.query.activeTab || '')
  drawerOpen.value = true
}
async function editTask(payload: { task_id: number | string; employee_no: string; node_id?: string; task_kind?: string; draft_choice?: 'use' | 'discard' }) {
  const member = drawerMember.value
  if (!member) return
  if (payload.task_kind !== 'result_reconsideration') {
    if (props.kind !== 'team' || !payload.node_id || payload.employee_no !== member.employee_no) return
    const path = performanceTaskEntryRoute({ node_id: payload.node_id, task_id: Number(payload.task_id), task_kind: payload.task_kind, entry_mode: 'template_task' }, member.project_id, member.employee_no)
    if (path) await router.push(`${path}&cycle_id=${props.cycleId}`)
    return
  }
  await router.push({ path: '/performance/review/template-task', query: {
    task_id: String(payload.task_id), employee_no: payload.employee_no, project_id: String(member.project_id),
    cycle_id: String(props.cycleId), node: payload.node_id || '',
    return_entry: props.kind, return_tab: activeTab.value, return_root_review_id: String(member.root_review_id || ''),
    ...(payload.draft_choice ? { draft_choice: payload.draft_choice } : {}),
  } })
}
const { reminderOpen, reminderContext, openMemberReminder } = usePerformanceMemberReminder()
function remindReconsideration(reference: PerformanceReferenceTab, sourceTaskId?: number) {
  const member = drawerMember.value
  if (!member || !reference.can_remind || !reference.task_id) return
  openMemberReminder({ projectId: member.project_id, cycleId: props.cycleId,
    employeeNo: reference.employee_no || member.employee_no, displayName: member.display_name,
    nodeId: reference.node_id, taskId: reference.task_id, sourceTaskId })
}
watch(() => [route.query.member_project_id, route.query.employee_no, route.query.rootReviewId, route.query.activeTab], restoreDrawer, { immediate: true })
function handleCompletionAction(payload: { action: 'remind' | 'enable-result'; nodeKey: string; departmentPath?: string }) {
  if (payload.action !== 'remind') return
  void router.push({ name: 'PerformanceProjectReminder', query: { cycle_id: String(props.cycleId), node_key: payload.nodeKey, department: payload.departmentPath || '', source: 'team-results' } })
}
watch([filterScope, analysisFiltersKey], () => {
  drawerOpen.value = false
  drawerMember.value = null
  reminderOpen.value = false
  reminderContext.value = null
})
const overviewKey = computed(() => JSON.stringify([filterScope.value, overviewFiltersKey.value]))
watch([overviewKey, activeTab], ([key, tab], previous) => {
  if (key !== previous[0]) {
    ++request
    overview.value = null
    loading.value = false
    error.value = ''
    completionViewMode.value = 'by-person'
    if (previous.length) { drawerOpen.value = false; drawerMember.value = null }
  }
  if (tab === 'overview' && !overview.value && !loading.value) void load()
}, { immediate: true })
onBeforeUnmount(() => { ++request })
</script>

<style scoped>
.result-view-page { display:flex; min-width:0; min-height:0; flex:1; flex-direction:column; overflow-y:auto; padding:var(--performance-review-surface-inset); box-sizing:border-box; background:var(--performance-review-page-bg); --performance-review-table-sticky-top:var(--performance-tab-area-height); }
.result-view-page--team { scrollbar-gutter: stable; }
.result-view-state { display:grid; min-height:calc(var(--spacing-8) * 8); place-items:center; color:var(--color-text-secondary); }
.result-view-state--error { color:var(--color-danger); }
.result-view-state button { border:0; background:transparent; color:var(--color-primary); cursor:pointer; }
</style>
