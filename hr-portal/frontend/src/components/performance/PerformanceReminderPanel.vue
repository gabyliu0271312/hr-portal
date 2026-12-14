<template>
  <section class="performance-reminder-panel" :class="{ 'is-preview': mode === 'preview' }" :aria-label="context.sectionTitle">
    <div v-if="mode !== 'preview'" class="performance-reminder-panel__heading">
      <h2>{{ context.sectionTitle }}</h2>
      <p class="performance-reminder-panel__description" :class="{ 'is-statistics': description.includes('　|　') }"><span v-for="(part, index) in description.split('　|　')" :key="index">{{ part }}</span></p>
    </div>
    <div class="performance-reminder-card">
      <div class="card-sticky-mask" aria-hidden="true"></div>
      <div class="performance-reminder-card__toolbar">
        <PerformanceListToolbar
          v-model:keyword="keyword"
          :employee-no="employeeNo"
          :member-search="memberPickerEnabled ? searchMembers : undefined"
          :member-search-key="memberSearchKey"
          :member-search-disabled="actionLoading || confirmOpen || remindConfirmOpen || delegationOpen"
          search-placeholder="搜索成员"
          search-aria-label="搜索成员"
          :filter-disabled="!filterOptionsProvider || actionLoading || remindConfirmOpen"
          :filter-active="Boolean(filters?.conditions.length)"
          :filter-count="filters?.conditions.length"
          :search-fill="mode !== 'preview'"
          @update:employee-no="selectMember"
          @search="reload"
          @clear="reload"
          @filter="handleFilter"
        >
          <template v-if="!executorMode" #actions>
            <PerformanceExportButton :load-rows="exportPreviewRows" :filename="context.title" :disabled="loading || Boolean(error) || !total || !capabilities.canExport" @success="notice = '导出成功'" @error="notice = '导出失败，请稍后重试'" />
          </template>
        </PerformanceListToolbar>
        <PerformanceMemberFilter v-if="filterOptionsProvider" :visible="filterVisible" :anchor="filterAnchor" :cycle-id="context.cycleId" :context-key="reminderScopeKey" :model-value="filters || emptyFilters" :options-provider="filterOptionsProvider" :preset-provider="filterPresetProvider" @close="filterVisible = false" @apply="applyFilters" />
      </div>
      <PerformanceTableSummary v-if="!stableLoading || (!loading && !error)" :total="total" :hidden-column-count="hiddenColumnCount" @columns="columnDrawerOpen = true" />
      <PerformanceLoadingIndicator v-if="stableLoading && loading && !tableColumns.length" class="table-state" label="正在加载成员" />
      <PerformanceManagementTable v-else
        :selected-keys="tableSelectedKeys"
        :selection-count="rangeMode ? selectedCount : undefined"
        :scope-selection="rangeMode ? { all: allMatching && !excludedKeys.length, some: selectedCount > 0 && (!allMatching || excludedKeys.length > 0) } : undefined"
        :selection-disabled="loading || actionLoading || openingDisabled"
        @update:selected-keys="updateSelection"
        @select-all="selectMatching"
        @clear-selection="clearSelection"
        :rows="sortedRows"
        :loading="loading"
        loading-text="正在加载成员…"
        :empty-text="error || emptyText"
        :table-aria-label="executorMode ? context.sectionTitle : '未完成的被评估人'"
        pagination-aria-label="未完成人员分页"
        :page="page"
        :page-size="pageSize"
        :total="total"
        :show-pagination="!stableLoading || (!loading && !error)"
        scroll-mode="page"
        :columns="tableColumns"
        :sort-key="sortKey"
        :sort-order="sortOrder"
        sticky-header-top="var(--performance-table-sticky-top, 0px)"
        :selectable="mode !== 'preview' && !executorMode"
        :show-selection-bar="mode !== 'preview' && !executorMode"
        :selection-bar-animated="false"
        :selection-bar-target="selectionBarTarget"
        :is-row-selectable="row => !loading && !actionLoading && !openingDisabled && row.selectable !== false"
        selection-key="task_id"
        row-key="task_id"
        @page-change="changePage"
        @page-size-change="changePageSize"
        @sort-change="changeSort"
      >
        <template #cell="{ row, column }">
          <PerformanceMemberIdentity v-if="column.key === 'display_name'" table-cell v-bind="personAvatarProps(row)" :display-name="row.display_name" size="sm" :identity-status="row.identity_status" />
          <PerformanceCompactPeople v-else-if="rangeMode && reminderPeople(row, column.key)" :people="reminderPeople(row, column.key) || []" variant="tags" />
          <span v-else-if="column.key === 'reminder_target'" class="reminder-target"><PerformanceMemberIdentity v-bind="personAvatarProps(row.reminder_targets?.length === 1 ? row.reminder_targets[0] : undefined)" :display-name="String(reminderCellValue(row, column.key))" size="sm" /></span>
          <PerformanceMemberIdentity v-else-if="(column.key === 'direct_supervisor' || column.key === 'hrbp') && row[column.key]" v-bind="personAvatarProps(column.key === 'direct_supervisor' ? row.direct_supervisor_person : row.hrbp_people?.length === 1 ? row.hrbp_people[0] : undefined)" :display-name="row[column.key]" size="sm" />
          <PerformanceRatingTag v-else-if="mode === 'open-result' && column.key.startsWith('rating:') && row.ratings?.[column.key]?.label" :label="row.ratings[column.key].label" :color="row.ratings[column.key].color || undefined" :foreground="row.ratings[column.key].foreground || undefined" />
          <PerformanceTaskStatus v-else-if="column.key === 'status'" :status="row.status" :due-at="row.due_at" />
          <UiButton v-else-if="executorMode && column.key === 'open_task'" variant="text" :disabled="loading || Boolean(error)" @click="emit('open-task', row)">前往沟通</UiButton>
          <span v-else-if="column.key === 'completion'" class="cell-text completion-text">
            <PerformanceEvaluateRatioPopover v-if="showEvaluateRatio && row.evaluate_ratio" :completion="row.evaluate_ratio.completion" :ratio="row.evaluate_ratio" />
            <template v-else>{{ reminderCellValue(row, column.key) }}</template>
          </span>
          <span v-else class="cell-text">{{ reminderCellValue(row, column.key) }}</span>
        </template>
        <template #empty="{ loading: tableLoading }">
          <PerformanceLoadingIndicator v-if="tableLoading && stableLoading" class="table-state" label="正在加载成员" />
          <div v-else-if="tableLoading" class="table-state" role="status">正在加载成员…</div>
          <div v-else-if="error" class="table-state table-state--error" role="alert">{{ error }} <button v-if="!openingForbidden" type="button" @click="initialize">重新加载</button></div>
          <div v-else class="table-state">{{ emptyText }}</div>
        </template>
        <template #selection-actions>
          <UiButton v-if="mode === 'open-result'" variant="primary" :disabled="!selectedKeys.length || actionLoading || loading || openingDisabled" @click="handleAction('open-result')">开通结果</UiButton>
          <UiButton v-else-if="rangeMode && capabilities.canRemind" variant="primary" :disabled="!selectedCount || actionLoading || loading" @click="handleAction('remind')">催办</UiButton>
          <PerformanceReminderButton v-else-if="!rangeMode" variant="primary" :disabled="!selectedCount || !capabilities.canRemind || actionLoading || loading" @click="handleAction('remind')" />
          <UiButton v-if="capabilities.canAuthorize" variant="outline-primary" :disabled="delegationDisabled" @click="handleAction('authorize')">授权他人处理</UiButton>
          <UiButton v-if="capabilities.canTransfer" variant="outline-primary" :disabled="delegationDisabled" @click="handleAction('transfer')">转交他人处理</UiButton>
        </template>
      </PerformanceManagementTable>
      <div v-if="notice || openingDisabled" class="performance-reminder-notice" role="status">{{ notice || '本组织已不允许手动开通绩效结果' }}</div>
    </div>
    <PerformanceColumnVisibilityDrawer v-model="columnDrawerOpen" :columns="columns" :selected-keys="selectedColumnKeys" @confirm="applyColumns" />
    <PerformanceTaskDelegationDialog v-model="delegationOpen" :action="delegationAction" :tasks="delegationTasks" @completed="delegationCompleted" @refresh="load()" />
    <PerformanceConfirmDialog
      v-if="mode === 'open-result'"
      v-model="confirmOpen"
      message="确定开通所选成员的绩效结果吗？"
      :description="`有${selectedKeys.length}名被评估人会立即收到结果开通的通知，并且可以在系统中查看自己的绩效结果。`"
      cancel-text="取消"
      confirm-text="确定"
      confirm-variant="primary"
      appearance="result-opening"
      :loading="actionLoading"
      @confirm="confirmResults"
    >
      <template #icon><InfoFilledIcon /></template>
    </PerformanceConfirmDialog>
    <PerformanceConfirmDialog
      v-else-if="!executorMode"
      v-model="remindConfirmOpen"
      appearance="submit"
      message="确定催办吗？"
      description="催办后，系统将向催办对象发送飞书通知。"
      cancel-text="取消"
      confirm-text="确定"
      :loading="actionLoading"
      @confirm="confirmRemind"
    >
      <template #icon><InfoFilledIcon /></template>
      <template #check>
        <PerformanceCheckbox v-model="skipRecentlyReminded" label="6 小时内已被催办过该环节的人员不再发送通知" />
      </template>
    </PerformanceConfirmDialog>
  </section>
</template>

<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceWorkbenchApi, projectManagementApi, type PerformanceMemberFilters, type PerformanceTaskDelegationTarget } from '@/api/performance'
import PerformanceMemberFilter from './PerformanceMemberFilter.vue'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import PerformanceColumnVisibilityDrawer from './PerformanceColumnVisibilityDrawer.vue'
import PerformanceTaskDelegationDialog from './PerformanceTaskDelegationDialog.vue'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import InfoFilledIcon from './InfoFilledIcon.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformanceExportButton from './PerformanceExportButton.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'
import PerformanceEvaluateRatioPopover from './PerformanceEvaluateRatioPopover.vue'
import PerformanceListToolbar from './PerformanceListToolbar.vue'
import PerformanceTableSummary from './PerformanceTableSummary.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceCompactPeople from './PerformanceCompactPeople.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceTaskStatus from './PerformanceTaskStatus.vue'
import { sortPerformanceRows, type PerformanceSortOrder } from './performanceTableSort'
import { createReminderRequestId, defaultReminderColumns, reminderCellValue as defaultReminderCellValue, reminderColumnsForVisibility, reminderPeople, type ReminderCapabilities, type ReminderColumn, type ReminderContext, type ReminderListResult, type ReminderProvider } from './performanceReminder'
import { REMINDER_DELEGATION_HIDDEN_NODE_KEYS } from './performanceReminderDelegation'

const props = withDefaults(defineProps<{ context: ReminderContext; provider?: ReminderProvider; description?: string; mode?: 'remind' | 'cycle-remind' | 'open-result' | 'preview' | 'communication-executor'; selectAllAvailable?: boolean; selectionBarTarget?: string; filterOptionsProvider?: PerformanceFilterOptionsProvider; filterPresetProvider?: PerformanceFilterPresetProvider; useMemberPicker?: boolean; stableLoading?: boolean }>(), { provider: undefined, description: '仅展示当前尚未完成上级评估的被评估人', mode: 'remind', selectAllAvailable: undefined })
const emit = defineEmits<{ filter: []; loaded: [total: number]; action: [action: 'authorize' | 'transfer']; 'opening-policy-disabled': []; 'open-task': [row: ReminderListResult['items'][number]] }>()
const executorMode = computed(() => props.mode === 'communication-executor')
const emptyFilters: PerformanceMemberFilters = { logic: 'and', conditions: [] }
const filters = ref<PerformanceMemberFilters>()
const filterAnchor = ref<HTMLElement | null>(null)
const filterVisible = ref(false)
const keyword = ref('')
const searchKeyword = ref('')
const loadedKeyword = ref('')
const employeeNo = ref<string | null>(null)
const loadedEmployeeNo = ref<string | null>(null)
const memberPickerEnabled = computed(() => props.mode === 'open-result' || props.mode === 'preview' || (props.mode === 'cycle-remind' && props.useMemberPicker))
const columnsInitialized = ref(false)
const rows = ref<ReminderListResult['items']>([])
const columns = ref<ReminderColumn[]>(defaultReminderColumns)
const selectedColumnKeys = ref(defaultReminderColumns.filter(column => column.visibleByDefault !== false).map(column => column.key))
const capabilities = ref<ReminderCapabilities>({ canRemind: props.mode !== 'cycle-remind', canAuthorize: false, canTransfer: false, canExport: false })
const selectedKeys = ref<string[]>([])
const allMatching = ref(false)
const excludedKeys = ref<string[]>([])
const selectableCount = ref(0)
const rangeMode = computed(() => props.mode === 'cycle-remind')
const showEvaluateRatio = computed(() => rangeMode.value && props.context.nodeId === 'review-360' && !props.context.resultKind)
const selectedCount = computed(() => rangeMode.value && allMatching.value ? Math.max(0, selectableCount.value - excludedKeys.value.length) : selectedKeys.value.length)
const tableSelectedKeys = computed(() => rangeMode.value && allMatching.value
  ? rows.value.filter(row => row.selectable !== false && !excludedKeys.value.includes(String(row.task_id))).map(row => String(row.task_id))
  : selectedKeys.value)
let reminderRequestId = ''
let reminderRequestKey = ''
function clearSelection() { allMatching.value = false; excludedKeys.value = []; selectedKeys.value = []; reminderRequestId = '' }
function selectMatching(checked: boolean) { clearSelection(); allMatching.value = checked }
function updateSelection(keys: string[]) {
  if (openingDisabled.value) return
  reminderRequestId = ''
  if (rangeMode.value && allMatching.value) {
    const next = new Set(excludedKeys.value)
    for (const row of rows.value.filter(item => item.selectable !== false)) {
      const key = String(row.task_id)
      if (keys.includes(key)) next.delete(key)
      else next.add(key)
    }
    excludedKeys.value = [...next]
  } else selectedKeys.value = keys
}
const taskMap = ref(new Map<string, PerformanceTaskDelegationTarget & { can_authorize?: boolean }>())
const openingPeopleMap = ref(new Map<string, ReminderListResult['items'][number]>())
const openedEmployeeNos = ref(new Set<string>())
const delegationOpen = ref(false)
const delegationAction = ref<'AUTHORIZE' | 'TRANSFER'>('AUTHORIZE')
const delegationTasks = computed(() => {
  const targets = new Map<string, PerformanceTaskDelegationTarget & { can_authorize: true }>()
  for (const key of selectedKeys.value) {
    const task = taskMap.value.get(key)
    if (!task?.can_authorize) continue
    const targetKey = task.task_map?.length && task.employee_no ? `${task.project_id}:${task.employee_no}` : `${task.project_id}:task:${task.task_id}`
    const existing = targets.get(targetKey)
    if (!existing) {
      targets.set(targetKey, { ...task, can_authorize: true, task_map: [...(task.task_map || [])] })
      continue
    }
    const taskRoles = new Map((existing.task_map || []).map(option => [`${option.task_id}:${option.role_key}`, option]))
    for (const option of task.task_map || []) taskRoles.set(`${option.task_id}:${option.role_key}`, option)
    existing.task_map = [...taskRoles.values()]
  }
  return [...targets.values()]
})
function delegationCompleted(count: number, _notificationStatus?: string, _recordId?: number | string, skippedCount = 0) { clearSelection(); void load(); notice.value = `已处理 ${count} 个任务${skippedCount ? `，跳过 ${skippedCount} 个无原处理人任务` : ''}` }
const page = ref(1)
const pageSize = ref(50)
const sortKey = ref('')
const sortOrder = ref<PerformanceSortOrder>('')
const total = ref(0)
const loading = ref(false)
const actionLoading = ref(false)
const delegationDisabled = computed(() => loading.value || actionLoading.value || (!allMatching.value && !delegationTasks.value.length))
const error = ref('')
const notice = ref('')
const columnDrawerOpen = ref(false)
const confirmOpen = ref(false)
const remindConfirmOpen = ref(false)
const openingForbidden = ref(false)
const openingDisabled = ref(false)
function setOpeningDisabled(disabled: boolean) {
  const changed = openingDisabled.value !== disabled
  openingDisabled.value = disabled
  if (!disabled) return
  clearSelection()
  confirmOpen.value = false
  if (changed) {
    notice.value = ''
    emit('opening-policy-disabled')
  }
}
function applyOpeningPolicy(result: ReminderListResult) {
  setOpeningDisabled(props.mode === 'open-result' && (result.manualOpeningEnabled === false
    || result.items.some(item => item.unavailable_reason === 'ORG_MANUAL_OPENING_DISABLED')))
}
const emptyText = computed(() => executorMode.value ? '暂无待完成的结果沟通任务' : props.mode === 'open-result' ? '暂无未开通绩效结果的人员' : props.mode === 'preview' ? '暂无符合条件的员工' : '暂无未完成的被评估人')
const skipRecentlyReminded = ref(true)
let requestSequence = 0
let disposed = false

function setLoadError(cause: unknown, fallback: string) {
  const status = (cause as { response?: { status?: number } })?.response?.status
  openingForbidden.value = (props.mode === 'open-result' && status === 403) || (executorMode.value && status === 404)
  if (executorMode.value) {
    rows.value = []
    total.value = 0
  }
  error.value = openingForbidden.value ? (executorMode.value ? '通知不存在或无权查看' : '无开通绩效结果权限') : fallback
}

const visibleColumns = computed(() => selectedColumnKeys.value.map(key => columns.value.find(column => column.key === key)).filter((column): column is ReminderColumn => Boolean(column)))
const tableColumns = computed(() => visibleColumns.value.map(column => ({ key: column.key, label: column.label, width: column.minWidth || 144, fixed: column.key === 'display_name', fitContent: column.key === 'display_name', sortable: !executorMode.value && column.key !== 'reminder_target' && column.key !== 'hrbp' })))
const sortedRows = computed(() => sortPerformanceRows(rows.value, sortKey.value, sortOrder.value, (row, key) => reminderCellValue(row, key)))
const hiddenColumnCount = computed(() => Math.max(0, columns.value.length - selectedColumnKeys.value.length))
const selectAllEligible = computed(() => props.selectAllAvailable ?? (props.mode === 'cycle-remind' || props.mode === 'open-result'))
const preservePageSelection = computed(() => props.mode === 'open-result' || selectAllEligible.value)
const reminderScopeKey = computed(() => {
  const { projectId, cycleId, nodeId, reviewType, employeeNo, sourceTaskId, targetTaskId, departmentPath, resultKind } = props.context
  return JSON.stringify([projectId, cycleId, nodeId, reviewType, employeeNo, sourceTaskId, targetTaskId, departmentPath, resultKind, props.mode, memberPickerEnabled.value])
})
const memberSearchKey = computed(() => JSON.stringify([reminderScopeKey.value, filters.value]))

async function searchMembers(keyword: string) {
  const query = { context: props.context, keyword, page: 1, pageSize: 50, ...queryFilters() }
  const result = await (props.provider ? props.provider(query) : defaultProvider(query, true))
  return result.items
}

function cacheOpeningPeople(items: ReminderListResult['items']) {
  if (props.mode !== 'open-result') return items
  return items.map(row => {
    const current = openedEmployeeNos.value.has(row.employee_no) ? { ...row, selectable: false, status: 'unavailable', unavailable_reason: 'ALREADY_OPENED' } : row
    openingPeopleMap.value.set(String(row.task_id), current)
    return current
  })
}

function reminderCellValue(person: ReminderListResult['items'][number], key: string) {
  return props.mode === 'open-result' && key.startsWith('rating:') ? person.ratings?.[key]?.label || '--' : defaultReminderCellValue(person, key)
}

function openingColumns(items: ReminderListResult['items'], ratingColumns: Array<{ key: string; label: string }> = []): ReminderColumn[] {
  const allowedKeys = new Set(reminderColumnsForVisibility(items).map(column => column.key))
  const profileColumns: ReminderColumn[] = [
    { key: 'completion', label: '360° 评估率', minWidth: 144 },
    { key: 'direct_supervisor', label: '直属上级', minWidth: 144 },
    { key: 'hrbp', label: 'HRBP', minWidth: 184 },
    { key: 'job_sequence', label: '序列', minWidth: 104 },
    { key: 'hire_date', label: '入职日期', minWidth: 134 },
    { key: 'department', label: '所属部门', minWidth: 224 },
    { key: 'organization_path', label: '部门全路径', visibleByDefault: false, minWidth: 240 },
    { key: 'project_name', label: '所属项目', visibleByDefault: false, minWidth: 184 },
    { key: 'previous_position_level', label: '上期职级', visibleByDefault: false, minWidth: 124 },
    { key: 'employee_type', label: '人员类型', visibleByDefault: false, minWidth: 120 },
  ]
  return [
    { key: 'display_name', label: '姓名', locked: true, minWidth: 224 },
    ...ratingColumns.map(column => ({ ...column, visibleByDefault: true, minWidth: 144 })),
    ...profileColumns.filter(column => allowedKeys.has(column.key)),
  ]
}

async function defaultProvider(query: Parameters<ReminderProvider>[0], silent = false): Promise<ReminderListResult> {
  if (props.mode === 'cycle-remind') {
    const args = [query.context.cycleId, query.context.nodeId, query.keyword, query.page, query.pageSize, query.context.departmentPath] as const
    const result = query.employeeNo
      ? await projectManagementApi.reminderPeople(...args, query.context.resultKind, query.filters, silent, query.employeeNo)
      : silent
        ? await projectManagementApi.reminderPeople(...args, query.context.resultKind, query.filters, true)
        : query.filters
          ? await projectManagementApi.reminderPeople(...args, query.context.resultKind, query.filters)
          : query.context.resultKind ? await projectManagementApi.reminderPeople(...args, query.context.resultKind) : await projectManagementApi.reminderPeople(...args)
    return {
      items: result.items,
      total: result.total,
      selectableCount: result.selectable_count,
      columns: reminderColumnsForVisibility(result.items),
      capabilities: { canRemind: result.can_remind === true, canAuthorize: result.items.some(item => item.can_authorize), canTransfer: query.context.nodeId !== 'calibration' && result.items.some(item => item.can_authorize), canExport: true },
    }
  }
  if (props.mode === 'open-result') {
    const args = [query.context.cycleId, query.keyword.trim(), query.page, query.pageSize] as const
    const result = query.employeeNo ? await projectManagementApi.openingPeople(...args, query.employeeNo) : await projectManagementApi.openingPeople(...args)
    const items = result.items.map(item => ({
      job_family: null, job_category: null, standard_position: null, position_level: null,
      job_sequence: null, hire_date: null, department: null, employee_type: null, employment_status: null,
      ...item,
      task_id: item.employee_no,
      status: item.can_open ? 'pending' : 'unavailable', selectable: item.can_open, due_at: null,
    }))
    return {
      items,
      total: result.total,
      manualOpeningEnabled: result.manual_opening_enabled,
      columns: openingColumns(items, result.rating_columns),
      capabilities: { canRemind: false, canAuthorize: false, canTransfer: false, canExport: true },
    }
  }
  const result = await performanceWorkbenchApi.taskPeople(query.context.projectId, query.context.nodeId, 'pending', query.keyword.trim() || undefined)
  const start = (query.page - 1) * query.pageSize
  return {
    items: result.slice(start, start + query.pageSize),
    total: result.length,
    columns: reminderColumnsForVisibility(result),
    capabilities: { canRemind: true, canAuthorize: false, canTransfer: false, canExport: true },
  }
}

async function load({ silent = false } = {}) {
  const sequence = ++requestSequence
  if (!silent) {
    loading.value = true
    error.value = ''
    openingForbidden.value = false
  }
  const requestedEmployeeNo = employeeNo.value
  const query = { context: props.context, keyword: searchKeyword.value, page: page.value, pageSize: pageSize.value, ...queryFilters(requestedEmployeeNo) }
  try {
    const result = await (props.provider ? props.provider(query) : defaultProvider(query, silent))
    if (sequence !== requestSequence) return
    applyOpeningPolicy(result)
    loadedKeyword.value = query.keyword
    loadedEmployeeNo.value = requestedEmployeeNo
    rows.value = cacheOpeningPeople(result.items)
    for (const row of result.items) taskMap.value.set(String(row.task_id), { task_id: Number(row.task_id), project_id: row.project_id || props.context.projectId, employee_no: row.employee_no, display_name: row.display_name, avatar_url: row.avatar_url, avatar_fallback_text: row.avatar_fallback_text, task_map: row.task_map || [], can_authorize: row.can_authorize })
    total.value = result.total
    selectableCount.value = result.selectableCount ?? result.total
    emit('loaded', result.total)
    columns.value = result.columns.length ? result.columns : defaultReminderColumns
    capabilities.value = result.capabilities
    if (props.mode === 'cycle-remind' && REMINDER_DELEGATION_HIDDEN_NODE_KEYS.has(props.context.nodeId)) {
      capabilities.value = { ...capabilities.value, canAuthorize: false, canTransfer: false }
    }
    const retainedKeys = selectedColumnKeys.value.filter(key => columns.value.some(column => column.key === key))
    const configuredDefaults = columns.value.filter(column => column.visibleByDefault !== false).map(column => column.key)
    selectedColumnKeys.value = ((!columnsInitialized.value && props.mode === 'preview') || !retainedKeys.length) ? configuredDefaults : retainedKeys
    columnsInitialized.value = true
    const availableKeys = new Set(rows.value.filter(row => row.selectable !== false).map(row => String(row.task_id)))
    if (!preservePageSelection.value) selectedKeys.value = selectedKeys.value.filter(key => availableKeys.has(key))
    else if (props.mode === 'open-result') selectedKeys.value = selectedKeys.value.filter(key => openingPeopleMap.value.get(key)?.selectable !== false)
  } catch (cause) {
    if (sequence === requestSequence && (!silent || (cause as { response?: { status?: number } })?.response?.status === 403)) setLoadError(cause, props.mode === 'preview' ? '人员加载失败，请稍后重试' : '未完成人员加载失败，请稍后重试')
  } finally {
    if (!silent && sequence === requestSequence) loading.value = false
  }
}

async function initialize() {
  const sequence = ++requestSequence
  loading.value = true
  error.value = ''
  openingForbidden.value = false
  notice.value = ''
  clearSelection()
  taskMap.value = new Map()
  openingPeopleMap.value = new Map()
  const requestedEmployeeNo = employeeNo.value
  const query = { context: { ...props.context }, keyword: searchKeyword.value, page: page.value, pageSize: pageSize.value, ...queryFilters(requestedEmployeeNo) }
  try {
    const provider = props.provider || defaultProvider
    const result = await provider(query)
    if (sequence !== requestSequence) return
    applyOpeningPolicy(result)
    rows.value = cacheOpeningPeople(result.items)
    for (const row of result.items) taskMap.value.set(String(row.task_id), { task_id: Number(row.task_id), project_id: row.project_id || props.context.projectId, employee_no: row.employee_no, display_name: row.display_name, avatar_url: row.avatar_url, avatar_fallback_text: row.avatar_fallback_text, task_map: row.task_map || [], can_authorize: row.can_authorize })
    total.value = result.total
    selectableCount.value = result.selectableCount ?? result.total
    columns.value = result.columns
    selectedColumnKeys.value = columns.value.filter(column => column.visibleByDefault !== false).map(column => column.key)
    capabilities.value = result.capabilities
    if (props.mode === 'cycle-remind' && REMINDER_DELEGATION_HIDDEN_NODE_KEYS.has(props.context.nodeId)) {
      capabilities.value = { ...capabilities.value, canAuthorize: false, canTransfer: false }
    }
    emit('loaded', result.total)
    if (rangeMode.value) {
      allMatching.value = selectAllEligible.value
      excludedKeys.value = []
    } else if (selectAllEligible.value && props.mode === 'open-result' && !openingDisabled.value) {
      let nextTotal = result.total
      if (nextTotal > result.items.length) {
        for (let nextPage = 1; (nextPage - 1) * 100 < nextTotal; nextPage++) {
          const next = await provider({ ...query, page: nextPage, pageSize: 100 })
          if (sequence !== requestSequence) return
          applyOpeningPolicy(next)
          if (openingDisabled.value) break
          if (!next.items.length && (nextPage - 1) * 100 < next.total) throw new Error('人员名单已变化，请刷新后重试')
          cacheOpeningPeople(next.items)
          nextTotal = next.total
        }
      }
      if (!openingDisabled.value) selectedKeys.value = [...openingPeopleMap.value].filter(([, row]) => row.selectable !== false).map(([key]) => key)
    } else if (selectAllEligible.value && props.mode !== 'open-result') {
      const selection: string[] = []
      for (let nextPage = 1; (nextPage - 1) * 100 < result.total; nextPage++) {
        const next = await provider({ ...query, page: nextPage, pageSize: 100 })
        if (sequence !== requestSequence) return
        if (next.total !== result.total || !next.items.length) throw new Error('人员名单已变化，请刷新后重试')
        for (const row of next.items) taskMap.value.set(String(row.task_id), { task_id: Number(row.task_id), project_id: row.project_id || props.context.projectId, employee_no: row.employee_no, display_name: row.display_name, avatar_url: row.avatar_url, avatar_fallback_text: row.avatar_fallback_text, task_map: row.task_map || [], can_authorize: row.can_authorize })
        selection.push(...next.items.filter(row => row.selectable !== false).map(row => String(row.task_id)))
      }
      selectedKeys.value = [...new Set(selection)]
    }
    loadedKeyword.value = query.keyword
    loadedEmployeeNo.value = requestedEmployeeNo
  } catch (cause) {
    if (sequence === requestSequence) { selectedKeys.value = []; setLoadError(cause, '人员加载失败，请重新加载'); rows.value = [] }
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

function selectMember(value: string | null) {
  if (!memberPickerEnabled.value || value === employeeNo.value || actionLoading.value || confirmOpen.value || remindConfirmOpen.value || delegationOpen.value) return
  employeeNo.value = value
  searchKeyword.value = ''
  page.value = 1
  void initialize()
}

function reload() {
  if (memberPickerEnabled.value) return
  searchKeyword.value = keyword.value.trim()
  page.value = 1
  void initialize()
}

function changePage(nextPage: number) {
  if (actionLoading.value || (memberPickerEnabled.value && loading.value)) return
  page.value = nextPage
  if (!preservePageSelection.value) selectedKeys.value = []
  void load()
}

function changePageSize(size: number) { if (actionLoading.value || (memberPickerEnabled.value && loading.value)) return; pageSize.value = size; page.value = 1; void load() }
function changeSort(value: { key: string; order: PerformanceSortOrder }) { sortKey.value = value.key; sortOrder.value = value.order }

function applyColumns(keys: string[]) {
  selectedColumnKeys.value = keys
  columnDrawerOpen.value = false
}

function handleFilter(anchor?: HTMLElement) {
  if (!props.filterOptionsProvider || !anchor || actionLoading.value) return
  filterAnchor.value = anchor
  filterVisible.value = true
  emit('filter')
}

function applyFilters(value: PerformanceMemberFilters) {
  if (actionLoading.value || remindConfirmOpen.value) return
  filters.value = value.conditions.length ? value : undefined
  page.value = 1
  void initialize()
}

function queryFilters(employeeNo?: string | null) {
  return { ...(filters.value ? { filters: filters.value } : {}), ...(employeeNo ? { employeeNo } : {}) }
}

async function exportPreviewRows() {
  const provider = props.provider || defaultProvider
  const query = { context: { ...props.context }, keyword: loadedKeyword.value, page: 1, pageSize: 100, ...queryFilters(loadedEmployeeNo.value) }
  const exportColumns = [...visibleColumns.value]
  const exported = [exportColumns.map(column => column.label)]
  let count = 0
  let expected: number | undefined
  do {
    const result = await provider({ ...query })
    if (expected === undefined) expected = result.total
    if (result.total !== expected || (count < expected && !result.items.length)) throw new Error('人员名单已变化，请刷新后重试')
    exported.push(...result.items.map(person => exportColumns.map(column => String(reminderCellValue(person, column.key)))))
    count += result.items.length
    query.page += 1
  } while (count < expected)
  return exported
}

async function handleAction(action: 'remind' | 'authorize' | 'transfer' | 'open-result') {
  if (action === 'open-result') {
    if (selectedKeys.value.length && !openingDisabled.value && !loading.value) confirmOpen.value = true
    return
  }
  if (action !== 'remind') {
    if (loading.value || actionLoading.value || error.value) return
    if (rangeMode.value && allMatching.value) {
      actionLoading.value = true
      try {
        const keys: string[] = []
        const provider = props.provider || defaultProvider
        const query = { context: props.context, keyword: loadedKeyword.value, pageSize: 100, ...queryFilters(loadedEmployeeNo.value) }
        for (let nextPage = 1; (nextPage - 1) * 100 < total.value; nextPage++) {
          const result = await provider({ ...query, page: nextPage })
          if (disposed) return
          if (!result.items.length) throw new Error('名单已变化')
          for (const row of result.items) {
            const key = String(row.task_id)
            taskMap.value.set(key, { task_id: Number(row.task_id), project_id: row.project_id || props.context.projectId, employee_no: row.employee_no, display_name: row.display_name, avatar_url: row.avatar_url, avatar_fallback_text: row.avatar_fallback_text, task_map: row.task_map || [], can_authorize: row.can_authorize })
            if (row.selectable !== false && !excludedKeys.value.includes(key)) keys.push(key)
          }
        }
        selectedKeys.value = keys
        allMatching.value = false
        excludedKeys.value = []
      } catch { return } finally { actionLoading.value = false }
    }
    if (!delegationTasks.value.length) return
    delegationAction.value = action === 'transfer' ? 'TRANSFER' : 'AUTHORIZE'
    delegationOpen.value = true
    return
  }
  if (!selectedCount.value || !capabilities.value.canRemind || actionLoading.value || loading.value || error.value) return
  remindConfirmOpen.value = true
}

async function confirmRemind() {
  if (!selectedCount.value || !capabilities.value.canRemind || actionLoading.value || loading.value || error.value) return
  const submittedKeys = [...selectedKeys.value]
  actionLoading.value = true
  notice.value = ''
  try {
    if (props.mode === 'cycle-remind') {
      const serializedFilters = filters.value && JSON.stringify(filters.value)
      const requestKey = JSON.stringify([reminderScopeKey.value, allMatching.value, submittedKeys, excludedKeys.value, loadedKeyword.value, loadedEmployeeNo.value, skipRecentlyReminded.value, serializedFilters])
      if (requestKey !== reminderRequestKey) { reminderRequestId = ''; reminderRequestKey = requestKey }
      reminderRequestId ||= createReminderRequestId()
      await projectManagementApi.submitCycleReminder(props.context.cycleId, props.context.nodeId, {
        is_select_all: allMatching.value,
        selected_task_ids: allMatching.value ? [] : submittedKeys.map(Number),
        deselected_task_ids: allMatching.value ? excludedKeys.value.map(Number) : [],
        keyword: loadedKeyword.value || undefined,
        ...(loadedEmployeeNo.value ? { employee_no: loadedEmployeeNo.value } : {}),
        ...(serializedFilters ? { filters: serializedFilters } : {}),
      }, props.context.departmentPath, skipRecentlyReminded.value, props.context.resultKind, reminderRequestId)
    } else {
      const result = await projectManagementApi.remindTasks(props.context.projectId, props.context.nodeId, submittedKeys.map(Number))
      if (result.delivery_status !== 'success' || result.failed_task_ids?.length || result.preview_task_ids?.length) return
    }
    if (disposed) return
    clearSelection()
    ElMessage.success(rangeMode.value ? '催办已受理' : '催办成功')
    if (rangeMode.value && !loading.value) void load({ silent: true })
  } catch {
    if (!disposed && rangeMode.value) ElMessage.error('催办未确认受理，请稍后重试')
  } finally {
    actionLoading.value = false
    remindConfirmOpen.value = false
  }
}

async function confirmResults() {
  if (!selectedKeys.value.length || actionLoading.value || loading.value || error.value || openingDisabled.value) return
  const submittedKeys = [...selectedKeys.value]
  const selected = [...new Set(submittedKeys.map(key => openingPeopleMap.value.get(key)).filter(row => row && row.selectable !== false && !openedEmployeeNos.value.has(row.employee_no)).map(row => row!.employee_no))]
  if (!selected.length) { confirmOpen.value = false; return }
  actionLoading.value = true
  let accepted = 0
  let skipped = 0
  const completed = new Set<string>()
  try {
    for (let start = 0; start < selected.length; start += 500) {
      const result = await projectManagementApi.openResults(props.context.cycleId, selected.slice(start, start + 500))
      if (disposed) return
      accepted += result.accepted_employee_nos.length
      skipped += result.skipped_employee_nos.length
      for (const employeeNo of result.accepted_employee_nos) openedEmployeeNos.value.add(employeeNo)
      for (const employeeNo of [...result.accepted_employee_nos, ...result.skipped_employee_nos]) completed.add(employeeNo)
      rows.value = cacheOpeningPeople(rows.value)
      for (const [key, row] of openingPeopleMap.value) {
        if (openedEmployeeNos.value.has(row.employee_no)) openingPeopleMap.value.set(key, { ...row, selectable: false, status: 'unavailable', unavailable_reason: 'ALREADY_OPENED' })
      }
      if (result.manual_opening_enabled === false || Object.values(result.skipped_reasons).includes('ORG_MANUAL_OPENING_DISABLED')) {
        setOpeningDisabled(true)
        notice.value = accepted ? `实际开通 ${accepted} 人；本组织已不允许手动开通其余绩效结果` : ''
        await load()
        return
      }
    }
    confirmOpen.value = false
    if (accepted) selectedKeys.value = []
    notice.value = `实际开通 ${accepted} 人，跳过 ${skipped} 人`
  } catch {
    if (disposed) return
    if (accepted) selectedKeys.value = submittedKeys.filter(key => !completed.has(openingPeopleMap.value.get(key)?.employee_no || ''))
    notice.value = accepted ? `实际开通 ${accepted} 人，跳过 ${skipped} 人；其余结果开通失败，请稍后重试` : '结果开通失败，请稍后重试'
  } finally {
    actionLoading.value = false
  }
}

watch(reminderScopeKey, () => {
  filterVisible.value = false
  if (memberPickerEnabled.value || employeeNo.value) {
    employeeNo.value = null
    loadedEmployeeNo.value = null
    searchKeyword.value = ''
    keyword.value = ''
  }
  columnsInitialized.value = false
  openedEmployeeNos.value = new Set()
  page.value = 1
  selectedKeys.value = []
  void initialize()
})
onMounted(() => void initialize())
onBeforeUnmount(() => { disposed = true; requestSequence++ })
</script>

<style scoped>
.performance-reminder-panel :deep(.performance-sort-header) { height:var(--ui-table-sort-header-height); font-weight:400; }
.reminder-target :deep(.member-avatar) { width:var(--performance-member-avatar-size-sm); height:var(--performance-member-avatar-size-sm); flex-basis:var(--performance-member-avatar-size-sm); }
.performance-reminder-panel__description.is-statistics { display:flex; align-items:center; flex-wrap:wrap; }
.is-statistics > span + span::before { content:''; display:inline-block; height:var(--spacing-3); margin:0 var(--spacing-3); border-left:var(--ui-control-border-width) solid var(--perf-n-300); vertical-align:middle; }

.performance-reminder-panel :deep(.selection-bar) { left:0!important; right:0!important; bottom:0; width:100vw; z-index:30; height:calc(var(--spacing-5) * 3); padding:0 var(--spacing-5); }
.performance-reminder-panel :deep(.selection-bar-spacer) { height:calc(var(--spacing-5) * 3); }
.performance-reminder-panel :deep(thead .feishu-cell) { font-weight:400; }

.cell-text { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.completion-text { color: var(--color-primary); }
.performance-reminder-panel :deep(.performance-button svg) { display:inline-block; width:var(--performance-filter-icon-size); height:var(--performance-filter-icon-size); margin-right:var(--spacing-1); flex:none; }
.reminder-target { display:inline-flex; max-width:100%; padding:var(--radius-xs) var(--spacing-2); border-radius:calc(var(--radius-lg) * 2); background:var(--perf-n-200); }
.table-state { display:grid; min-height:var(--ui-table-empty-height); place-content:center; gap:var(--spacing-2); color:var(--perf-n-600); }
.table-state--error { color:var(--performance-completion-error-color); }

.performance-reminder-panel.is-preview .performance-reminder-card__toolbar :deep(.search-input) { flex: 0 1 var(--search-input-width); max-width: var(--search-input-width); }
.performance-reminder-panel.is-preview .performance-reminder-card__toolbar :deep(.list-toolbar) { flex-wrap: wrap; }
.performance-reminder-panel{display:flex;min-width:0;min-height:100%;flex-direction:column}.performance-reminder-panel__heading{margin:0 0 var(--spacing-4)}.performance-reminder-panel__heading h2{margin:0;color:var(--perf-n-900);font-size:var(--page-title-size);font-weight:600;line-height:var(--page-title-line-height)}.performance-reminder-panel__description{margin:0;color:var(--perf-n-600);font-size:var(--font-size-md);line-height:var(--page-title-desc-line-height)}.performance-reminder-card{position:relative;display:flex;min-width:0;min-height:0;flex:1 0 auto;flex-direction:column;padding:0 var(--spacing-6) var(--spacing-6);box-sizing:border-box;border:var(--ui-control-border-width) solid transparent;border-radius:var(--radius-lg);background:var(--color-bg-card);box-shadow:var(--performance-member-scope-shadow);--performance-table-container-padding:var(--performance-review-surface-inset)}.card-sticky-mask{position:sticky;top:calc(-1 * var(--performance-table-container-padding, 0));z-index:19;flex:none;height:var(--spacing-5);margin:0 calc(-1 * var(--spacing-6));border-radius:var(--radius-lg) var(--radius-lg) 0 0;background:var(--color-bg-card)}.performance-reminder-card__toolbar{margin:0 calc(-1 * var(--spacing-6));padding:0 var(--spacing-6);background:var(--color-bg-card)}.performance-reminder-card__toolbar :deep(.list-toolbar){margin:0 calc(-1 * var(--spacing-6));padding:0 var(--spacing-6);background:var(--color-bg-card)}
.performance-reminder-card__toolbar + .performance-table-summary{margin-top:var(--page-gap-toolbar-table);margin-bottom:calc(var(--spacing-5) / 3)}.performance-reminder-card__toolbar :deep(.search-input){flex:1;min-width:0}.performance-reminder-notice{margin-top:var(--spacing-3);color:var(--color-primary);font-size:var(--font-size-md);line-height:var(--page-title-desc-line-height)}
</style>
