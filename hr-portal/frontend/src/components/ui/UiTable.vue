<template>
  <div
    ref="rootRef"
    class="ui-table"
    :class="{ 'is-sticky-header': stickyHeaderTop !== undefined, 'is-inner-scroll': maxHeight !== undefined, 'is-overflowing-inline': inlineOverflow }"
    :style="stickyHeaderTop !== undefined ? { '--ui-table-sticky-top': stickyTopValue } : undefined"
    :aria-label="ariaLabel"
  >
    <div
      v-for="section in sections"
      :key="section"
      class="ui-table__viewport"
      :class="{ 'ui-table__header': section === 'header', 'ui-table__body': section === 'body', 'ui-table-scrollbar': section !== 'header' }"
      :style="section === 'body' ? bodyStyle : section === 'header' && viewportWidth ? { width: `${viewportWidth}px` } : undefined"
      @scroll="section === 'body' && syncHeaderScroll($event)"
    >
      <table class="ui-table__grid" :style="{ minWidth: tableMinWidth, width: splitTable ? `${gridWidth}px` : undefined }">
        <colgroup>
          <col v-if="selectable" :style="{ width: 'var(--ui-table-selection-width)' }">
          <col v-for="column in columns" :key="column.key" :style="column.fill ? undefined : { width: `${declaredWidth(column)}px` }">
        </colgroup>
      <thead v-if="section !== 'body'">
        <tr>
          <th
            v-if="selectable"
            class="ui-table__cell ui-table__cell--head ui-table__cell--selection is-fixed-left"
            style="left: 0"
            scope="col"
          >
            <UiCheckbox
              class="ui-table__selection"
              compact
              :model-value="scopeSelection?.all ?? allSelected"
              :indeterminate="scopeSelection?.some ?? someSelected"
              :disabled="selectionDisabled"
              aria-label="全选"
              @click.stop
              @update:model-value="toggleAll"
            />
          </th>
          <th
            v-for="(column, index) in columns"
            :key="column.key"
            class="ui-table__cell ui-table__cell--head"
            :class="cellClasses(column)"
            :style="fixedStyle(index)"
            scope="col"
            :aria-sort="column.sortable && sortKey === column.key && sortOrder ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined"
          >
            <slot name="header" :column="column">
              <button
                v-if="column.sortable"
                type="button"
                class="ui-table__sort-header"
                :class="{ 'is-align-right': column.align === 'right' }"
                :aria-label="`${column.label}，点击切换排序`"
                @click.stop="onSort(column.key)"
              >
                <span class="ui-table__sort-label">{{ column.label }}</span>
                <span class="ui-table__sort-icons" aria-hidden="true">
                  <svg viewBox="0 0 24 24" :class="{ 'is-active': sortOrder === 'asc' && sortKey === column.key }"><path d="M11.228 5.376a1 1 0 0 1 1.559 0l8.305 10.334a1 1 0 0 1-.78 1.626H3.703a1 1 0 0 1-.78-1.626l8.306-10.334Z" fill="currentColor" /></svg>
                  <svg viewBox="0 0 24 24" :class="{ 'is-active': sortOrder === 'desc' && sortKey === column.key }"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor" /></svg>
                </span>
              </button>
              <template v-else>{{ column.label }}</template>
            </slot>
          </th>
        </tr>
      </thead>
      <tbody v-if="section !== 'header'">
        <tr v-if="loading || !rows.length" class="ui-table__row ui-table__row--state" :class="{ 'ui-table__row--loading': loading }">
          <td class="ui-table__cell ui-table__state" :colspan="columns.length + (selectable ? 1 : 0)">
            <div class="ui-table__state-content" :style="viewportWidth ? { width: `${viewportWidth}px` } : undefined">
              <slot name="empty" :loading="loading" :text="loading ? loadingText : emptyText">
                <span :role="loading ? 'status' : undefined">{{ loading ? loadingText : emptyText }}</span>
              </slot>
            </div>
          </td>
        </tr>
        <template v-else>
          <template v-for="(row, rowIndex) in rows" :key="rowKeyOf(row, rowIndex)">
          <slot name="before-row" :row="row" :row-index="rowIndex" :columns="columns" />
          <slot name="row" :row="row" :row-index="rowIndex" :columns="columns">
          <tr
            v-if="!rowVisible || rowVisible(row)"
            :key="rowKeyOf(row, rowIndex)"
            class="ui-table__row"
            :class="{ 'is-clickable': clickableRows, 'is-selected': selectable && isRowSelected(row), 'is-highlighted': highlightRowKey !== undefined && rowKeyOf(row, rowIndex) === String(highlightRowKey) }"
            @click="emit('row-click', row)"
          >
            <td
              v-if="selectable"
              class="ui-table__cell ui-table__cell--selection is-fixed-left"
              style="left: 0"
              @click.stop
            >
              <UiCheckbox
                class="ui-table__selection"
                compact
                :model-value="isRowSelected(row)"
                :disabled="Boolean(isRowSelectable && !isRowSelectable(row))"
                :aria-label="`选择${(row as any)[selectionLabelKey] ?? rowKeyOf(row, rowIndex)}`"
                @update:model-value="toggleRow(row, $event)"
              />
            </td>
            <td
              v-for="(column, index) in columns"
              :key="column.key"
              class="ui-table__cell"
              :class="[cellClasses(column), { 'ui-table__cell--fit': column.fitContent }]"
              :style="fixedStyle(index)"
            >
              <div class="ui-table__cell-content" :data-fit-column="column.fitContent ? column.key : undefined">
                <slot name="cell" :row="row" :column="column" :value="(row as any)[column.key]">
                  {{ displayValue((row as any)[column.key]) }}
                </slot>
              </div>
            </td>
          </tr>
          </slot>
          </template>
        </template>
      </tbody>
    </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import UiCheckbox from './UiCheckbox.vue'

/**
 * UiTable —— 全局唯一的表格渲染内核。
 *
 * 规格基准：REA 实测（飞书人事 smb 线 + 飞书绩效 ud__table 线）。
 * - 表头 #f2f3f5（token 可覆盖，绩效线白底）、行高 51、分隔线 rgba(31,35,41,.15)
 * - 固定列 sticky、无投影（REA 全线无投影）；偏移按表头实测宽度累加
 * - 表头吸顶通过独立表头容器完成，横向滚动与表体同步
 * - maxHeight 显式启用表体内滚；多选与排序保持原有事件契约
 *
 * 分页 / 工具栏 / 搜索属能力壳（UiPagination 或业务层），不在内核内。
 */
export interface UiTableColumn {
  key: string
  label: string
  width?: number
  minWidth?: number
  fill?: boolean
  fitContent?: boolean
  align?: 'left' | 'right'
  fixed?: 'left' | 'right'
  sortable?: boolean
}

const props = withDefaults(defineProps<{
  columns: UiTableColumn[]
  rows: unknown[]
  rowKey?: string | ((row: any, index: number) => string | number)
  loading?: boolean
  loadingText?: string
  emptyText?: string
  ariaLabel?: string
  rowVisible?: (row: any) => boolean
  clickableRows?: boolean
  /** 空值占位符 */
  placeholder?: string
  /** 表格最小宽度；低于该宽度由表体横向滚动 */
  minWidth?: number
  /** 不传则表头不吸顶；支持数字像素或 CSS token */
  stickyHeaderTop?: number | string
  maxHeight?: number | string
  /** 多选列（REA 绩效成员列表形态） */
  selectable?: boolean
  selectionKey?: string
  isRowSelectable?: (row: any) => boolean
  /** 受控选中键集合；不传则组件内部托管 */
  selectedKeys?: string[]
  scopeSelection?: { all: boolean; some: boolean }
  selectionDisabled?: boolean
  /** 高亮行键（受控，如授权记录页跳转定位刚提交记录） */
  highlightRowKey?: string | number
  /** 多选行 checkbox 的 aria-label 取值字段 */
  selectionLabelKey?: string
  /** 列排序（受控）：sortKey + sortOrder('asc'|'desc'|'') */
  sortKey?: string
  sortOrder?: 'asc' | 'desc' | ''
}>(), {
  rowKey: 'id',
  loading: false,
  loadingText: '加载中',
  emptyText: '暂无数据',
  ariaLabel: '数据表格',
  clickableRows: false,
  placeholder: '--',
  minWidth: 0,
  stickyHeaderTop: undefined,
  maxHeight: undefined,
  selectable: false,
  selectionKey: 'id',
  isRowSelectable: undefined,
  selectedKeys: undefined,
  highlightRowKey: undefined,
  selectionLabelKey: 'display_name',
  sortKey: '',
  sortOrder: '',
})

const emit = defineEmits<{
  'row-click': [row: any]
  'update:selectedKeys': [keys: string[]]
  'selection-change': [rows: any[]]
  'sort-change': [payload: { key: string; order: 'asc' | 'desc' | '' }]
  'select-all': [checked: boolean]
}>()

defineSlots<{
  'before-row'?: (props: { row: any; rowIndex: number; columns: UiTableColumn[] }) => any
  row?: (props: { row: any; rowIndex: number; columns: UiTableColumn[] }) => any
  header?: (props: { column: UiTableColumn }) => any
  /** 单元格插槽；未提供时显示 row[column.key]，空值显示 placeholder */
  cell?: (props: { row: any; column: UiTableColumn; value: any }) => any
  /** 空/加载态插槽 */
  empty?: (props: { loading: boolean; text: string }) => any
}>()

const rootRef = ref<HTMLElement>()
const measuredWidths = ref<number[]>([])
const fitWidths = ref(new Map<string, number>())
const hasFitColumns = computed(() => props.columns.some(column => column.fitContent))
const viewportWidth = ref(0)
const inlineOverflow = ref(false)
const splitTable = computed(() => props.stickyHeaderTop !== undefined || props.maxHeight !== undefined)
const sections = computed(() => splitTable.value ? ['header', 'body'] : ['all'])
const stickyTopValue = computed(() => typeof props.stickyHeaderTop === 'number' ? `${props.stickyHeaderTop}px` : props.stickyHeaderTop)
const bodyStyle = computed(() => props.maxHeight === undefined ? undefined : {
  maxHeight: typeof props.maxHeight === 'number' ? `${props.maxHeight}px` : props.maxHeight,
})
const gridWidth = computed(() => Math.max(viewportWidth.value, parseFloat(tableMinWidth.value)))
const fitColumnsCoverViewport = computed(() => hasFitColumns.value && viewportWidth.value > 0 &&
  props.columns.reduce((total, column) => total + (column.fixed ? declaredWidth(column) : 0), props.selectable ? 40 : 0) >= viewportWidth.value)
let observer: ResizeObserver | undefined

function syncHeaderScroll(event: Event) {
  const body = event.currentTarget as HTMLElement
  const header = rootRef.value?.querySelector<HTMLElement>(':scope > .ui-table__header')
  if (header && header.scrollLeft !== body.scrollLeft) header.scrollLeft = body.scrollLeft
}

function declaredWidth(column: UiTableColumn) {
  const width = column.width ?? column.minWidth ?? 160
  return column.fitContent ? Math.max(width, fitWidths.value.get(column.key) ?? 0) : width
}

function measureFitWidths() {
  const widths = new Map<string, number>()
  rootRef.value?.querySelectorAll<HTMLElement>('[data-fit-column]').forEach(content => {
    if (content.closest('.ui-table') !== rootRef.value) return
    const key = content.dataset.fitColumn!
    const style = getComputedStyle(content.parentElement!)
    const width = Math.ceil(content.getBoundingClientRect().width
      + (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0)
      + (parseFloat(style.borderLeftWidth) || 0) + (parseFloat(style.borderRightWidth) || 0))
    widths.set(key, Math.max(width, widths.get(key) ?? 0))
  })
  if (widths.size !== fitWidths.value.size || [...widths].some(([key, width]) => fitWidths.value.get(key) !== width)) {
    fitWidths.value = widths
  }
}

function offsetWidth(index: number, column: UiTableColumn) {
  const measured = measuredWidths.value[index + (props.selectable ? 1 : 0)]
  return measured && measured > 0 ? measured : declaredWidth(column)
}

const tableMinWidth = computed(() => {
  const selection = props.selectable ? 40 : 0
  return `${Math.max(props.minWidth, selection + props.columns.reduce((sum, column) => sum + declaredWidth(column), 0))}px`
})

function measure() {
  const viewport = rootRef.value?.querySelector<HTMLElement>('.ui-table__body')
    ?? rootRef.value?.querySelector<HTMLElement>('.ui-table__viewport')
  viewportWidth.value = viewport?.clientWidth ?? 0
  inlineOverflow.value = Boolean(viewport && viewport.clientWidth > 0 && viewport.scrollWidth > viewport.clientWidth)
  measuredWidths.value = Array.from(
    rootRef.value?.querySelectorAll('thead th') ?? [],
    cell => cell.getBoundingClientRect().width,
  )
  if (!props.loading && (hasFitColumns.value || fitWidths.value.size)) measureFitWidths()
}

function observeColumns() {
  observer?.disconnect()
  measure()
  const selector = hasFitColumns.value ? 'thead th, .ui-table__viewport, [data-fit-column]' : 'thead th, .ui-table__viewport'
  rootRef.value?.querySelectorAll(selector).forEach(cell => observer?.observe(cell))
  if (rootRef.value) observer?.observe(rootRef.value)
}

onMounted(() => {
  window.addEventListener('resize', measure)
  if (typeof ResizeObserver !== 'undefined') observer = new ResizeObserver(measure)
  observeColumns()
})
watch(() => [props.columns, props.selectable, props.stickyHeaderTop, props.maxHeight], observeColumns, { deep: true, flush: 'post' })
watch(() => [props.rows, props.loading, props.rowVisible], () => {
  if (hasFitColumns.value) observeColumns()
}, { flush: 'post' })
onBeforeUnmount(() => {
  window.removeEventListener('resize', measure)
  observer?.disconnect()
})

function rowKeyOf(row: any, index: number) {
  if (typeof props.rowKey === 'function') return props.rowKey(row, index)
  const key = row?.[props.rowKey]
  return key === undefined || key === null || key === '' ? `row-${index}` : String(key)
}

function displayValue(value: unknown) {
  if (value === undefined || value === null || value === '') return props.placeholder
  return value
}

function fixedSide(column: UiTableColumn) {
  return column.fitContent && fitColumnsCoverViewport.value ? undefined : column.fixed
}

function cellClasses(column: UiTableColumn) {
  const side = fixedSide(column)
  return {
    'is-align-right': column.align === 'right',
    'is-fixed-left': side === 'left',
    'is-fixed-right': side === 'right',
  }
}

/** 固定列偏移；多选列固定在最左（left:0），业务列偏移从多选列宽起算 */
function fixedStyle(index: number) {
  const side = fixedSide(props.columns[index])
  if (!side) return undefined
  let offset = props.selectable && side === 'left' ? (measuredWidths.value[0] || 40) : 0
  for (let position = 0; position < props.columns.length; position += 1) {
    const other = props.columns[position]
    if (fixedSide(other) !== side) continue
    if (side === 'left' ? position >= index : position <= index) continue
    offset += offsetWidth(position, other)
  }
  return { [side]: `${offset}px` }
}

/* ---- 多选（受控优先，未传 selectedKeys 时内部托管） ---- */
const selectionKeyOf = (row: any) => String(row?.[props.selectionKey] ?? '')
const internalKeys = ref<string[]>([])
const selectedKeyList = computed(() => props.selectedKeys ?? internalKeys.value)
const selectedKeySet = computed(() => new Set(selectedKeyList.value))
const selectableRows = computed(() => props.rows.filter(row => !props.isRowSelectable || props.isRowSelectable(row)))
const allSelected = computed(() => selectableRows.value.length > 0 && selectableRows.value.every(row => selectedKeySet.value.has(selectionKeyOf(row))))
const someSelected = computed(() => selectedKeyList.value.length > 0 && !allSelected.value)

function isRowSelected(row: any) {
  return selectedKeySet.value.has(selectionKeyOf(row))
}

function commitSelection(nextKeys: string[]) {
  internalKeys.value = nextKeys
  emit('update:selectedKeys', nextKeys)
  emit('selection-change', props.rows.filter(row => nextKeys.includes(selectionKeyOf(row))))
}

function toggleRow(row: any, checked: boolean) {
  if (props.isRowSelectable && !props.isRowSelectable(row)) return
  const key = selectionKeyOf(row)
  const next = selectedKeyList.value.filter(item => item !== key)
  if (checked) next.push(key)
  commitSelection(next)
}

function toggleAll(checked: boolean) {
  if (props.selectionDisabled) return
  if (props.scopeSelection) { emit('select-all', checked); return }
  const next = new Set(selectedKeyList.value)
  if (checked) selectableRows.value.forEach(row => next.add(selectionKeyOf(row)))
  else selectableRows.value.forEach(row => next.delete(selectionKeyOf(row)))
  commitSelection([...next])
}

/* ---- 列排序：新列先降序（对齐 REA/antd 习惯），同列 desc→asc→取消 ---- */
function onSort(key: string) {
  let order: 'asc' | 'desc' | ''
  if (props.sortKey !== key) order = 'desc'
  else if (props.sortOrder === 'desc') order = 'asc'
  else order = ''
  emit('sort-change', { key, order })
}
</script>

<style scoped>
.ui-table {
  min-width: 0;
}
.ui-table__viewport {
  min-width: 0;
}
.ui-table.is-sticky-header > .ui-table__header {
  position: sticky;
  top: var(--ui-table-sticky-top, 0);
  z-index: var(--ui-table-header-z-index, 20);
  background: var(--ui-table-header-background);
}
.ui-table__body > .ui-table__grid { border-top: 0; }
.ui-table:not(.is-sticky-header):not(.is-inner-scroll) > .ui-table__viewport {
  overflow-x: auto;
  overflow-y: hidden;
}
.ui-table__header {
  position: relative;
  z-index: 1;
  overflow: hidden;
}
.ui-table__body {
  overflow: auto;
}
.ui-table__grid {
  width: 100%;
  table-layout: fixed;
  border-collapse: separate;
  border-spacing: 0;
  /* 表格容器顶部边框线（对齐 REA ud__table-wrapper 顶边，位于工具栏与表头之间） */
  border-top: var(--ui-control-border-width) solid var(--ui-table-border-color);
  background: var(--ui-surface-background);
}
.ui-table__cell {
  height: var(--ui-table-row-height);
  padding: var(--ui-table-cell-padding-inline);
  box-sizing: border-box;
  border-bottom: var(--ui-control-border-width) solid var(--ui-table-border-color);
  background: var(--ui-surface-background);
  color: var(--ui-table-text-color);
  font-size: var(--ui-table-font-size);
  font-weight: 400;
  line-height: var(--ui-table-line-height);
  text-align: left;
  vertical-align: middle;
  white-space: nowrap;
}
.ui-table__cell--head {
  height: var(--ui-table-header-height);
  /* 表头底部保留与表格内线一致的横线（对齐 REA：飞书 th border-bottom 0.67px rgba(31,35,41,.15)），
     使表头行高与其他数据行（51px 含底边）视觉一致；空态时表头下也有整行横线 */
  border-bottom: var(--ui-control-border-width) solid var(--ui-table-border-color);
  background: var(--ui-table-header-background);
  color: var(--ui-table-header-color);
}
.ui-table__cell--selection { padding: 0; overflow: visible; }
.ui-table__selection { display: grid; }
.ui-table__cell.is-align-right { text-align: right; }
.ui-table__cell.is-fixed-left { position: sticky; z-index: var(--ui-table-fixed-z-index); }
.ui-table__cell.is-fixed-right { position: sticky; z-index: var(--ui-table-fixed-z-index); }
.ui-table__cell--head.is-fixed-left,
.ui-table__cell--head.is-fixed-right { z-index: var(--ui-table-fixed-header-z-index); }
.ui-table__sort-header {
  display: inline-flex;
  align-items: center;
  justify-content: flex-start;
  max-width: 100%;
  min-width: 0;
  height: var(--ui-table-sort-header-height);
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  line-height: var(--ui-table-sort-header-height);
  text-align: left;
  cursor: pointer;
}
.ui-table__sort-header.is-align-right { justify-content: flex-end; }
.ui-table__sort-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ui-table__sort-icons {
  display: flex;
  flex: 0 0 var(--ui-table-sort-icon-size);
  flex-direction: column;
  width: var(--ui-table-sort-icon-size);
  height: calc(2 * var(--ui-table-sort-icon-size) - var(--ui-table-sort-icon-overlap));
  margin-left: var(--spacing-2);
  color: var(--ui-table-header-color);
}
.ui-table__sort-icons svg {
  display: block;
  flex: 0 0 var(--ui-table-sort-icon-size);
  width: var(--ui-table-sort-icon-size);
  height: var(--ui-table-sort-icon-size);
  opacity: 0.35;
}
.ui-table__sort-icons svg + svg { margin-top: calc(-1 * var(--ui-table-sort-icon-overlap)); }
.ui-table__sort-icons svg.is-active { opacity: 1; }
.ui-table__sort-header:hover .ui-table__sort-icons svg { opacity: 0.7; }
.ui-table__sort-header:hover .ui-table__sort-icons svg.is-active { opacity: 1; }
.ui-table__cell-content {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ui-table__cell--fit { overflow: hidden; }
.ui-table__cell-content[data-fit-column] { inline-size: max-content; }
/* 行 hover 仅作用于数据行；空态/加载态行（--state）不响应 hover */
.ui-table__row:not(.ui-table__row--state):hover > .ui-table__cell { background: var(--ui-table-row-hover-background); }
.ui-table__row.is-clickable { cursor: pointer; }
.ui-table__row.is-highlighted > .ui-table__cell { background: var(--ui-table-highlight-background); }
.ui-table__state {
  height: var(--ui-table-empty-height);
  padding: 0;
  color: var(--ui-table-header-color);
  text-align: center;
}
.ui-table__state-content {
  position: sticky;
  left: 0;
  max-width: 100%;
}
</style>
