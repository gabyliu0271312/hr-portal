import { ref } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { api, getToken } from './client'
import type { PerformanceFilterCondition, PerformanceManagerStandard } from '@/components/performance/performanceFieldSettings'

const path = '/performance/system-settings/fields'

export async function getPerformanceManagerStandard(): Promise<PerformanceManagerStandard> {
  return (await api.get(`${path}/manager-standard`)).data
}

export async function savePerformanceManagerStandard(value: PerformanceManagerStandard): Promise<PerformanceManagerStandard> {
  return (await api.put(`${path}/manager-standard`, value)).data
}

export async function getPerformanceEmployeeTypes(): Promise<{ value: string; label: string }[]> {
  return (await api.get(`${path}/employee-types`)).data
}

export type PerformanceFilterConditionUpdate = Pick<PerformanceFilterCondition, 'filter_key' | 'default'>

const filterConditionsScope = () => JSON.stringify([getToken('performance'), employeeSwitchEpoch.value])
export const performanceFilterConditionsRevision = ref(0)
let filterConditionsCache: { scope: string; expiresAt: number; items: PerformanceFilterCondition[] } | undefined
let filterConditionsRequest: { scope: string; promise: Promise<PerformanceFilterCondition[]> } | undefined

export async function getPerformanceFilterConditions(): Promise<PerformanceFilterCondition[]> {
  const scope = filterConditionsScope()
  if (filterConditionsCache?.scope === scope && filterConditionsCache.expiresAt > Date.now()) return filterConditionsCache.items
  if (filterConditionsRequest?.scope === scope) return filterConditionsRequest.promise
  const promise = api.get(`${path}/filter-conditions`, { suppressErrorToast: true }).then(({ data }) => {
    if (filterConditionsRequest?.promise === promise && scope === filterConditionsScope()) {
      filterConditionsCache = { scope, expiresAt: Date.now() + 30_000, items: data.filter_conditions }
    }
    return data.filter_conditions
  }).finally(() => {
    if (filterConditionsRequest?.promise === promise) filterConditionsRequest = undefined
  })
  filterConditionsRequest = { scope, promise }
  return promise
}

export async function savePerformanceFilterConditions(items: PerformanceFilterConditionUpdate[]): Promise<PerformanceFilterCondition[]> {
  const scope = filterConditionsScope()
  const result = (await api.put(`${path}/filter-conditions`, { filter_conditions: items })).data.filter_conditions
  if (scope === filterConditionsScope()) {
    filterConditionsRequest = undefined
    filterConditionsCache = { scope, expiresAt: Date.now() + 30_000, items: result }
    performanceFilterConditionsRevision.value++
  }
  return result
}

export interface PerformanceDetailFieldOptionDto {
  id: string
  name: string
  preview_name: string
  disabled: boolean
}

export async function getPerformanceDetailFieldOptions(): Promise<PerformanceDetailFieldOptionDto[]> {
  return (await api.get(`${path}/detail-field-options`)).data.options
}

export async function getPerformanceDetailVisibleFields(): Promise<string[]> {
  return (await api.get(`${path}/detail-visible-fields`)).data.field
}

export async function savePerformanceDetailVisibleFields(field: string[]): Promise<string[]> {
  return (await api.put(`${path}/detail-visible-fields`, { field })).data.field
}
