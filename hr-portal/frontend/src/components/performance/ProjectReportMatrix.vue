<template>
  <div ref="root" class="report-matrix">
    <div class="matrix-toolbar"><PerformanceSegmentedControl class="report-indicators" :model-value="report.indicatorKey || report.indicators?.[0]?.key || 'rating'" :options="report.indicators?.length ? report.indicators.map(item => ({ value: item.key, label: item.label })) : [{ value: 'rating', label: report.indicatorLabel || '绩效评级' }]" aria-label="统计评估项" @update:model-value="emit('indicator-change', $event)" /></div>
    <UiTable :columns="columns" :rows="rows" :aria-label="`${report.rowLabel}统计`" :empty-text="`暂无${report.rowLabel}统计数据`" max-height="var(--performance-report-stat-body-max-height)" :sort-key="sort.prop" :sort-order="sort.order === 'ascending' ? 'asc' : sort.order === 'descending' ? 'desc' : ''">
      <template #header="{ column }">
        <PerformanceSortHeader v-if="column.sortable" :label="column.label" :order="sort.prop === column.key ? sort.order : null" @click="changeSort(column.key)">
          <PerformanceRatingTag v-if="ratingsByColumn[column.key]" :label="column.label" :color="ratingsByColumn[column.key].color" />
        </PerformanceSortHeader>
        <span v-else class="matrix-caption" :title="column.label">{{ column.label }}</span>
      </template>
      <template #cell="{ row, column }">
        <div v-if="column.key === 'name'" class="matrix-department" :style="{ paddingLeft: `calc(${row.depth} * var(--spacing-4))` }">
          <PerformanceIconButton v-if="row.children?.length" class="matrix-tree-toggle" :class="{ expanded: expandedKeys.includes(row.id) }" icon="ExpandRightFilled" :label="`${expandedKeys.includes(row.id) ? '收起' : '展开'}${row.name}`" :expanded="expandedKeys.includes(row.id)" @click="toggleExpanded(row.id)" />
          <span v-else class="matrix-tree-placeholder" aria-hidden="true" />
          <span class="matrix-department-name" :title="row.name">{{ row.name }}</span>
        </div>
        <template v-else-if="column.key === 'total'">
          <button v-if="row.total && report.source === 'api'" type="button" class="matrix-total" @click="openPeople(row)">{{ row.total }}</button>
          <div v-else class="matrix-total">{{ row.total }}</div>
        </template>
        <template v-else-if="ratingsByColumn[column.key]">
          <template v-if="row.counts[ratingsByColumn[column.key].key]">
            <component :is="report.source === 'api' ? 'button' : 'div'" :type="report.source === 'api' ? 'button' : undefined" class="matrix-value" :class="heatClass(row.heatLevels?.[ratingsByColumn[column.key].key])" @click="openPeople(row, ratingsByColumn[column.key])">
              <span>{{ reportPercent(row.counts[ratingsByColumn[column.key].key], row.total) }}%</span><span>{{ row.counts[ratingsByColumn[column.key].key] }}</span>
            </component>
          </template>
          <div v-else class="matrix-zero">--</div>
        </template>
      </template>
      <template #empty="{ text }"><div class="matrix-empty"><MetricTemplateEmptyIllustration /><span>{{ text }}</span></div></template>
    </UiTable>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import PerformanceSegmentedControl from './PerformanceSegmentedControl.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'
import PerformanceSortHeader from './PerformanceSortHeader.vue'
import { getProjectReportMatrixConfig, reportPercent, reportTotal, type ProjectReportMatrixConfig, type ProjectStatisticsReport, type ReportDepartment, type ReportRating } from './projectStatisticsReport'

const props = defineProps<{ report: ProjectStatisticsReport; config?: ProjectReportMatrixConfig; hideEmptyRows?: boolean }>()
const emit = defineEmits<{ 'indicator-change': [key: string]; people: [selection: { rowKey?: string; rowLabel: string; ratingKey?: string; ratingLabel?: string; count: number }] }>()
interface MatrixRow extends Omit<ReportDepartment, 'children'> { total: number; depth: number; children?: MatrixRow[] }
const root = ref<HTMLElement | null>(null)
const tableWidth = ref(0)
const columnWidths = ref({ label: 0, rating: 0, total: 0 })
const ratingWidth = computed(() => Math.max(columnWidths.value.rating, (tableWidth.value - columnWidths.value.label - columnWidths.value.total) / Math.max(1, props.report.ratings.length)))
const ratingsByColumn = computed<Record<string, ReportRating>>(() => Object.fromEntries(props.report.ratings.map(rating => [`rating:${rating.key}`, rating])))
const columns = computed<UiTableColumn[]>(() => [
  { key: 'name', label: props.report.rowLabel, width: columnWidths.value.label, fixed: 'left' },
  ...Object.entries(ratingsByColumn.value).map(([key, rating]): UiTableColumn => ({ key, label: rating.label, width: ratingWidth.value, align: 'right', sortable: true })),
  { key: 'total', label: '总人数', width: columnWidths.value.total, fixed: 'right', align: 'right', sortable: true },
])

const expandedKeys = ref<string[]>([])
const matrixConfig = computed(() => props.config ?? getProjectReportMatrixConfig(props.report.dimension))
const defaultOrder = props.report.dimension === 'level' || props.report.dimension === 'tenure' ? null : 'descending'
const sort = ref<{ prop: string; order: 'ascending' | 'descending' | null }>({ prop: 'total', order: defaultOrder })
function toggleExpanded(id: string) {
  expandedKeys.value = expandedKeys.value.includes(id) ? expandedKeys.value.filter(key => key !== id) : [...expandedKeys.value, id]
}
function sorted(departments: ReportDepartment[], depth = 0): MatrixRow[] {
  const rows = departments.flatMap(department => {
    const total = reportTotal(department.counts)
    if (props.hideEmptyRows && total === 0) return []
    return [{ ...department, depth, total, children: matrixConfig.value.allowTree && department.children ? sorted(department.children, depth + 1) : undefined }]
  })
  const { prop, order } = sort.value
  if (!order) return rows
  const rating = ratingsByColumn.value[prop]
  const value = (row: MatrixRow) => rating ? (row.counts[rating.key] ?? 0) / (row.total || 1) : row.total
  return rows.sort((a, b) => (value(a) - value(b)) * (order === 'ascending' ? 1 : -1))
}
const rows = computed<MatrixRow[]>(() => {
  const expanded = new Set(expandedKeys.value)
  const flatten = (items: MatrixRow[]): MatrixRow[] => items.flatMap(row => expanded.has(row.id) && row.children ? [row, ...flatten(row.children)] : [row])
  const matrixRows = flatten(sorted(props.report.departments))
  if (!matrixConfig.value.showSummary || !matrixRows.length) return matrixRows
  return [{ id: 'report-summary', name: '汇总', depth: 0, counts: props.report.distribution, heatLevels: props.report.heatLevels, total: reportTotal(props.report.distribution) }, ...matrixRows]
})
const heatClass = (level?: number) => level === 1 || level === 2 || level === 3 ? `matrix-heat-${level}` : ''
function openPeople(row: MatrixRow, rating?: ReportRating) {
  const count = rating ? row.counts[rating.key] : row.total
  if (props.report.source !== 'api' || !count) return
  emit('people', { rowKey: row.id === 'report-summary' ? undefined : row.id, rowLabel: row.name, ...(rating ? { ratingKey: rating.key, ratingLabel: rating.label } : {}), count })
}
function changeSort(prop: string) {
  const current = sort.value.prop === prop ? sort.value.order : null
  sort.value = { prop, order: current === null ? 'ascending' : current === 'ascending' ? 'descending' : null }
}

let resizeObserver: ResizeObserver | undefined
onMounted(() => {
  if (!root.value) return
  const css = getComputedStyle(root.value)
  const width = (part: string) => parseFloat(css.getPropertyValue(`--performance-report-stat-${part}-width`)) || 0
  columnWidths.value = { label: width('label'), rating: width('rating-min'), total: width('total') }
  tableWidth.value = root.value.getBoundingClientRect().width
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(entries => { tableWidth.value = entries[0]?.contentRect.width ?? tableWidth.value })
    resizeObserver.observe(root.value)
  }
})
onBeforeUnmount(() => resizeObserver?.disconnect())
</script>

<style scoped>
.report-matrix { min-width: 0; }
.matrix-toolbar { display: flex; height: calc(var(--spacing-6) * 2); }
.report-indicators { align-self: flex-start; }
.report-indicators :deep(.segment) { height: var(--spacing-7); padding: 0 var(--spacing-4); }
.report-indicators :deep(.segment.first.last) { border-radius: var(--performance-control-radius); }
.report-matrix :deep(.ui-table__header) { border-radius: var(--radius-md) var(--radius-md) 0 0; }
.report-matrix :deep(.ui-table__grid) { border-top-color: var(--performance-report-matrix-row-border); }
.report-matrix :deep(.ui-table__cell) { padding: 0; height: var(--performance-report-matrix-row-height); border-bottom-color: var(--performance-report-matrix-row-border); }
.report-matrix :deep(.ui-table__cell--head) { height: var(--performance-report-matrix-header-height); padding: 0 var(--spacing-3); background: var(--performance-report-matrix-surface); font-weight: var(--font-weight-medium); }
.report-matrix :deep(.ui-table__cell--head.is-align-right:not(.is-fixed-right)) { padding-inline-start: var(--spacing-1); }
.report-matrix :deep(.ui-table__cell.is-fixed-left) { border-right: var(--ui-control-border-width) solid var(--performance-report-stat-divider); }
.report-matrix :deep(.ui-table__body) { scrollbar-width: auto; }
.report-matrix :deep(.ui-table__body::-webkit-scrollbar) { height: var(--performance-report-stat-scrollbar-size); width: var(--performance-table-scrollbar-size); }
.report-matrix :deep(.ui-table__body::-webkit-scrollbar-thumb) { background: var(--performance-table-scrollbar-thumb); border-radius: var(--radius-pill); }
.matrix-caption, .matrix-department-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.matrix-caption { display: block; }
.matrix-value, .matrix-zero, .matrix-total { box-sizing: border-box; height: calc(var(--performance-report-matrix-row-height) - var(--ui-control-border-width)); text-align: right; font: inherit; font-variant-numeric: tabular-nums; }
button.matrix-value, button.matrix-total { width: 100%; border: 0; cursor: pointer; }
button.matrix-value:focus-visible, button.matrix-total:focus-visible { outline: var(--ui-control-border-width) solid var(--color-primary); outline-offset: calc(-1 * var(--ui-control-border-width)); }
.matrix-value { display: flex; flex-direction: column; align-items: flex-end; justify-content: center; padding: var(--performance-report-matrix-cell-padding-block) var(--spacing-3); color: inherit; }
:where(button).matrix-value, button.matrix-total { background: transparent; }
.matrix-heat-1 { background: var(--performance-report-matrix-heat-low); color: var(--performance-report-matrix-value-text); }
.matrix-heat-2 { background: var(--performance-report-matrix-heat-medium); color: var(--performance-report-matrix-value-text); }
.matrix-heat-3 { background: var(--performance-report-matrix-heat-high); color: var(--color-bg-card); }
.matrix-heat-1:hover, .matrix-heat-2:hover, .matrix-heat-3:hover { background: var(--performance-report-matrix-heat-medium); }
.matrix-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: var(--performance-report-stat-empty-height); gap: var(--spacing-3); color: var(--performance-report-matrix-placeholder); }
.matrix-zero, .matrix-total { padding-inline: var(--spacing-3); line-height: calc(var(--performance-report-matrix-row-height) - var(--ui-control-border-width)); }
.matrix-zero { color: var(--performance-report-matrix-placeholder); }
.matrix-total { color: inherit; }
.matrix-department { display: flex; align-items: center; height: calc(var(--performance-report-matrix-row-height) - var(--ui-control-border-width)); }
.matrix-tree-toggle { flex: 0 0 var(--spacing-4); width: var(--spacing-4); height: var(--spacing-4); margin: 0 var(--spacing-1) 0 var(--spacing-25); padding: 0; }
.matrix-tree-toggle.matrix-tree-toggle:hover { background: transparent; }
.matrix-tree-toggle :deep(svg) { width: var(--spacing-25); height: var(--spacing-25); }
.matrix-tree-toggle.expanded :deep(svg) { transform: rotate(90deg); }
.matrix-tree-placeholder { flex: 0 0 calc(var(--spacing-4) + var(--spacing-25)); }
</style>
