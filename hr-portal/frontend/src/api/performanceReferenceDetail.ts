import { api } from './client'
import type { PersonAvatarFields } from '@/components/ui/personAvatar'
import type { PerformanceManagementReferenceSource, PerformanceOngoingReferenceRecord, PerformanceReferenceRecord, PerformanceReferenceTab, SelfSummaryProfileField } from './performance'

export type PerformanceReferenceSource = string | number | PerformanceManagementReferenceSource

function referenceEndpoint(source: PerformanceReferenceSource) {
  const encode = encodeURIComponent
  return typeof source === 'object'
    ? `/performance/projects/${encode(source.project_id)}/members/${encode(source.member_id)}/performance-reference`
    : `/performance/tasks/${encode(source)}/performance-reference`
}

function managementParams(source: PerformanceReferenceSource) {
  if (typeof source !== 'object') return undefined
  return 'team_cycle_id' in source ? { team_cycle_id: source.team_cycle_id } : { management_role: source.management_role }
}

export async function getManagementPerformanceReference(source: PerformanceManagementReferenceSource) {
  const { data } = await api.get<{ records: PerformanceReferenceRecord[]; ongoing_records?: PerformanceOngoingReferenceRecord[] }>(referenceEndpoint(source), { params: managementParams(source) })
  return data
}

export interface PerformanceReferenceDetail {
  person: PersonAvatarFields & { display_name: string; profile_fields: SelfSummaryProfileField[] }
  cycle_name: string
  tabs: Array<{ key: string; label: string }>
  active_tab: string
  section: { kind: 'stage'; tab: PerformanceReferenceTab }
    | { kind: 'more_reference'; title: string; records: PerformanceReferenceRecord[]; ongoing_records?: PerformanceOngoingReferenceRecord[] }
}

export async function getPerformanceReferenceDetail(source: PerformanceReferenceSource, openingId: string, tab?: string) {
  const { data } = await api.get<PerformanceReferenceDetail>(
    `${referenceEndpoint(source)}/${encodeURIComponent(openingId)}`,
    { params: { ...managementParams(source), ...(tab ? { tab } : {}) } },
  )
  return data
}

export type PerformanceReferenceCycle = Pick<PerformanceReferenceRecord, 'opening_id' | 'cycle_name' | 'start_at' | 'end_at' | 'status_label'>

export async function getPerformanceReferenceCycles(source: PerformanceReferenceSource) {
  const { data } = await api.get<{ records: PerformanceReferenceCycle[] }>(referenceEndpoint(source), { params: managementParams(source) })
  return data.records
}

export function performanceReferenceReadLocation(taskId: string) {
  return { name: 'PerformanceReferenceDetail', query: { read_task_id: taskId } }
}

export function performanceReferenceDetailLocation(source: PerformanceReferenceSource, openingId: string | number) {
  const query = typeof source === 'object'
    ? { source_project_id: source.project_id, source_member_id: source.member_id, ...('team_cycle_id' in source ? { team_cycle_id: source.team_cycle_id } : { source_management_role: source.management_role }) }
    : { task_id: String(source) }
  const target = openingId === 'ongoing' ? { ongoing: '1' } : { opening_id: String(openingId) }
  return { name: 'PerformanceReferenceDetail', query: { ...query, ...target } }
}
