import type { PerformanceMemberFilterPreset, PerformanceMemberFilters, projectManagementApi } from '@/api/performance'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'

export type PerformanceFilterValues = Record<string, string[]>

export type PerformanceFilterField =
  | {
      key: string
      label: string
      type: 'select'
      options: PerformanceSearchSelectOption[]
      multiple?: boolean
      placeholder?: string
      selectionStyle?: 'tags' | 'plain'
      autoHeight?: boolean
    }
  | {
      key: string
      label: string
      type: 'person'
      options?: PerformanceSearchSelectOption[]
      loadOptions?: (keyword: string) => Promise<PerformanceSearchSelectOption[]>
      multiple?: boolean
      placeholder?: string
      emptyText?: string
      loadingText?: string
      autoHeight?: boolean
    }

export type PerformanceFilterOptionsProvider = (key?: string, keyword?: string) => ReturnType<typeof projectManagementApi.cycleMemberFilterOptions>

export interface PerformanceFilterPresetProvider {
  list: () => Promise<{ items: PerformanceMemberFilterPreset[] }>
  save: (name: string, filters: PerformanceMemberFilters) => Promise<PerformanceMemberFilterPreset>
  remove: (id: number) => Promise<unknown>
}
