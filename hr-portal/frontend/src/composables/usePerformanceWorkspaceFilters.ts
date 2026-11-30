import { computed, ref, watch, type WatchSource } from 'vue'
import type { PerformanceMemberFilters } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'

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
