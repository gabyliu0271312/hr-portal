<template>
  <div class="workbench-page" :class="{ 'workbench-page--loading': loading }">
    <PerformanceLoadingIndicator v-if="loading" page label="正在加载工作台" />
    <section v-if="devAdminDebug && !loading" class="dev-debug-banner" role="status">
      开发调试模式：绩效管理员可预览全部人员任务
    </section>
    <PerformanceSurfaceCard v-show="!loading" variant="workbench" framed class="workbench-main">
      <PerformanceReferenceCyclePicker variant="workbench" :model-value="projectContext.activeCycleId"
        :title="activeCycle?.cycle_name || '我的绩效周期'" :cycles="projectContext.cycles" @update:model-value="selectCycle" />
      <p v-if="error" role="alert">{{ error }} <UiButton variant="text" @click="retryWorkbench">重新加载</UiButton></p>
      <section v-if="timelineProject" class="timeline-card">
        <PerformanceWorkbenchTimeline :key="timelineProject.project_id" :nodes="projectNodes(timelineProject.project_id)" />
      </section>
      <WorkbenchResultCard v-for="project in projects.filter(project => project.result_published)" :key="project.project_id"
        :project-name="projects.length > 1 ? project.project_name : undefined" @open="router.push(reviewQuery(project.project_id))" />
      <p v-if="!loading && !projects.length && !error" role="status">当前周期暂无相关绩效项目</p>
      <WorkbenchTodoList v-model="todoTab" :pending-count="pendingTodos.length"
        :completed-count="completedTodos.length" :items="visibleTodos" @navigate="navigate" />
    </PerformanceSurfaceCard>

    <aside v-show="!loading" class="workbench-side">
      <WorkbenchQuickLinks v-if="!loading" :groups="quickGroups" @navigate="navigate" />
      <WorkbenchAnnouncementList v-if="announcementEnabled" :items="announcements" :loading="announcementLoading"
        :error="announcementError" @retry="retryAnnouncements" />
    </aside>
    <WorkbenchAnnouncementAckDialog
      v-if="pendingAnnouncement"
      :key="`${announcementCycleRef}-${pendingAnnouncement.id}`"
      :announcement="pendingAnnouncement"
      :submitting="acknowledging"
      :error="acknowledgementError"
      :image-url="announcementImageUrl"
      :image-loading="announcementImageLoading"
      :image-error="announcementImageError"
      @acknowledge="acknowledgeAnnouncement"
      @retry-image="loadAnnouncementImage"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, h, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router'
import { Document } from '@element-plus/icons-vue'
import PerformanceReferenceCyclePicker from '@/components/performance/PerformanceReferenceCyclePicker.vue'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import FileLinkOtherfileOutlinedIcon from '@/components/performance/FileLinkOtherfileOutlinedIcon.vue'
import GroupOutlinedIcon from '@/components/performance/GroupOutlinedIcon.vue'
import InviteTaskIcon from '@/components/performance/InviteTaskIcon.vue'
import ReadinfoOutlinedIcon from '@/components/performance/ReadinfoOutlinedIcon.vue'
import WorkSummaryTaskIcon from '@/components/performance/WorkSummaryTaskIcon.vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceWorkbenchTimeline from '@/components/performance/PerformanceWorkbenchTimeline.vue'
import WorkbenchAnnouncementAckDialog from '@/components/performance/WorkbenchAnnouncementAckDialog.vue'
import PerformanceSurfaceCard from '@/components/performance/PerformanceSurfaceCard.vue'
import WorkbenchResultCard from '@/components/performance/WorkbenchResultCard.vue'
import WorkbenchTodoList, { type WorkbenchTodoItem } from '@/components/performance/WorkbenchTodoList.vue'
import WorkbenchQuickLinks, { type WorkbenchLinkGroup } from '@/components/performance/WorkbenchQuickLinks.vue'
import WorkbenchAnnouncementList from '@/components/performance/WorkbenchAnnouncementList.vue'
import WorkbenchOutlinedIcon from '@/components/performance/WorkbenchOutlinedIcon.vue'
import { isReviewer360Node, isSelfEvaluationNode } from '@/components/performance/performanceExecutorOptions'
import { performanceApi, performanceWorkbenchApi, type PerformanceWorkbenchAnnouncementFeedItem, type PerformanceWorkbenchEntryFeedItem, type PerformanceWorkbenchProject, type PerformanceWorkbenchTaskGroup } from '@/api/performance'
import { usePerformanceProjectContextStore, type PerformanceWorkbenchSnapshot } from '@/stores/performanceProjectContext'
import { formatDisplayDateTime } from '@/utils/datetime'

const focusIcon = () => h(WorkbenchOutlinedIcon, { kind: 'focus' })
const feedbackIcon = () => h(WorkbenchOutlinedIcon, { kind: 'feedback' })
const workflowIcon = () => h(WorkbenchOutlinedIcon, { kind: 'workflow' })
const selfEvaluationIcon = () => h(WorkSummaryTaskIcon, { selfEvaluation: true })
const configuredIcons = new Map<string, Component>([
  ['FileLinkOtherfileOutlined', FileLinkOtherfileOutlinedIcon], ['GroupOutlined', GroupOutlinedIcon],
  ['ReadinfoOutlined', ReadinfoOutlinedIcon], ['SpecialAttentionOutlined', focusIcon],
])

const route = useRoute()
const router = useRouter()
const projectContext = usePerformanceProjectContextStore()
const routeProjectId = Number(route.query.project_id)
if (Number.isFinite(routeProjectId) && routeProjectId > 0) projectContext.setActiveProjectId(routeProjectId)
const todoTab = ref('pending')
const projects = ref<PerformanceWorkbenchProject[]>(projectContext.workbenchProjects || [])
const activeProjectId = computed(() => projectContext.activeProjectId)
const activeCycleId = computed(() => projectContext.activeCycleId)
const navigation = computed(() => !projectContext.navigationLoading && !projectContext.navigationError && projectContext.navigation?.active_cycle?.cycle_id === activeCycleId.value ? projectContext.navigation : null)
const canViewTeamResults = computed(() => Boolean(navigation.value?.can_view_team_results))
const canViewFocusResults = computed(() => Boolean(navigation.value?.can_view_focus_results))
const managementRole = computed(() => navigation.value?.management_roles?.includes('hrbp') ? 'hrbp' : navigation.value?.management_roles?.includes('project_admin') ? 'project_admin' : null)
const snapshots = ref<Record<number, PerformanceWorkbenchSnapshot>>({})
const projectNodes = (projectId: number) => (snapshots.value[projectId]?.timeline || []).map(node => ({ ...node, range: formatRange(node.start_at, node.end_at), ended: node.status === 'ended', current: node.status === 'in_progress' }))
const timelineProject = computed(() => projects.value.reduce<PerformanceWorkbenchProject | null>((earliest, project) => {
  if (!earliest) return project
  const projectStart = Date.parse(project.project_started_at || '')
  const earliestStart = Date.parse(earliest.project_started_at || '')
  const projectTime = Number.isFinite(projectStart) ? projectStart : Number.POSITIVE_INFINITY
  const earliestTime = Number.isFinite(earliestStart) ? earliestStart : Number.POSITIVE_INFINITY
  if (projectTime < earliestTime || (projectTime === earliestTime && project.project_id < earliest.project_id)) return project
  return earliest
}, null))
const projectTodos = (state: 'pending' | 'completed') => projects.value.flatMap(project => (snapshots.value[project.project_id]?.[state] || []).map(todo => ({ ...todo, project_id: project.project_id })))
const pendingTodos = computed(() => {
  const groups: ReturnType<typeof projectTodos>[] = []
  const byStage = new Map<string, ReturnType<typeof projectTodos>>()
  for (const todo of projectTodos('pending')) {
    const stage = todo.cycle_stage?.id
    const existing = stage ? byStage.get(stage) : undefined
    if (existing) existing.push(todo)
    else {
      const group = [todo]
      if (stage) byStage.set(stage, group)
      groups.push(group)
    }
  }
  return groups
})
const completedTodos = computed(() => projectTodos('completed'))
const loading = ref(true)
const error = ref('')
const devAdminDebug = ref(false)
const activeCycle = computed(() => projectContext.cycles.find(cycle => cycle.cycle_id === projectContext.activeCycleId))
const visibleTodos = computed<WorkbenchTodoItem[]>(() => {
  const pending = todoTab.value === 'pending'
  return (pending ? pendingTodos.value : completedTodos.value.map(todo => [todo])).map(group => {
    const todo = group[0]!
    const stage = pending ? todo.cycle_stage : undefined
    const grouped = group.length > 1
    const dueAt = grouped ? undefined : todo.due_at || snapshots.value[todo.project_id]?.timeline.find(node => node.node_id === todo.node_id)?.end_at
    const formatted = formatDisplayDateTime(dueAt, '')
    const showCount = !grouped && ((todo.node_type === 'evaluation' && !isSelfEvaluationNode(todo)) || todo.node_type === 'result_communication')
    const overdue = pending && !grouped && todo.overdue_count > 0
    return {
      key: stage ? `cycle-stage:${stage.id}` : `${todo.project_id}-${todo.node_id}-${todo.task_id ?? ''}`,
      name: stage?.name || todo.node_name,
      href: stage ? `/performance/review?${new URLSearchParams({ cycle_id: String(activeCycleId.value || ''), cycle_stage: stage.id })}` : todoHref(todo),
      icon: resolveTodoIcon(todo),
      deadlineLabel: overdue ? `逾期 ${todo.overdue_count} 人` : pending ? resolveDeadlineLabel(dueAt) : '',
      overdue,
      dueAt: grouped ? '按项目查看' : formatted ? `${formatted}（GMT+8）` : '未配置',
      pendingCount: showCount ? todo.pending_count : undefined,
    }
  })
})
const configuredEntries = ref<PerformanceWorkbenchEntryFeedItem[]>([])
const quickGroups = computed<WorkbenchLinkGroup[]>(() => {
  function shortcut(label: string, route: RouteLocationRaw, icon: Component, tone?: 'is-success' | 'is-warning') {
    return { label, route, icon, tone, href: router.resolve(route).href }
  }
  function resultsScope(kind: 'team' | 'focus') {
    return { name: 'PerformanceReview', query: { cycle_id: String(activeCycleId.value), node: `__${kind}-results__`, tab: 'members' } }
  }
  const groups: WorkbenchLinkGroup[] = []
  const eligible = projects.value.filter(project => project.has_own_result_view)
  const ownProject = eligible.find(project => project.project_id === activeProjectId.value) ?? eligible[0]
  if (ownProject) groups.push({ label: '我的绩效', items: [shortcut('我的绩效结果', reviewQuery(ownProject.project_id), FileLinkOtherfileOutlinedIcon)] })
  if (canViewFocusResults.value) groups.push({ label: '重点关注人员', items: [shortcut('重点关注人员的绩效结果', resultsScope('focus'), focusIcon, 'is-success')] })
  if (canViewTeamResults.value) groups.push({ label: '我管理的团队', items: [shortcut('我团队成员的绩效', resultsScope('team'), GroupOutlinedIcon)] })
  if (managementRole.value) {
    const query = { cycle_id: String(activeCycleId.value), management_role: managementRole.value }
    groups.push({ label: '我支持的团队', items: [
      shortcut('评估进展及催办', { name: 'PerformanceProjectManagement', query: { ...query, tab: 'overview' } }, ReadinfoOutlinedIcon, 'is-warning'),
      shortcut('我团队成员的绩效', { name: 'PerformanceProjectManagement', query: { ...query, tab: 'members' } }, GroupOutlinedIcon),
    ] })
  }
  if (configuredEntries.value.length) groups.push({ label: '更多入口', items: configuredEntries.value.map(item => ({
    key: item.id, label: item.title, href: item.link, external: /^https?:/i.test(item.link),
    icon: configuredIcons.get(item.icon || '') || FileLinkOtherfileOutlinedIcon,
  })) })
  return groups
})
const announcements = ref<PerformanceWorkbenchAnnouncementFeedItem[]>([])
const announcementEnabled = ref(true)
const announcementLoading = ref(false)
const announcementError = ref('')
const announcementCycleRef = ref<string | null>(null)
const acknowledging = ref(false)
const acknowledgementError = ref('')
const announcementImageUrl = ref('')
const announcementImageLoading = ref(false)
const announcementImageError = ref(false)
const pendingAnnouncement = computed(() => announcementEnabled.value && activeCycleId.value && announcementCycleRef.value
  ? announcements.value.find(item => item.require_ack && !item.acknowledged) || null : null)
let selectionVersion = 0
let announcementVersion = 0
let imageVersion = 0
function clearAnnouncementImage() {
  imageVersion += 1
  if (announcementImageUrl.value) URL.revokeObjectURL(announcementImageUrl.value)
  announcementImageUrl.value = ''
  announcementImageLoading.value = false
  announcementImageError.value = false
}
function resetAnnouncements() {
  announcementVersion += 1
  announcements.value = []
  announcementCycleRef.value = null
  announcementLoading.value = false
  announcementError.value = ''
  acknowledging.value = false
  acknowledgementError.value = ''
  clearAnnouncementImage()
}
watch(() => projectContext.cacheVersion, resetAnnouncements, { flush: 'sync' })
watch(() => projectContext.cacheVersion, () => { configuredEntries.value = []; void loadEntries() })
watch(() => pendingAnnouncement.value?.id, () => { void loadAnnouncementImage() })

watch(activeCycleId, (cycleId) => {
  loading.value = Boolean(cycleId)
  error.value = ''
  projects.value = []
  selectionVersion += 1
  snapshots.value = {}
  resetAnnouncements()
}, { flush: 'sync' })

function formatRange(startAt: string | null, endAt: string | null) {
  function endpoint(value: string | null) {
    const date = formatDisplayDateTime(value, '')
    return date ? `${date.slice(5).replace('-', '/')}（GMT+8）` : ''
  }
  const start = endpoint(startAt)
  const end = endpoint(endAt)
  return start || end ? `${start || '--'} - ${end || '--'}` : '时间待配置'
}
async function loadEntries() {
  const identity = projectContext.cacheVersion
  try {
    const items = await performanceWorkbenchApi.entries()
    if (!disposed.value && identity === projectContext.cacheVersion) configuredEntries.value = items
  } catch {
    if (!disposed.value && identity === projectContext.cacheVersion) configuredEntries.value = []
  }
}
function retryAnnouncements() {
  const cycleRef = projects.value.find(project => project.cycle_ref)?.cycle_ref
  return loadAnnouncements(cycleRef, activeCycleId.value || undefined)
}
function loadAnnouncements(cycleRef?: string | null, cycleId?: number) {
  resetAnnouncements()
  const version = announcementVersion
  const cacheVersion = projectContext.cacheVersion
  const currentCycleId = activeCycleId.value
  const current = () => !disposed.value && version === announcementVersion && cacheVersion === projectContext.cacheVersion && currentCycleId === activeCycleId.value
  announcementEnabled.value = true
  announcementLoading.value = true
  const request = cycleRef ? performanceWorkbenchApi.announcements(cycleRef) : performanceWorkbenchApi.announcements(undefined, cycleId)
  return request.then((feed) => {
    if (!current()) return
    announcementEnabled.value = feed.announcement_enabled
    announcementCycleRef.value = feed.cycle_ref || cycleRef || projects.value.find(project => project.cycle_ref)?.cycle_ref || null
    announcements.value = feed.announcement_enabled ? [...feed.items].sort((a, b) => a.display_order - b.display_order || a.id - b.id) : []
  }).catch(() => {
    if (!current()) return
    announcementError.value = '公告加载失败，请稍后重试'
  }).finally(() => { if (current()) announcementLoading.value = false })
}
async function acknowledgeAnnouncement() {
  const item = pendingAnnouncement.value
  const cycleRef = announcementCycleRef.value
  if (!item || !cycleRef || acknowledging.value) return
  const version = announcementVersion
  acknowledging.value = true
  acknowledgementError.value = ''
  try {
    const result = await performanceWorkbenchApi.acknowledge(item.id, cycleRef)
    if (disposed.value || version !== announcementVersion) return
    if (!result.acknowledged) throw new Error('acknowledgement failed')
    announcements.value = announcements.value.map(announcement => announcement.id === item.id ? { ...announcement, acknowledged: true } : announcement)
  } catch {
    if (!disposed.value && version === announcementVersion) acknowledgementError.value = '知悉失败，请重试'
  } finally {
    if (version === announcementVersion) acknowledging.value = false
  }
}
async function loadAnnouncementImage() {
  clearAnnouncementImage()
  const imageId = pendingAnnouncement.value?.image_id
  if (!imageId) return
  const version = imageVersion
  const feedVersion = announcementVersion
  const cycleRef = announcementCycleRef.value
  announcementImageLoading.value = true
  try {
    const blob = await performanceWorkbenchApi.announcementImage(imageId, cycleRef)
    if (disposed.value || version !== imageVersion || feedVersion !== announcementVersion) return
    announcementImageUrl.value = URL.createObjectURL(blob)
  } catch {
    if (!disposed.value && version === imageVersion && feedVersion === announcementVersion) announcementImageError.value = true
  } finally {
    if (version === imageVersion) announcementImageLoading.value = false
  }
}
function resolveDeadlineLabel(dueAt?: string | null) {
  if (!dueAt) return ''
  const time = Date.parse(dueAt.includes('T') && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(dueAt) ? `${dueAt}Z` : dueAt)
  if (!Number.isFinite(time)) return ''
  const remaining = time - Date.now()
  if (remaining <= 0) return '截止时间已到'
  const days = Math.ceil(remaining / 86_400_000)
  return days <= 3 ? `${days} 天内截止` : ''
}
function resolveTodoIcon(todo: PerformanceWorkbenchTaskGroup): Component {
  const type = todo.node_type
  if (type === 'work_summary') return WorkSummaryTaskIcon
  if (type.includes('invite')) return InviteTaskIcon
  if (isReviewer360Node(todo)) return feedbackIcon
  if (isSelfEvaluationNode(todo)) return selfEvaluationIcon
  if (type.includes('communication') || type.includes('evaluation')) return workflowIcon
  return Document
}
function restoreSnapshots() {
  snapshots.value = Object.fromEntries(projects.value.map(project => [project.project_id, projectContext.workbenchSnapshot(project.project_id) || { timeline: [], pending: [], completed: [] }]))
}
restoreSnapshots()

const disposed = ref(false)
onBeforeUnmount(() => { disposed.value = true; selectionVersion += 1; resetAnnouncements() })
function reviewQuery(projectId = activeProjectId.value) { return { name: 'PerformanceReview', query: { entry: 'results', cycle_id: String(activeCycleId.value || ''), project_id: String(projectId || '') } } }
function todoHref(todo: { project_id: number; node_id: string }) {
  const query = new URLSearchParams({ cycle_id: String(activeCycleId.value || ''), project_id: String(todo.project_id), node: todo.node_id })
  return `/performance/review?${query.toString()}`
}
function navigate(href: string, event: MouseEvent, route?: RouteLocationRaw) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  void router.push(route ?? href)
}
async function loadCycle() {
  if (disposed.value) return
  const version = ++selectionVersion
  const cycleId = projectContext.activeCycleId
  const cacheVersion = projectContext.cacheVersion
  if (!cycleId) { void loadAnnouncements(); error.value = '当前没有可用的绩效周期'; loading.value = false; return }
  const cachedProjects = projectContext.workbenchProjects
  if (cachedProjects) projects.value = cachedProjects
  restoreSnapshots()
  loading.value = !projects.value.length
  error.value = ''
  try {
    void loadAnnouncements(undefined, cycleId)
    const summary = await projectContext.loadResource(`workbench-summary:${cycleId}`, () => performanceWorkbenchApi.summary(cycleId))
    const loadedProjects = summary.projects
    if (version !== selectionVersion || cycleId !== projectContext.activeCycleId || cacheVersion !== projectContext.cacheVersion) return
    if (disposed.value) return
    projects.value = loadedProjects
    projectContext.setWorkbenchProjects(loadedProjects)
    snapshots.value = Object.fromEntries(Object.entries(summary.snapshots).map(([projectId, snapshot]) => [Number(projectId), snapshot]))
    for (const [projectId, snapshot] of Object.entries(summary.snapshots)) projectContext.setWorkbenchSnapshot(Number(projectId), snapshot)
    const preferredId = activeProjectId.value && loadedProjects.some(project => project.project_id === activeProjectId.value)
      ? activeProjectId.value
      : loadedProjects[0]?.project_id || null
    projectContext.setActiveProjectId(preferredId)
    const preferredProject = loadedProjects.find(project => project.project_id === preferredId)
    if (!announcementCycleRef.value && preferredProject?.cycle_ref) announcementCycleRef.value = preferredProject.cycle_ref
    if (!preferredId) return
    if (String(route.query.project_id || '') !== String(preferredId)) await router.replace({ query: { ...route.query, cycle_id: cycleId ? String(cycleId) : undefined, project_id: String(preferredId) } })
  } catch {
    if (version === selectionVersion) error.value = '工作台数据加载失败，请稍后重试'
  } finally {
    if (version === selectionVersion) loading.value = false
  }
}
async function selectCycle(rawCycleId: number | string) {
  const cycleId = Number(rawCycleId)
  if (!Number.isFinite(cycleId) || cycleId <= 0 || cycleId === projectContext.activeCycleId) return
  try {
    await projectContext.selectCycle(cycleId)
    if (projectContext.activeCycleId !== cycleId) return
    await router.replace({ query: { cycle_id: String(cycleId) } })
    await loadCycle()
  } catch {
    if (projectContext.activeCycleId === cycleId) {
      error.value = projectContext.navigationError || '工作台数据加载失败，请稍后重试'
      loading.value = false
    }
  }
}
async function retryWorkbench() {
  loading.value = true
  error.value = ''
  try {
    if (!navigation.value) await projectContext.ensureNavigation()
    await loadCycle()
  } catch {
    error.value = projectContext.navigationError || '工作台数据加载失败，请稍后重试'
    loading.value = false
  }
}
onMounted(async () => {
  void loadEntries()
  void projectContext.loadResource('access-context', () => performanceApi.getAccessContext(), 30_000)
    .then((context) => { devAdminDebug.value = Boolean(context.dev_admin_debug) })
    .catch(() => { devAdminDebug.value = false })
  try {
    const routeCycleId = Number(route.query.cycle_id)
    if (!projectContext.navigationReady) await projectContext.ensureNavigation(Number.isFinite(routeCycleId) && routeCycleId > 0 ? routeCycleId : undefined)
    if (disposed.value) return
    const cycleId = projectContext.activeCycleId
    if (String(route.query.cycle_id || '') !== String(cycleId || '')) await router.replace({ query: { ...route.query, cycle_id: cycleId ? String(cycleId) : undefined } })
    await loadCycle()
  } catch {
    error.value = projectContext.navigationError || '工作台数据加载失败，请稍后重试'
    loading.value = false
  }
})
</script>

<style scoped>
.dev-debug-banner { grid-column: 1 / -1; padding: var(--spacing-2) var(--spacing-3); border: var(--performance-workbench-hairline) solid var(--color-warning-border); border-radius: var(--radius-md); background: var(--color-warning-light); color: var(--performance-workbench-debug-text); font-size: var(--font-size-sm); }
.workbench-page { display: grid; grid-template-columns: minmax(var(--performance-workbench-main-min-width), 1fr) var(--performance-workbench-sidebar-width); align-items: start; align-self: flex-start; gap: var(--spacing-3); width: min(var(--performance-workbench-max-width), calc(100% - 2 * var(--performance-workbench-page-inset))); min-height: 100%; margin: 0 auto; padding: var(--performance-workbench-page-inset) 0; color: var(--color-text-primary); font-family: var(--performance-ui-font-family); }
.workbench-main, .workbench-side { min-width: 0; }
.workbench-side { display: grid; align-content: start; gap: var(--spacing-3); }
.timeline-card { margin-bottom: var(--performance-workbench-timeline-bottom-gap); padding: calc(var(--spacing-5) + var(--performance-workbench-hairline)) calc(var(--spacing-6) + var(--performance-workbench-hairline)); border-radius: var(--radius-lg); box-shadow: var(--performance-workbench-card-outline); }
.workbench-page :deep(.performance-workbench-icon-tile) { display: grid; width: var(--performance-workbench-icon-tile-size); height: var(--performance-workbench-icon-tile-size); flex: 0 0 var(--performance-workbench-icon-tile-size); place-items: center; border-radius: var(--radius-lg); background: var(--ui-page-background); color: var(--color-primary); }
.workbench-page :deep(.performance-workbench-icon-tile svg) { display: block; width: var(--spacing-6); height: var(--spacing-6); }
@media (max-width: 64.5rem) { .workbench-page { grid-template-columns: minmax(0, 1fr); } .timeline-card { padding-inline: calc(var(--spacing-3) + var(--performance-workbench-hairline)); } }
.workbench-page--loading { grid-template-columns: minmax(0, 1fr); align-items: stretch; width: 100%; padding: 0; background: var(--color-bg-card); }
</style>
