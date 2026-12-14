import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, onMounted } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { api } from '@/api/client'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { performanceCalibrationApi } from '@/api/performanceCalibration'
import CalibrationScopeAnalysis from './CalibrationScopeAnalysis.vue'
import ProjectPerformanceMatrix from '../ProjectPerformanceMatrix.vue'
import ProjectStatisticsReportPanel from '../ProjectStatisticsReportPanel.vue'
import PerformanceMemberFilter from '../PerformanceMemberFilter.vue'
import PerformanceSearchSelect from '../PerformanceSearchSelect.vue'

vi.mock('@/api/client', () => ({ api: { get: vi.fn() } }))
const scope = { scope_key: 'scope-a', project_id: 10, node_id: 'calibration', phase_id: 'phase-a' }
const otherScope = { scope_key: 'scope-b', project_id: 20, node_id: 'calibration', phase_id: 'phase-b' }
const ratings = [{ key: 'excellent', label: '优秀', color: null }, { key: 'normal', label: '符合要求', color: null }, { key: 'improve', label: '待改进', color: null }]
const matrix = { source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 1, completed_count: 1, pending_count: 0, ratings, pending_rows: [], completed_rows: [], indicators: [{ key: 'rating:one', label: '贡献' }, { key: 'rating:two', label: '协作' }], indicatorKey: 'rating:one' }
const member = { id: 123, task_id: 987, employee_no: 'E1', display_name: '成员', can_view_detail: true, ...otherScope }
const global = { stubs: {
  ProjectPerformanceMatrix: defineComponent({ name: 'ProjectPerformanceMatrix', props: ['provider', 'peopleProvider', 'filterEnabled', 'filterActive'], emits: ['open-member', 'filter'], setup(props) { onMounted(() => props.provider()) }, template: '<button class="matrix-person" @click="$emit(\'open-member\', {project_id:20,employee_no:\'E1\',can_view_detail:true})">成员</button>' }),
  ProjectStatisticsReportPanel: { name: 'ProjectStatisticsReportPanel', props: ['provider', 'comparisonProvider', 'peopleProvider', 'allowComments', 'allowExamples', 'filterEnabled', 'filterActive'], emits: ['open-member', 'filter'], template: '<button class="report-filter" @click="$emit(\'filter\', $event)">筛选</button>' },
  PerformanceMemberFilter: { name: 'PerformanceMemberFilter', props: ['visible', 'optionsProvider', 'modelValue'], emits: ['apply'], template: '<div />' },
  PerformanceSearchSelect: true,
} }
beforeEach(() => { vi.mocked(api.get).mockReset().mockResolvedValue({ data: matrix }) })

describe('calibration shared analysis contracts', () => {
  it('uses the server matrix with complete configured ratings and original scope keys', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scope, cycleId: 3, tab: 'matrix' }, global })
    await flushPromises()
    expect(api.get).toHaveBeenCalledWith('/performance/review/calibration-analysis/matrix', { params: expect.objectContaining({ cycle_id: 3, scope_keys: '["scope-a"]' }) })
    const provider = wrapper.getComponent(ProjectPerformanceMatrix).props('provider')!
    expect((await provider()).ratings).toEqual(ratings)
    expect(wrapper.getComponent(PerformanceSearchSelect).props('options')).toEqual([{ value: 'rating:one', label: '贡献' }, { value: 'rating:two', label: '协作' }])
    expect(wrapper.getComponent(PerformanceSearchSelect).props('modelValue')).toBe('rating:one')
    wrapper.getComponent(PerformanceSearchSelect).vm.$emit('update:modelValue', 'rating:two')
    await flushPromises()
    await wrapper.getComponent(ProjectPerformanceMatrix).props('provider')!()
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params.indicator_key).toBe('rating:two')
    wrapper.unmount()
  })

  it('re-resolves the real calibration task rather than treating a member root id as task id', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, otherScope], cycleId: 3, tab: 'matrix' }, global })
    await flushPromises()
    vi.mocked(api.get).mockResolvedValueOnce({ data: { items: [member], total: 1 } })
    await wrapper.get('.matrix-person').trigger('click'); await flushPromises()
    expect(wrapper.emitted('open-member')?.[0]?.[0]).toMatchObject({ node: { scope_key: 'scope-b', project_id: 20, node_id: 'calibration', phase_id: 'phase-b' }, member: { task_id: 987, id: 123 } })
    expect(vi.mocked(api.get).mock.lastCall?.[0]).toBe('/performance/review/calibration-analysis/members')
    wrapper.unmount()
  })

  it('hides zero-person rows in all five calibration statistics detail sections', async () => {
    vi.mocked(api.get).mockImplementation(async (url, config) => {
      if (String(url).endsWith('/filter-options')) return { data: { fields: [] } }
      const dimension = config?.params.dimension
      return { data: {
        source: 'api', dimension, rowLabel: '分类', showSummary: true, totalParticipants: 1,
        ratings, distribution: { normal: 1 }, departments: [
          { id: `${dimension}:empty`, name: '零人分类', counts: { normal: 0 } },
          { id: `${dimension}:missing`, name: '--', counts: { normal: 1 } },
        ],
      } }
    })
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, otherScope], cycleId: 3, tab: 'report' }, global: { plugins: [createPinia()], stubs: { PerformanceSearchSelect: true } } })
    try {
      await flushPromises()
      for (const dimension of ['department', 'team', 'sequence', 'level', 'tenure']) {
        await wrapper.get(`[data-key="${dimension}"]`).trigger('click')
        await flushPromises()
        const names = wrapper.get(`[data-report-section="${dimension}"]`).findAll('.matrix-department-name').map(cell => cell.text())
        expect(names).toEqual(['汇总', '--'])
      }
    } finally { wrapper.unmount() }
  })

  it('routes statistics, comparisons and both drilldowns only through calibration APIs', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scope, cycleId: 3, tab: 'report' }, global })
    const report = wrapper.getComponent(ProjectStatisticsReportPanel)
    await report.props('provider')!({ cycleId: 3, dimension: 'sequence', indicatorKey: 'rating:two' })
    expect(vi.mocked(api.get).mock.lastCall?.[0]).toBe('/performance/review/calibration-analysis/statistics')
    await report.props('comparisonProvider')!({ kind: 'history', historyCycleId: 2, xKey: 'old', yKey: 'rating:one' })
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params).toMatchObject({ history_cycle_id: 2, x_key: 'old', y_key: 'rating:one' })
    await report.props('peopleProvider')!({ type: 'statistics', dimension: 'sequence', ratingKey: 'excellent' }, { page: 2, pageSize: 50 })
    expect(vi.mocked(api.get).mock.lastCall?.[0]).toBe('/performance/review/calibration-analysis/statistics-members')
    expect(report.props()).toMatchObject({ allowComments: false, allowExamples: false, filterEnabled: true })
    await wrapper.setProps({ tab: 'matrix' }); await flushPromises()
    await wrapper.getComponent(ProjectPerformanceMatrix).props('peopleProvider')!({ level: 'P5', ratingKey: 'normal', bu: '' }, { page: 1, pageSize: 50 })
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params).toMatchObject({ matrix_level: 'P5', matrix_rating: 'normal', matrix_bu: '' })
    expect(vi.mocked(api.get).mock.calls.every(([url]) => String(url).startsWith('/performance/review/calibration-analysis/'))).toBe(true)
    wrapper.unmount()
  })

  it('applies the same scoped filters to analysis and drilldown without management candidates', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scope, cycleId: 3, tab: 'report' }, global })
    await wrapper.get('.report-filter').trigger('click')
    expect(wrapper.getComponent(PerformanceMemberFilter).props('visible')).toBe(true)
    await wrapper.getComponent(PerformanceMemberFilter).props('optionsProvider')!('department', '研发')
    expect(vi.mocked(api.get).mock.lastCall?.[0]).toBe('/performance/review/calibration-analysis/filter-options')
    const filters = { logic: 'and' as const, conditions: [{ key: 'department', op: 'in' as const, values: ['研发'] }] }
    wrapper.getComponent(PerformanceMemberFilter).vm.$emit('apply', filters); await flushPromises()
    const report = wrapper.getComponent(ProjectStatisticsReportPanel)
    await report.props('provider')!({ cycleId: 3, dimension: 'department' })
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params.filters).toBe(JSON.stringify(filters))
    await report.props('peopleProvider')!({ type: 'statistics', dimension: 'department' }, { page: 1, pageSize: 50 })
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params.filters).toBe(JSON.stringify(filters))
    wrapper.unmount()
  })

  it('rejects stale detail responses after identity or scope changes', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, otherScope], cycleId: 3, tab: 'matrix' }, global })
    await flushPromises()
    let resolve!: (value: unknown) => void
    vi.mocked(api.get).mockReturnValueOnce(new Promise(done => { resolve = done }))
    await wrapper.get('.matrix-person').trigger('click')
    employeeSwitchEpoch.value++; await flushPromises()
    resolve({ data: { items: [member], total: 1 } }); await flushPromises()
    expect(wrapper.emitted('open-member')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not fetch details for a denied member or invent missing task ids', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, otherScope], cycleId: 3, tab: 'matrix' }, global })
    await flushPromises(); vi.mocked(api.get).mockClear()
    wrapper.getComponent(ProjectPerformanceMatrix).vm.$emit('open-member', { employee_no: 'E1', project_id: 20, can_view_detail: false })
    await flushPromises(); expect(api.get).not.toHaveBeenCalled()
    vi.mocked(api.get).mockResolvedValueOnce({ data: { items: [{ ...member, task_id: undefined }], total: 1 } })
    await wrapper.get('.matrix-person').trigger('click'); await flushPromises()
    expect(wrapper.emitted('open-member')).toBeUndefined()
    expect(wrapper.text()).toContain('暂无可查看的校准任务')
    wrapper.unmount()
  })
})
