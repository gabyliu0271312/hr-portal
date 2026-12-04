import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CalibrationAllPeople from './CalibrationAllPeople.vue'
import ProjectMemberListPanel from '../ProjectMemberListPanel.vue'
import CalibrationScopeAnalysis from './CalibrationScopeAnalysis.vue'
import { performanceCalibrationApi, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import { projectManagementApi } from '@/api/performance'

const scope = (key: string, projectId = 1): PerformanceCalibrationTaskScope => ({ scope_key: key, project_id: projectId, project_name: '项目', node_id: 'calibration', node_name: '校准', phase_id: 'phase', source_rule_id: key, task_number: 1, scope_label: '项目全员', rule: null, status: 'pending', start_at: null, end_at: null, member_count: 1, can_complete: true, read_only: false })
const member = (projectId: number, scopeKey: string) => ({ id: 500 + projectId, root_review_id: 500 + projectId, task_id: 100 + projectId, project_id: projectId, node_id: 'calibration', phase_id: 'phase', scope_key: scopeKey, can_view_detail: true, employee_no: 'E1', display_name: '同一员工', status: 'completed', due_at: null, avatar_url: null, rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null })
const page = (items = [member(1, 'a')], total = items.length) => ({ items, total, page: 1, page_size: 50 })
afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })

describe('all authorized calibration people', () => {
  it('renders only the selected existing member or aggregate analysis panel', async () => {
    const load = vi.spyOn(performanceCalibrationApi, 'scopeMembers')
    const fields = vi.spyOn(performanceCalibrationApi, 'scopeFilterOptions').mockResolvedValue({ fields: [] })
    const tasks = [scope('a'), scope('b', 2)]
    const wrapper = mount(CalibrationAllPeople, { props: { tasks, cycleId: 1 }, global: { stubs: { ProjectMemberListPanel: true, CalibrationScopeAnalysis: true } } })
    expect(wrapper.getComponent(ProjectMemberListPanel).props('variant')).toBe('embedded')
    const provider = wrapper.getComponent(ProjectMemberListPanel).props('filterOptionsProvider')
    expect(fields).toHaveBeenCalledTimes(1)
    expect(wrapper.findComponent(CalibrationScopeAnalysis).exists()).toBe(false)
    await wrapper.setProps({ tab: 'matrix' })
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(false)
    const analysis = wrapper.getComponent(CalibrationScopeAnalysis)
    expect(analysis.props()).toMatchObject({ scopes: tasks, cycleId: 1, tab: 'matrix' })
    const payload = { node: { project_id: 2, node_id: 'calibration', phase_id: 'phase', scope_key: 'b' }, member: member(2, 'b') }
    analysis.vm.$emit('open-member', payload)
    expect(wrapper.emitted('open-member')?.[0]?.[0]).toEqual(payload)
    await wrapper.setProps({ tab: 'report' })
    expect(wrapper.getComponent(CalibrationScopeAnalysis).props()).toMatchObject({ tab: 'report', filterOptionsProvider: provider })
    expect(fields).toHaveBeenCalledTimes(1)
    expect(load).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('uses one server-paged scope request and real public table clicks retain the real task context', async () => {
    const tasks = [scope('a'), scope('b'), scope('c', 2)]
    const load = vi.spyOn(performanceCalibrationApi, 'scopeMembers').mockResolvedValue(page([member(1, 'a'), member(2, 'c')], 120))
    vi.spyOn(performanceCalibrationApi, 'scopeFilterOptions').mockResolvedValue({ fields: [] })
    const wrapper = mount(CalibrationAllPeople, { attachTo: document.body, props: { tasks, cycleId: 1 } })
    await flushPromises()
    expect(load).toHaveBeenCalledTimes(1)
    expect(load).toHaveBeenCalledWith(tasks, 1, expect.objectContaining({ page: 1, pageSize: 50 }))
    expect(wrapper.getComponent(ProjectMemberListPanel).props('reviewContext')).toBeUndefined()
    const row = wrapper.findAll('.ui-table__row:not(.ui-table__row--state)')[1]
    expect(row).toBeTruthy()
    await row.trigger('click')
    expect(wrapper.emitted('open-member')?.[0]?.[0]).toMatchObject({ node: { node_type: 'calibration', project_id: 2, scope_key: 'c' }, member: { task_id: 102, root_review_id: 502, project_id: 2, employee_no: 'E1' } })
    wrapper.unmount()
  })

  it('searches across only the active calibration scopes and applies the exact employee on selection', async () => {
    const tasks = [scope('a'), scope('b', 2)]
    const target = { ...member(2, 'b'), employee_no: 'E10' }
    const load = vi.spyOn(performanceCalibrationApi, 'scopeMembers').mockImplementation(async (_scopes, _cycleId, query) =>
      query.employeeNo ? page([target]) : query.keyword ? page([target]) : page([member(1, 'a'), target]))
    const cyclePeople = vi.spyOn(projectManagementApi, 'searchCyclePeople')
    const wrapper = mount(CalibrationAllPeople, { props: { tasks, cycleId: 1 } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    const input = wrapper.get('input[role="combobox"][aria-label="搜索成员"]')
    await input.setValue('E10')
    await vi.waitFor(() => expect(load).toHaveBeenLastCalledWith(tasks, 1, { keyword: 'E10', page: 1, pageSize: 50 }))
    await flushPromises()
    expect(table.props('total')).toBe(2)
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(load).toHaveBeenLastCalledWith(tasks, 1, expect.objectContaining({ employeeNo: 'E10', keyword: undefined, page: 1 }))
    expect(table.props('rows')).toEqual([target])
    expect(cyclePeople).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not open rows denied by the server or fall back to management after a scope error', async () => {
    const load = vi.spyOn(performanceCalibrationApi, 'scopeMembers').mockResolvedValue(page([{ ...member(1, 'a'), can_view_detail: false }]))
    vi.spyOn(performanceCalibrationApi, 'scopeFilterOptions').mockResolvedValue({ fields: [] })
    const management = vi.spyOn(projectManagementApi, 'cycleMembers')
    const wrapper = mount(CalibrationAllPeople, { props: { tasks: [scope('a')], cycleId: 1 } })
    await flushPromises()
    await wrapper.get('.ui-table__row:not(.ui-table__row--state)').trigger('click')
    expect(wrapper.emitted('open-member')).toBeUndefined()
    load.mockRejectedValueOnce({ response: { status: 403 } })
    await wrapper.setProps({ tasks: [scope('b')] }); await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    expect(management).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('ignores a late old-cycle page after the public list is remounted', async () => {
    let resolve!: (value: ReturnType<typeof page>) => void
    vi.spyOn(performanceCalibrationApi, 'scopeMembers').mockReturnValueOnce(new Promise(done => { resolve = done })).mockResolvedValueOnce(page([{ ...member(2, 'b'), display_name: '新范围员工' }]))
    vi.spyOn(performanceCalibrationApi, 'scopeFilterOptions').mockResolvedValue({ fields: [] })
    const wrapper = mount(CalibrationAllPeople, { props: { tasks: [scope('a')], cycleId: 1 } })
    await wrapper.setProps({ cycleId: 2, tasks: [scope('b', 2)] }); await flushPromises()
    resolve(page()); await flushPromises()
    expect(wrapper.text()).toContain('新范围员工')
    expect(wrapper.text()).not.toContain('同一员工')
    wrapper.unmount()
  })
})
