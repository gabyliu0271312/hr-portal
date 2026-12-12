import { api } from './client'
import type { PersonAvatarFields } from '@/components/ui/personAvatar'
import { readPerformanceOnce } from './performance'
import type { PerformanceCalibrationCompletion, PerformanceDistributionTips, PerformanceProjectFlowRule, PerformanceWorkbenchTaskPeoplePage, PerformanceWorkbenchTaskPerson, ProjectMember, PerformanceReviewNode, PerformanceMemberFilters, PerformanceMemberFilterField, ProjectMemberPage, ProjectMatrix, ProjectReportComparisonQuery, ProjectReportComparisonData, ProjectStatisticsReport, ReportPeopleQuery, PeoplePageQuery } from './performance'

export interface PerformanceCalibrationTaskScope {
  scope_key: string
  project_id: number
  project_name: string
  node_id: string
  node_name: string
  phase_id: string | null
  source_rule_id: string | null
  task_number: number
  scope_label: string
  rule: PerformanceProjectFlowRule | null
  people_options?: Array<PersonAvatarFields & { employee_no: string; display_name: string }>
  status: 'pending' | 'completed' | 'overdue'
  start_at: string | null
  end_at: string | null
  member_count: number
  can_complete: boolean
  blocked_reason?: PerformanceCalibrationCompletion['blocked_reason']
  read_only: boolean
  history_ambiguous?: boolean
}
export type CalibrationMissingResults = { missing_result_count: number; completed: boolean; started: boolean }
export interface CalibrationPeopleQuery {
  keyword?: string
  employeeNo?: string
  page: number
  pageSize: number
  sortBy?: string
  sortOrder?: 'asc' | 'desc'
  filters?: PerformanceMemberFilters
}
export type CalibrationAnalysisScope = Pick<PerformanceCalibrationTaskScope, 'scope_key' | 'project_id' | 'node_id' | 'phase_id'>
export type CalibrationMatrix = ProjectMatrix
export type CalibrationMember = ProjectMember & { aggregate_task_id?: number | null; phase_id?: string | null; node_id: string; scope_key: string; status: string; due_at: string | null }
export function calibrationMember(scope: PerformanceCalibrationTaskScope, person: PerformanceWorkbenchTaskPerson): CalibrationMember {
  return { ...person, id: person.task_id, project_id: scope.project_id, node_id: scope.node_id, phase_id: scope.phase_id, scope_key: scope.scope_key, avatar_url: person.avatar_url ?? null, rating: person.rating ?? null, rating_tone: person.rating_tone ?? null, completion: person.completion ?? '0/0' }
}
export function calibrationReviewNode(scope: PerformanceCalibrationTaskScope): PerformanceReviewNode & { project_id: number; scope_key: string } {
  return { project_id: scope.project_id, scope_key: scope.scope_key, node_id: scope.node_id, node_name: scope.node_name, node_type: 'calibration', task_kind: 'calibration', executor_role_code: 'assessment.calibrator', executor_label: '校准人', phase_id: scope.phase_id, status: scope.status, start_at: scope.start_at, end_at: scope.end_at, editable: !scope.read_only, action_url: '/performance/review' }
}
const scopeParams = (scope: PerformanceCalibrationTaskScope) => ({ project_id: scope.project_id, scope_key: scope.scope_key, ...(scope.phase_id ? { phase_id: scope.phase_id } : {}) })
const completionPayload = (scope: PerformanceCalibrationTaskScope) => ({ node_id: scope.node_id, scope_key: scope.scope_key, ...(scope.phase_id ? { phase_id: scope.phase_id } : {}) })
const analysisParams = (scopes: CalibrationAnalysisScope[], cycleId: number, filters?: PerformanceMemberFilters) => ({ cycle_id: cycleId, scope_keys: JSON.stringify(scopes.map(scope => scope.scope_key)), ...(filters?.conditions.length ? { filters: JSON.stringify(filters) } : {}) })
const pageParams = (query: PeoplePageQuery) => ({ keyword: query.keyword, page: query.page, page_size: query.pageSize, sort_by: query.sortBy, sort_order: query.sortOrder })
const drilldownPageParams = (query: PeoplePageQuery) => ({ ...pageParams(query), ...(query.employeeNo ? { employee_no: query.employeeNo } : {}), ...(query.candidatesOnly ? { candidates_only: true } : {}) })
export const performanceCalibrationApi = {
  async scopeMembers(scopes: CalibrationAnalysisScope[], cycleId: number, query: CalibrationPeopleQuery): Promise<ProjectMemberPage> {
    return readPerformanceOnce('/performance/review/calibration-analysis/members', { ...analysisParams(scopes, cycleId, query.filters), ...pageParams(query), ...(query.employeeNo ? { employee_no: query.employeeNo } : {}) })
  },
  async scopeFilterOptions(scopes: CalibrationAnalysisScope[], cycleId: number, key?: string, keyword?: string): Promise<{ fields: PerformanceMemberFilterField[] }> {
    const { data } = await api.get<{ fields: PerformanceMemberFilterField[] }>('/performance/review/calibration-analysis/filter-options', { params: { ...analysisParams(scopes, cycleId), key, keyword, fields_only: key === undefined ? true : undefined }, suppressErrorToast: key === undefined })
    return data
  },
  async scopeMatrix(scopes: CalibrationAnalysisScope[], cycleId: number, indicatorKey?: string, filters?: PerformanceMemberFilters): Promise<CalibrationMatrix> {
    const { data } = await api.get<CalibrationMatrix>('/performance/review/calibration-analysis/matrix', { params: { ...analysisParams(scopes, cycleId, filters), indicator_key: indicatorKey } })
    return data
  },
  async scopeStatistics(scopes: CalibrationAnalysisScope[], cycleId: number, dimension: ProjectStatisticsReport['dimension'], indicatorKey?: string, filters?: PerformanceMemberFilters): Promise<ProjectStatisticsReport> {
    const { data } = await api.get<ProjectStatisticsReport>('/performance/review/calibration-analysis/statistics', { params: { ...analysisParams(scopes, cycleId, filters), dimension, indicator_key: indicatorKey } })
    return data
  },
  async scopeComparison(scopes: CalibrationAnalysisScope[], cycleId: number, query: ProjectReportComparisonQuery, filters?: PerformanceMemberFilters): Promise<ProjectReportComparisonData> {
    const { data } = await api.get<ProjectReportComparisonData>('/performance/review/calibration-analysis/comparison', { params: { ...analysisParams(scopes, cycleId, filters), kind: query.kind, x_key: query.xKey, y_key: query.yKey, history_cycle_id: query.historyCycleId } })
    return data
  },
  async scopeReportPeople(scopes: CalibrationAnalysisScope[], cycleId: number, selection: ReportPeopleQuery, query: PeoplePageQuery, filters?: PerformanceMemberFilters): Promise<ProjectMemberPage> {
    const { data } = await api.get<ProjectMemberPage>(`/performance/review/calibration-analysis/${selection.type}-members`, { params: { ...analysisParams(scopes, cycleId, filters), ...drilldownPageParams(query),
      ...(selection.type === 'statistics' ? { dimension: selection.dimension, indicator_key: selection.indicatorKey, row_key: selection.rowKey, rating_key: selection.ratingKey }
        : { kind: selection.kind, x_key: selection.xKey, y_key: selection.yKey, history_cycle_id: selection.historyCycleId, x_rating_key: selection.xRatingKey, y_rating_key: selection.yRatingKey }),
    } })
    return data
  },
  async scopeMatrixPeople(scopes: CalibrationAnalysisScope[], cycleId: number, selection: { level: string; ratingKey: string; bu: string | null }, query: PeoplePageQuery, indicatorKey?: string, filters?: PerformanceMemberFilters): Promise<ProjectMemberPage> {
    const { data } = await api.get<ProjectMemberPage>('/performance/review/calibration-analysis/matrix-members', { params: { ...analysisParams(scopes, cycleId, filters), ...drilldownPageParams(query), indicator_key: indicatorKey, matrix_level: selection.level, matrix_rating: selection.ratingKey, ...(selection.bu !== null ? { matrix_bu: selection.bu } : {}) } })
    return data
  },
  async tasks(cycleId: number): Promise<{ tasks: PerformanceCalibrationTaskScope[]; pending_member_count: number }> {
    const { data } = await api.get('/performance/review/calibration-tasks', { params: { cycle_id: cycleId } })
    return data
  },
  async people(scope: PerformanceCalibrationTaskScope, query: CalibrationPeopleQuery): Promise<PerformanceWorkbenchTaskPeoplePage> {
    const { data } = await api.get<PerformanceWorkbenchTaskPeoplePage>(`/performance/workbench/tasks/${encodeURIComponent(scope.node_id)}/people`, { params: { ...scopeParams(scope), state: 'all', keyword: query.keyword, page: query.page, page_size: query.pageSize, sort_by: query.sortBy, sort_order: query.sortOrder } })
    return data
  },
  async members(scope: PerformanceCalibrationTaskScope, query: CalibrationPeopleQuery) {
    const data = await this.people(scope, query)
    return { ...data, items: data.items.map(person => calibrationMember(scope, person)) }
  },
  async distribution(scope: PerformanceCalibrationTaskScope): Promise<PerformanceDistributionTips> {
    const { data } = await api.get<PerformanceDistributionTips>(`/performance/workbench/tasks/${encodeURIComponent(scope.node_id)}/distribution-tips`, { params: scopeParams(scope) })
    return data
  },
  async missingResults(scope: PerformanceCalibrationTaskScope): Promise<CalibrationMissingResults> {
    const { data } = await api.get<CalibrationMissingResults>(`/performance/projects/${scope.project_id}/calibration-completion/missing-results`, { params: completionPayload(scope) })
    return data
  },
  async confirm(scope: PerformanceCalibrationTaskScope): Promise<PerformanceCalibrationCompletion> {
    const { data } = await api.post<PerformanceCalibrationCompletion | { detail: string | { completion?: PerformanceCalibrationCompletion } | null }>(
      `/performance/projects/${scope.project_id}/calibration-completion/confirm`, { scope_key: scope.scope_key },
      { validateStatus: status => status === 200 || status === 409 },
    )
    if (!('detail' in data)) return data
    if (typeof data.detail === 'object' && data.detail?.completion) return data.detail.completion
    throw new Error(typeof data.detail === 'string' ? data.detail : '校准提交失败，请重试。')
  },
}
