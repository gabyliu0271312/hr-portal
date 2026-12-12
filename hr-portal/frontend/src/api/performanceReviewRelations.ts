import { api } from './client'

export type ReviewRelationFilters = { project?: string; member?: string; manager?: string }
export type ReviewRelationOption = { value: string; label: string }
export type ReviewRelationOptions = { projects: ReviewRelationOption[]; members: ReviewRelationOption[]; managers: ReviewRelationOption[] }
export type ReviewRelation = {
  id: string
  project_name_zh: string | null
  project_name_en: string | null
  member_name: string
  member_employee_no: string
  member_role: string | null
  member_avatar_url?: string | null
  member_avatar_fallback_text?: string | null
  manager_name: string
  manager_employee_no: string
  manager_role: string | null
  manager_avatar_url?: string | null
  manager_avatar_fallback_text?: string | null
}
export type ReviewRelationLog = { id: string; filename: string; imported_by: string; imported_at: string; result: string }
type Page<T> = { items: T[]; total: number }
export type ReviewRelationPage = Page<ReviewRelation> & { options: ReviewRelationOptions; can_import: boolean }

const path = (cycleId: number) => `/performance/cycles/${cycleId}/review-relations`
const quiet = { suppressErrorToast: true }

export const performanceReviewRelationsApi = {
  async list(cycleId: number, params: ReviewRelationFilters & { page: number; page_size: number }, signal?: AbortSignal) {
    return (await api.get<ReviewRelationPage>(path(cycleId), { params, signal, ...quiet })).data
  },
  async logs(cycleId: number, params: { page: number; page_size: number }, signal?: AbortSignal) {
    return (await api.get<Page<ReviewRelationLog>>(`${path(cycleId)}/logs`, { params, signal, ...quiet })).data
  },
  async template(cycleId: number) {
    return (await api.get<Blob>(`${path(cycleId)}/template`, { responseType: 'blob', ...quiet })).data
  },
  async export(cycleId: number, params: ReviewRelationFilters) {
    return (await api.get<Blob>(`${path(cycleId)}/export`, { params, responseType: 'blob', ...quiet })).data
  },
  async upload(cycleId: number, file: File) {
    const payload = new FormData()
    payload.append('file', file)
    return (await api.post<{ imported_count: number }>(`${path(cycleId)}/import`, payload, quiet)).data
  },
}
