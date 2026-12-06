<template>
  <div class="performance-comparison-matrix">
    <div class="comparison-table-shell">
      <div class="comparison-axis comparison-axis-y">
        <div class="comparison-corner" aria-hidden="true" />
        <div class="y-axis-body" :style="bodyStyle">
          <slot name="row-selector"><PerformanceComparisonDimensionSelector :model-value="selectedRow" axis="y" :label-prefix="rowLabelPrefix" :options="rowDimensionOptions" @update:model-value="changeDimension('y', $event)" /></slot>
          <div class="row-labels"><div v-for="row in rows" :key="row.value" class="row-label"><PerformanceRatingTag :label="row.label" :color="row.color" /></div><div v-if="!rows.length" class="row-label comparison-axis-missing">{{ rowMissingLabel }}</div></div>
        </div>
      </div>
      <div class="comparison-axis comparison-axis-x" :class="{ 'comparison-axis--empty': !columns.length }" :style="gridStyle">
        <div class="comparison-column-selector"><slot name="column-selector"><PerformanceComparisonDimensionSelector :model-value="selectedColumn" axis="x" :label-prefix="columnLabelPrefix" :options="columnDimensionOptions" @update:model-value="changeDimension('x', $event)" /></slot></div>
        <div class="column-labels"><div v-for="column in columns" :key="column.value" class="column-label"><PerformanceRatingTag :label="column.label" :color="column.color" /></div><div v-if="!columns.length" class="column-label comparison-axis-missing">{{ columnMissingLabel }}</div></div>
        <div class="matrix-body" :style="bodyStyle">
          <div v-if="hasAxes" class="matrix-grid">
            <template v-for="(row, rowIndex) in rows" :key="row.value">
              <div v-for="(column, columnIndex) in columns" :key="column.value" class="performance-comparison-cell" :class="[heatClass(rowIndex, columnIndex), { clickable: clickable && cellAt(rowIndex, columnIndex).count > 0 }]" :aria-label="cellLabel(rowIndex, columnIndex)" :role="clickable && cellAt(rowIndex, columnIndex).count > 0 ? 'button' : undefined" :tabindex="clickable && cellAt(rowIndex, columnIndex).count > 0 ? 0 : undefined" @click="selectCell(rowIndex, columnIndex)" @keydown.enter.prevent="selectCell(rowIndex, columnIndex)" @keydown.space.prevent="selectCell(rowIndex, columnIndex)">
                <template v-if="cellAt(rowIndex, columnIndex).count > 0"><span>{{ percent(cellAt(rowIndex, columnIndex).count) }}%</span><span>{{ cellAt(rowIndex, columnIndex).count }}</span></template>
                <span v-else class="performance-comparison-cell__zero">--</span>
              </div>
            </template>
          </div>
          <div v-if="empty" class="comparison-empty" role="status"><MetricTemplateEmptyIllustration /><span>暂无统计数据</span></div>
          <template v-else><div v-for="(area, index) in focusAreas" :key="`${area.side}-${index}`" class="focus-area" :class="`focus-area-${area.side}`" :style="focusStyle(area)" aria-hidden="true" /></template>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import PerformanceComparisonDimensionSelector from './PerformanceComparisonDimensionSelector.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'
import { reportPercent } from './projectStatisticsReport'
import type { PerformanceComparisonCellData, PerformanceComparisonFocusArea, PerformanceComparisonOption } from './performanceComparison'
const props = withDefaults(defineProps<{
  rows: PerformanceComparisonOption[]; columns: PerformanceComparisonOption[]; cells: PerformanceComparisonCellData[][]; denominator: number
  rowDimensionOptions: PerformanceComparisonOption[]; columnDimensionOptions: PerformanceComparisonOption[]
  rowDimension?: string; columnDimension?: string; rowLabelPrefix?: string; columnLabelPrefix?: string; focusAreas?: PerformanceComparisonFocusArea[]
  rowMissingLabel?: string; columnMissingLabel?: string; clickable?: boolean
}>(), { focusAreas: () => [], rowLabelPrefix: '终评：', columnLabelPrefix: '自评：', rowMissingLabel: '未配置终评评级', columnMissingLabel: '未配置自评评级' })
const emit = defineEmits<{
  'update:rowDimension': [key: string]; 'update:columnDimension': [key: string]; 'dimension-change': [axis: 'x' | 'y', key: string]
  cell: [cell: { rowKey: string; columnKey: string; count: number }]
}>()
function selectCell(row: number, column: number) {
  if (props.clickable === false || cellAt(row, column).count <= 0) return
  emit('cell', { rowKey: props.rows[row].value, columnKey: props.columns[column].value, count: cellAt(row, column).count })
}
const selectedRow = computed(() => props.rowDimension ?? props.rowDimensionOptions[0]?.value ?? '')
const selectedColumn = computed(() => props.columnDimension ?? props.columnDimensionOptions[0]?.value ?? '')
function changeDimension(axis: 'x' | 'y', key: string) {
  if (axis === 'x') emit('update:columnDimension', key)
  else emit('update:rowDimension', key)
  emit('dimension-change', axis, key)
}
const gridStyle = computed(() => ({ '--comparison-column-count': Math.max(1, props.columns.length) }))
const bodyStyle = computed(() => ({ height: `calc(${Math.max(empty.value ? 3 : 1, props.rows.length)} * var(--performance-report-matrix-row-height))` }))
const hasAxes = computed(() => props.rows.length > 0 && props.columns.length > 0)
const empty = computed(() => !hasAxes.value || !props.rows.some((_, row) => props.columns.some((_, column) => cellAt(row, column).count > 0)))
const cellAt = (row: number, column: number): PerformanceComparisonCellData => props.cells[row]?.[column] ?? { count: 0 }
const heatClass = (row: number, column: number) => { const cell = cellAt(row, column); return cell.count > 0 && cell.heatLevel ? `heat-${cell.heatLevel}` : '' }
const percent = (count: number) => reportPercent(count, props.denominator)
const cellLabel = (row: number, column: number) => `${props.rows[row]?.label || ''}，${props.columns[column]?.label || ''}，${cellAt(row, column).count ? `${percent(cellAt(row, column).count)}%，${cellAt(row, column).count}人` : '无数据'}`
const focusStyle = (area: PerformanceComparisonFocusArea) => ({
  top: `calc(${Math.max(0, area.rowStart - 1)} * var(--performance-report-matrix-row-height))`,
  height: `calc(${Math.max(0, Math.min(area.rowSpan, props.rows.length - area.rowStart + 1))} * var(--performance-report-matrix-row-height) - var(--ui-control-border-width))`,
  width: `${Math.min(area.columnSpan, props.columns.length) / Math.max(1, props.columns.length) * 100}%`,
})
</script>

<style scoped>
.performance-comparison-matrix { position: relative; min-width: 0; }
.comparison-table-shell { display: flex; width: 100%; min-width: 0; overflow-x: auto; isolation: isolate; border-top: var(--ui-control-border-width) solid var(--performance-report-matrix-divider); background: var(--performance-report-matrix-surface); }
.comparison-table-shell::-webkit-scrollbar { height: var(--performance-table-scrollbar-size); }
.comparison-table-shell::-webkit-scrollbar-thumb { background: var(--performance-table-scrollbar-thumb); border-radius: var(--radius-pill); }
.comparison-axis-y { position: sticky; left: 0; z-index: var(--performance-report-comparison-axis-z-index); box-sizing: border-box; flex: 0 0 var(--performance-report-comparison-axis-width); border-right: var(--ui-control-border-width) solid var(--performance-report-matrix-divider); background: var(--performance-report-matrix-surface); }
.comparison-corner { height: calc(var(--performance-report-comparison-axis-header-height) + var(--performance-report-matrix-header-height)); border-bottom: var(--ui-control-border-width) solid var(--performance-report-matrix-divider); box-sizing: border-box; }
.y-axis-body { position: relative; display: flex; }
.row-labels { position: absolute; inset: 0 0 0 var(--performance-report-comparison-axis-control-width); border-left: var(--ui-control-border-width) solid var(--performance-report-matrix-divider); }
.row-label { display: flex; align-items: center; height: var(--performance-report-matrix-row-height); padding-left: var(--spacing-3); border-bottom: var(--ui-control-border-width) solid var(--performance-report-matrix-row-border); box-sizing: border-box; }
.comparison-axis-x { position: relative; flex: 1 0 0; min-width: calc(var(--comparison-column-count) * var(--performance-report-comparison-column-width)); }
.comparison-axis--empty { min-width: var(--performance-report-comparison-empty-column-width); }
.comparison-column-selector { height: var(--performance-report-comparison-axis-header-height); }
.column-labels, .matrix-grid { display: grid; grid-template-columns: repeat(var(--comparison-column-count), minmax(0, 1fr)); }
.column-labels { height: var(--performance-report-matrix-header-height); border-bottom: var(--ui-control-border-width) solid var(--performance-report-matrix-divider); box-sizing: border-box; }
.column-label { display: flex; align-items: center; justify-content: flex-end; padding-inline: var(--spacing-3); min-width: 0; box-sizing: border-box; }
.comparison-axis-missing { color: var(--performance-report-matrix-placeholder); font-size: var(--font-size-xs); overflow-wrap: anywhere; }
.row-label.comparison-axis-missing { height: auto; min-height: var(--performance-report-matrix-row-height); padding: var(--spacing-2); }
.matrix-body { position: relative; overflow: hidden; }
.matrix-grid { grid-auto-rows: var(--performance-report-matrix-row-height); }
.performance-comparison-cell.clickable { cursor: pointer; }
.performance-comparison-cell.clickable:focus-visible { outline: var(--ui-control-border-width) solid var(--color-primary); outline-offset: calc(-1 * var(--ui-control-border-width)); }
.performance-comparison-cell { display: flex; flex-direction: column; align-items: flex-end; justify-content: center; padding: var(--performance-report-matrix-cell-padding-block) var(--spacing-3); border-bottom: var(--ui-control-border-width) solid var(--performance-report-matrix-row-border); box-sizing: border-box; color: var(--performance-report-matrix-value-text); font-variant-numeric: tabular-nums; line-height: var(--ui-table-line-height); }
.heat-1 { background: var(--performance-report-matrix-heat-low); }
.heat-2 { background: var(--performance-report-matrix-heat-medium); }
.heat-3 { background: var(--performance-report-matrix-heat-high); color: var(--color-bg-card); }
.heat-1:hover, .heat-2:hover, .heat-3:hover { background: var(--performance-report-matrix-heat-medium); }
.performance-comparison-cell__zero { color: var(--performance-report-matrix-placeholder); }
.comparison-empty { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; color: var(--performance-report-matrix-placeholder); pointer-events: none; }
.comparison-empty :deep(svg) { max-width: 80%; height: var(--performance-report-comparison-empty-image-height); }
.focus-area { position: absolute; pointer-events: none; border: var(--ui-control-border-width) solid var(--performance-report-comparison-focus-border); border-radius: var(--radius-sm); box-sizing: border-box; background: var(--performance-report-comparison-focus-fill); }
.focus-area-left { left: 0; }.focus-area-right { right: 0; }
</style>
