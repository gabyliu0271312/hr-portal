<template>
  <div class="reference-detail">
    <PerformanceReviewEvaluationDrawer
      v-if="readTaskId"
      :key="`${readTaskId}:${pageEpoch}`"
      :model-value="true"
      :task-id="readTaskId"
      :active-tab="tab"
      reference-page
      @update:active-tab="selectTab"
    />
    <template v-else-if="loading || (detail && source)">
      <PerformanceReferenceCyclePicker
        v-if="detail && source"
        :model-value="openingId"
        :title="detail.cycle_name"
        :cycles="cycles ?? []"
        :loading="cyclesLoading"
        :failed="cyclesFailed"
        @open="loadCycles"
        @update:model-value="selectCycle"
      />
      <div v-else class="reference-detail__cycle-space" aria-hidden="true" />
      <div class="reference-detail__frame">
        <UiSurface class="reference-detail__headline" :class="{ 'reference-detail__headline--loading': !detail }" :aria-hidden="!detail || undefined" radius="all" padding="0" min-width="0">
          <template v-if="detail">
            <header class="reference-detail__person">
              <PerformanceReviewPersonHeader :person="detail.person" reference />
            </header>
            <PerformanceLineTabs class="reference-detail__tabs" :model-value="detail.active_tab" :tabs="detail.tabs" flush @update:model-value="selectTab" />
          </template>
        </UiSurface>
        <div class="reference-detail__body">
          <PerformanceReferenceDetailHistory v-if="!loading && source && detail?.section.kind === 'more_reference'" class="reference-detail__surface" :title="detail.section.title" :source="source" :records="detail.section.records" :ongoing-records="detail.section.ongoing_records" />
          <UiSurface v-else class="reference-detail__surface" :class="{ 'reference-detail__entry-loading': loading && !detail }" radius="all" min-width="0">
            <PerformanceLoadingIndicator v-if="loading && !detail" label="正在加载绩效详情" />
            <div v-else-if="loading" role="status">正在加载绩效详情…</div>
            <PerformanceReferenceContent v-else-if="detail?.section.kind === 'stage'" :key="detail.section.tab.key" :reference="detail.section.tab" show-title />
          </UiSurface>
        </div>
      </div>
    </template>
    <UiSurface v-else radius="all" min-width="0">
      <div v-if="error" role="alert">{{ error }} <UiButton v-if="retry" variant="link" @click="load()">重试</UiButton></div>
    </UiSurface>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPerformanceReferenceCycles, getPerformanceReferenceDetail, performanceReferenceDetailLocation, type PerformanceReferenceCycle, type PerformanceReferenceDetail, type PerformanceReferenceSource } from '@/api/performanceReferenceDetail'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import PerformanceReviewPersonHeader from '@/components/performance/PerformanceReviewPersonHeader.vue'
import PerformanceReferenceContent from '@/components/performance/PerformanceReferenceContent.vue'
import PerformanceReferenceCyclePicker from '@/components/performance/PerformanceReferenceCyclePicker.vue'
import PerformanceReferenceDetailHistory from '@/components/performance/PerformanceReferenceDetailHistory.vue'
import PerformanceReviewEvaluationDrawer from '@/components/performance/PerformanceReviewEvaluationDrawer.vue'

const route = useRoute()
const router = useRouter()
const routeString = (value: unknown) => typeof value === 'string' ? value : ''
const validId = (value: string) => /^[1-9]\d{0,18}$/.test(value)
const readTaskId = computed(() => {
  const query = route.query
  if (['opening_id', 'ongoing', 'team_cycle_id', 'task_id', 'source_project_id', 'source_member_id', 'source_management_role'].some(key => key in query)) return ''
  const id = routeString(query.read_task_id)
  return validId(id) ? id : ''
})
const source = computed<PerformanceReferenceSource | null>(() => {
  const query = route.query
  if ('read_task_id' in query) return null
  if ('source_project_id' in query || 'source_member_id' in query || 'source_management_role' in query || 'team_cycle_id' in query) {
    const projectId = routeString(query.source_project_id)
    const memberId = routeString(query.source_member_id)
    const role = query.source_management_role
    if ('task_id' in query || !validId(projectId) || !validId(memberId)) return null
    if ('team_cycle_id' in query) {
      const teamCycleId = routeString(query.team_cycle_id)
      if ('source_management_role' in query || !validId(teamCycleId)) return null
      return { project_id: projectId, member_id: memberId, team_cycle_id: teamCycleId }
    }
    if (role !== 'hrbp' && role !== 'project_admin') return null
    return { project_id: projectId, member_id: memberId, management_role: role }
  }
  const taskId = routeString(query.task_id)
  return validId(taskId) ? taskId : null
})
const sourceKey = computed(() => JSON.stringify(source.value))
const openingId = computed(() => {
  if ('ongoing' in route.query) {
    return route.query.ongoing === '1' && source.value && typeof source.value === 'object' && !('opening_id' in route.query) ? 'ongoing' : ''
  }
  const id = routeString(route.query.opening_id)
  return validId(id) ? id : ''
})
const tab = computed(() => routeString(route.query.tab))
const pageEpoch = ref(0)
const detail = ref<PerformanceReferenceDetail | null>(null)
const loading = ref(true)
const error = ref('')
const retry = ref(false)
const cycles = ref<PerformanceReferenceCycle[] | null>(null)
const cyclesLoading = ref(false)
const cyclesFailed = ref(false)
const deniedMessage = '该绩效详情不可查看'
let scope = ''
let previousOpening = ''
let request = 0
let cycleRequest = 0

function isDenied(response: unknown) {
  const status = (response as { response?: { status?: number } })?.response?.status
  return status === 403 || status === 404 || status === 422
}

function clearCycles() {
  ++cycleRequest
  cycles.value = null
  cyclesLoading.value = false
  cyclesFailed.value = false
}

async function load() {
  const current = ++request
  const nextScope = `${employeeSwitchEpoch.value}:${sourceKey.value}`
  if (scope !== nextScope) clearCycles()
  if (scope !== nextScope || previousOpening !== openingId.value) detail.value = null
  scope = nextScope
  previousOpening = openingId.value
  error.value = ''
  retry.value = false
  if (readTaskId.value) {
    loading.value = false
    return
  }
  if (!source.value || !openingId.value) {
    clearCycles()
    loading.value = false
    error.value = deniedMessage
    return
  }
  loading.value = true
  try {
    const result = await getPerformanceReferenceDetail(source.value, openingId.value, tab.value || undefined)
    if (current === request) detail.value = result
  } catch (response) {
    if (current !== request) return
    detail.value = null
    clearCycles()
    retry.value = !isDenied(response)
    error.value = retry.value ? '绩效详情加载失败' : deniedMessage
  } finally {
    if (current === request) loading.value = false
  }
}

async function loadCycles() {
  if (!source.value || !detail.value || cycles.value || cyclesLoading.value) return
  const current = ++cycleRequest
  cyclesLoading.value = true
  cyclesFailed.value = false
  try {
    const records = await getPerformanceReferenceCycles(source.value)
    if (current === cycleRequest) cycles.value = records.filter(({ opening_id }) =>
      (typeof opening_id === 'string' || Number.isSafeInteger(opening_id)) && validId(String(opening_id)),
    )
  } catch (response) {
    if (current !== cycleRequest) return
    if (isDenied(response)) {
      ++request
      clearCycles()
      detail.value = null
      loading.value = false
      error.value = deniedMessage
    } else {
      cyclesFailed.value = true
    }
  } finally {
    if (current === cycleRequest) cyclesLoading.value = false
  }
}

function selectCycle(id: string) {
  if (!source.value || id === openingId.value || !cycles.value?.some(cycle => String(cycle.opening_id) === id)) return
  void router.push(performanceReferenceDetailLocation(source.value, id))
}

function selectTab(key: string) {
  if (key !== tab.value) void router.replace({ query: { ...route.query, tab: key } })
}

function onPageShow(event: PageTransitionEvent) {
  if (event.persisted) {
    if (readTaskId.value) ++pageEpoch.value
    detail.value = null
    clearCycles()
    void load()
  }
}
watch([sourceKey, openingId, readTaskId, tab, employeeSwitchEpoch], load, { immediate: true, flush: 'sync' })
onMounted(() => window.addEventListener('pageshow', onPageShow))
onBeforeUnmount(() => {
  ++request
  ++cycleRequest
  window.removeEventListener('pageshow', onPageShow)
})
</script>

<style scoped>
.reference-detail { width: calc(100% - 2 * var(--spacing-4)); max-width: var(--performance-review-content-max-width); height: 100%; box-sizing: border-box; align-self: flex-start; margin-inline: auto; padding-top: var(--spacing-5); }
.reference-detail__frame { display: flex; flex-direction: column; min-height: calc(100% - var(--layout-topbar-height)); box-sizing: border-box; padding-bottom: var(--spacing-3); }
.reference-detail__cycle-space { block-size: calc(var(--page-title-line-height) + var(--spacing-4)); }
.reference-detail__headline { position: sticky; top: 0; z-index: var(--performance-reference-header-z-index); }
.reference-detail__headline--loading { min-block-size: calc(var(--performance-reference-person-height) + var(--ui-tabs-line-height) + 3 * var(--spacing-3)); }
.reference-detail__person { display: flex; box-sizing: border-box; min-height: var(--performance-reference-person-height); padding: var(--spacing-5) var(--spacing-3) var(--spacing-1); }
.reference-detail__tabs { padding: var(--spacing-3) var(--spacing-3) 0; }
.reference-detail__tabs :deep(.line-tabs-holder) { padding-top: 0; background: transparent; }
.reference-detail__tabs :deep(.line-tabs-overflow) { flex-wrap: nowrap; overflow: auto hidden; margin-bottom: 0; scrollbar-width: none; }
.reference-detail__tabs :deep(.line-tabs-item) { flex: none; }
.reference-detail__tabs :deep(.line-tab) { display: flex; padding-block: var(--spacing-3); }
.reference-detail__tabs :deep(.line-tab.active) { color: var(--color-primary-hover); }
.reference-detail__tabs :deep(.line-tabs-ink) { top: auto; height: var(--performance-reference-tabs-ink-height); background: var(--color-primary-hover); }
.reference-detail__tabs :deep(.line-tabs-divider) { top: auto; }
.reference-detail__tabs :deep(.line-tabs-content) { display: none; }
.reference-detail__body { display: flex; flex: 1 0 auto; flex-direction: column; margin-top: var(--spacing-3); }
.reference-detail__surface { flex: 1 0 auto; }
.reference-detail :deep(.performance-review-evaluation-drawer__tab-content) { padding-inline: 0; }
.reference-detail__entry-loading { display: grid; }
.reference-detail__entry-loading > .performance-loading { background: transparent; }
</style>
