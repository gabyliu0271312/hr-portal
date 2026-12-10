<template>
  <section ref="root" class="project-report-root" aria-label="统计报表" :aria-busy="reportLoading">
    <PerformanceSurfaceCard class="report-surface" :class="{ 'report-surface--filter-loading': filterSpace }" :style="filterSpace ? { '--performance-report-filter-height': `${filterSpace.height}px`, '--performance-report-filter-center': `${filterSpace.center}px` } : undefined" :embedded="embedded">
      <div class="report-wrapper" :class="{ 'directory-collapsed': collapsed }">
        <div class="report-top-spacer" aria-hidden="true" />
        <div v-if="filterOptionsProvider" v-show="reportScopeReady" class="report-filter-overlay">
          <div class="report-sticky-filter">
            <PerformanceWorkspaceFilter class="report-filter-control" :cycle-id="cycleId" :context-key="filterContextKey" v-model="filters" :options-provider="filterOptionsProvider" :preset-provider="filterPresetProvider" />
          </div>
        </div>
        <PerformanceLoadingIndicator v-if="blockingLoading" class="report-entry-loading" :class="{ 'report-entry-loading--filter': filterSpace }" label="正在加载统计报表" />
        <div class="report-layout" :class="{ 'report-layout--pending': blockingLoading, 'report-layout--stable': stableLoading }" :inert="blockingLoading || undefined">
          <div class="report-contents">
            <template v-for="group in reportGroups" :key="group.key">
              <h2 class="report-primary-heading"><span>{{ group.label }}</span></h2>
              <section v-for="section in group.sections" :key="section.key" :data-report-section="section.key" class="report-section" :aria-label="section.label">
                <PerformanceReportSectionTitle :label="section.label" :info="reportSectionInfo[section.key]" />
                <template v-if="section.key === 'overview'">
                  <div v-if="stableLoading && loadingDimensions.department && !reports.department" class="report-state report-overview-pending">
                    <PerformanceLoadingIndicator v-if="!blockingLoading" label="正在加载统计报表" />
                  </div>
                  <p v-else-if="loadingDimensions.department && !reports.department" class="report-state" role="status">正在加载统计报表…</p>
                  <div v-else-if="errors.department" class="report-state" role="alert"><p>{{ errors.department }}</p><button type="button" @click="loadDimension('department')">重新加载</button></div>
                  <ProjectReportDistribution v-else-if="reports.department" :report="reports.department" :comparison-reports="reports" @compare="loadComparisonDimension" @people="selection => openStatisticsPeople(selection.dimension, selection)" @indicator-change="changeIndicator('department', $event)" />
                  <PerformanceLoadingIndicator v-if="stableLoading && (comparisonDimensionLoading || (reports.department && loadingDimensions.department))" class="report-comparison-loading" :label="comparisonDimensionLoading ? '正在加载对比数据' : '正在加载统计报表'" />
                  <p v-else-if="comparisonDimensionLoading" class="report-state" role="status">正在加载对比数据…</p>
                  <p v-if="comparisonDimensionError" class="report-state" role="alert">{{ comparisonDimensionError }}</p>
                </template>
                <template v-else-if="isDimension(section.key)">
                  <div v-if="stableLoading && loadingDimensions[section.key] && !reports[section.key]" class="report-placeholder report-placeholder--loading">
                    <PerformanceLoadingIndicator v-if="!blockingLoading" :label="`正在加载${section.label}`" />
                  </div>
                  <p v-else-if="!stableLoading && loadingDimensions[section.key]" class="report-placeholder" role="status">正在加载{{ section.label }}…</p>
                  <div v-else-if="errors[section.key]" class="report-state" role="alert"><p>{{ errors[section.key] }}</p><button type="button" @click="loadDimension(section.key)">重新加载</button></div>
                  <template v-else-if="reports[section.key]">
                    <ProjectReportMatrix :report="reports[section.key]!" :hide-empty-rows="hideEmptyRows || (hideEmptyClassificationRows && classificationDimensions.has(section.key))" @people="openStatisticsPeople(section.key, $event)" @indicator-change="changeIndicator(section.key, $event)" />
                    <PerformanceLoadingIndicator v-if="stableLoading && loadingDimensions[section.key]" class="report-comparison-loading" :label="`正在加载${section.label}`" />
                  </template>
                  <p v-else class="report-placeholder report-placeholder--idle">统计数据尚未加载</p>
                </template>
                <template v-else-if="isComparison(section.key)">
                  <div v-if="stableLoading && comparisonLoading[section.key] && !comparisons[section.key]" class="report-placeholder report-placeholder--loading">
                    <PerformanceLoadingIndicator v-if="!blockingLoading" :label="`正在加载${section.label}`" />
                  </div>
                  <p v-else-if="!stableLoading && comparisonLoading[section.key]" class="report-placeholder" role="status">正在加载{{ section.label }}…</p>
                  <div v-else-if="comparisonErrors[section.key]" class="report-state" role="alert"><p>{{ comparisonErrors[section.key] }}</p><button type="button" @click="loadComparison(section.key)">重新加载</button></div>
                  <template v-else-if="comparisons[section.key]">
                    <ProjectReportComparison :kind="section.key" :cycle-name="cycleName" :comparison="comparisons[section.key]!" :load-history="loadHistoryOptions" :allow-examples="allowExamples" @cell="openComparisonPeople(section.key, $event)" @change="changeComparison(section.key, $event)" />
                    <PerformanceLoadingIndicator v-if="stableLoading && comparisonLoading[section.key]" class="report-comparison-loading" :label="`正在加载${section.label}`" />
                  </template>
                  <p v-else class="report-placeholder report-placeholder--idle">{{ section.label }}数据尚未加载</p>
                </template>
                <PerformanceReportCommentButton v-if="allowComments" :cycle-id="cycleId" :section="section.key" :scope="noteScope" :identity-key="String(reportStore.cacheVersion)" :quiet-loading="stableLoading" />
              </section>
            </template>
          </div>
          <ProjectReportNavigation v-model:collapsed="collapsed" :active-key="activeKey" :menu-height="menuHeight" @select="select" />
        </div>
      </div>
    </PerformanceSurfaceCard>
    <MatrixPeopleDialog v-if="peopleSelection" v-model="peopleOpen" v-model:column-keys="peopleColumnKeys" :project-id="0" :cycle-name="cycleName || '当前周期'" :description="peopleSelection.description" :provider="peopleProvider" @select-member="selectPerson" />
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceWorkspaceFilter from './PerformanceWorkspaceFilter.vue'
import type { PerformanceMemberFilters } from '@/api/performance'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import PerformanceReportSectionTitle from './PerformanceReportSectionTitle.vue'
import ProjectReportNavigation from './ProjectReportNavigation.vue'
import ProjectReportDistribution from './ProjectReportDistribution.vue'
import ProjectReportComparison from './ProjectReportComparison.vue'
import ProjectReportMatrix from './ProjectReportMatrix.vue'
import PerformanceReportCommentButton from './PerformanceReportCommentButton.vue'
import type { ReportNoteScope } from '@/api/performanceReportNotes'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import { projectManagementApi, type ReportPeopleQuery, type PerformancePeopleProvider, type PeoplePageQuery, type ProjectMember, type ProjectReportComparisonData as ApiComparisonData } from '@/api/performance'
import MatrixPeopleDialog from './MatrixPeopleDialog.vue'
import { reportGroups, reportSectionInfo, type ProjectReportComparisonData, type ProjectReportComparisonKind, type ProjectReportComparisonProvider, type ProjectReportComparisonQuery, type ProjectReportDimension, type ProjectReportProvider, type ProjectStatisticsReport } from './projectStatisticsReport'
import { useProjectReportNavigation } from './useProjectReportNavigation'

const classificationDimensions = new Set<ProjectReportDimension>(['sequence', 'level', 'tenure'])
const props = withDefaults(defineProps<{ cycleId: number; cycleName?: string; provider?: ProjectReportProvider; selfFinalProvider?: () => Promise<ProjectReportComparisonData>; comparisonProvider?: ProjectReportComparisonProvider; allowExamples?: boolean; allowComments?: boolean; embedded?: boolean; stableLoading?: boolean; preserveFilterHeight?: boolean; hideEmptyRows?: boolean; hideEmptyClassificationRows?: boolean; cacheScope?: string; noteScope?: ReportNoteScope; peopleProvider?: (selection: ReportPeopleQuery, query: PeoplePageQuery) => ReturnType<PerformancePeopleProvider>; filterContextKey?: string; filterOptionsProvider?: PerformanceFilterOptionsProvider; filterPresetProvider?: PerformanceFilterPresetProvider }>(), { allowExamples: true, allowComments: true, noteScope: () => ({}) })
const filters = defineModel<PerformanceMemberFilters>('filters', { default: () => ({ logic: 'and', conditions: [] }) })
const peopleColumnKeys = defineModel<string[] | null>('peopleColumnKeys', { default: null })
const activeFilters = computed(() => filters.value.conditions.length ? filters.value : undefined)
const reportStore = usePerformanceProjectContextStore()
const emit = defineEmits<{ compare: []; 'open-member': [member: ProjectMember] }>()
const peopleOpen = ref(false)
const peopleSelection = ref<{ query: ReportPeopleQuery; description: string } | null>(null)
const peopleScopeKey = computed(() => JSON.stringify(props.noteScope))
const reportScope = computed(() => JSON.stringify([props.cycleId, props.filterContextKey, peopleScopeKey.value, employeeSwitchEpoch.value]))
const readyReportScope = ref('')
const reportScopeReady = computed(() => readyReportScope.value === reportScope.value)
const peopleProvider = computed<PerformancePeopleProvider>(() => {
  const cycleId = props.cycleId
  const selection = peopleSelection.value?.query
  const scope = JSON.parse(peopleScopeKey.value) as ReportNoteScope
  const provider = props.peopleProvider
  const filters = activeFilters.value
  return query => {
    if (!selection) return Promise.reject(new Error('REPORT_SELECTION_REQUIRED'))
    if (provider) return provider(selection, query)
    return filters ? projectManagementApi.reportPeople(cycleId, selection, query, scope, filters)
      : projectManagementApi.reportPeople(cycleId, selection, query, scope)
  }
})
function openStatisticsPeople(dimension: ProjectReportDimension, selection: { rowKey?: string; rowLabel: string; ratingKey?: string; ratingLabel?: string; count?: number }) {
  const report = reports.value[dimension]
  if (report?.source !== 'api' || selection.count === 0) return
  peopleSelection.value = { query: { type: 'statistics', dimension, indicatorKey: report.indicatorKey, rowKey: selection.rowKey, ratingKey: selection.ratingKey }, description: `符合「${props.cycleName || '当前周期'}，${report.indicatorLabel || '绩效评级'}，${selection.rowLabel}${selection.ratingLabel ? `，${selection.ratingLabel}` : ''}」的员工` }
  peopleOpen.value = true
}
function openComparisonPeople(kind: ProjectReportComparisonKind, cell: { rowKey: string; columnKey: string; count: number }) {
  const report = comparisons.value[kind]
  if (report?.source !== 'api' || cell.count <= 0) return
  const xRatings = report.xRatings || report.ratings
  const yRatings = report.yRatings || report.ratings
  peopleSelection.value = { query: { type: 'comparison', kind, xKey: report.xKey, yKey: report.yKey, ...(report.historyCycleId ? { historyCycleId: report.historyCycleId } : {}), xRatingKey: cell.columnKey, yRatingKey: cell.rowKey }, description: `符合「${props.cycleName || '当前周期'}，${report.xLabel || 'X轴'}：${xRatings.find(r => r.key === cell.columnKey)?.label || cell.columnKey}，${report.yLabel || 'Y轴'}：${yRatings.find(r => r.key === cell.rowKey)?.label || cell.rowKey}」的员工` }
  peopleOpen.value = true
}
function selectPerson(member: ProjectMember) { if (member.can_view_detail) emit('open-member', member) }
const root = ref<HTMLElement | null>(null)
const collapsed = ref(false)
const reports = ref<Partial<Record<ProjectReportDimension, ProjectStatisticsReport>>>({})
const indicators = ref<Partial<Record<ProjectReportDimension, string>>>({})
const loadingDimensions = ref<Partial<Record<ProjectReportDimension, boolean>>>({})
const errors = ref<Partial<Record<ProjectReportDimension, string>>>({})
const comparisons = ref<Partial<Record<ProjectReportComparisonKind, ProjectReportComparisonData>>>({})
const comparisonQueries = ref<Partial<Record<ProjectReportComparisonKind, ProjectReportComparisonQuery>>>({})
const comparisonLoading = ref<Partial<Record<ProjectReportComparisonKind, boolean>>>({})
const comparisonErrors = ref<Partial<Record<ProjectReportComparisonKind, string>>>({})
const comparisonDimensionLoading = ref(false)
const comparisonDimensionError = ref('')
const { activeKey, visibleKeys, menuHeight, select, refresh } = useProjectReportNavigation(root)
const comparisonDimensions = ref<Array<'team' | 'department' | 'sequence'>>([])
const requestIds: Record<ProjectReportDimension, number> = { department: 0, team: 0, sequence: 0, level: 0, tenure: 0 }
const comparisonIds: Record<ProjectReportComparisonKind, number> = { 'self-final': 0, dimension: 0, history: 0 }
let generation = 0
const reportLoading = computed(() => Object.values(loadingDimensions.value).some(Boolean) || Object.values(comparisonLoading.value).some(Boolean))
const firstReportSettled = ref(false)
const initialReportLoading = computed(() => props.stableLoading && !reportScopeReady.value && Boolean(loadingDimensions.value.department))
const filterKey = computed(() => JSON.stringify(filters.value))
const filterSpace = ref<{ height: number; center: number } | null>(null)
const blockingLoading = computed(() => initialReportLoading.value || Boolean(filterSpace.value))

function measureFilterSpace() {
  const surface = root.value?.querySelector('.report-surface')?.getBoundingClientRect()
  const viewport = root.value?.closest('.management-content')?.getBoundingClientRect()
  const overview = root.value?.querySelector('[data-report-section="overview"]')?.getBoundingClientRect()
  if (!surface || !viewport || !overview || overview.bottom > Math.max(viewport.top, 0)) return null
  const top = Math.max(surface.top, viewport.top, 0)
  const bottom = Math.min(surface.bottom, viewport.bottom, window.innerHeight)
  return bottom > top ? { height: surface.height, center: (top + bottom) / 2 - surface.top } : null
}

function isDimension(key: string): key is ProjectReportDimension { return key in requestIds }
function isComparison(key: string): key is ProjectReportComparisonKind { return key in comparisonIds }
function failureMessage(cause: unknown, label: string) {
  const failure = cause as { response?: { status?: number; data?: { detail?: string } } }
  if (failure.response?.status === 403) return `无权查看当前周期的${label}`
  const detail = failure.response?.data?.detail
  if (detail === 'RATING_SCALE_CONFLICT' || detail === 'INDICATOR_CONFLICT') return '项目评级体系不一致，无法合并统计'
  if (detail === 'CYCLE_MEMBER_OVERLAP_UNRESOLVED') return '多个项目存在重复成员，尚未配置跨项目评级合成规则'
  return `${label}加载失败，请稍后重试`
}

async function loadDimension(dimension: ProjectReportDimension, preserve = false) {
  const id = ++requestIds[dimension]
  const scope = reportScope.value
  const indicatorKey = indicators.value[dimension]
  if (!preserve) delete reports.value[dimension]
  loadingDimensions.value = { ...loadingDimensions.value, [dimension]: true }
  errors.value = { ...errors.value, [dimension]: '' }
  try {
    const query = { cycleId: props.cycleId, dimension, ...(indicatorKey ? { indicatorKey } : {}) }
    const provider = props.provider, filters = activeFilters.value
    const load = async () => {
      const report = provider ? await provider(query) : filters
        ? await projectManagementApi.levelStatistics(query.cycleId, dimension, undefined, indicatorKey, filters)
        : await projectManagementApi.levelStatistics(query.cycleId, dimension, undefined, indicatorKey)
      if (report.source !== 'api' || report.dimension !== dimension || !report.showSummary) throw new Error('INVALID_REPORT')
      return report
    }
    const value = props.cacheScope ? await reportStore.loadTeamReview([props.cacheScope, 'statistics', query, filters], load)
      : provider ? await load()
      : await reportStore.loadReport(`statistics:${query.cycleId}:${dimension}:${indicatorKey || ''}:${filters ? JSON.stringify(filters) : ''}`, load)
    const report = { ...value, ratings: value.ratings.map(rating => ({ ...rating, color: rating.color ?? undefined })) }
    if (id === requestIds[dimension]) {
      reports.value = { ...reports.value, [dimension]: report }
      if (dimension === 'department') readyReportScope.value = scope
    }
  } catch (cause) {
    if (id === requestIds[dimension]) errors.value = { ...errors.value, [dimension]: failureMessage(cause, '统计报表') }
  } finally {
    if (id === requestIds[dimension]) {
      if (dimension === 'department') {
        firstReportSettled.value = true
        filterSpace.value = null
      }
      loadingDimensions.value = { ...loadingDimensions.value, [dimension]: false }
      void refresh()
    }
  }
}

async function loadComparison(kind: ProjectReportComparisonKind) {
  const id = ++comparisonIds[kind]
  const query = comparisonQueries.value[kind] || { kind }
  comparisonLoading.value = { ...comparisonLoading.value, [kind]: true }
  comparisonErrors.value = { ...comparisonErrors.value, [kind]: '' }
  try {
    const { cycleId, comparisonProvider, selfFinalProvider } = props
    const filters = activeFilters.value
    const load = (): Promise<ProjectReportComparisonData | ApiComparisonData> => comparisonProvider ? comparisonProvider(query)
      : kind === 'self-final' && selfFinalProvider ? selfFinalProvider()
      : filters ? projectManagementApi.comparison(cycleId, query, undefined, filters) : projectManagementApi.comparison(cycleId, query)
    const value = props.cacheScope ? await reportStore.loadTeamReview([props.cacheScope, 'comparison', cycleId, query, filters], load)
      : comparisonProvider || (kind === 'self-final' && selfFinalProvider) ? await load()
      : await reportStore.loadReport(`comparison:${cycleId}:${JSON.stringify(query)}:${filters ? JSON.stringify(filters) : ''}`, load)
    const normalize = (ratings: typeof value.ratings) => ratings.map(rating => ({ ...rating, color: rating.color ?? undefined }))
    const report = { ...value, ratings: normalize(value.ratings), xRatings: value.xRatings ? normalize(value.xRatings) : undefined, yRatings: value.yRatings ? normalize(value.yRatings) : undefined }
    if (id === comparisonIds[kind]) comparisons.value = { ...comparisons.value, [kind]: report }
  } catch (cause) {
    if (id === comparisonIds[kind]) comparisonErrors.value = { ...comparisonErrors.value, [kind]: failureMessage(cause, '差异分析') }
  } finally {
    if (id === comparisonIds[kind]) {
      comparisonLoading.value = { ...comparisonLoading.value, [kind]: false }
      void refresh()
    }
  }
}
async function loadHistoryOptions(cycleId: number) {
  const query: ProjectReportComparisonQuery = { kind: 'history', historyCycleId: cycleId }
  const report = props.comparisonProvider ? await props.comparisonProvider(query) : activeFilters.value ? await projectManagementApi.comparison(props.cycleId, query, undefined, activeFilters.value) : await projectManagementApi.comparison(props.cycleId, query)
  return report.xOptions || []
}
function changeComparison(kind: ProjectReportComparisonKind, change: Omit<Partial<ProjectReportComparisonQuery>, 'kind'>) {
  peopleOpen.value = false
  peopleSelection.value = null
  const current = comparisons.value[kind]
  comparisonQueries.value[kind] = { kind, xKey: current?.xKey, yKey: current?.yKey, ...(current?.historyCycleId ? { historyCycleId: current.historyCycleId } : {}), ...change, ...(change.historyCycleId && change.xKey === undefined ? { xKey: undefined } : {}) }
  void loadComparison(kind)
}
async function changeIndicator(dimension: ProjectReportDimension, key: string) {
  peopleOpen.value = false
  peopleSelection.value = null
  indicators.value[dimension] = key
  const currentGeneration = generation
  if (dimension === 'department') {
    for (const comparisonDimension of comparisonDimensions.value) {
      if (comparisonDimension === 'department') continue
      requestIds[comparisonDimension]++
      delete reports.value[comparisonDimension]
      loadingDimensions.value[comparisonDimension] = false
    }
  }
  await loadDimension(dimension, true)
  if (dimension !== 'department' || currentGeneration !== generation || reports.value.department?.indicatorKey !== key) return
  await Promise.all(comparisonDimensions.value.filter(value => value !== 'department').map(loadComparisonDimension))
}
async function loadComparisonDimension(dimension: 'team' | 'department' | 'sequence') {
  emit('compare')
  if (!comparisonDimensions.value.includes(dimension)) comparisonDimensions.value.push(dimension)
  comparisonDimensionError.value = ''
  if (reports.value[dimension] && reports.value[dimension]?.indicatorKey === reports.value.department?.indicatorKey) return
  const currentGeneration = generation
  comparisonDimensionLoading.value = true
  indicators.value[dimension] = reports.value.department?.indicatorKey
  await loadDimension(dimension)
  if (currentGeneration !== generation) return
  comparisonDimensionLoading.value = false
  comparisonDimensionError.value = errors.value[dimension] || ''
}
watch([reportScope, () => reportStore.cacheVersion, filterKey, () => props.provider, () => props.selfFinalProvider, () => props.comparisonProvider, () => props.peopleProvider, () => props.cacheScope], ([scope, cacheVersion, key], [previousScope, previousCacheVersion, previousKey]) => {
  const sameScope = scope === previousScope && cacheVersion === previousCacheVersion
  if (!sameScope) filterSpace.value = null
  else if (props.preserveFilterHeight && key !== previousKey && reportScopeReady.value) filterSpace.value ??= measureFilterSpace()
  generation++
  if (!reportScopeReady.value) readyReportScope.value = ''
  peopleOpen.value = false
  peopleSelection.value = null
  for (const dimension of Object.keys(requestIds) as ProjectReportDimension[]) requestIds[dimension]++
  for (const kind of Object.keys(comparisonIds) as ProjectReportComparisonKind[]) comparisonIds[kind]++
  reports.value = {}
  firstReportSettled.value = false
  indicators.value = {}
  loadingDimensions.value = {}
  errors.value = {}
  comparisons.value = {}
  comparisonDimensions.value = []
  comparisonQueries.value = {}
  comparisonLoading.value = {}
  comparisonErrors.value = {}
  comparisonDimensionLoading.value = false
  comparisonDimensionError.value = ''
  collapsed.value = false
  activeKey.value = 'overview'
  void loadDimension('department')
}, { immediate: true })
function ensureSection(key: string) {
  if (props.cacheScope && !firstReportSettled.value && key !== 'department') return
  if (isDimension(key) && !reports.value[key] && !loadingDimensions.value[key] && !errors.value[key]) void loadDimension(key)
  if (isComparison(key) && !comparisons.value[key] && !comparisonLoading.value[key] && !comparisonErrors.value[key]) void loadComparison(key)
}
watch(activeKey, ensureSection)
watch(visibleKeys, keys => keys.forEach(ensureSection))
watch(firstReportSettled, settled => {
  if (!settled || !props.cacheScope) return
  ensureSection(activeKey.value)
  visibleKeys.value.forEach(ensureSection)
})
watch(collapsed, () => void refresh())
onBeforeUnmount(() => {
  generation++
  peopleOpen.value = false
  peopleSelection.value = null
  for (const dimension of Object.keys(requestIds) as ProjectReportDimension[]) requestIds[dimension]++
  for (const kind of Object.keys(comparisonIds) as ProjectReportComparisonKind[]) comparisonIds[kind]++
})
</script>

<style scoped>
.project-report-root { --report-sticky-offset: var(--performance-header-back-width); --report-sticky-top: calc(var(--report-sticky-offset) - var(--report-scroll-padding, 0rem)); min-width: 0; margin-bottom: var(--spacing-5); }
.report-surface { padding: 0 var(--spacing-5) var(--spacing-5); }
.report-surface.surface-card--embedded { padding: 0; border-radius: 0; box-shadow: none; }
.report-surface--filter-loading { min-block-size: var(--performance-report-filter-height); overflow-anchor: none; }
.report-wrapper { position: relative; min-width: 0; }
.report-top-spacer { position: sticky; top: calc(var(--ui-dialog-fullscreen-header-height) - var(--report-scroll-padding, 0rem)); z-index: calc(var(--performance-member-sticky-mask-z-index) - 9); height: var(--spacing-5); background: var(--color-bg-card); }
.report-layout { display: flex; align-items: flex-start; min-width: 0; }
.report-layout--pending, .report-layout--stable .report-placeholder--idle { visibility: hidden; }
.report-entry-loading { position: absolute; inset: 0 0 auto; min-block-size: min(var(--performance-report-entry-loading-height), 60dvh); }
.report-entry-loading--filter { inset-block-start: var(--performance-report-filter-center); min-block-size: var(--performance-loading-size); transform: translateY(-50%); background: transparent; }
.report-overview-pending { margin-block: 1em; }
.report-overview-pending, .report-placeholder--loading { position: relative; }
.report-overview-pending::before, .report-placeholder--loading::before { content: '\00a0'; }
.report-overview-pending > .performance-loading, .report-placeholder--loading > .performance-loading { position: absolute; inset: 0; }
.report-comparison-loading { margin-block: var(--spacing-3); }
.report-placeholder.report-placeholder--loading { background: var(--color-bg-card); }
.report-contents { display: flex; flex: 1 1 0%; min-width: 0; flex-direction: column; margin-right: calc(var(--spacing-7) + var(--spacing-1)); }
.directory-collapsed .report-contents { margin-right: 0; }
.report-primary-heading { position: sticky; top: var(--report-sticky-top); z-index: calc(var(--performance-member-sticky-mask-z-index) - 9); box-sizing: border-box; height: calc(var(--spacing-6) * 2); flex: 0 0 calc(var(--spacing-6) * 2); margin: 0; padding: 0 0 var(--spacing-4); background: var(--color-bg-card); font-size: var(--performance-page-title-size); font-weight: var(--performance-page-title-weight); line-height: var(--spacing-7); }
.project-report-root:not([data-report-scroll]) .report-top-spacer, .project-report-root:not([data-report-scroll]) .report-primary-heading { position: relative; top: auto; }
.report-primary-heading span { display: block; max-width: calc(100% - var(--performance-calibration-empty-size)); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.report-section { margin-bottom: var(--spacing-8); min-width: 0; }
.report-section:last-child { margin-bottom: 0; }
.report-filter-overlay { position: absolute; inset: var(--spacing-5) calc(var(--spacing-8) * 6 - var(--spacing-5) / 4) 0 var(--performance-calibration-empty-size); z-index: var(--performance-member-sticky-mask-z-index); padding-right: var(--ui-control-border-width); pointer-events: none; }
.directory-collapsed .report-filter-overlay { right: var(--spacing-5); }
.report-sticky-filter { position: sticky; top: var(--report-sticky-top); display: flex; justify-content: flex-end; height: var(--spacing-7); pointer-events: none; }
.report-filter-control { pointer-events: auto; }
.report-state { padding: var(--spacing-6) 0; color: var(--color-text-tertiary); text-align: center; }
.report-state button { padding: var(--radius-md) var(--spacing-3); border: var(--ui-control-border-width) solid var(--color-border-strong); border-radius: var(--radius-md); background: var(--color-bg-card); color: var(--color-primary); cursor: pointer; }
.report-placeholder { display: flex; flex-direction: column; justify-content: center; gap: var(--spacing-2); margin: 0; padding: var(--spacing-7) var(--spacing-5); background: var(--color-bg-subtle); border-radius: var(--radius-md); color: var(--color-text-tertiary); font-size: var(--font-size-md); }
</style>
