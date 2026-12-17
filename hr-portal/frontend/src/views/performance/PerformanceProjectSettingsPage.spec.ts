import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'

const mocks = vi.hoisted(() => ({
  get: vi.fn(), listTemplates: vi.fn(), getTemplateWorkflow: vi.fn(), push: vi.fn(), leaveGuard: vi.fn(), success: vi.fn(),
  listEvaluatorOptions: vi.fn(), previewEvaluators: vi.fn(), previewEvaluatorPeople: vi.fn(), update: vi.fn(), otherSettings: vi.fn(),
  evaluatorConflicts: vi.fn(), evaluatorConflictPeople: vi.fn(), excludeEvaluatorConflicts: vi.fn(),
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { cycleId: '1', id: '2' } }),
  useRouter: () => ({ push: mocks.push }),
  onBeforeRouteLeave: (guard: unknown) => mocks.leaveGuard(guard),
}))
vi.mock('element-plus', async () => {
  const actual = await vi.importActual<typeof import('element-plus')>('element-plus')
  return { ...actual, ElMessage: { ...actual.ElMessage, success: mocks.success } }
})
vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, performanceProjectApi: mocks, performanceOtherSettingsApi: { manualResultOpening: mocks.otherSettings } }
})

import PerformanceProjectSettingsPage from './PerformanceProjectSettingsPage.vue'
import PerformanceAudienceRuleEditor from '@/components/performance/PerformanceAudienceRuleEditor.vue'
import PerformanceCalibrationRuleDrawer from '@/components/performance/PerformanceCalibrationRuleDrawer.vue'
import PerformanceProjectFlowSettings from '@/components/performance/PerformanceProjectFlowSettings.vue'
import PerformanceProjectTimeSettings from '@/components/performance/PerformanceProjectTimeSettings.vue'
import PerformanceDateTimeField from '@/components/performance/PerformanceDateTimeField.vue'
import PerformanceProjectDialog from '@/components/performance/PerformanceProjectDialog.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'

function page(realDialog = false, realFlow = false, realAudience = false) {
  return mount(PerformanceProjectSettingsPage, {
    global: { stubs: {
      teleport: { template: '<div><slot /></div>' },
      // element-plus 2.7 的 ElSelect 在被 stub 的 Teleport 下会无限递归更新（仅 jsdom + stub 环境），
      // 这里只关心受众预览的人员列表与统计，下拉本身不做像素断言，故用桩替换。
      ElSelect: true,
      ElOption: true,
      UiPageHeader: { props: ['title'], emits: ['back'], template: '<header><button @click="$emit(\'back\')">返回</button><span>{{ title }}</span><slot name="subtitle" /><slot name="actions" /></header>' },
      PerformanceAudienceRuleEditor: realAudience ? false : { props: ['modelValue', 'allowedFields', 'snapshotOptions', 'disabled', 'error'], template: '<div data-testid="audience-editor"><slot name="group-heading-extra" :index="0" /><p v-if="error" role="alert">{{ error }}</p></div>' },
      PerformanceProjectDialog: !realDialog,
      PerformancePermissionButton: { props: ['allowed', 'disabled'], template: '<button v-if="allowed" :disabled="disabled"><slot /></button>' },
      PerformanceProjectFlowSettings: !realFlow,
      PerformanceProjectTimeSettings: !realFlow,
    } },
  })
}
function button(wrapper: ReturnType<typeof page>, label: string) {
  return wrapper.findAll('button').find(item => item.text() === label)!
}
function finalStepButton(wrapper: ReturnType<typeof page>) {
  const status = wrapper.getComponent(PerformanceProjectTimeSettings).props('projectStatus')
  return button(wrapper, status === 'STARTED' ? '保存' : '完成')
}

beforeEach(() => {
  setActivePinia(createPinia())
  Object.values(mocks).forEach(mock => mock.mockReset())
  mocks.get.mockResolvedValue({
    id: 2, name: '新疆项目', description: '', administrators: [], data_managers: ['HRBP'], template_id: null,
    start_at: null, end_at: null, evaluated_count: 0, status: 'DRAFT',
    flow_settings: { node_settings: {}, node_times: {} },
    evaluator_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E1'] }] }] },
  })
  mocks.listTemplates.mockResolvedValue([
    { template_id: 11, name: '半年度绩效评估', description: '模板说明', status: 'active' },
    { template_id: 12, name: '全年度绩效评估', description: '另一模板', status: 'active' },
  ])
  mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [] })
  mocks.previewEvaluators.mockResolvedValue({ matched_count: 5, task_generation_count: 4, report_count: 5, report_only_count: 1, group_counts: [5] })
  mocks.previewEvaluatorPeople.mockResolvedValue({ items: [{ employee_no: 'E1', display_name: '员工一', direct_supervisor: '经理', company_org: '集团', department: '研发', department_2: '平台', department_3: '后端', job_family: '技术', job_category: '研发', standard_position: '软件工程师', status: 'task', report_only: false }], total: 1, page: 1, page_size: 50 })
  mocks.evaluatorConflicts.mockResolvedValue({ total: 0 })
  mocks.evaluatorConflictPeople.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
  mocks.otherSettings.mockResolvedValue({ manual_result_opening_enabled: true })
  mocks.listEvaluatorOptions.mockResolvedValue({
    organization_tree: [],
    people: [{ value: 'E001', label: '张三（E001）' }, { value: 'E002', label: '李四（E002）' }],
    employee_types: [],
  })
})

it('使用项目 ID 加载手动开通开关，失败时禁用并允许重试', async () => {
  const project = { ...await mocks.get(), template_id: 11 }
  mocks.get.mockResolvedValue(project)
  mocks.update.mockResolvedValue(project)
  mocks.otherSettings.mockRejectedValueOnce(new Error('offline'))
  const wrapper = page()
  await flushPromises()
  expect(mocks.otherSettings).toHaveBeenCalledWith(2)
  await button(wrapper, '下一步').trigger('click'); await flushPromises()
  await button(wrapper, '下一步').trigger('click'); await flushPromises()
  expect(wrapper.getComponent(PerformanceProjectFlowSettings).props('manualOpeningSettingLoaded')).toBe(false)
  await wrapper.get('.flow-setting-error button').trigger('click')
  await flushPromises()
  expect(wrapper.getComponent(PerformanceProjectFlowSettings).props('manualOpeningSettingLoaded')).toBe(true)
})

describe('copied project configuration', () => {
  const rules = { groups: [{ conditions: [{ field: 'employee' as const, operator: 'include' as const, values: ['E1'] }] }] }

  async function copiedProject() {
    const project = { ...await mocks.get(), template_id: 11, configuration_completed: false, evaluator_rules: { groups: [] } }
    mocks.get.mockResolvedValue(project)
    usePerformanceProjectContextStore().saveProjectCopyAudience(1, 2, rules)
    return project
  }

  it('discards conflicting one-time prefill on leave and reopens the empty saved audience', async () => {
    await copiedProject()
    mocks.evaluatorConflicts.mockResolvedValue({ total: 1 })
    const wrapper = page()
    await flushPromises()
    expect(wrapper.get('.project-status-badge').text()).toBe('待完成配置')
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    await button(wrapper, '返回').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('修改尚未保存，确定离开此页面吗？')
    await button(wrapper, '离开').trigger('click')
    await flushPromises()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    wrapper.unmount()

    const reopened = page()
    await flushPromises()
    const groups = reopened.getComponent(PerformanceAudienceRuleEditor).props('modelValue')
    expect(groups.every((group: any) => group.conditions.every((condition: any) => !condition.field && !condition.values.length))).toBe(true)
    expect(reopened.get('.project-status-badge').text()).toBe('待完成配置')
    expect(mocks.update).not.toHaveBeenCalled()
    reopened.unmount()
  })

  it('persists unchanged copied rules on next and retains them when reopened', async () => {
    const project = await copiedProject()
    mocks.update.mockImplementation(async (_id, patch) => {
      const saved = { ...project, ...patch }
      mocks.get.mockResolvedValue(saved)
      return saved
    })
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, expect.objectContaining({ evaluator_rules: rules }))
    for (const key of ['administrators', 'administrator_employee_nos', 'unresolved_administrators']) {
      expect(mocks.update.mock.calls[0][1]).not.toHaveProperty(key)
      expect(wrapper.getComponent(PerformanceProjectFlowSettings).props('projectPayload')).not.toHaveProperty(key)
    }
    expect(wrapper.get('.project-status-badge').text()).toBe('待完成配置')
    await button(wrapper, '返回').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('修改尚未保存，确定离开此页面吗？')
    wrapper.unmount()
    const reopened = page()
    await flushPromises()
    expect(reopened.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    reopened.unmount()
  })

  it('keeps copied rules unsaved after a failed save and allows retry', async () => {
    const project = await copiedProject()
    mocks.update.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce({ ...project, evaluator_rules: rules })
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(wrapper.find('#project-info-title').exists()).toBe(true)
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledTimes(2)
    expect(wrapper.find('#project-info-title').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps the unsaved copied audience when basic information is saved independently', async () => {
    const project = await copiedProject()
    mocks.update.mockImplementation(async (_id, patch) => {
      const saved = { ...project, ...patch }
      mocks.get.mockResolvedValue(saved)
      return saved
    })
    const wrapper = page()
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    wrapper.getComponent(PerformanceProjectDialog).vm.$emit('submit', { name: '新的副本名称' })
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { name: '新的副本名称' })
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenLastCalledWith(2, expect.objectContaining({ evaluator_rules: rules }))
    wrapper.unmount()
  })

  it('switches to ready only after successful final completion and reopens ready', async () => {
    const project = await copiedProject()
    const flow_settings = {
      node_settings: { result: { result_view: { automatic_enabled: true, manual_enabled: false, automatic_rule: 'PREVIOUS_AND_START' } } },
      node_times: { result: { start_at: '2099-01-01T01:00:00Z', end_at: '2099-01-03T01:00:00Z', appeal_deadline: '2099-01-02T01:00:00Z' } },
    }
    let saved = { ...project, flow_settings }
    mocks.get.mockImplementation(async () => saved)
    mocks.update.mockImplementation(async (_id, patch) => { saved = { ...saved, ...patch }; return saved })
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'result', node_type: 'result_view', name: '结果查看', order: 1 }] })
    const wrapper = page(false, true)
    await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.get('.project-status-badge').text()).toBe('待完成配置')
    mocks.update.mockRejectedValueOnce(new Error('network'))
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(wrapper.get('.project-status-badge').text()).toBe('待完成配置')
    expect(mocks.push).not.toHaveBeenCalled()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenLastCalledWith(2, expect.objectContaining({ configuration_completed: true }))
    expect(wrapper.get('.project-status-badge').text()).toBe('待启动')
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    wrapper.unmount()
    const reopened = page()
    await flushPromises()
    expect(reopened.get('.project-status-badge').text()).toBe('待启动')
    expect(reopened.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    reopened.unmount()
  })

  it.each([
    [false, '待完成配置'], [undefined, '待完成配置'], [true, '待启动'],
  ])('shows the draft completion state %s as %s', async (configuration_completed, label) => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), configuration_completed })
    const wrapper = page()
    await flushPromises()
    expect(wrapper.get('.project-status-badge').text()).toBe(label)
    wrapper.unmount()
  })
})

describe('duplicate reviewees', () => {
  async function draft() {
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11 })
  }

  it('blocks next with a conflict and opens the existing people table through an independent provider', async () => {
    await draft()
    mocks.evaluatorConflicts.mockResolvedValue({ total: 4 })
    mocks.evaluatorConflictPeople.mockResolvedValue(await mocks.previewEvaluatorPeople())
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(wrapper.get('.audience-conflicts').text()).toContain('有 4 人已在本周期的其他项目')
    expect(wrapper.find('#project-info-title').exists()).toBe(true)
    expect(mocks.update).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="查看重复人员"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.performance-management-table').exists()).toBe(true)
    expect(mocks.evaluatorConflictPeople).toHaveBeenCalledWith(1, expect.objectContaining({ project_id: 2 }), '', 1, 50)
    expect(mocks.previewEvaluatorPeople).toHaveBeenCalledTimes(1)
    await wrapper.get('.performance-task-overlay button').trigger('click')
    expect(wrapper.find('.performance-task-overlay').exists()).toBe(false)
    expect(wrapper.get('.audience-conflicts').text()).toContain('移除人员')
    wrapper.unmount()
  })

  it('applies the server full-set exclusion to all branches without saving until next', async () => {
    await draft()
    mocks.evaluatorConflicts.mockResolvedValue({ total: 140 })
    const groups = [
      { conditions: [{ field: 'department', operator: 'include', values: ['研发'] }, { field: 'employee', operator: 'exclude', values: ['E0', 'E1', 'E2'] }] },
      { conditions: [{ field: 'employee_type', operator: 'include', values: ['正式'] }, { field: 'employee', operator: 'exclude', values: ['E1', 'E2'] }] },
    ]
    const existing = [
      { value: 'E0', label: '同名（E0）', avatar_url: '/avatar/e0', avatar_fallback_text: '零' },
      { value: 'E1', label: '同名（E1）', avatar_url: '/avatar/e1', avatar_fallback_text: '一' },
    ]
    mocks.listEvaluatorOptions.mockResolvedValue({ organization_tree: [], employee_types: [], people: existing })
    const excludedPeople = ['E0', 'E1', 'E2'].map(value => ({ value, label: '同名' }))
    mocks.excludeEvaluatorConflicts.mockResolvedValue({ evaluator_rules: { groups }, excluded_count: 140, people: excludedPeople })
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    mocks.evaluatorConflicts.mockResolvedValue({ total: 0 })
    await button(wrapper, '移除人员').trigger('click')
    await flushPromises()
    expect(mocks.excludeEvaluatorConflicts).toHaveBeenCalledWith(1, expect.objectContaining({ project_id: 2 }))
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(groups)
    const merged = [{ ...existing[0], label: '同名' }, { ...existing[1], label: '同名' }, excludedPeople[2]]
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('snapshotOptions')?.people).toEqual(merged)
    expect(wrapper.find('.audience-conflicts').exists()).toBe(false)
    expect(mocks.update).not.toHaveBeenCalled()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, expect.objectContaining({ evaluator_rules: { groups } }))
    expect(wrapper.getComponent(PerformanceProjectFlowSettings).props('peopleOptions')).toEqual(merged)
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
    expect(wrapper.find('#project-info-title').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps the draft on failure and retries the conflict check', async () => {
    await draft()
    mocks.evaluatorConflicts.mockRejectedValue(new Error('network'))
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('重复人员检查失败，请重试')
    expect(mocks.update).not.toHaveBeenCalled()
    mocks.evaluatorConflicts.mockResolvedValue({ total: 4 })
    await button(wrapper, '重试检查').trigger('click')
    await flushPromises()
    mocks.excludeEvaluatorConflicts.mockRejectedValue(new Error('network'))
    const before = wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')
    await button(wrapper, '移除人员').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('移除重复人员失败，请重试')
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(before)
    expect(wrapper.get('.audience-conflicts').text()).toContain('有 4 人')
    wrapper.unmount()
  })

  it('does not accept an old conflict response or advance while rules change', async () => {
    await draft()
    let resolve!: (value: { total: number }) => void
    mocks.evaluatorConflicts.mockReturnValue(new Promise(done => { resolve = done }))
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    wrapper.getComponent(PerformanceAudienceRuleEditor).vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    resolve({ total: 4 })
    await flushPromises()
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')[0].conditions[0].values).toEqual(['E1'])
    expect(wrapper.text()).toContain('有 4 人')
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('ignores a response for rules that have been replaced before the check finishes', async () => {
    await draft()
    let resolve!: (value: { total: number }) => void
    mocks.evaluatorConflicts.mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = page()
    await flushPromises()
    wrapper.getComponent(PerformanceAudienceRuleEditor).vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    await wrapper.vm.$nextTick()
    resolve({ total: 99 })
    await flushPromises()
    expect(wrapper.text()).not.toContain('有 99 人')
    mocks.evaluatorConflicts.mockResolvedValue({ total: 0 })
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.evaluatorConflicts).toHaveBeenLastCalledWith(1, expect.objectContaining({ evaluator_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }] } }))
    expect(wrapper.find('#project-info-title').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['STARTED', 'ARCHIVED'])('does not check or allow exclusion on locked %s projects', async status => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, status })
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.evaluatorConflicts).not.toHaveBeenCalled()
    expect(wrapper.find('.audience-conflicts').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('project audience visibility', () => {
  it('does not mount or load the audience before confirming a template', async () => {
    const wrapper = page()
    await flushPromises()
    expect(wrapper.find('#people-title').exists()).toBe(false)
    expect(wrapper.find('[data-testid="audience-editor"]').exists()).toBe(false)
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    await button(wrapper, '选择绩效模板').trigger('click')
    await wrapper.findAll('input[type="radio"]')[0].setValue()
    expect(wrapper.find('#people-title').exists()).toBe(false)
    await button(wrapper, '取消').trigger('click')
    expect(wrapper.find('#people-title').exists()).toBe(false)
    await button(wrapper, '选择绩效模板').trigger('click')
    await wrapper.findAll('input[type="radio"]')[0].setValue()
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(wrapper.get('#people-title').text()).toContain('被评估人')
    expect(wrapper.find('[data-testid="audience-editor"]').exists()).toBe(true)
    expect(mocks.getTemplateWorkflow).toHaveBeenCalledWith(1, 11)
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps missing-template validation visible while the audience is hidden', async () => {
    const wrapper = page()
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    expect(wrapper.find('#people-title').exists()).toBe(false)
    expect(wrapper.findAll('[role="alert"]').some(item => item.text() === '请选择绩效模板')).toBe(true)
    expect(mocks.update).not.toHaveBeenCalled()
    await button(wrapper, '选择绩效模板').trigger('click')
    await wrapper.findAll('input[type="radio"]')[0].setValue()
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="alert"]').some(item => item.text() === '请选择绩效模板')).toBe(false)
    wrapper.unmount()
  })

  it('reopens saved templates with the audience already visible', async () => {
    const original = await mocks.get()
    mocks.get.mockResolvedValue({ ...original, template_id: 11 })
    const wrapper = page()
    await flushPromises()
    expect(wrapper.find('#people-title').exists()).toBe(true)
    expect(wrapper.get('[aria-label="切换模板"]').text()).toBe('切换模板')
    expect(wrapper.get('.template-preview button').text()).toBe('预览')
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1, 2)
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(wrapper.find('#people-title').exists()).toBe(true)
    expect(wrapper.get('.selected-template').text()).toContain('全年度绩效评估')
    wrapper.unmount()
  })
})



describe('calibration people options', () => {
  async function calibrationProject(groups: Record<string, unknown> = {}) {
    const project = {
      ...await mocks.get(), template_id: 11,
      evaluator_rules: { groups: [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }] },
      flow_settings: { node_settings: { calibration: { calibration: { force_distribution_enabled: false, phases: [
        { phase_id: 'phase-1', rules: [{ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false }] },
        { phase_id: 'phase-2', rules: [{ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'RULE', allow_authorize: false, ...groups }] },
      ] } } }, node_times: {} },
    }
    mocks.get.mockResolvedValue(project)
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'calibration', node_type: 'calibration', name: '校准', order: 1 }] })
    return project
  }

  const calibratorList = '[role="listbox"][aria-label="校准人条件值选项"]'

  it('loads people on first focus, shows matches only after typing and reuses the loaded options', async () => {
    await calibrationProject()
    const options = {
      organization_tree: [], employee_types: [],
      people: [{ value: 'E001', label: '张三（E001）' }, { value: 'E002', label: '李四（E002）' }],
    }
    let resolveOptions!: (value: typeof options) => void
    mocks.listEvaluatorOptions.mockReturnValueOnce(new Promise(resolve => { resolveOptions = resolve }))
    const wrapper = page(false, true)
    try {
      await flushPromises()
      await button(wrapper, '下一步').trigger('click')
      await flushPromises()
      await wrapper.findAll('.add-rule')[0].trigger('click')
      expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
      const input = wrapper.get('input[aria-label="校准人条件值"]')
      await input.trigger('focus')
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1, 2)
      expect(wrapper.find(calibratorList).exists()).toBe(false)
      await input.setValue('E001')
      expect(wrapper.get(calibratorList).findAll('[role="option"]')).toHaveLength(0)
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
      resolveOptions(options)
      await flushPromises()
      const matches = wrapper.get(calibratorList).findAll('[role="option"]')
      expect(matches.map(option => option.text())).toEqual(['张三'])
      await matches[0].trigger('click')
      expect(wrapper.findAll('.performance-select-shell__tag-content').map(item => item.text())).toContain('张三')
      await input.trigger('keydown', { key: 'Escape' })
      await input.trigger('click')
      expect(wrapper.find(calibratorList).exists()).toBe(false)
      await input.setValue('李四')
      expect(wrapper.get(calibratorList).findAll('[role="option"]').map(option => option.text())).toEqual(['李四'])
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
      expect(mocks.update).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('retries a failed calibrator options request without losing the drawer draft', async () => {
    await calibrationProject()
    let rejectOptions!: (reason: Error) => void
    mocks.listEvaluatorOptions.mockReturnValueOnce(new Promise((_, reject) => { rejectOptions = reject }))
    const wrapper = page(false, true)
    try {
      await flushPromises()
      await button(wrapper, '下一步').trigger('click')
      await flushPromises()
      await wrapper.findAll('.add-rule')[0].trigger('click')
      await wrapper.get('.calibration-description-input input').setValue('保留校准描述')
      const input = wrapper.get('input[aria-label="校准人条件值"]')
      await input.trigger('click')
      await input.setValue('张三')
      rejectOptions(new Error('network'))
      await flushPromises()
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
      expect(wrapper.text()).toContain('被评估人名单加载失败，请稍后重试')
      expect(wrapper.get(calibratorList).findAll('[role="option"]')).toHaveLength(0)
      await input.trigger('keydown', { key: 'Escape' })
      await input.trigger('click')
      await flushPromises()
      expect(mocks.listEvaluatorOptions.mock.calls).toEqual([[1, 2], [1, 2]])
      expect(wrapper.text()).not.toContain('被评估人名单加载失败，请稍后重试')
      expect(wrapper.find(calibratorList).exists()).toBe(false)
      await input.setValue('张三')
      expect(wrapper.get(calibratorList).findAll('[role="option"]').map(option => option.text())).toEqual(['张三'])
      expect((wrapper.get('.calibration-description-input input').element as HTMLInputElement).value).toBe('保留校准描述')
      expect(mocks.update).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['subject_groups', 'scope_groups'])('resolves saved %s employees in later phases and groups on reopen', async source => {
    const groups = [
      { conditions: [{ field: source === 'subject_groups' ? 'employee' : 'department', operator: 'INCLUDE', values: [] }] },
      { conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] },
    ]
    await calibrationProject({ [source]: groups })
    const wrapper = page(false, true)
    try {
      await flushPromises()
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
      expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1, 2)
      await button(wrapper, '下一步').trigger('click')
      await flushPromises()
      await wrapper.findAll('.rule-actions button')[2].trigger('click')
      expect(wrapper.findAll('.performance-select-shell__tag-content').map(item => item.text())).toContain('张三')
      expect(wrapper.text()).not.toContain('人员信息不可用')
      expect(wrapper.getComponent(PerformanceProjectFlowSettings).props('modelValue')?.node_settings.calibration.calibration?.phases[1].rules[0][source as 'subject_groups' | 'scope_groups']).toEqual(groups)
      expect(mocks.update).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
})

describe('project audience preview', () => {
  it('resolves saved employee rules to display names in the real disabled person selector', async () => {
    const rules = { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['900162'] }] }] }
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, status: 'STARTED', evaluator_rules: rules })
    mocks.listEvaluatorOptions.mockResolvedValue({ organization_tree: [], employee_types: [], people: [{ value: '900162', label: 'judy.zhu朱君兰（900162）' }] })
    const wrapper = page(false, false, true)
    await flushPromises()
    const labels = wrapper.findAll('.performance-select-shell__tag-content').map(item => item.text())
    expect(labels).toContain('judy.zhu朱君兰')
    expect(labels).not.toContain('900162')
    expect(labels).not.toContain('judy.zhu朱君兰（900162）')
    expect(wrapper.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    expect(wrapper.get('input[aria-label="员工范围"]').attributes('disabled')).toBeDefined()
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['STARTED', 'ARCHIVED'])('locks reviewee conditions and omits evaluator_rules for %s projects', async status => {
    const project = { ...await mocks.get(), template_id: 11, status, evaluator_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E1'] }] }] } }
    mocks.get.mockResolvedValue(project)
    mocks.update.mockResolvedValue(project)
    const wrapper = page()
    await flushPromises()
    const editor = wrapper.getComponent(PerformanceAudienceRuleEditor)
    expect(editor.props('disabled')).toBe(true)
    editor.vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    await flushPromises()
    expect(mocks.previewEvaluators).toHaveBeenCalledWith(1, expect.objectContaining({ project_id: 2 }))
    expect(wrapper.text()).toContain('前台「项目管理」')
    await wrapper.get('.audience-summary p button').trigger('click')
    await flushPromises()
    expect(mocks.previewEvaluatorPeople).toHaveBeenCalledWith(1, expect.objectContaining({ project_id: 2, list_kind: 'task' }), '', 1, 50)
    expect(wrapper.get('.performance-audience-rule-editor__count-link').attributes('disabled')).toBeUndefined()
    expect(editor.props('modelValue')).toEqual(project.evaluator_rules.groups)
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps evaluator rules in draft saves', async () => {
    const project = { ...await mocks.get(), template_id: 11, status: 'DRAFT' }
    mocks.get.mockResolvedValue(project)
    mocks.update.mockResolvedValue(project)
    const wrapper = page()
    await flushPromises()
    wrapper.getComponent(PerformanceAudienceRuleEditor).vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, expect.objectContaining({ evaluator_rules: expect.anything() }))
    wrapper.unmount()
  })


  it.each([
    { snapshot: '在职', live: '离职', displayed: '离职' },
    { snapshot: '离职', live: '在职', displayed: '在职' },
    { snapshot: '在职', live: null, displayed: '在职' },
  ])('displays current status $displayed while filtering by snapshot $snapshot', async ({ snapshot, live, displayed }) => {
    const rules = { groups: [{ conditions: [{ field: 'employment_status', operator: 'include', values: [snapshot] }] }] }
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, evaluator_rules: rules })
    const result = await mocks.previewEvaluatorPeople()
    mocks.previewEvaluatorPeople.mockResolvedValue({ ...result, items: [{ ...result.items[0], employment_status: snapshot, live_employment_status: live }] })
    const wrapper = page()
    await flushPromises()
    await wrapper.get('.audience-summary p button').trigger('click')
    await flushPromises()
    const table = wrapper.get('.performance-management-table')
    const statusIndex = table.findAll('thead th').findIndex(cell => cell.text().trim() === '当前在职状态')
    expect(statusIndex).toBeGreaterThan(-1)
    expect(table.findAll('tbody tr')[0].findAll('td')[statusIndex].text()).toBe(displayed)
    expect(mocks.previewEvaluatorPeople).toHaveBeenLastCalledWith(1, expect.objectContaining({ evaluator_rules: rules }), '', 1, 50)
    expect(wrapper.get('.audience-summary').text()).toContain('共计 5人')
    wrapper.unmount()
  })

  it('shows task and report-only counts and opens the reused read-only people overlay', async () => {
    const original = await mocks.get()
    mocks.get.mockResolvedValue({ ...original, template_id: 11 })
    const wrapper = page()
    await flushPromises()
    expect(wrapper.get('.audience-summary').text()).toContain('符合条件的员工，共计 5人')
    expect(wrapper.find('.audience-summary h3 button').exists()).toBe(false)
    expect(wrapper.get('.audience-summary p').text()).toContain('4名人员生成评估任务，并纳入报表统计')
    expect(wrapper.get('.audience-summary p').text()).toContain('1名离职人员不生成评估任务，仅纳入报表统计')
    expect(wrapper.findAll('.audience-summary p button').map(item => item.text())).toEqual(['4', '1'])
    await wrapper.get('.audience-summary p button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('符合条件的员工')
    expect(wrapper.text()).toContain('标准职位')
    expect(wrapper.text()).toContain('软件工程师')
    expect(wrapper.find('.performance-selection-action-bar').exists()).toBe(false)
    expect(wrapper.find('.performance-reminder-panel__heading').exists()).toBe(false)
    expect(wrapper.get('.performance-task-header-description').text()).toBe('生成评估任务并纳入报表统计，共计 1 人')
    expect(wrapper.get('.performance-export-button').attributes('disabled')).toBeUndefined()
    expect(mocks.previewEvaluatorPeople).toHaveBeenCalledWith(1, expect.objectContaining({ project_id: 2, list_kind: 'task' }), '', 1, 50)
    wrapper.unmount()
  })
})

describe('project snapshot audience filters', () => {
  const rules = { groups: [{ conditions: [
    { field: 'employment_status' as const, operator: 'include' as const, values: ['在职'] },
    { field: 'departure_date' as const, operator: 'not_after' as const, values: ['2026-10-28'] },
    { field: 'job_family' as const, operator: 'include' as const, values: ['技术'] },
    { field: 'job_category' as const, operator: 'exclude' as const, values: ['运营'] },
    { field: 'position_level' as const, operator: 'include' as const, values: ['P6'] },
    { field: 'standard_position' as const, operator: 'include' as const, values: ['工程师'] },
  ] }] }

  it('exposes all fields and preserves snapshot rules through preview, save and reopen', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, evaluator_rules: rules })
    const wrapper = page()
    await flushPromises()
    const editor = wrapper.getComponent(PerformanceAudienceRuleEditor)
    expect(editor.props('allowedFields')).toEqual(expect.arrayContaining(rules.groups[0].conditions.map(condition => condition.field)))
    expect(editor.props('modelValue')).toEqual(rules.groups)
    expect(mocks.previewEvaluators).toHaveBeenCalledWith(1, expect.objectContaining({ evaluator_rules: rules }))
    await button(wrapper, '下一步').trigger('click')
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
    const reopened = page()
    await flushPromises()
    expect(reopened.getComponent(PerformanceAudienceRuleEditor).props('modelValue')).toEqual(rules.groups)
    reopened.unmount()
  })

  it('blocks invalid departure dates before preview and save', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, evaluator_rules: { groups: [{ conditions: [{ field: 'departure_date', operator: 'before', values: ['2026-02-30'] }] }] } })
    const wrapper = page()
    await flushPromises()
    expect(mocks.previewEvaluators).not.toHaveBeenCalled()
    await button(wrapper, '下一步').trigger('click')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请完善被评估人筛选条件')
    wrapper.unmount()
  })

  it('shows a missing-snapshot API error without discarding the saved rules', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, evaluator_rules: rules })
    mocks.listEvaluatorOptions.mockRejectedValueOnce({ response: { data: { detail: '周期人员快照尚未生成' } } })
    const wrapper = page()
    await flushPromises()
    const editor = wrapper.getComponent(PerformanceAudienceRuleEditor)
    editor.vm.$emit('open-options')
    await flushPromises()
    expect(wrapper.get('.page-notice').text()).toBe('周期人员快照尚未生成')
    expect(editor.props('modelValue')).toEqual(rules.groups)
    wrapper.unmount()
  })

  it('retries failed snapshot option loading without changing saved rules', async () => {
    const options = { organization_tree: [], people: [], employee_types: [], employment_statuses: [{ value: '在职', label: '在职' }], job_families: [{ value: '技术', label: '技术' }], departure_date_range: { min: '2026-01-01', max: '2026-10-28' } }
    mocks.get.mockResolvedValue({ ...await mocks.get(), template_id: 11, evaluator_rules: rules })
    mocks.listEvaluatorOptions.mockRejectedValueOnce(new Error('options failed')).mockResolvedValueOnce(options)
    const wrapper = page()
    await flushPromises()
    const editor = wrapper.getComponent(PerformanceAudienceRuleEditor)
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    editor.vm.$emit('open-options')
    await flushPromises()
    expect(wrapper.text()).toContain('被评估人名单加载失败')
    expect(editor.props('modelValue')).toEqual(rules.groups)
    editor.vm.$emit('open-options')
    await flushPromises()
    expect(editor.props('snapshotOptions')).toEqual(options)
    expect(editor.props('modelValue')).toEqual(rules.groups)
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
})

describe('CR-013 project partial saves', () => {
  async function started() {
    const project = { ...await mocks.get(), template_id: 11, status: 'STARTED', calibration_base_digest: 'base-1', flow_settings: {
      node_settings: {
        calibration: { calibration: { force_distribution_enabled: false, phases: [{ rules: [{ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false }] }] } },
        result: { result_view: { automatic_enabled: true, manual_enabled: false, automatic_rule: 'PREVIOUS_AND_START' } },
      },
      node_times: {
        calibration: { start_at: '2027-01-01T01:00:00Z', end_at: '2027-01-02T01:00:00Z' },
        result: { start_at: '2027-01-03T01:00:00Z', end_at: '', appeal_deadline: '2027-01-04T01:00:00Z' },
      },
    } }
    mocks.get.mockResolvedValue(project)
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'calibration', node_type: 'calibration', name: '校准', order: 1 }, { node_id: 'result', node_type: 'result_view', name: '结果', order: 2 }] })
    return project
  }
  it('blocks draft completion with an elapsed deadline and saves after correcting it', async () => {
    const project = { ...await started(), status: 'DRAFT' }
    project.flow_settings.node_times.result.appeal_deadline = '2000-01-04T01:00:00Z'
    project.flow_settings.node_times.result.start_at = '2000-01-03T01:00:00Z'
    mocks.get.mockResolvedValue(project)
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.get('#result-appeal-deadline').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#result-deadline-error').text()).toBe('发起复议截止时间不能早于当前时间')
    expect(wrapper.find('.time-card > .error').exists()).toBe(false)
    expect(wrapper.findAll('.time-card [role="alert"]')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('结果的发起复议截止时间不能早于当前时间')
    await wrapper.get('#result-appeal-deadline').setValue('2099-01-04 09:00')
    await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0][1].flow_settings.node_times.result.appeal_deadline).toBe('2099-01-04T01:00:00.000Z')
    wrapper.unmount()
  })

  it('shows missing times only beneath their fields after completion is attempted', async () => {
    const project = await started()
    project.flow_settings.node_times.result.start_at = ''
    project.flow_settings.node_times.result.appeal_deadline = ''
    mocks.get.mockResolvedValue(project)
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.find('#result-start-error').exists()).toBe(false)
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.get('#result-start-error').text()).toBe('开始时间不能为空')
    expect(wrapper.get('#result-deadline-error').text()).toBe('发起复议截止时间不能为空')
    expect(wrapper.get('#result-start').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#result-appeal-deadline').attributes('aria-invalid')).toBe('true')
    expect(wrapper.find('.time-card > .error').exists()).toBe(false)
    await wrapper.get('#result-start').setValue('2099-01-03 09:00')
    await wrapper.get('#result-appeal-deadline').setValue('2099-01-04 09:00')
    await flushPromises()
    expect(wrapper.findAll('.time-card [role="alert"]')).toHaveLength(0)
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it.each(['STARTED', 'ARCHIVED'])('allows historical deadlines on %s projects without a validation alert', async status => {
    const project = { ...await started(), status }
    project.flow_settings.node_times.result.appeal_deadline = '2000-01-04T01:00:00Z'
    project.flow_settings.node_times.result.start_at = '2000-01-03T01:00:30Z'
    mocks.get.mockResolvedValue(project)
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    expect(wrapper.find('.time-card > .error').exists()).toBe(false)
    expect(mocks.success).toHaveBeenLastCalledWith(expect.objectContaining({ message: '保存成功', customClass: 'performance-submit-toast performance-submit-toast--compact' }))
    await wrapper.get('#result-appeal-deadline').setValue('2001-01-04 09:00')
    await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0][1].flow_settings.node_times.result.appeal_deadline).toBe('2001-01-04T01:00:00.000Z')
    expect(mocks.update.mock.calls[0][1].flow_settings.node_times.result.start_at).toBe('2000-01-03T01:00:30Z')
    wrapper.unmount()
  })

  it('blocks a newly added started-project calibration phase with an elapsed deadline', async () => {
    const project = await started()
    project.flow_settings.node_times.calibration = { start_at: '2000-01-01T01:00:00Z', end_at: '2000-01-02T01:00:00Z' }
    mocks.get.mockResolvedValue(project)
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    const flow = wrapper.getComponent(PerformanceProjectFlowSettings)
    const nodeSettings = JSON.parse(JSON.stringify(flow.props('modelValue')!.node_settings))
    nodeSettings.calibration.calibration.phases.push({ phase_id: 'new-phase', rules: [{ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false }] })
    const nodeTimes = JSON.parse(JSON.stringify(flow.props('modelValue')!.node_times))
    nodeTimes.calibration.phase_times['new-phase'] = { start_at: '2000-01-03T01:00:00Z', end_at: '2000-01-04T01:00:00Z' }
    flow.vm.$emit('update:modelValue', { ...flow.props('modelValue'), node_settings: nodeSettings, node_times: nodeTimes })
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.get('#calibration-new-phase-error').text()).toBe('截止时间不能早于当前时间')
    await wrapper.get('#calibration-new-phase-end').setValue('2099-01-02 09:00')
    await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0][1].calibration_operations).toEqual(expect.arrayContaining([{ operation: 'add_phase', node_id: 'calibration', phase_id: 'new-phase' }]))
    wrapper.unmount()
  })

  it('confirms an edited past result start before saving and keeps the draft on cancel or failure', async () => {
    const project = await started()
    project.flow_settings.node_times.result.start_at = '2099-01-03T01:00:00Z'
    project.flow_settings.node_times.result.appeal_deadline = '2099-01-04T01:00:00Z'
    mocks.update.mockRejectedValueOnce({ response: { data: { detail: '起止时间保存失败' } } }).mockImplementation(async (_id, patch) => ({ ...project, ...patch }))
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    mocks.success.mockClear()
    const dialog = () => wrapper.find('.performance-confirm-dialog--result-opening')

    await wrapper.get('#result-start').setValue('2000-01-03 09:00'); await flushPromises()
    await button(wrapper, '保存').trigger('click')
    expect(dialog().text()).toContain('确定修改查看绩效结果的开始时间吗？')
    expect(dialog().text()).toContain('符合开通条件的成员')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(mocks.success).not.toHaveBeenCalled()
    await button(wrapper, '取消').trigger('click')
    expect(dialog().exists()).toBe(false)
    expect(wrapper.get('#result-start').element).toHaveProperty('value', '2000-01-03 09:00')

    await button(wrapper, '上一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(mocks.success).not.toHaveBeenCalled()
    await button(wrapper, '保存').trigger('click')
    await button(wrapper, '确定').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('起止时间保存失败')
    expect(wrapper.get('#result-start').element).toHaveProperty('value', '2000-01-03 09:00')
    expect(mocks.push).not.toHaveBeenCalled()
    expect(mocks.success).not.toHaveBeenCalled()

    await button(wrapper, '保存').trigger('click')
    await button(wrapper, '确定').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledTimes(2)
    expect(mocks.update.mock.calls[1]).toEqual(mocks.update.mock.calls[0])
    expect(mocks.update.mock.calls[1][1].flow_settings.node_times.result.start_at).toBe('2000-01-03T01:00:00.000Z')
    expect(mocks.success).toHaveBeenCalledOnce()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    wrapper.unmount()
  })

  it('does not PATCH historical started projects across every unchanged step', async () => {
    await started()
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(mocks.success).toHaveBeenLastCalledWith(expect.objectContaining({ message: '保存成功', customClass: 'performance-submit-toast performance-submit-toast--compact' }))
    wrapper.unmount()
  })
  it('uses canonical rule IDs, retries the same failed next-step save, and reopens the saved rule', async () => {
    const project = await started()
    const canonical = JSON.parse(JSON.stringify(project))
    canonical.flow_settings.node_settings.calibration.calibration.phases = [{ phase_id: 'phase-1', rules: [
      { ...project.flow_settings.node_settings.calibration.calibration.phases[0].rules[0], rule_id: 'rule-canonical-first' },
      { ...project.flow_settings.node_settings.calibration.calibration.phases[0].rules[0], rule_id: 'rule-canonical-second' },
    ] }]
    mocks.get.mockResolvedValue(canonical)
    mocks.update.mockRejectedValueOnce({ response: { data: { detail: '校准配置保存失败' } } }).mockImplementation(async (_id, patch) => {
      const saved = { ...canonical, ...patch, calibration_base_digest: 'base-2' }
      mocks.get.mockResolvedValue(saved)
      return saved
    })
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    const flow = wrapper.getComponent(PerformanceProjectFlowSettings)
    expect(flow.props('savedFlowSettings')?.node_settings.calibration.calibration?.phases[0].rules[0].rule_id).toBe('rule-canonical-first')
    expect(flow.props('baselineFlowSettings')?.node_settings.calibration.calibration?.phases[0].rules[0].rule_id).toBe('rule-canonical-first')
    expect(mocks.update).not.toHaveBeenCalled()
    const changed = JSON.parse(JSON.stringify(flow.props('modelValue')))
    changed.node_settings.calibration.calibration.phases[0].rules.splice(0, 1)
    flow.vm.$emit('update:modelValue', changed)
    await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('校准配置保存失败')
    expect(flow.props('modelValue')?.node_settings.calibration.calibration?.phases[0].rules[0].rule_id).toBe('rule-canonical-second')
    expect(flow.props('baselineFlowSettings')?.node_settings.calibration.calibration?.phases[0].rules).toHaveLength(2)
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledTimes(2)
    expect(mocks.update).toHaveBeenCalledWith(2, expect.objectContaining({
      calibration_base_digest: 'base-1',
      calibration_operations: [{ operation: 'delete_rule', node_id: 'calibration', phase_id: 'phase-1', rule_id: 'rule-canonical-first' }],
    }))
    expect(mocks.update.mock.calls[1][1]).toEqual(mocks.update.mock.calls[0][1])
    expect(wrapper.findComponent(PerformanceProjectTimeSettings).exists()).toBe(true)
    wrapper.unmount()
    const reopened = page(); await flushPromises()
    await button(reopened, '下一步').trigger('click'); await flushPromises()
    const saved = reopened.getComponent(PerformanceProjectFlowSettings).props('savedFlowSettings')
    expect(saved?.node_settings.calibration.calibration?.phases[0].rules.map(rule => rule.rule_id)).toEqual(['rule-canonical-second'])
    reopened.unmount()
  })
  it('omits stale audience rules from flow payloads after people are added elsewhere', async () => {
    await started()
    const wrapper = page(); await flushPromises()
    wrapper.getComponent(PerformanceAudienceRuleEditor).vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    const flow = wrapper.getComponent(PerformanceProjectFlowSettings)
    expect(flow.props('projectPayload')).not.toHaveProperty('evaluator_rules')
    const changed = JSON.parse(JSON.stringify(flow.props('modelValue')))
    changed.node_settings.result.result_view.manual_enabled = true
    flow.vm.$emit('update:modelValue', changed)
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('evaluator_rules')
    expect(mocks.update.mock.calls[0][1]).toHaveProperty('flow_settings')
    wrapper.unmount()
  })
  it.each(['DRAFT', 'STARTED', 'ARCHIVED'])('passes the saved project status %s to the time controls', async status => {
    const project = { ...await started(), status }
    mocks.get.mockResolvedValue(project)
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.getComponent(PerformanceProjectTimeSettings).props('projectStatus')).toBe(status)
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('updates the parent baseline after immediate drawer saves', async () => {
    const project = await started()
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    const flow = wrapper.getComponent(PerformanceProjectFlowSettings)
    flow.vm.$emit('saved', { ...project, calibration_base_digest: 'base-2' }, project.flow_settings)
    await flushPromises()
    expect(flow.props('calibrationBaseDigest')).toBe('base-2')
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.findComponent(PerformanceProjectTimeSettings).exists()).toBe(true)
    wrapper.unmount()
  })
  it('commits an existing rule deletion and a new phase together only after the new phase dates are complete', async () => {
    const project = await started()
    const phase = project.flow_settings.node_settings.calibration.calibration.phases[0]
    Object.assign(phase, { phase_id: 'phase-1', rules: [{ ...phase.rules[0], rule_id: 'rule-1' }, { ...phase.rules[0], rule_id: 'rule-2' }] })
    mocks.update.mockImplementation(async (_id, patch) => ({ ...project, ...patch, calibration_base_digest: 'base-2' }))
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    const flow = wrapper.getComponent(PerformanceProjectFlowSettings)
    await wrapper.get('.add-phase').trigger('click')
    await wrapper.findAll('.add-rule').at(-1)!.trigger('click')
    wrapper.getComponent(PerformanceCalibrationRuleDrawer).vm.$emit('confirm', phase.rules[0])
    await flushPromises()
    const newPhase = flow.props('modelValue')!.node_settings.calibration.calibration!.phases[1]
    await wrapper.get('.rule-actions button[aria-label="删除"]').trigger('click')
    await wrapper.get('.performance-confirm-dialog__check-field input').setValue(true)
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(flow.props('modelValue')?.node_settings.calibration.calibration?.phases).toEqual([{ phase_id: 'phase-1', rules: [phase.rules[1]] }, newPhase])
    expect(flow.props('baselineFlowSettings')?.node_settings.calibration.calibration?.phases).toEqual([phase])
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    const fields = wrapper.getComponent(PerformanceProjectTimeSettings).findAllComponents(PerformanceDateTimeField)
    fields[2].vm.$emit('update:modelValue', '2027-01-05T09:00')
    fields[3].vm.$emit('update:modelValue', '2027-01-06T18:00')
    await flushPromises(); await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0][1]).toMatchObject({
      calibration_base_digest: 'base-1',
      calibration_operations: [
        { operation: 'delete_rule', node_id: 'calibration', phase_id: 'phase-1', rule_id: 'rule-1' },
        { operation: 'add_phase', node_id: 'calibration', phase_id: newPhase.phase_id },
      ],
      notify_calibrators: true,
    })
    wrapper.unmount()
  })

  it('never saves a newly empty phase and reopens the original rule after leaving', async () => {
    const project = await started()
    const phase = project.flow_settings.node_settings.calibration.calibration.phases[0]
    Object.assign(phase, { phase_id: 'phase-1', rules: [{ ...phase.rules[0], rule_id: 'rule-1' }] })
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await wrapper.get('.rule-actions button[aria-label="删除"]').trigger('click')
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('请配置校准范围')
    expect(button(wrapper, '单独延期')).toBeUndefined()
    await button(wrapper, '上一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.findAll('.rule-row')).toHaveLength(0)
    await button(wrapper, '返回').trigger('click'); await flushPromises()
    await button(wrapper, '离开').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    wrapper.unmount()
    const reopened = page(false, true); await flushPromises()
    await button(reopened, '下一步').trigger('click'); await flushPromises()
    expect(reopened.findAll('.rule-row')).toHaveLength(1)
    reopened.unmount()
  })

  it('saves only the extended window for a saved empty phase, then commits deletion on next', async () => {
    const project = await started()
    const calibration = project.flow_settings.node_settings.calibration.calibration
    const first = { ...calibration.phases[0].rules[0], rule_id: 'r1' }
    calibration.phases = [{ phase_id: 'p1', rules: [first, { ...first, rule_id: 'r2' }] }, { phase_id: 'p2', rules: [] }]
    const p1 = { start_at: '2000-01-01T01:00:00Z', end_at: '2000-01-02T01:00:00Z' }
    const p2 = { start_at: '2000-01-03T01:00:00Z', end_at: '2000-01-04T01:00:00Z' }
    project.flow_settings.node_times.calibration = { start_at: p1.start_at, end_at: p2.end_at, phase_times: { p1, p2 } }
    const policy = (extended: boolean) => ({ server_now: '2026-12-04T09:00:00Z', can_edit_result_opening: true, calibration_nodes: { calibration: {
      can_edit_distribution: false, can_edit_rule_content: false, can_edit_phase_content: false, phases: {
        p1: { can_delete: false, delete_disabled_reason: '校准阶段已截止，请先单独延期保存' },
        p2: { can_delete: extended, delete_disabled_reason: extended ? null : '校准阶段已截止，请先单独延期保存' },
      },
    } } })
    project.editing_policy = policy(false)
    mocks.update.mockRejectedValueOnce({ response: { data: { detail: '延期未保存' } } }).mockImplementation(async (_id, patch) => ({ ...project, ...patch, editing_policy: policy(true), calibration_base_digest: 'base-2' }))
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await wrapper.get('.rule-actions button[aria-label="删除"]').trigger('click')
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    const deletePhase = () => wrapper.get('[aria-label="删除第 2 阶段"]')
    expect(deletePhase().attributes('disabled')).toBeDefined()
    await button(wrapper, '单独延期').trigger('click')
    expect(wrapper.get('#phase-extension-start').attributes('disabled')).toBeDefined()
    await button(wrapper, '保存延期').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('延期后的截止时间必须晚于当前时间')
    expect(mocks.update).not.toHaveBeenCalled()
    await wrapper.get('#phase-extension-end').setValue('2099-01-10 09:00')
    await button(wrapper, '保存延期').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('延期未保存')
    expect(deletePhase().attributes('disabled')).toBeDefined()
    expect((wrapper.get('#phase-extension-end').element as HTMLInputElement).value).toBe('2099-01-10 09:00')
    await button(wrapper, '保存延期').trigger('click'); await flushPromises()
    const patch = mocks.update.mock.calls[1][1]
    expect(patch).toEqual(mocks.update.mock.calls[0][1])
    expect(Object.keys(patch).sort()).toEqual(['calibration_base_digest', 'flow_settings'])
    expect(patch.calibration_base_digest).toBe('base-1')
    expect(patch.flow_settings.node_settings).toEqual(project.flow_settings.node_settings)
    expect(patch.flow_settings.node_times.calibration.phase_times).toEqual({ p1, p2: { ...p2, end_at: '2099-01-10T01:00:00.000Z' } })
    expect(deletePhase().attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('.rule-row')).toHaveLength(1)
    await deletePhase().trigger('click')
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledTimes(2)
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update.mock.calls[2][1]).toMatchObject({
      calibration_base_digest: 'base-2',
      calibration_operations: [
        { operation: 'delete_phase', node_id: 'calibration', phase_id: 'p2' },
        { operation: 'delete_rule', node_id: 'calibration', phase_id: 'p1', rule_id: 'r1' },
      ],
    })
    expect(wrapper.findComponent(PerformanceProjectTimeSettings).exists()).toBe(true)
    wrapper.unmount()
  })

  it('adds in flow, edits dates only in the time step and saves the complete phase once', async () => {
    const project = await started()
    mocks.update.mockImplementation(async (_id, patch) => ({ ...project, ...patch, calibration_base_digest: 'base-2' }))
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await wrapper.get('.add-phase').trigger('click'); await flushPromises()
    await wrapper.findAll('.add-rule').at(-1)!.trigger('click')
    wrapper.getComponent(PerformanceCalibrationRuleDrawer).vm.$emit('confirm', { subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false, subject_groups: [{ conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] }] })
    await flushPromises()
    expect(wrapper.getComponent(PerformanceProjectFlowSettings).findComponent(PerformanceDateTimeField).exists()).toBe(false)
    expect(mocks.update).not.toHaveBeenCalled()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.findComponent(PerformanceProjectTimeSettings).exists()).toBe(true)
    expect(mocks.update).not.toHaveBeenCalled()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('第 2 阶段')
    expect(mocks.update).not.toHaveBeenCalled()
    const fields = wrapper.getComponent(PerformanceProjectTimeSettings).findAllComponents(PerformanceDateTimeField)
    fields[2].vm.$emit('update:modelValue', '2027-01-05T09:00')
    fields[3].vm.$emit('update:modelValue', '2027-01-04T18:00')
    await flushPromises(); await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('截止时间必须晚于开始时间')
    expect(mocks.update).not.toHaveBeenCalled()
    fields[3].vm.$emit('update:modelValue', '2027-01-06T18:00')
    await flushPromises()
    await button(wrapper, '上一步').trigger('click'); await flushPromises()
    await button(wrapper, '上一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.getComponent(PerformanceProjectTimeSettings).findAllComponents(PerformanceDateTimeField)[2].props('modelValue')).toBe('2027-01-05T09:00')
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    const patch = mocks.update.mock.calls[0][1]
    expect(patch.calibration_base_digest).toBe('base-1')
    expect(patch.calibration_operations).toEqual([{ operation: 'add_phase', node_id: 'calibration', phase_id: expect.any(String) }])
    expect(patch.flow_settings.node_times.calibration.phase_times[patch.calibration_operations[0].phase_id]).toEqual({ start_at: '2027-01-05T01:00:00.000Z', end_at: '2027-01-06T10:00:00.000Z' })
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it('retains the new phase and dates after a failed completion and retries the same operation', async () => {
    const project = await started()
    mocks.update.mockRejectedValueOnce(new Error('failed')).mockImplementation(async (_id, patch) => ({ ...project, ...patch }))
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await wrapper.get('.add-phase').trigger('click'); await flushPromises()
    await wrapper.findAll('.add-rule').at(-1)!.trigger('click')
    wrapper.getComponent(PerformanceCalibrationRuleDrawer).vm.$emit('confirm', { subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false, subject_groups: [{ conditions: [{ field: 'employee', operator: 'INCLUDE', values: ['E001'] }] }] })
    await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    const time = wrapper.getComponent(PerformanceProjectTimeSettings)
    const fields = time.findAllComponents(PerformanceDateTimeField)
    fields[2].vm.$emit('update:modelValue', '2027-01-05T09:00')
    fields[3].vm.$emit('update:modelValue', '2027-01-06T18:00')
    await flushPromises(); await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(wrapper.findComponent(PerformanceProjectTimeSettings).exists()).toBe(true)
    expect(wrapper.text()).toContain('当前步骤保存失败')
    const firstPatch = JSON.parse(JSON.stringify(mocks.update.mock.calls[0][1]))
    expect(time.findAllComponents(PerformanceDateTimeField)[2].props('modelValue')).toBe('2027-01-05T09:00')
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.update).toHaveBeenCalledTimes(2)
    expect(mocks.update.mock.calls[1][1]).toEqual(firstPatch)
    wrapper.unmount()
  })

  it('blocks next step only while a flow editor is unconfirmed', async () => {
    await started()
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    wrapper.getComponent(PerformanceProjectFlowSettings).vm.$emit('pending-change', true)
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请先确认或取消当前流程配置')
    wrapper.unmount()
  })
})

describe('project save and leave feedback', () => {
  async function configured() {
    const project = { ...await mocks.get(), template_id: 11, status: 'STARTED', flow_settings: {
      node_settings: { result: { result_view: { automatic_enabled: true, manual_enabled: false, automatic_rule: 'PREVIOUS_AND_START' } } },
      node_times: { result: { start_at: '2099-01-01T01:00:00Z', end_at: '', appeal_deadline: '2099-01-02T01:00:00Z' } },
    } }
    mocks.get.mockResolvedValue(project)
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'result', node_type: 'result_view', name: '结果查看', order: 1 }] })
    mocks.update.mockImplementation(async (_id, patch) => ({ ...project, ...patch }))
    return project
  }
  it('shows the global success toast on next and returns to cycles only after completion', async () => {
    await configured()
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.success).toHaveBeenCalledWith(expect.objectContaining({ message: '保存成功', customClass: 'performance-submit-toast' }))
    expect(mocks.push).not.toHaveBeenCalled()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    await finalStepButton(wrapper).trigger('click'); await flushPromises()
    expect(mocks.push).toHaveBeenCalledOnce()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('does not navigate or show success if saving fails and preserves the draft', async () => {
    await configured()
    mocks.update.mockRejectedValue({ response: { data: { detail: '保存失败，请重试' } } })
    const wrapper = page(); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    mocks.success.mockClear()
    const vm = wrapper.vm as any
    vm.form.flow_settings.node_settings.result.result_view.manual_enabled = true
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(mocks.success).not.toHaveBeenCalled()
    expect(mocks.push).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('保存失败，请重试')
    expect(vm.form.flow_settings.node_settings.result.result_view.manual_enabled).toBe(true)
    wrapper.unmount()
  })
  it('leaves unchanged pages directly and protects changed drafts with the shared dialog', async () => {
    await configured()
    const wrapper = page(); await flushPromises()
    await button(wrapper, '返回').trigger('click'); await flushPromises()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    mocks.push.mockClear()
    const vm = wrapper.vm as any
    vm.form.flow_settings.node_settings.result.result_view.manual_enabled = true
    await button(wrapper, '返回').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('修改尚未保存，确定离开此页面吗？')
    await button(wrapper, '继续编辑').trigger('click'); await flushPromises()
    expect(mocks.push).not.toHaveBeenCalled()
    expect(vm.form.flow_settings.node_settings.result.result_view.manual_enabled).toBe(true)
    await button(wrapper, '返回').trigger('click'); await flushPromises()
    await button(wrapper, '离开').trigger('click'); await flushPromises()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'PerformanceCycles' })
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('guards router navigation without automatically saving', async () => {
    await configured()
    const wrapper = page(); await flushPromises()
    ;(wrapper.vm as any).form.flow_settings.node_settings.result.result_view.manual_enabled = true
    const guard = mocks.leaveGuard.mock.calls.at(-1)![0]
    expect(guard({ path: '/performance/workbench' })).toBe(false)
    await flushPromises()
    await button(wrapper, '离开').trigger('click'); await flushPromises()
    expect(mocks.push).toHaveBeenCalledWith({ path: '/performance/workbench' })
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('blocks next when a calibration phase is empty and clears the node error after a rule is added', async () => {
    const project = await configured()
    project.flow_settings.node_settings = { ...project.flow_settings.node_settings, calibration: { calibration: { force_distribution_enabled: false, phases: [{ phase_id: 'p1', rules: [] }] } } } as any
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'calibration', node_type: 'calibration', name: '校准', order: 1 }, { node_id: 'result', node_type: 'result_view', name: '结果查看', order: 2 }] })
    const wrapper = page(false, true); await flushPromises()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    mocks.update.mockClear()
    await button(wrapper, '下一步').trigger('click'); await flushPromises()
    expect(wrapper.get('.add-phase').element.nextElementSibling?.textContent).toBe('请配置校准范围')
    expect(button(wrapper, '完成')).toBeUndefined()
    expect(mocks.update).not.toHaveBeenCalled()
    ;(wrapper.vm as any).form.flow_settings.node_settings.calibration.calibration.phases[0].rules.push({ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false })
    await flushPromises()
    expect(wrapper.find('.calibration-range-error').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('project 360° default invite scope', () => {
  it('loads the cycle employee types only when the scope is enabled and persists selected values', async () => {
    const project = { ...await mocks.get(), template_id: 11, evaluator_rules: { groups: [{ conditions: [{ field: 'employee_type', operator: 'include', values: ['employee'] }] }] } }
    mocks.get.mockResolvedValue(project)
    mocks.getTemplateWorkflow.mockResolvedValue({ nodes: [{ node_id: 'review360', node_type: 'evaluation', name: '360°评估', order: 1, executor_role_code: 'assessment.reviewer_360' }] })
    mocks.listEvaluatorOptions.mockResolvedValue({ organization_tree: [], people: [], employee_types: [{ value: 'employee', label: '正式员工' }, { value: 'intern', label: '实习生' }] })
    mocks.update.mockImplementation(async (_id, patch) => ({ ...project, ...patch }))
    const wrapper = page(false, true)
    await flushPromises()
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
    await button(wrapper, '设置').trigger('click')
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="按人员类型限定默认邀请范围"]').trigger('click')
    await flushPromises()
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1, 2)
    const types = wrapper.get('[role="group"][aria-label="人员类型"]')
    expect(types.find('[role="combobox"]').exists()).toBe(false)
    await types.get('input[aria-label="实习生"]').setValue(true)
    await wrapper.get('.performance-drawer-footer__confirm').trigger('click')
    await flushPromises()
    expect(mocks.update.mock.calls.at(-1)?.[1].flow_settings.node_settings.review360.invite).toMatchObject({ limit_employee_types_enabled: true, limit_employee_types: ['intern'] })
    await button(wrapper, '设置').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="实习生"]').element.checked).toBe(true)
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})

describe('project administrator person picker', () => {
  it('loads same-name cycle people separately and submits the selected employee numbers', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), administrators: [] })
    mocks.listEvaluatorOptions.mockResolvedValueOnce({ organization_tree: [], employee_types: [], people: [
      { value: 'E001', label: '张三（E001）' }, { value: 'E003', label: '张三（E003）' }, { value: 'E002', label: '李四（E002）' },
    ] })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    await flushPromises()
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    const input = wrapper.get('input[aria-label="项目管理员"]')
    await input.trigger('click')
    await flushPromises()
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1, 2)
    expect(wrapper.findAll('[role="option"]')).toEqual([])
    await input.setValue('张三')
    expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual(['张三E001', '张三E003'])
    await wrapper.get('[role="option"][data-option-value="E003"]').trigger('click')
    await input.setValue('E001')
    await wrapper.get('[role="option"][data-option-value="E001"]').trigger('click')
    expect(wrapper.find('[aria-label="移除张三（E003）"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="移除张三（E001）"]').exists()).toBe(true)
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { administrator_employee_nos: ['E003', 'E001'] })
    wrapper.unmount()
  })

  it('shows old name-only responses as unauthorized even if a matching person is available', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), administrators: ['张三'] })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    await wrapper.get('input[aria-label="项目管理员"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[aria-label="待确认旧姓名"]').text()).toContain('尚未授权')
    expect(wrapper.get('[aria-label="待确认旧姓名"]').text()).toContain('张三')
    expect(wrapper.get('.performance-select-shell__content').text()).not.toContain('张三')
    await wrapper.get('#project-name').setValue('仅更名')
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { name: '仅更名' })
    wrapper.unmount()
  })

  it('removes an unresolved name only by explicit action, without changing stable assignments', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), administrators: ['张三'], administrator_employee_nos: ['E001'], unresolved_administrators: ['张三', '王五'] })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    expect(wrapper.get('.performance-select-shell__content .performance-select-shell__tag-content').text()).toBe('张三')
    await wrapper.get('[aria-label="待确认旧姓名"] [aria-label="移除张三"]').trigger('click')
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { unresolved_administrators: ['王五'] })
    wrapper.unmount()
  })
})

describe('project data manager display and editor', () => {
  it('allows a project administrator to rename a draft without submitting access fields', async () => {
    mocks.get.mockResolvedValue({ ...await mocks.get(), can_manage_access: false, administrator_employee_nos: ['E1'] })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    const dialog = wrapper.getComponent(PerformanceProjectDialog)
    expect(dialog.getComponent({ name: 'PerformancePersonSelect' }).props('disabled')).toBe(true)
    expect(dialog.get('input[type="checkbox"][aria-label="项目管理员"]').attributes('disabled')).toBeDefined()
    expect(dialog.get('input[aria-label="HRBP"]').attributes('disabled')).toBeDefined()
    expect(dialog.getComponent(UiSwitch).props('disabled')).toBe(true)
    await dialog.get('#project-name').setValue('仅更名')
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { name: '仅更名' })
    expect(dialog.emitted('submit')?.[0]?.[0]).toEqual({ name: '仅更名', description: null })
    wrapper.unmount()
  })

  it.each(['STARTED', 'ARCHIVED'])('locks only audience scope in the %s basic dialog and omits stale scope on save', async status => {
    const project = { ...await mocks.get(), status, scope_limited: true, scope_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E1'] }] }] } }
    mocks.get.mockResolvedValue(project)
    mocks.update.mockImplementation(async (_id, patch) => { mocks.get.mockResolvedValue({ ...project, ...patch }); return { ...project, ...patch } })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    const dialog = wrapper.getComponent(PerformanceProjectDialog)
    const scopeSwitch = dialog.getComponent(UiSwitch)
    const scopeEditor = dialog.getComponent(PerformanceAudienceRuleEditor)
    expect(scopeSwitch.props('disabled')).toBe(true)
    expect(scopeEditor.props('disabled')).toBe(true)
    scopeSwitch.vm.$emit('update:modelValue', false)
    scopeEditor.vm.$emit('update:modelValue', [{ conditions: [{ field: 'employee', operator: 'include', values: ['E2'] }] }])
    await flushPromises()
    expect(scopeSwitch.props('modelValue')).toBe(true)
    expect(scopeEditor.props('modelValue')).toEqual(project.scope_rules.groups)
    expect(dialog.get('#project-name').attributes('disabled')).toBeUndefined()
    expect(dialog.get('input[aria-label="HRBP"]').attributes('disabled')).toBeUndefined()
    await dialog.get('#project-name').setValue('修改名称')
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { name: '修改名称' })
    expect(dialog.emitted('submit')?.[0]?.[0]).not.toHaveProperty('scope_rules')
    expect(dialog.emitted('submit')?.[0]?.[0]).not.toHaveProperty('scope_limited')
    wrapper.unmount()
  })

  it.each([
    { selected: ['HRBP'], labels: ['HRBP'] },
    { selected: ['PROJECT_ADMIN'], labels: ['项目管理员'] },
    { selected: ['HRBP', 'PROJECT_ADMIN'], labels: ['HRBP', '项目管理员'] },
    { selected: [], labels: [] },
  ])('shows only saved role labels for $selected', async ({ selected, labels }) => {
    const project = await mocks.get()
    mocks.get.mockResolvedValue({ ...project, administrators: ['张三', '李四'], data_managers: selected })
    const wrapper = page()
    await flushPromises()
    const tags = wrapper.get('.administrator-tags')
    expect(tags.findAll('.performance-select-shell__tag').map(tag => tag.text())).toEqual(labels)
    expect(tags.text()).not.toContain('张三')
    expect(tags.find('input').exists()).toBe(false)
    expect(tags.find('button').exists()).toBe(false)
    wrapper.unmount()
  })

  it('reopens checked roles, saves changes, and refreshes labels from the project response', async () => {
    const project = { ...await mocks.get(), administrators: ['张三'], data_managers: ['PROJECT_ADMIN'], scope_limited: true, scope_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E1'] }] }] } }
    mocks.get.mockResolvedValue(project)
    mocks.update.mockImplementationOnce(async (_id, payload) => {
      mocks.get.mockResolvedValue({ ...project, ...payload })
    })
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    expect((wrapper.get('input[type="checkbox"][aria-label="项目管理员"]').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.get('input[aria-label="HRBP"]').element as HTMLInputElement).checked).toBe(false)
    await wrapper.get('input[aria-label="HRBP"]').setValue(true)
    await wrapper.get('input[type="checkbox"][aria-label="项目管理员"]').setValue(false)
    expect(wrapper.get('.administrator-tags').text()).toBe('项目管理员')
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(2, { data_managers: ['HRBP'] })
    expect(wrapper.get('.administrator-tags').text()).toBe('HRBP')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    expect((wrapper.get('input[type="checkbox"][aria-label="项目管理员"]').element as HTMLInputElement).checked).toBe(false)
    expect((wrapper.get('input[aria-label="HRBP"]').element as HTMLInputElement).checked).toBe(true)
    wrapper.unmount()
  })

  it('keeps saved tags and checkbox values when edits are cancelled', async () => {
    const project = { ...await mocks.get(), data_managers: ['HRBP', 'PROJECT_ADMIN'] }
    mocks.get.mockResolvedValue(project)
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    await wrapper.get('input[aria-label="HRBP"]').setValue(false)
    await button(wrapper, '取消').trigger('click')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.get('.administrator-tags').text()).toBe('HRBP项目管理员')
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    expect((wrapper.get('input[aria-label="HRBP"]').element as HTMLInputElement).checked).toBe(true)
    wrapper.unmount()
  })

  it('retains saved tags if updating the checked roles fails', async () => {
    mocks.update.mockRejectedValueOnce(new Error('save failed'))
    const wrapper = page(true)
    await flushPromises()
    await wrapper.get('[aria-label="编辑基本信息"]').trigger('click')
    await wrapper.get('input[type="checkbox"][aria-label="项目管理员"]').setValue(true)
    await button(wrapper, '确定').trigger('click')
    await flushPromises()
    expect(wrapper.get('.administrator-tags').text()).toBe('HRBP')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(wrapper.get('.page-notice').text()).toBe('基本信息保存失败')
    wrapper.unmount()
  })
})
