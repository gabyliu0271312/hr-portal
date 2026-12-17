import { api } from './client'

export interface StandardFieldEnumValue {
  code: string
  name: string
  enabled: boolean
  sort_order: number
  [key: string]: unknown
}

export type StandardFieldValueDomain = Record<string, unknown> & { items?: StandardFieldEnumValue[] }

export interface StandardFieldBindingCandidateParams {
  keyword?: string
  table_name?: string
  dataset_id?: number
}

export interface StandardFieldRelation {
  target_entity_id: number
  match_field_id: number
  display_field_id: number
  multiple: boolean
}

export interface StandardFieldSummary {
  relation?: StandardFieldRelation | null
  id: number
  entity_id?: number | null
  entity_name?: string | null
  group_id?: number | null
  group_name?: string | null
  field_code: string
  field_name: string
  business_definition: string
  data_type: string
  category_ids: number[]
  value_domain: StandardFieldValueDomain | null
  display_order: number
  revision: number
  is_active: boolean
}

export interface FieldGroup {
  id: number
  name: string
  display_order: number
  is_active: boolean
  field_count: number
}

export interface FieldGroupListResponse {
  items: FieldGroup[]
  total: number
}

export interface FieldGroupPayload {
  name: string
  display_order?: number
  is_active?: boolean
}

export type StandardFieldBindingStatus = 'unmapped' | 'suggested' | 'confirmed' | 'invalid'

export interface StandardFieldBindingRef {
  id: number
  standard_field_id: number | null
  table_column_id: number | null
  dataset_output_field_id: number | null
  status: StandardFieldBindingStatus
  binding_version: number
}

export interface StandardFieldDetail extends StandardFieldSummary {
  bindings: StandardFieldBindingRef[]
}

export interface StandardFieldBindingCandidate {
  target_kind: 'table_column' | 'dataset_output_field'
  target_id: number
  table_name: string | null
  dataset_id: number | null
  dataset_name: string | null
  alias: string | null
  column_code: string
  display_name: string
  source_field_id: string
  data_type: string
  is_sensitive: boolean
  existing_binding_id: number | null
  existing_binding_status: StandardFieldBindingStatus | null
}

export interface StandardFieldBinding extends StandardFieldBindingRef {
  standard_field_id: number
  observed_source_field_id: string | null
  observed_data_type: string | null
  revision: number
  confirmed_by: number | null
  confirmed_at: string | null
}

export interface StandardFieldBindingCreatePayload {
  target_kind: StandardFieldBindingCandidate['target_kind']
  target_id: number
  dataset_id?: number
}

export interface StandardFieldListResponse {
  items: StandardFieldSummary[]
  total: number
}

export interface StandardFieldDefinitionPayload {
  relation?: StandardFieldRelation | null
  expected_group_id?: number | null
  entity_id?: number | null
  group_id?: number | null
  field_code?: string
  field_name: string
  business_definition: string
  data_type: string
  value_domain?: StandardFieldValueDomain | null
  category_ids?: number[]
  expected_revision?: number
}

export interface PeopleField {
  id: number
  field_code: string
  field_name: string
  data_type: string
  entity_id?: number | null
  entity_name?: string | null
  group_id?: number | null
  group_name?: string | null
  display_order: number
  is_active: boolean
}

export interface PeopleFieldsResponse {
  items: PeopleField[]
  total: number
}

export const standardFieldsApi = {
  list(params: { entity_id?: number; group_id?: number; keyword?: string; is_active?: boolean; offset?: number; limit?: number } = {}) {
    return api.get<StandardFieldListResponse>('/warehouse/standard-fields', { params }).then(r => r.data)
  },
  reorder(orderedIds: number[]) {
    return api.put<{ ok: boolean }>('/warehouse/standard-fields/order', { ordered_ids: orderedIds }).then(r => r.data)
  },
  peopleFields() {
    return api.get<PeopleFieldsResponse>('/warehouse/standard-fields/people-fields').then(r => r.data)
  },
  /** 表单列配置（字段与表单分离）：读/加/删/排序表单绑定字段 */
  formFields(formKey: string) {
    return api.get<PeopleFieldsResponse>(`/warehouse/standard-fields/forms/${formKey}/fields`).then(r => r.data)
  },
  addFormField(formKey: string, fieldId: number) {
    return api.post(`/warehouse/standard-fields/forms/${formKey}/fields/${fieldId}`).then(r => r.data)
  },
  removeFormField(formKey: string, fieldId: number) {
    return api.delete(`/warehouse/standard-fields/forms/${formKey}/fields/${fieldId}`)
  },
  reorderFormFields(formKey: string, orderedIds: number[]) {
    return api.put<{ ok: boolean }>(`/warehouse/standard-fields/forms/${formKey}/order`, { ordered_ids: orderedIds }).then(r => r.data)
  },
  groups() {
    return api.get<FieldGroupListResponse>('/warehouse/standard-fields/groups').then(r => r.data)
  },
  createGroup(payload: FieldGroupPayload) {
    return api.post<FieldGroup>('/warehouse/standard-fields/groups', payload).then(r => r.data)
  },
  updateGroup(groupId: number, payload: FieldGroupPayload) {
    return api.put<FieldGroup>(`/warehouse/standard-fields/groups/${groupId}`, payload).then(r => r.data)
  },
  get(id: number) {
    return api.get<StandardFieldDetail>(`/warehouse/standard-fields/${id}`).then(r => r.data)
  },
  bindingCandidates(fieldId: number, params: StandardFieldBindingCandidateParams = {}) {
    if (!params.dataset_id && !params.table_name?.trim()) return Promise.resolve<StandardFieldBindingCandidate[]>([])
    return api.get<StandardFieldBindingCandidate[]>(`/warehouse/standard-fields/${fieldId}/binding-candidates`, { params }).then(r => r.data)
  },
  createBinding(fieldId: number, payload: StandardFieldBindingCreatePayload) {
    return api.post<StandardFieldBinding>(`/warehouse/standard-fields/${fieldId}/bindings`, payload).then(r => r.data)
  },
  confirmBinding(fieldId: number, bindingId: number, payload: { expected_revision: number; reason: string }) {
    return api.post<StandardFieldBinding>(`/warehouse/standard-fields/${fieldId}/bindings/${bindingId}/confirm`, payload).then(r => r.data)
  },
  invalidateBinding(fieldId: number, bindingId: number, payload: { expected_revision: number; reason: string }) {
    return api.post<StandardFieldBinding>(`/warehouse/standard-fields/${fieldId}/bindings/${bindingId}/invalidate`, payload).then(r => r.data)
  },
  create(payload: StandardFieldDefinitionPayload) {
    return api.post<StandardFieldDetail>('/warehouse/standard-fields', payload).then(r => r.data)
  },
  update(fieldId: number, payload: StandardFieldDefinitionPayload) {
    return api.put<StandardFieldDetail>(`/warehouse/standard-fields/${fieldId}`, payload).then(r => r.data)
  },
  remove(fieldId: number, expected_revision: number) {
    return api.delete(`/warehouse/standard-fields/${fieldId}`, { params: { expected_revision } })
  },
}
