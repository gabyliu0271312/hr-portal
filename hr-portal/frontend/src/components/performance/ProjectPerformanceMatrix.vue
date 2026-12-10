<template>
  <PerformanceSurfaceCard ref="rootEl" :embedded="embedded || fillSurface" class="project-matrix" :class="{ 'project-matrix--fill-surface': fillSurface, 'project-matrix--reserve-height': loadingSpace }" :style="loadingSpace ? { '--performance-matrix-loading-height': `${loadingSpace.height}px`, '--performance-matrix-loading-center': `${loadingSpace.center}px` } : undefined" role="region" aria-label="矩阵分析">
    <PerformanceLoadingIndicator v-if="loading && stableLoading" class="matrix-loading" label="正在加载矩阵分析" />
    <div v-else-if="loading" class="matrix-state">正在加载矩阵分析…</div>
    <div v-else-if="error" class="matrix-state matrix-state-error">
      <p>{{ error }}</p>
      <div class="matrix-state-actions">
        <UiButton variant="primary" @click="load()">重新加载</UiButton>
        <UiButton v-if="requestedIndicatorKey" @click="resetIndicator">恢复默认维度</UiButton>
      </div>
    </div>
    <template v-else>
      <header class="matrix-toolbar">
        <MatrixBuNavigation v-model="selectedBu" :items="buItems" :completed="sourceMatrix.completed_count" :total="sourceMatrix.total" />
        <PerformanceWorkspaceFilter v-if="filterOptionsProvider" :cycle-id="cycleId" :context-key="filterContextKey" v-model="filters" :options-provider="filterOptionsProvider" :preset-provider="filterPresetProvider" />
        <button v-else type="button" class="matrix-filter" :class="{ 'is-active': filterActive }" :disabled="!filterEnabled" aria-label="筛选" @click="emit('filter', $event)"><svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M16 11.431V21a1 1 0 1 1-2 0V11c0-.147.032-.287.089-.412a.96.96 0 0 1 .4-.467L20 6.83V4H4v2.866l5.345 3.195A1 1 0 0 1 10 11v6.5a1 1 0 1 1-2 0v-6.035c-.477-.285-3.369-1.867-4.957-2.735A2 2 0 0 1 2 6.975V4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v2.945a2 2 0 0 1-1.035 1.752L16 11.43Z" fill="currentColor" /></svg><span>筛选</span></button>
      </header>

      <section v-if="matrix.pending_count > 0" class="matrix-block pending-block">
        <h3 class="matrix-title">待完成评估 <span>（{{ matrix.pending_count }} 人）</span></h3>
        <div class="matrix-table-wrap">
          <table class="matrix-table pending-table pending-header-table">
            <colgroup><col class="pending-level-col" /><col class="pending-people-col" /></colgroup>
            <thead><tr><th class="sticky-level">职级</th><th>被评估人</th></tr></thead>
          </table>
          <table class="matrix-table pending-table pending-body-table">
            <colgroup><col class="pending-level-col" /><col class="pending-people-col" /></colgroup>
            <tbody>
              <tr aria-hidden="true" class="matrix-measure-row"><td></td><td></td></tr>
              <tr v-if="!matrix.pending_rows.length"><td colspan="2" class="matrix-empty">--</td></tr>
              <tr v-for="row in matrix.pending_rows" :key="`pending-${row.level}`">
                <td class="level-cell sticky-level">{{ row.level }}</td>
                <td><PeopleCell :people="row.cells.pending?.people || []" :expanded="isExpanded(`pending-${row.level}`)" @toggle="toggle(`pending-${row.level}`)" @select-person="onPersonSelect" /></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="matrix-block completed-block">
        <div class="completed-heading">
          <h3 class="matrix-title" :title="`已完成评估（${matrix.completed_count} 人）`">已完成评估 <span>（{{ matrix.completed_count }} 人）</span></h3>
          <div class="matrix-selects">
            <div v-if="indicatorOptions.length" class="matrix-display-select" :title="indicatorLabel ? `评估维度：${indicatorLabel}` : undefined">
              <PerformanceSearchSelect :model-value="activeIndicatorKey" :options="indicatorOptions" :placeholder="indicatorLabel ? `评估维度：${indicatorLabel}` : '请选择评估维度'" selection-style="plain" :clearable="false" aria-label="评估维度" @update:model-value="changeIndicator" />
            </div>
            <span v-else-if="indicatorLabel" class="matrix-dimension-label" :title="`评估维度：${indicatorLabel}`">评估维度：{{ indicatorLabel }}</span>
            <label class="matrix-display-select">
              <span class="sr-only">展示方式</span>
              <PerformanceSearchSelect :model-value="displayMode" :options="[{ value: 'name', label: '展示方式：人员姓名' }, { value: 'count', label: '展示方式：人员数量' }]" selection-style="plain" aria-label="展示方式" @update:model-value="displayMode = $event === 'count' ? 'count' : 'name'" />
            </label>
          </div>
        </div>
        <div class="matrix-table-wrap completed-table-wrap" :style="completedNameStyle">
          <table class="matrix-table completed-table completed-header-table">
            <colgroup>
              <col class="completed-level-col" />
              <col v-for="rating in matrix.ratings" :key="rating.key" class="completed-rating-col" :class="{ 'completed-rating-col--empty': displayMode === 'name' && populatedRatings.size > 0 && !populatedRatings.has(rating.key) }" />
            </colgroup>
            <thead>
              <tr>
                <th class="sticky-level">职级</th>
                <th v-for="rating in matrix.ratings" :key="rating.key">
                  <span class="rating-chip" :style="ratingStyle(rating)">{{ rating.label }}</span>
                </th>
              </tr>
            </thead>
          </table>
          <table class="matrix-table completed-table completed-body-table">
            <colgroup>
              <col class="completed-level-col" />
              <col v-for="rating in matrix.ratings" :key="rating.key" class="completed-rating-col" :class="{ 'completed-rating-col--empty': displayMode === 'name' && populatedRatings.size > 0 && !populatedRatings.has(rating.key) }" />
            </colgroup>
            <tbody>
              <tr v-if="!populatedRatings.size">
                <td :colspan="matrix.ratings.length + 1" class="matrix-empty completed-empty-cell">
                  <div class="completed-empty-content">
                    <img src="/performance-no-submit.svg" alt="" width="120" height="120" />
                    <span>暂无数据</span>
                  </div>
                </td>
              </tr>
              <tr v-for="row in matrix.completed_rows" v-else :key="`completed-${row.level}`">
                <td class="level-cell sticky-level">{{ row.level }}</td>
                <td v-for="rating in matrix.ratings" :key="rating.key" class="rating-cell" :class="{ 'count-cell': displayMode === 'count' }">
                  <template v-if="row.cells[rating.key]?.count">
                    <button v-if="displayMode === 'count'" type="button" class="count-value" :style="countStyle(row, rating)" :aria-label="`查看${row.level}${rating.label}${row.cells[rating.key].count}人`" @click="openPeople(row.level, rating)">
                      <span class="count-ratio">{{ ratio(row, rating) }}</span>
                      <span class="count-number">{{ row.cells[rating.key].count }}</span>
                    </button>
                    <PeopleCell v-else :people="row.cells[rating.key].people" :expanded="isExpanded(`completed-${row.level}-${rating.key}`)" @toggle="toggle(`completed-${row.level}-${rating.key}`)" @select-person="onPersonSelect" />
                  </template>
                  <span v-else class="matrix-zero">--</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <MatrixPeopleDialog
        v-if="drilldown && (!props.readonly || props.peopleProvider)"
        v-model="peopleOpen"
        v-model:column-keys="peopleColumnKeys"
        :project-id="props.projectId"
        :cycle-name="props.cycleName || '当前周期'"
        :level="drilldown.level"
        :rating-key="drilldown.rating.key"
        :rating-label="drilldown.rating.label"
        :provider="drilldownProvider"
        :people="drilldownProvider ? undefined : props.cycleId ? drilldownPeople : undefined"
        :candidate-people="drilldownCandidatePeople"
        :bu="selectedBu"
        @select-member="onDialogSelectMember"
      />
    </template>
  </PerformanceSurfaceCard>
</template>

<script setup lang="ts">
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import UiButton from '@/components/ui/UiButton.vue'
import MatrixPeopleDialog from './MatrixPeopleDialog.vue'
import MatrixBuNavigation from './MatrixBuNavigation.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { projectManagementApi, type MatrixPeopleSelection, type ProjectMatrix, type ProjectMatrixRating, type ProjectMatrixRow, type PeoplePageQuery, type PerformancePeopleProvider } from '@/api/performance'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceWorkspaceFilter from './PerformanceWorkspaceFilter.vue'
import type { PerformanceMemberFilters } from '@/api/performance'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import { performanceLevelBackground } from './performanceColorOptions'

const props = defineProps<{ projectId: number; cycleId?: number; scopeKey?: string; cycleName?: string; provider?: (indicatorKey?: string) => Promise<ProjectMatrix>; peopleProvider?: (selection: MatrixPeopleSelection, query: PeoplePageQuery) => ReturnType<PerformancePeopleProvider>; filterEnabled?: boolean; filterActive?: boolean; readonly?: boolean; embedded?: boolean; stableLoading?: boolean; fillSurface?: boolean; filterContextKey?: string; filterOptionsProvider?: PerformanceFilterOptionsProvider; filterPresetProvider?: PerformanceFilterPresetProvider }>()
const filters = defineModel<PerformanceMemberFilters>('filters', { default: () => ({ logic: 'and', conditions: [] }) })
const peopleColumnKeys = defineModel<string[] | null>('peopleColumnKeys', { default: null })
const emit = defineEmits<{ filter: [event: MouseEvent]; 'open-member': [member: { project_id?: number; employee_no: string; root_review_id?: number; can_view_detail?: boolean }] }>()
const sourceMatrix = ref<ProjectMatrix>({ source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 0, completed_count: 0, pending_count: 0, ratings: [], pending_rows: [], completed_rows: [] })
const requestedIndicatorKey = ref<string>()
const indicatorOptions = computed(() => (sourceMatrix.value.indicators ?? []).map(({ key, label }) => ({ value: key, label, selectedLabel: `评估维度：${label}` })))
const activeIndicatorKey = computed(() => sourceMatrix.value.indicatorKey === undefined ? indicatorOptions.value[0]?.value ?? null : sourceMatrix.value.indicatorKey)
const indicatorLabel = computed(() => sourceMatrix.value.indicatorLabel ?? indicatorOptions.value.find(option => option.value === activeIndicatorKey.value)?.label)
const selectedBu = ref<string | null>(null)
const buItems = computed(() => {
  const items = new Map<string, { value: string; label: string; completed: number; total: number }>()
  for (const [rows, completed] of [[sourceMatrix.value.pending_rows, false], [sourceMatrix.value.completed_rows, true]] as const) {
    for (const row of rows) for (const cell of Object.values(row.cells)) for (const person of cell.people) {
      const value = person.bu?.trim() || ''
      const item = items.get(value) || { value, label: value || '--', completed: 0, total: 0 }
      item.total++
      if (completed) item.completed++
      items.set(value, item)
    }
  }
  return [...items.values()].sort((a, b) => a.value ? b.value ? a.label.localeCompare(b.label, 'zh-CN') : -1 : 1)
})
const matrix = computed(() => {
  if (selectedBu.value === null) return sourceMatrix.value
  const filterRows = (rows: ProjectMatrixRow[]) => rows.map(row => {
    const cells = Object.fromEntries(Object.entries(row.cells).map(([key, cell]) => {
      const people = cell.people.filter(person => (person.bu?.trim() || '') === selectedBu.value)
      return [key, { count: people.length, people }]
    }))
    return { ...row, cells, total: Object.values(cells).reduce((total, cell) => total + cell.count, 0) }
  })
  const pending_rows = filterRows(sourceMatrix.value.pending_rows).filter(row => row.total > 0)
  const pendingLevels = new Set(pending_rows.map(row => row.level))
  const completed_rows = filterRows(sourceMatrix.value.completed_rows).filter(row => row.total > 0 || pendingLevels.has(row.level))
  const pending_count = pending_rows.reduce((total, row) => total + row.total, 0)
  const completed_count = completed_rows.reduce((total, row) => total + row.total, 0)
  return { ...sourceMatrix.value, pending_rows, completed_rows, pending_count, completed_count, total: pending_count + completed_count }
})
const loading = ref(Boolean(props.stableLoading && (props.provider || props.projectId)))
const loadingSpace = ref<{ height: number; center: number } | null>(null)
const error = ref('')
const displayMode = ref<'name' | 'count'>('name')
const populatedRatings = computed(() => new Set(matrix.value.ratings
  .filter(({ key }) => matrix.value.completed_rows.some(row => (row.cells[key]?.count ?? 0) > 0))
  .map(({ key }) => key)))
const completedNameStyle = computed(() => {
  const populated = populatedRatings.value.size
  if (displayMode.value !== 'name' || !populated) return
  const empty = matrix.value.ratings.length - populated
  const minimum = `calc(var(--performance-matrix-level-column-width) + ${empty} * var(--performance-matrix-empty-rating-width) + ${populated} * var(--performance-matrix-occupied-rating-min-width))`
  return { '--matrix-completed-name-width': `max(100%, ${minimum})` }
})
const expanded = ref(new Set<string>())
const rootEl = ref<HTMLElement | null>(null)
const peopleOpen = ref(false)
const drilldown = ref<{ level: string; rating: ProjectMatrixRating } | null>(null)
const drilldownPeople = computed(() => drilldown.value ? matrix.value.completed_rows.find(row => row.level === drilldown.value!.level)?.cells[drilldown.value.rating.key]?.people || [] : [])
const drilldownCandidatePeople = computed(() => {
  const selected = drilldown.value
  if (!selected) return undefined
  const cell = sourceMatrix.value.completed_rows.find(row => row.level === selected.level)?.cells[selected.rating.key]
  return cell && cell.people.length === cell.count ? drilldownPeople.value : undefined
})

const drilldownProvider = computed<PerformancePeopleProvider | undefined>(() => {
  const provider = props.peopleProvider, selected = drilldown.value, bu = selectedBu.value
  if (!selected) return undefined
  const indicatorKey = sourceMatrix.value.indicatorKey ?? undefined
  const selection = { level: selected.level, ratingKey: selected.rating.key, bu, ...(indicatorKey ? { indicatorKey } : {}) }
  if (provider) return query => provider(selection, query)
  if (!props.cycleId && (indicatorKey || filters.value.conditions.length)) {
    const projectId = props.projectId, appliedFilters = filters.value
    return query => projectManagementApi.members(projectId, query.keyword, query.page, query.pageSize, query.sortBy, query.sortOrder, selection.level, selection.ratingKey, bu, appliedFilters, query.employeeNo, undefined, indicatorKey)
  }
  return undefined
})

function openPeople(level: string, rating: ProjectMatrixRating) {
  if (props.readonly && !props.peopleProvider) return
  drilldown.value = { level, rating }
  peopleOpen.value = true
}

function onDialogSelectMember(member: { project_id?: number; employee_no: string; root_review_id?: number; can_view_detail?: boolean }) {
  if (!member.can_view_detail) return
  emit('open-member', { project_id: member.project_id ?? props.projectId, employee_no: member.employee_no, root_review_id: member.root_review_id, can_view_detail: true })
}

function onPersonSelect(person: ProjectMatrixPerson) {
  if (!person.can_view_detail) return
  emit('open-member', { project_id: person.project_id ?? props.projectId, employee_no: person.employee_no, root_review_id: person.root_review_id, can_view_detail: true })
}

function matrixElement() {
  const target = rootEl.value
  return target instanceof Element ? target : (target as { $el?: Element } | null)?.$el
}

function measureLoadingSpace() {
  const root = matrixElement()
  const box = root?.getBoundingClientRect()
  if (!box?.height) return null
  const content = root?.closest('.management-content')?.getBoundingClientRect()
  const top = Math.max(box.top, content?.top ?? 0, 0)
  const bottom = Math.min(box.bottom, content?.bottom ?? window.innerHeight, window.innerHeight)
  return { height: box.height, center: bottom > top ? (top + bottom) / 2 - box.top : box.height / 2 }
}

function syncPendingColumnWidths() {
  const root = matrixElement()
  const header = root?.querySelector<HTMLTableElement>('.pending-header-table')
  const body = root?.querySelector<HTMLTableElement>('.pending-body-table')
  if (!header || !body) return
  const headerCols = Array.from(header.querySelectorAll('col'))
  const bodyCols = Array.from(body.querySelectorAll('col'))
  if (!headerCols.length || headerCols.length !== bodyCols.length) return
  const headerCells = header.querySelectorAll('thead th')
  const bodyCells = body.querySelector('tbody tr')?.querySelectorAll('td')
  const widths = headerCols.map((_, i) => Math.max(
    headerCells[i]?.getBoundingClientRect().width ?? 0,
    bodyCells?.[i]?.getBoundingClientRect().width ?? 0,
  ) || (i === 0 ? 100 : 108))
  headerCols.forEach((col, i) => { col.style.width = `${widths[i]}px` })
  bodyCols.forEach((col, i) => { col.style.width = `${widths[i]}px` })
  body.style.width = `${widths.reduce((a, b) => a + b, 0)}px`
  header.style.width = body.style.width
}

let requestId = 0
function changeIndicator(value: string | string[] | null) {
  if (typeof value !== 'string' || value === activeIndicatorKey.value || !indicatorOptions.value.some(option => option.value === value)) return
  requestedIndicatorKey.value = value
  void load(true)
}

function resetIndicator() {
  requestedIndicatorKey.value = undefined
  void load(true)
}

async function load(keepBu = false) {
  const request = ++requestId
  if (props.fillSurface && !loading.value && !error.value) loadingSpace.value = measureLoadingSpace()
  const indicatorKey = requestedIndicatorKey.value
  peopleOpen.value = false
  drilldown.value = null
  if (!keepBu) selectedBu.value = null
  if (!props.provider && !props.projectId) { loading.value = false; loadingSpace.value = null; return }
  const appliedFilters = filters.value.conditions.length ? filters.value : undefined
  loading.value = true
  error.value = ''
  try {
    const loaded = props.provider
      ? indicatorKey ? await props.provider(indicatorKey) : await props.provider()
      : indicatorKey ? await projectManagementApi.matrix(props.projectId, appliedFilters, indicatorKey)
        : await projectManagementApi.matrix(props.projectId, ...(appliedFilters ? [appliedFilters] : []))
    if (request !== requestId) return
    sourceMatrix.value = loaded
    if (selectedBu.value !== null && !buItems.value.some(item => item.value === selectedBu.value)) selectedBu.value = null
    expanded.value = new Set()
  } catch {
    if (request === requestId) error.value = '矩阵分析加载失败，请稍后重试'
  } finally {
    if (request === requestId) {
      loading.value = false
      loadingSpace.value = null
    }
  }
  if (request !== requestId) return
  await nextTick()
  syncPendingColumnWidths()
}

function toggle(key: string) {
  const next = new Set(expanded.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expanded.value = next
  if (key.startsWith('pending-')) nextTick(syncPendingColumnWidths)
}

function isExpanded(key: string) {
  return expanded.value.has(key)
}

function ratingStyle(rating: ProjectMatrixRating) {
  const color = rating.color || '#646a73'
  return { '--rating-color': color, '--rating-bg': performanceLevelBackground(color) }
}

function ratio(row: ProjectMatrixRow, rating: ProjectMatrixRating) {
  const count = row.cells[rating.key]?.count ?? 0
  const total = row.total
  if (!total) return '0.0%'
  return `${((count / total) * 100).toFixed(1)}%`
}

/* 数字块分档：占比越高底色越深。
   [有证据] 档位边界：REA 10-matrix-cells.json 24 格 cls(level1/2/3)+占比——
     level1 含 27.0%、上限≈30%；level2 为 27~40%（40.0% 仍是 level2）；level3 自 40.5% 起。
   [有证据] 背景色：REA 实时采集（bg-real.json，2026-11-09，28 格 getComputedStyle）——
     level1=rgb(225,234,255)、level2=rgb(186,206,253)、level3=rgb(130,167,252)。
   [有证据] 文字色：level1/2=rgb(19,60,154)、level3=rgb(255,255,255)。
   三档均为实采值，非推断。 */
const COUNT_TIER_OPTIONS = [
  { max: 30, background: 'rgb(225, 234, 255)', foreground: 'rgb(19, 60, 154)' },
  { max: 40, background: 'rgb(186, 206, 253)', foreground: 'rgb(19, 60, 154)' },
  { max: Infinity, background: 'rgb(130, 167, 252)', foreground: 'rgb(255, 255, 255)' },
]

function countTier(row: ProjectMatrixRow, rating: ProjectMatrixRating) {
  const ratioValue = ratio(row, rating)
  const percent = Number.parseFloat(ratioValue) || 0
  const tier = COUNT_TIER_OPTIONS.find(option => percent <= option.max) ?? COUNT_TIER_OPTIONS[COUNT_TIER_OPTIONS.length - 1]
  return { background: tier.background, foreground: tier.foreground }
}

function countHover(tier: { background: string; foreground: string }) {
  // hover 统一：三档背景都变 rgb(186,206,253)（REA 实采 bg-hover.json，2026-11-09），文字色保持不变
  return { background: 'rgb(186, 206, 253)', foreground: tier.foreground }
}

function countStyle(row: ProjectMatrixRow, rating: ProjectMatrixRating) {
  const tier = countTier(row, rating)
  const hover = countHover(tier)
  return {
    '--count-bg': tier.background,
    '--count-fg': tier.foreground,
    '--count-bg-hover': hover.background,
    '--count-fg-hover': hover.foreground,
  }
}

watch(selectedBu, async () => {
  peopleOpen.value = false
  drilldown.value = null
  expanded.value = new Set()
  await nextTick()
  syncPendingColumnWidths()
})
const dimensionScopeKey = computed(() => JSON.stringify([props.projectId, props.cycleId, props.filterContextKey ?? props.scopeKey]))
onMounted(() => load())
watch([dimensionScopeKey, () => props.scopeKey, () => props.provider, () => JSON.stringify(filters.value)], ([key], [previousKey]) => {
  if (key !== previousKey) requestedIndicatorKey.value = undefined
  void load()
})
onBeforeUnmount(() => { requestId++ })
</script>

<script lang="ts">
import { defineComponent, h } from 'vue'
import type { ProjectMatrixPerson } from '@/api/performance'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'

const PeopleCell = defineComponent({
  name: 'PeopleCell',
  props: {
    people: { type: Array as () => ProjectMatrixPerson[], default: () => [] },
    expanded: { type: Boolean, default: false },
  },
  emits: ['toggle', 'select-person'],
  setup(props, { emit }) {
    return () => h('div', { class: ['people-cell', { expanded: props.expanded }] }, [
      h('div', { class: 'people-list' }, props.people.map(person => h('span', {
        class: ['person-name', 'matrix-user-block', { 'is-detail-link': person.can_view_detail }],
        key: person.employee_no,
        title: person.display_name,
        onClick: person.can_view_detail ? () => emit('select-person', person) : undefined,
      }, [h(PerformanceMemberIdentity, { displayName: person.display_name, identityStatus: person.identity_status, size: 'sm', showAvatar: false })]))),
      props.people.length > 6 ? h('button', { type: 'button', class: 'people-toggle', 'aria-label': props.expanded ? '收起人员' : '展开人员', onClick: () => emit('toggle') }, props.expanded ? '收起' : '展开') : null,
    ])
  },
})

export default { components: { PeopleCell } }
</script>

<style scoped>
.project-matrix.surface-card { display: block; flex: none; padding: 0 var(--spacing-5) var(--spacing-5); }
.project-matrix.surface-card.surface-card--embedded { padding: 0; border-radius: 0; box-shadow: none; }
.matrix-toolbar { position: sticky; top: calc(var(--performance-tab-area-height) - var(--performance-review-surface-inset)); z-index: 4; display: flex; align-items: center; justify-content: space-between; min-height: var(--performance-matrix-toolbar-height); background: var(--color-bg-card); }
.matrix-filter { flex: none; height: var(--control-height); padding: 0 var(--performance-matrix-filter-padding-x); border: var(--ui-control-border-width) solid var(--color-border); border-radius: var(--radius-md); background: var(--color-bg-card); color: var(--color-text-secondary); font-size: var(--font-size-md); }
.matrix-filter { display: inline-flex; align-items: center; gap: var(--performance-matrix-filter-gap); }
.matrix-filter:disabled { opacity: 1; cursor: default; }
.matrix-block { min-width: 0; }
.completed-block { margin-top: 0; }
.pending-block + .completed-block { margin-top: var(--spacing-6); }
.matrix-title { position: relative; margin: 0 0 var(--spacing-3); padding-left: var(--spacing-2); font-size: var(--font-size-lg); font-weight: 600; line-height: var(--performance-header-title-line-height); }
.matrix-title::before { content: ''; position: absolute; left: 0; top: var(--performance-matrix-title-mark-top); width: var(--performance-content-item-border-width); height: var(--performance-matrix-title-mark-height); background: var(--color-success); }
.pending-block .matrix-title::before { background: var(--color-warning); }
.matrix-title span { font-weight: 600; }
.completed-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-5); margin: 0 0 var(--spacing-3); }
.completed-heading .matrix-title { min-inline-size: min(calc(var(--spacing-8) * 2), 25%); flex-shrink: 2; margin: 0; }
.matrix-selects { display: flex; min-inline-size: 0; align-items: center; gap: var(--spacing-3); }
.matrix-display-select, .matrix-dimension-label { inline-size: calc(var(--spacing-8) * 5); min-inline-size: 0; }
.completed-heading .matrix-title, .matrix-dimension-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.matrix-dimension-label { color: var(--color-text-primary); font-size: var(--font-size-md); }
.matrix-table-wrap { overflow-x: auto; border: var(--ui-control-border-width) solid var(--color-border-light); border-radius: var(--radius-md); }
.matrix-table { width: 100%; min-width: var(--performance-matrix-table-min-width); border-collapse: separate; border-spacing: 0; font-size: var(--font-size-md); }
.completed-table { width: var(--matrix-completed-name-width, 100%); min-width: 0; table-layout: fixed; }
.matrix-table th, .matrix-table td { border-right: var(--ui-control-border-width) solid var(--color-border-light); border-bottom: var(--ui-control-border-width) solid var(--color-border-light); text-align: left; vertical-align: top; }
.matrix-table th:last-child, .matrix-table td:last-child { border-right: 0; }
.matrix-table tbody tr:last-child td { border-bottom: 0; }
.matrix-table th { height: var(--performance-matrix-header-height); padding: 0 var(--spacing-3); background: var(--ui-page-background); color: var(--color-text-secondary); font-weight: 500; vertical-align: middle; }
.matrix-table td { min-height: var(--performance-matrix-row-height); padding: var(--spacing-3); line-height: var(--ui-table-line-height); }
.pending-level-col, .completed-level-col { width: var(--performance-matrix-level-column-width); }
.pending-people-col { width: auto; }
.completed-rating-col { width: auto; }
.completed-rating-col--empty { width: var(--performance-matrix-empty-rating-width); }
.completed-rating-col .rating-chip { white-space: nowrap; }
.matrix-measure-row td { height: 0; padding: 0; border-width: 0 0 var(--ui-control-border-width) 0; overflow: hidden; visibility: hidden; }
.sticky-level { position: sticky; left: 0; z-index: 2; background: var(--ui-page-background); box-shadow: var(--ui-control-border-width) 0 0 var(--color-border-light); }
.matrix-header-table thead .sticky-level { z-index: 4; background: var(--ui-page-background); }
.matrix-table tbody .level-cell { background: var(--ui-page-background); }
.level-cell { color: var(--color-text-primary); font-weight: 500; white-space: nowrap; }
.people-cell { position: relative; max-height: var(--performance-matrix-collapsed-people-height); overflow: hidden; }
.people-cell.expanded { max-height: none; }
.people-cell :deep(.people-list) { display: flex; flex-wrap: wrap; gap: 0 var(--spacing-25); align-items: flex-start; }
.people-cell :deep(.person-name) { min-width: 0; min-height: 0; max-width: 100%; box-sizing: border-box; padding: 0; border: 0; background: transparent; font-family: LarkHackSafariFont, LarkEmojiFont, LarkChineseQuote, -apple-system, BlinkMacSystemFont, "Helvetica Neue", Tahoma, "PingFang SC", "Microsoft Yahei", Arial, "Hiragino Sans GB", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; font-size: var(--font-size-md); font-weight: 400; line-height: var(--ui-table-line-height); text-align: left; word-break: keep-all; color: var(--color-text-primary); list-style-type: none; cursor: pointer; }
.people-cell :deep(.person-name:hover) { color: var(--performance-count-link-color); }
.people-cell :deep(.is-detail-link) { cursor: pointer; text-decoration: none; }
.people-cell :deep(.people-toggle) { position: absolute; right: 0; bottom: 0; width: var(--performance-matrix-people-toggle-width); height: var(--performance-matrix-people-toggle-height); padding-left: var(--performance-matrix-filter-padding-x); border: 0; background: linear-gradient(to right, transparent, var(--color-bg-card) 20%, var(--color-bg-card)); color: var(--performance-count-link-color); font: inherit; cursor: pointer; text-align: left; }
.people-cell.expanded :deep(.people-toggle) { position: static; width: auto; height: auto; padding: 0; margin-left: var(--spacing-2); background: transparent; }
.rating-chip { display: inline-flex; align-items: center; justify-content: center; min-width: var(--performance-member-rating-min-width); height: var(--ui-tag-height); padding: 0 var(--spacing-25); border-radius: var(--performance-readonly-rating-radius); background: var(--rating-bg); color: var(--color-text-primary); font-family: LarkHackSafariFont, LarkEmojiFont, LarkChineseQuote, -apple-system, BlinkMacSystemFont, "Helvetica Neue", Tahoma, "PingFang SC", "Microsoft Yahei", Arial, "Hiragino Sans GB", sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji"; font-size: var(--font-size-md); font-weight: 400; line-height: var(--ui-tag-line-height); }
.rating-cell { min-height: var(--performance-matrix-rating-cell-height); }
.count-cell { padding: 0 !important; }
.count-value { display: flex; flex-direction: column; align-items: center; justify-content: center; box-sizing: border-box; width: 100%; min-height: var(--performance-matrix-count-min-height); height: var(--performance-matrix-row-height); padding: 0 var(--spacing-2); border: 0; border-radius: var(--radius-sm); background: var(--count-bg); color: var(--count-fg); font: inherit; font-variant-numeric: tabular-nums; text-align: center; cursor: pointer; }
.count-value:hover { background: var(--count-bg-hover); color: var(--count-fg-hover); }
.count-value:focus-visible { outline: var(--ui-radio-focus-width) solid var(--color-primary); outline-offset: var(--ui-radio-focus-width); }
.count-ratio { display: block; font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
.count-number { display: block; font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
.matrix-zero, .matrix-empty { color: var(--color-text-placeholder); }
.matrix-empty { padding: var(--spacing-5) !important; text-align: center !important; }
.matrix-table td.completed-empty-cell { box-sizing: border-box; height: var(--performance-matrix-empty-height); vertical-align: middle; }
.completed-empty-content { display: flex; flex-direction: column; align-items: center; gap: var(--spacing-4); color: var(--color-text-secondary); }
.matrix-loading { min-block-size: min(var(--performance-tab-loading-content-height), 65dvh); }
.project-matrix.surface-card.project-matrix--fill-surface { position: relative; display: flex; flex: 1 0 auto; min-block-size: var(--performance-matrix-loading-height, 0); }
.project-matrix--fill-surface .matrix-loading { flex: 1; min-block-size: var(--performance-loading-size); background: transparent; }
.project-matrix--reserve-height .matrix-loading { position: absolute; inset-inline: 0; inset-block-start: var(--performance-matrix-loading-center); transform: translateY(-50%); }
.matrix-state { display: grid; place-items: center; min-height: var(--performance-completion-state-min-height); color: var(--color-text-secondary); }
.matrix-state-error { color: var(--color-danger); }
.matrix-state-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: var(--spacing-2); }
.sr-only { position: absolute; width: var(--ui-visually-hidden-size); height: var(--ui-visually-hidden-size); padding: 0; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
</style>
