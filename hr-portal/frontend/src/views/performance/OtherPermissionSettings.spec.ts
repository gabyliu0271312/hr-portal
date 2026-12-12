import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import OtherPermissionSettings from './OtherPermissionSettings.vue'

const api = vi.hoisted(() => ({
  get: vi.fn(),
  update: vi.fn(),
  people: vi.fn(),
}))

vi.mock('@/api/performance', () => ({ performanceOtherPermissionSettingsApi: api }))
vi.mock('@/api/identitySwitch', () => ({ identitySwitchApi: { people: api.people } }))

const stubs = {
  UiSwitch: {
    props: ['modelValue', 'disabled'],
    emits: ['update:modelValue'],
    template: '<button role="switch" :aria-checked="modelValue" :disabled="disabled" @click="$emit(\'update:modelValue\', !modelValue)">switch</button>',
  },
  PerformancePermissionButton: {
    emits: ['click'],
    template: '<button class="permission-button" @click="$emit(\'click\')"><slot /></button>',
  },
  PerformancePersonSelect: {
    props: ['modelValue', 'options'],
    emits: ['update:modelValue'],
    template: '<select class="person-select" multiple @change="$emit(\'update:modelValue\', options.map(option => option.value))"><option v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</option></select>',
  },
  PerformanceSearchSelect: {
    props: ['modelValue', 'options'],
    emits: ['update:modelValue'],
    template: '<select class="reminder-select" multiple @change="$emit(\'update:modelValue\', options.map(option => option.value))"><option v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</option></select>',
  },
  PerformanceHrbpPermissionDialog: {
    props: ['modelValue', 'mode', 'initialValue'],
    emits: ['submit', 'update:modelValue'],
    template: '<div v-if="modelValue" class="hrbp-dialog"><button class="hrbp-dialog-save" @click="$emit(\'submit\', { hrbp: initialValue?.hrbp || \'E001\', scope: initialValue?.scope || [], invisiblePeopleEnabled: true, invisiblePeople: [\'E001\'] })">确定</button></div>',
  },
  PerformanceHrbpScopeDialog: {
    name: 'PerformanceHrbpScopeDialog',
    props: ['modelValue', 'initialValue', 'personOptions', 'remotePersonOptions'],
    emits: ['submit', 'update:modelValue', 'search-people'],
    template: '<div v-if="modelValue" class="hrbp-scope-dialog"><button class="hrbp-scope-dialog-save" @click="$emit(\'submit\', { groups: [{ conditions: [{ field: \'employee\', operator: \'include\', values: [\'E001\'] }] }], employeeNos: [\'E001\'] })">确定</button></div>',
  },
  PerformanceFormItem: { template: '<div class="form-item"><slot /></div>' },
  PerformanceDialogShell: {
    props: ['modelValue', 'loading'],
    template: '<div v-if="modelValue" class="dialog"><slot /><slot name="footer" /></div>',
  },
}

function response(overrides = {}) {
  return {
    hrbp_invisible_scope_enabled: false,
    hrbp_invisible_people: [],
    people_options: [{ employee_no: 'E001', display_name: '张娜' }],
    hrbp_permissions: [],
    organization_tree: [],
    manager_reminder_enabled: true,
    manager_reminder_node_types: ['work_summary', 'evaluation', 'result_communication', 'result_view'],
    ...overrides,
  }
}

function mountPage() {
  return mount(OtherPermissionSettings, { global: { stubs } })
}

describe('OtherPermissionSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockResolvedValue(response())
    api.update.mockResolvedValue(response({ hrbp_invisible_scope_enabled: true }))
  })

  it('renders the captured card and composes shared switch and permission button', async () => {
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('HRBP不可见范围')
    expect(wrapper.text()).toContain('通用规则：不可查看对应部门负责人的绩效详情')
    expect(wrapper.text()).toContain('特定范围')
    expect(wrapper.find('[role="switch"]').exists()).toBe(true)
    expect(wrapper.find('.permission-button').exists()).toBe(true)
    expect(wrapper.findAll('.permission-button').filter(button => button.text() === '编辑')).toHaveLength(1)
    expect(wrapper.find('[aria-label="设置范围"]').exists()).toBe(true)
    expect(wrapper.find('.permission-range-empty svg').attributes('width')).toBe('250')
  })

  it('keeps rendering when an older backend omits manager reminder fields', async () => {
    api.get.mockResolvedValue({
      hrbp_invisible_scope_enabled: false,
      hrbp_invisible_people: [],
      people_options: [],
    })

    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('工作总结环节、评估型环节、结果沟通环节、查看绩效结果')
    expect(wrapper.findAll('[role="switch"]')).toHaveLength(2)
  })

  it('renders the manager permission container and persists its shared switch', async () => {
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('管理者权限')
    expect(wrapper.text()).toContain('管理者可催办任务')
    expect(wrapper.text()).toContain('可催办的环节类型')
    expect(wrapper.text()).toContain('工作总结环节、评估型环节、结果沟通环节、查看绩效结果')
    expect(wrapper.findAll('[role="switch"]')).toHaveLength(2)

    await wrapper.findAll('[role="switch"]')[1].trigger('click')
    await flushPromises()
    expect(api.update).toHaveBeenCalledWith({ manager_reminder_enabled: false })
  })

  it('persists the HRBP switch and rolls back on failure', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('[role="switch"]')[0].trigger('click')
    await flushPromises()

    expect(api.update).toHaveBeenCalledWith({ hrbp_invisible_scope_enabled: true })

    api.update.mockRejectedValueOnce(new Error('failed'))
    await wrapper.findAll('[role="switch"]')[0].trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="switch"]')[0].attributes('aria-checked')).toBe('true')
  })

  it('opens the reminder node type editor from the second shared permission button', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('.permission-button')[1].trigger('click')
    expect(wrapper.findAll('.dialog')).toHaveLength(1)
    expect(wrapper.get('.dialog').text()).toContain('仅拥有被评估人复议处理权限的管理者及其上级管理者')
    expect(wrapper.findAll('.dialog input[type="checkbox"]')).toHaveLength(10)
    expect(wrapper.findAll('.dialog input[type="checkbox"]').filter(input => (input.element as HTMLInputElement).checked)).toHaveLength(4)
    await wrapper.get('.dialog input[aria-label="结果复议处理环节"]').setValue(true)
    api.update.mockResolvedValue(response({ manager_reminder_node_types: ['work_summary', 'evaluation', 'result_communication', 'result_view', 'result_reconsideration'] }))
    await wrapper.get('.dialog .performance-button--primary').trigger('click')
    await flushPromises()

    expect(api.update).toHaveBeenCalledWith({
      manager_reminder_node_types: ['work_summary', 'evaluation', 'result_communication', 'result_view', 'result_reconsideration'],
    })
    await wrapper.findAll('.permission-button')[1].trigger('click')
    expect((wrapper.get('.dialog input[aria-label="结果复议处理环节"]').element as HTMLInputElement).checked).toBe(true)
  })

  it('reopens the employee and direct leader tags from saved settings without searching by name', async () => {
    const rules = [{ conditions: [{ field: 'employee', operator: 'exclude', values: ['E1'] }, { field: 'directLeader', operator: 'include', values: ['M1'] }] }]
    const people = [{ employee_no: 'E1', display_name: '同名', avatar_url: '/avatar/e1', avatar_fallback_text: '员' }, { employee_no: 'M1', display_name: '同名', avatar_url: '/avatar/m1' }]
    api.get.mockResolvedValue(response({ hrbp_invisible_rules: rules, people_options: people }))
    api.update.mockResolvedValue(response({ hrbp_invisible_rules: rules, people_options: [{ ...people[0], avatar_url: '/avatar/new' }, people[1]] }))
    const wrapper = mount(OtherPermissionSettings, { global: { stubs: { ...stubs, PerformanceHrbpScopeDialog: false, PerformancePersonSelect: false, PerformanceSearchSelect: false, Teleport: true } } })
    await flushPromises()
    const open = () => wrapper.get('[aria-label="编辑特定范围"]').trigger('click')
    const avatars = () => wrapper.findAll('.performance-audience-rule-editor__value .performance-select-shell__content .ui-person-avatar')
    await open()
    expect(avatars().map(tag => tag.get('img').attributes('src'))).toEqual(['/avatar/e1', '/avatar/m1'])
    await wrapper.get('.hrbp-scope-dialog__actions .performance-button--primary').trigger('click')
    await flushPromises()
    expect(api.update).toHaveBeenCalledWith({ hrbp_invisible_rules: rules })
    await open()
    expect(avatars().map(tag => tag.get('img').attributes('src'))).toEqual(['/avatar/new', '/avatar/m1'])
    for (const tag of avatars()) await tag.get('img').trigger('error')
    expect(avatars()[0].text()).toBe('员')
    expect(avatars()[1].find('.ui-person-avatar__icon').exists()).toBe(true)
    expect(api.people).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('preserves AND/OR and exclude rules on save and reopen independently of HRBP permissions', async () => {
    const rules = [
      { conditions: [{ field: 'department', operator: 'include', values: ['集团/研发'] }, { field: 'employee', operator: 'exclude', values: ['E001'] }] },
      { conditions: [{ field: 'directLeader', operator: 'include', values: ['M001'] }] },
    ]
    api.get.mockResolvedValue(response({ hrbp_invisible_rules: rules, hrbp_permissions: [{ hrbp: { employee_no: 'H1' }, scope: [], invisible_people: [{ employee_no: 'OTHER', display_name: '独立配置' }] }] }))
    api.update.mockResolvedValue(response({ hrbp_invisible_rules: rules }))
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.text()).toContain('不包含')
    expect(wrapper.text()).not.toContain('独立配置')
    await wrapper.get('[aria-label="编辑特定范围"]').trigger('click')
    const dialog = wrapper.findComponent({ name: 'PerformanceHrbpScopeDialog' })
    expect(dialog.props('initialValue')).toEqual(rules)
    dialog.vm.$emit('submit', { groups: rules })
    await flushPromises()
    expect(api.update).toHaveBeenCalledWith({ hrbp_invisible_rules: rules })
    await wrapper.get('[aria-label="编辑特定范围"]').trigger('click')
    expect(dialog.props('initialValue')).toEqual(rules)
    api.update.mockResolvedValue(response({ hrbp_invisible_rules: [] }))
    dialog.vm.$emit('submit', { groups: [] })
    await flushPromises()
    expect(api.update).toHaveBeenLastCalledWith({ hrbp_invisible_rules: [] })
    expect(wrapper.find('.permission-range-empty').exists()).toBe(true)
  })

  it('keeps only the latest HRBP candidate results, separate from saved person labels', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.get('[aria-label="设置范围"]').trigger('click')
    const dialog = wrapper.getComponent({ name: 'PerformanceHrbpScopeDialog' })
    vi.useFakeTimers()
    try {
      let resolveOld!: (value: unknown) => void
      api.people.mockReturnValueOnce(new Promise(resolve => { resolveOld = resolve }))
      dialog.vm.$emit('search-people', '旧词')
      await vi.advanceTimersByTimeAsync(300)
      api.people.mockResolvedValueOnce({ items: [{ employee_no: 'R2', display_name: '接口返回人员' }] })
      dialog.vm.$emit('search-people', '新别名')
      await vi.advanceTimersByTimeAsync(300)
      resolveOld({ items: [{ employee_no: 'R1', display_name: '过期人员' }] })
      await vi.advanceTimersByTimeAsync(0)
      expect(api.people.mock.calls).toEqual([['旧词', 1], ['新别名', 1]])
      expect(dialog.props('remotePersonOptions')).toEqual([expect.objectContaining({ value: 'R2' })])
      expect(dialog.props('personOptions')).toEqual([expect.objectContaining({ value: 'E001' })])
      dialog.vm.$emit('search-people', '')
      await vi.advanceTimersByTimeAsync(300)
      expect(dialog.props('remotePersonOptions')).toBeNull()
      expect(api.people).toHaveBeenCalledTimes(2)
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('keeps the scope draft open when saving fails', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.get('[aria-label="设置范围"]').trigger('click')
    api.update.mockRejectedValueOnce(new Error('保存失败'))
    await wrapper.get('.hrbp-scope-dialog-save').trigger('click')
    await flushPromises()
    expect(wrapper.find('.hrbp-scope-dialog').exists()).toBe(true)
  })

  it('opens the global HRBP scope editor and saves complete rules', async () => {
    api.get.mockResolvedValue(response({
      hrbp_invisible_scope_enabled: true,
      hrbp_invisible_people: [{ employee_no: 'E001', display_name: '张娜' }],
    }))
    api.update.mockResolvedValue(response({
      hrbp_invisible_scope_enabled: true,
      hrbp_invisible_people: [{ employee_no: 'E001', display_name: '张娜' }],
    }))

    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('.permission-button')[0].trigger('click')
    expect(wrapper.find('.hrbp-scope-dialog').exists()).toBe(true)
    await wrapper.get('.hrbp-scope-dialog-save').trigger('click')
    await flushPromises()

    expect(api.update).toHaveBeenCalledWith(expect.objectContaining({
      hrbp_invisible_rules: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E001'] }] }],
    }))
  })
})
