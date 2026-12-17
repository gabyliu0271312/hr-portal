import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CalibrationScopeContent from './CalibrationScopeContent.vue'
import { performanceCalibrationApi, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import PerformanceLineTabs from '../PerformanceLineTabs.vue'
import CalibrationContentSurface from './CalibrationContentSurface.vue'
import ProjectMemberListPanel from '../ProjectMemberListPanel.vue'
import PerformanceDistributionTips from '../PerformanceDistributionTips.vue'
vi.mock('@/api/performanceCalibration', async importOriginal => ({ ...await importOriginal<typeof import('@/api/performanceCalibration')>(), performanceCalibrationApi: { scopeMembers: vi.fn(), scopeFilterOptions: vi.fn(), distribution: vi.fn() } }))
const task = (key: string): PerformanceCalibrationTaskScope => ({ scope_key: key, project_id: key === 'A' ? 1 : 2, project_name: `项目${key}`, node_id: 'calibration', node_name: '校准', phase_id: `phase-${key}`, source_rule_id: `rule-${key}`, task_number: 1, scope_label: `范围${key}`, rule: null, status: 'pending', start_at: null, end_at: null, member_count: 1, can_complete: true, read_only: false })
const options = { global: { stubs: { ProjectMemberListPanel: { props: ['provider', 'filterOptionsProvider', 'cycleId', 'reviewContext', 'variant'], template: '<div><slot name="empty" /></div>' }, CalibrationTaskCompletion: true } } }
beforeEach(() => { vi.clearAllMocks(); vi.mocked(performanceCalibrationApi.distribution).mockResolvedValue({ enabled: false, total_people: 1, rated_people: 0, rules: [], lines: [] }) })
describe('scoped member/content assembly', () => {
  it('binds provider, review context, and detail events to selected API task', async () => {
    const scope = task('A')
    const wrapper = mount(CalibrationScopeContent, { props: { scope, cycleId: 3, tab: 'members' }, ...options })
    const panel = wrapper.findComponent(ProjectMemberListPanel)
    expect(wrapper.findComponent(CalibrationContentSurface).exists()).toBe(true)
    expect(wrapper.getComponent(PerformanceLineTabs).props()).toMatchObject({ embedded: true, sticky: true, flush: true })
    expect(panel.props('variant')).toBe('embedded')
    expect(wrapper.find('.calibration-content-surface .calibration-scope-content__header').exists()).toBe(true)
    const query = { page: 2, pageSize: 50, keyword: '成员', filters: { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E1'] }] } }
    await panel.props('provider')!(query)
    expect(performanceCalibrationApi.scopeMembers).toHaveBeenLastCalledWith([scope], 3, query)
    expect(panel.props('cycleId')).toBe(3)
    await panel.props('filterOptionsProvider')!('name', '成员')
    expect(performanceCalibrationApi.scopeFilterOptions).toHaveBeenLastCalledWith([scope], 3, 'name', '成员')
    expect(panel.props('reviewContext')).toEqual({ nodeId: 'calibration', state: 'all', phaseId: 'phase-A' })
    const member = { employee_no: 'E1', task_id: 42, aggregate_task_id: 17, display_name: '成员', project_id: 1 }
    panel.vm.$emit('select-member', member)
    expect(wrapper.emitted('open-member')?.[0]?.[0]).toMatchObject({ member, node: { node_type: 'calibration', executor_role_code: 'assessment.calibrator', phase_id: 'phase-A', project_id: 1, scope_key: 'A' } })
    wrapper.unmount()
  })
  it('ignores late distribution from old task and reports failed distribution independently', async () => {
    let resolve: (value: any) => void = () => {}
    vi.mocked(performanceCalibrationApi.distribution).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = mount(CalibrationScopeContent, { props: { scope: task('A'), cycleId: 3, tab: 'members' }, ...options })
    vi.mocked(performanceCalibrationApi.distribution).mockRejectedValueOnce({ response: { status: 403 } })
    await wrapper.setProps({ scope: task('B') }); await flushPromises()
    resolve({ enabled: true, total_people: 99, rated_people: 99, rules: [], lines: [] }); await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('无权查看当前任务的分布')
    expect(wrapper.findComponent(PerformanceDistributionTips).exists()).toBe(false)
    wrapper.unmount()
  })
  it('correlates only same-scope retries and logs no request or response data', async () => {
    const { api, distributionTrace } = await import('@/api/client')
    const { AxiosError, CanceledError } = await import('axios')
    const log = vi.spyOn(console, 'info').mockImplementation(() => {})
    const trace = distributionTrace()
    const path = '/performance/workbench/tasks/private-node/distribution-tips'
    const load = (mode: string) => api.get(path, { params: { scope_key: 'private-scope' }, adapter: async config => {
      if (mode === 'timeout') throw new AxiosError('private-message', 'ECONNABORTED', config)
      if (mode === 'cancel') throw Object.assign(new CanceledError('private-message'), { config })
      return { status: 200, statusText: 'OK', data: 'private-response', headers: { 'x-request-id': config.headers.get('X-Request-ID') }, config }
    } })
    try {
      await expect(trace(() => load('timeout'), () => false)).rejects.toThrow()
      const response = await trace(() => load('ok'), () => false, true)
      await expect(trace(() => load('cancel'), () => false)).rejects.toThrow()
      await trace(() => load('ok'), () => true)
      const events = log.mock.calls.filter(([tag]) => tag === 'request_trace').map(([, event]) => event as Record<string, any>)
      expect(events.map(e => e.result)).toEqual(['timeout', 'success', 'cancel', 'stale'])
      expect(events.map(e => e.attempt)).toEqual(['first', 'retry', 'first', 'first'])
      expect(events[1].operation_id).toBe(events[0].operation_id)
      expect(events[2].operation_id).not.toBe(events[1].operation_id)
      expect(new Set(events.map(e => e.request_id)).size).toBe(4)
      expect(response.config.headers.get('X-Operation-ID')).toBe(events[0].operation_id)
      expect(response.config.headers.get('X-Request-Attempt')).toBe('retry')
      expect(events[1]).toMatchObject({ request_id: response.headers['x-request-id'], status: 200 })
      expect(JSON.stringify(events)).not.toContain('private-')
    } finally { log.mockRestore() }
  })
  it('labels absent analysis integration without rendering a success placeholder', () => {
    const wrapper = mount(CalibrationScopeContent, { props: { scope: task('A'), cycleId: 3, tab: 'matrix' }, ...options })
    expect(wrapper.text()).toContain('矩阵分析尚未接入当前校准任务')
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(false)
    wrapper.unmount()
  })
})
