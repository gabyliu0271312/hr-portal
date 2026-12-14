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
import * as filterSettingsApi from '@/api/performanceFieldSettings'
import PerformanceWorkspaceFilter from '../PerformanceWorkspaceFilter.vue'
import PerformanceSearchSelect from '../PerformanceSearchSelect.vue'

vi.mock('@/api/client', () => ({ api: { get: vi.fn() }, getToken: () => null }))
const scope = { scope_key: 'scope-a', project_id: 10, node_id: 'calibration', phase_id: 'phase-a' }
const otherScope = { scope_key: 'scope-b', project_id: 20, node_id: 'calibration', phase_id: 'phase-b' }
const ratings = [{ key: 'excellent', label: '优秀', color: null }, { key: 'normal', label: '符合要求', color: null }, { key: 'improve', label: '待改进', color: null }]
const matrix = { source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 1, completed_count: 1, pending_count: 0, ratings, pending_rows: [], completed_rows: [], indicators: [{ key: 'rating:one', label: '贡献' }, { key: 'rating:two', label: '协作' }], indicatorKey: 'rating:one' }
const member = { id: 123, task_id: 987, employee_no: 'E1', display_name: '成员', can_view_detail: true, ...otherScope }
const global = { stubs: {
  ProjectPerformanceMatrix: defineComponent({ name: 'ProjectPerformanceMatrix', props: ['provider', 'peopleProvider'], emits: ['open-member'], setup(props) { onMounted(() => props.provider()); return { member } }, template: '<button class="matrix-person" @click="$emit(\'open-member\', member)">成员</button>' }),
  ProjectStatisticsReportPanel: { name: 'ProjectStatisticsReportPanel', components: { PerformanceWorkspaceFilter }, props: ['provider', 'comparisonProvider', 'peopleProvider', 'allowComments', 'allowExamples', 'cycleId', 'filters', 'filterOptionsProvider'], emits: ['update:filters'], template: '<PerformanceWorkspaceFilter :cycle-id="cycleId" :model-value="filters" :options-provider="filterOptionsProvider" @update:model-value="$emit(\'update:filters\', $event)" />' },
  PerformanceSearchSelect: true,
} }
beforeEach(() => {
  vi.mocked(api.get).mockReset().mockImplementation(async url => ({ data: String(url).endsWith('/filter-options') ? { fields: [] } : matrix }))
  vi.spyOn(filterSettingsApi, 'getPerformanceFilterConditions').mockResolvedValue([])
})

describe('calibration shared analysis contracts', () => {
  it('uses the server matrix with complete configured ratings and original scope keys', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scope, cycleId: 3, tab: 'matrix' }, global: { stubs: { PerformanceSearchSelect: true } } })
    await flushPromises()
    expect(api.get).toHaveBeenCalledWith('/performance/review/calibration-analysis/matrix', { params: expect.objectContaining({ cycle_id: 3, scope_keys: '["scope-a"]' }) })
    const selector = wrapper.findAllComponents(PerformanceSearchSelect).find(component => component.attributes('aria-label') === '评估维度')!
    expect(selector.props('options')).toMatchObject([{ value: 'rating:one', label: '贡献' }, { value: 'rating:two', label: '协作' }])
    expect(selector.props('modelValue')).toBe('rating:one')
    selector.vm.$emit('update:modelValue', 'rating:two')
    await flushPromises()
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params.indicator_key).toBe('rating:two')
    wrapper.unmount()
  })

  it.each(['matrix', 'report'] as const)('resolves exactly one employee and the clicked scope/task from %s', async tab => {
    const filters = { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E1'] }] }
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, { ...scope, project_id: 20 }, otherScope], cycleId: 3, tab, filters }, global })
    await flushPromises()
    vi.mocked(api.get).mockClear().mockResolvedValueOnce({ data: { items: [member], total: 1 } })
    wrapper.getComponent(tab === 'matrix' ? ProjectPerformanceMatrix : ProjectStatisticsReportPanel).vm.$emit('open-member', member)
    await flushPromises()
    expect(wrapper.emitted('open-member')?.[0]?.[0]).toMatchObject({ node: { scope_key: 'scope-b', project_id: 20, node_id: 'calibration', phase_id: 'phase-b' }, member: { task_id: 987, id: 123 } })
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(vi.mocked(api.get).mock.lastCall).toEqual(['/performance/review/calibration-analysis/members', { params: expect.objectContaining({ cycle_id: 3, scope_keys: '["scope-b"]', employee_no: 'E1', keyword: undefined, page: 1, page_size: 1, filters: JSON.stringify(filters) }) }])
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
    expect(report.props()).toMatchObject({ allowComments: false, allowExamples: false })
    await wrapper.setProps({ tab: 'matrix' }); await flushPromises()
    await wrapper.getComponent(ProjectPerformanceMatrix).props('peopleProvider')!({ level: 'P5', ratingKey: 'normal', bu: '' }, { page: 1, pageSize: 50 })
    expect(vi.mocked(api.get).mock.lastCall?.[1]?.params).toMatchObject({ matrix_level: 'P5', matrix_rating: 'normal', matrix_bu: '' })
    expect(vi.mocked(api.get).mock.calls.every(([url]) => String(url).startsWith('/performance/review/calibration-analysis/'))).toBe(true)
    wrapper.unmount()
  })

  it('applies the same scoped filters to analysis and drilldown without management candidates', async () => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scope, cycleId: 3, tab: 'report' }, global })
    await flushPromises()
    expect(wrapper.get('.filter-button').attributes('disabled')).toBeUndefined()
    const workspace = wrapper.getComponent(PerformanceWorkspaceFilter)
    await workspace.props('optionsProvider')!('department', '研发')
    expect(vi.mocked(api.get).mock.lastCall?.[0]).toBe('/performance/review/calibration-analysis/filter-options')
    const filters = { logic: 'and' as const, conditions: [{ key: 'department', op: 'in' as const, values: ['研发'] }] }
    workspace.vm.$emit('update:modelValue', filters); await flushPromises()
    expect(vi.mocked(api.get).mock.calls.filter(([url, config]) => String(url).endsWith('/filter-options') && config?.params.fields_only)).toHaveLength(1)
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

  it.each([{ task_id: undefined }, { task_id: 123 }, { project_id: 10 }, { phase_id: 'phase-a' }, { node_id: 'other' }, { scope_key: 'scope-a' }, { employee_no: 'E10' }, { can_view_detail: false }])('does not open a mismatched member or continue paging: %o', async mismatch => {
    const wrapper = mount(CalibrationScopeAnalysis, { props: { scopes: [scope, otherScope], cycleId: 3, tab: 'matrix' }, global })
    await flushPromises(); vi.mocked(api.get).mockClear()
    wrapper.getComponent(ProjectPerformanceMatrix).vm.$emit('open-member', { employee_no: 'E1', project_id: 20, can_view_detail: false })
    await flushPromises(); expect(api.get).not.toHaveBeenCalled()
    vi.mocked(api.get).mockResolvedValueOnce({ data: { items: [{ ...member, ...mismatch }], total: 1 } })
    await wrapper.get('.matrix-person').trigger('click'); await flushPromises()
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('open-member')).toBeUndefined()
    expect(wrapper.text()).toContain('暂无可查看的校准任务')
    wrapper.unmount()
  })
})
