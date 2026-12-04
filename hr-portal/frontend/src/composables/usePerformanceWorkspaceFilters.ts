import { computed, inject, provide, ref, shallowRef, watch, type InjectionKey, type WatchSource } from 'vue'
import { getActivePinia } from 'pinia'
import type { PerformanceMemberFilterField, PerformanceMemberFilters } from '@/api/performance'
import { getPerformanceFilterConditions, performanceFilterConditionsRevision } from '@/api/performanceFieldSettings'
import type { PerformanceFilterOptionsProvider } from '@/components/performance/performanceFilterTypes'
import type { PerformanceFilterCondition } from '@/components/performance/performanceFieldSettings'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'

type Prepared<T> = { status: 'loading' | 'denied' | 'error' } | { status: 'ready'; value: T }

function prepareFilterResource<T>(source: WatchSource<unknown>, load: () => Promise<T>) {
  const state = shallowRef<Prepared<T>>({ status: 'loading' })
  const retry = ref(0)
  watch([source, retry], async ([key], _, onCleanup) => {
    state.value = { status: 'loading' }
    if (key == null) return
    let current = true
    onCleanup(() => { current = false })
    try {
      const value = await load()
      if (current) state.value = { status: 'ready', value }
    } catch (error: any) {
      if (current) state.value = { status: [401, 403].includes(error?.response?.status) ? 'denied' : 'error' }
    }
  }, { immediate: true })
  return { state, retry: () => { if (state.value.status === 'error') retry.value++ } }
}

export type PerformanceFilterPreparation = {
  fields: PerformanceMemberFilterField[]
  settings: PerformanceFilterCondition[]
}

export type PerformanceFilterPreparationState = Prepared<PerformanceFilterPreparation>
const filterPreparationKey: InjectionKey<ReturnType<typeof createFilterPreparation>> = Symbol('performanceFilterPreparation')
const overviewPreparationKey: InjectionKey<ReturnType<typeof createFilterPreparation>> = Symbol('performanceOverviewPreparation')

function createFilterPreparation(scope: () => string | null, provider: () => PerformanceFilterOptionsProvider | undefined, withSettings: boolean) {
  const pinia = getActivePinia()
  const context = pinia && usePerformanceProjectContextStore(pinia)
  const enabled = () => Boolean(scope() && provider())
  const settings = prepareFilterResource(() => withSettings && enabled() ? `${employeeSwitchEpoch.value}:${performanceFilterConditionsRevision.value}` : null, async () => {
    const items = await getPerformanceFilterConditions()
    if (!Array.isArray(items)) throw new Error('Invalid filter settings')
    return items
  })
  const fields = prepareFilterResource(() => enabled() ? JSON.stringify([scope(), employeeSwitchEpoch.value, context?.teamReviewVersion]) : null, async () => {
    const result = await provider()!()
    if (!Array.isArray(result?.fields)) throw new Error('Invalid filter fields')
    return result.fields
  })
  const state = computed<PerformanceFilterPreparationState>(() => {
    const schema = fields.state.value, defaults = settings.state.value
    if (!withSettings) return schema.status === 'ready' ? { status: 'ready', value: { fields: schema.value, settings: [] } } : schema
    if (schema.status === 'ready' && defaults.status === 'ready') return { status: 'ready', value: { fields: schema.value, settings: defaults.value } }
    if (schema.status === 'denied' || defaults.status === 'denied') return { status: 'denied' }
    return { status: schema.status === 'error' || defaults.status === 'error' ? 'error' : 'loading' }
  })
  return { provider, state, retry: () => { fields.retry(); settings.retry() } }
}

export function providePerformanceFilterPreparation(scope: () => string | null, provider: () => PerformanceFilterOptionsProvider | undefined, withSettings = true) {
  const preparation = createFilterPreparation(scope, provider, withSettings)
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
