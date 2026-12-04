import { computed, inject, provide, ref, shallowRef, watch, type InjectionKey, type WatchSource } from 'vue'
import { getActivePinia } from 'pinia'
import type { PerformanceMemberFilters } from '@/api/performance'
import { getPerformanceFilterConditions, performanceFilterConditionsRevision } from '@/api/performanceFieldSettings'
import type { PerformanceFilterOptionsProvider } from '@/components/performance/performanceFilterTypes'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'

type Prepared<T> = { status: 'idle' | 'loading' | 'denied' | 'error' } | { status: 'ready'; value: T }

function prepareFilterResource<T>(source: WatchSource<string | null>, load: (key: string) => Promise<T>) {
  const state = shallowRef<Prepared<T>>({ status: 'idle' })
  const retry = ref(0)
  watch([source, retry], async ([key], _, onCleanup) => {
    state.value = { status: key == null ? 'idle' : 'loading' }
    if (key == null) return
    let current = true
    onCleanup(() => { current = false })
    try {
      const value = await load(key)
      if (current) state.value = { status: 'ready', value }
    } catch (error: any) {
      if (current) state.value = { status: [401, 403].includes(error?.response?.status) ? 'denied' : 'error' }
    }
  }, { immediate: true })
  return { state, retry: () => { if (state.value.status === 'error') retry.value++ } }
}

const filterPreparationKey: InjectionKey<ReturnType<typeof createFilterPreparation>> = Symbol('performanceFilterPreparation')
const overviewPreparationKey: InjectionKey<ReturnType<typeof createFilterPreparation>> = Symbol('performanceOverviewPreparation')

function createFilterPreparation(scope: () => string | null, provider: () => PerformanceFilterOptionsProvider | undefined, withSettings: boolean, cacheFields: boolean, quietCandidates: boolean) {
  const pinia = getActivePinia()
  const context = pinia && usePerformanceProjectContextStore(pinia)
  const enabled = () => Boolean(scope() && provider())
  const settings = prepareFilterResource(() => withSettings && enabled() ? `${employeeSwitchEpoch.value}:${performanceFilterConditionsRevision.value}` : null, getPerformanceFilterConditions)
  const fieldScope = () => enabled()
    ? JSON.stringify([scope(), employeeSwitchEpoch.value, context?.teamReviewVersion, cacheFields ? context?.cacheVersion : null])
    : null
  const fields = prepareFilterResource(fieldScope, key => {
    const load = async () => {
      const result = await provider()!()
      if (!Array.isArray(result?.fields)) throw new Error('Invalid filter fields')
      return result.fields
    }
    return cacheFields && context ? context.loadTeamReview(['filter-fields', key], load) : load()
  })
  const defaults = computed(() => {
    if (!withSettings) return []
    const state = settings.state.value
    return state.status === 'ready' && Array.isArray(state.value) ? state.value : null
  })
  return { provider, fields: fields.state, defaults, retryFields: fields.retry, quietCandidates }
}

export function providePerformanceFilterPreparation(scope: () => string | null, provider: () => PerformanceFilterOptionsProvider | undefined, withSettings = true, { cacheFields = false, quietCandidates = false } = {}) {
  const preparation = createFilterPreparation(scope, provider, withSettings, cacheFields, quietCandidates)
  provide(withSettings ? filterPreparationKey : overviewPreparationKey, preparation)
  return preparation
}

export function usePerformanceFilterPreparation(provider: () => PerformanceFilterOptionsProvider | undefined) {
  const preparation = inject(filterPreparationKey, null)
  const overview = inject(overviewPreparationKey, null)
  return computed(() => {
    const selected = provider()
    if (!selected) return null
    if (overview?.provider() === selected) return overview
    return preparation?.provider() === selected ? preparation : null
  })
}

export function performanceFiltersKey(filters?: PerformanceMemberFilters) {
  return JSON.stringify({ logic: filters?.logic || 'and', conditions: (filters?.conditions || []).map(condition => ({ key: condition.key, op: condition.op, values: [...condition.values].sort() })).sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b))) })
}

export function usePerformanceWorkspaceFilters(scope: WatchSource<unknown>) {
  const analysisFilters = ref<PerformanceMemberFilters>({ logic: 'and', conditions: [] })
  const overviewFilters = ref<PerformanceMemberFilters>({ logic: 'and', conditions: [] })
  function resetFilters() {
    analysisFilters.value = { logic: 'and', conditions: [] }
    overviewFilters.value = { logic: 'and', conditions: [] }
  }
  watch([scope, employeeSwitchEpoch], resetFilters, { flush: 'sync' })
  return { analysisFilters, overviewFilters, analysisFiltersKey: computed(() => performanceFiltersKey(analysisFilters.value)), overviewFiltersKey: computed(() => performanceFiltersKey(overviewFilters.value)), resetFilters }
}
