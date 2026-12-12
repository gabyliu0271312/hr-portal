import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PerformanceAuthorizationDialog from './PerformanceAuthorizationDialog.vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceAudienceRuleEditor from './PerformanceAudienceRuleEditor.vue'
import UiFullScreenModal from '../ui/UiFullScreenModal.vue'

const userApi = vi.hoisted(() => ({ options: vi.fn(), save: vi.fn() }))
const ruleApi = vi.hoisted(() => ({ options: vi.fn(), save: vi.fn(), resolveScope: vi.fn() }))
const identityApi = vi.hoisted(() => ({ people: vi.fn() }))
vi.mock('@/api/performance', () => ({ performanceUserAuthorizationApi: userApi, performanceAuthRuleApi: ruleApi }))
vi.mock('@/api/identitySwitch', () => ({ identitySwitchApi: identityApi }))

const stubs = {
  UiFullScreenModal: { props: ['title', 'showFooter'], emits: ['back'], template: '<div role="dialog"><h2>{{ title }}</h2><button @click="$emit(\'back\')">返回</button><slot name="actions" /><slot /></div>' },
  PerformanceFormItem: { props: ['label', 'required', 'invalid', 'errorMessage'], template: '<div class="form-item"><label>{{ label }}</label><slot /><span v-if="invalid" role="alert">{{ errorMessage }}</span></div>' },
  PerformancePersonSelect: { props: { modelValue: {}, options: {}, placeholder: String, disabled: Boolean, multiple: Boolean, loading: Boolean, keepSelectedOnSearch: Boolean }, emits: ['update:modelValue', 'search', 'close'], template: '<div class="person-select" :aria-disabled="disabled">{{ placeholder }}<slot name="footer" /></div>' },
  PerformanceSearchSelect: { props: { modelValue: {}, options: {}, placeholder: String, disabled: Boolean, multiple: Boolean }, emits: ['update:modelValue'], template: '<div class="select" :aria-disabled="disabled">{{ placeholder }}</div>' },
  PerformanceAudienceRuleEditor: { props: ['modelValue', 'allowedFields'], emits: ['update:modelValue'], template: '<div class="rule-editor">{{ modelValue.length }} 组</div>' },
  UiButton: { props: ['disabled'], emits: ['click'], template: '<button :disabled="disabled" @click="$emit(\'click\')"><slot /></button>' },
}

function authRuleOptions() {
  return {
    fields: [
      { key: 'department', label: '部门', operators: ['include', 'exclude'], option_source: 'organization_tree' },
      { key: 'employee', label: '员工', operators: ['include', 'exclude'], option_source: 'people' },
      { key: 'superior', label: '上级', operators: ['include', 'exclude'], option_source: 'people' },
      { key: 'directLeader', label: '直属上级', operators: ['include', 'exclude'], option_source: 'people' },
      { key: 'job_family', label: '序列', operators: ['include', 'exclude'], option_source: 'job_families' },
      { key: 'position_level', label: '职级', operators: ['include', 'exclude'], option_source: 'position_levels' },
      { key: 'hire_date', label: '入职时间', operators: ['before', 'not_before', 'after', 'not_after'], option_source: 'hire_date_range' },
      { key: 'employee_type', label: '人员类型', operators: ['include', 'exclude'], option_source: 'employee_types' },
    ],
    organization_tree: [{ value: '研发', label: '研发', level: 1, children: [] }],
    people: [{ value: 'E8', label: '员工（E8）', department: '研发' }],
    roles: [{ id: 11, name: '测试管理角色', function_permission_keys: [] }],
    job_families: [], position_levels: [], hire_date_range: { min: null, max: null }, employee_types: [],
  }
}

describe('PerformanceAuthorizationDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    userApi.options.mockResolvedValue({ users: [], roles: [
      { id: 11, name: '任务管理员', function_permission_keys: [], assignable: true },
      { id: 13, name: '绩效管理员', function_permission_keys: [], assignable: true },
      { id: 15, name: '自定义评估角色', function_permission_keys: [], assignable: false },
    ] })
    userApi.save.mockResolvedValue({ user_id: 8 })
    ruleApi.options.mockResolvedValue(authRuleOptions())
    ruleApi.resolveScope.mockResolvedValue({ count: 3, user_ids: ['E8'] })
    ruleApi.save.mockResolvedValue({ id: 1, role_id: 11, role_name: '测试管理角色', or_scope: [], updated_at: '2026-11-04T00:00:00Z' })
    identityApi.people.mockResolvedValue({ items: [] })
  })

  it('saves real user and role IDs, then notifies the list', async () => {
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users' }, global: { stubs } })
    await flushPromises()
    const fullscreen = wrapper.getComponent(UiFullScreenModal)
    expect(fullscreen.props('title')).toBe('添加授权')
    expect(fullscreen.props('showFooter')).toBe(false)
    expect(wrapper.get('form .ui-surface--radius-all').findAll('label').map(label => label.text())).toEqual(['选择用户', '授权角色'])
    const person = wrapper.getComponent(PerformancePersonSelect)
    expect(person.props()).toMatchObject({ multiple: false, keepSelectedOnSearch: true, placeholder: '请选择授权用户' })
    const roles = wrapper.getComponent(PerformanceSearchSelect)
    expect(roles.props('multiple')).toBe(true)
    expect(roles.props('options')).toContainEqual({ value: '15', label: '自定义评估角色', disabled: true })
    person.vm.$emit('update:modelValue', '8')
    roles.vm.$emit('update:modelValue', ['11', '13'])
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(userApi.save).toHaveBeenCalledWith(8, [11, 13], undefined, 'EMPLOYEE', undefined)
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
  })

  it('uses the shared global form labels for both required user authorization fields', () => {
    const wrapper = mount(PerformanceAuthorizationDialog, {
      props: { modelValue: true, mode: 'users' },
      global: { stubs: { ...stubs, PerformanceFormItem: false } },
    })
    const labels = wrapper.findAll('.performance-form-item__label--global')
    expect(labels.map(label => label.get('.performance-required-label__text').text())).toEqual(['选择用户', '授权角色'])
    expect(labels.map(label => label.get('.performance-required-label__mark').text())).toEqual(['*', '*'])
    wrapper.unmount()
  })

  it('locks the role and adds only its assignment without replacing existing roles', async () => {
    const lockedRole = { id: 11, name: '任务管理员' }
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users', lockedRole }, global: { stubs } })
    expect(userApi.options).not.toHaveBeenCalled()
    const roles = wrapper.getComponent(PerformanceSearchSelect)
    expect(roles.props()).toMatchObject({ modelValue: ['11'], disabled: true })
    wrapper.getComponent(PerformancePersonSelect).vm.$emit('update:modelValue', '8')
    roles.vm.$emit('update:modelValue', ['13'])
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(userApi.save).toHaveBeenCalledWith(8, [11], undefined, 'EMPLOYEE', undefined)
    expect(wrapper.emitted('saved')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps both fields locked on role-scoped user edit and does not overwrite assignments', async () => {
    const lockedRole = { id: 11, name: '任务管理员' }
    const authorization = { user_id: 8, display_name: '员工', login_name: 'u8', employee_no: 'E8', role_ids: [11], roles: [], updated_at: '' }
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users', lockedRole, authorization }, global: { stubs } })
    expect(wrapper.getComponent(PerformancePersonSelect).props()).toMatchObject({ modelValue: '8', disabled: true })
    expect(wrapper.getComponent(PerformanceSearchSelect).props()).toMatchObject({ modelValue: ['11'], disabled: true })
    await wrapper.findAll('button')[1].trigger('click')
    expect(userApi.save).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount()
  })

  it('locks the rule role while still saving rule conditions', async () => {
    const lockedRole = { id: 11, name: '任务管理员' }
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'rules', lockedRole }, global: { stubs } })
    await flushPromises()
    expect(wrapper.getComponent(PerformanceSearchSelect).props()).toMatchObject({ modelValue: ['11'], disabled: true })
    const scope = [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }]
    wrapper.getComponent(PerformanceAudienceRuleEditor).vm.$emit('update:modelValue', scope)
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(ruleApi.save).toHaveBeenCalledWith(11, scope, false, undefined)
    expect(wrapper.emitted('saved')).toHaveLength(1)
    wrapper.unmount()
  })

  it('reopens an existing authorization and uses the replace endpoint', async () => {
    const authorization = { user_id: 8, display_name: '员工', login_name: 'u8', employee_no: 'E8', avatar_url: 'https://example.test/employee8.png', role_ids: [11], revision: 'observed-revision', roles: [{ id: 11, name: '任务管理员', function_permission_keys: [] }], updated_at: '2026-11-04T00:00:00Z' }
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users', authorization }, global: { stubs } })
    await flushPromises()
    expect(wrapper.getComponent(PerformancePersonSelect).props()).toMatchObject({ disabled: true, modelValue: '8', options: [{ value: '8', label: '员工', subLabel: 'E8', avatar_url: authorization.avatar_url, showAvatar: true }] })
    expect(wrapper.getComponent(PerformanceSearchSelect).props('modelValue')).toEqual(['11'])
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(userApi.save).toHaveBeenCalledWith(8, [11], 'observed-revision', 'PORTAL_USER', undefined)
  })

  it('uses the edited record for the locked person tag, not another subject with the same ID', async () => {
    const record = { user_id: 8, display_name: '员工', login_name: 'u8', employee_no: 'E8', role_ids: [11], roles: [], updated_at: '2026-11-04' }
    const wrapper = mount(PerformanceAuthorizationDialog, {
      props: { modelValue: true, mode: 'users', authorization: { ...record, subject_type: 'EMPLOYEE', avatar_url: '/avatar/e8', avatar_fallback_text: '员' } },
      global: { stubs: { ...stubs, PerformancePersonSelect: false, PerformanceSearchSelect: false, Teleport: true } },
    })
    await flushPromises()
    const tag = () => wrapper.getComponent(PerformancePersonSelect).get('.performance-select-shell__content .ui-person-avatar')
    expect(tag().get('img').attributes('src')).toBe('/avatar/e8')
    await tag().get('img').trigger('error')
    expect(tag().text()).toBe('员')
    await wrapper.setProps({ authorization: { ...record, subject_type: 'PORTAL_USER', avatar_url: '/avatar/portal' } })
    await flushPromises()
    expect(tag().get('img').attributes('src')).toBe('/avatar/portal')
    await tag().get('img').trigger('error')
    expect(tag().find('.ui-person-avatar__icon').exists()).toBe(true)
    expect(userApi.options.mock.calls).toEqual([[], []])
    wrapper.unmount()
  })

  it('keeps the form open on failure and blocks empty assignments', async () => {
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users' }, global: { stubs } })
    await flushPromises()
    await wrapper.findAll('button')[1].trigger('click')
    expect(wrapper.findAll('[role="alert"]').map(alert => alert.text())).toEqual(['请选择用户', '请选择至少一个授权角色'])
    expect(userApi.save).not.toHaveBeenCalled()
    wrapper.getComponent(PerformancePersonSelect).vm.$emit('update:modelValue', '8')
    const roles = wrapper.getComponent(PerformanceSearchSelect)
    roles.vm.$emit('update:modelValue', ['15'])
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button')[1].trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('请移除已停用或不可用的角色')
    expect(userApi.save).not.toHaveBeenCalled()
    roles.vm.$emit('update:modelValue', ['11'])
    userApi.save.mockRejectedValue({ response: { data: { detail: '角色已停用' } } })
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('角色已停用')
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('shows the real avatar and only the name in the selected user tag after closing', async () => {
    const wrapper = mount(PerformanceAuthorizationDialog, {
      props: { modelValue: true, mode: 'users' },
      global: { stubs: { ...stubs, PerformancePersonSelect: false, PerformanceSearchSelect: false, Teleport: true } },
    })
    try {
      await flushPromises()
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
      userApi.options.mockResolvedValueOnce({ users: [
        { value: '8', display_name: '其他人员', employee_no: 'E8' },
      ], next_offset: 1 }).mockResolvedValueOnce({ users: [
        { value: '9', display_name: '当前人员', employee_no: 'E9', avatar_url: 'https://example.test/employee9.png' },
      ], next_offset: null })
      const picker = wrapper.getComponent(PerformancePersonSelect)
      const input = picker.get('input[aria-label="选择用户"]')
      await input.trigger('focus')
      expect(picker.find('[role="listbox"]').exists()).toBe(false)
      await input.setValue('接口别名')
      await vi.advanceTimersByTimeAsync(300)
      expect(picker.findAll('[role="option"]').map(option => option.attributes('data-option-value'))).toEqual(['8'])
      const loadMore = picker.findAll('button').find(button => button.text() === '加载更多')!
      await loadMore.trigger('click')
      await vi.advanceTimersByTimeAsync(0)
      expect(userApi.options).toHaveBeenLastCalledWith('接口别名', 1)
      expect(picker.findAll('[role="option"]').map(option => option.attributes('data-option-value'))).toEqual(['8', '9'])
      const candidate = picker.get('[role="option"][data-option-value="9"]')
      expect(candidate.get('img').attributes('src')).toBe('https://example.test/employee9.png')
      expect(candidate.get('.performance-flat-option-list__sub').text()).toBe('E9')
      await candidate.trigger('click')
      expect(picker.get('.performance-select-shell__tag-content').text()).toBe('当前人员')
      expect(picker.get('.performance-select-shell__tag .performance-select-shell__tag-avatar img').attributes('src')).toBe('https://example.test/employee9.png')
      expect(picker.props('options')).toEqual([expect.objectContaining({ value: '9' })])
      expect(picker.find('[role="listbox"]').exists()).toBe(false)
      wrapper.findAllComponents(PerformanceSearchSelect).at(-1)!.vm.$emit('update:modelValue', ['11'])
      await wrapper.vm.$nextTick()
      await wrapper.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      expect(userApi.save).toHaveBeenCalledWith(9, [11], undefined, 'EMPLOYEE', 'E9')
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('searches people only after typing and discards a superseded response', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users' }, global: { stubs } })
    try {
      await wrapper.vm.$nextTick()
      expect(userApi.options.mock.calls).toEqual([[]])
      const person = wrapper.getComponent(PerformancePersonSelect)
      let resolveOld!: (value: unknown) => void
      userApi.options.mockReturnValueOnce(new Promise(resolve => { resolveOld = resolve }))
      person.vm.$emit('search', '旧关键词')
      await vi.advanceTimersByTimeAsync(300)
      userApi.options.mockResolvedValueOnce({ users: [{ value: '9', label: '员工（E9）', display_name: '员工', employee_no: 'E9' }] })
      person.vm.$emit('search', 'E9')
      await vi.advanceTimersByTimeAsync(300)
      resolveOld({ users: [{ value: '8', label: '旧结果', employee_no: 'E8' }] })
      await vi.advanceTimersByTimeAsync(0)
      expect(userApi.options.mock.calls).toEqual([[], ['旧关键词'], ['E9']])
      expect(person.props('options')).toEqual([expect.objectContaining({ value: '9', subLabel: 'E9' })])
      person.vm.$emit('search', '关闭后不查询')
      person.vm.$emit('close')
      await vi.advanceTimersByTimeAsync(300)
      expect(userApi.options).toHaveBeenCalledTimes(3)
      await wrapper.findAll('button')[0].trigger('click')
      expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
      expect(userApi.save).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('loads further matches and keeps employee numbers as secondary candidate labels', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users' }, global: { stubs } })
    try {
      await wrapper.vm.$nextTick()
      const person = wrapper.getComponent(PerformancePersonSelect)
      userApi.options.mockResolvedValueOnce({ users: [{ value: '8', display_name: '同名', employee_no: 'E8' }], next_offset: 50 })
      person.vm.$emit('search', '同名')
      await vi.advanceTimersByTimeAsync(300)
      userApi.options.mockResolvedValueOnce({ users: [{ value: '9', display_name: '同名', employee_no: 'E9' }], next_offset: null })
      await wrapper.findAll('button').find(button => button.text() === '加载更多')!.trigger('click')
      await vi.advanceTimersByTimeAsync(0)
      expect(userApi.options).toHaveBeenLastCalledWith('同名', 50)
      expect(person.props('options')).toMatchObject([{ label: '同名', subLabel: 'E8' }, { label: '同名', subLabel: 'E9' }])
      expect(wrapper.text()).not.toContain('加载更多')
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('contains keyboard focus, dismisses the open selector first, then restores the opener', async () => {
    const opener = document.createElement('button')
    document.body.append(opener)
    opener.focus()
    const visibility = vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([{}] as unknown as DOMRectList)
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'users' }, attachTo: document.body })
    try {
      await flushPromises()
      const modal = wrapper.get('[aria-modal="true"]')
      expect(document.activeElement).toBe(modal.element)
      const role = wrapper.get<HTMLInputElement>('[aria-label="授权角色"]')
      await modal.trigger('keydown', { key: 'Tab', shiftKey: true })
      expect(document.activeElement).toBe(role.element)
      expect(role.attributes('aria-expanded')).toBe('true')
      expect(modal.find('[role="listbox"]').exists()).toBe(true)
      await role.trigger('keydown', { key: 'Escape' })
      expect(role.attributes('aria-expanded')).toBe('false')
      expect(wrapper.emitted('update:modelValue')).toBeUndefined()
      opener.focus()
      expect(document.activeElement).toBe(modal.element)
      await role.trigger('keydown', { key: 'Escape' })
      expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
      await wrapper.setProps({ modelValue: false })
      await flushPromises()
      expect(document.activeElement).toBe(opener)
    } finally {
      wrapper.unmount()
      visibility.mockRestore()
      opener.remove()
    }
  })

  it('loads rule options, counts scope and saves a real rule', async () => {
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'rules' }, global: { stubs } })
    await flushPromises()
    expect(ruleApi.options).toHaveBeenCalled()
    expect(wrapper.get('[role="dialog"] h2').text()).toBe('添加授权')
    const fullscreen = wrapper.getComponent(UiFullScreenModal)
    expect(fullscreen.props('showFooter')).toBe(false)
    expect(wrapper.find('.rule-workspace__surface').exists()).toBe(true)
    expect(wrapper.findAllComponents(PerformanceAudienceRuleEditor)[0].attributes('add-group-label')).toBe('添加条件组')
    // 授权角色单选 + 范围条件编辑器
    const editor = wrapper.findComponent(PerformanceAudienceRuleEditor)
    expect(editor.props('allowedFields')).toContain('directLeader')
    expect(editor.props('allowedFields')).toContain('department')
    // 保存按钮可用（非禁用）
    expect(wrapper.findAll('button')[1].attributes('disabled')).toBeUndefined()
    // 提交真实保存
    editor.vm.$emit('update:modelValue', [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }])
    wrapper.findAllComponents(PerformanceSearchSelect)[0].vm.$emit('update:modelValue', '11')
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(ruleApi.save).toHaveBeenCalledWith(11, [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }], false, undefined)
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })

  it('reopens an existing rule for edit and uses the update endpoint', async () => {
    const rule = { id: 5, role_id: 11, role_name: '测试管理角色', or_scope: [{ conditions: [{ field: 'employee' as const, operator: 'include' as const, values: ['E8'] }] }], updated_at: '2026-11-04T00:00:00Z' }
    const wrapper = mount(PerformanceAuthorizationDialog, { props: { modelValue: true, mode: 'rules', rule }, global: { stubs } })
    await flushPromises()
    expect(wrapper.get('[role="dialog"] h2').text()).toBe('编辑授权')
    const editor = wrapper.findComponent(PerformanceAudienceRuleEditor)
    expect(editor.props('modelValue')).toEqual([{ conditions: [{ field: 'employee', operator: 'include', values: ['E8'] }] }])
    wrapper.findAllComponents(PerformanceSearchSelect)[0].vm.$emit('update:modelValue', '11')
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(ruleApi.save).toHaveBeenCalledWith(11, [{ conditions: [{ field: 'employee', operator: 'include', values: ['E8'] }] }], true, 5)
  })
})
