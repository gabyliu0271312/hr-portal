import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders, type AxiosAdapter } from 'axios'
import { api } from './client'
import { performanceFilterPresetApi, performanceFocusGroupApi, performanceWorkbenchApi, projectManagementApi, performanceReviewApi, performanceReview360InviteApi, resultViewApi } from './performance'
import { performanceCalibrationApi } from './performanceCalibration'
import { getPerformanceFilterConditions } from './performanceFieldSettings'

vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))

const originalAdapter = api.defaults.adapter
const response = (config: Parameters<AxiosAdapter>[0]) => ({ data: {}, status: 200, statusText: 'OK', headers: new AxiosHeaders(), config })

beforeEach(() => {
  window.history.replaceState({}, '', '/performance/project-management?cycle_id=9&management_role=hrbp&project_id=29')
  localStorage.clear()
})
afterEach(() => {
  api.defaults.adapter = originalAdapter
  window.history.replaceState({}, '', '/')
})

describe('management request scope', () => {
  it('keeps explicit focus group scope separate from the URL and unscoped backend form requests', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    const scope = { management_role: 'project_admin', project_id: 31 } as const
    await performanceFocusGroupApi.overview(9, scope)
    await performanceFocusGroupApi.members(9, 17, { current: 2, size: 20, filters: { leaderIds: ['E1'] } }, scope)
    await performanceFocusGroupApi.searchMemberCandidates(9, 17, '甲', scope)
    await performanceFocusGroupApi.addMembers(9, 17, ['E001'], scope)
    await performanceFocusGroupApi.removeMember(9, 17, 'E001', scope)
    await performanceFocusGroupApi.members(9, 17)
    await performanceFocusGroupApi.addMembers(9, 17, ['E001'])
    await performanceFocusGroupApi.updateMembers(9, 17, ['E001'])
    await performanceFocusGroupApi.removeMember(9, 17, 'E001')
    expect(requests.map(request => request.method)).toEqual(['get', 'get', 'get', 'post', 'delete', 'get', 'post', 'patch', 'delete'])
    expect(requests[0].url).toBe('/performance/cycles/9/focus-groups/overview')
    expect(requests[0].suppressErrorToast).toBe(true)
    expect(requests[2].url).toBe('/performance/cycles/9/focus-groups/17/member-candidates')
    for (const request of requests.slice(0, 5)) expect(request.params).toMatchObject(scope)
    expect(requests[1].params).toMatchObject({ current: 2, size: 20, filters: '{"leaderIds":["E1"]}' })
    expect(requests[2].params.keyword).toBe('甲')
    expect(JSON.parse(requests[3].data)).toEqual({ employee_nos: ['E001'] })
    expect(requests[4].params.employee_no).toBe('E001')
    expect(requests.slice(5).map(request => request.params)).toEqual([undefined, undefined, undefined, { employee_no: 'E001' }])
  })
  it('serializes the matrix cell, shared filters and an explicitly empty BU', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    const query = { page: 2, pageSize: 20, keyword: '甲', sortBy: 'name', sortOrder: 'desc' as const }
    const scope = { management_role: 'hrbp' as const, project_id: 29 }
    const filters = { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E001'] }] }
    await projectManagementApi.managementMatrixPeople(9, { level: 'P5', ratingKey: 'A', bu: '' }, query, scope, filters)
    expect(requests[0].url).toBe('/performance/project-management/matrix/members')
    expect(requests[0].params).toMatchObject({ cycle_id: 9, ...scope, filters: JSON.stringify(filters), matrix_level: 'P5', matrix_rating: 'A', matrix_bu: '', page: 2, page_size: 20, keyword: '甲', sort_by: 'name', sort_order: 'desc' })
    await projectManagementApi.managementMatrixPeople(9, { level: 'P5', ratingKey: 'A', bu: null }, query, scope)
    expect(requests[1].params.matrix_bu).toBeUndefined()
  })
  it('sends the selected dimension to every matrix adapter without replacing its scope', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    const key = 'rating:potential'
    const scopes = [{ project_id: 29, node_id: 'adjust', phase_id: 'P1', scope_key: 'scope-1' }]
    const filters = { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E001'] }] }
    const selection = { level: 'P5', ratingKey: 'high', bu: '', indicatorKey: key }
    await projectManagementApi.managementMatrix(9, { management_role: 'hrbp', project_id: 29 }, filters, key)
    await projectManagementApi.matrix(29, filters, key)
    await resultViewApi.matrix('team', 9, filters, key)
    await resultViewApi.matrix('focus', 9, filters, key)
    await performanceWorkbenchApi.taskAnalysisMatrix(29, 'evaluation', 'P1', filters, key)
    await performanceCalibrationApi.scopeMatrix(scopes, 9, key, filters)
    const person = { page: 1, pageSize: 50, employeeNo: 'E001' }
    await projectManagementApi.managementMatrixPeople(9, selection, person, { management_role: 'hrbp', project_id: 29 }, filters)
    await projectManagementApi.members(29, undefined, 1, 50, undefined, undefined, 'P5', 'high', '', filters, person.employeeNo, undefined, key)
    await performanceCalibrationApi.scopeMatrixPeople(scopes, 9, selection, person, key, filters)
    await resultViewApi.matrixPeople('team', 9, selection, person, filters)
    await performanceWorkbenchApi.taskAnalysisMatrixPeople(29, 'evaluation', selection, person, 'P1', filters)
    expect(requests.map(r => r.url)).toEqual([
      '/performance/project-management/matrix', '/performance/projects/29/matrix',
      '/performance/result-views/team/matrix', '/performance/result-views/focus/matrix',
      '/performance/workbench/tasks/evaluation/analysis/matrix', '/performance/review/calibration-analysis/matrix',
      '/performance/project-management/matrix/members', '/performance/projects/29/members', '/performance/review/calibration-analysis/matrix-members',
      '/performance/result-views/team/matrix/members', '/performance/workbench/tasks/evaluation/analysis/matrix/members',
    ])
    for (const request of requests) expect(request.params).toMatchObject({ indicator_key: key, filters: JSON.stringify(filters) })
    expect(requests[0].params).toMatchObject({ management_role: 'hrbp', cycle_id: 9, project_id: 29 })
    expect(requests[4].params).toMatchObject({ project_id: 29, phase_id: 'P1' })
    expect(requests[5].params).toMatchObject({ cycle_id: 9, scope_keys: '["scope-1"]' })
    expect(requests[9].params).toMatchObject({ cycle_id: 9 })
    expect(requests[10].params).toMatchObject({ project_id: 29, phase_id: 'P1' })
    for (const request of requests.slice(6)) expect(request.params).toMatchObject({ matrix_level: 'P5', matrix_rating: 'high', matrix_bu: '', employee_no: 'E001' })
  })
  it('serializes statistics and historical drilldown keys without losing entry permissions', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.reportPeople(9, { type: 'statistics', dimension: 'department', rowKey: 'department:集团/研发', indicatorKey: 'contribution', ratingKey: 'A' }, { page: 2, pageSize: 20, keyword: '甲', sortBy: 'name', sortOrder: 'desc' }, { management_role: 'hrbp', project_id: 29 })
    expect(requests[0].url).toBe('/performance/project-management/statistics/members')
    expect(requests[0].params).toMatchObject({ cycle_id: 9, management_role: 'hrbp', project_id: 29, dimension: 'department', row_key: 'department:集团/研发', indicator_key: 'contribution', rating_key: 'A', page: 2, page_size: 20, keyword: '甲', sort_by: 'name', sort_order: 'desc' })
    const comparison = { type: 'comparison', kind: 'history', xKey: 'old', yKey: 'now', historyCycleId: 3, xRatingKey: 'A', yRatingKey: 'B' } as const
    await projectManagementApi.reportPeople(9, comparison, { page: 1, pageSize: 50, employeeNo: 'E001' }, { result_kind: 'focus' })
    expect(requests[1].url).toBe('/performance/project-management/comparison/members')
    expect(requests[1].params).toMatchObject({ cycle_id: 9, result_kind: 'focus', kind: 'history', x_key: 'old', y_key: 'now', history_cycle_id: 3, x_rating_key: 'A', y_rating_key: 'B', employee_no: 'E001' })
    expect(requests[1].params.keyword).toBeUndefined()
    await performanceWorkbenchApi.taskAnalysisPeople(29, 'manager', comparison, { page: 1, pageSize: 50, keyword: '甲', candidatesOnly: true }, 'P1')
    await performanceCalibrationApi.scopeReportPeople([{ project_id: 29, node_id: 'adjust', phase_id: 'P1', scope_key: 'scope-1' }], 9, comparison, { page: 1, pageSize: 50, employeeNo: 'E001' })
    expect(requests[2].params).toMatchObject({ project_id: 29, phase_id: 'P1', keyword: '甲', candidates_only: true, history_cycle_id: 3 })
    expect(requests[3].params).toMatchObject({ cycle_id: 9, scope_keys: '["scope-1"]', employee_no: 'E001', history_cycle_id: 3 })
  })
  it('opts in to expanded member filter options and presets without changing analysis or overview queries', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    const management = { project_id: 29, management_role: 'hrbp' as const }
    const scope = { ...management, cycle_id: 9, source: 'management' as const }
    await projectManagementApi.filterOptions(9, management, false, 'supervisors', undefined, ['E1', 'E2'], true)
    await projectManagementApi.filterOptions(9, management)
    await projectManagementApi.filterOptions(9, management, true, 'hrbp', undefined, ['E3'])
    await performanceFilterPresetApi.list(scope)
    const members = { ...scope, member_list: true }
    await performanceFilterPresetApi.list(members)
    await performanceFilterPresetApi.save(members, '方案', { logic: 'or', conditions: [{ key: 'hrbp', op: 'in', values: ['E3'] }] })
    await performanceFilterPresetApi.remove(members, 4)
    await performanceFilterPresetApi.list({ ...scope, overview: true })
    const queries = requests.map(config => new URL(api.getUri(config), 'http://localhost').searchParams)
    expect(queries.map(query => query.get('member_list'))).toEqual(['true', null, null, null, 'true', 'true', 'true', null])
    expect(queries[0].getAll('selected_values')).toEqual(['E1', 'E2'])
    expect(queries[1].get('fields_only')).toBe('true')
    expect(queries[2].get('overview')).toBe('true')
    expect(queries[2].getAll('selected_values')).toEqual(['E3'])
  })
  it('submits one scope request and rejects an unsuccessful receipt', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => {
      requests.push(config)
      return { ...response(config), status: 202, data: { code: 0, success: true, msg: '操作成功', data: { job_id: 7 } } }
    }
    const selection = { is_select_all: true, selected_task_ids: [], deselected_task_ids: [17], keyword: '成员' }
    const receipt = await projectManagementApi.submitCycleReminder(9, 'work-summary', selection, '部门', true, undefined, 'request-1')
    expect(requests).toHaveLength(1)
    expect(requests[0].url).toBe('/performance/project-management/reminder-requests')
    expect(requests[0].params).toMatchObject({ cycle_id: '9', project_id: '29', management_role: 'hrbp' })
    expect(JSON.parse(requests[0].data)).toEqual({ cycle_id: 9, node_key: 'work-summary', selection, department: '部门', skip_recently_reminded: true, request_id: 'request-1' })
    expect(receipt.data.job_id).toBe(7)
    api.defaults.adapter = async config => ({ ...response(config), data: { success: true, msg: '操作成功', data: {} } })
    await expect(projectManagementApi.submitCycleReminder(9, 'work-summary', selection, undefined, true, undefined, 'request-1')).resolves.toMatchObject({ success: true })
    api.defaults.adapter = async config => ({ ...response(config), data: { code: 0, success: false, msg: '未受理', data: {} } })
    await expect(projectManagementApi.submitCycleReminder(9, 'work-summary', selection, undefined, true, undefined, 'request-1')).rejects.toThrow('未受理')
  })
  it('suppresses a server error toast only for silent reminder list reads, not access rejection', async () => {
    const { ElMessage } = await import('element-plus')
    const toast = vi.mocked(ElMessage.error)
    toast.mockClear()
    let status = 503
    api.defaults.adapter = async config => {
      throw new AxiosError('unavailable', 'ERR_BAD_RESPONSE', config, undefined, { ...response(config), status, data: { detail: 'unavailable' } })
    }
    const read = (silent?: boolean) => projectManagementApi.reminderPeople(9, 'manager-review', '', 1, 50, undefined, undefined, undefined, silent)
    await expect(read(true)).rejects.toMatchObject({ response: { status: 503 } })
    expect(toast).not.toHaveBeenCalled()
    await expect(read()).rejects.toMatchObject({ response: { status: 503 } })
    expect(toast).toHaveBeenLastCalledWith('服务器错误：unavailable')
    status = 403
    await expect(read(true)).rejects.toMatchObject({ response: { status: 403 } })
    expect(toast).toHaveBeenLastCalledWith('无权限：unavailable')
  })
  it.each([403, 422, 503])('returns filter preload failures (%s) to the dialog without showing global toasts', async status => {
    const { ElMessage } = await import('element-plus')
    const toast = vi.mocked(ElMessage.error)
    toast.mockClear()
    api.defaults.adapter = async config => {
      throw new AxiosError('failed', 'ERR_BAD_RESPONSE', config, undefined, { ...response(config), status, data: { detail: 'failed' } })
    }
    for (const request of [
      () => performanceWorkbenchApi.taskAnalysisFilterOptions(29, 'manager-review'),
      () => performanceCalibrationApi.scopeFilterOptions([{ project_id: 29, scope_key: 'scope', node_id: 'calibration', phase_id: null }], 9),
      () => resultViewApi.filterOptions('team', 9, true),
      () => resultViewApi.filterOptions('focus', 9),
      getPerformanceFilterConditions,
    ]) await expect(request()).rejects.toMatchObject({ response: { status } })
    expect(toast).not.toHaveBeenCalled()
    await expect(performanceWorkbenchApi.taskAnalysisFilterOptions(29, 'manager-review', undefined, 'department')).rejects.toMatchObject({ response: { status } })
    expect(toast).toHaveBeenCalledTimes(1)
  })
  it('sends reviewer invitation source task in the query and only roster fields in the body', async () => {
    window.history.replaceState({}, '', '/performance/review?project_id=29&node=confirm')
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await performanceReview360InviteApi.submit(29, ['R1'], 42, 'roster-version')
    expect(requests[0].url).toBe('/performance/review-360/invites/projects/29')
    expect(requests[0].params).toEqual({ source_task_id: 42 })
    expect(JSON.parse(requests[0].data)).toEqual({ employee_nos: ['R1'], reviewer_360_version: 'roster-version' })
  })

  it('loads all workbench project pages while preserving the cycle filter', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => {
      requests.push(config)
      return { ...response(config), data: config.params.page === 1 ? Array.from({ length: 100 }, (_, index) => ({ project_id: index + 1 })) : [{ project_id: 101, project_started_at: '2026-01-01T00:00:00Z' }] }
    }
    const projects = await performanceWorkbenchApi.listProjects('季度', 9)
    expect(projects).toHaveLength(101)
    expect(projects.at(-1)?.project_id).toBe(101)
    expect(requests.map(request => request.params)).toEqual([
      { keyword: '季度', cycle_id: 9, page: 1, page_size: 100 },
      { keyword: '季度', cycle_id: 9, page: 2, page_size: 100 },
    ])
  })

  it('carries the selected role and project to cycle reads and writes without changing the body', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.overview(9)
    await projectManagementApi.openResults(9, ['E1'])
    expect(requests[0].params).toMatchObject({ cycle_id: 9, project_id: '29', management_role: 'hrbp' })
    expect(requests[1].params).toMatchObject({ cycle_id: '9', project_id: '29', management_role: 'hrbp' })
    expect(JSON.parse(requests[1].data)).toEqual({ employee_nos: ['E1'] })
  })

  it('defaults to full statistics and preserves explicit scope on lightweight overview reads', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.overview(9)
    await projectManagementApi.overview(9, { management_role: 'project_admin', project_id: 30 }, false)
    await projectManagementApi.overview(9, { management_role: 'project_admin', project_id: 30 }, true)
    expect(requests[0].params).toMatchObject({ cycle_id: 9, project_id: '29', management_role: 'hrbp', include_statistics: true })
    expect(requests[1].params).toEqual({ cycle_id: 9, project_id: 30, management_role: 'project_admin', include_statistics: false })
    expect(requests[2].params).toEqual({ cycle_id: 9, project_id: 30, management_role: 'project_admin', include_statistics: true })
  })

  it('preserves indicator and comparison axes together with management scope', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.levelStatistics(9, 'sequence', undefined, 'rating:contribution')
    await projectManagementApi.comparison(9, { kind: 'history', xKey: 'rating:old', yKey: 'rating:current', historyCycleId: 8 })
    expect(requests[0].params).toMatchObject({ cycle_id: 9, project_id: '29', management_role: 'hrbp', dimension: 'sequence', indicator_key: 'rating:contribution' })
    expect(requests[1].params).toMatchObject({ cycle_id: 9, project_id: '29', management_role: 'hrbp', kind: 'history', x_key: 'rating:old', y_key: 'rating:current', history_cycle_id: 8 })
  })

  it('preserves the selected project on object paths so mismatched paths are rejected by the server', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.memberDetail(29, 'E1')
    await projectManagementApi.overview(9, { management_role: 'project_admin', project_id: 30 })
    expect(requests[0].params).toMatchObject({ cycle_id: '9', project_id: '29', management_role: 'hrbp' })
    expect(requests[1].params).toMatchObject({ cycle_id: 9, project_id: 30, management_role: 'project_admin' })
  })

  it('uses the lightweight draft check before navigation and opts the editor into lazy references', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await performanceReviewApi.taskDraftCheck(3, 'evaluation', 'E1')
    await performanceReviewApi.taskDraftCheck(4, 'work_summary', 'E1')
    await performanceReviewApi.templateTask(3, 'E1', { view: 'edit' })
    expect(requests.map(r => r.url)).toEqual(['/performance/tasks/3/template-task', '/performance/tasks/4/self-summary', '/performance/tasks/3/template-task'])
    expect(requests[0].params).toMatchObject({ view: 'draft-check', employee_no: 'E1', management_role: 'hrbp' })
    expect(requests[2].params).toMatchObject({ view: 'edit', defer_references: true, employee_no: 'E1', management_role: 'hrbp' })
  })

  it('requests drawer content without actions and scopes the separate action lookup to the same snapshot', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await projectManagementApi.memberDetail(29, 'E1', 7, '')
    await projectManagementApi.memberActions(29, 'E1', 7)
    expect(requests[0].params).toMatchObject({ include_actions: false, view: 'drawer', root_review_id: 7 })
    expect(requests[1].url).toBe('/performance/projects/29/members/E1/actions')
    expect(requests[1].params).toMatchObject({ root_review_id: 7, project_id: '29', management_role: 'hrbp', cycle_id: '9' })
  })

  it('does not scope navigation, authentication or ordinary review requests', async () => {
    const requests: Parameters<AxiosAdapter>[0][] = []
    api.defaults.adapter = async config => { requests.push(config); return response(config) }
    await api.get('/performance/navigation')
    await api.get('/performance/review/overview')
    await api.get('/performance/access-context')
    expect(requests.every(config => !config.params?.management_role)).toBe(true)
    window.history.replaceState({}, '', '/performance/review?cycle_id=9&project_id=29')
    await projectManagementApi.memberDetail(29, 'E1')
    expect(requests.at(-1)?.params?.management_role).toBeUndefined()
  })

  it('rejects an old role response after navigation and does not surface old errors', async () => {
    let finish!: () => void
    api.defaults.adapter = config => new Promise(resolve => { finish = () => resolve(response(config)) })
    const pending = projectManagementApi.overview(9)
    await vi.waitFor(() => expect(finish).toBeTypeOf('function'))
    window.history.replaceState({}, '', '/performance/project-management?cycle_id=9&management_role=project_admin&project_id=29')
    finish()
    await expect(pending).rejects.toMatchObject({ code: 'ERR_CANCELED' })

    let fail!: () => void
    api.defaults.adapter = config => new Promise((_resolve, reject) => { fail = () => reject(new AxiosError('forbidden', 'ERR_BAD_REQUEST', config, undefined, { ...response(config), status: 403, data: { detail: 'FORBIDDEN' } })) })
    const rejected = projectManagementApi.overview(9)
    await vi.waitFor(() => expect(fail).toBeTypeOf('function'))
    window.history.replaceState({}, '', '/performance/project-management?cycle_id=9&management_role=hrbp&project_id=29')
    fail()
    await expect(rejected).rejects.toMatchObject({ code: 'ERR_CANCELED' })
  })
})
