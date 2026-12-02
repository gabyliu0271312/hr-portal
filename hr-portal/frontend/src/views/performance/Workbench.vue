<template>
  <div class="workbench-page">
    <section v-if="devAdminDebug" class="dev-debug-banner" role="status">
      开发调试模式：绩效管理员可预览全部人员任务
    </section>
    <section class="workbench-main">
      <div class="cycle-picker-row">
        <el-dropdown trigger="click" @command="selectCycle">
          <button class="cycle-picker" type="button">
            <span class="cycle-picker-text">{{ activeCycle?.cycle_name || '我的绩效周期' }}</span>
            <DownOutlinedIcon class="cycle-picker-icon" />
          </button>
          <template #dropdown>
            <el-dropdown-menu class="project-menu">
              <el-dropdown-item
                v-for="cycle in projectContext.cycles"
                :key="cycle.cycle_id"
                :command="cycle.cycle_id"
                :class="{ selected: cycle.cycle_id === projectContext.activeCycleId }"
              >
                <div class="project-option">
                  <strong>{{ cycle.cycle_name }}</strong>
                  <span>{{ formatRange(cycle.cycle_start_at, cycle.cycle_end_at) }}</span>
                  <em v-if="cycle.cycle_id === projectContext.activeCycleId">当前周期</em>
                </div>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>

      <p v-if="error" role="alert">{{ error }} <button type="button" @click="retryWorkbench">重新加载</button></p>
      <section v-if="timelineProject || loading" class="timeline-section">
        <div class="timeline-card">
          <div class="timeline-card-content">
            <div v-if="loading && !timelineProject" class="timeline-placeholder" role="status">
              <span>正在加载绩效流程…</span>
              <el-skeleton :rows="2" animated aria-hidden="true" />
            </div>
            <PerformanceWorkbenchTimeline v-else-if="timelineProject" :nodes="projectNodes(timelineProject.project_id)" />
          </div>
        </div>
      </section>
      <section v-for="project in projects.filter(project => project.result_published)" :key="project.project_id" class="project-section">
        <section class="result-card">
          <div class="result-icon"><el-icon><Document /></el-icon></div>
          <div class="result-copy">
            <strong>{{ project.project_name }} · 查看绩效结果</strong>
            <span>查看你的绩效评估结果，请注意信息保密</span>
          </div>
          <UiButton variant="secondary" @click="goToResults(project.project_id)">查看</UiButton>
        </section>
      </section>
      <p v-if="!loading && !projects.length && !error" role="status">当前周期暂无相关绩效项目</p>

      <section class="todo-section">
        <p class="todo-title">我的待办</p>
        <div class="todo-card">
          <div v-if="!loading" class="todo-tabs" role="tablist">
            <button :class="{ active: todoTab === 'pending' }" type="button" @click="todoTab = 'pending'">
              待完成 ({{ pendingCount }})
            </button>
            <button :class="{ active: todoTab === 'completed' }" type="button" @click="todoTab = 'completed'">
              已完成 ({{ completedCount }})
            </button>
          </div>
          <div v-if="visibleTodos.length" class="todo-list">
            <a v-for="todo in visibleTodos" :key="`${todo.project_id}-${todo.node_id}-${todo.task_id || todo.completed}`" class="todo-item" :href="todoHref(todo)" @click="openTodo(todo, $event)">
              <span class="todo-icon"><component :is="todo.icon" /></span>
              <span class="todo-content">
                <span class="todo-heading">
                  <small v-if="projects.length > 1" class="todo-project">{{ todo.project_name }}</small>
                  <span class="todo-name">{{ todo.node_name }}</span>
                  <em v-if="todo.deadline_label">{{ todo.deadline_label }}</em>
                </span>
                <small>截止时间: {{ todo.display_due_at }}（GMT+8）</small>
              </span>
              <span class="todo-action">{{ todoTab === 'pending' ? '去完成' : '查看' }}</span>
            </a>
          </div>
          <div v-else class="todo-empty" role="status">
            {{ loading ? '正在加载待办…' : '暂无内容' }}
            <el-skeleton v-if="loading" :rows="2" animated aria-hidden="true" />
          </div>
        </div>
      </section>
    </section>

    <aside class="workbench-side">
      <section class="side-card quick-card">
        <div class="quick-title">快捷入口</div>
        <div v-if="loading" role="status">
          <span>正在加载快捷入口…</span>
          <el-skeleton :rows="2" animated aria-hidden="true" />
        </div>
        <template v-else>
        <div class="quick-group">
          <div class="quick-group-label">我的绩效</div>
          <button class="quick-link" type="button" @click="goToResults()">
            <span class="quick-icon-slot"><FileLinkOtherfileOutlinedIcon /></span>
            <div class="quick-link-text">我的绩效结果</div>
            <span class="quick-result-spacer" aria-hidden="true"></span>
            <RightOutlinedIcon class="chevron" />
          </button>
        </div>
        <div v-if="canViewFocusResults" class="quick-group">
          <div class="quick-group-label">重点关注人员</div>
          <button class="quick-link" type="button" @click="openResultScope('focus')">
            <span class="quick-icon-slot"><GroupOutlinedIcon /></span>
            <div class="quick-link-text">重点关注人员的绩效结果</div>
            <RightOutlinedIcon class="chevron" />
          </button>
        </div>
        <div v-if="canViewTeamResults" class="quick-group">
          <div class="quick-group-label">我管理的团队</div>
          <button class="quick-link" type="button" @click="openResultScope('team')">
            <span class="quick-icon-slot"><GroupOutlinedIcon /></span>
            <div class="quick-link-text">我团队成员的绩效</div>
            <RightOutlinedIcon class="chevron" />
          </button>
        </div>
        <div v-if="managementRole" class="quick-group">
          <div class="quick-group-label">我支持的团队</div>
          <button class="quick-link" type="button" @click="openManagement('overview')">
            <span class="quick-icon-slot is-warning"><ReadinfoOutlinedIcon /></span>
            <div class="quick-link-text">评估进展及催办</div>
            <RightOutlinedIcon class="chevron" />
          </button>
          <button class="quick-link" type="button" @click="openManagement('members')">
            <span class="quick-icon-slot"><GroupOutlinedIcon /></span>
            <div class="quick-link-text">我团队成员的绩效</div>
            <RightOutlinedIcon class="chevron" />
          </button>
        </div>
        </template>
      </section>
      <section v-if="announcementEnabled" class="side-card announcement-card">
        <h2>公告</h2>
        <div v-if="announcementLoading" class="announcement-state">正在加载公告...</div>
        <div v-else-if="announcementError" class="announcement-state" role="alert">
          {{ announcementError }} <UiButton variant="text" @click="retryAnnouncements">重试</UiButton>
        </div>
        <template v-else-if="announcements.length">
          <a
            v-for="announcement in announcements"
            :key="announcement.id"
            class="announcement-link"
            :href="announcement.link"
            :target="isExternalLink(announcement.link) ? '_blank' : undefined"
            :rel="isExternalLink(announcement.link) ? 'noreferrer' : undefined"
            @mouseenter="showAnnouncementTitle($event, announcement.title)"
            @focus="showAnnouncementTitle($event, announcement.title)"
            @mouseleave="announcementAnchor = null"
            @blur="announcementAnchor = null"
          >
            <span>{{ announcement.title }}</span><small v-if="announcement.require_ack && announcement.acknowledged" class="announcement-ack-status">已知悉</small><time>{{ formatAnnouncementTime(announcement.updated_at) }}</time>
          </a>
        </template>
        <div v-else class="announcement-state">暂无公告</div>
      </section>
    </aside>
    <PerformancePopover :visible="Boolean(announcementAnchor)" :anchor="announcementAnchor" width="auto" @close="announcementAnchor = null">{{ announcementTitle }}</PerformancePopover>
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
import { computed, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Document, Tickets, User } from '@element-plus/icons-vue'
import DownOutlinedIcon from '@/components/performance/DownOutlinedIcon.vue'
import FileLinkOtherfileOutlinedIcon from '@/components/performance/FileLinkOtherfileOutlinedIcon.vue'
import GroupOutlinedIcon from '@/components/performance/GroupOutlinedIcon.vue'
import InviteTaskIcon from '@/components/performance/InviteTaskIcon.vue'
import ReadinfoOutlinedIcon from '@/components/performance/ReadinfoOutlinedIcon.vue'
import RightOutlinedIcon from '@/components/performance/RightOutlinedIcon.vue'
import WorkSummaryTaskIcon from '@/components/performance/WorkSummaryTaskIcon.vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceWorkbenchTimeline from '@/components/performance/PerformanceWorkbenchTimeline.vue'
import WorkbenchAnnouncementAckDialog from '@/components/performance/WorkbenchAnnouncementAckDialog.vue'
import PerformancePopover from '@/components/performance/PerformancePopover.vue'
import { performanceApi, performanceWorkbenchApi, type PerformanceWorkbenchAnnouncementFeedItem, type PerformanceWorkbenchProject, type PerformanceWorkbenchTaskGroup } from '@/api/performance'
import { usePerformanceProjectContextStore, type PerformanceWorkbenchSnapshot } from '@/stores/performanceProjectContext'

interface ProjectTodo extends PerformanceWorkbenchTaskGroup {
  project_id: number
  project_name: string
}
interface Todo extends ProjectTodo {
  completed: boolean
  icon: Component
  deadline_label: string
  display_due_at: string
}

const route = useRoute()
const router = useRouter()
const projectContext = usePerformanceProjectContextStore()
const routeProjectId = Number(route.query.project_id)
if (Number.isFinite(routeProjectId) && routeProjectId > 0) projectContext.setActiveProjectId(routeProjectId)
const todoTab = ref<'pending' | 'completed'>('pending')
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
const projectTodos = (state: 'pending' | 'completed') => projects.value.flatMap(project => (snapshots.value[project.project_id]?.[state] || []).map(todo => ({ ...todo, project_id: project.project_id, project_name: project.project_name })))
const pendingTodos = computed(() => projectTodos('pending'))
const completedTodos = computed(() => projectTodos('completed'))
const loading = ref(true)
const error = ref('')
const devAdminDebug = ref(false)
const activeCycle = computed(() => projectContext.cycles.find(cycle => cycle.cycle_id === projectContext.activeCycleId))
const visibleTodos = computed<Todo[]>(() => (todoTab.value === 'pending' ? pendingTodos.value : completedTodos.value).map((todo) => {
  const dueAt = todo.due_at || snapshots.value[todo.project_id]?.timeline.find((node) => node.node_id === todo.node_id)?.end_at || null
  return {
    ...todo,
    due_at: dueAt,
    completed: todoTab.value === 'completed',
    icon: resolveTodoIcon(todo.node_type),
    deadline_label: resolveDeadlineLabel(todo, dueAt),
    display_due_at: formatDueAt(dueAt),
  }
}))
const pendingCount = computed(() => pendingTodos.value.length)
const completedCount = computed(() => completedTodos.value.length)
const announcements = ref<PerformanceWorkbenchAnnouncementFeedItem[]>([])
const announcementEnabled = ref(true)
const announcementLoading = ref(false)
const announcementError = ref('')
const announcementCycleRef = ref<string | null>(null)
const acknowledging = ref(false)
const acknowledgementError = ref('')
const announcementAnchor = ref<HTMLElement | null>(null)
const announcementTitle = ref('')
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
  announcementAnchor.value = null
  clearAnnouncementImage()
}
watch(() => projectContext.cacheVersion, resetAnnouncements, { flush: 'sync' })
watch(() => pendingAnnouncement.value?.id, () => { void loadAnnouncementImage() })

watch(activeCycleId, (cycleId) => {
  loading.value = Boolean(cycleId)
  error.value = ''
  projects.value = []
  selectionVersion += 1
  snapshots.value = {}
  resetAnnouncements()
}, { flush: 'sync' })

function formatDateTime(value: string | null) {
  if (!value) return null
  const date = new Date(value)
  const pad = (number: number) => String(number).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
function formatRange(startAt: string | null, endAt: string | null) {
  if (!startAt && !endAt) return '时间待配置'
  return `${formatDateTime(startAt) || '--'} - ${formatDateTime(endAt) || '--'}`
}
function formatAnnouncementTime(value: string) {
  const updatedAt = new Date(value).getTime()
  if (Number.isNaN(updatedAt)) return ''
  const elapsedDays = Math.max(0, Math.floor((Date.now() - updatedAt) / 86_400_000))
  if (elapsedDays === 0) return '今天'
  if (elapsedDays < 30) return `${elapsedDays}天前`
  if (elapsedDays < 365) return `${Math.floor(elapsedDays / 30)}个月前`
  return `${Math.floor(elapsedDays / 365)}年前`
}
function isExternalLink(link: string) {
  return /^(https?:|mailto:)/i.test(link)
}
function showAnnouncementTitle(event: Event, title: string) {
  announcementAnchor.value = event.currentTarget as HTMLElement
  announcementTitle.value = title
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
function formatDueAt(value: string | null) {
  if (!value) return '未配置'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '未配置'
  const pad = (number: number) => String(number).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
function resolveDeadlineLabel(todo: PerformanceWorkbenchTaskGroup, dueAt: string | null) {
  if (todo.overdue_count > 0) return `逾期 ${todo.overdue_count} 人`
  if (!dueAt) return ''
  const due = new Date(dueAt)
  if (Number.isNaN(due.getTime())) return ''
  const remainingDays = Math.ceil((due.getTime() - Date.now()) / 86_400_000)
  return remainingDays > 0 && remainingDays <= 3 ? `${remainingDays} 天内截止` : ''
}
function resolveTodoIcon(nodeType: string): Component {
  if (nodeType === 'work_summary') return WorkSummaryTaskIcon
  if (nodeType === 'reviewer_360_invite' || nodeType.includes('invite')) return InviteTaskIcon
  if (nodeType.includes('communication')) return Tickets
  if (nodeType.includes('evaluation')) return User
  return Document
}
function restoreSnapshots() {
  snapshots.value = Object.fromEntries(projects.value.map(project => [project.project_id, projectContext.workbenchSnapshot(project.project_id) || { timeline: [], pending: [], completed: [] }]))
}
restoreSnapshots()

const disposed = ref(false)
onBeforeUnmount(() => { disposed.value = true; selectionVersion += 1; resetAnnouncements() })
function reviewQuery(entry: string, projectId = activeProjectId.value) { return { name: 'PerformanceReview', query: { entry, cycle_id: String(activeCycleId.value || ''), project_id: String(projectId || '') } } }
function goToResults(projectId?: number) { router.push(reviewQuery('results', projectId)) }
function openResultScope(kind: 'team' | 'focus') {
  if (!(kind === 'team' ? canViewTeamResults.value : canViewFocusResults.value)) return
  router.push({ name: 'PerformanceReview', query: { cycle_id: String(activeCycleId.value), node: kind === 'team' ? '__team-results__' : '__focus-results__', tab: 'members' } })
}
function openManagement(tab: 'overview' | 'members') {
  if (!managementRole.value) return
  router.push({ name: 'PerformanceProjectManagement', query: { cycle_id: String(activeCycleId.value), management_role: managementRole.value, tab } })
}
function todoHref(todo: Todo) {
  const query = new URLSearchParams({ cycle_id: String(activeCycleId.value || ''), project_id: String(todo.project_id), node: todo.node_id })
  return `/performance/review?${query.toString()}`
}

function openTodo(todo: Todo, event?: MouseEvent) {
  if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0)) return
  event?.preventDefault()
  event?.stopPropagation()
  void router.push(todoHref(todo))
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
.dev-debug-banner { grid-column: 1 / -1; padding: 8px 12px; border: 1px solid var(--color-warning-border); border-radius: 6px; background: var(--color-warning-light); color: var(--performance-workbench-debug-text); font-size: 13px; }
.workbench-page { display: grid; grid-template-columns: minmax(640px, 1fr) 340px; align-items: start; gap: 12px; width: min(1408px, calc(100vw - 40px)); min-width: 992px; max-width: 1408px; min-height: 100%; margin: 0 auto; padding: 18px 0 32px; background: var(--performance-page-surface); color: var(--color-text-primary); }
.workbench-main { display: flex; min-width: 0; width: auto; flex-direction: column; padding: 20px; border: 0.666667px solid transparent; border-radius: 12px; background: var(--color-bg-card); box-shadow: rgba(31, 35, 41, 0.03) 0 4px 16px 4px, rgba(31, 35, 41, 0.02) 0 4px 8px 0, rgba(31, 35, 41, 0.02) 0 2px 4px -4px; }
.cycle-picker-row { margin: 0 0 16px; }
.cycle-picker { display: inline-flex; min-width: 0; max-width: 760px; align-items: center; gap: 8px; padding: 0; border: 0; background: transparent; cursor: pointer; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; }
.cycle-picker-text { overflow: hidden; color: var(--color-text-primary); font-size: 20px; font-weight: 600; line-height: 26px; text-overflow: ellipsis; white-space: nowrap; }
.cycle-picker-icon { width: 20px; height: 20px; flex: 0 0 20px; color: var(--color-text-tertiary); }
.project-title { margin: 0 0 12px; color: var(--color-text-primary); font-size: 16px; font-weight: 600; }
.project-section { margin-bottom: 24px; }
.todo-project { overflow: hidden; max-width: 40%; text-overflow: ellipsis; white-space: nowrap; }
.timeline-card, .side-card { border: 1px solid var(--perf-n-300); border-radius: 8px; background: var(--color-bg-card); box-shadow: none; }
.timeline-card { margin-bottom: 28px; padding: 24px; overflow: hidden; border-width: 0.666667px; box-shadow: none; }
.timeline-placeholder { display: grid; min-height: 86px; place-items: center; color: var(--color-text-secondary); font-size: 14px; }
.timeline-card-content { margin: -4px 0; }
.result-card { display: flex; align-items: center; gap: 22px; margin-top: 14px; padding: 24px 30px; border: 1px solid var(--color-border-light); border-radius: 12px; background: var(--color-bg-card); box-shadow: 0 5px 18px rgb(26 41 70 / 3%); }
.result-icon { display: grid; flex: 0 0 auto; width: 56px; height: 56px; place-items: center; border-radius: 12px; background: var(--color-bg-hover); color: var(--color-primary); font-size: 27px; }
.result-copy { display: grid; flex: 1; gap: 8px; }
.result-copy strong { font-size: 17px; font-weight: 500; }
.result-copy span { color: var(--color-text-secondary); font-size: 14px; }
.result-card :deep(.el-button) { min-width: 120px; height: 42px; color: var(--color-primary-active); }
.todo-section { margin-top: 0; }
.todo-title { margin: 0 0 16px; color: rgba(0, 0, 0, 0.65); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; font-size: 18px; font-weight: 600; line-height: 27px; }
.todo-card { display: flex; min-width: 0; min-height: 0; flex-direction: column; border: 0.666667px solid var(--perf-n-300); border-radius: 8px; background: var(--color-bg-card); box-shadow: none; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; }
.todo-tabs { position: relative; display: flex; height: 52px; align-items: flex-start; gap: 0; margin-bottom: 12px; padding: 4px 0 0 16px; border-bottom: 1px solid rgba(31, 35, 41, 0.15); }
.todo-tabs button { position: relative; display: inline-flex; height: 48px; max-width: 240px; align-items: center; margin-right: 28px; padding: 12px 0; border: 0; background: transparent; color: var(--color-text-primary); cursor: pointer; font-family: inherit; font-size: 16px; font-weight: 400; line-height: 24px; transition: color .1s linear, background-color .1s linear, border-color .1s linear; }
.todo-tabs button.active { color: var(--color-primary); font-weight: 600; }
.todo-tabs button.active::after { position: absolute; right: 0; bottom: 0; left: 0; height: 3px; background: var(--color-primary); content: ''; }
.todo-list { padding: 8px 20px 0; }
.todo-empty { display: flex; align-items: center; justify-content: center; margin: 30px 0; padding: 0 20px; color: rgba(0, 0, 0, 0.65); font-size: 14px; line-height: 21px; }
.todo-item { display: flex; width: 100%; height: 44px; align-items: center; margin: 0 0 16px; padding: 0; border: 0; background: transparent; color: inherit; cursor: pointer; text-align: left; }
.todo-icon { display: grid; width: 44px; height: 44px; flex: 0 0 44px; place-items: center; margin-right: 16px; padding: 10px; border-radius: 8px; background: var(--ui-page-background); color: var(--color-primary); }
.todo-icon :deep(svg) { display: block; width: 24px; height: 24px; color: currentColor; fill: currentColor; }
.todo-content { display: flex; min-width: 0; flex: 1; flex-direction: column; }
.todo-heading { display: flex; min-width: 0; align-items: center; gap: 8px; }
.todo-name { overflow: hidden; color: var(--color-text-primary); font-size: 14px; font-weight: 400; line-height: 22px; text-overflow: ellipsis; white-space: nowrap; }
.todo-heading em { display: flex; overflow: hidden; max-width: 100%; align-items: center; padding: 0 6px; border-radius: 4px; background: rgba(245, 74, 69, 0.2); color: var(--performance-workbench-todo-overdue-text); font-size: 12px; font-style: normal; font-weight: 400; line-height: 20px; white-space: nowrap; }
.todo-content small { margin-top: 4px; color: var(--color-text-tertiary); font-size: 12px; font-weight: 400; line-height: 18px; }
.todo-action { display: flex; min-width: 80px; height: 32px; align-items: center; justify-content: center; margin-left: 16px; padding: 4px 11px; border: 1px solid var(--performance-workbench-todo-action-border); border-radius: 6px; background: var(--color-bg-card); color: var(--color-primary); font-size: 14px; font-weight: 400; line-height: 22px; text-align: center; white-space: nowrap; }
.workbench-side { display: grid; align-content: start; gap: 18px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; }
.side-card { width: 340px; padding: 20px; }
.quick-card { min-height: 0; border: 0.666667px solid transparent; border-radius: 12px; background: var(--color-bg-card); box-shadow: rgba(31, 35, 41, 0.03) 0 4px 16px 4px, rgba(31, 35, 41, 0.02) 0 4px 8px 0, rgba(31, 35, 41, 0.02) 0 2px 4px -4px; color: rgba(0, 0, 0, 0.65); font-size: 14px; font-weight: 400; line-height: 21px; }
.quick-title { min-width: 0; min-height: 0; margin-bottom: 12px; color: var(--color-text-primary); font-family: inherit; font-size: 18px; font-weight: 600; line-height: 22px; }
.quick-group { display: flex; min-width: 0; min-height: 0; flex-direction: column; margin: 0 0 12px; }
.quick-group:last-child { margin-bottom: 0; }
.quick-group-label { min-width: 0; min-height: 0; color: var(--color-text-tertiary); font-family: inherit; font-size: 14px; font-weight: 400; line-height: 22px; }
.quick-link { display: flex; width: calc(100% + 16px); height: 30px; min-width: 0; align-items: center; margin: 0 -8px; padding: 4px 8px; border: 0; border-radius: 4px; background: transparent; color: var(--color-link); cursor: pointer; font-family: inherit; font-size: 14px; font-weight: 400; line-height: 21px; text-align: left; transition: color .3s, background-color .3s; }
.quick-link:hover { background: var(--ui-page-background); }
.quick-icon-slot { display: inline-block; width: 16px; height: 16px; flex: 0 0 16px; margin-right: 8px; color: var(--color-primary); line-height: 0; text-align: center; }
.quick-icon-slot.is-warning { color: var(--color-text-warning-strong); }
.quick-icon-slot :deep(svg) { display: inline-block; overflow: hidden; width: 16px; height: 16px; line-height: 16px; }
.quick-link-text { min-width: 0; overflow: hidden; flex: 1; box-sizing: border-box; color: var(--color-text-primary); cursor: pointer; font-family: inherit; font-size: 14px; font-weight: 400; line-height: 22px; text-overflow: ellipsis; white-space: nowrap; }
.quick-result-spacer { flex: 0 0 auto; margin-right: 4px; margin-left: 16px; }
.quick-group .chevron { display: block; width: 12px; height: 12px; flex: 0 0 12px; color: var(--color-text-placeholder); line-height: 0; }
.announcement-card h2 { margin: 0 0 12px; color: var(--color-text-primary); font-family: inherit; font-size: 18px; font-weight: 500; line-height: 27px; }
.announcement-card .announcement-link { display: flex; width: 100%; align-items: center; justify-content: space-between; margin-top: 12px; padding: 0; border: 0; background: transparent; cursor: pointer; font-family: inherit; text-align: left; text-decoration: none; }
.announcement-card .announcement-link:first-of-type { margin-top: 0; }
.announcement-card .announcement-link span { overflow: hidden; color: var(--color-primary); font-size: 14px; font-weight: 400; line-height: 19px; text-overflow: ellipsis; white-space: nowrap; }
.announcement-card time { color: var(--color-text-placeholder); font-size: 13px; white-space: nowrap; }
.announcement-ack-status { flex-shrink: 0; margin-inline: var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-sm); }
.announcement-link:focus-visible { outline: 0; box-shadow: var(--performance-button-focus-ring); }
.announcement-state { color: var(--color-text-placeholder); font-size: 13px; line-height: 20px; }
@media (max-width: 720px) { .workbench-page { width: calc(100vw - 32px); min-width: 0; grid-template-columns: 1fr; padding: 16px 0; } .workbench-main, .side-card { width: 100%; } .workbench-side { grid-template-columns: 1fr; } .timeline-card { overflow-x: auto; padding: 24px 12px 18px; } .result-card { align-items: flex-start; padding: 18px; } .result-card :deep(.el-button) { min-width: 76px; } .todo-tabs { padding: 0 14px; } .todo-item { gap: 12px; } .todo-icon { width: 44px; height: 44px; font-size: 21px; } .todo-action { padding: 8px 12px; } }
</style>
