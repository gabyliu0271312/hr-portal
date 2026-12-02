import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/api/client'
import { performanceProjectApi } from '@/api/performance'
import type { PerformanceWorkflowNode } from '@/api/performance'
import PerformanceCalibrationDetailScreen from './PerformanceCalibrationDetailScreen.vue'
import PerformanceCalibrationDetailTable from './PerformanceCalibrationDetailTable.vue'
import PerformanceExportButton from './PerformanceExportButton.vue'
import PerformanceCalibrationDetailFilter from './PerformanceCalibrationDetailFilter.vue'
import PerformanceCalibrationPeopleScreen from './PerformanceCalibrationPeopleScreen.vue'
import PerformanceCalibrationRuleSummary from './PerformanceCalibrationRuleSummary.vue'
import { normalizeCalibrationPersonLabel, summarizeCalibrationRule } from './performanceCalibrationRuleSummary'
import PerformanceProjectFlowSettings from './PerformanceProjectFlowSettings.vue'
import PerformanceCalibrationConditionGroup from './PerformanceCalibrationConditionGroup.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceDateTimeField from './PerformanceDateTimeField.vue'
import PerformanceCalibrationRuleDrawer from './PerformanceCalibrationRuleDrawer.vue'
import PerformanceProject360InviteSettingsDrawer from './PerformanceProject360InviteSettingsDrawer.vue'
import { initializeProjectFlow } from './performanceProjectCalibration'

const node = (node_type: string, order: number, executor_role_code: string | null = 'assessment.reviewee'): PerformanceWorkflowNode => ({
  node_id: `${node_type}-${order}`,
  node_type,
  name: ({
    work_summary: '工作总结环节',
    reviewer_360_invite: '360°邀请环节',
    reviewer_360_confirm: '360°确认环节',
    evaluation: '评估型环节',
    calibration: '校准环节',
    result_communication: '结果沟通环节',
    result_view: '绩效结果查看环节',
    result_reconsideration: '结果复议处理',
  } as Record<string, string>)[node_type] || node_type,
  description: '',
  order,
  executor_types: [],
  executor_label: '被评估人',
  executor_role_code,
  evaluation_type: null,
  include_final_result: false,
  system: false,
  allow_invite_other_executors: false,
  invite_executor_scope: 'ALL',
  invite_executor_types: [],
  require_previous_node_completion: false,
})
const reviewer360Node = (order: number) => node('evaluation', order, 'assessment.reviewer_360')

describe('PerformanceProjectFlowSettings', () => {
  beforeEach(() => {
    vi.spyOn(performanceProjectApi, 'calibrationPreview').mockResolvedValue({})
    vi.spyOn(performanceProjectApi, 'calibrationRulePreview').mockResolvedValue({ subject_group_counts: [], scope_group_counts: [], total_count: 0, selected: [], people: [] })
  })
  afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })
  it('opens calibration details for the selected node with the current project payload', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [node('calibration', 1)], projectId: 12, projectPayload: { name: '项目', description: null, administrators: [] } },
      global: { stubs: { PerformanceCalibrationDetailScreen: true } },
    })
    await wrapper.findAll('button').find(button => button.text() === '查看校准详情')!.trigger('click')
    const detail = wrapper.getComponent(PerformanceCalibrationDetailScreen)
    expect(detail.props('projectId')).toBe(12)
    expect(detail.props('nodeId')).toBe('calibration-1')
    expect(detail.props('payload')?.flow_settings?.node_settings['calibration-1']?.calibration).toBeDefined()
    detail.vm.$emit('update:modelValue', false)
    await wrapper.vm.$nextTick()
    expect(wrapper.findComponent(PerformanceCalibrationDetailScreen).exists()).toBe(false)
    wrapper.unmount()
  })

  it('passes project context and the current flow draft to the calibration rule editor', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [node('calibration', 1)], projectId: 12, projectPayload: { name: '项目', description: null, administrators: [] } },
      global: { stubs: { PerformanceCalibrationRuleDrawer: true } },
    })
    await wrapper.findAll('button').find(button => button.text().includes('添加校准规则'))!.trigger('click')
    const editor = wrapper.getComponent(PerformanceCalibrationRuleDrawer)
    expect(editor.props('projectId')).toBe(12)
    expect(editor.props('projectPayload')).toMatchObject({ name: '项目', flow_settings: { node_settings: { 'calibration-1': { calibration: expect.anything() } } } })
    wrapper.unmount()
  })

  it.each(['PROJECT_ALL', 'RULE'] as const)('does not restart %s rule previews on the parent clock tick', async scope => {
    vi.useFakeTimers()
    const preview = vi.mocked(performanceProjectApi.calibrationRulePreview).mockResolvedValue({ subject_group_counts: [1], scope_group_counts: [3], total_count: 3, selected: [], people: [] })
    const rule = { subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope, allow_authorize: false,
      subject_groups: [{ conditions: [{ field: 'employee' as const, operator: 'INCLUDE' as const, values: ['H1'] }] }],
      scope_groups: [{ conditions: [{ field: 'calibrator_relation' as const, operator: 'INCLUDE' as const, values: ['ALL_SUBORDINATES'] }] }],
    }
    const wrapper = mount(PerformanceProjectFlowSettings, { props: {
      nodes: [node('calibration', 1)], projectId: 12, projectPayload: { name: '项目', description: null, administrators: [] },
      modelValue: { node_settings: { 'calibration-1': { calibration: { force_distribution_enabled: false, phases: [{ phase_id: 'p1', rules: [rule] }] } } }, node_times: {} },
    } })
    try {
      await wrapper.findAll('.rule-actions button').find(button => button.text() === '编辑')!.trigger('click')
      await vi.advanceTimersByTimeAsync(500)
      await flushPromises()
      expect(preview).toHaveBeenCalledTimes(1)
      for (let tick = 0; tick < 4; tick++) {
        await vi.advanceTimersByTimeAsync(1000)
        await flushPromises()
        expect(document.body.querySelector('.calibration-rule-preview-status')).toBeNull()
        expect(document.body.querySelector('.calibration-rule-total__number')?.textContent).toBe('3')
      }
      expect(preview).toHaveBeenCalledTimes(1)
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('shows rule sources in batches of five and filters without double-counting reviewees', async () => {
    const assignments = Array.from({ length: 12 }, (_, index) => ({ handler_ref: `H${index}`, employee_no: 'E1', allow_authorize: false }))
    const details = { role_code: 'assessment.calibrator' as const, evaluated_count: 2, assigned_count: 1, unassigned_count: 1, evaluated_employee_nos: ['E1', 'E2'], people: [], phases: [{ phase_id: 'p1', assignments, rule_sources: [{ rule_id: 'r1', rule: { subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false }, assignments }] }] }
    const wrapper = mount(PerformanceCalibrationDetailTable, { props: { details, loading: false, error: '', calibrators: [], reviewees: [], organizations: [] } })
    expect(wrapper.findAll('.calibration-person-row')).toHaveLength(5)
    expect(wrapper.get('.calibration-group-row').text()).toContain('被评估人 1 人')
    expect(wrapper.get('.calibration-more').text()).toBe('展开更多（7）')
    await wrapper.get('.calibration-more').trigger('click')
    expect(wrapper.findAll('.calibration-person-row')).toHaveLength(10)
    expect(wrapper.get('.calibration-more').text()).toBe('展开更多（2）')
    await wrapper.setProps({ calibrators: ['H0'] })
    expect(wrapper.findAll('.calibration-person-row')).toHaveLength(1)
    await wrapper.get('.calibration-group-toggle').trigger('click')
    expect(wrapper.find('.calibration-person-row').exists()).toBe(false)
    wrapper.unmount()
  })

  it('uses the requested node and opens only unassigned snapshot employees', async () => {
    const person = (employee_no: string) => ({ employee_no, display_name: employee_no, hire_date: null, company_org: null, department_2: null, department_3: null, hrbp_name: null, direct_supervisor_name: null, dotted_supervisor_name: null, department: null, leaf_department: null, job_family: null, job_category: null, standard_position: null, employment_status: null })
    const detail = { role_code: 'assessment.calibrator' as const, evaluated_count: 2, assigned_count: 1, unassigned_count: 1, evaluated_employee_nos: ['E1', 'E2'], people: [person('E1'), person('E2')], phases: [{ phase_id: 'p1', assignments: [{ handler_ref: 'H1', employee_no: 'E1', allow_authorize: false }], rule_sources: null }] }
    const api = vi.spyOn(performanceProjectApi, 'calibrationDetails').mockResolvedValue({ other: { ...detail, assigned_count: 0 }, calibration: detail })
    const wrapper = mount(PerformanceCalibrationDetailScreen, { props: { modelValue: true, projectId: 12, nodeId: 'calibration', payload: { name: '项目', description: null, administrators: [] }, stats: null, organizations: [] }, global: { stubs: { PerformanceCalibrationPeopleScreen: true } } })
    await flushPromises()
    expect(api).toHaveBeenCalledWith(12, expect.objectContaining({ name: '项目' }))
    expect(wrapper.get('.calibration-detail-toolbar').text()).toContain('1 人已分配给 1 个校准人')
    expect(wrapper.text()).toContain('历史快照未保留规则来源')
    await wrapper.get('.unassigned-count').trigger('click')
    expect(wrapper.getComponent(PerformanceCalibrationPeopleScreen).props('people').map((row: any) => row.employee_no)).toEqual(['E2'])
    wrapper.unmount()
  })

  it('exports one reviewee per row with snapshot fields, all stage columns and deduplicated calibrators', async () => {
    const person = (employee_no: string, display_name = employee_no) => ({ employee_no, display_name, hire_date: null, company_org: null, department: null, department_2: null, department_3: null, hrbp_name: null, direct_supervisor_name: null, dotted_supervisor_name: null, leaf_department: null, job_family: null, job_category: null, standard_position: null, employment_status: null })
    const assignment = (handler_ref: string, employee_no = 'E1') => ({ handler_ref, employee_no, allow_authorize: false })
    const first = [assignment('H1'), assignment('H1'), assignment('H2'), assignment('H1', 'E2')]
    const rule = { subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false }
    const detail = {
      role_code: 'assessment.calibrator' as const, evaluated_count: 3, assigned_count: 2, unassigned_count: 1,
      evaluated_employee_nos: ['E1', 'E2', 'E3', 'E1'],
      people: [{ ...person('E1', '员工甲'), hire_date: '2022-03-04', company_org: '公司甲', department: '部门一', department_2: '部门二', department_3: '部门三', hrbp_name: 'HR甲' }, person('E2'), person('E3'), person('H1', '校准甲'), person('H2', '校准乙')],
      phases: [
        { phase_id: 'p1', assignments: first, rule_sources: [{ rule_id: 'r1', rule, assignments: first }, { rule_id: 'r2', rule, assignments: [assignment('H2')] }] },
        { phase_id: 'p2', assignments: [assignment('H2')], rule_sources: null },
        { phase_id: 'p3', assignments: [], rule_sources: [] },
      ],
    }
    vi.spyOn(performanceProjectApi, 'calibrationDetails').mockResolvedValue({ calibration: detail })
    const wrapper = mount(PerformanceCalibrationDetailScreen, { props: { modelValue: true, projectId: 12, nodeId: 'calibration', payload: { name: '项目', description: null, administrators: [] }, stats: null, organizations: [] } })
    await flushPromises()
    const exportRows = wrapper.getComponent(PerformanceExportButton).props('loadRows')
    const rows = await exportRows()
    expect(rows[0]).toEqual(['工号', '姓名', '入职时间', '公司级组织', '一级部门', '二级部门', '三级部门', 'HRBP', '校准规则', '第一阶段校准人', '第二阶段校准人', '第三阶段校准人'])
    expect(rows).toHaveLength(4)
    expect(rows.every(row => row.length === rows[0].length)).toBe(true)
    expect(rows[1]).toEqual(['E1', '员工甲', '2022-03-04', '公司甲', '部门一', '部门二', '部门三', 'HR甲', '第一阶段 - 校准规则 1；第一阶段 - 校准规则 2；第二阶段：历史快照未保留规则来源', '校准甲、校准乙', '校准乙', '--'])
    expect(rows[3]).toEqual(['E3', 'E3', '--', '--', '--', '--', '--', '--', '--', '--', '--', '--'])
    wrapper.getComponent(PerformanceCalibrationDetailFilter).vm.$emit('apply', ['H2'], [])
    await wrapper.vm.$nextTick()
    const filtered = await exportRows()
    expect(filtered).toHaveLength(2)
    expect(filtered[1][9]).toBe('校准乙')
    wrapper.getComponent(PerformanceCalibrationDetailFilter).vm.$emit('apply', [], ['E3'])
    await wrapper.vm.$nextTick()
    expect((await exportRows()).map(row => row[0])).toEqual(['工号', 'E3'])
    wrapper.unmount()
  })

  it.each(['click', 'keyboard'])('closes reconsideration search and focuses after the selected name on %s', async method => {
    const search = vi.spyOn(performanceProjectApi, 'searchEvaluatorPeople').mockResolvedValue([{ value: 'E002', label: '李四', sub_label: '总部/研发' }])
    const wrapper = mount(PerformanceProjectFlowSettings, {
      attachTo: document.body,
      props: {
        nodes: [node('result_reconsideration', 1)], cycleId: 12, projectStatus: 'DRAFT',
        peopleOptions: [{ value: 'E001', label: '张三（E001）' }],
        modelValue: { node_settings: { 'result_reconsideration-1': { result_reconsideration: { handler_employee_nos: ['E001'] } } }, node_times: {} },
      },
    })
    const picker = wrapper.getComponent(PerformancePersonSelect)
    const input = picker.get<HTMLInputElement>('input[role="combobox"]')
    expect(picker.props('multiple')).toBe(true)
    expect(input.element.readOnly).toBe(false)
    expect(input.element.disabled).toBe(false)
    expect(picker.get('.performance-select-shell__tag-content').text()).toBe('张三')
    expect(picker.get<HTMLButtonElement>('[aria-label="兜底复议处理人清空已选"]').element.disabled).toBe(false)
    expect(picker.find('.performance-select-shell__arrow').exists()).toBe(false)
    await input.trigger('focus')
    expect(search).not.toHaveBeenCalled()
    expect(document.body.querySelector('[aria-label="兜底复议处理人选项"]')).toBeNull()
    await input.setValue('李')
    await flushPromises()
    expect(search).toHaveBeenCalledOnce()
    expect(search).toHaveBeenCalledWith(12, '李')
    const option = document.body.querySelector<HTMLButtonElement>('[aria-label="兜底复议处理人选项"] [role="option"]')!
    expect(option.textContent).toContain('总部/研发')
    expect(option.querySelector('.performance-flat-option-list__avatar')).not.toBeNull()
    expect(option.classList.contains('is-active')).toBe(false)
    option.dispatchEvent(new MouseEvent('mouseenter'))
    option.dispatchEvent(new MouseEvent('mouseleave'))
    await wrapper.vm.$nextTick()
    expect(option.classList.contains('is-active')).toBe(false)
    if (method === 'click') {
      option.focus()
      option.click()
    } else {
      await input.trigger('keydown', { key: 'Enter' })
    }
    await flushPromises()
    expect(document.body.querySelector('[aria-label="兜底复议处理人选项"]')).toBeNull()
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(input.element.value).toBe('')
    expect(document.activeElement).toBe(input.element)
    expect(input.element.previousElementSibling?.querySelector('.performance-select-shell__tag-content')?.textContent).toBe('李四')
    const emitted = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as any
    expect(emitted.node_settings['result_reconsideration-1'].result_reconsideration.handler_employee_nos).toEqual(['E001', 'E002'])
    expect(picker.findAll('.performance-select-shell__tag-content').map(item => item.text())).toEqual(['张三', '李四'])
    wrapper.unmount()
  })

  it('hides the reconsideration placeholder during IME input without searching until commit', async () => {
    const search = vi.spyOn(performanceProjectApi, 'searchEvaluatorPeople').mockResolvedValue([])
    const wrapper = mount(PerformanceProjectFlowSettings, {
      attachTo: document.body,
      props: { nodes: [node('result_reconsideration', 1)], cycleId: 12, projectStatus: 'DRAFT' },
    })
    const picker = wrapper.getComponent(PerformancePersonSelect)
    const input = picker.get<HTMLInputElement>('input[role="combobox"]')
    const placeholder = () => picker.find('.performance-select-shell__placeholder')
    const composition = async (type: string, data = '') => {
      input.element.dispatchEvent(new CompositionEvent(type, { bubbles: true, data }))
      await wrapper.vm.$nextTick()
    }

    input.element.focus()
    await composition('compositionstart')
    expect(placeholder().text()).toBe('请选择')
    await composition('compositionupdate', 'li')
    input.element.value = 'li'
    await input.trigger('input', { isComposing: true })
    expect(placeholder().exists()).toBe(false)
    expect(input.attributes('placeholder')).toBeUndefined()
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(search).not.toHaveBeenCalled()

    input.element.value = ''
    await composition('compositionend')
    expect(placeholder().text()).toBe('请选择')
    expect(input.attributes('placeholder')).toBe('请选择')
    expect(search).not.toHaveBeenCalled()

    await composition('compositionstart')
    await composition('compositionupdate', 'li')
    input.element.value = '李'
    await composition('compositionend', '李')
    await flushPromises()
    expect(placeholder().exists()).toBe(false)
    expect(input.attributes('aria-expanded')).toBe('true')
    expect(search.mock.calls).toEqual([[12, '李']])
    wrapper.unmount()
  })

  it.each(['STARTING', 'STARTED', 'ARCHIVED'])('keeps saved reconsideration names visible but locked in %s', async projectStatus => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: {
      nodes: [node('result_reconsideration', 1)], projectStatus,
      peopleOptions: [{ value: 'E001', label: '张三' }],
      modelValue: { node_settings: { 'result_reconsideration-1': { result_reconsideration: { handler_employee_nos: ['E001'] } } }, node_times: {} },
    } })
    const picker = wrapper.getComponent(PerformancePersonSelect)
    expect(picker.get('.reconsideration-handler-select').classes()).toContain('disabled')
    expect(picker.get<HTMLInputElement>('input[role="combobox"]').element.disabled).toBe(true)
    expect(picker.get('.performance-select-shell__tag-content').text()).toBe('张三')
    expect(picker.find('.performance-select-shell__tag-close').exists()).toBe(false)
    expect(picker.find('[aria-label="兜底复议处理人清空已选"]').exists()).toBe(false)
    picker.vm.$emit('update:modelValue', [])
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('renders template nodes in order and reuses the stage icon for every node', () => {
    const types = ['work_summary', 'reviewer_360_invite', 'reviewer_360_confirm', 'evaluation', 'calibration', 'result_communication', 'result_view', 'result_reconsideration']
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: types.map((type, index) => node(type, index + 1, type === 'evaluation' ? 'assessment.reviewer_360' : undefined)) } })

    expect(wrapper.findAll('.flow-node-card')).toHaveLength(8)
    expect(wrapper.findAll('.flow-node-header h2').map(item => item.text())).toEqual([
      '工作总结环节', '360°邀请环节', '360°确认环节', '评估型环节', '校准环节', '结果沟通环节', '绩效结果查看环节', '结果复议处理',
    ])
    expect(wrapper.findAll('.flow-node-icon svg')).toHaveLength(8)
    expect(wrapper.find('.invite-settings').exists()).toBe(true)
    expect(wrapper.find('.calibration-settings').exists()).toBe(true)
    expect(wrapper.find('.result-view-settings').exists()).toBe(true)
    expect(wrapper.find('.reconsideration-settings').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows the 360° settings only on the first reviewer-360 node', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [
      node('evaluation', 1, 'assessment.reviewee'),
      node('evaluation', 2, 'assessment.line_manager'),
      reviewer360Node(3),
      reviewer360Node(4),
    ] } })

    expect(wrapper.findAll('.invite-settings')).toHaveLength(1)
    expect(wrapper.findAll('.flow-node-card')[2].find('.invite-settings').exists()).toBe(true)
    expect(wrapper.findAll('.flow-node-card')[3].find('.invite-settings').exists()).toBe(false)
    expect(wrapper.findAll('.flow-node-card')[0].text()).not.toContain('「360°评估人设置」')
    expect(wrapper.findAll('.flow-node-card')[1].text()).not.toContain('「360°评估人设置」')
    expect(wrapper.findAll('.flow-node-card')[2].text()).toContain('「360°评估人设置」在首个 360° 环节设置，对所有 360° 环节生效')
    wrapper.unmount()
  })

  it('renders distribution controls inline without an empty-state surface', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], distributionAssessmentOptions: [{ id: 'grade', label: '绩效等级', grade_options: [{ value: 'A', label: 'A' }] }] } })
    const heading = wrapper.get('.calibration-distribution-heading')
    expect(heading.text()).toBe('绩效结果强制 / 建议分布')
    expect(heading.get('[role="switch"]').attributes('aria-checked')).toBe('false')
    expect(wrapper.find('.distribution-settings').exists()).toBe(false)
    await heading.get('[role="switch"]').trigger('click')
    expect(wrapper.get('[aria-label="分布规则配置模式"]').classes()).toContain('performance-radio-group--horizontal')
    expect(wrapper.text()).not.toContain('暂未配置分布规则')
    expect(wrapper.find('.distribution-rule-summary__row').exists()).toBe(false)
    expect(wrapper.get('.distribution-add-rule').text()).toBe('＋ 添加分布规则')
  })

  it('keeps distribution rules when disabled and opens scoped rule configuration without a placeholder', async () => {
    const initial = { node_settings: { 'calibration-1': { calibration: {
      force_distribution_enabled: true,
      distribution: { mode: 'UNIFIED' as const, scope_configured: false, rules: [{ assessment_item_id: 'grade', min_people_operator: 'GTE' as const, min_people_count: 8, rounding_method: 'ROUND' as const, conditions: [{ control_mode: 'HARD' as const, grade_codes: ['level-1'], operator: 'GTE' as const, value: 20, unit: 'PERCENT' as const }] }] },
      phases: [{ rules: [{ subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false }] }],
    } } }, node_times: {} }
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], modelValue: initial, distributionAssessmentOptions: [{ id: 'grade', label: '综合评级', grade_options: [{ value: '1星', label: '1星', legacy_value: 'level-1' }] }] } })
    const card = wrapper.get('.distribution-rule-summary__row')
    expect(card.text()).toContain('分布规则 1')
    expect(card.text()).toContain('综合评级')
    expect(card.text()).toContain('大于等于 8 人')
    expect(card.text()).toContain('强制')
    expect(card.text()).toContain('1星')
    expect(card.text()).toContain('大于等于 20 %')
    expect(card.text()).toContain('四舍五入')
    expect(card.findAll('.performance-icon-button')).toHaveLength(2)
    expect(card.findAll('.performance-icon-button').map(button => button.attributes('aria-label'))).toEqual(['编辑分布规则 1', '删除分布规则 1'])
    expect(card.text()).not.toContain('编辑')
    expect(card.text()).not.toContain('删除')
    await wrapper.get('[aria-label="绩效结果强制建议分布"]').trigger('click')
    const emitted = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as any
    expect(emitted.node_settings['calibration-1'].calibration.force_distribution_enabled).toBe(false)
    expect(emitted.node_settings['calibration-1'].calibration.distribution.rules).toHaveLength(1)
    await wrapper.get('[aria-label="绩效结果强制建议分布"]').trigger('click')
    const scopeRadio = wrapper.findAll('input[type="radio"]')[1]
    await scopeRadio.setValue()
    expect(wrapper.find('.distribution-scope-placeholder').exists()).toBe(false)
  })

  it('opens the distribution drawer and adds a unified rule', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], distributionAssessmentOptions: [{ id: 'grade', label: '绩效等级', grade_options: [{ value: 'A', label: 'A' }] }] } })
    await wrapper.get('[aria-label="绩效结果强制建议分布"]').trigger('click')
    await wrapper.get('.distribution-add-rule').trigger('click')
    expect(document.body.querySelector('[aria-label="添加分布规则"]')).not.toBeNull()
  })

  it('renders a header and shared phase delete control for each calibration phase', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)] } })

    expect(wrapper.get('.rule-table-header').text()).toContain('校准人')
    expect(wrapper.get('.rule-table-header').text()).toContain('校准范围')
    expect(wrapper.get('.rule-table-header').text()).toContain('是否允许授权他人')
    expect(wrapper.findAll('.rule-actions button')).toHaveLength(0)
    expect(wrapper.get('.phase-heading .performance-icon-button').attributes('aria-label')).toBe('删除第 1 阶段')

    await wrapper.get('.add-phase').trigger('click')
    expect(wrapper.findAll('.phase-heading')).toHaveLength(2)
    await wrapper.findAll('.phase-heading .performance-icon-button')[0].trigger('click')
    expect(wrapper.findAll('.phase-heading')).toHaveLength(2)
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.phase-heading')).toHaveLength(1)
  })

  it('opens the captured calibration rule drawer without inserting until confirmation', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], peopleOptions: [{ value: 'E001', label: '员工（E001）' }] } })

    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    await wrapper.get('.add-rule').trigger('click')
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    const drawer = document.body.querySelector('[aria-label="校准规则编辑"]') as HTMLElement
    expect(drawer).not.toBeNull()
    expect(document.body.querySelector('.performance-drawer__header h2')?.textContent).toBe('添加校准规则')
    expect(document.body.querySelector('.performance-drawer-footer--captured')).not.toBeNull()

    const confirm = document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement
    confirm.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    expect(drawer.querySelector('[role="alert"]')?.textContent).toContain('校准人')
    const conditionGroup = wrapper.findComponent(PerformanceCalibrationConditionGroup)
    const subject = conditionGroup.props('modelValue') as { conditions: Array<{ field: 'employee' | 'calibrator_relation'; operator: 'INCLUDE' | 'EXCLUDE'; values: string[] }> }
    conditionGroup.vm.$emit('update:modelValue', { conditions: [{ ...subject.conditions[0], values: ['E001'] }] })
    await wrapper.vm.$nextTick()
    confirm.click()
    await wrapper.vm.$nextTick()
    expect(drawer.querySelector('[role="alert"]')?.textContent).toContain('校准范围')
    const scopeGroups = wrapper.findAllComponents(PerformanceCalibrationConditionGroup)
    const scope = scopeGroups[1].props('modelValue') as { conditions: Array<{ field: 'employee' | 'calibrator_relation'; operator: 'INCLUDE' | 'EXCLUDE'; values: string[] }> }
    scopeGroups[1].vm.$emit('update:modelValue', { conditions: [{ ...scope.conditions[0], values: ['DIRECT_SUBORDINATES'] }] })
    await wrapper.vm.$nextTick()
    confirm.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.rule-row')).toHaveLength(1)
    expect(wrapper.get('.rule-authorization').text()).toBe('否')
    wrapper.unmount()
  })

  it('saves calibration groups through PATCH, reads GET, and reopens the returned rule', async () => {
    const nodeSettings = { 'calibration-1': { calibration: { force_distribution_enabled: false, phases: [{ rules: [{ subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false }] }] } } }
    const initial = { node_settings: nodeSettings, node_times: {} }
    let persisted = structuredClone(initial) as typeof initial | { node_settings: Record<string, any>; node_times: Record<string, any> }
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, payload) => {
      persisted = structuredClone(payload.flow_settings!)
      return { flow_settings: persisted } as Awaited<ReturnType<typeof performanceProjectApi.update>>
    })
    const get = vi.spyOn(performanceProjectApi, 'get').mockImplementation(async () => ({ flow_settings: structuredClone(persisted) }) as Awaited<ReturnType<typeof performanceProjectApi.get>>)
    const projectPayload = { name: '项目一', description: null, administrators: [], flow_settings: initial }
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], modelValue: initial, projectId: 12, projectPayload } })
    await wrapper.get('.add-rule').trigger('click')
    const groups = wrapper.findAllComponents(PerformanceCalibrationConditionGroup)
    groups[0].vm.$emit('update:modelValue', { conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] })
    groups[1].vm.$emit('update:modelValue', { conditions: [{ field: 'calibrator_relation', operator: 'INCLUDE', values: ['INDIRECT_SUBORDINATES'] }] })
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(get).toHaveBeenCalledWith(12))
    expect(update).toHaveBeenCalledWith(12, { flow_settings: expect.any(Object), calibration_operations: [expect.objectContaining({ operation: 'add_rule', node_id: 'calibration-1', phase_id: 'phase-1', rule_id: expect.any(String) })] })
    const rules = update.mock.calls[0][1].flow_settings!.node_settings['calibration-1'].calibration!.phases[0].rules
    expect(rules).toHaveLength(2)
    expect(rules[1].scope_groups?.[0].conditions[0].values).toEqual(['INDIRECT_SUBORDINATES'])
    expect(document.body.querySelector('[aria-label="校准规则编辑"]')).toBeNull()
    await wrapper.findAll('.rule-actions button')[2].trigger('click')
    const scope = document.body.querySelector('.calibration-rule-section:nth-child(2) .calibration-value-select')!
    expect(scope.textContent).toContain('校准人的隔级下级')
    wrapper.unmount()
    update.mockRestore()
    get.mockRestore()
  })

  it('retains the calibration draft and existing rules when PATCH fails', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update').mockRejectedValue(new Error('network'))
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], projectId: 12, projectPayload: { name: '项目一', description: null, administrators: [] } } })
    await wrapper.get('.add-rule').trigger('click')
    const groups = wrapper.findAllComponents(PerformanceCalibrationConditionGroup)
    groups[0].vm.$emit('update:modelValue', { conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] })
    groups[1].vm.$emit('update:modelValue', { conditions: [{ field: 'calibrator_relation', operator: 'INCLUDE', values: ['DIRECT_SUBORDINATES'] }] })
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(document.body.querySelector('.calibration-rule-error')?.textContent).toContain('保存失败'))
    expect(document.body.querySelector('[aria-label="校准规则编辑"]')).not.toBeNull()
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
    update.mockRestore()
  })

  it('keeps the saved PATCH response when GET refresh fails without submitting twice', async () => {
    const savedFlow = { node_settings: { 'calibration-1': { calibration: { force_distribution_enabled: false, phases: [{ rules: [
      { subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false },
      { subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'RULE' as const, allow_authorize: false, subject_groups: [{ conditions: [{ field: 'employee' as const, operator: 'INCLUDE' as const, values: ['E001'] }] }], scope_groups: [{ conditions: [{ field: 'calibrator_relation' as const, operator: 'INCLUDE' as const, values: ['DIRECT_SUBORDINATES'] }] }] },
    ] }] } } }, node_times: {} }
    const update = vi.spyOn(performanceProjectApi, 'update').mockResolvedValue({ flow_settings: savedFlow } as unknown as Awaited<ReturnType<typeof performanceProjectApi.update>>)
    const get = vi.spyOn(performanceProjectApi, 'get').mockRejectedValue(new Error('read failed'))
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], projectId: 12, projectPayload: { name: '项目一', description: null, administrators: [] } } })
    await wrapper.get('.add-rule').trigger('click')
    const groups = wrapper.findAllComponents(PerformanceCalibrationConditionGroup)
    groups[0].vm.$emit('update:modelValue', { conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] })
    groups[1].vm.$emit('update:modelValue', { conditions: [{ field: 'calibrator_relation', operator: 'INCLUDE', values: ['DIRECT_SUBORDINATES'] }] })
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(get).toHaveBeenCalledOnce())
    expect(update).toHaveBeenCalledOnce()
    expect(wrapper.findAll('.rule-row')).toHaveLength(2)
    await vi.waitFor(() => expect(document.body.querySelector('[aria-label="校准规则编辑"]')).toBeNull())
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ node_settings: savedFlow.node_settings })
    wrapper.unmount()
    update.mockRestore()
    get.mockRestore()
  })

  it('drops the calibration rule draft when the drawer is cancelled or closed', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)] } })

    await wrapper.get('.add-rule').trigger('click')
    const cancel = document.body.querySelector('.performance-drawer-footer__cancel') as HTMLButtonElement
    cancel.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    expect(document.body.querySelector('[aria-label="校准规则编辑"]')).toBeNull()

    await wrapper.get('.add-rule').trigger('click')
    const close = document.body.querySelector('.performance-drawer__close') as HTMLButtonElement
    close.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    expect(document.body.querySelector('[aria-label="校准规则编辑"]')).toBeNull()
    wrapper.unmount()
  })

  it('discards 360° invitation draft when cancelled or closed', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [reviewer360Node(1)] } })
    const openDrawer = async () => {
      await wrapper.get('.outline-button').trigger('click')
      return document.body.querySelector('[aria-label="360°评估人设置"]') as HTMLElement
    }

    let drawer = await openDrawer()
    const input = drawer.querySelector('input[aria-label="最少邀请人数"]') as HTMLInputElement
    input.value = '9'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await wrapper.vm.$nextTick()
    ;(drawer.querySelector('.performance-drawer-footer__cancel') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.invite-summary').text()).toContain('5 人')

    drawer = await openDrawer()
    expect((drawer.querySelector('input[aria-label="最少邀请人数"]') as HTMLInputElement).value).toBe('5')
    ;(drawer.querySelector('.performance-drawer__close') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })

  it('initializes new and legacy 360° settings with OKR access denied', () => {
    const nodes = [reviewer360Node(1), reviewer360Node(2)]
    for (const saved of [undefined, false, true]) {
      const settings: Parameters<typeof initializeProjectFlow>[1] = { node_settings: saved === undefined ? {} : { 'evaluation-1': { invite: {
        default_invite: 'DIRECT_SUBORDINATES', minimum_invited_count: 5,
        exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: true,
        allow_voluntary_okr_access: saved,
      } } }, node_times: {} }
      initializeProjectFlow(nodes, settings)
      expect(settings.node_settings['evaluation-1'].invite?.allow_voluntary_okr_access).toBe(saved ?? false)
      expect(settings.node_settings['evaluation-2'].invite).toBeUndefined()
    }
    const legacy: Parameters<typeof initializeProjectFlow>[1] = { node_settings: { 'evaluation-1': { invite: {
      default_invite: 'DIRECT_SUBORDINATES', minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: true,
    } } }, node_times: {} }
    initializeProjectFlow(nodes, legacy)
    expect(legacy.node_settings['evaluation-1'].invite?.allow_voluntary_okr_access).toBe(false)
  })

  it('hides voluntary OKR access by default and retains the checkbox draft across switch toggles', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [reviewer360Node(1), reviewer360Node(2)] } })
    await wrapper.get('.outline-button').trigger('click')
    const drawer = wrapper.getComponent(PerformanceProject360InviteSettingsDrawer)
    expect(drawer.props('settings').allow_voluntary_okr_access).toBe(false)
    const checkbox = () => document.body.querySelector<HTMLInputElement>('input[aria-label="自愿评估时可查看被评估人的OKR"]')
    const voluntary = document.body.querySelector<HTMLButtonElement>('[aria-label="允许自愿评估"]')!
    expect(checkbox()).toBeNull()
    voluntary.click()
    await wrapper.vm.$nextTick()
    expect(checkbox()?.checked).toBe(false)
    checkbox()!.click()
    await wrapper.vm.$nextTick()
    expect(checkbox()?.checked).toBe(true)
    voluntary.click()
    await wrapper.vm.$nextTick()
    expect(checkbox()).toBeNull()
    voluntary.click()
    await wrapper.vm.$nextTick()
    expect(checkbox()?.checked).toBe(true)
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(drawer.emitted('confirm')?.at(-1)?.[0]).toMatchObject({ allow_voluntary_evaluation: true, allow_voluntary_okr_access: true })
    const updated = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as any
    expect(updated.node_settings['evaluation-1'].invite.allow_voluntary_okr_access).toBe(true)
    expect(updated.node_settings['evaluation-2'].invite).toBeUndefined()
    expect(wrapper.get('.invite-summary').findAll('strong').at(-1)?.text()).toBe('允许')
    expect(wrapper.get('.invite-settings').text()).toContain('该配置对所有 360° 相关环节生效')
    wrapper.unmount()
  })

  it.each([undefined, false, true])('hydrates and confirms voluntary OKR access %s without dropping the value', async access => {
    const settings = {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: true,
      ...(access === undefined ? {} : { allow_voluntary_okr_access: access }),
    }
    const wrapper = mount(PerformanceProject360InviteSettingsDrawer, { props: { modelValue: true, settings } })
    expect(document.body.querySelector<HTMLInputElement>('input[aria-label="自愿评估时可查看被评估人的OKR"]')?.checked).toBe(access ?? false)
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('confirm')?.at(-1)?.[0]).toMatchObject({ allow_voluntary_okr_access: access ?? false })
    wrapper.unmount()
  })

  it.each([[true, true, '允许'], [true, false, '不允许'], [false, true, '不允许'], [false, false, '不允许']] as const)('summarizes voluntary %s and OKR access %s as %s', (voluntary, access, expected) => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: {
      nodes: [reviewer360Node(1)], modelValue: { node_settings: { 'evaluation-1': { invite: {
        default_invite: 'DIRECT_SUBORDINATES', minimum_invited_count: 5,
        exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: voluntary,
        allow_voluntary_okr_access: access,
      } } }, node_times: {} },
    } })
    const summary = wrapper.get('.invite-summary').findAll('div').at(-1)!
    expect(summary.get('span').text()).toBe('自愿评估时可查看被评估人的OKR')
    expect(summary.get('strong').text()).toBe(expected)
    wrapper.unmount()
  })

  it.each([undefined, false, true])('preserves OKR access %s in the project API payload and reopened drawer', async access => {
    const initial = { node_settings: { 'evaluation-1': { invite: {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: true,
      ...(access === undefined ? {} : { allow_voluntary_okr_access: access }),
    } } }, node_times: {} }
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, payload) => ({ flow_settings: payload.flow_settings }) as Awaited<ReturnType<typeof performanceProjectApi.update>>)
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [reviewer360Node(1)], modelValue: initial, projectId: 12,
      projectPayload: { name: '项目一', description: null, administrators: [], flow_settings: initial },
    } })
    await wrapper.get('.outline-button').trigger('click')
    ;(document.body.querySelector('[aria-label="允许自愿评估"]') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('input[aria-label="自愿评估时可查看被评估人的OKR"]')).toBeNull()
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await flushPromises()
    expect(update.mock.calls[0][1].flow_settings?.node_settings['evaluation-1'].invite).toMatchObject({
      allow_voluntary_evaluation: false, allow_voluntary_okr_access: access ?? false,
    })
    expect(wrapper.get('.invite-summary').findAll('strong').at(-1)?.text()).toBe('不允许')
    await wrapper.get('.outline-button').trigger('click')
    ;(document.body.querySelector('[aria-label="允许自愿评估"]') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector<HTMLInputElement>('input[aria-label="自愿评估时可查看被评估人的OKR"]')?.checked).toBe(access ?? false)
    wrapper.unmount()
  })

  it('keeps previously selected employee types available and validates the enabled scope independently', async () => {
    const settings = {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: false,
      limit_employee_types_enabled: true, limit_employee_types: ['旧类型'],
    }
    const wrapper = mount(PerformanceProject360InviteSettingsDrawer, { props: { modelValue: true, settings } })
    const drawer = document.body.querySelector<HTMLElement>('[aria-label="360°评估人设置"]')!
    const input = (label: string) => drawer.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!
    const click = async (selector: string) => { drawer.querySelector<HTMLElement>(selector)!.click(); await wrapper.vm.$nextTick() }
    expect(wrapper.emitted('open-options')).toHaveLength(1)
    expect(input('旧类型').checked).toBe(true)
    await wrapper.setProps({ employeeTypeOptions: [{ value: 'full_time', label: '正式员工' }] })
    expect(input('旧类型').checked).toBe(true)
    expect(input('正式员工').checked).toBe(false)
    await click('input[aria-label="旧类型"]')
    await click('.performance-drawer-footer__confirm')
    expect(drawer.querySelector('[role="alert"]')?.textContent).toBe('请选择至少一种人员类型')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await click('input[aria-label="正式员工"]')
    await click('[aria-label="仅参评人员可被默认邀请"]')
    await click('[aria-label="按人员类型限定默认邀请范围"]')
    expect(drawer.querySelector('[role="group"][aria-label="人员类型"]')).toBeNull()
    expect(drawer.querySelector('[aria-label="仅参评人员可被默认邀请"]')?.getAttribute('aria-checked')).toBe('true')
    await click('.performance-drawer-footer__confirm')
    expect(wrapper.emitted('confirm')?.at(-1)?.[0]).toMatchObject({ limit_employee_types_enabled: false, limit_employee_types: ['full_time'], default_invite_participants_only: true, exclude_default_invite_from_limit: true })
    expect(settings.limit_employee_types).toEqual(['旧类型'])
    wrapper.unmount()
  })

  it('locks only the restricted controls after start and preserves second-prompt data when max mode changes', async () => {
    const settings = {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      maximum_invited_count: 8, maximum_invite_mode: 'SUGGESTED' as const,
      second_prompt_enabled: true, second_prompt_count: 10, second_prompt_mode: 'SUGGESTED' as const,
      exclude_default_invite_from_limit: true, recommended_invite: ['SMART_RECOMMENDATION'],
      allow_voluntary_evaluation: true, allow_voluntary_okr_access: true,
      limit_employee_types_enabled: true, limit_employee_types: ['正式员工'],
    }
    const wrapper = mount(PerformanceProject360InviteSettingsDrawer, { props: { modelValue: true, settings, projectId: 12, projectStatus: 'STARTED' } })
    const drawer = document.body.querySelector<HTMLElement>('[aria-label="360°评估人设置"]')!
    const button = (text: string) => [...drawer.querySelectorAll('button')].find(item => item.textContent?.trim() === text)!
    const labeled = (label: string) => [...drawer.querySelectorAll<HTMLInputElement | HTMLButtonElement>(`input[aria-label="${label}"], button[aria-label="${label}"]`)]
    for (const label of ['选择与被评估人的关系', '虚线下级', '智能推荐', '最少邀请人数', '最多邀请人数', '邀请到指定人数后二次触发提示', '二次触发提示方式', '二次触发提示人数', '不计入邀请人数限制的角色', '直属下级', '自愿评估时可查看被评估人的OKR']) {
      const controls = labeled(label)
      expect(controls.length, label).toBeGreaterThan(0)
      expect(controls.every(control => control.disabled), label).toBe(true)
    }
    expect(button('导入').disabled).toBe(true)
    for (const label of ['按人员类型限定默认邀请范围', '仅参评人员可被默认邀请', '正式员工', '最多邀请人数提示方式', '允许自愿评估']) {
      expect(labeled(label)[0].disabled, label).toBe(false)
    }
    expect(button('确定').disabled).toBe(false)
    expect(button('取消').disabled).toBe(false)
    labeled('最多邀请人数提示方式')[0].click()
    await wrapper.vm.$nextTick()
    const limit = [...document.body.querySelectorAll<HTMLButtonElement>('[aria-label="最多邀请人数提示方式选项"] [role="option"]')].find(item => item.textContent?.includes('限制值'))!
    limit.click()
    await wrapper.vm.$nextTick()
    expect(labeled('邀请到指定人数后二次触发提示')[0]).toHaveProperty('checked', true)
    expect(labeled('二次触发提示人数')[0]).toHaveProperty('value', '10')
    labeled('仅参评人员可被默认邀请')[0].click()
    labeled('允许自愿评估')[0].click()
    await wrapper.vm.$nextTick()
    button('确定').click()
    expect(wrapper.emitted('confirm')?.at(-1)?.[0]).toEqual({ ...settings, maximum_invite_mode: 'LIMIT', default_invite_participants_only: true, allow_voluntary_evaluation: false })
    await wrapper.setProps({ projectStatus: 'STARTING' })
    expect(labeled('按人员类型限定默认邀请范围')[0].disabled).toBe(true)
    expect(labeled('最多邀请人数提示方式')[0].disabled).toBe(true)
    expect(button('确定').disabled).toBe(true)
    expect(button('取消').disabled).toBe(false)
    wrapper.unmount()
  })

  it('saves only selected scope fields on a legacy started project using the displayed invite defaults', async () => {
    const initial = { node_settings: {}, node_times: {} }
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings }) as Awaited<ReturnType<typeof performanceProjectApi.update>>)
    const wrapper = mount(PerformanceProjectFlowSettings, { props: {
      nodes: [reviewer360Node(1)], modelValue: initial, projectStatus: 'STARTED', projectId: 12,
      projectPayload: { name: '项目', description: null, administrators: [], flow_settings: initial },
    } })
    await wrapper.get('.outline-button').trigger('click')
    const drawer = document.body.querySelector<HTMLElement>('[aria-label="360°评估人设置"]')!
    drawer.querySelector<HTMLButtonElement>('[aria-label="仅参评人员可被默认邀请"]')!.click()
    await wrapper.vm.$nextTick()
    drawer.querySelector<HTMLButtonElement>('.performance-drawer-footer__confirm')!.click()
    await flushPromises()
    const invite = update.mock.calls[0][1].flow_settings?.node_settings['evaluation-1'].invite
    expect(invite).toMatchObject({ default_invite_participants_only: true, minimum_invited_count: 5, exclude_default_invite_from_limit: true })
    expect(invite).not.toHaveProperty('limit_employee_types_enabled')
    expect(invite).not.toHaveProperty('limit_employee_types')
    expect(invite).not.toHaveProperty('imported_default_invites')
    wrapper.unmount()
  })

  it('validates imports, previews via multipart, and applies replacement only on drawer confirmation', async () => {
    const original = [{ target_employee_no: 'A', reviewer_employee_no: 'B' }]
    const items = [{ target_employee_no: '001', reviewer_employee_no: '002' }]
    const initial = { node_settings: { 'evaluation-1': { invite: {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: false,
      imported_default_invites: original,
    } } }, node_times: {} }
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings }) as Awaited<ReturnType<typeof performanceProjectApi.update>>)
    let finishPreview!: (response: { data: { items: typeof items } }) => void
    const post = vi.spyOn(api, 'post')
      .mockRejectedValueOnce({ response: { data: { detail: '被评估人工号无效' } } })
      .mockImplementationOnce(() => new Promise(resolve => { finishPreview = resolve }))
      .mockResolvedValue({ data: { items } })
    const get = vi.spyOn(api, 'get').mockRejectedValueOnce(new Error('network'))
    const wrapper = mount(PerformanceProjectFlowSettings, { props: {
      nodes: [reviewer360Node(1)], modelValue: initial, projectStatus: 'DRAFT', projectId: null,
      projectPayload: { name: '项目', description: null, administrators: [], flow_settings: initial },
    } })
    const drawer = () => document.body.querySelector<HTMLElement>('[aria-label="360°评估人设置"]')!
    const dialog = () => document.body.querySelector<HTMLElement>('.performance-dialog-overlay [role="dialog"]')!
    const button = (parent: HTMLElement, label: string) => [...parent.querySelectorAll('button')].find(item => item.textContent?.trim() === label)!
    const click = async (parent: HTMLElement, label: string) => { button(parent, label).click(); await flushPromises() }
    const drop = async (file: File) => {
      const event = new Event('drop', { bubbles: true, cancelable: true })
      Object.defineProperty(event, 'dataTransfer', { value: { files: [file] } })
      dialog().querySelector('.invite-import__drop')!.dispatchEvent(event)
      await wrapper.vm.$nextTick()
    }
    await wrapper.get('.outline-button').trigger('click')
    expect(button(drawer(), '导入').disabled).toBe(true)
    await wrapper.setProps({ projectId: 12 })
    expect(button(drawer(), '导入').querySelector('svg')?.getAttribute('width')).toBe('14')
    await click(drawer(), '导入')
    expect(drawer().hasAttribute('inert')).toBe(true)
    expect(document.activeElement).toBe(dialog())
    dialog().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await flushPromises()
    expect(dialog()).toBeNull()
    expect(drawer().hasAttribute('inert')).toBe(false)
    expect(document.activeElement).toBe(button(drawer(), '导入'))
    await click(drawer(), '导入')
    const notice = dialog().querySelector<HTMLElement>('.prompt-notice')!
    expect(notice.style.backgroundColor).toBe('var(--performance-prompt-info-background)')
    expect(notice.textContent).toBe('请先下载模板,填写被评估人和360°评估人后上传,上传后将全量替换原导入数据')
    expect(notice.contains(button(dialog(), '下载模板'))).toBe(true)
    const iconButton = dialog().querySelector<HTMLButtonElement>('button[aria-label="选择默认邀请名单文件"]')!
    const uploadButton = button(dialog(), '选择文件上传')
    expect(iconButton.querySelector('[data-icon="FileAddColorful"]')?.getAttribute('aria-hidden')).toBe('true')
    expect(iconButton.nextElementSibling?.contains(uploadButton)).toBe(true)
    expect(uploadButton.classList.contains('performance-button--text')).toBe(true)
    const input = dialog().querySelector<HTMLInputElement>('input[type="file"]')!
    const chooseFile = vi.spyOn(input, 'click')
    iconButton.click()
    expect(chooseFile).toHaveBeenCalledTimes(1)
    uploadButton.click()
    expect(chooseFile).toHaveBeenCalledTimes(2)
    expect([...dialog().querySelectorAll('.invite-import__actions button')].map(button => button.textContent?.trim())).toEqual(['取消', '确定'])
    expect(button(dialog(), '确定').disabled).toBe(true)
    expect(button(drawer(), '确定').disabled).toBe(true)
    await click(dialog(), '下载模板')
    expect(get).toHaveBeenCalledWith('/performance/projects/12/review-360/default-invite-template', { responseType: 'blob' })
    expect(dialog().querySelector('[role="alert"]')?.textContent).toBe('模板下载失败，请稍后重试')
    await drop(new File(['fake'], 'invalid.csv'))
    expect(dialog().querySelector('[role="alert"]')?.textContent).toContain('.xls 或 .xlsx')
    const tooLarge = new File(['fake'], 'large.xlsx')
    Object.defineProperty(tooLarge, 'size', { value: 50 * 1024 * 1024 + 1 })
    await drop(tooLarge)
    expect(dialog().querySelector('[role="alert"]')?.textContent).toContain('50 MB')
    expect(button(dialog(), '确定').disabled).toBe(true)
    expect(post).not.toHaveBeenCalled()
    const file = new File(['fake'], 'invite.xlsx')
    expect(input.accept).toBe('.xls,.xlsx')
    Object.defineProperty(input, 'files', { value: [file] })
    input.dispatchEvent(new Event('change', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(button(dialog(), '确定').disabled).toBe(false)
    button(dialog(), '确定').focus()
    await click(dialog(), '确定')
    expect(dialog().querySelector('[role="alert"]')?.textContent).toBe('被评估人工号无效')
    expect(document.activeElement).toBe(dialog())
    expect(post.mock.calls[0][0]).toBe('/performance/projects/12/review-360/default-invite-import')
    expect((post.mock.calls[0][1] as FormData).get('file')).toBe(file)
    await click(dialog(), '确定')
    expect(button(dialog(), '确定').disabled).toBe(true)
    expect(button(dialog(), '取消').disabled).toBe(true)
    expect(iconButton.disabled).toBe(true)
    expect(uploadButton.disabled).toBe(true)
    iconButton.click()
    uploadButton.click()
    expect(chooseFile).toHaveBeenCalledTimes(2)
    chooseFile.mockRestore()
    dialog().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await flushPromises()
    expect(dialog()).not.toBeNull()
    finishPreview({ data: { items } })
    await flushPromises()
    expect(dialog()).toBeNull()
    expect(update).not.toHaveBeenCalled()
    await click(drawer(), '取消')
    await wrapper.get('.outline-button').trigger('click')
    await click(drawer(), '确定')
    expect(update.mock.calls[0][1].flow_settings?.node_settings['evaluation-1'].invite?.imported_default_invites).toEqual(original)
    await wrapper.get('.outline-button').trigger('click')
    await click(drawer(), '导入')
    await drop(file)
    await click(dialog(), '确定')
    expect(update).toHaveBeenCalledTimes(1)
    await click(drawer(), '确定')
    expect(update.mock.calls[1][1].flow_settings?.node_settings['evaluation-1'].invite?.imported_default_invites).toEqual(items)
    expect(initial.node_settings['evaluation-1'].invite.imported_default_invites).toEqual(original)
    wrapper.unmount()
  })

  it('opens max-invite options only from its selector', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [reviewer360Node(1)] } })
    await wrapper.get('.outline-button').trigger('click')
    const drawer = document.body.querySelector('[aria-label="360°评估人设置"]') as HTMLElement
    const selector = drawer.querySelector('.invite-settings-prefix-select') as HTMLElement
    expect(document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]')).toBeNull()
    ;(drawer.querySelector('input[aria-label="最多邀请人数"]') as HTMLInputElement).focus()
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]')).toBeNull()
    selector.click()
    await wrapper.vm.$nextTick()
    const popup = document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]') as HTMLElement
    expect(popup).not.toBeNull()
    expect(popup.querySelectorAll('[role="option"]')).toHaveLength(2)
    const limitOption = Array.from(popup.querySelectorAll<HTMLButtonElement>('[role="option"]')).find(option => option.textContent?.includes('限制值'))!
    expect(limitOption.disabled).toBe(false)
    limitOption.click()
    await wrapper.vm.$nextTick()
    expect(selector.textContent).toContain('限制值')
    selector.click()
    await wrapper.vm.$nextTick()
    const reopenedPopup = document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]') as HTMLElement
    expect(Array.from(reopenedPopup.querySelectorAll('[role="option"]')).find(option => option.textContent?.includes('限制值'))?.getAttribute('aria-selected')).toBe('true')
    const suggested = Array.from(reopenedPopup.querySelectorAll<HTMLButtonElement>('[role="option"]')).find(option => option.textContent?.includes('建议值'))!
    suggested.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]')).not.toBeNull()
    suggested.click()
    await wrapper.vm.$nextTick()
    expect(selector.textContent).toContain('建议值')
    expect(document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]')).toBeNull()
    selector.click()
    await wrapper.vm.$nextTick()
    ;(drawer.querySelector('input[aria-label="最多邀请人数"]') as HTMLInputElement).dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('[aria-label="最多邀请人数提示方式选项"]')).toBeNull()
    wrapper.unmount()
  })

  it('requires a larger second prompt count before confirmation', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [reviewer360Node(1)] } })
    await wrapper.get('.outline-button').trigger('click')
    const drawer = document.body.querySelector('[aria-label="360°评估人设置"]') as HTMLElement
    const maximum = drawer.querySelector('input[aria-label="最多邀请人数"]') as HTMLInputElement
    const setNumber = async (input: HTMLInputElement, value: string) => {
      input.value = value
      input.dispatchEvent(new Event('input', { bubbles: true }))
      await wrapper.vm.$nextTick()
    }
    const prompt = drawer.querySelector('input[aria-label="邀请到指定人数后二次触发提示"]') as HTMLInputElement
    expect(prompt.disabled).toBe(true)
    await setNumber(maximum, '5')
    expect(drawer.textContent).toContain('需大于最少邀请人数')
    expect(prompt.disabled).toBe(false)
    await setNumber(maximum, '8')
    expect(drawer.textContent).not.toContain('需大于最少邀请人数')
    prompt.click()
    await wrapper.vm.$nextTick()
    expect(drawer.querySelector('input[aria-label="二次触发提示人数"]')).not.toBeNull()
    expect(document.activeElement).not.toBe(drawer.querySelector('input[aria-label="二次触发提示人数"]'))
    expect(drawer.querySelector('.invite-settings-second-prompt [role="alert"]')).toBeNull()
    expect(drawer.querySelector('.invite-settings-second-prompt .performance-number-input.is-invalid')).toBeNull()
    expect(drawer.querySelector('.invite-settings-second-prompt')?.textContent).not.toContain('二次触发提示人数')
    expect(drawer.querySelectorAll('.invite-settings-prefix-select')).toHaveLength(2)
    const secondSelector = drawer.querySelectorAll('.invite-settings-prefix-select')[1] as HTMLElement
    secondSelector.click()
    await wrapper.vm.$nextTick()
    const secondPopup = document.body.querySelector('[aria-label="二次触发提示方式选项"]') as HTMLElement
    expect(secondPopup.querySelectorAll('[role="option"]')).toHaveLength(2)
    const secondLimitOption = Array.from(secondPopup.querySelectorAll<HTMLButtonElement>('[role="option"]')).find(option => option.textContent?.includes('限制值'))!
    secondLimitOption.click()
    await wrapper.vm.$nextTick()
    expect(secondSelector.textContent).toContain('限制值')
    secondSelector.click()
    await wrapper.vm.$nextTick()
    const secondSuggested = Array.from((document.body.querySelector('[aria-label="二次触发提示方式选项"]') as HTMLElement).querySelectorAll<HTMLButtonElement>('[role="option"]')).find(option => option.textContent?.includes('建议值'))!
    secondSuggested.click()
    await wrapper.vm.$nextTick()
    expect(secondSelector.textContent).toContain('建议值')
    expect(document.body.querySelector('[aria-label="二次触发提示方式选项"]')).toBeNull()
    await setNumber(drawer.querySelector('input[aria-label="二次触发提示人数"]') as HTMLInputElement, '8')
    expect(drawer.textContent).toContain('需大于最多邀请人数')
    ;(drawer.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.invite-summary').text()).toContain('5 人')
    await setNumber(drawer.querySelector('input[aria-label="二次触发提示人数"]') as HTMLInputElement, '9')
    expect(drawer.textContent).not.toContain('需大于最多邀请人数')
    ;(drawer.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('[aria-label="360°评估人设置"]')).toBeNull()
    const updated = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as { node_settings: Record<string, { invite: Record<string, unknown> }> }
    expect(updated.node_settings['evaluation-1'].invite).toMatchObject({
      maximum_invited_count: 8, maximum_invite_mode: 'SUGGESTED', second_prompt_enabled: true,
      second_prompt_count: 9, second_prompt_mode: 'SUGGESTED',
    })
    wrapper.unmount()
  })

  it('saves invite counts through the project API and reopens with returned settings', async () => {
    const initial = { node_settings: { 'evaluation-1': { invite: {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: false,
    } } }, node_times: {} }
    const projectPayload = { name: '项目一', description: null, administrators: [], flow_settings: initial }
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, payload) => ({
      ...payload, flow_settings: payload.flow_settings,
    } as Awaited<ReturnType<typeof performanceProjectApi.update>>))
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [reviewer360Node(1)], modelValue: initial, projectId: 12, projectPayload },
    })
    await wrapper.get('.outline-button').trigger('click')
    const drawer = document.body.querySelector('[aria-label="360°评估人设置"]') as HTMLElement
    const setNumber = async (label: string, value: string) => {
      const input = drawer.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement
      input.value = value
      input.dispatchEvent(new Event('input', { bubbles: true }))
      await wrapper.vm.$nextTick()
    }
    await setNumber('最多邀请人数', '8')
    ;(drawer.querySelector('input[aria-label="邀请到指定人数后二次触发提示"]') as HTMLInputElement).click()
    await wrapper.vm.$nextTick()
    await setNumber('二次触发提示人数', '9')
    ;(drawer.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(update).toHaveBeenCalledOnce())
    expect(update.mock.calls[0][0]).toBe(12)
    expect(update.mock.calls[0][1].flow_settings?.node_settings['evaluation-1'].invite).toMatchObject({
      maximum_invited_count: 8, maximum_invite_mode: 'SUGGESTED',
      second_prompt_enabled: true, second_prompt_count: 9, second_prompt_mode: 'SUGGESTED',
    })
    await vi.waitFor(() => expect(document.body.querySelector('[aria-label="360°评估人设置"]')).toBeNull())
    await wrapper.get('.outline-button').trigger('click')
    expect((document.body.querySelector('input[aria-label="最多邀请人数"]') as HTMLInputElement).value).toBe('8')
    expect((document.body.querySelector('input[aria-label="二次触发提示人数"]') as HTMLInputElement).value).toBe('9')
    wrapper.unmount()
    update.mockRestore()
  })

  it('keeps the invite drawer open when project save fails', async () => {
    const initial = { node_settings: { 'evaluation-1': { invite: {
      default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5,
      exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: false,
    } } }, node_times: {} }
    const update = vi.spyOn(performanceProjectApi, 'update').mockRejectedValue(new Error('network'))
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [reviewer360Node(1)], modelValue: initial, projectId: 12,
        projectPayload: { name: '项目一', description: null, administrators: [], flow_settings: initial } },
    })
    await wrapper.get('.outline-button').trigger('click')
    ;(document.body.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(document.body.querySelector('.invite-settings-save-error')?.textContent).toBe('360°评估人设置保存失败'))
    expect(document.body.querySelector('[aria-label="360°评估人设置"]')).not.toBeNull()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
    update.mockRestore()
  })

  it('disables manual opening for new projects when the organization setting is off', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [node('result_view', 1)], manualResultOpeningEnabled: false, manualOpeningSettingLoaded: true },
    })

    const manualInput = wrapper.findAll('.result-view-choices input[type="checkbox"]')[1]
    expect((manualInput.element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.find('[data-disabled-reason]').exists()).toBe(true)
    expect(wrapper.find('[data-disabled-reason]').text()).toContain('手动开通')
    await manualInput.setValue(true)
    expect((wrapper.findAll('.result-view-choices input[type="checkbox"]')[1].element as HTMLInputElement).disabled).toBe(true)
  })

  it('keeps an existing manual opening selection available when the organization setting is off', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: {
        projectId: 12,
        nodes: [node('result_view', 1)],
        manualResultOpeningEnabled: false,
        manualOpeningSettingLoaded: true,
        modelValue: { node_settings: { 'result_view-1': { result_view: { automatic_enabled: false, manual_enabled: true, automatic_rule: 'PREVIOUS_AND_START' } } }, node_times: {} },
      },
    })

    expect((wrapper.findAll('.result-view-choices input[type="checkbox"]')[1].element as HTMLInputElement).disabled).toBe(false)
  })

  it('keeps manual opening unavailable until the organization setting loads', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [node('result_view', 1)], manualOpeningSettingLoaded: false },
    })

    expect((wrapper.findAll('.result-view-choices input[type="checkbox"]')[1].element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.find('[data-disabled-reason]').exists()).toBe(true)
  })

  it('shows the organization warning notice while an existing manual opening selection is kept', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: {
        projectId: 12,
        nodes: [node('result_view', 1)],
        manualResultOpeningEnabled: false,
        manualOpeningSettingLoaded: true,
        modelValue: { node_settings: { 'result_view-1': { result_view: { automatic_enabled: false, manual_enabled: true, automatic_rule: 'PREVIOUS_AND_START' } } }, node_times: {} },
      },
    })

    const notice = wrapper.get('.result-view-notice')
    expect(notice.attributes('role')).toBe('alert')
    expect(notice.text()).toContain('本组织已不允许手动开通绩效结果')
    expect(notice.text()).toContain('勾选「手动开通」不会生效')
  })

  it('hides the organization warning notice and disables manual opening after unchecking it', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: {
        projectId: 12,
        nodes: [node('result_view', 1)],
        manualResultOpeningEnabled: false,
        manualOpeningSettingLoaded: true,
        modelValue: { node_settings: { 'result_view-1': { result_view: { automatic_enabled: false, manual_enabled: true, automatic_rule: 'PREVIOUS_AND_START' } } }, node_times: {} },
      },
    })

    expect(wrapper.find('.result-view-notice').exists()).toBe(true)
    const manualInput = wrapper.findAll('.result-view-choices input[type="checkbox"]')[1]
    expect((manualInput.element as HTMLInputElement).disabled).toBe(false)
    await manualInput.setValue(false)
    expect(wrapper.find('.result-view-notice').exists()).toBe(false)
    expect((wrapper.findAll('.result-view-choices input[type="checkbox"]')[1].element as HTMLInputElement).disabled).toBe(true)
  })

  it('keeps the organization warning notice hidden while manual opening is allowed globally', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: {
        projectId: 12,
        nodes: [node('result_view', 1)],
        manualResultOpeningEnabled: true,
        manualOpeningSettingLoaded: true,
        modelValue: { node_settings: { 'result_view-1': { result_view: { automatic_enabled: false, manual_enabled: true, automatic_rule: 'PREVIOUS_AND_START' } } }, node_times: {} },
      },
    })

    expect(wrapper.find('.result-view-notice').exists()).toBe(false)
    expect((wrapper.findAll('.result-view-choices input[type="checkbox"]')[1].element as HTMLInputElement).disabled).toBe(false)
  })

  it('lays out the automatic opening options with the target 8px vertical gap', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('result_view', 1)] } })

    await wrapper.findAll('.result-view-choices input[type="checkbox"]')[0].setValue(true)
    const group = wrapper.get('[aria-label="自动开通条件"]')
    expect(group.classes()).toContain('performance-radio-group--vertical')
    expect(group.attributes('style')).toContain('gap: 8px')
  })

  it('allows both opening modes and labels automatic choices with adjacent node names', async () => {
    const previous = node('evaluation', 1)
    previous.name = '直属经理评价'
    const result = node('result_view', 2)
    result.name = '我的绩效结果'
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [previous, result], showOpeningError: true } })
    expect(wrapper.get('.result-view-error').text()).toBe('请至少选择一种方式')
    expect(wrapper.find('.result-view-choices--error').exists()).toBe(true)
    const choices = wrapper.findAll('.result-view-choices input[type="checkbox"]')
    expect(choices).toHaveLength(2)
    await choices[0].setValue(true)
    expect(wrapper.findAll('.result-view-choices input[type="radio"]')).toHaveLength(2)
    expect(wrapper.text()).toContain('完成直属经理评价，且到达我的绩效结果开始时间时开通')
    expect(wrapper.text()).toContain('完成直属经理评价，立即开通')
    await choices[1].setValue(true)
    await wrapper.findAll('.result-view-choices input[type="radio"]')[1].setValue(true)
    const latest = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as any
    expect(latest.node_settings['result_view-2'].result_view).toMatchObject({ automatic_enabled: true, manual_enabled: true, automatic_rule: 'PREVIOUS_IMMEDIATE' })
  })

  it('persists editable flow settings through v-model without changing template nodes', async () => {
    const wrapper = mount(PerformanceProjectFlowSettings, {
      props: { nodes: [reviewer360Node(1), node('result_view', 2)] },
    })

    await wrapper.get('.outline-button').trigger('click')
    const drawer = document.body.querySelector('[aria-label="360°评估人设置"]')
    expect(drawer).not.toBeNull()
    expect(drawer?.querySelector('.invite-settings-number-with-prefix .performance-select-shell__selector.invite-settings-prefix-select')).not.toBeNull()
    const minimumInput = drawer?.querySelector('input[aria-label="最少邀请人数"]') as HTMLInputElement
    minimumInput.value = '7'
    minimumInput.dispatchEvent(new Event('input', { bubbles: true }))
    await wrapper.vm.$nextTick()
    ;(drawer?.querySelector('.performance-drawer-footer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    await wrapper.get('.result-view-settings input').setValue(true)

    const updates = wrapper.emitted('update:modelValue') || []
    const latest = updates.at(-1)?.[0] as { node_settings: Record<string, Record<string, unknown>> }
    expect(latest.node_settings['evaluation-1'].invite).toMatchObject({ minimum_invited_count: 7, maximum_invited_count: null, second_prompt_enabled: false, second_prompt_count: null })
    expect(latest.node_settings['result_view-2'].result_view).toMatchObject({ automatic_enabled: true, manual_enabled: false, automatic_rule: 'PREVIOUS_AND_START' })
    expect(wrapper.findAll('.flow-node-card h2').map(item => item.text())).toEqual(['评估型环节', '绩效结果查看环节'])
  })
})

describe('calibration rule read-only summary', () => {
  const rule = {
    subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'RULE' as const, allow_authorize: true,
    subject_groups: [{ conditions: [{ field: 'employee' as const, operator: 'INCLUDE' as const, values: ['E1'] }] }],
    scope_groups: [
      { conditions: [{ field: 'department' as const, operator: 'INCLUDE' as const, values: ['D1'] }, { field: 'employee' as const, operator: 'EXCLUDE' as const, values: ['E2'] }] },
      { conditions: [{ field: 'calibrator_relation' as const, operator: 'INCLUDE' as const, values: ['DIRECT_SUBORDINATES'] }] },
    ],
  }
  const peopleOptions = [{ value: 'E1', label: '张三（E1）' }, { value: 'E2', label: '李四(E2)' }]
  const organizationTree = [{ value: 'root', label: '总部', level: 1, children: [{ value: 'D1', label: '研发部', level: 2, children: [] }] }]
  afterEach(() => { vi.useRealTimers(); document.body.innerHTML = '' })

  it('initializes no rules and keeps explicitly saved rules unchanged', () => {
    const settings = { node_settings: {}, node_times: {} } as Parameters<typeof initializeProjectFlow>[1]
    initializeProjectFlow([node('calibration', 1)], settings)
    expect(settings.node_settings['calibration-1'].calibration?.phases[0].rules).toEqual([])
    settings.node_settings['calibration-1'].calibration!.phases[0].rules.push(structuredClone(rule))
    initializeProjectFlow([node('calibration', 1)], settings)
    expect(settings.node_settings['calibration-1'].calibration?.phases[0].rules).toEqual([rule])
  })

  it('resolves names, nested departments, all operators and AND/OR without exposing unresolved employee numbers', () => {
    expect(summarizeCalibrationRule(rule, { subject: true, peopleOptions })).toBe('人员 包含 张三')
    expect(summarizeCalibrationRule(rule, { peopleOptions, organizationTree })).toBe('（部门 包含 研发部 且 人员 不包含 李四） 或 （与校准人关系 包含 校准人的直属下级）')
    expect(summarizeCalibrationRule(rule, { subject: true })).toBe('人员 包含 人员信息不可用')
    expect(normalizeCalibrationPersonLabel({ value: 'E1', label: 'E1' })).toBe('人员信息不可用')
    expect(normalizeCalibrationPersonLabel({ value: 'E1', label: '旧名称', display_name: ' 新名称 ' })).toBe('新名称')
    expect(summarizeCalibrationRule({ ...rule, scope: 'PROJECT_ALL' })).toBe('项目全员')
    expect(summarizeCalibrationRule({ ...rule, subject_groups: undefined }, { subject: true })).toBe('暂未配置')
    const dated = { ...rule, scope_groups: [{ conditions: [{ field: 'hire_date' as const, operator: 'not_before' as const, values: ['2026-01-01'] }] }] }
    expect(summarizeCalibrationRule(dated)).toBe('入职日期 不早于 2026-01-01')
  })

  it('shows saved authorization as text and passes real condition groups into both summaries', () => {
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], peopleOptions, organizationTree,
      modelValue: { node_settings: { 'calibration-1': { calibration: { force_distribution_enabled: false, phases: [{ rules: [rule, { ...rule, allow_authorize: false }] }] } } }, node_times: {} },
    } })
    expect(wrapper.findAll('.rule-authorization').map(cell => cell.text())).toEqual(['是', '否'])
    expect(wrapper.findAll('.rule-row input')).toHaveLength(0)
    const summaries = wrapper.findAllComponents(PerformanceCalibrationRuleSummary)
    expect(summaries).toHaveLength(4)
    expect(summaries[0].get('.rule-summary').attributes('aria-label')).toBe('人员 包含 张三')
    expect(summaries[1].get('.rule-summary').attributes('aria-label')).toContain('部门 包含 研发部 且 人员 不包含 李四')
    wrapper.unmount()
  })

  it('keeps the full structured popup open on pointer transfer, closes after leaving, and resets after Escape', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceCalibrationRuleSummary, { attachTo: document.body, props: { rule, peopleOptions, organizationTree }, global: { stubs: { Teleport: false } } })
    const trigger = wrapper.get('.rule-summary')
    await trigger.trigger('mouseenter')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('open-options')).toHaveLength(1)
    const popup = document.body.querySelector<HTMLElement>('.calibration-rule-summary-popover')!
    expect(popup.textContent).toContain('研发部')
    expect(popup.textContent).toContain('李四')
    expect(popup.textContent).toContain('且')
    expect(popup.textContent).toContain('或')
    await trigger.trigger('mouseleave')
    vi.advanceTimersByTime(60)
    popup.dispatchEvent(new MouseEvent('mouseenter'))
    vi.advanceTimersByTime(150)
    await wrapper.vm.$nextTick()
    expect(document.body.contains(popup)).toBe(true)
    popup.dispatchEvent(new MouseEvent('mouseleave'))
    vi.advanceTimersByTime(99)
    await wrapper.vm.$nextTick()
    expect(document.body.contains(popup)).toBe(true)
    vi.advanceTimersByTime(1)
    await wrapper.vm.$nextTick()
    expect(document.body.contains(popup)).toBe(false)
    await trigger.trigger('focusin')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(trigger.attributes('aria-expanded')).toBe('false')
    await trigger.trigger('mouseenter')
    await trigger.trigger('mouseleave')
    vi.advanceTimersByTime(100)
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('.calibration-rule-summary-popover')).toBeNull()
    wrapper.unmount()
    vi.runOnlyPendingTimers()
  })
})

describe('CR-013 calibration editing policy', () => {
  const rule = (id: string) => ({ rule_id: id, subject_type: 'PERSON' as const, operator: 'INCLUDE' as const, scope: 'PROJECT_ALL' as const, allow_authorize: false })
  const initial = () => ({ node_settings: { 'calibration-1': { calibration: { force_distribution_enabled: true, distribution: { mode: 'UNIFIED' as const, rules: [], scope_configured: false }, phases: [{ phase_id: 'p1', rules: [rule('r1'), rule('r2')] }, { phase_id: 'p2', rules: [rule('r3')] }] } } }, node_times: { 'calibration-1': { start_at: '2027-01-01T00:00:00Z', end_at: '2027-01-09T00:00:00Z', phase_times: { p1: { start_at: '2027-01-01T00:00:00Z', end_at: '2027-01-02T00:00:00Z' }, p2: { start_at: '2027-01-08T00:00:00Z', end_at: '2027-01-09T00:00:00Z' } } } } })
  const policy = (canDelete = true) => ({ server_now: '2026-11-06T00:00:00Z', can_edit_result_opening: true, calibration_nodes: { 'calibration-1': { can_edit_distribution: false, distribution_disabled_reason: '校准阶段已经开始', can_edit_rule_content: false, can_edit_phase_content: false, phases: { p1: { can_delete: canDelete, delete_disabled_reason: canDelete ? null : '阶段已截止，请先延期保存' }, p2: { can_delete: true, delete_disabled_reason: null } } } } })
  function started(canDelete = true) {
    return mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], modelValue: initial(), savedFlowSettings: initial(), baselineFlowSettings: initial(), projectStatus: 'STARTED', editingPolicy: policy(canDelete), calibrationBaseDigest: 'digest-1', projectId: 12, projectPayload: { name: '项目一', description: null, administrators: [] } } })
  }
  beforeEach(() => {
    vi.spyOn(performanceProjectApi, 'calibrationPreview').mockResolvedValue({})
    vi.spyOn(performanceProjectApi, 'calibrationRulePreview').mockResolvedValue({ subject_group_counts: [], scope_group_counts: [], total_count: 0, selected: [], people: [] })
  })
  afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })
  it('locks every distribution control and existing rule content while allowing additions', async () => {
    const wrapper = started(false)
    expect(wrapper.get('[aria-label="绩效结果强制建议分布"]').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('input[type="radio"]').every(input => (input.element as HTMLInputElement).disabled)).toBe(true)
    expect(wrapper.get('.distribution-add-rule').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('.rule-actions button').filter(button => button.text() === '编辑').every(button => button.attributes('disabled') !== undefined)).toBe(true)
    expect(wrapper.findAll('.rule-row input[type="checkbox"]')).toHaveLength(0)
    expect(wrapper.findAll('.rule-authorization').map(cell => cell.text())).toEqual(['否', '否', '否'])
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.findAll('.phase-heading button')[0].attributes('disabled')).toBeDefined()
    await wrapper.findAll('.add-rule')[0].trigger('click')
    expect(wrapper.findComponent(PerformanceCalibrationRuleDrawer).exists()).toBe(true)
    wrapper.unmount()
  })
  it('keeps deletion cancelled/failed unchanged and sends notification only in the saved operation', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update').mockRejectedValueOnce(new Error('failed')).mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings, calibration_base_digest: 'digest-2', editing_policy: policy() } as any))
    const wrapper = started()
    await wrapper.findAll('.rule-actions button')[1].trigger('click')
    ;(document.body.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click(); await flushPromises()
    expect(update).not.toHaveBeenCalled(); expect(wrapper.findAll('.rule-row')).toHaveLength(3)
    await wrapper.findAll('.rule-actions button')[1].trigger('click')
    const checkbox = document.body.querySelector('.performance-confirm-dialog__check-field input') as HTMLInputElement
    checkbox.click(); await flushPromises()
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click(); await flushPromises()
    expect(wrapper.findAll('.rule-row')).toHaveLength(3)
    expect(document.body.querySelector('[role="alertdialog"]')).not.toBeNull()
    expect(document.body.textContent).toContain('删除保存失败')
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click(); await flushPromises()
    expect(update).toHaveBeenLastCalledWith(12, { flow_settings: expect.any(Object), calibration_operations: [{ operation: 'delete_rule', node_id: 'calibration-1', phase_id: 'p1', rule_id: 'r1' }], calibration_base_digest: 'digest-1', notify_calibrators: true })
    expect(wrapper.findAll('.rule-row')).toHaveLength(2)
    expect(wrapper.emitted('saved')?.at(-1)?.[0]).toMatchObject({ calibration_base_digest: 'digest-2' })
    wrapper.unmount()
  })
  it('keeps new phase rules local and leaves all date editing to the time step', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update')
    const wrapper = started()
    await wrapper.get('.add-phase').trigger('click'); await flushPromises()
    expect(update).not.toHaveBeenCalled()
    expect(wrapper.findComponent(PerformanceDateTimeField).exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '保存新增校准阶段')).toBe(false)
    expect(wrapper.emitted('pending-change')?.at(-1)).toEqual([false])
    const draft = wrapper.emitted('update:modelValue')!.at(-1)![0] as any
    const added = draft.node_settings['calibration-1'].calibration.phases[2]
    expect(added.phase_id).toBeTruthy()
    expect(added.rules).toEqual([])
    expect(draft.node_times['calibration-1'].phase_times[added.phase_id]).toEqual({ start_at: '', end_at: '' })
    await wrapper.findAll('.add-rule').at(-1)!.trigger('click')
    expect(wrapper.emitted('pending-change')?.at(-1)).toEqual([true])
    wrapper.getComponent(PerformanceCalibrationRuleDrawer).vm.$emit('confirm', { ...rule(''), description: '新阶段规则' })
    await flushPromises()
    const updated = wrapper.emitted('update:modelValue')!.at(-1)![0] as any
    expect(updated.node_settings['calibration-1'].calibration.phases[2].rules[0].description).toBe('新阶段规则')
    expect(wrapper.emitted('pending-change')?.at(-1)).toEqual([false])
    expect(update).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('下一步“起止时间”')
    expect(wrapper.findAll('button').some(button => button.text() === '取消新增阶段')).toBe(false)
    wrapper.unmount()
  })
  it('rechecks a pending phase before confirming an already open invitation drawer', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update')
    const wrapper = started()
    await wrapper.setProps({ nodes: [reviewer360Node(2), node('calibration', 1)] })
    await wrapper.get('.outline-button').trigger('click'); await flushPromises()
    expect(wrapper.emitted('pending-change')?.at(-1)).toEqual([true])
    const drawer = wrapper.getComponent(PerformanceProject360InviteSettingsDrawer)
    await wrapper.get('.add-phase').trigger('click'); await flushPromises()
    drawer.vm.$emit('confirm', { ...drawer.props('settings'), minimum_invited_count: 7 })
    await flushPromises()
    expect(update).not.toHaveBeenCalled()
    expect(drawer.props('saveError')).toContain('起止时间')
    expect(wrapper.findAll('.calibration-phase')).toHaveLength(3)
    wrapper.unmount()
  })

  it('does not add or cancel phases while an immediate flow save is in progress', async () => {
    vi.spyOn(performanceProjectApi, 'get').mockResolvedValue({} as any)
    let finish!: (value: any) => void
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const wrapper = started()
    await wrapper.findAll('.add-rule')[0].trigger('click')
    wrapper.getComponent(PerformanceCalibrationRuleDrawer).vm.$emit('confirm', rule('r-new'))
    await flushPromises()
    expect(wrapper.get('.add-phase').attributes('disabled')).toBeDefined()
    await wrapper.get('.add-phase').trigger('click')
    expect(wrapper.findAll('.calibration-phase')).toHaveLength(2)
    finish({ flow_settings: update.mock.calls[0][1].flow_settings }); await flushPromises()
    expect(wrapper.get('.add-phase').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('deletes an allowed existing phase with an explicit operation and unchanged surviving dates', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings, editing_policy: policy() } as any))
    const wrapper = started()
    await wrapper.findAll('.phase-heading button')[0].trigger('click')
    expect(update).not.toHaveBeenCalled()
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click(); await flushPromises()
    expect(update.mock.calls[0][1]).toMatchObject({ calibration_operations: [{ operation: 'delete_phase', node_id: 'calibration-1', phase_id: 'p1' }], notify_calibrators: false })
    expect(update.mock.calls[0][1].flow_settings?.node_times['calibration-1'].phase_times).toEqual({ p2: initial().node_times['calibration-1'].phase_times.p2 })
    wrapper.unmount()
  })
  it('persists deleting the last rule without restoring defaults and validates beneath the add-phase action', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings, editing_policy: policy() } as any))
    const wrapper = started()
    await wrapper.setProps({ showCalibrationError: true })
    const deletion = wrapper.findAll('.rule-actions button').filter(button => button.text() === '删除').at(-1)!
    expect(deletion.attributes('disabled')).toBeUndefined()
    await deletion.trigger('click')
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(update.mock.calls[0][1]).toMatchObject({ calibration_operations: [{ operation: 'delete_rule', node_id: 'calibration-1', phase_id: 'p2', rule_id: 'r3' }] })
    expect(update.mock.calls[0][1].flow_settings!.node_settings['calibration-1'].calibration!.phases[1].rules).toEqual([])
    expect(wrapper.findAll('.calibration-phase')[1].findAll('.rule-row')).toHaveLength(0)
    expect(wrapper.get('.add-phase').element.nextElementSibling?.textContent).toBe('请配置校准范围')
    await wrapper.setProps({ modelValue: update.mock.calls[0][1].flow_settings })
    expect(wrapper.findAll('.calibration-phase')[1].findAll('.rule-row')).toHaveLength(0)
    wrapper.unmount()
  })
  it('saves rule deletion in a closed phase without enabling phase deletion or rule editing', async () => {
    const update = vi.spyOn(performanceProjectApi, 'update').mockImplementation(async (_id, patch) => ({ flow_settings: patch.flow_settings, editing_policy: policy(false) } as any))
    const wrapper = started(false)
    const phase = wrapper.findAll('.calibration-phase')[0]
    expect(phase.get('.phase-heading button').attributes('disabled')).toBeDefined()
    expect(phase.get('.rule-actions button[aria-label="编辑"]').attributes('disabled')).toBeDefined()
    const deletion = phase.get('.rule-actions button[aria-label="删除"]')
    expect(deletion.attributes('disabled')).toBeUndefined()
    await deletion.trigger('click')
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click(); await flushPromises()
    expect(update).toHaveBeenCalledOnce()
    const patch = update.mock.calls[0][1]
    expect(patch.calibration_operations).toEqual([{ operation: 'delete_rule', node_id: 'calibration-1', phase_id: 'p1', rule_id: 'r1' }])
    expect(patch.flow_settings?.node_times).toEqual(initial().node_times)
    expect(phase.findAll('.rule-row')).toHaveLength(1)
    expect(phase.get('.phase-heading button').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
  it('uses saved phase windows even when current draft dates were extended', async () => {
    const wrapper = started(false)
    const extended = initial(); extended.node_times['calibration-1'].phase_times.p1.end_at = '2030-01-02T00:00:00Z'
    await wrapper.setProps({ modelValue: extended })
    expect(wrapper.findAll('.phase-heading button')[0].attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})

describe('calibration assignment counts', () => {
  afterEach(() => { vi.restoreAllMocks() })
  it('uses the backend resolved coverage instead of assuming every rule covers the project', async () => {
    vi.spyOn(performanceProjectApi, 'calibrationPreview').mockResolvedValue({ 'calibration-1': { role_code: 'assessment.calibrator', evaluated_count: 3, assigned_count: 1, unassigned_count: 2, phases: [] } })
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], evaluatedCount: 3, projectId: 1, projectPayload: { name: '项目一', description: null, administrators: [] } } })
    expect(wrapper.get('.calibration-summary').text()).not.toContain('3 人已分配')
    await vi.waitFor(() => expect(wrapper.get('.calibration-summary').text()).toContain('1 人已分配校准'))
    expect(wrapper.get('.calibration-summary').text()).toContain('2 人未分配校准人')
    wrapper.unmount()
  })
  it('never displays fabricated counts when assignment resolution fails', async () => {
    vi.spyOn(performanceProjectApi, 'calibrationPreview').mockRejectedValue(new Error('network'))
    const wrapper = mount(PerformanceProjectFlowSettings, { props: { nodes: [node('calibration', 1)], evaluatedCount: 3, projectId: 1, projectPayload: { name: '项目一', description: null, administrators: [] } } })
    await vi.waitFor(() => expect(wrapper.get('.calibration-summary').text()).toContain('校准分配计算失败'))
    expect(wrapper.get('.calibration-summary').text()).not.toContain('人已分配校准')
    wrapper.unmount()
  })
})
