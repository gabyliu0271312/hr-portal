import { api } from './client'

export interface DataPage<T = Record<string, any>> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface ColumnInfo {
  code: string
  label: string
  data_type: string
  is_pk_part: boolean
  is_sensitive: boolean
  display_order: number
  auto_discovered: boolean
  enum_options: string[] | null
  agg_role: string
  is_computed: boolean
}

export const dataApi = {
  query: (
    table: string,
    params: {
      page?: number
      page_size?: number
      period_ym?: string
      keyword?: string
      filters?: Record<string, string>
    } = {}
  ) => {
    const p: Record<string, any> = { ...params }
    if (params.filters) p.filters = JSON.stringify(params.filters)
    return api.get<DataPage>(`/data/${table}`, { params: p }).then((r) => r.data)
  },

  columns: (table: string) =>
    api.get<ColumnInfo[]>(`/data/${table}/columns`).then((r) => r.data),

  distinct: (table: string, column: string, labelExtra?: string, limit = 500) =>
    api
      .get<{ value: string; extra: string | null }[]>(`/data/${table}/distinct`, {
        params: { column, label_extra: labelExtra, limit },
      })
      .then((r) => r.data),

  updateRow: (table: string, rowId: number, values: Record<string, any>) =>
    api.patch<{ ok: boolean }>(`/data/${table}/${rowId}`, { values }).then((r) => r.data),

  createRow: (table: string, values: Record<string, any>) =>
    api.post<{ ok: boolean; id: number }>(`/data/${table}`, { values }).then((r) => r.data),

  bulkUpdate: (table: string, rowIds: number[], values: Record<string, any>) =>
    api
      .patch<{ ok: boolean; updated: number }>(`/data/${table}/bulk`, {
        row_ids: rowIds,
        values,
      })
      .then((r) => r.data),

  bulkDelete: (table: string, rowIds: number[]) =>
    api
      .delete<{ ok: boolean; deleted: number }>(`/data/${table}/bulk`, {
        data: { row_ids: rowIds },
      })
      .then((r) => r.data),
}

export type CostCenterChanges = Partial<Pick<TreeNode, 'name' | 'parent_id' | 'is_active'>>

export interface TreeNode {
  editable_fields?: (keyof CostCenterChanges)[]
  id: number
  code: string
  name: string
  parent_id: number | null
  level: number
  is_leaf: boolean
  is_active: boolean
  synced_at?: string | null
  hrbp?: string | null
  can_select?: boolean
  can_include_descendants?: boolean
  can_unlimited?: boolean
  children: TreeNode[]
}

export interface TreeHealthWarning {
  code: string
  node_id?: number | null
  node_code?: string | null
  message: string
}

export interface TreeDirectory {
  can_create_local: boolean
  local_maintenance: boolean
  tree: TreeNode[]
  warnings: TreeHealthWarning[]
}

interface ComparedRange {
  id: string
  legacy: string[]
  projected: string[]
}

export interface TreeComparison {
  nodes: (ComparedRange & {
    code: string; parent_id: string | null; level: number; active: boolean; path: string | null; expected_path: string
    name?: string; source_mode?: 'external_sync' | 'local'; ambiguous?: boolean
  })[]
  tags: (ComparedRange & {
    unlimited: boolean; mixed: boolean; invalid: boolean; selections: string[]
  })[]
  changed_users: number
}

export interface CcCandidate {
  batch: string; read_at: string; version: string; source_count: number
  source_fields: string[]
  baseline: TreeComparison; candidate: TreeComparison
}

export const treesApi = {
  ccCandidate: () => api.post<CcCandidate>('/trees/cost-center/comparison/candidate', undefined, { suppressErrorToast: true }).then(r => r.data),
  orgComparison: () => api.get<TreeComparison>('/trees/org/comparison', { suppressErrorToast: true }).then(r => r.data),
  ccComparison: () => api.get<TreeComparison>('/trees/cost-center/comparison', { suppressErrorToast: true }).then(r => r.data),
  costCenter: (include_inactive = false) =>
    api
      .get<TreeNode[]>('/trees/cost-center', { params: { include_inactive }, suppressErrorToast: true })
      .then((r) => r.data),
  createCostCenter: (body: { name: string; code: string; parent_id: number | null }) =>
    api.post<TreeNode>('/trees/cost-center/directory', body, { suppressErrorToast: true }).then(r => r.data),
  updateCostCenter: (nodeId: number, body: CostCenterChanges) =>
    api.put<TreeNode>(`/trees/cost-center/${nodeId}`, body, { suppressErrorToast: true }).then(r => r.data),
  deleteCostCenter: (nodeId: number) =>
    api.delete<void>(`/trees/cost-center/${nodeId}`).then(r => r.data),
  costCenterDirectory: (include_inactive = false) =>
    api
      .get<TreeDirectory>('/trees/cost-center/directory', {
        suppressErrorToast: true,
        params: { include_inactive, _t: Date.now() },
        headers: { 'Cache-Control': 'no-cache' },
      })
      .then((r) => r.data),
  org: (include_inactive = false) =>
    api.get<TreeNode[]>('/trees/org', { params: { include_inactive }, suppressErrorToast: true }).then((r) => r.data),
  orgDirectory: (include_inactive = false) =>
    api
      .get<TreeNode[]>('/trees/org/directory', { params: { include_inactive }, suppressErrorToast: true })
      .then((r) => r.data),
}

export interface DistinctValue {
  value: string
  active_count: number
  total_count: number
}

export interface PersonItem {
  value: string
  label: string
  department: string | null
  active: boolean
}

export const distinctApi = {
  employmentTypes: (include_inactive = false) =>
    api
      .get<DistinctValue[]>('/trees/employment-type', { params: { include_inactive }, suppressErrorToast: true })
      .then((r) => r.data),
  employmentEntities: (include_inactive = false) =>
    api
      .get<DistinctValue[]>('/trees/employment-entity', { params: { include_inactive }, suppressErrorToast: true })
      .then((r) => r.data),
  persons: (params: { include_inactive?: boolean; keyword?: string; limit?: number } = {}) =>
    api.get<PersonItem[]>('/trees/persons', { params, suppressErrorToast: true }).then((r) => r.data),
}
