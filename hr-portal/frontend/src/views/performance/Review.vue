<template>
  <div class="review-page">
    <PerformanceLoadingIndicator v-if="entryLoading" page label="正在加载绩效评估" />
    <PerformanceReviewCategorySidebar
      v-show="!entryLoading"
      :categories="sidebarCategories"
      :cycles="projectContext.cycles"
      :active-cycle-id="projectContext.activeCycleId"
      :selected-node-id="sidebarNodeId"
      :loading="loading"
      @select-cycle="selectCycle"
      @select-node="selectNode"
    >
      <template v-if="reviewNavigationError" #cycle-actions>
        <p role="alert">{{ reviewNavigationError }} <UiButton variant="link" @click="loadReviewNavigation(projectContext.activeCycleId)">重试</UiButton></p>
      </template>
    </PerformanceReviewCategorySidebar>
    <PerformanceResultScopeView v-if="resultScopeKind && projectContext.activeCycleId" v-show="!entryLoading" :kind="resultScopeKind" :cycle-id="projectContext.activeCycleId" :cycle-name="projectContext.navigation?.active_cycle?.cycle_name" />
    <PerformanceCalibrationWorkspace
      v-else-if="calibrationSelected && projectContext.activeCycleId"
      :cycle-id="projectContext.activeCycleId"
      :node-id="selectedNode?.node_id"
      @open-member="openMember"
      @remind-evaluate="openEvaluateReminder"
    >
      <template #all-people="{ tasks, cycleId, tab }"><CalibrationAllPeople :tasks="tasks" :cycle-id="cycleId" :tab="tab" @open-member="openMember" /></template>
      <template #matrix="{ scope, filters, setFilters, filterOptionsProvider, filterPresetProvider }"><CalibrationScopeAnalysis :scope="scope" :cycle-id="projectContext.activeCycleId" tab="matrix" :filters="filters" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" @update:filters="setFilters" @open-member="openMember" /></template>
      <template #report="{ scope, filters, setFilters, filterOptionsProvider, filterPresetProvider }"><CalibrationScopeAnalysis :scope="scope" :cycle-id="projectContext.activeCycleId" tab="report" :filters="filters" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" @update:filters="setFilters" @open-member="openMember" /></template>
    </PerformanceCalibrationWorkspace>
    <PerformanceReviewContent
      v-else
      v-show="!entryLoading"
      :loading="loading"
      :error="error"
      :template-name="overview?.template_name || ''"
      ref="reviewContent"
      :node="selectedNode"
      :notice-key="typeof route.query.notice === 'string' && route.query.node === selectedNode?.node_id ? route.query.notice : undefined"
      @clear-notice-filter="router.replace({ query: { ...route.query, notice: undefined } })"
      :manager-return="managerReturn"
      :stable-loading="teamNodeSelected"
      :feedback-sources="selectedNode && isReviewer360Node(selectedNode) ? reviewer360Sources : undefined"
      :feedback-state="reviewer360NotStarted ? 'not_started' : 'started'"
      :project-id="activeProjectId"
      :member-preference-scope="activeProjectId && projectContext.activeCycleId && selectedNodeId ? { cycle_ref: projectContext.activeCycleId, scene: 'evaluation', project_id: activeProjectId, node_id: selectedNodeId } : undefined"
      :result-unavailable="resultUnavailable"
      :content-title="selectedNode?.node_type === 'result_view' ? resultPageTitle : selectedNode?.cycle_stage?.name"
      @retry="retryReview"
      @open-node="openNode"
      @open-member="openMember"
      @remind-evaluate="openEvaluateReminder"
    >
      <template #heading-actions>
        <PerformanceSearchSelect v-if="stageProjectOptions.length > 1" class="review-stage-project" aria-label="切换项目" selection-style="plain" :clearable="false" :options="stageProjectOptions" :model-value="String(activeProjectId)" @update:model-value="selectStageProject" />
        <PerformanceResultReconsiderationMenu v-if="selectedNode?.node_type === 'result_view' && !resultLoading && !resultError && !reconsiderationError" :status="reconsideration" :expired="reconsiderationExpired" :busy="reconsiderationBusy" @start="reconsiderationPanel?.open()" />
      </template>
      <div v-if="selectedNode?.node_type === 'result_view'" class="review-results" aria-label="我的绩效结果">
        <div v-if="resultLoading" role="status">正在加载绩效结果…</div>
        <div v-else-if="resultError" role="alert">{{ resultError }} <UiButton variant="link" @click="loadMyResults">重新加载</UiButton></div>
        <template v-else>
          <PerformanceResultReconsideration v-if="activeProjectId" :key="`${activeProjectId}-${selectedNodeId}`" ref="reconsiderationPanel" :project-id="activeProjectId" :status="reconsideration" :expired="reconsiderationExpired" :loading="reconsiderationLoading" :load-error="reconsiderationError" @retry="loadReconsideration()" @updated="reconsideration = $event" @busy="reconsiderationBusy = $event" />
          <div v-if="!hasResultContent">暂无可查看的绩效结果</div>
          <section v-for="region in visibleResultRegions" :key="region.key" class="result-region" :data-region-id="region.key" :aria-label="region.title">
            <h3 v-if="region.kind === 'reference' && region.reference_kind !== 'reviewer_360'">{{ region.title }}</h3>
            <PerformanceResultReviewer360Block v-if="region.reference_kind === 'reviewer_360'" :title="region.title" :contents="region.contents" :visibility="region.visibility" :detail-mode="region.detail_mode" />
            <PerformanceOkrPanel v-else-if="region.reference_kind === 'okr'" :okr="region.okr || null" :okrs="region.okrs || []" :authorize-url="region.okr_authorize_url" :error="region.okr_error" @retry="loadMyResults" />
            <PerformanceMoreReference v-else-if="region.reference_kind === 'more_reference'" runtime heading-tag="h4" :units="region.more_reference_units" />
            <template v-else>
              <PerformanceTemplateRenderer v-for="content in region.contents" :key="content.task_id" mode="readonly" :sections="content.form_schema" :answers="content.answers" />
              <p v-if="region.kind === 'reference' && !region.contents.some(content => content.form_schema.length)">暂无可查看内容</p>
            </template>
          </section>
        </template>
      </div>
    </PerformanceReviewContent>
    <PerformanceReviewEvaluationDrawer
      v-if="drawerMember"
      v-model="drawerOpen"
      :project-id="drawerMember.member.project_id || activeProjectId"
      :task-id="drawerMember.task_id"
      :detail-loader="drawerDetailLoader"
      :employee-no="drawerMember.member.employee_no"
      :node-name="drawerMember.node.node_name"
      :person="drawerMember.member"
      :active-tab="drawerMember.active_tab"
      :readonly="Boolean(performanceReviewDisplay(drawerMember.node.node_type)?.completedReadonly)"
      :locked-final-notice-scope="drawerMember.memberListEntry && drawerMember.node.node_type === 'evaluation' && teamNodeSelected ? 'current' : undefined"
      @update:active-tab="updateDrawerTab"
      @close="closeDrawer"
      @closed="finishClosingDrawer"
      @copy-link="copyDrawerLink"
      @edit="editDrawerTask"
      @remind="openDrawerReminder"
    />
    <PerformanceMemberReminderDialog v-model="reminderOpen" :context="reminderContext" />
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { getToken } from '@/api/client'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import {
  performanceReviewApi,
  projectManagementApi,
  type PerformanceReferenceTab,
  type PerformanceReviewMemberContext,
  type PerformanceReviewNode,
  type PerformanceReviewOverview,
  type PerformanceResultRegion,
} from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import PerformanceSearchSelect from '@/components/performance/PerformanceSearchSelect.vue'
import PerformanceMemberReminderDialog from '@/components/performance/PerformanceMemberReminderDialog.vue'
import { usePerformanceMemberReminder } from '@/composables/usePerformanceMemberReminder'
import PerformanceResultReconsideration from '@/components/performance/PerformanceResultReconsideration.vue'
import PerformanceResultReconsiderationMenu from '@/components/performance/PerformanceResultReconsiderationMenu.vue'
import PerformanceTemplateRenderer from '@/components/performance/PerformanceTemplateRenderer.vue'
import PerformanceResultReviewer360Block, { hasVisibleReviewer360Content } from '@/components/performance/PerformanceResultReviewer360Block.vue'
import PerformanceOkrPanel from '@/components/performance/PerformanceOkrPanel.vue'
import PerformanceMoreReference from '@/components/performance/PerformanceMoreReference.vue'
import PerformanceReviewCategorySidebar, { type ReviewNavigationNode } from '@/components/performance/PerformanceReviewCategorySidebar.vue'
const reviewPaneLoading = {
  delay: 0,
  loadingComponent: () => h(PerformanceLoadingIndicator, { class: 'review-pane-loading', label: '正在加载绩效评估' }),
}
const PerformanceResultScopeView = defineAsyncComponent({ ...reviewPaneLoading, loader: () => import('@/components/performance/PerformanceResultScopeView.vue') })
const PerformanceCalibrationWorkspace = defineAsyncComponent({ ...reviewPaneLoading, loader: () => import('@/components/performance/calibration/PerformanceCalibrationWorkspace.vue') })
const CalibrationAllPeople = defineAsyncComponent({ ...reviewPaneLoading, loader: () => import('@/components/performance/calibration/CalibrationAllPeople.vue') })
const CalibrationScopeAnalysis = defineAsyncComponent({ ...reviewPaneLoading, loader: () => import('@/components/performance/calibration/CalibrationScopeAnalysis.vue') })
import PerformanceReviewContent from '@/components/performance/PerformanceReviewContent.vue'
import PerformanceReviewEvaluationDrawer from '@/components/performance/PerformanceReviewEvaluationDrawer.vue'
import { usePerformanceProjectContextStore, type ManagerEvaluationReturn } from '@/stores/performanceProjectContext'
import { performanceTaskEntryRoute } from '@/components/performance/performanceTaskEntry'
import { ASSESSMENT_ROLE_CODES, isReviewer360Node, isSelfEvaluationNode } from '@/components/performance/performanceExecutorOptions'
import { performanceReviewDisplay } from '@/components/performance/performanceReviewDisplay'
import { supportsReminderSourceTask } from '@/components/performance/performanceReminder'

const route = useRoute()
const router = useRouter()
const projectContext = usePerformanceProjectContextStore()
const routeProjectId = Number(route.query.project_id)
if (Number.isFinite(routeProjectId) && routeProjectId > 0) projectContext.setActiveProjectId(routeProjectId)
const activeProjectId = computed(() => projectContext.activeProjectId || undefined)
const reviewContent = ref<InstanceType<typeof PerformanceReviewContent> | null>(null)
const managerReturn = shallowRef<ManagerEvaluationReturn>()
const overview = ref<PerformanceReviewOverview | null>(null)
const navigationProjects = ref<PerformanceReviewOverview['projects'] | null>(null)
const reviewNavigationError = ref('')
const reviewProjects = computed(() => overview.value?.projects || navigationProjects.value || [])
const selectedNodeId = ref(String(route.query.node || projectContext.selectedReviewNode(activeProjectId.value) || ''))
const loading = ref(true)
const error = ref('')
const resultRegions = ref<PerformanceResultRegion[]>([])
const resultPageTitle = ref('')
const visibleResultRegions = computed(() => resultRegions.value.filter(region => region.reference_kind !== 'reviewer_360' || region.visibility === 'hidden' || region.contents.some(hasVisibleReviewer360Content)))
const hasResultContent = computed(() => visibleResultRegions.value.some(region => region.reference_kind === 'okr' || region.visibility === 'hidden' || region.contents.some(content => content.form_schema.length > 0)))
const resultLoading = ref(false)
const resultError = ref('')
const resultUnavailable = ref(false)
const reconsideration = ref<Awaited<ReturnType<typeof projectManagementApi.resultReconsideration>> | null>(null)
const reconsiderationPanel = ref<InstanceType<typeof PerformanceResultReconsideration> | null>(null)
const reconsiderationBusy = ref(false)
const reconsiderationLoading = ref(false)
const reconsiderationError = ref('')
const clock = ref(Date.now())
const clockTimer = window.setInterval(() => { clock.value = Date.now() }, 1000)
const reconsiderationExpired = computed(() => {
  const value = reconsideration.value?.deadline_at
  if (!value) return true
  const normalized = /[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : `${value}Z`
  return !Number.isFinite(Date.parse(normalized)) || clock.value > Date.parse(normalized)
})
const resultsEntry = ref(route.query.entry === 'results')
let resultRequest = 0
let reconsiderationRequest = 0
onBeforeUnmount(() => { ++resultRequest; ++reconsiderationRequest; clearInterval(clockTimer) })
async function loadReconsideration(resultEpoch = resultRequest) {
  const projectId = activeProjectId.value
  if (!projectId || selectedNode.value?.node_type !== 'result_view') return
  const request = ++reconsiderationRequest
  reconsiderationLoading.value = true
  reconsiderationError.value = ''
  try {
    const value = await projectManagementApi.resultReconsideration(projectId)
    if (resultEpoch === resultRequest && request === reconsiderationRequest) reconsideration.value = value
  } catch (cause: any) {
    if (resultEpoch === resultRequest && request === reconsiderationRequest && cause?.response?.data?.detail !== 'RECONSIDERATION_NOT_CONFIGURED') reconsiderationError.value = '复议状态加载失败，请重试'
  } finally {
    if (resultEpoch === resultRequest && request === reconsiderationRequest) reconsiderationLoading.value = false
  }
}
async function loadMyResults() {
  const projectId = activeProjectId.value
  const request = ++resultRequest
  resultRegions.value = []
  resultUnavailable.value = false
  resultPageTitle.value = ''
  reconsideration.value = null
  ++reconsiderationRequest
  reconsiderationBusy.value = false
  reconsiderationLoading.value = false
  reconsiderationError.value = ''
  resultError.value = ''
  resultLoading.value = false
  if (!projectId || selectedNode.value?.node_type !== 'result_view') return
  resultLoading.value = true
  try {
    const response = await projectManagementApi.myResults(projectId)
    if (request !== resultRequest) return
    resultPageTitle.value = response.content_page_name || selectedNode.value?.node_name || ''
    resultRegions.value = response.regions ?? [{ key: 'result', kind: 'result', title: resultPageTitle.value, contents: response.contents || [] }]
    void loadReconsideration(request)
  } catch (cause: any) {
    if (request === resultRequest) {
      if (cause?.response?.status === 404 && cause?.response?.data?.detail === 'RESULT_NOT_FOUND') resultUnavailable.value = true
      else resultError.value = '绩效结果加载失败，请重试'
    }
  } finally {
    if (request === resultRequest) resultLoading.value = false
  }
}
const TEAM_RESULT_NODE_ID = '__team-results__'
const FOCUS_RESULT_NODE_ID = '__focus-results__'
const resultScopeKind = computed<'team' | 'focus' | null>(() => {
  const navigation = projectContext.navigation
  if (projectContext.navigationLoading || navigation?.active_cycle?.cycle_id !== projectContext.activeCycleId) return null
  if (selectedNodeId.value === TEAM_RESULT_NODE_ID && navigation?.can_view_team_results) return 'team'
  if (selectedNodeId.value === FOCUS_RESULT_NODE_ID && navigation?.can_view_focus_results) return 'focus'
  return null
})
const scopeRoute = () => route.query.node === TEAM_RESULT_NODE_ID || route.query.node === FOCUS_RESULT_NODE_ID
const resultScopeNodes = computed<PerformanceReviewNode[]>(() => {
  const navigation = projectContext.navigation
  if (projectContext.navigationLoading || navigation?.active_cycle?.cycle_id !== projectContext.activeCycleId) return []
  return [
    ...(navigation?.can_view_team_results ? [{ node_id: TEAM_RESULT_NODE_ID, node_name: '查看团队绩效结果', node_type: 'team_results', entry_mode: 'none' as const, executor_label: '', status: 'completed' as const, start_at: null, end_at: null, action_url: '' }] : []),
    ...(navigation?.can_view_focus_results ? [{ node_id: FOCUS_RESULT_NODE_ID, node_name: '关注人员的绩效结果', node_type: 'focus_results', entry_mode: 'none' as const, executor_label: '', status: 'completed' as const, start_at: null, end_at: null, action_url: '' }] : []),
  ]
})
const projectCategories = computed(() => {
  const categories: Array<{ key: string; label: string; nodes: ReviewNavigationNode[] }> = []
  for (const project of reviewProjects.value) {
    const source = project.project_id === overview.value?.active_project?.project_id ? overview.value : projectContext.reviewOverview(project.project_id)
    for (const category of source?.categories || []) {
      if (!category.nodes.length) continue
      let target = categories.find(item => item.key === category.key)
      if (!target) { target = { ...category, nodes: [] }; categories.push(target) }
      target.nodes.push(...category.nodes.map(node => ({ ...node, project_id: project.project_id, navigation_id: `${project.project_id}:${node.node_id}` })))
    }
  }
  if (resultScopeNodes.value.length) {
    const team = categories.find(category => category.key === 'team')
    if (team) team.nodes.push(...resultScopeNodes.value)
    else categories.push({ key: 'team', label: '我团队的绩效', nodes: resultScopeNodes.value })
  }
  const order = ['mine', 'others', 'team', 'other']
  return categories.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key))
})
const stageNavigationId = (category: string, stage: string) => `cycle-stage:${category}:${stage}`
const stageSources = computed(() => {
  const sources = new Map<string, ReviewNavigationNode[]>()
  for (const category of projectCategories.value) {
    for (const node of category.nodes) {
      if (!node.cycle_stage || !node.project_id) continue
      const key = stageNavigationId(category.key, node.cycle_stage.id)
      const group = sources.get(key)
      if (group) group.push(node)
      else sources.set(key, [node])
    }
  }
  return sources
})
const selectedStageKey = computed(() => Array.from(stageSources.value).find(([, nodes]) => nodes.some(node =>
  node.project_id === activeProjectId.value && node.node_id === selectedNodeId.value,
))?.[0])
const stageProjectOptions = computed(() => {
  const sources = stageSources.value.get(selectedStageKey.value || '') || []
  return reviewProjects.value.filter(project => sources.some(node => node.project_id === project.project_id))
    .map(project => ({ value: String(project.project_id), label: project.project_name }))
})
const reviewer360Nodes = computed(() => projectCategories.value.flatMap(category => category.nodes)
  .filter(node => node.project_id && isReviewer360Node(node)))
const reviewer360NotStarted = computed(() => reviewer360Nodes.value.length > 0 && reviewer360Nodes.value.every(node => node.status === 'not_started'))
const reviewer360Sources = computed(() => reviewer360Nodes.value
  .map(node => ({ project_id: node.project_id!, node_id: node.node_id, project_name: reviewProjects.value.find(project => project.project_id === node.project_id)?.project_name || '', node_name: node.node_name })))
const visibleCategories = computed(() => projectCategories.value.map(category => {
  const nodes: ReviewNavigationNode[] = []
  const feedback = category.nodes.filter(isReviewer360Node)
  for (const node of category.nodes) {
    if (node.node_type === 'calibration') {
      if (nodes.some(item => item.node_type === 'calibration')) continue
      const calibration = category.nodes.filter(item => item.node_type === 'calibration')
      const status = ['overdue', 'pending', 'not_started', 'completed'].find(value => calibration.some(item => item.status === value)) as PerformanceReviewNode['status'] || 'completed'
      nodes.push({ ...node, navigation_id: '__calibration__', status })
      continue
    }
    if (!isReviewer360Node(node)) {
      if (!node.cycle_stage) { nodes.push(node); continue }
      const key = stageNavigationId(category.key, node.cycle_stage.id)
      if (nodes.some(item => item.navigation_id === key)) continue
      const sources = stageSources.value.get(key) || [node]
      const preferred = sources.find(item => item.project_id === activeProjectId.value) || sources[0]!
      const status = (['overdue', 'pending', 'not_started', 'completed'] as const).find(value => sources.some(item => item.status === value)) || preferred.status
      nodes.push({ ...preferred, navigation_id: key, node_name: node.cycle_stage.name, status })
      continue
    }
    if (nodes.some(isReviewer360Node)) continue
    const status = ['overdue', 'pending', 'not_started', 'completed'].find(value => feedback.some(item => item.show_status !== false && item.status === value)) as PerformanceReviewNode['status'] || 'completed'
    nodes.push({ ...node, navigation_id: '__reviewer-360__', status, show_status: feedback.some(item => item.show_status !== false) })
  }
  return { ...category, nodes }
}))
const sidebarCategories = computed(() => navigationProjects.value || overview.value || reviewNavigationError.value || projectContext.navigation?.review_projects.length === 0
  ? visibleCategories.value : [])
const allNodes = computed(() => projectCategories.value.flatMap(category => category.nodes).filter(node => !node.project_id || node.project_id === activeProjectId.value))
const selectedNode = computed(() => resultScopeKind.value ? allNodes.value.find(node => node.node_id === selectedNodeId.value) || null : overview.value?.active_project?.project_id === activeProjectId.value ? allNodes.value.find(node => node.node_id === selectedNodeId.value) || null : null)
const teamNodeSelected = computed(() => projectCategories.value.some(category => category.key === 'team' && category.nodes.some(node => node.project_id === activeProjectId.value && node.node_id === selectedNodeId.value)))
const calibrationSelected = computed(() => selectedNode.value?.node_type === 'calibration' && selectedNode.value.status !== 'not_started' || route.query.calibration_open === '1')
const sidebarNodeId = computed(() => resultScopeKind.value ? selectedNodeId.value : calibrationSelected.value ? '__calibration__'
  : isReviewer360Node(selectedNode.value || {}) ? '__reviewer-360__' : selectedStageKey.value || `${activeProjectId.value}:${selectedNodeId.value}`)
const entryLoading = computed(() => loading.value && !projectContext.navigationReady && !(calibrationSelected.value && projectContext.activeCycleId))
watch([employeeSwitchEpoch, activeProjectId, () => selectedNode.value?.node_id, () => selectedNode.value?.node_type], () => { void loadMyResults() })
const drawerMember = ref<{ node: PerformanceReviewNode; member: PerformanceReviewMemberContext; task_id: number; active_tab: string; memberListEntry?: boolean } | null>(null)
const drawerOpen = ref(false)
const drawerDetailLoader = computed(() => {
  const member = drawerMember.value
  return member ? (tab?: string) => performanceReviewApi.templateTask(member.task_id, member.member.employee_no || undefined, { view: 'drawer', tab }) : undefined
})
function finishClosingDrawer() { if (!drawerOpen.value) drawerMember.value = null }
function clearDrawerQuery() {
  const { rootReviewId: _rootReview, activeTab: _activeTab, employee_no: _employee, member_project_id: _memberProject, ...query } = route.query
  return query
}
function drawerQuery() {
  const current = drawerMember.value
  return { ...clearDrawerQuery(), project_id: String(activeProjectId.value || ''), node: current?.node.node_id, ...(current?.node.node_type === 'calibration' ? { member_project_id: String((current.member as { project_id?: number }).project_id || activeProjectId.value || '') } : {}), rootReviewId: String(current?.task_id || ''), activeTab: current?.active_tab === 'evaluation' ? current.node.node_id : current?.active_tab }
}
async function closeDrawer() {
  drawerOpen.value = false
  await router.replace({ query: clearDrawerQuery() })
}
async function updateDrawerTab(value: string) {
  if (!drawerMember.value) return
  drawerMember.value.active_tab = value
  await router.replace({ query: drawerQuery() })
}
async function copyDrawerLink() {
  if (!drawerMember.value) return
  try {
    const url = router.resolve({ path: '/performance/review', query: drawerQuery() }).href
    await navigator.clipboard.writeText(new URL(url, window.location.origin).href)
    ElMessage.success('链接已复制')
  } catch { ElMessage.error('复制失败，请从浏览器地址栏复制链接') }
}
function restoreDrawer() {
  const taskId = Number(route.query.rootReviewId)
  const projectId = Number(route.query.member_project_id) || activeProjectId.value
  const node = projectCategories.value.flatMap(category => category.nodes).find(item => item.node_id === String(route.query.node || '') && item.project_id === projectId)
  if (!Number.isSafeInteger(taskId) || taskId <= 0 || !node || !(node.task_kind === 'evaluation' || performanceReviewDisplay(node.node_type)?.completedView === 'drawer')) return
  if (drawerMember.value?.task_id === taskId && drawerMember.value.node.node_id === node.node_id) {
    drawerMember.value.active_tab = !route.query.activeTab || route.query.activeTab === node.node_id ? 'evaluation' : String(route.query.activeTab)
    drawerOpen.value = true
    return
  }
  selectedNodeId.value = node.node_id
  drawerMember.value = { node, task_id: taskId, member: { employee_no: '', project_id: Number(route.query.member_project_id) || undefined }, active_tab: !route.query.activeTab || route.query.activeTab === node.node_id ? 'evaluation' : String(route.query.activeTab) }
  drawerOpen.value = true
}
watch(() => route.query.project_id, value => {
  const projectId = Number(value)
  if (scopeRoute() || !Number.isSafeInteger(projectId) || projectId <= 0 || projectId === activeProjectId.value) return
  if (!projectContext.navigation?.review_projects.some(project => project.project_id === projectId)) {
    overview.value = null
    error.value = '当前项目不存在或无权查看'
    return
  }
  projectContext.setActiveProjectId(projectId)
  selectedNodeId.value = String(route.query.node || '')
  drawerMember.value = null
  void loadOverview(projectId)
})
watch(() => route.query.node, value => {
  if (scopeRoute()) {
    selectedNodeId.value = resultScopeNodes.value.find(node => node.node_id === value)?.node_id || ''
    error.value = selectedNodeId.value ? '' : '当前评估环节不存在或无权查看'
    return
  }
  if (loading.value || overview.value?.active_project?.project_id !== activeProjectId.value || !value) return
  const node = allNodes.value.find(item => item.node_id === String(value))
  selectedNodeId.value = node?.node_id || ''
  error.value = node ? '' : '当前评估环节不存在或无权查看'
  if (node && activeProjectId.value) projectContext.setSelectedReviewNode(activeProjectId.value, node.node_id)
})
watch(() => [route.query.rootReviewId, route.query.activeTab, route.query.node], () => {
  if (!route.query.rootReviewId) drawerOpen.value = false
  else restoreDrawer()
})

function applyOverview(loaded: PerformanceReviewOverview) {
  overview.value = loaded
  const projectId = loaded.active_project?.project_id
  if (projectId) {
    projectContext.setActiveProjectId(projectId)
    projectContext.setReviewOverview(loaded)
    if (!scopeRoute() && String(route.query.project_id || '') !== String(projectId)) void router.replace({ query: { ...route.query, cycle_id: projectContext.activeCycleId ? String(projectContext.activeCycleId) : undefined, project_id: String(projectId) } })
  }
  const rememberedNode = projectContext.selectedReviewNode(projectId)
  if (resultsEntry.value) {
    selectedNodeId.value = allNodes.value.find(node => node.node_type === 'result_view')?.node_id || ''
    if (selectedNodeId.value) {
      const { entry: _entry, task_id: _task, ...query } = clearDrawerQuery()
      void router.replace({ query: { ...query, cycle_id: String(projectContext.activeCycleId || ''), project_id: String(projectId || ''), node: selectedNodeId.value } })
    } else error.value = '当前项目没有可查看的绩效结果入口'
  } else if (!allNodes.value.some(node => node.node_id === selectedNodeId.value)) {
    if (route.query.node) {
      selectedNodeId.value = allNodes.value.find(node => node.node_id === String(route.query.node))?.node_id || ''
      if (!selectedNodeId.value) error.value = '当前评估环节不存在或无权查看'
    } else selectedNodeId.value = allNodes.value.some(node => node.node_id === rememberedNode) ? rememberedNode : allNodes.value[0]?.node_id || ''
  }
  if (projectId && selectedNodeId.value) projectContext.setSelectedReviewNode(projectId, selectedNodeId.value)
  restoreDrawer()
}
function routeTaskId() {
  const taskId = Number(route.query.rootReviewId || route.query.task_id)
  return Number.isFinite(taskId) && taskId > 0 ? taskId : undefined
}
let overviewRequest = 0
let disposed = false
onBeforeUnmount(() => { disposed = true; ++overviewRequest })
async function loadReviewNavigation(cycleId: number | null) {
  if (!cycleId) return
  const cacheVersion = projectContext.cacheVersion
  const current = () => !disposed && cycleId === projectContext.activeCycleId && cacheVersion === projectContext.cacheVersion
  reviewNavigationError.value = ''
  try {
    const value = await projectContext.loadResource(`review-navigation:${cycleId}`, () => performanceReviewApi.navigation(cycleId))
    if (!current()) return
    for (const item of value.overviews) {
      const projectId = item.active_project?.project_id
      if (projectId && !projectContext.reviewOverview(projectId)) projectContext.setReviewOverview(item)
    }
    navigationProjects.value = value.projects
  } catch {
    if (current()) reviewNavigationError.value = '部分项目评估导航加载失败'
  }
}
async function loadOverview(projectId?: number, silent = false, initial?: Promise<PerformanceReviewOverview>, restoredMembers = false) {
  if (disposed) return
  const request = ++overviewRequest
  const cycleId = projectContext.activeCycleId
  const cacheVersion = projectContext.cacheVersion
  const current = () => !disposed && request === overviewRequest && cycleId === projectContext.activeCycleId && cacheVersion === projectContext.cacheVersion && (!projectId || activeProjectId.value === projectId)
  if (!silent) loading.value = true
  if (!silent) error.value = ''
  try {
    const loaded = await (initial ?? performanceReviewApi.overview(projectId, routeTaskId(), cycleId || undefined))
    if (!current()) return
    error.value = ''
    applyOverview(loaded)
    if (!silent) loading.value = false
    if (!projectContext.navigation || projectContext.navigation.can_review === (loaded.projects.length > 0 || Boolean(projectContext.navigation.can_view_team_results || projectContext.navigation.can_view_focus_results))) return
    const navigation = await projectContext.refreshNavigation(projectContext.activeCycleId || undefined, true)
    if (current() && !navigation.can_review) await router.replace('/performance/workbench')
  } catch (cause) {
    if (!current()) return
    const status = (cause as { response?: { status?: number } })?.response?.status
    if (restoredMembers && projectId && (status === 401 || status === 403 || status === 404)) {
      projectContext.invalidateReviewOverview(projectId)
      overview.value = null
      error.value = '当前项目不存在或无权查看'
    } else if (!silent) error.value = '绩效评估加载失败，请稍后重试'
  } finally {
    if (current() && !silent) loading.value = false
  }
}
async function selectCycle(rawCycleId: number | string) {
  const cycleId = Number(rawCycleId)
  if (!Number.isFinite(cycleId) || cycleId <= 0 || cycleId === projectContext.activeCycleId) return
  overview.value = null
  navigationProjects.value = null
  reviewNavigationError.value = ''
  selectedNodeId.value = ''
  drawerMember.value = null
  loading.value = true
  try {
    const navigation = await projectContext.selectCycle(cycleId)
    if (projectContext.activeCycleId !== cycleId) return
    if (!navigation.can_review) { await router.replace('/performance/workbench'); return }
    await router.replace({ query: { cycle_id: String(cycleId) } })
    void loadReviewNavigation(cycleId)
    await loadOverview()
  } catch { error.value = '绩效评估加载失败，请稍后重试' }
  finally { loading.value = false }
}
async function selectProject(rawProjectId: number | string) {
  const projectId = Number(rawProjectId)
  if (!Number.isFinite(projectId) || projectId <= 0) return
  const unchanged = projectId === activeProjectId.value && overview.value?.active_project?.project_id === projectId
  projectContext.setActiveProjectId(projectId)
  selectedNodeId.value = projectContext.selectedReviewNode(projectId)
  await router.replace({ query: { cycle_id: String(projectContext.activeCycleId), project_id: String(projectId) } })
  if (unchanged) return
  const cached = projectContext.reviewOverview(projectId)
  if (cached) {
    applyOverview(cached)
    loading.value = false
    await loadOverview(projectId, true)
  } else await loadOverview(projectId)
}
async function openCycleStage(stageId: string) {
  const cycleId = projectContext.activeCycleId
  loading.value = true
  error.value = ''
  await loadReviewNavigation(cycleId)
  if (disposed || cycleId !== projectContext.activeCycleId || route.query.cycle_stage !== stageId) return
  const sources = Array.from(stageSources.value.values()).flat().filter(node => node.cycle_stage?.id === stageId)
  const actionable = sources.filter(node => node.status === 'pending' || node.status === 'overdue')
  const candidates = actionable.length ? actionable : sources
  const source = candidates.find(node => node.project_id === activeProjectId.value) || candidates[0]
  if (reviewNavigationError.value || !source) {
    error.value = reviewNavigationError.value || '当前周期环节不存在或无权查看'
    loading.value = false
    return
  }
  await selectStageSource(source)
}
function retryReview() {
  if (typeof route.query.cycle_stage === 'string') void openCycleStage(route.query.cycle_stage)
  else void loadOverview(activeProjectId.value)
}
async function selectStageSource(node: ReviewNavigationNode) {
  const projectId = node.project_id
  const cycleId = projectContext.activeCycleId
  if (!projectId || !cycleId) return
  const reload = overview.value?.active_project?.project_id !== projectId || Boolean(routeTaskId())
  if (reload) loading.value = true
  resultsEntry.value = false
  error.value = ''
  drawerOpen.value = false
  drawerMember.value = null
  projectContext.setActiveProjectId(projectId)
  projectContext.setSelectedReviewNode(projectId, node.node_id)
  selectedNodeId.value = node.node_id
  await router.replace({ query: { cycle_id: String(cycleId), project_id: String(projectId), node: node.node_id } })
  if (disposed || activeProjectId.value !== projectId || projectContext.activeCycleId !== cycleId || selectedNodeId.value !== node.node_id) return
  if (reload) await loadOverview(projectId)
  else loading.value = false
}
function selectStageProject(value: string | string[] | null) {
  const node = stageSources.value.get(selectedStageKey.value || '')?.find(item => String(item.project_id) === value)
  if (node && node.project_id !== activeProjectId.value) void selectStageSource(node)
}
async function selectNode(node: ReviewNavigationNode) {
  if (node.navigation_id && stageSources.value.has(node.navigation_id)) {
    const sources = stageSources.value.get(node.navigation_id)!
    await selectStageSource(sources.find(source => source.project_id === node.project_id) || sources[0]!)
    return
  }
  const cycleId = projectContext.activeCycleId
  resultsEntry.value = false
  if (node.project_id && node.project_id !== activeProjectId.value) {
    projectContext.setSelectedReviewNode(node.project_id, node.node_id)
    await selectProject(node.project_id)
    if (activeProjectId.value !== node.project_id || cycleId !== projectContext.activeCycleId || disposed) return
  }
  error.value = ''
  selectedNodeId.value = node.node_id
  if (node.node_id === TEAM_RESULT_NODE_ID || node.node_id === FOCUS_RESULT_NODE_ID) {
    drawerMember.value = null
    await router.replace({ query: { cycle_id: String(projectContext.activeCycleId || ''), node: node.node_id } })
    return
  }
  if (activeProjectId.value) projectContext.setSelectedReviewNode(activeProjectId.value, node.node_id)
  drawerMember.value = null
  const { notice: _notice, task_id: _taskId, entry: _entry, tab: _tab, calibration_open: _calibrationOpen, calibration_scope: _calibrationScope, calibration_tab: _calibrationTab, ...query } = clearDrawerQuery()
  await router.replace({ query: { ...query, project_id: String(activeProjectId.value || ''), node: node.node_id } })
}
async function openNode(node: PerformanceReviewNode) {
  const taskRoute = performanceTaskEntryRoute(node, activeProjectId.value)
  if (taskRoute) {
    await router.replace({ query: { ...route.query, project_id: String(activeProjectId.value || ''), node: node.node_id, task_id: String(node.task_id) } })
    await router.push(taskRoute)
    return
  }
  if (node.entry_mode === 'template_task') return
  await router.push(node.action_url)
}
function rememberManagerEntry(node: PerformanceReviewNode, taskId: number, employeeNo: string) {
  const projectId = activeProjectId.value
  if (!projectId || node.node_type !== 'evaluation' || node.executor_role_code !== ASSESSMENT_ROLE_CODES.LINE_MANAGER) return
  const snapshot = selectedNode.value?.node_id === node.node_id ? reviewContent.value?.captureManagerReturn() : undefined
  projectContext.rememberManagerEvaluationEntry([projectId, node.node_id, String(taskId), employeeNo], node.node_name, snapshot)
}
function restoreManagerReturn(projectId: number | undefined) {
  const node = selectedNode.value
  const { task_id, employee_no, rootReviewId } = route.query
  if (!projectId || !node || node.node_type !== 'evaluation' || node.executor_role_code !== ASSESSMENT_ROLE_CODES.LINE_MANAGER || rootReviewId || typeof task_id !== 'string' || typeof employee_no !== 'string') return
  const value = projectContext.takeManagerEvaluationReturn([projectId, node.node_id, task_id, employee_no])
  if (value?.phaseId === (node.phase_id || '') && projectContext.navigation?.can_review && projectContext.navigation.review_projects.some(project => project.project_id === projectId)) return value
}
async function openMember(payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext; memberListEntry?: boolean }) {
  const taskId = payload.member.task_id || payload.member.aggregate_task_id || payload.node.task_id
  if (!taskId) return
  const memberProjectId = payload.member.project_id || payload.node.project_id || activeProjectId.value
  payload = { ...payload, member: { ...payload.member, project_id: memberProjectId } }
  if (isReviewer360Node(payload.node) && memberProjectId && memberProjectId !== activeProjectId.value) {
    const cycleId = projectContext.activeCycleId
    await selectProject(memberProjectId)
    if (disposed || cycleId !== projectContext.activeCycleId || memberProjectId !== activeProjectId.value) return
  }
  if (isReviewer360Node(payload.node)) {
    const source = allNodes.value.find(node => node.node_id === payload.node.node_id && isReviewer360Node(node))
    if (!source) return
    payload = { ...payload, node: source }
    selectedNodeId.value = source.node_id
  }
  if (payload.node.node_type === 'calibration' || payload.member.status === 'completed' && ((payload.node.task_kind === 'evaluation' && !isSelfEvaluationNode(payload.node)) || performanceReviewDisplay(payload.node.node_type)?.completedView === 'drawer')) {
    drawerMember.value = { node: payload.node, member: payload.member, task_id: taskId, active_tab: 'evaluation', memberListEntry: payload.memberListEntry }
    drawerOpen.value = true
    await router.replace({ query: drawerQuery() })
    return
  }
  drawerMember.value = null
  const taskNode = isReviewer360Node(payload.node)
    ? { ...payload.node, task_id: taskId, task_kind: 'evaluation' as const, entry_mode: 'template_task' as const }
    : { ...payload.node, task_id: taskId }
  let taskRoute = performanceTaskEntryRoute(taskNode, activeProjectId.value, payload.member.employee_no)
  if (!taskRoute) return
  if (payload.node.node_type === 'result_reconsideration' && projectContext.activeCycleId) taskRoute += `&cycle_id=${projectContext.activeCycleId}`
  if (memberProjectId === activeProjectId.value) rememberManagerEntry(payload.node, taskId, payload.member.employee_no)
  await router.replace({ query: { ...clearDrawerQuery(), project_id: String(activeProjectId.value || ''), node: payload.node.node_id, task_id: String(taskId), employee_no: payload.member.employee_no } })
  await router.push(taskRoute)
}
const { reminderOpen, reminderContext, openMemberReminder } = usePerformanceMemberReminder()
function openEvaluateReminder(payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext; pendingCount: number }) {
  if (!payload.pendingCount) return
  const sourceTaskId = payload.member.task_id || payload.member.aggregate_task_id || payload.node.task_id || undefined
  const memberProjectId = payload.member.project_id || payload.node.project_id || activeProjectId.value
  openMemberReminder({ projectId: Number(memberProjectId), cycleId: projectContext.activeCycleId || undefined, employeeNo: payload.member.employee_no, displayName: payload.member.display_name, sourceTaskId: supportsReminderSourceTask(payload.node.task_kind || payload.node.node_type) ? sourceTaskId : undefined, targetKind: 'reviewer_360' })
}
function openDrawerReminder(reference: PerformanceReferenceTab, sourceTaskId?: number) {
  const member = drawerMember.value
  openMemberReminder({ projectId: Number(member?.member.project_id || member?.node.project_id || activeProjectId.value), cycleId: projectContext.activeCycleId || undefined, employeeNo: reference.employee_no || member?.member.employee_no || '', displayName: member?.member.display_name, sourceTaskId: sourceTaskId || (member && supportsReminderSourceTask(member.node.task_kind || member.node.node_type) ? member.task_id : undefined), nodeId: reference.node_id, targetKind: reference.kind === 'reviewer_360' ? 'reviewer_360' : undefined, taskId: reference.kind === 'reviewer_360' ? undefined : reference.task_id || undefined })
}
async function editDrawerTask(payload: { task_id: string | number; employee_no: string; draft_choice?: 'use' | 'discard'; task_kind?: string; node_id?: string; phase_id?: string | null; project_id?: number }) {
  const current = drawerMember.value
  projectContext.invalidateDrawerDetails()
  drawerMember.value = null
  if (!current) return
  const node = payload.node_id && payload.node_id !== current.node.node_id
    ? allNodes.value.find(item => item.node_id === payload.node_id) || { ...current.node, node_id: payload.node_id, task_kind: payload.task_kind }
    : current.node
  const memberProjectId = payload.project_id || current.member.project_id || current.node.project_id || activeProjectId.value
  let taskRoute = performanceTaskEntryRoute({ ...node, task_kind: payload.task_kind || node.task_kind || (node.node_type === 'calibration' ? 'calibration' : undefined), entry_mode: 'template_task', task_id: Number(payload.task_id), draft_choice: payload.draft_choice }, memberProjectId, payload.employee_no)
  if (!taskRoute) return
  if ((payload.task_kind || node.task_kind) === 'result_reconsideration' && projectContext.activeCycleId) taskRoute += `&cycle_id=${projectContext.activeCycleId}`
  if (payload.phase_id) taskRoute += `&phase_id=${encodeURIComponent(payload.phase_id)}`
  if (memberProjectId === activeProjectId.value) rememberManagerEntry(node, Number(payload.task_id), payload.employee_no)
  await router.replace({ query: { ...clearDrawerQuery(), project_id: String(activeProjectId.value || ''), node: node.node_id, task_id: String(payload.task_id), employee_no: payload.employee_no } })
  await router.push(taskRoute)
}
onMounted(async () => {
  const token = getToken()
  const identityEpoch = employeeSwitchEpoch.value
  const entryCurrent = () => !disposed && token === getToken() && identityEpoch === employeeSwitchEpoch.value
  const routeCycleId = Number(route.query.cycle_id)
  const initialTaskId = routeTaskId()
  const needsNavigation = !projectContext.navigationReady || (routeCycleId > 0 && routeCycleId !== projectContext.activeCycleId)
  const initialOverview = needsNavigation && !scopeRoute() && Number.isSafeInteger(routeCycleId) && routeCycleId > 0 && Number.isSafeInteger(routeProjectId) && routeProjectId > 0
    ? performanceReviewApi.overview(routeProjectId, initialTaskId, routeCycleId)
    : undefined
  void initialOverview?.catch(() => {})
  try {
    if (needsNavigation) {
      await projectContext.ensureNavigation(Number.isFinite(routeCycleId) && routeCycleId > 0 ? routeCycleId : undefined)
    }
    if (!entryCurrent()) return
    if (Number.isFinite(routeProjectId) && routeProjectId > 0) projectContext.setActiveProjectId(routeProjectId)
  } catch { if (entryCurrent()) { error.value = projectContext.navigationError || '绩效评估加载失败，请稍后重试'; loading.value = false }; return }
  if (!entryCurrent()) return
  if (projectContext.navigation && !projectContext.navigation.can_review && !scopeRoute()) { await router.replace('/performance/workbench'); return }
  if (scopeRoute()) {
    selectedNodeId.value = resultScopeNodes.value.find(node => node.node_id === route.query.node)?.node_id || ''
    if (!selectedNodeId.value) { error.value = '当前评估环节不存在或无权查看'; loading.value = false; return }
    await router.replace({ query: { cycle_id: String(projectContext.activeCycleId), node: selectedNodeId.value, tab: route.query.tab,
      ...(selectedNodeId.value === TEAM_RESULT_NODE_ID && route.query.notice ? { notice: route.query.notice } : {}),
      ...(route.query.member_project_id ? { member_project_id: route.query.member_project_id, employee_no: route.query.employee_no, rootReviewId: route.query.rootReviewId, activeTab: route.query.activeTab } : {}),
    } })
  }
  if (!scopeRoute() && typeof route.query.cycle_stage === 'string') {
    await openCycleStage(route.query.cycle_stage)
    return
  }
  if (projectContext.navigation && !projectContext.navigation.review_projects.some(project => project.project_id === activeProjectId.value)) {
    if (routeProjectId > 0 && !scopeRoute()) { error.value = '当前项目不存在或无权查看'; loading.value = false; return }
    projectContext.setActiveProjectId(projectContext.navigation.review_projects[0]?.project_id ?? null)
  }
  const cycleId = projectContext.activeCycleId
  const cacheVersion = projectContext.cacheVersion
  const projectId = activeProjectId.value
  const prefetched = cycleId === routeCycleId && projectId === routeProjectId && Number(route.query.project_id) === routeProjectId && routeTaskId() === initialTaskId ? initialOverview : undefined
  if (!prefetched) void loadReviewNavigation(cycleId)
  const cached = projectContext.reviewOverview(projectId)
  if (cached) {
    applyOverview(cached)
    const restored = restoreManagerReturn(projectId)
    managerReturn.value = restored
    loading.value = false
    if (restored) {
      await nextTick()
      managerReturn.value = undefined
      if (!entryCurrent() || cycleId !== projectContext.activeCycleId || projectId !== activeProjectId.value || cacheVersion !== projectContext.cacheVersion) return
    }
    void loadOverview(projectId, true, prefetched, Boolean(restored))
  } else if (prefetched) await loadOverview(projectId, false, prefetched)
  else void loadOverview(projectId)
  if (prefetched && entryCurrent() && cycleId === projectContext.activeCycleId && cacheVersion === projectContext.cacheVersion) void loadReviewNavigation(cycleId)
})
</script>

<style scoped>
.review-stage-project { inline-size: min(35vw, var(--performance-project-search-width)); }
.review-pane-loading { flex: 1; min-block-size: var(--performance-tab-loading-content-height); }
.review-results{min-width:0;width:100%;color:var(--color-text-primary)}
.result-region{min-width:0}.result-region + .result-region{margin-top:var(--spacing-4)}
.result-region > h3{margin:0 0 var(--spacing-4);font-size:var(--font-size-lg);line-height:var(--performance-header-title-line-height);font-weight:var(--performance-header-title-weight)}
.result-region > .performance-template-renderer + .performance-template-renderer{margin-top:var(--spacing-4)}
.result-region > p{color:var(--color-text-secondary)}
.result-reconsideration-action{margin-top:var(--spacing-6);padding-top:var(--spacing-4);border-top:var(--ui-control-border-width) solid var(--color-border)}
.result-reconsideration-action p{margin:0 0 var(--spacing-3);line-height:var(--page-title-desc-line-height);color:var(--color-text-secondary)}
.result-reconsideration-action span{color:var(--color-text-secondary);font-size:var(--font-size-md)}
.review-page { display: flex; width: 100%; height: 100%; min-width: 0; min-height: 0; flex: 1; overflow: hidden; background: var(--performance-page-surface); }
@media (max-width: 45em) { .review-page { display: block; } }
</style>
