<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  performanceFilterPresetApi,
  performanceReview360FeedbackApi,
  performanceWorkbenchApi,
  type PerformanceMemberFilters,
  type PerformanceReview360FeedbackItem,
  type PerformanceReview360VoluntaryCandidate,
  type PerformanceReview360Source,
  type PerformanceWorkbenchTaskPerson,
} from '@/api/performance'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import PerformanceListToolbar from './PerformanceListToolbar.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceSearchInput from './PerformanceSearchInput.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformanceTableSummary from './PerformanceTableSummary.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceTaskStatus from './PerformanceTaskStatus.vue'
import PerformanceEvaluateRatioPopover from './PerformanceEvaluateRatioPopover.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformanceWorkspaceFilter from './PerformanceWorkspaceFilter.vue'
import { normalizePerformanceTaskStatus, performanceTaskStatusLabel } from './performanceTaskStatus'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'
import ProjectMemberColumnDrawer, { type MemberColumnOption } from './ProjectMemberColumnDrawer.vue'
import { type PerformanceTableColumn } from './performanceTableColumns'
import { sortPerformanceRows, type PerformanceSortOrder } from './performanceTableSort'
import { communicationColumns, reviewer360ConfirmColumns } from './performanceReviewDisplay'
import { formatDisplayDateTime } from '@/utils/datetime'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { providePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'

const props = withDefaults(defineProps<{
  projectId: number | string
  nodeId: string
  phaseId?: string | null
  mode?: 'feedback' | 'communication' | 'taskPeople'
  embedded?: boolean
  cycleId?: number
  sources?: PerformanceReview360Source[]
  stableLoading?: boolean
}>(), { mode: 'feedback' })
const filters = defineModel<PerformanceMemberFilters>('filters', { default: () => ({ logic: 'and', conditions: [] }) })
const emit = defineEmits<{
  'remind-evaluate': [{ member: FeedbackRow; pendingCount: number }]
  'open-task': [{ task_id: number; employee_no: string; display_name: string; status: string; project_id?: number; node_id?: string }]
}>()
const aggregateMode = computed(() => !taskPeopleMode.value && (props.sources?.length || 0) > 1)
const voluntarySources = ref<PerformanceReview360Source[]>([])

const projectContext = usePerformanceProjectContextStore()
const loading = ref(Boolean(props.stableLoading))
const feedbackReady = ref(false)
const error = ref('')
const invitationTips = ref<string[]>([])
const keyword = ref('')
const appliedKeyword = ref('')
const keywordFilterAnchor = ref<HTMLElement | null>(null)
const employeeNo = ref<string | null>(null)
type FeedbackRow = Omit<PerformanceReview360FeedbackItem, 'status'> & Partial<Omit<PerformanceWorkbenchTaskPerson, 'employee_no' | 'task_id'>> & { status: string; project_id?: number; node_id?: string }
const items = ref<FeedbackRow[]>([])
const total = ref(0)
const allowVoluntary = ref(false)
const voluntaryEnabled = ref(false)
const voluntaryDisabledReason = ref('')
const taskPeopleMode = computed(() => props.mode !== 'feedback')
const communicationMode = computed(() => props.mode === 'communication')
const confirmMode = computed(() => props.mode === 'taskPeople')
const filterCycleId = computed(() => props.cycleId || projectContext.activeCycleId || undefined)
const filterContextKey = computed(() => JSON.stringify(['communication', props.projectId, props.nodeId, props.phaseId, filterCycleId.value, employeeSwitchEpoch.value]))
const taskScopeKey = computed(() => JSON.stringify([props.projectId, props.nodeId, props.mode, props.sources, filterCycleId.value, employeeSwitchEpoch.value, ...(communicationMode.value ? [filterContextKey.value] : [])]))
const memberSearchKey = computed(() => JSON.stringify([taskScopeKey.value, filters.value]))
const filterOptionsProvider = computed(() => {
  const projectId = Number(props.projectId), nodeId = props.nodeId, phaseId = props.phaseId ?? undefined
  return (key?: string, keyword?: string) => performanceWorkbenchApi.taskAnalysisFilterOptions(projectId, nodeId, phaseId, key, keyword)
})
providePerformanceFilterPreparation(() => communicationMode.value && filterCycleId.value ? filterContextKey.value : null, () => filterOptionsProvider.value)
const filterPresetProvider = computed(() => {
  const scope = { cycle_id: Number(filterCycleId.value), source: 'review' as const, project_id: Number(props.projectId), node_id: props.nodeId, ...(props.phaseId ? { phase_id: props.phaseId } : {}) }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, value: PerformanceMemberFilters) => performanceFilterPresetApi.save(scope, name, value),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
})
const taskPeopleColumns = computed(() => props.mode === 'taskPeople' ? reviewer360ConfirmColumns : communicationColumns)
const tableTitle = computed(() => props.mode === 'taskPeople' ? '360°邀请确认' : '结果沟通')
const emptyText = computed(() => employeeNo.value || appliedKeyword.value ? '暂无符合条件的人员' : taskPeopleMode.value ? (confirmMode.value ? '暂无待确认人员' : '暂无可沟通人员') : '暂无 360° 评估邀请，可以自愿评估其他同事')
const ratingColumns = ref<MemberColumnOption[]>([])
function updateRatingColumns(next: MemberColumnOption[]) {
  const previousKeys = new Set(activeColumns.value.map(column => column.key))
  const selected = new Set(selectedColumnKeys.value)
  ratingColumns.value = next
  selectedColumnKeys.value = activeColumns.value.filter(column => selected.has(column.key) || !previousKeys.has(column.key)).map(column => column.key)
}

const columns: MemberColumnOption[] = [
  { key: 'name', label: '姓名', locked: true },
  { key: 'status', label: '360° 评估状态' },
  { key: 'source_label', label: '评估类型' },
  { key: 'relationship', label: '360° 评估关系' },
  { key: 'due_at', label: '360° 评估截止时间' },
  { key: 'job_sequence', label: '序列' },
  { key: 'department', label: '所属部门' },
]
const selectedColumnKeys = ref<string[]>([])
watch(() => props.mode, () => {
  selectedColumnKeys.value = taskPeopleMode.value ? taskPeopleColumns.value.map(column => column.key) : ['name', 'status', 'source_label', 'relationship', 'due_at', 'job_sequence']
}, { immediate: true })
const columnDrawerOpen = ref(false)
const profileFields: Record<string, string> = {
  job_sequence: 'job_sequence',
  position_level: 'position_level',
  hire_date: 'hire_date',
  department: 'department',
  employee_type: 'employee_type',
  previous_position_level: 'position_level',
}
const activeColumns = computed(() => {
  if (!taskPeopleMode.value) return columns
  const configuredRows = items.value.filter(item => Array.isArray(item.visible_profile_fields))
  if (!configuredRows.length && props.mode !== 'taskPeople') return taskPeopleColumns.value.flatMap(column => column.key === 'rating' && ratingColumns.value.length ? ratingColumns.value : [column])
  const allowed = new Set(configuredRows.flatMap(item => item.visible_profile_fields || []))
  return taskPeopleColumns.value.filter(column => !profileFields[column.key] || allowed.has(profileFields[column.key])).flatMap(column => column.key === 'rating' && ratingColumns.value.length ? ratingColumns.value : [column])
})
watch(activeColumns, (available, previous) => {
  const previousKeys = new Set(previous.map(column => column.key))
  const selected = new Set(selectedColumnKeys.value)
  selectedColumnKeys.value = available.filter(column => selected.has(column.key) || !previousKeys.has(column.key)).map(column => column.key)
})
function canViewProfile(item: FeedbackRow, key: string) {
  if (props.mode === 'taskPeople' && profileFields[key]) return item.visible_profile_fields?.includes(profileFields[key]) === true
  return !taskPeopleMode.value || !profileFields[key] || !Array.isArray(item.visible_profile_fields) || item.visible_profile_fields.includes(profileFields[key])
}
const hiddenColumnCount = computed(() => Math.max(0, activeColumns.value.length - selectedColumnKeys.value.length))
const visibleColumns = computed(() => selectedColumnKeys.value.map(key => activeColumns.value.find(column => column.key === key)).filter((column): column is MemberColumnOption => Boolean(column)))

const remotePaging = ref(true)
let requestSequence = 0
async function findMemberCandidates(keyword: string) {
  if (aggregateMode.value) {
    if (error.value) throw new Error(error.value)
    const query = keyword.toLowerCase()
    return items.value.filter(item => item.display_name.toLowerCase().includes(query) || item.employee_no.toLowerCase().includes(query))
  }
  if (!taskPeopleMode.value) return (await performanceReview360FeedbackApi.list(props.projectId, keyword, props.nodeId, 1, 50)).items
  const args = [Number(props.projectId), props.nodeId, 'all', keyword, communicationMode.value ? props.phaseId ?? undefined : undefined, 1, 50] as const
  const result = confirmMode.value
    ? await performanceWorkbenchApi.taskPeople(...args, undefined, undefined, undefined, undefined, true)
    : filters.value.conditions.length
      ? await performanceWorkbenchApi.taskPeople(...args, undefined, undefined, filters.value)
      : await performanceWorkbenchApi.taskPeople(...args)
  return Array.isArray(result) ? result : result.items
}

function onMemberPickerChange(value: string | null) {
  employeeNo.value = value
  if (value) {
    keyword.value = ''
    appliedKeyword.value = ''
    keywordFilterAnchor.value = null
  }
  page.value = 1
  if (!aggregateMode.value) void load()
}

function openKeywordFilter(anchor?: HTMLElement) {
  if (!confirmMode.value) {
    ElMessage.info('筛选功能暂未开放')
    return
  }
  keyword.value = appliedKeyword.value
  keywordFilterAnchor.value = keywordFilterAnchor.value ? null : anchor ?? null
}

function applyKeywordFilter() {
  appliedKeyword.value = keyword.value.trim()
  if (appliedKeyword.value) employeeNo.value = null
  keywordFilterAnchor.value = null
  page.value = 1
  void load()
}

async function load() {
  const sequence = ++requestSequence
  loading.value = true
  error.value = ''
  invitationTips.value = []
  allowVoluntary.value = false
  voluntaryEnabled.value = false
  voluntaryDisabledReason.value = ''
  try {
    if (taskPeopleMode.value) {
      const args = [Number(props.projectId), props.nodeId, 'all', appliedKeyword.value || undefined, communicationMode.value ? props.phaseId ?? undefined : undefined, page.value, pageSize.value, sortKey.value || undefined, sortOrder.value || undefined] as const
      const activeFilters = communicationMode.value && filters.value.conditions.length ? filters.value : undefined
      const result = employeeNo.value
        ? await performanceWorkbenchApi.taskPeople(...args, activeFilters, employeeNo.value)
        : activeFilters ? await performanceWorkbenchApi.taskPeople(...args, activeFilters) : await performanceWorkbenchApi.taskPeople(...args)
      if (sequence !== requestSequence) return
      remotePaging.value = !Array.isArray(result)
      const rows = Array.isArray(result) ? (employeeNo.value ? result.filter(item => item.employee_no === employeeNo.value) : result) : result.items
      if (!Array.isArray(result) && result.rating_columns) updateRatingColumns(result.rating_columns)
      else if (rows.some(item => Array.isArray(item.rating_columns))) {
        updateRatingColumns(Array.from(new Map(rows.flatMap(item => item.rating_columns || []).map(column => [column.key, column])).values()))
      }
      items.value = rows.map(item => ({ ...item, source_label: '', relationship: '' }))
      total.value = Array.isArray(result) ? items.value.length : result.total
      allowVoluntary.value = false
    } else if (aggregateMode.value) {
      const sources = props.sources || []
      const results = await Promise.all(sources.map(source => performanceReview360FeedbackApi.list(source.project_id, undefined, source.node_id)))
      if (sequence !== requestSequence) return
      remotePaging.value = false
      invitationTips.value = [...new Set(results.flatMap(result => result.invitation_tip ? [result.invitation_tip.text] : []))]
      items.value = results.flatMap((result, index) => result.items.map(item => ({ ...item, project_id: sources[index].project_id, node_id: sources[index].node_id })))
      total.value = items.value.length
      voluntarySources.value = sources.filter((_source, index) => results[index].allow_voluntary_evaluation)
      allowVoluntary.value = voluntarySources.value.length > 0
      voluntaryEnabled.value = results.some(result => result.voluntary_evaluation_enabled ?? result.allow_voluntary_evaluation)
      voluntaryDisabledReason.value = results.find(result => result.voluntary_evaluation_disabled_reason)?.voluntary_evaluation_disabled_reason || ''
    } else {
      const args = [props.projectId, undefined, props.nodeId, page.value, pageSize.value, sortKey.value || undefined, sortOrder.value || undefined] as const
      const result = employeeNo.value ? await performanceReview360FeedbackApi.list(...args, employeeNo.value) : await performanceReview360FeedbackApi.list(...args)
      if (sequence !== requestSequence) return
      remotePaging.value = true
      invitationTips.value = result.invitation_tip ? [result.invitation_tip.text] : []
      items.value = result.items
      total.value = result.total
      allowVoluntary.value = result.allow_voluntary_evaluation
      voluntaryEnabled.value = result.voluntary_evaluation_enabled ?? result.allow_voluntary_evaluation
      voluntaryDisabledReason.value = result.voluntary_evaluation_disabled_reason || ''
    }
  } catch {
    if (sequence !== requestSequence) return
    items.value = []
    total.value = 0
    allowVoluntary.value = false
    voluntaryEnabled.value = false
    voluntarySources.value = []
    error.value = taskPeopleMode.value ? `${tableTitle.value}列表加载失败，请稍后重试` : '360° 评估列表加载失败，请稍后重试'
  } finally {
    if (sequence === requestSequence) {
      loading.value = false
      feedbackReady.value = true
    }
  }
}

const dialogOpen = ref(false)
const candidates = ref<Array<PerformanceReview360VoluntaryCandidate & { source?: PerformanceReview360Source }>>([])
const candidateLoading = ref(false)
const candidateError = ref(false)
const selectedTarget = ref<string | null>(null)
const submitting = ref(false)
const candidateKey = (candidate: typeof candidates.value[number]) => candidate.source ? JSON.stringify([candidate.source.project_id, candidate.source.node_id, candidate.employee_no]) : candidate.employee_no
const candidateOptions = computed(() => candidates.value.map(candidate => ({
  value: candidateKey(candidate),
  label: candidate.display_name,
  subLabel: candidate.source ? `${candidate.source.project_name} · ${candidate.source.node_name}${candidate.department ? ` · ${candidate.department}` : ''}` : candidate.department || undefined,
})))
let candidateSequence = 0
async function loadCandidates() {
  const sequence = ++candidateSequence
  candidateLoading.value = true
  candidateError.value = false
  candidates.value = []
  try {
    const sources = aggregateMode.value ? voluntarySources.value : [{ project_id: Number(props.projectId), node_id: props.nodeId, project_name: '', node_name: '' }]
    const results = await Promise.all(sources.map(source => performanceReview360FeedbackApi.candidates(source.project_id, undefined, source.node_id)))
    if (sequence !== candidateSequence) return
    candidates.value = results.flatMap((result, index) => result.items.map(candidate => ({ ...candidate, ...(aggregateMode.value ? { source: sources[index] } : {}) })))
  } catch {
    if (sequence === candidateSequence) candidateError.value = true
  } finally {
    if (sequence === candidateSequence) candidateLoading.value = false
  }
}
function openVoluntaryDialog() {
  if (!allowVoluntary.value) return
  selectedTarget.value = null
  dialogOpen.value = true
  void loadCandidates()
}
async function confirmVoluntary() {
  if (submitting.value || !selectedTarget.value) return
  submitting.value = true
  const sequence = candidateSequence
  const cacheVersion = projectContext.cacheVersion
  try {
    const target = candidates.value.find(candidate => candidateKey(candidate) === selectedTarget.value)
    if (!target) return
    const source = target.source
    const result = await performanceReview360FeedbackApi.start(source?.project_id || props.projectId, target.employee_no, source?.node_id || props.nodeId)
    if (sequence !== candidateSequence || cacheVersion !== projectContext.cacheVersion) return
    projectContext.invalidate()
    dialogOpen.value = false
    void load()
    emit('open-task', {
      task_id: result.task_id,
      employee_no: result.target_employee_no,
      display_name: target.display_name || result.target_employee_no,
      status: 'pending',
      ...(source ? { project_id: source.project_id, node_id: source.node_id } : {}),
    })
  } catch (err: unknown) {
    const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    const messages: Record<string, string> = {
      VOLUNTARY_NOT_ALLOWED: '当前项目未开启自愿评估',
      VOLUNTARY_WINDOW_NOT_OPEN: '360°评估环节尚未开始',
      VOLUNTARY_WINDOW_CLOSED: '360°评估环节已截止',
      CANNOT_EVALUATE_SELF: '不能评估自己',
      TARGET_NOT_EVALUATED: '该同事不是本项目的被评估人',
    }
    ElMessage.error(messages[detail || ''] || '自愿评估发起失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}

function openItem(item: FeedbackRow) {
  emit('open-task', {
    task_id: item.task_id,
    employee_no: item.employee_no,
    display_name: item.display_name,
    status: item.status,
    ...(item.project_id ? { project_id: item.project_id, node_id: item.node_id } : {}),
  })
}

function cellValue(item: FeedbackRow, key: string) {
  if (key.startsWith('rating:')) return item.ratings?.[key]?.label || '--'
  if (!canViewProfile(item, key)) return '--'
  switch (key) {
    case 'name': return item.display_name
    case 'status': return performanceTaskStatusLabel(normalizePerformanceTaskStatus(item.status, item.due_at, !taskPeopleMode.value))
    case 'source_label': return item.source_label
    case 'relationship': return item.relationship
    case 'due_at': return formatDisplayDateTime(item.due_at, '--')
    case 'job_sequence': return item.job_sequence || '--'
    case 'department': return item.department || '--'
    case 'completion': return item.completion || '0/0'
    case 'rating': return item.rating || '--'
    case 'position_level': return item.position_level || '--'
    case 'hire_date': return item.hire_date || '--'
    case 'employee_type': return item.employee_type || '--'
    case 'previous_position_level': return item.previous_position_level || '--'
    default: return ''
  }
}
function applyColumns(keys: string[]) { selectedColumnKeys.value = keys.filter(key => activeColumns.value.some(column => column.key === key)) }

const sortKey = ref('')
const sortOrder = ref<PerformanceSortOrder>('')
const page = ref(1)
const pageSize = ref(50)
const tableColumns = computed<PerformanceTableColumn[]>(() => visibleColumns.value.map(column => ({
  key: column.key,
  label: column.label,
  sortable: true,
  fixed: column.key === 'name',
  fitContent: column.key === 'name',
})))
function onSortChange({ key, order }: { key: string; order: PerformanceSortOrder }) {
  sortKey.value = order ? key : ''
  sortOrder.value = order
  page.value = 1
  if (!aggregateMode.value) void load()
}
function changePage(nextPage: number) {
  page.value = nextPage
  if (!aggregateMode.value) void load()
}
function changePageSize(size: number) {
  pageSize.value = size
  page.value = 1
  if (!aggregateMode.value) void load()
}
function sortValue(item: FeedbackRow, key: string) {
  if (key.startsWith('rating:')) return item.ratings?.[key]?.label || ''
  if (!canViewProfile(item, key)) return null
  switch (key) {
    case 'name': return item.display_name
    case 'status': return { pending: 0, completed: 1, overdue: 2, rejected: 3 }[normalizePerformanceTaskStatus(item.status, item.due_at, !taskPeopleMode.value)]
    case 'source_label': return item.source_label
    case 'relationship': return item.relationship
    case 'due_at': return item.due_at ? new Date(item.due_at).getTime() : null
    case 'job_sequence': return item.job_sequence || ''
    case 'department': return item.department || ''
    case 'completion': {
      const [completed, total] = (item.completion || '').split('/').map(Number)
      return total ? completed / total : 0
    }
    case 'rating': return item.rating || ''
    case 'position_level': return item.position_level || ''
    case 'hire_date': return item.hire_date || ''
    case 'employee_type': return item.employee_type || ''
    case 'previous_position_level': return item.previous_position_level || ''
    default: return ''
  }
}
const matchingItems = computed(() => aggregateMode.value && employeeNo.value ? items.value.filter(item => item.employee_no === employeeNo.value) : items.value)
const visibleTotal = computed(() => aggregateMode.value ? matchingItems.value.length : total.value)
const sortedItems = computed(() => remotePaging.value ? matchingItems.value : sortPerformanceRows(matchingItems.value, sortKey.value, sortOrder.value, sortValue))
const pagedItems = computed(() => remotePaging.value ? matchingItems.value : sortedItems.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

watch(filters, () => {
  if (!communicationMode.value) return
  page.value = 1
  void load()
}, { deep: true })
watch(taskScopeKey, () => {
  feedbackReady.value = false
  const reset = communicationMode.value && filters.value.conditions.length > 0
  if (reset) filters.value = { logic: 'and', conditions: [] }
  page.value = 1
  employeeNo.value = null
  keyword.value = ''
  appliedKeyword.value = ''
  keywordFilterAnchor.value = null
  dialogOpen.value = false
  candidates.value = []
  if (!reset) void load()
})
watch(dialogOpen, open => { if (!open) ++candidateSequence }, { flush: 'sync' })
onBeforeUnmount(() => { ++requestSequence; ++candidateSequence })
onMounted(() => void load())

defineExpose({ allowVoluntary, voluntaryEnabled, voluntaryDisabledReason, openVoluntaryDialog })
</script>

<template>
  <PerformanceLoadingIndicator v-if="!taskPeopleMode && !feedbackReady" class="feedback-entry-loading" label="正在加载 360° 评估" />
  <section v-else class="feedback-panel" :class="{ 'feedback-panel--embedded': embedded }" :aria-label="taskPeopleMode ? tableTitle : '360° 反馈'">
    <div class="card-sticky-mask" aria-hidden="true"></div>
    <PerformancePromptNotice v-for="tip in invitationTips" :key="tip" class="feedback-invitation-tip" type="info" multiline role="status">{{ tip }}</PerformancePromptNotice>
    <PerformanceListToolbar
      :keyword="keyword"
      :employee-no="employeeNo"
      :member-search="findMemberCandidates"
      :member-search-key="memberSearchKey"
      @update:employee-no="onMemberPickerChange"
      search-placeholder="搜索成员"
      search-aria-label="搜索成员"
      search-fill
      :filter-label="confirmMode ? '关键词筛选' : '筛选'"
      :filter-active="Boolean(appliedKeyword)"
      @filter="openKeywordFilter"
    >
      <template v-if="communicationMode" #filters>
        <PerformanceWorkspaceFilter v-model="filters" :cycle-id="filterCycleId" :context-key="filterContextKey" :options-provider="filterOptionsProvider" :preset-provider="filterPresetProvider" />
      </template>
    </PerformanceListToolbar>
    <PerformancePopover v-if="confirmMode" :visible="Boolean(keywordFilterAnchor)" :anchor="keywordFilterAnchor" role="dialog" aria-label="关键词筛选" width="auto" align="end" side="bottom" close-on-outside @close="keywordFilterAnchor = null">
      <PerformanceSearchInput v-model="keyword" placeholder="搜索姓名、工号或部门" aria-label="搜索姓名、工号或部门" @search="applyKeywordFilter" @clear="applyKeywordFilter" />
    </PerformancePopover>
    <PerformanceTableSummary :total="visibleTotal" :hidden-column-count="hiddenColumnCount" @columns="columnDrawerOpen = true" />
    <PerformanceManagementTable
      :rows="pagedItems"
      :loading="loading"
      :loading-text="taskPeopleMode ? `正在加载${tableTitle}…` : '正在加载 360° 评估…'"
      :empty-text="error || emptyText"
      :table-aria-label="taskPeopleMode ? `${tableTitle}列表` : '360° 评估列表'"
      :pagination-aria-label="taskPeopleMode ? `${tableTitle}列表分页` : '360° 评估列表分页'"
      :page="page"
      :page-size="pageSize"
      :total="visibleTotal"
      scroll-mode="page"
      :columns="tableColumns"
      row-key="task_id"
      clickable-rows
      :sort-key="sortKey"
      :sort-order="sortOrder"
      sort-mode="remote"
      sticky-header-top="var(--performance-table-sticky-top, 0)"
      @sort-change="onSortChange"
      @page-change="changePage"
      @page-size-change="changePageSize"
      @row-click="openItem"
    >
      <template #cell="{ row, column }">
        <div v-if="column.key === 'name'" class="feedback-member">
          <PerformanceMemberIdentity table-cell v-bind="personAvatarProps(row)" :display-name="row.display_name" :identity-status="row.identity_status" />
        </div>
        <PerformanceTaskStatus v-else-if="column.key === 'status'" :status="row.status" :due-at="row.due_at" :allow-rejected="!taskPeopleMode" />
        <PerformanceRatingTag v-else-if="column.key.startsWith('rating:') && row.ratings?.[column.key]" :label="row.ratings[column.key].label" :color="row.ratings[column.key].color || undefined" :foreground="row.ratings[column.key].foreground || undefined" />
        <span v-else-if="column.key === 'completion'" class="feedback-panel__completion">
          <PerformanceEvaluateRatioPopover v-if="taskPeopleMode && row.evaluate_ratio" :completion="cellValue(row, column.key)" :ratio="row.evaluate_ratio" :can-remind="row.can_remind === true" @remind="emit('remind-evaluate', { member: row, pendingCount: $event })" />
          <template v-else>{{ cellValue(row, column.key) }}</template>
        </span>
        <span v-else>{{ cellValue(row, column.key) }}</span>
      </template>
      <template #empty="{ loading: emptyLoading, text }">
        <PerformanceLoadingIndicator v-if="emptyLoading && (stableLoading || !taskPeopleMode)" :label="taskPeopleMode ? `正在加载${tableTitle}` : '正在加载 360° 评估'" />
        <div v-else-if="emptyLoading" role="status">{{ text }}</div>
        <div v-else-if="error" class="feedback-empty feedback-empty--text" role="alert">{{ error }}<UiButton variant="secondary" @click="load">重新加载</UiButton></div>
        <div v-else class="feedback-empty" role="status">
          <MetricTemplateEmptyIllustration />
          <p class="feedback-empty__text">{{ emptyText }}</p>
        </div>
      </template>
    </PerformanceManagementTable>
    <ProjectMemberColumnDrawer v-model="columnDrawerOpen" :columns="activeColumns" :selected-keys="selectedColumnKeys" @confirm="applyColumns" />

    <PerformanceDialogShell v-if="!taskPeopleMode" v-model="dialogOpen" title="自愿评估" width="600px" :loading="submitting">
      <template #description>你可以自愿评估其他同事，为 Ta 本次绩效提供更加全面的 360° 评估信息</template>
      <PerformanceLoadingIndicator v-if="candidateLoading" label="正在加载可评估人员" />
      <div v-else-if="candidateError" role="alert">可评估人员加载失败，请稍后重试 <UiButton variant="secondary" @click="loadCandidates">重新加载</UiButton></div>
      <div v-else-if="!candidates.length" role="status">暂无可评估的同事</div>
      <PerformancePersonSelect
        v-else
        v-model="selectedTarget"
        :options="candidateOptions"
        empty-text="暂无匹配的同事"
        hide-arrow
        placeholder="搜索要评估的同事"
        aria-label="搜索要评估的同事"
      />
      <template #footer>
        <div class="voluntary-dialog__footer">
          <UiButton variant="secondary" @click="dialogOpen = false">取消</UiButton>
          <UiButton variant="primary" :disabled="!selectedTarget" :loading="submitting" @click="confirmVoluntary">前往评估</UiButton>
        </div>
      </template>
    </PerformanceDialogShell>
  </section>
</template>

<style scoped>
.feedback-panel { min-width: 0; padding: 0 var(--spacing-5) var(--spacing-5); box-sizing: border-box; border-radius: var(--radius-lg); background: var(--color-bg-card); color: var(--color-text-primary); box-shadow: var(--shadow-dialog); --performance-table-container-padding: var(--performance-review-surface-inset); }
.card-sticky-mask { position: sticky; top: calc(-1 * var(--performance-table-container-padding, 0)); z-index: var(--performance-member-sticky-mask-z-index); flex: none; height: var(--performance-review-surface-inset); margin: 0 calc(-1 * var(--spacing-5)); border-radius: var(--radius-lg) var(--radius-lg) 0 0; background: var(--color-bg-card); }
.feedback-panel--embedded { flex: none; padding: 0; border-radius: 0; background: transparent; box-shadow: none; --performance-table-sticky-top: 0; }
.feedback-panel--embedded .card-sticky-mask { margin-top: calc(-1 * var(--performance-review-surface-inset)); }
.feedback-entry-loading { flex: 1; min-block-size: min(var(--performance-tab-loading-content-height), 65dvh); border-radius: var(--performance-content-surface-radius); }
.feedback-invitation-tip { margin-bottom: var(--spacing-3); white-space: pre-wrap; }
.feedback-invitation-tip :deep(.prompt-notice__text) { white-space: pre-wrap; }
.feedback-member { min-width: 0; max-inline-size: var(--performance-member-list-content-max-width); }
.feedback-panel__completion { color: var(--color-primary); }
.feedback-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: var(--spacing-2); padding: calc(var(--spacing-5) * 3) 0; color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); text-align: center; }
.feedback-empty--text { min-height: calc(var(--spacing-5) * 15); display: grid; place-items: center; padding: 0; color: var(--color-text-secondary); }
.feedback-empty__text { margin: 0; }
.voluntary-dialog__footer { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-gap); }
</style>
