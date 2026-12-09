import { computed, shallowRef, watch, type Ref } from 'vue'
import { performanceAuthRuleApi, type PerformanceAuthRuleOptions, type PerformanceHrbpOrganizationNode } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'

export function usePerformanceAuthorizationRuleOptions(enabled: Readonly<Ref<boolean>>) {
  const options = shallowRef<PerformanceAuthRuleOptions>()
  let requestedEpoch: number | undefined
  watch([enabled, employeeSwitchEpoch], async ([needed, epoch]) => {
    if (requestedEpoch === epoch) return
    options.value = undefined
    if (!needed) return
    requestedEpoch = epoch
    const result = await performanceAuthRuleApi.options({ suppressErrorToast: true }).catch(() => undefined)
    if (employeeSwitchEpoch.value === epoch) options.value = result
  }, { immediate: true })

  return computed(() => {
    const departments = new Map<string, string>()
    function visit(nodes: PerformanceHrbpOrganizationNode[]) {
      for (const node of nodes) {
        departments.set(node.value, node.label)
        visit(node.children ?? [])
      }
    }
    visit(options.value?.organization_tree ?? [])
    return {
      departments,
      fields: new Map(options.value?.fields.map(field => [field.key, field.label])),
      people: new Map(options.value?.people.map(person => [person.value, person])),
    }
  })
}

export type AuthorizationRuleOptions = ReturnType<typeof usePerformanceAuthorizationRuleOptions>['value']
