<template>
  <PerformanceSurfaceCard title="完成率">
    <PerformanceLoadingIndicator v-if="loading" label="正在加载总览统计" />
    <template v-else>
    <div class="toolbar">
      <PerformanceSegmentedControl :model-value="viewMode" :options="viewOptions" aria-label="完成率查看维度" @update:model-value="selectViewMode" />
      <PerformanceWorkspaceFilter :cycle-id="cycleId" :context-key="filterContextKey" :model-value="filters" :options-provider="filterOptionsProvider" :preset-provider="filterPresetProvider" :default-conditions="false" @update:model-value="emit('update:filters', $event)" />
    </div>
    <div v-if="viewMode === 'by-org'" class="department-view">
      <PerformanceLoadingIndicator v-if="departmentLoading" class="department-state" label="正在加载组织完成率" />
      <div v-else-if="departmentError" class="department-state department-state--error">{{ departmentError }}<button type="button" @click="loadDepartment">重新加载</button></div>
      <div v-else class="department-table-wrap">
        <table class="department-table">
          <thead>
            <tr>
              <th class="department-name-cell"><PerformanceSortHeader label="部门" :order="orderOf('department')" align="left" @click="sortBy('department')" /></th>
              <th v-for="column in departmentColumns" :key="column.key"><PerformanceSortHeader :label="column.title" :order="orderOf(column.key)" @click="sortBy(column.key)" /></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in departmentRows" :key="row.id || row.department">
              <td class="department-name-cell" :style="{ paddingLeft: `calc(var(--spacing-3) + ${row.depth} * var(--spacing-6))` }"><button v-if="row.children?.length" class="expand-button" type="button" :aria-label="`展开${row.department}`" :aria-expanded="expanded.has(row.id || row.department)" @click="toggleDepartment(row.id || row.department)"><svg viewBox="0 0 12 12" :class="{ expanded: expanded.has(row.id || row.department) }"><path d="M4 2 8 6 4 10Z" fill="currentColor" /></svg></button><span v-else class="expand-spacer" />{{ row.department }}</td>
              <td v-for="column in departmentColumns" :key="column.key" :class="{ 'is-progress': row.metrics[column.key]?.completion_rate < 100 }">
                <button v-if="row.metrics[column.key]" class="rate-link" type="button" :title="`查看${row.department}「${column.title}」未完成人员`" @click="emit('action', { action: 'remind', nodeKey: column.key, title: column.title, departmentPath: row.id || row.department, description: reminderMetricsForRate({ completionRate: row.metrics[column.key].completion_rate, completed: row.metrics[column.key].completed_count, total: row.metrics[column.key].total_count }) })">
                  <span>{{ formatRate(row.metrics[column.key]?.completion_rate) }}</span>
                  <small>{{ row.metrics[column.key]?.completed_count }}/{{ row.metrics[column.key]?.total_count }}</small>
                </button>
                <span v-else>{{ formatRate(undefined) }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-else class="node-grid-scroll">
      <div class="node-grid">
        <CompletionNodeCard v-for="node in displayNodes" :key="node.key" :node="node">
          <template v-if="node.key === 'view-result'" #header-extra>
            <PerformanceSegmentedControl v-model="resultView" size="sm" :options="resultOptions" aria-label="结果查看维度" />
          </template>
          <template v-if="node.canRemind" #actions>
            <PerformanceTextButton class="node-action" label="去催办" @click="emit('action', { action: 'remind', nodeKey: node.key, title: node.reminderTitle || node.title, description: reminderMetrics(node) })" />
          </template>
          <template v-else-if="node.key === 'view-result' && node.canOpenResult === true && (node.openableCount || 0) > 0" #actions>
            <PerformanceTextButton class="node-action" label="去开通" @click="emit('action', { action: 'enable-result', nodeKey: node.key, title: node.title, description: '' })" />
          </template>
        </CompletionNodeCard>
      </div>
    </div>
    </template>
  </PerformanceSurfaceCard>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import type { ProjectManagementDepartmentCompletion, ProjectManagementDepartmentRow, PerformanceMemberFilters } from '@/api/performance'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceSegmentedControl from './PerformanceSegmentedControl.vue'
import PerformanceWorkspaceFilter from './PerformanceWorkspaceFilter.vue'
import PerformanceSortHeader from './PerformanceSortHeader.vue'
import { nextPerformanceSort, sortPerformanceRows, type PerformanceSortOrder } from './performanceTableSort'
import PerformanceTextButton from './PerformanceTextButton.vue'
import CompletionNodeCard, { type CompletionNode } from './CompletionNodeCard.vue'
import ViewVideoOutlinedIcon from './ViewVideoOutlinedIcon.vue'
import OrganizationOutlinedIcon from './OrganizationOutlinedIcon.vue'

import type { PerformanceManagementReturnSnapshot } from '@/stores/performanceProjectContext'
const props = defineProps<{ nodes: CompletionNode[]; loading?: boolean; cycleId?: number; filters?: PerformanceMemberFilters; filterOptionsProvider?: PerformanceFilterOptionsProvider; filterPresetProvider?: PerformanceFilterPresetProvider; filterContextKey?: string; departmentProvider?: (cycleId: number) => Promise<ProjectManagementDepartmentCompletion>; viewMode?: string; initialState?: PerformanceManagementReturnSnapshot['completion'] }>()
const emit = defineEmits<{ 'update:filters': [filters: PerformanceMemberFilters]; action: [payload: { action: 'remind' | 'enable-result'; nodeKey: string; title: string; description?: string; departmentPath?: string }]; 'update:viewMode': [value: string] }>()
const viewMode = computed(() => props.viewMode || 'by-person')
const viewOptions = [
  { value: 'by-person', label: '全部', icon: ViewVideoOutlinedIcon },
  { value: 'by-org', label: '按部门', icon: OrganizationOutlinedIcon },
]
const resultView = ref(props.initialState?.resultView || 'opened')
const resultOptions = [{ value: 'opened', label: '已开通' }, { value: 'reconsidered', label: '已复议' }]
const displayNodes = computed(() => props.nodes.map(node => {
  if (node.key !== 'view-result') return node
  return {
    ...node,
    progress: (resultView.value === 'reconsidered' ? node.reconsideredProgress : node.openedProgress) ?? node.progress,
    completionStatus: (resultView.value === 'reconsidered' ? node.reconsideredCompletionStatus : node.openedCompletionStatus) ?? node.completionStatus,
    deadline: resultView.value === 'reconsidered' ? node.reconsideredDeadline ?? null : node.deadline,
  }
}))
const departmentLoading = ref(false)
const departmentError = ref('')
const departmentData = ref<ProjectManagementDepartmentCompletion | null>(props.initialState?.department || null)
const departmentColumns = computed(() => departmentData.value?.columns || [])
const expanded = ref(new Set<string>(props.initialState?.expanded || []))
const sortKey = ref(props.initialState?.sortKey || '')
const sortOrder = ref<PerformanceSortOrder>(props.initialState?.sortOrder || '')
defineExpose({ returnState: () => ({ department: departmentData.value, expanded: [...expanded.value], sortKey: sortKey.value, sortOrder: sortOrder.value, resultView: resultView.value }) })
const departmentRows = computed(() => {
  const flatten = (rows: ProjectManagementDepartmentRow[], depth = 0): Array<ProjectManagementDepartmentRow & { depth: number }> => sortPerformanceRows(rows, sortKey.value, sortOrder.value, (row, key) => key === 'department' ? row.department : row.metrics[key]?.completion_rate).flatMap(row => [
    { ...row, depth }, ...(expanded.value.has(row.id || row.department) ? flatten(row.children || [], depth + 1) : []),
  ])
  return flatten(departmentData.value?.rows || [])
})
function toggleDepartment(key: string) { const next = new Set(expanded.value); if (next.has(key)) next.delete(key); else next.add(key); expanded.value = next }
function sortBy(key: string) { const next = nextPerformanceSort(sortKey.value, sortOrder.value, key); sortKey.value = next.key; sortOrder.value = next.order }
function selectViewMode(value: string) {
  if (value === viewMode.value) return
  emit('update:viewMode', value)
}
function orderOf(key: string) { return sortKey.value !== key || !sortOrder.value ? null : sortOrder.value === 'asc' ? 'ascending' : 'descending' }

function formatRate(value: number | undefined) { return `${Number(value || 0).toFixed(2)}%` }
function reminderMetrics(node: CompletionNode) {
  const deadline = node.deadline ? node.deadline.replace('（已截止）', '') : '--'
  return `完成率：${node.progress}　|　完成情况：${node.completionStatus || '--'}　|　截止时间：${deadline}`
}
function reminderMetricsForRate(value: { completionRate: number; completed: number; total: number }) {
  return `完成率：${formatRate(value.completionRate)}　|　完成情况：${value.completed}/${value.total}`
}
let departmentRequest = 0
async function loadDepartment() {
  const request = ++departmentRequest
  if (!props.cycleId || !props.departmentProvider) return
  departmentLoading.value = !departmentData.value
  departmentError.value = ''
  try { const data = await props.departmentProvider(props.cycleId); if (request === departmentRequest) departmentData.value = data } catch { if (request === departmentRequest) departmentError.value = '组织完成率加载失败，请稍后重试' } finally { if (request === departmentRequest) departmentLoading.value = false }
}
watch([() => props.loading, viewMode, () => props.cycleId, () => props.departmentProvider, () => props.filterContextKey, () => JSON.stringify(props.filters)],
  ([loading, mode, ...scope], previous) => {
    if (previous.length && scope.some((value, index) => value !== previous[index + 2])) {
      ++departmentRequest
      departmentData.value = null
      expanded.value = new Set()
      departmentLoading.value = false
      departmentError.value = ''
    }
    if (!loading && mode === 'by-org') void loadDepartment()
  }, { immediate: true })
onBeforeUnmount(() => { ++departmentRequest })
</script>

<style scoped>
.toolbar { display: flex; height: var(--performance-control-height); flex: none; justify-content: space-between; }
.node-grid-scroll { flex: 1 0 auto; min-width: 0; overflow-x: auto; }
.node-grid {
  display: grid;
  width: max(100%, calc(2 * var(--performance-completion-card-min-width) + var(--spacing-4)));
  padding-top: var(--spacing-4);
  gap: var(--spacing-4);
  grid-template-columns: repeat(auto-fill, minmax(max(var(--performance-completion-card-min-width), calc((100% - 2 * var(--spacing-4)) / 3)), 1fr));
}
.node-grid .node-action { flex: none; line-height: var(--performance-button-line-height); margin: calc(var(--spacing-1) / -2) calc(-1 * var(--spacing-1)) calc(var(--spacing-1) / -2) var(--spacing-4); }
.department-view { min-width: 0; padding-top: var(--spacing-4); }
.department-table-wrap { overflow-x: auto; border-top: var(--ui-control-border-width) solid var(--ui-table-border-color); }
.department-table { width: max-content; min-width: 100%; border-collapse: separate; border-spacing: 0; color: var(--ui-table-text-color); font-size: var(--ui-table-font-size); table-layout: fixed; }
.department-table th, .department-table td { height: var(--performance-table-fill-row-height); padding: var(--spacing-3); border-bottom: var(--ui-control-border-width) solid var(--performance-completion-row-divider); box-sizing: border-box; white-space: nowrap; text-align: center; }
.department-table th { height: var(--performance-completion-header-height); color: var(--ui-table-header-color); font-weight: var(--font-weight-normal); white-space: normal; vertical-align: middle; }
.department-table th:not(.department-name-cell), .department-table td:not(.department-name-cell) { min-width: var(--performance-completion-metric-min-width); }
.department-name-cell { width: calc(var(--spacing-6) * 10); min-width: calc(var(--spacing-6) * 10); text-align: left!important; }
.department-table td:not(.department-name-cell) span, .department-table td:not(.department-name-cell) small { display: block; }
.department-table td:not(.department-name-cell) span { color: var(--ui-table-text-color); font-size: var(--ui-table-font-size); line-height: var(--ui-table-line-height); }
.department-table td.is-progress .rate-link span { color: var(--color-primary); }
.rate-link { display: block; width: 100%; padding: 0; border: 0; background: transparent; cursor: pointer; font-family: inherit; }
.rate-link:focus-visible { outline: 0; box-shadow: 0 0 0 var(--ui-radio-focus-width) var(--performance-completion-focus-ring); }
.department-table small { color: var(--ui-table-text-color); font-size: var(--font-size-xs); line-height: var(--performance-member-status-line-height); }
.department-state { display: grid; min-height: var(--performance-completion-state-min-height); place-items: center; gap: var(--spacing-2); color: var(--performance-text-secondary); }
.department-state--error { color: var(--performance-completion-error-color); }
.department-state button { border: 0; background: transparent; color: var(--color-primary); cursor: pointer; font: inherit; }
</style>

<style scoped>
.expand-button, .expand-spacer { display:inline-flex; width:var(--spacing-5); height:var(--spacing-6); margin-right:var(--spacing-2); align-items:center; justify-content:center; border:0; padding:0; background:transparent; color:var(--performance-text-secondary); vertical-align:middle; }
.expand-button { cursor:pointer; }
.expand-button svg { width:var(--spacing-3); height:var(--spacing-3); }
.expand-button svg.expanded { transform:rotate(90deg); }
.department-name-cell { position:sticky; left:0; background:var(--ui-table-fixed-cell-background); border-right:var(--ui-control-border-width) solid var(--performance-content-option-card-border); z-index:1; }
.department-table small { color:inherit; }
.department-table td.is-progress .rate-link small { color:var(--color-primary); }
.department-table th :deep(.sort-header-label) { white-space:normal; }
</style>
