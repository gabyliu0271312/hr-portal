<template>
  <div class="project-management-page">
    <PerformanceLoadingIndicator v-if="entryLoading && !tabSurfaceEntryLoading" page label="正在加载项目管理" />
    <PerformanceReviewCategorySidebar
      v-show="!entryLoading || tabSurfaceEntryLoading"
      :class="{ 'management-sidebar--pending': tabSurfaceEntryLoading }"
      :categories="categories"
      :selected-node-id="selectedKey"
      :loading="loading"
      :cycles="projectContext.cycles"
      :active-cycle-id="activeCycleId"
      cycle-placeholder="暂无可管理的周期"
      :show-node-status="false"
      @select-cycle="selectCycle"
      @select-node="selectNode"
    />
    <section v-show="!entryLoading || tabSurfaceEntryLoading" ref="managementContent" class="management-content" aria-live="polite">
      <PerformanceLoadingIndicator v-if="loading && !tabSurfaceEntryLoading" class="management-loading" label="正在加载项目管理" />
      <div v-else-if="error" class="state-message error-state">
        <p>{{ error }}</p>
        <button type="button" @click="retryOverview()">重新加载</button>
      </div>
      <div v-else-if="!activeCycle && !tabSurfaceEntryLoading" class="state-message">
        <p>当前没有你作为项目管理员参与的已启动项目</p>
      </div>
      <template v-else>
        <div class="cycle-overview" :class="{ 'cycle-overview--fill-tab': fillTabSurface }">
          <PerformancePageTitle :title="selectedProject?.project_name || '周期概览'">
            <template v-if="!tabSurfaceEntryLoading" #actions>
              <UiButton variant="secondary" class="reviewee-add-trigger" @click="revieweeAddOpen = true"><MemberAddIcon class="reviewee-add-trigger__icon" />添加被评估人</UiButton>
              <PerformanceManagementMemberScope v-if="managementRole === 'hrbp'" :key="scopeKey" />
            </template>
          </PerformancePageTitle>
          <PerformanceLineTabs v-model="activeTab" sticky :tabs="overviewTabs">
            <p v-if="returnRefreshError" role="alert">{{ returnRefreshError }} <button type="button" @click="retryOverview(false, true)">重新加载</button></p>
            <template v-if="activeCycle && activeTab === 'overview'">
              <section v-if="selectedProject" class="management-timeline" aria-label="项目流程时间节点">
                <p v-if="timelineLoading" role="status">正在加载项目流程…</p>
                <p v-else-if="timelineError" role="alert">{{ timelineError }} <button type="button" @click="loadTimeline">重新加载</button></p>
                <PerformanceWorkbenchTimeline v-else :key="scopeKey" :nodes="timelineNodes" />
              </section>
              <div v-if="statisticsError" class="state-message error-state" role="alert">
                <p>{{ statisticsError }}</p>
                <button type="button" @click="retryOverview(true)">重新加载</button>
              </div>
              <CompletionRatePanel v-else ref="completionPanel" :loading="statisticsLoading || !statisticsLoaded" :initial-state="returnCompletion" :key="scopeKey" :nodes="completionNodes" :cycle-id="activeCycle.cycle_id" v-model:view-mode="overviewViewMode" v-model:filters="overviewFilters" :filter-context-key="`${scopeKey}:overview`" :filter-options-provider="overviewFilterOptionsProvider" :filter-preset-provider="overviewFilterPresetProvider" :department-provider="overviewDepartmentProvider" @action="handleCompletionAction" />
              <AuthorizationManagementPanel :authorizations="authorizations" @view="handleAuthorizationView" />
              <AuthorizationManagementPanel v-if="canManageFocusGroups" title="其他" :authorizations="otherModules" @view="handleOtherView" />
            </template>
            <UiSurface v-else-if="activeTab === 'members'" class="management-members-surface" padding="0" min-width="0" radius="all" :style="{ boxShadow: 'var(--performance-member-scope-shadow)' }">
              <PerformanceLoadingIndicator v-if="tabSurfaceEntryLoading" class="management-tab-loading" label="正在加载项目管理" />
              <ProjectMemberListPanel v-else-if="activeCycle" ref="memberList" stable-loading preserve-filter-height fill-surface workbook-export :key="contentKey" v-model:filters="analysisFilters" :cycle-id="activeCycle.cycle_id" :project-id="memberProjectId" :management-role="managementScope.management_role" :notice-key="noticeKey" @clear-notice-filter="clearNoticeFilter" :filter-options-provider="analysisFilterOptionsProvider" :filter-preset-provider="analysisFilterPresetProvider" :preference-scope="{ cycle_ref: activeCycle.cycle_id, scene: 'management', project_id: selectedProject?.project_id, role_key: managementRole }" @filter="emit('member-filter')" @authorize-selected="openDelegation('AUTHORIZE', $event)" @transfer-selected="openDelegation('TRANSFER', $event)" @select-member="openMember" @remind-evaluate="handleEvaluateRemind" />
            </UiSurface>
            <UiSurface v-else-if="activeTab === 'matrix'" class="management-matrix-surface" padding="0 var(--spacing-5) var(--spacing-5)" min-width="0" radius="all" :style="{ boxShadow: 'var(--shadow-dialog)' }">
              <PerformanceLoadingIndicator v-if="tabSurfaceEntryLoading" class="management-tab-loading" label="正在加载项目管理" />
              <ProjectPerformanceMatrix v-else-if="activeCycle" stable-loading fill-surface :key="`${contentKey}:${employeeSwitchEpoch}`" v-model:filters="analysisFilters" v-model:people-column-keys="peopleColumnKeys" :project-id="memberProjectId" :cycle-id="activeCycle.cycle_id" :scope-key="scopeKey" :provider="matrixProvider" :people-provider="matrixPeopleProvider" :cycle-name="activeCycle.cycle_name" :filter-options-provider="analysisFilterOptionsProvider" :filter-preset-provider="analysisFilterPresetProvider" :filter-context-key="`${scopeKey}:analysis`" @open-member="openMatrixMember" />
            </UiSurface>
            <ProjectStatisticsReportPanel v-else-if="activeCycle && activeTab === 'reports'" stable-loading preserve-filter-height hide-empty-rows :key="contentKey" v-model:filters="analysisFilters" v-model:people-column-keys="peopleColumnKeys" :cycle-id="activeCycle.cycle_id" :cycle-name="activeCycle.cycle_name" :provider="statisticsProvider" :self-final-provider="selfFinalProvider" :comparison-provider="comparisonProvider" :people-provider="reportPeopleProvider" :filter-options-provider="analysisFilterOptionsProvider" :filter-preset-provider="analysisFilterPresetProvider" :filter-context-key="`${scopeKey}:analysis`" :note-scope="managementScope" @open-member="openMatrixMember" />
            <p v-else class="pane-hint">该页签内容将在后续迭代中开发</p>
          </PerformanceLineTabs>
        </div>
      </template>
    </section>
    <PerformanceMemberReminderDialog v-if="memberReminderContext" v-model="memberReminderOpen" :context="memberReminderContext" />
    <PerformanceTaskOverlay v-model="reminderOpen" :title="reminderContext?.title || '上级评估'" :description="reminderContext?.description" @close="closeReminder">
      <PerformanceReminderPanel v-if="reminderContext" :context="reminderContext" :mode="reminderMode" :description="reminderContext.description" @filter="handleReminderFilter" @opening-policy-disabled="handleOpeningPolicyDisabled" />
    </PerformanceTaskOverlay>
    <PerformanceReviewEvaluationDrawer
      v-if="drawerMember"
      v-model="drawerOpen"
      :employee-no="drawerMember.employee_no"
      :project-id="drawerMember.project_id"
      :detail-loader="memberDetailLoader"
      :active-tab="drawerActiveTab"
      :member="drawerMember"
      member-management
      :member-list-entry="activeTab === 'members'"
      show-result-notices
      readonly
      @update:active-tab="updateMemberTab"
      @close="closeMember"
      @closed="finishClosingMember"
      @copy-link="copyMemberLink"
      @remind="handleDrawerRemind"
      @edit="fillFromDrawer"
      @authorize="openDrawerDelegation('AUTHORIZE', $event)"
      @transfer="openDrawerDelegation('TRANSFER', $event)"
      @delete="removeDrawerMember"
    />
    <PerformanceTaskDelegationDialog v-if="delegationOpen" v-model="delegationOpen" :action="delegationAction" :tasks="delegationTasks" :allow-recipient-search-while-loading="selectedDelegationMembers.length > 0" @completed="delegationCompleted" @refresh="projectContext.invalidate(); viewRefreshKey++" />
    <RevieweeAddDialog
      v-if="revieweeAddOpen"
      v-model="revieweeAddOpen"
      :project-id="revieweeAddProjectId"
      :projects="revieweeAddProjects"
      @added="onRevieweeAdded"
    />
    <FrontFocusGroupManagementDialog v-if="focusGroupDialogOpen && canManageFocusGroups" :key="`${scopeKey}:${employeeSwitchEpoch}`" v-model="focusGroupDialogOpen" :cycle-id="activeCycleId" :scope="managementScope" :initial-groups="focusGroups" @unavailable="focusGroups = []" />
  </div>
</template>

<script setup lang="ts">
import type { PersonAvatarFields } from '@/components/ui/personAvatar'
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { providePerformanceFilterPreparation, usePerformanceWorkspaceFilters } from '@/composables/usePerformanceWorkspaceFilters'
import { memberListWarmFields } from '@/components/performance/performanceFilterTypes'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import type { MatrixPeopleSelection, PeoplePageQuery, PerformanceFocusGroupOverviewItem, ReportPeopleQuery } from '@/api/performance'
import PerformanceManagementMemberScope from '@/components/performance/PerformanceManagementMemberScope.vue'
import PerformanceWorkbenchTimeline, { type WorkbenchTimelineNode } from '@/components/performance/PerformanceWorkbenchTimeline.vue'
import type { ProjectReportComparisonProvider, ProjectReportProvider } from '@/components/performance/projectStatisticsReport'
import { ElMessage } from 'element-plus'
import PerformanceReviewEvaluationDrawer from '@/components/performance/PerformanceReviewEvaluationDrawer.vue'
import { useRoute, useRouter } from 'vue-router'
import {
  projectManagementApi,
  performanceFilterPresetApi,
  performanceFocusGroupApi,
  type PerformanceMemberFilters,
  type PerformanceReviewCategory,
  type PerformanceReviewNode,
  type PerformanceTaskDelegationTarget,
  type ProjectManagementOverview,
} from '@/api/performance'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import PerformanceReviewCategorySidebar from '@/components/performance/PerformanceReviewCategorySidebar.vue'
import PerformanceLineTabs, { type PerformanceLineTab } from '@/components/performance/PerformanceLineTabs.vue'
import PerformancePageTitle from '@/components/performance/PerformancePageTitle.vue'
const ProjectStatisticsReportPanel = defineAsyncComponent(() => import('@/components/performance/ProjectStatisticsReportPanel.vue'))
const ProjectPerformanceMatrix = defineAsyncComponent({
  loader: () => import('@/components/performance/ProjectPerformanceMatrix.vue'),
  loadingComponent: () => h(PerformanceLoadingIndicator, { class: 'management-tab-loading', label: '正在加载矩阵分析' }),
  delay: 0,
})
import ProjectMemberListPanel from '@/components/performance/ProjectMemberListPanel.vue'
import CompletionRatePanel from '@/components/performance/CompletionRatePanel.vue'
import AuthorizationManagementPanel from '@/components/performance/AuthorizationManagementPanel.vue'
const FrontFocusGroupManagementDialog = defineAsyncComponent(() => import('@/components/performance/focus-group/FrontFocusGroupManagementDialog.vue'))
import PerformanceTaskOverlay from '@/components/performance/PerformanceTaskOverlay.vue'
import PerformanceReminderPanel from '@/components/performance/PerformanceReminderPanel.vue'
const PerformanceMemberReminderDialog = defineAsyncComponent(() => import('@/components/performance/PerformanceMemberReminderDialog.vue'))
import { usePerformanceMemberReminder } from '@/composables/usePerformanceMemberReminder'
const PerformanceTaskDelegationDialog = defineAsyncComponent(() => import('@/components/performance/PerformanceTaskDelegationDialog.vue'))
const RevieweeAddDialog = defineAsyncComponent(() => import('@/components/performance/RevieweeAddDialog.vue'))
import MemberAddIcon from '@/components/performance/MemberAddIcon.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import type { PerformanceReferenceTab, ProjectMember, ProjectMemberTaskOption } from '@/api/performance'
import type { ReminderContext } from '@/components/performance/performanceReminder'
import type { CompletionNode } from '@/components/performance/CompletionNodeCard.vue'
import type { AuthorizationItem } from '@/components/performance/AuthorizationManagementPanel.vue'
import { usePerformanceProjectContextStore, type PerformanceManagementReturnSnapshot } from '@/stores/performanceProjectContext'

const OVERVIEW_NODE_ID = 'cycle-overview'
const OVERVIEW_TABS: PerformanceLineTab[] = [
  { key: 'overview', label: '总览' },
  { key: 'members', label: '成员列表' },
  { key: 'matrix', label: '矩阵分析' },
  { key: 'reports', label: '统计报表' },
]

const route = useRoute()
const router = useRouter()
const projectContext = usePerformanceProjectContextStore()
const managementContent = ref<HTMLElement | null>(null)
const completionPanel = ref<InstanceType<typeof CompletionRatePanel> | null>(null)
const memberList = ref<InstanceType<typeof ProjectMemberListPanel> | null>(null)
const returnCompletion = ref<PerformanceManagementReturnSnapshot['completion']>()
const returnSnapshot = route.query.from_reminder === '1' || route.query.from_authorization === '1'
  ? projectContext.takeManagementReturn(Number(route.query.cycle_id), String(route.query.management_role || ''), route.query.project_id ? Number(route.query.project_id) : undefined)
  : null
const emit = defineEmits<{
  'completion-action': [payload: { action: 'remind' | 'enable-result'; nodeKey: string; departmentPath?: string }]
  'authorization-view': [item: AuthorizationItem]
  'member-filter': []
}>()
const overview = ref<ProjectManagementOverview | null>(null)
const activeCycleId = computed(() => projectContext.activeCycleId)
const managementRole = computed(() => String(route.query.management_role || overview.value?.active_role || 'project_admin'))
const noticeKey = computed(() => typeof route.query.notice === 'string' ? route.query.notice : undefined)
function clearNoticeFilter() {
  const { notice: _notice, ...query } = route.query
  void router.replace({ query })
}
const requestedRole = computed(() => route.query.management_role ? String(route.query.management_role) as 'hrbp' | 'project_admin' : undefined)
const requestedProject = computed(() => route.query.project_id ? Number(route.query.project_id) : undefined)
const requestedScope = computed(() => ({
  ...(requestedRole.value ? { management_role: requestedRole.value } : {}),
  ...(requestedProject.value ? { project_id: requestedProject.value } : {}),
}))
const managementScope = computed(() => ({ ...requestedScope.value, management_role: managementRole.value as 'hrbp' | 'project_admin' }))
const scopeKey = computed(() => JSON.stringify([activeCycleId.value, managementRole.value, route.query.project_id || '']))
const { analysisFilters, overviewFilters, analysisFiltersKey, overviewFiltersKey } = usePerformanceWorkspaceFilters(scopeKey)
const peopleColumnKeys = ref<string[] | null>(null)
watch([scopeKey, employeeSwitchEpoch], () => {
  peopleColumnKeys.value = null
}, { flush: 'sync' })
const analysisRequestFilters = computed(() => analysisFilters.value.conditions.length ? analysisFilters.value : undefined)
const overviewRequestFilters = computed(() => overviewFilters.value.conditions.length ? overviewFilters.value : undefined)
const selectedKey = computed(() => `${managementRole.value}:${route.query.project_id ? `project-${route.query.project_id}` : OVERVIEW_NODE_ID}`)
const activeTab = ref(String(route.query.tab || (route.query.rootReviewId ? 'members' : 'overview')))
watch(activeTab, tab => {
  if (route.query.tab !== tab) void router.replace({ query: { ...route.query, tab } })
})
watch(() => route.query.tab, tab => {
  if (OVERVIEW_TABS.some(item => item.key === tab)) activeTab.value = String(tab)
})
const drawerMember = ref<(PersonAvatarFields & { project_id: number; employee_no: string; root_review_id?: number; display_name?: string; task_id?: number | null; task_map?: ProjectMemberTaskOption[] }) | null>(null)
const drawerOpen = ref(false)
const drawerActiveTab = ref(String(route.query.activeTab || ''))
const drawerSourceTab = ref('')
const memberDetailLoader = computed(() => {
  const member = drawerMember.value
  return member ? (tab?: string) => projectManagementApi.memberDetail(member.project_id, member.employee_no, member.root_review_id, tab ?? '') : undefined
})
function memberQuery() {
  return { ...route.query, ...managementQuery(), tab: activeTab.value, member_project_id: String(drawerMember.value?.project_id || ''), employee_no: drawerMember.value?.employee_no, rootReviewId: String(drawerMember.value?.root_review_id || ''), activeTab: drawerActiveTab.value || undefined }
}
async function openMember(member: ProjectMember) {
  if (!member.can_view_detail) return
  drawerMember.value = { project_id: member.project_id || memberProjectId.value, employee_no: member.employee_no, root_review_id: member.root_review_id, display_name: member.display_name, avatar_url: member.avatar_url, avatar_fallback_text: member.avatar_fallback_text, task_id: member.task_id, task_map: member.task_map }
  drawerActiveTab.value = ''
  drawerSourceTab.value = activeTab.value
  drawerOpen.value = true
  await router.replace({ query: memberQuery() })
}
function openMatrixMember(member: PersonAvatarFields & { project_id?: number; employee_no: string; root_review_id?: number; can_view_detail?: boolean; display_name?: string; task_id?: number | null; task_map?: ProjectMemberTaskOption[] }) {
  if (!member.can_view_detail) return
  drawerMember.value = { project_id: member.project_id || memberProjectId.value, employee_no: member.employee_no, root_review_id: member.root_review_id, display_name: member.display_name, avatar_url: member.avatar_url, avatar_fallback_text: member.avatar_fallback_text, task_id: member.task_id ?? null, task_map: member.task_map }
  drawerActiveTab.value = ''
  drawerSourceTab.value = activeTab.value
  drawerOpen.value = true
  void router.replace({ query: memberQuery() })
}
async function updateMemberTab(tab: string) {
  drawerActiveTab.value = tab
  if (drawerOpen.value) await router.replace({ query: memberQuery() })
}
async function closeMember() {
  drawerOpen.value = false
  drawerSourceTab.value = ''
  const { rootReviewId: _root, activeTab: _tab, employee_no: _employee, member_project_id: _project, ...query } = route.query
  await router.replace({ query })
}
function finishClosingMember() { if (!drawerOpen.value) drawerMember.value = null }
async function fillFromDrawer(payload: { task_id: string | number; employee_no: string; node_id?: string; node_name?: string; task_kind?: string; phase_id?: string | null; project_id?: number; draft_choice?: 'use' | 'discard' }) {
  const member = drawerMember.value
  const projectId = member?.project_id ?? Number(route.query.member_project_id)
  if (!member || !Number.isFinite(projectId) || projectId <= 0) return
  const path = payload.task_kind === 'work_summary' ? '/performance/review/self-summary' : '/performance/review/template-task'
  const query: Record<string, string> = {
    task_id: String(payload.task_id),
    management_role: managementRole.value,
    ...(activeCycleId.value ? { cycle_id: String(activeCycleId.value) } : {}),
    project_id: String(projectId),
    node: payload.node_id || '',
    employee_no: payload.employee_no,
    ...(payload.phase_id ? { phase_id: payload.phase_id } : {}),
    ...(payload.draft_choice ? { draft_choice: payload.draft_choice } : {}),
    ...(payload.task_kind === 'result_reconsideration' ? {
      return_entry: 'management',
      return_root_review_id: String(member.root_review_id || ''),
      ...(activeCycleId.value ? { cycle_id: String(activeCycleId.value) } : {}),
    } : {}),
  }
  projectContext.invalidate()
  drawerOpen.value = false
  await router.push({ path, query })
}
async function copyMemberLink() {
  try {
    const resolved = router.resolve({ path: '/performance/project-management', query: memberQuery() })
    await navigator.clipboard.writeText(new URL(resolved.href, window.location.origin).href)
    ElMessage.success('链接已复制')
  } catch { ElMessage.error('复制失败，请从浏览器地址栏复制链接') }
}
function restoreMember() {
  if (!route.query.rootReviewId) { drawerOpen.value = false; return }
  const projectId = Number(route.query.member_project_id)
  const rootId = Number(route.query.rootReviewId)
  const employeeNo = String(route.query.employee_no || '')
  if (!Number.isSafeInteger(projectId) || projectId <= 0 || !Number.isSafeInteger(rootId) || rootId <= 0 || !employeeNo) return
  activeTab.value = String(route.query.tab || drawerSourceTab.value || 'members')
  if (drawerMember.value?.project_id !== projectId || drawerMember.value?.root_review_id !== rootId || drawerMember.value?.employee_no !== employeeNo) {
    drawerMember.value = { project_id: projectId, employee_no: employeeNo, root_review_id: rootId }
  }
  drawerActiveTab.value = String(route.query.activeTab || '')
  drawerOpen.value = true
}
watch(() => [route.query.rootReviewId, route.query.activeTab, route.query.employee_no, route.query.member_project_id], () => { if (!loading.value) restoreMember() })
const loading = ref(true)
const entryLoading = computed(() => loading.value && !overview.value)
const fillTabSurface = computed(() => activeTab.value === 'members' || activeTab.value === 'matrix')
const tabSurfaceEntryLoading = computed(() => entryLoading.value && fillTabSurface.value)
const overviewTabs = computed(() => tabSurfaceEntryLoading.value ? OVERVIEW_TABS.map(tab => ({ ...tab, disabled: true })) : OVERVIEW_TABS)
const error = ref('')
const overviewViewMode = ref(String(route.query.view || 'by-person'))
watch(overviewViewMode, (value) => {
  const query: Record<string, string> = { ...(route.query as Record<string, string>) }
  if (value === 'by-org') query.view = value
  else delete query.view
  void router.replace({ query })
})
const reminderOpen = ref(false)
const reminderMode = 'open-result'
const { reminderOpen: memberReminderOpen, reminderContext: memberReminderContext, openMemberReminder } = usePerformanceMemberReminder()
type ReminderContextWithDescription = ReminderContext & { description?: string; nodeKey?: string }
const reminderContext = ref<ReminderContextWithDescription | null>(null)

const delegationOpen = ref(false)
const delegationAction = ref<'AUTHORIZE' | 'TRANSFER'>('AUTHORIZE')
const delegationTasks = ref<PerformanceTaskDelegationTarget[]>([])
const selectedDelegationMembers = ref<ProjectMember[]>([])

function openDelegation(action: 'AUTHORIZE' | 'TRANSFER', members: ProjectMember[]) {
  if (!members.length || activeCycleId.value === null) return
  delegationAction.value = action
  selectedDelegationMembers.value = members
  delegationTasks.value = members.map(member => ({
    task_id: member.task_id || 0,
    project_id: member.project_id || memberProjectId.value,
    employee_no: member.employee_no,
    display_name: member.display_name,
    avatar_url: member.avatar_url,
    avatar_fallback_text: member.avatar_fallback_text,
    task_map: member.task_map || [],
  }))
  delegationOpen.value = true
}

function openDrawerDelegation(action: 'AUTHORIZE' | 'TRANSFER', payload: (PersonAvatarFields & { project_id: number; employee_no: string; root_review_id?: number; display_name?: string; task_id?: number | null; task_map?: ProjectMemberTaskOption[] })) {
  if (activeCycleId.value === null) return
  delegationAction.value = action
  selectedDelegationMembers.value = []
  delegationTasks.value = [{
    task_id: payload.task_id || 0,
    project_id: payload.project_id,
    employee_no: payload.employee_no,
    display_name: payload.display_name,
    avatar_url: payload.avatar_url,
    avatar_fallback_text: payload.avatar_fallback_text,
    task_map: payload.task_map || [],
  }]
  delegationOpen.value = true
}

const deletingMember = ref(false)
async function removeDrawerMember(payload: { project_id: number; employee_no: string; root_review_id?: number; display_name?: string }) {
  if (deletingMember.value) return
  const cycleId = activeCycleId.value
  const key = scopeKey.value
  deletingMember.value = true
  try {
    await projectManagementApi.removeMember(payload.project_id, payload.employee_no, payload.root_review_id)
    projectContext.invalidate()
  } catch (failure: any) {
    const detail = failure?.response?.data?.detail
    ElMessage.error(typeof detail === 'string' ? detail : detail?.message || '删除失败，请稍后重试')
    return
  } finally {
    deletingMember.value = false
  }
  ElMessage.success('操作成功')
  if (activeCycleId.value !== cycleId || scopeKey.value !== key) return
  viewRefreshKey.value++
  if (drawerMember.value?.project_id === payload.project_id && drawerMember.value?.employee_no === payload.employee_no) {
    drawerOpen.value = false
    drawerMember.value = null
    try { await closeMember() }
    catch { ElMessage.warning('人员已删除，详情链接清理失败，请刷新页面') }
  }
  if (activeCycleId.value === cycleId) await loadOverview(cycleId)
}

let delegationToast: ReturnType<typeof ElMessage.success> | undefined
function closeDelegationToast() {
  const toast = delegationToast
  delegationToast = undefined
  toast?.close()
}
watch([scopeKey, employeeSwitchEpoch], closeDelegationToast, { flush: 'sync' })

function delegationCompleted(count: number, _notificationStatus: string | undefined, recordId?: number | string, skippedCount = 0) {
  delegationOpen.value = false
  delegationTasks.value = []
  selectedDelegationMembers.value = []
  closeDelegationToast()
  if (skippedCount) ElMessage.info(`已处理 ${count} 个任务，跳过 ${skippedCount} 个无原处理人任务`)
  if (!count) return

  projectContext.invalidate()
  void memberList.value?.refreshAfterDelegation()
  if (drawerOpen.value && drawerMember.value) drawerMember.value = { ...drawerMember.value }
  void loadOverview(activeCycleId.value, false, true)

  const destination = recordId && activeCycleId.value !== null ? {
    name: 'PerformanceAuthorizationRecords',
    query: { ...managementQuery(), highlight_id: String(recordId), highlight_tab: delegationAction.value === 'TRANSFER' ? 'transfer' : 'authorization' },
  } : null
  const toast = ElMessage.success({
    message: destination ? () => h('span', { class: 'el-message__content' }, [
      '操作成功',
      h(UiButton, { variant: 'link', class: 'performance-submit-toast__action', onClick: () => {
        if (delegationToast !== toast || !activeCycle.value) return
        closeDelegationToast()
        void router.push(destination)
      } }, () => '查看记录'),
    ]) : '操作成功',
    customClass: 'performance-submit-toast',
    offset: 40,
    duration: 3000,
    onClose: () => { if (delegationToast === toast) delegationToast = undefined },
  })
  delegationToast = toast
}

function handleDrawerRemind(reference: PerformanceReferenceTab) {
  const member = drawerMember.value
  if (!member) return
  openMemberReminder({ projectId: member.project_id, cycleId: activeCycle.value?.cycle_id, employeeNo: reference.employee_no || member.employee_no, displayName: member.display_name, nodeId: reference.node_id, targetKind: reference.kind === 'reviewer_360' ? 'reviewer_360' : undefined, taskId: reference.kind === 'reviewer_360' ? undefined : reference.task_id || undefined })
}
function handleEvaluateRemind(payload: { member: { project_id?: number; employee_no: string; display_name?: string }; pendingCount: number }) {
  const cycle = activeCycle.value
  if (!cycle || !payload.pendingCount) return
  openMemberReminder({ projectId: Number(payload.member.project_id || memberProjectId.value), cycleId: cycle.cycle_id, employeeNo: payload.member.employee_no, displayName: payload.member.display_name, targetKind: 'reviewer_360' })
}

function formatDeadline(value: string | null) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(date).reduce<Record<string, string>>((result, part) => {
    result[part.type] = part.value
    return result
  }, {})
  const text = `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}（GMT+8）`
  return date.getTime() <= Date.now() ? `${text}（已截止）` : text
}

const completionNodes = computed<CompletionNode[]>(() => {
  const loaded = overview.value?.completion_nodes || []
  return loaded.filter(node => node.configured !== false && node.status !== 'unavailable').map(node => ({
    key: node.key,
    title: node.title,
    status: node.status,
    progress: node.status === 'not_started' ? '未开始' : node.completion_rate == null ? '--' : `${node.completion_rate.toFixed(2)}%`,
    completionStatus: `${node.completed_count}/${node.total_count}`,
    deadline: formatDeadline(node.deadline_at),
    canRemind: node.can_remind,
    canOpenResult: node.can_open_result,
    openableCount: node.openable_count,
    openedProgress: node.completion_rate == null ? '--' : `${node.completion_rate.toFixed(2)}%`,
    openedCompletionStatus: `${node.completed_count}/${node.total_count}`,
    reconsideredProgress: `${(node.completed_count ? (node.reconsidered_count ?? 0) / node.completed_count * 100 : 0).toFixed(2)}%`,
    reconsideredCompletionStatus: `${node.reconsidered_count ?? 0}/${node.completed_count}`,
    reconsideredDeadline: formatDeadline(node.reconsideration_deadline_at ?? null),
    reminderTitle: node.reminder_title,
    reminderDescription: node.reminder_description,
  }))
})

const authorizations = ref<AuthorizationItem[]>([
  { key: 'evaluation-transfer', title: '评估任务授权及转交', description: '查看和管理评估任务授权转交记录' },
  { key: 'calibration-auth', title: '校准任务授权', description: '可协助校准人将任务授权他人校准' },
])

// 「其他」分组：可新增其他管理类模块卡片；查看跳转后续开发
const otherModules = ref<AuthorizationItem[]>([
  { key: 'focus-people', title: '人员组管理', description: '可将管理范围内的人员，添加进对应的人员组中' },
])


const managementCategories = computed(() => overview.value?.categories ?? [{
  key: 'project_admin' as const, label: overview.value?.category?.label || '项目管理员', projects: overview.value?.projects || [],
}])
const categories = computed<PerformanceReviewCategory[]>(() => managementCategories.value.map(category => ({
  key: category.key,
  label: category.label,
  nodes: [
    { node_id: `${category.key}:${OVERVIEW_NODE_ID}`, node_name: '周期概览', node_type: 'cycle_overview' },
    ...category.projects.map(project => ({ node_id: `${category.key}:project-${project.project_id}`, node_name: project.project_name, node_type: 'project' })),
  ].map(node => ({ ...node, executor_label: '', status: 'pending', start_at: null, end_at: null, action_url: '' }) as PerformanceReviewNode),
})))
const activeCycle = computed(() => overview.value?.active_cycle || null)
const selectedProject = computed(() => overview.value?.projects.find(project => project.project_id === Number(route.query.project_id)) || null)
const memberProjectId = computed(() => selectedProject.value?.project_id ?? 0)
function filterOptionsProvider(overview: boolean) {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const loadCandidates = overview ? undefined : memberCandidateLoader.value
  return (key?: string, keyword?: string, selectedValues?: string[]) => {
    if (loadCandidates) return key && !selectedValues && keyword === undefined && memberListWarmFields.has(key)
      ? loadCandidates().then(result => ({ fields: result.fields.filter(field => field.key === key) }))
      : projectManagementApi.filterOptions(cycleId, scope, false, key, keyword, selectedValues, true)
    return selectedValues
      ? projectManagementApi.filterOptions(cycleId, scope, true, key, keyword, selectedValues)
      : projectManagementApi.filterOptions(cycleId, scope, true, key, keyword)
  }
}
const analysisFilterOptionsProvider = computed(() => filterOptionsProvider(false))
const overviewFilterOptionsProvider = computed(() => filterOptionsProvider(true))
function filterPresetProvider(overview: boolean) {
  const cycleId = activeCycle.value?.cycle_id || 0
  const projectId = selectedProject.value?.project_id
  const scope = { cycle_id: cycleId, source: 'management' as const, management_role: managementScope.value.management_role, ...(projectId ? { project_id: projectId } : {}), overview, ...(!overview ? { member_list: true } : {}) }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, filters: PerformanceMemberFilters) => performanceFilterPresetApi.save(scope, name, filters),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
}
const analysisFilterPresetProvider = computed(() => filterPresetProvider(false))
const overviewFilterPresetProvider = computed(() => filterPresetProvider(true))
const overviewDepartmentProvider = computed(() => {
  const scope = { ...managementScope.value }
  const filters = overviewRequestFilters.value
  return (cycleId: number) => projectManagementApi.departmentCompletion(cycleId, scope, filters)
})
const matrixProvider = computed(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const filters = analysisRequestFilters.value
  return (indicatorKey?: string) => indicatorKey ? projectManagementApi.managementMatrix(cycleId, scope, filters, indicatorKey)
    : filters ? projectManagementApi.managementMatrix(cycleId, scope, filters) : projectManagementApi.managementMatrix(cycleId, scope)
})
const matrixPeopleProvider = computed(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const filters = analysisRequestFilters.value
  return (selection: MatrixPeopleSelection, query: PeoplePageQuery) => projectManagementApi.managementMatrixPeople(cycleId, selection, query, scope, filters)
})
const statisticsProvider = computed<ProjectReportProvider>(() => {
  const scope = { ...managementScope.value }
  const key = scopeKey.value
  const filterKey = analysisFiltersKey.value
  const filters = analysisRequestFilters.value
  return async ({ cycleId, dimension = 'department', indicatorKey }) => {
    const loadReport = () => filters ? projectManagementApi.levelStatistics(cycleId, dimension, scope, indicatorKey, filters) : projectManagementApi.levelStatistics(cycleId, dimension, scope, indicatorKey)
    const report = await projectContext.loadReport(`management:${key}:${filterKey}:statistics:${dimension}:${indicatorKey || ''}`, loadReport)
    return { ...report, ratings: report.ratings.map(rating => ({ ...rating, color: rating.color ?? undefined })) }
  }
})
const selfFinalProvider = computed(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const key = scopeKey.value
  const filterKey = analysisFiltersKey.value
  const filters = analysisRequestFilters.value
  return async () => {
    const loadReport = () => filters ? projectManagementApi.selfFinalComparison(cycleId, scope, filters) : projectManagementApi.selfFinalComparison(cycleId, scope)
    const report = await projectContext.loadReport(`management:${key}:${filterKey}:self-final`, loadReport)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})

const reportPeopleProvider = computed(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const filters = analysisRequestFilters.value
  return (selection: ReportPeopleQuery, query: PeoplePageQuery) => filters
    ? projectManagementApi.reportPeople(cycleId, selection, query, scope, filters)
    : projectManagementApi.reportPeople(cycleId, selection, query, scope)
})

const comparisonProvider = computed<ProjectReportComparisonProvider>(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const key = scopeKey.value
  const filterKey = analysisFiltersKey.value
  const filters = analysisRequestFilters.value
  return async query => {
    const loadReport = () => filters ? projectManagementApi.comparison(cycleId, query, scope, filters) : projectManagementApi.comparison(cycleId, query, scope)
    const report = await projectContext.loadReport(`management:${key}:${filterKey}:comparison:${JSON.stringify(query)}`, loadReport)
    const normalize = (ratings: typeof report.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    return { ...report, ratings: normalize(report.ratings), xRatings: report.xRatings ? normalize(report.xRatings) : undefined, yRatings: report.yRatings ? normalize(report.yRatings) : undefined }
  }
})

const revieweeAddOpen = ref(false)
const viewRefreshKey = ref(0)
const contentKey = computed(() => `${scopeKey.value}:${viewRefreshKey.value}`)
const memberCandidateLoader = computed(() => {
  const cycleId = activeCycle.value?.cycle_id || 0
  const scope = { ...managementScope.value }
  const cacheKey = ['member-filter-candidates', contentKey.value, employeeSwitchEpoch.value, projectContext.cacheVersion, projectContext.teamReviewVersion]
  return () => projectContext.loadTeamReview(cacheKey, () => projectManagementApi.warmMemberFilterCandidates(cycleId, scope))
})
watch([() => memberList.value?.filterCandidatesReady, memberCandidateLoader], ([ready, load]) => {
  if (ready && activeTab.value === 'members' && activeCycle.value?.cycle_id === activeCycleId.value) void load().catch(() => {})
}, { flush: 'post' })
providePerformanceFilterPreparation(
  () => ['members', 'matrix', 'reports'].includes(activeTab.value) && activeCycle.value?.cycle_id === activeCycleId.value && !loading.value && !error.value ? contentKey.value : null,
  () => analysisFilterOptionsProvider.value,
  true,
  { cacheFields: true, quietCandidates: true },
)
const revieweeAddProjects = computed(() => overview.value?.projects?.filter(project => project.status === 'STARTED') ?? [])
const revieweeAddProjectId = computed(() => {
  const projects = revieweeAddProjects.value
  if (!projects.length) return null
  return selectedProject.value?.project_id ?? projects[0].project_id ?? null
})

function onRevieweeAdded() {
  // 快照一致性模型：添加被评估人 = 一次写入最新成员快照 + 建任务树，
  // 成员列表/总览完成率/矩阵/统计均查同一快照。这里只重绘当前所在视图一次。
  const currentCycleId = activeCycleId.value
  viewRefreshKey.value += 1
  projectContext.invalidate()
  void loadOverview(currentCycleId)
}

function hasResultOpeningNode(loaded: ProjectManagementOverview | null) {
  return loaded?.completion_nodes?.some(node => node.key === 'view-result' && node.configured !== false && node.status !== 'unavailable') ?? false
}
function hideResultOpening() {
  const current = overview.value
  const nodes = current?.completion_nodes
  if (!current || !nodes?.some(node => node.key === 'view-result' && node.can_open_result)) return
  overview.value = { ...current, completion_nodes: nodes.map(node =>
    node.key === 'view-result' ? { ...node, can_open_result: false, openable_count: 0 } : node) }
}
function applyOverview(loaded: ProjectManagementOverview) {
  if (route.query.project_id && !loaded.projects.some(project => project.project_id === Number(route.query.project_id))) throw new Error('INVALID_MANAGEMENT_PROJECT')
  overview.value = loaded
  if (loaded.active_cycle) projectContext.setActiveCycleId(loaded.active_cycle.cycle_id)
}

let overviewRequest = 0
let pendingOverviewStatistics: number | null = null
let disposed = false
let contextReady = false
let selectingCycle = false
let normalizingRole = false
const statisticsLoaded = ref(false)
const statisticsLoading = ref(false)
const statisticsError = ref('')
const returnRefreshError = ref('')
function retryOverview(statisticsOnly = false, background = false) {
  projectContext.invalidate()
  void loadOverview(activeCycleId.value, statisticsOnly, background)
}
async function loadOverview(cycleId?: number | null, statisticsOnly = false, background = false, freshStatistics = false) {
  const request = ++overviewRequest
  let key = scopeKey.value
  const version = projectContext.cacheVersion
  const scope = { ...requestedScope.value }
  const includeStatistics = (statisticsOnly || background) && activeTab.value === 'overview'
  pendingOverviewStatistics = includeStatistics ? request : null
  const bypassCache = includeStatistics && (freshStatistics || hasResultOpeningNode(overview.value))
  if (includeStatistics) hideResultOpening()
  loading.value = !statisticsOnly && !background
  statisticsLoading.value = (statisticsOnly && !background) || (background && includeStatistics && !statisticsLoaded.value)
  if (!background) statisticsLoaded.value = false
  statisticsError.value = ''
  returnRefreshError.value = ''
  error.value = ''
  const current = () => !disposed && request === overviewRequest && key === scopeKey.value && version === projectContext.cacheVersion
  try {
    const filters = overviewRequestFilters.value
    const resourceKey = ['management-overview', cycleId, scope, includeStatistics, ...(filters ? [overviewFiltersKey.value] : [])]
    let requestedHere = false
    const loadResource = () => {
      requestedHere = true
      return filters ? projectManagementApi.overview(cycleId ?? undefined, scope, includeStatistics, filters)
        : projectManagementApi.overview(cycleId ?? undefined, scope, includeStatistics)
    }
    let loaded = bypassCache ? await loadResource()
      : await projectContext.loadResource(JSON.stringify(resourceKey), loadResource, 15_000, value => !hasResultOpeningNode(value))
    if (!current()) return
    if (!requestedHere && hasResultOpeningNode(loaded)) {
      loaded = await loadResource()
      if (!current()) return
    }
    if (loaded.active_cycle && cycleId != null && loaded.active_cycle.cycle_id !== cycleId) throw new Error('INVALID_MANAGEMENT_CYCLE')
    if (!route.query.management_role && (loaded.active_role || !loaded.categories)) {
      const role = loaded.active_role || 'project_admin'
      const normalizedKey = JSON.stringify([activeCycleId.value, role, route.query.project_id || ''])
      normalizingRole = true
      try { await router.replace({ query: { ...route.query, management_role: role } }) }
      finally { normalizingRole = false }
      if (disposed || request !== overviewRequest || version !== projectContext.cacheVersion || scopeKey.value !== normalizedKey) return
      key = normalizedKey
    }
    if (!current()) return
    applyOverview(loaded)
    statisticsLoaded.value = includeStatistics
  } catch (failure: any) {
    if (current()) {
      const message = failure?.response?.status === 403 ? '无权访问当前管理范围' : '项目管理加载失败，请稍后重试'
      if (statisticsOnly) {
        overview.value = overview.value ? { ...overview.value, completion_nodes: [] } : null
        statisticsError.value = message
      } else if ([401, 403, 404].includes(failure?.response?.status) || failure?.message?.startsWith('INVALID_MANAGEMENT_')) {
        projectContext.invalidate()
        overview.value = null
        returnCompletion.value = undefined
        timelineRequest++
        timelineNodes.value = []
        timelineLoading.value = false
        error.value = message
      } else if (background) {
        projectContext.clearManagementReturn()
        if (!statisticsLoaded.value && includeStatistics) statisticsError.value = message
        else returnRefreshError.value = '总览刷新失败，当前显示返回前的数据'
      } else {
        overview.value = null
        error.value = message
      }
    }
  } finally {
    if (pendingOverviewStatistics === request) pendingOverviewStatistics = null
    if (!disposed && request === overviewRequest) {
      loading.value = false
      statisticsLoading.value = false
    }
  }
}
watch(overviewFiltersKey, () => {
  statisticsLoaded.value = false
  if (activeTab.value === 'overview' && activeCycle.value) void loadOverview(activeCycleId.value, true)
})
watch([activeTab, loading], () => {
  if (activeTab.value !== 'overview') {
    if (pendingOverviewStatistics === overviewRequest) {
      overviewRequest++
      pendingOverviewStatistics = null
      statisticsLoaded.value = false
    }
    if (hasResultOpeningNode(overview.value)) {
      statisticsLoaded.value = false
      hideResultOpening()
    }
    statisticsLoading.value = false
    statisticsError.value = ''
    return
  }
  if (returnSnapshot && !contextReady) return
  if (!loading.value && activeCycle.value && !statisticsLoaded.value && pendingOverviewStatistics !== overviewRequest && !error.value && !statisticsError.value) void loadOverview(activeCycleId.value, true)
})

function clearScopeState() {
  closeDelegationToast()
  overviewRequest++
  pendingOverviewStatistics = null
  statisticsLoaded.value = false
  statisticsLoading.value = false
  statisticsError.value = ''
  returnRefreshError.value = ''
  timelineRequest++
  returnCompletion.value = undefined
  timelineNodes.value = []
  timelineError.value = ''
  drawerOpen.value = false
  drawerMember.value = null
  drawerSourceTab.value = ''
  drawerActiveTab.value = ''
  memberReminderOpen.value = false
  memberReminderContext.value = null
  closeReminder()
  delegationOpen.value = false
  delegationTasks.value = []
  selectedDelegationMembers.value = []
  revieweeAddOpen.value = false
  focusGroupDialogOpen.value = false
  projectContext.invalidateDrawerDetails()
}
function managementQuery() {
  return {
    ...(activeCycleId.value ? { cycle_id: String(activeCycleId.value) } : {}),
    management_role: managementRole.value,
    ...(route.query.project_id ? { project_id: String(route.query.project_id) } : {}),
  }
}
function cleanMemberQuery() {
  const { rootReviewId: _root, activeTab: _tab, employee_no: _employee, member_project_id: _project, ...query } = route.query
  return query
}
async function selectCycle(rawCycleId: number | string) {
  const cycleId = Number(rawCycleId)
  if (!Number.isSafeInteger(cycleId) || cycleId <= 0 || cycleId === activeCycleId.value) return
  clearScopeState()
  loading.value = true
  selectingCycle = true
  try {
    const navigation = await projectContext.selectCycle(cycleId)
    if (projectContext.activeCycleId !== cycleId) return
    if (!navigation.can_manage) { await router.replace('/performance/workbench'); return }
    const { project_id: _project, ...query } = cleanMemberQuery()
    await router.replace({ query: { ...query, cycle_id: String(cycleId), management_role: managementRole.value, tab: activeTab.value } })
    await loadOverview(cycleId, false)
  } catch { error.value = '项目管理加载失败，请稍后重试' }
  finally { selectingCycle = false; loading.value = false }
}

async function selectNode(node: PerformanceReviewNode) {
  const [role, target] = node.node_id.split(':')
  if (!categories.value.some(category => category.key === role && category.nodes.some(item => item.node_id === node.node_id))) return
  await router.replace({ query: {
    ...cleanMemberQuery(),
    ...managementQuery(),
    management_role: role,
    project_id: target === OVERVIEW_NODE_ID ? undefined : target.replace('project-', ''),
    tab: activeTab.value,
  } })
}

watch([() => route.query.cycle_id, () => route.query.management_role, () => route.query.project_id], async () => {
  if (!contextReady || selectingCycle || normalizingRole || route.name === 'PerformanceProjectReminder') return
  clearScopeState()
  loading.value = true
  const cycleId = Number(route.query.cycle_id) || activeCycleId.value
  const key = JSON.stringify([route.query.cycle_id, route.query.management_role, route.query.project_id])
  try {
    if (cycleId && cycleId !== activeCycleId.value) {
      selectingCycle = true
      try { await projectContext.selectCycle(cycleId) } finally { selectingCycle = false }
    }
    if (key !== JSON.stringify([route.query.cycle_id, route.query.management_role, route.query.project_id])) return
    await loadOverview(cycleId, false)
    if (!error.value) restoreMember()
  } catch { error.value = '项目管理加载失败，请稍后重试'; loading.value = false }
}, { flush: 'sync' })

const timelineNodes = ref<WorkbenchTimelineNode[]>([])
const timelineLoading = ref(false)
const timelineError = ref('')
if (returnSnapshot) {
  applyOverview(returnSnapshot.overview)
  hideResultOpening()
  overviewViewMode.value = returnSnapshot.viewMode
  returnCompletion.value = returnSnapshot.completion
  timelineNodes.value = returnSnapshot.timeline
  statisticsLoaded.value = returnSnapshot.statisticsLoaded ?? true
  loading.value = false
}
let timelineRequest = 0
function formatDateTime(value: string | null) {
  if (!value) return null
  const date = new Date(value)
  const parts = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).formatToParts(date)
    .reduce<Record<string, string>>((result, part) => { result[part.type] = part.value; return result }, {})
  return `${parts.month}/${parts.day} ${parts.hour}:${parts.minute}`
}
async function loadTimeline() {
  const request = ++timelineRequest
  const key = scopeKey.value
  const projectId = selectedProject.value?.project_id
  const cycleId = activeCycle.value?.cycle_id
  const role = managementRole.value as 'hrbp' | 'project_admin'
  const version = projectContext.cacheVersion
  timelineNodes.value = []
  timelineError.value = ''
  timelineLoading.value = false
  if (!projectId || !cycleId || activeTab.value !== 'overview' || loading.value || error.value) return
  timelineLoading.value = true
  const current = () => !disposed && request === timelineRequest && key === scopeKey.value && version === projectContext.cacheVersion
  try {
    const nodes = await projectContext.loadResource(JSON.stringify(['management-timeline', cycleId, role, projectId]), () => projectManagementApi.timeline(cycleId, projectId, role), 15_000)
    if (current()) timelineNodes.value = nodes.map(node => ({
      node_id: node.node_id, node_name: node.node_name,
      range: !node.start_at && !node.end_at ? '时间待配置' : `${formatDateTime(node.start_at) || '--'} - ${formatDateTime(node.end_at) || '--'}`,
      ended: node.status === 'ended', current: node.status === 'in_progress',
    }))
  } catch {
    if (current()) timelineError.value = '项目流程加载失败，请稍后重试'
  } finally {
    if (current()) timelineLoading.value = false
  }
}
watch(() => [scopeKey.value, activeTab.value, loading.value, error.value], () => { void loadTimeline() })

function saveOverviewReturn() {
  if (!activeCycle.value || !overview.value || activeTab.value !== 'overview') return
  projectContext.saveManagementReturn(activeCycle.value.cycle_id, managementRole.value, requestedProject.value, {
    overview: overview.value, statisticsLoaded: statisticsLoaded.value, viewMode: overviewViewMode.value, scrollTop: managementContent.value?.scrollTop || 0,
    timeline: timelineNodes.value,
    completion: completionPanel.value?.returnState() || { department: null, expanded: [], sortKey: '', sortOrder: '', resultView: 'opened' },
  })
}

async function handleCompletionAction(payload: { action: 'remind' | 'enable-result'; nodeKey: string; title: string; description?: string; departmentPath?: string }) {
  emit('completion-action', payload)
  if (payload.action === 'enable-result' && activeCycle.value) {
    reminderContext.value = {
      projectId: memberProjectId.value, cycleId: activeCycle.value.cycle_id, nodeId: 'result-view', nodeType: 'result_view',
      reviewType: 'result_opening', title: '开通绩效结果', sectionTitle: '未开通的被评估人',
      description: '仅可选择当前周期内符合开通条件的被评估人',
    }
    reminderOpen.value = true
    return
  }
  if (payload.action !== 'remind' || !activeCycle.value) return
  saveOverviewReturn()
  const match = payload.description?.match(/完成率：([\d.]+)%[　\s]*\|[　\s]*完成情况：(\d+)\/(\d+)/)
  await router.push({
    name: 'PerformanceProjectReminder',
    query: {
      ...managementQuery(),
      node_key: payload.nodeKey,
      reminder_title: payload.title,
      reminder_description: payload.description || '',
      department: payload.departmentPath || '',
      view: overviewViewMode.value,
      ...(match ? { completion_rate: match[1], completed: match[2], total: match[3] } : {}),
    },
  })
}

async function handleAuthorizationView(item: AuthorizationItem) {
  if (!activeCycle.value) return
  saveOverviewReturn()
  await router.push({ name: item.key === 'calibration-auth' ? 'PerformanceCalibrationAuthorization' : 'PerformanceAuthorizationRecords', query: { ...managementQuery() } })
}

const focusGroupDialogOpen = ref(false)
const focusGroups = ref<PerformanceFocusGroupOverviewItem[]>([])
const canManageFocusGroups = computed(() => focusGroups.value.length > 0)
watch([scopeKey, employeeSwitchEpoch, activeTab, loading, error, () => activeCycle.value?.cycle_id], async ([key, epoch], _previous, onCleanup) => {
  focusGroups.value = []
  focusGroupDialogOpen.value = false
  const cycleId = activeCycleId.value
  if (!cycleId || cycleId !== activeCycle.value?.cycle_id || activeTab.value !== 'overview' || loading.value || error.value) return
  let current = true
  onCleanup(() => { current = false })
  try {
    const result = await performanceFocusGroupApi.overview(cycleId, managementScope.value)
    if (current && key === scopeKey.value && epoch === employeeSwitchEpoch.value) {
      focusGroups.value = result.can_show ? result.groups : []
    }
  } catch {
    // The entry stays hidden when its scope cannot be verified.
  }
}, { immediate: true })

function handleOtherView(item: AuthorizationItem) {
  if (item.key !== 'focus-people' || !canManageFocusGroups.value) return
  focusGroupDialogOpen.value = true
}

function handleOpeningPolicyDisabled() {
  hideResultOpening()
  if (activeTab.value === 'overview' && activeCycle.value) void loadOverview(activeCycleId.value, false, true, true)
}
function closeReminder() {
  reminderOpen.value = false
  reminderContext.value = null
}

function handleReminderFilter() {}

onMounted(async () => {
  const routeCycleId = Number(route.query.cycle_id)
  try {
    if (!projectContext.navigationReady) await projectContext.ensureNavigation(Number.isFinite(routeCycleId) && routeCycleId > 0 ? routeCycleId : undefined)
    if (projectContext.navigation && !projectContext.navigation.can_manage) { await router.replace('/performance/workbench'); return }
    const cycleId = projectContext.activeCycleId
    if (String(route.query.cycle_id || '') !== String(cycleId || '')) await router.replace({ query: { ...route.query, cycle_id: cycleId ? String(cycleId) : undefined } })
    if (returnSnapshot) {
      await nextTick()
      if (managementContent.value) managementContent.value.scrollTop = returnSnapshot.scrollTop
      contextReady = true
      void loadOverview(cycleId, false, true)
      return
    }
    await loadOverview(cycleId)
    if (!error.value) restoreMember()
    contextReady = true
  } catch { error.value = '项目管理加载失败，请稍后重试'; loading.value = false }
})
onBeforeUnmount(() => { disposed = true; closeDelegationToast(); overviewRequest++; timelineRequest++ })
</script>

<style scoped>
:where(.project-management-page, .project-reminder-page, .authorization-records, .calibration-authorization) { font-family: 'Helvetica Neue', Tahoma, 'PingFang SC', 'Microsoft Yahei', Arial, 'Hiragino Sans GB', sans-serif; }

.project-management-page { display: flex; width: 100%; height: 100%; min-width: 0; min-height: 0; flex: 1; overflow: hidden; background: var(--performance-page-surface); }
.management-content { display: flex; flex: 1; min-width: 0; min-height: 0; flex-direction: column; overflow-y: auto; scrollbar-gutter: stable; padding: var(--performance-review-surface-inset) var(--performance-review-surface-inset) var(--spacing-6); background: var(--performance-line-tabs-surface); }
.management-loading { flex: 1; border-radius: var(--radius-lg); }
.management-timeline { padding: var(--spacing-6) var(--spacing-4); margin-bottom: var(--spacing-4); background: var(--color-bg-card); border-radius: var(--radius-lg); }
.management-timeline p { margin: 0; color: var(--color-text-secondary); }
.management-timeline button { border: 0; background: transparent; color: var(--color-primary); cursor: pointer; }
.cycle-overview { display: flex; min-width: 0; flex-direction: column; }
.management-sidebar--pending { visibility: hidden; }
.cycle-overview--fill-tab,
.cycle-overview--fill-tab > .line-tabs,
.cycle-overview--fill-tab > .line-tabs > :deep(.line-tabs-content),
.cycle-overview--fill-tab > .line-tabs > :deep(.line-tabs-content > .line-tabs-pane),
.management-members-surface,
.management-matrix-surface { display: flex; flex: 1 0 auto; flex-direction: column; }
.management-members-surface { min-block-size: var(--performance-project-members-surface-min-height); }
.management-matrix-surface { min-block-size: var(--performance-project-matrix-surface-min-height); }
.management-tab-loading { flex: 1; background: transparent; }
.pane-hint { margin: var(--spacing-4) 0 0; color: var(--color-text-placeholder); font-size: var(--font-size-sm); }
.state-message { display: grid; flex: 1; place-content: center; gap: var(--spacing-2); color: var(--color-text-tertiary); font-size: var(--font-size-md); text-align: center; }
.state-message.error-state { color: var(--performance-completion-error-color); }
.state-message button { justify-self: center; padding: var(--ui-tag-padding-x) var(--spacing-5); border: 0; border-radius: var(--radius-md); background: var(--color-primary); color: var(--performance-button-primary-text); cursor: pointer; }
.panel-hint { margin: var(--spacing-1) 0 0; color: var(--color-text-placeholder); font-size: var(--font-size-sm); }
.reviewee-add-trigger { margin-left: var(--spacing-3); min-width: var(--performance-project-reviewee-add-min-width); }
.reviewee-add-trigger__icon { flex: none; font-size: var(--font-size-md); margin-right: var(--spacing-1); color: var(--performance-button-secondary-text); }
@media (max-width: 45em) { .project-management-page { display: block; overflow: visible; } }
</style>
