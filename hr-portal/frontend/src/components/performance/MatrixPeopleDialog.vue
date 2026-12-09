<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { projectManagementApi, type ProjectMatrixPerson, type ProjectMember, type PerformancePeopleProvider, type ProjectMemberPage } from '@/api/performance'
import type { PerformanceTableColumn } from './performanceTableColumns'
import { formatDisplayDateTime } from '@/utils/datetime'
import ProjectMemberColumnDrawer, { type MemberColumnOption } from './ProjectMemberColumnDrawer.vue'
import PerformanceTableSummary from './PerformanceTableSummary.vue'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformanceListToolbar from './PerformanceListToolbar.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceEvaluateRatioPopover from './PerformanceEvaluateRatioPopover.vue'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'

const props = defineProps<{
  modelValue: boolean
  projectId: number
  cycleName: string
  level?: string
  ratingKey?: string
  ratingLabel?: string
  description?: string
  provider?: PerformancePeopleProvider
  people?: ProjectMatrixPerson[]
  bu?: string | null
  legacyColumns?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; 'select-member': [member: ProjectMember] }>()
const columnKeys = defineModel<string[] | null>('columnKeys', { default: null })
const columnDrawerOpen = ref(false)

const rows = ref<ProjectMember[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')
const keyword = ref('')
const page = ref(1)
const pageSize = ref(50)
const sortKey = ref('name')
const sortOrder = ref<'asc' | 'desc' | ''>('asc')

const columnSchema = ref<ProjectMemberPage | null>(null)
const entrySpinner = inject('performance-people-entry-spinner', false)
const showTable = computed(() => !entrySpinner || Boolean(columnSchema.value || props.people))
const baseColumns: MemberColumnOption[] = [
  { key: 'name', label: '姓名', width: 422, locked: true, sortable: true },
  { key: 'department_path', label: '部门全路径', width: 422 },
  { key: 'rating', label: '绩效评级', width: 271, sortable: true },
  { key: 'completion', label: '360° 评估率', width: 271, sortable: true },
  { key: 'job_sequence', label: '序列', width: 196, sortable: true },
  { key: 'position_level', label: '职级', width: 234, sortable: true },
]
const availableColumns = computed(() => {
  const schema = columnSchema.value
  const allowed = schema?.allowed_column_keys
  if (props.legacyColumns) return baseColumns.filter(column => !allowed || allowed.includes(column.key)).map(column => ({
    ...column, sortable: column.sortable && (!schema?.sort_keys || schema.sort_keys.includes(column.key)),
  }))
  const ratings = schema?.rating_columns
  const legacy = ratings?.length
    ? baseColumns.flatMap(column => column.key === 'rating' ? ratings.map(rating => ({ ...column, ...rating })) : [column])
    : baseColumns
  const source = schema?.columns ?? (schema || props.people ? legacy : baseColumns.slice(0, 1))
  return source.filter(column => !allowed || allowed.includes(column.key)).map(column => ({
    ...column,
    locked: column.key === 'name' || column.locked || schema?.locked_column_keys?.includes(column.key),
    sortable: schema?.sort_keys ? schema.sort_keys.includes(column.key) : column.sortable === true,
  }))
})
const selectedKeys = computed(() => {
  const available = availableColumns.value
  const allowed = new Set(available.map(column => column.key))
  const defaults = (!props.legacyColumns && columnSchema.value?.default_column_keys) || available.filter(column => column.visible_by_default !== false).map(column => column.key)
  return [...new Set([...available.filter(column => column.locked).map(column => column.key), ...(columnKeys.value ?? defaults).filter(key => allowed.has(key))])]
})
const columns = computed<PerformanceTableColumn[]>(() => selectedKeys.value.flatMap(key => {
  const column = availableColumns.value.find(item => item.key === key)
  return column ? [{ key, label: column.label, fixed: key === 'name', fitContent: key === 'name', width: column.width == null ? undefined : Number(column.width), sortable: column.sortable }] : []
}))
const hiddenColumnCount = computed(() => availableColumns.value.length - selectedKeys.value.length)

const subtitle = computed(() => props.description || `符合「${props.cycleName}-终评状态：已完成，${props.cycleName}-职级：${props.level}，${props.cycleName}-绩效评级（终评）：${props.ratingLabel}」的员工`)

function cellValue(row: ProjectMember, key: string) {
  const value = row.column_values && Object.prototype.hasOwnProperty.call(row.column_values, key) ? row.column_values[key] : row[key as keyof ProjectMember]
  if (key === 'final_review_modified_at') return formatDisplayDateTime(typeof value === 'string' ? value : null, '--')
  return value == null || value === '' ? '--' : value
}
function applyColumnKeys(keys: string[]) {
  columnKeys.value = keys
  columnDrawerOpen.value = false
}

function matrixPersonRow(person: ProjectMatrixPerson, index: number): ProjectMember {
  return {
    ...person,
    id: person.root_review_id ?? index,
    employee_no: person.employee_no,
    display_name: person.display_name,
    employment_status: person.employment_status,
    avatar_url: person.avatar_url ?? null,
    avatar_fallback_text: person.avatar_fallback_text,
    rating: props.ratingLabel,
    rating_tone: null,
    completion: null,
    department_path: null,
  } as ProjectMember
}

function localRows() {
  const normalized = (props.people || []).map(matrixPersonRow)
  const term = keyword.value.trim().toLocaleLowerCase()
  const filtered = term
    ? normalized.filter(row => row.display_name.toLocaleLowerCase().includes(term) || row.employee_no.toLocaleLowerCase().includes(term))
    : normalized
  const direction = sortOrder.value === 'desc' ? -1 : 1
  const sorted = sortOrder.value ? [...filtered].sort((left, right) => {
    const key = sortKey.value === 'position_level' ? 'position_level' : sortKey.value === 'rating' ? 'rating' : sortKey.value === 'completion' ? 'completion' : 'display_name'
    const leftValue = (left as unknown as Record<string, unknown>)[key]
    const rightValue = (right as unknown as Record<string, unknown>)[key]
    return String(leftValue || '').localeCompare(String(rightValue || ''), 'zh-CN', { numeric: true }) * direction
  }) : filtered
  total.value = sorted.length
  rows.value = sorted.slice((page.value - 1) * pageSize.value, page.value * pageSize.value)
}

let requestId = 0
async function load() {
  const request = ++requestId
  if (!props.modelValue) return
  loading.value = true
  error.value = ''
  if (props.people) {
    localRows()
    loading.value = false
    return
  }
  if (!props.projectId && !props.provider) {
    loading.value = false
    return
  }
  try {
    const result = await (props.provider ? props.provider({ keyword: keyword.value.trim() || undefined, page: page.value, pageSize: pageSize.value, sortBy: sortKey.value || undefined, sortOrder: sortOrder.value || undefined }) : projectManagementApi.members(
      props.projectId,
      keyword.value.trim() || undefined,
      page.value,
      pageSize.value,
      sortKey.value || undefined,
      sortOrder.value || undefined,
      props.level,
      props.ratingKey,
      ...(props.bu != null ? [props.bu] : []),
      ))
    if (request !== requestId) return
    rows.value = result.items
    columnSchema.value = result
    total.value = result.total
  } catch {
    if (request !== requestId) return
    rows.value = []
    total.value = 0
    error.value = '人员列表加载失败，请稍后重试'
  } finally {
    if (request === requestId) loading.value = false
  }
}

function search() { page.value = 1; void load() }
function clearSearch() { keyword.value = ''; page.value = 1; void load() }
function changePage(value: number) { page.value = value; void load() }
function changePageSize(value: number) { pageSize.value = value; page.value = 1; void load() }
function changeSort(payload: { key: string; order: 'asc' | 'desc' | '' }) {
  sortKey.value = payload.key
  sortOrder.value = payload.order
  page.value = 1
  void load()
}
function close() { emit('update:modelValue', false) }
function onRowClick(row: ProjectMember) {
  if (row.can_view_detail) emit('select-member', row)
}

watch(() => [props.modelValue, props.provider], () => {
  requestId++
  columnDrawerOpen.value = false
  if (!props.modelValue) return
  rows.value = []
  total.value = 0
  columnSchema.value = null
  keyword.value = ''
  page.value = 1
  sortKey.value = 'name'
  sortOrder.value = 'asc'
  void load()
}, { immediate: true })
onBeforeUnmount(() => { requestId++ })
</script>

<template>
  <UiFullScreenModal v-if="modelValue" class="matrix-people-dialog" title="人员列表" :show-footer="false" content-scroll="inner" @back="close">
    <template #subtitle><span class="matrix-people-subtitle">{{ subtitle }}</span></template>
    <div class="matrix-people-page">
      <UiSurface class="matrix-people-surface" :class="{ 'matrix-people-surface--loading': !showTable && loading }" radius="all" min-width="0" padding="0 var(--ui-surface-padding) var(--ui-surface-padding)" shadow>
      <p v-if="error" class="matrix-people-error" role="alert">{{ error }} <button type="button" @click="load">重新加载</button></p>
      <PerformanceLoadingIndicator v-if="!showTable && loading" class="matrix-people-entry-loading" label="正在加载人员列表" />
      <PerformanceListToolbar v-if="showTable" v-model:keyword="keyword" search-placeholder="搜索成员" search-aria-label="搜索成员" search-fill :show-filter="false" @search="search" @clear="clearSearch" />
      <PerformanceTableSummary v-if="showTable && !legacyColumns && (columnSchema || people)" :total="total" :hidden-column-count="hiddenColumnCount" aria-live="polite" @columns="columnDrawerOpen = true" />
      <div v-else-if="showTable && legacyColumns" class="matrix-people-result" aria-live="polite">{{ total }}个结果</div>
      <PerformanceManagementTable
        v-if="showTable"
        class="matrix-people-table"
        :rows="rows"
        :columns="columns"
        :loading="loading"
        loading-text="正在加载人员…"
        :empty-text="error || '暂无人员'"
        table-aria-label="人员列表"
        pagination-aria-label="人员列表分页"
        scroll-mode="page"
        :sticky-header-top="0"
        row-key="employee_no"
        :page="page"
        :page-size="pageSize"
        :total="total"
        :sort-key="sortKey"
        :sort-order="sortOrder"
        sort-mode="remote"
        :clickable-rows="rows.some(row => row.can_view_detail)"
        @row-click="onRowClick"
        @page-change="changePage"
        @page-size-change="changePageSize"
        @sort-change="changeSort"
      >
        <template #cell="{ row, column }">
          <PerformanceMemberIdentity v-if="column.key === 'name'" table-cell v-bind="personAvatarProps(row as ProjectMember)" :display-name="(row as ProjectMember).display_name" :identity-status="(row as ProjectMember).identity_status" :class="{ 'is-detail-link': (row as ProjectMember).can_view_detail }" />
          <template v-else-if="column.key.startsWith('rating:')">
            <PerformanceRatingTag v-if="row.ratings?.[column.key]" :label="row.ratings[column.key].label" :color="row.ratings[column.key].color || undefined" :foreground="row.ratings[column.key].foreground || undefined" />
            <span v-else>--</span>
          </template>
          <PerformanceRatingTag v-else-if="column.key === 'rating' && (row as ProjectMember).rating" :label="(row as ProjectMember).rating!" :color="(row as ProjectMember).rating_tone || undefined" />
          <PerformanceEvaluateRatioPopover v-else-if="column.key === 'completion' && (row as ProjectMember).evaluate_ratio" :completion="(row as ProjectMember).completion || '0/0'" :ratio="(row as ProjectMember).evaluate_ratio" />
          <span v-else>{{ cellValue(row as ProjectMember, column.key) }}</span>
        </template>
        <template #empty="{ loading: isLoading, text }">
          <div v-if="!isLoading" class="matrix-people-empty">
            <MetricTemplateEmptyIllustration />
            <span>{{ text }}</span>
          </div>
        </template>
      </PerformanceManagementTable>
      </UiSurface>
    </div>
    <ProjectMemberColumnDrawer v-if="showTable && !legacyColumns" v-model="columnDrawerOpen" :columns="availableColumns" :selected-keys="selectedKeys" @confirm="applyColumnKeys" />
  </UiFullScreenModal>
</template>

<style scoped>
.matrix-people-dialog { --ui-fullscreen-background: var(--ui-page-background); }
.matrix-people-subtitle { color: var(--color-text-secondary); font-size: var(--font-size-md); font-weight: 400; line-height: var(--performance-header-title-line-height); white-space: nowrap; }
.matrix-people-page { width: 100%; min-width: 0; min-height: 0; display: flex; flex: 1 1 0; padding: var(--ui-surface-padding); box-sizing: border-box; }
.matrix-people-surface { width: 100%; min-height: 0; overflow: auto; }
.matrix-people-surface::before { content: ''; display: block; height: var(--ui-surface-padding); }
.matrix-people-surface--loading { display: flex; flex-direction: column; }
.matrix-people-entry-loading { flex: 1; }
.matrix-people-error { margin: 0 0 var(--spacing-3); color: var(--performance-field-error-color); font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
.matrix-people-result { margin-bottom: var(--spacing-2); color: var(--ui-table-text-color); font-size: var(--ui-table-font-size); line-height: var(--ui-table-line-height); }
.matrix-people-table :deep(.is-detail-link) { cursor: pointer; }
.matrix-people-table :deep(.is-detail-link .member-name) { color: var(--color-primary); text-decoration: none; }
.matrix-people-table :deep(.is-detail-link:hover .member-name) { color: var(--color-primary-hover); }
.matrix-people-empty { display: flex; flex-direction: column; align-items: center; gap: var(--spacing-2); padding: var(--spacing-5) 0; color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
</style>
