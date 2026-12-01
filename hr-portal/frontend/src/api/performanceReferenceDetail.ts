import { api } from './client'
import type { PerformanceReferenceTab, SelfSummaryProfileField } from './performance'

export interface HistoricalPerformanceRecord {
  opening_id: string
  cycle_name: string
  start_at: string
  end_at: string
  ratings: Array<{ name: string; value: string }>
  status_label?: string
}

export interface PerformanceReferenceDetail {
  person: { display_name: string; profile_fields: SelfSummaryProfileField[] }
  cycle_name: string
  tabs: Array<{ key: string; label: string }>
  active_tab: string
  section: { kind: 'stage'; tab: PerformanceReferenceTab }
    | { kind: 'more_reference'; title: string; records: HistoricalPerformanceRecord[] }
}

export async function getPerformanceReferenceDetail(taskId: string, openingId: string, tab?: string) {
  const { data } = await api.get<PerformanceReferenceDetail>(
    `/performance/tasks/${encodeURIComponent(taskId)}/performance-reference/${encodeURIComponent(openingId)}`,
    { params: tab ? { tab } : undefined },
  )
  return data
}

export function performanceReferenceDetailLocation(taskId: string | number, openingId: string | number) {
  return { name: 'PerformanceReferenceDetail', query: { task_id: String(taskId), opening_id: String(openingId) } }
}
