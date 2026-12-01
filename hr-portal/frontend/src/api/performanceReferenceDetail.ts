import { api } from './client'
import type { PerformanceReferenceRecord, PerformanceReferenceTab, SelfSummaryProfileField } from './performance'

export interface PerformanceReferenceDetail {
  person: { display_name: string; profile_fields: SelfSummaryProfileField[] }
  cycle_name: string
  tabs: Array<{ key: string; label: string }>
  active_tab: string
  section: { kind: 'stage'; tab: PerformanceReferenceTab }
    | { kind: 'more_reference'; title: string; records: PerformanceReferenceRecord[] }
}

export async function getPerformanceReferenceDetail(taskId: string, openingId: string, tab?: string) {
  const { data } = await api.get<PerformanceReferenceDetail>(
    `/performance/tasks/${encodeURIComponent(taskId)}/performance-reference/${encodeURIComponent(openingId)}`,
    { params: tab ? { tab } : undefined },
  )
  return data
}

export type PerformanceReferenceCycle = Pick<PerformanceReferenceRecord, 'opening_id' | 'cycle_name' | 'start_at' | 'end_at' | 'status_label'>

export async function getPerformanceReferenceCycles(taskId: string) {
  const { data } = await api.get<{ records: PerformanceReferenceCycle[] }>(
    `/performance/tasks/${encodeURIComponent(taskId)}/performance-reference`,
  )
  return data.records
}

export function performanceReferenceDetailLocation(taskId: string | number, openingId: string | number) {
  return { name: 'PerformanceReferenceDetail', query: { task_id: String(taskId), opening_id: String(openingId) } }
}
