import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import pageSource from './PerformanceRoleConfiguration.vue?raw'
import PerformanceRoleConfiguration from './PerformanceRoleConfiguration.vue'
import PerformanceRoleDetail from './PerformanceRoleDetail.vue'

const performanceRoleApi = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), updateStatus: vi.fn(), remove: vi.fn() }))
const roleAuthorizationApi = vi.hoisted(() => ({ list: vi.fn(), revokeUser: vi.fn() }))
const authRuleApi = vi.hoisted(() => ({ remove: vi.fn(), options: vi.fn() }))
vi.mock('@/api/performance', () => ({ performanceRoleApi, performanceRoleAuthorizationApi: roleAuthorizationApi, performanceAuthRuleApi: authRuleApi }))

const push = vi.hoisted(() => vi.fn())
const replace = vi.hoisted(() => vi.fn())
const route = vi.hoisted(() => ({ query: {} as Record<string, string>, params: { roleId: '8' } }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push, replace }),
  useRoute: () => route,
}))

const stubs = {
  PerformanceListToolbar: {
    props: ['keyword', 'searchPlaceholder', 'searchAriaLabel', 'filterActive', 'filterCount'],
    emits: ['update:keyword', 'filter'],
    template: '<div class="role-toolbar" :data-filter-count="filterCount"><slot name="left" /><input :value="keyword" :placeholder="searchPlaceholder" :aria-label="searchAriaLabel" @input="$emit(\'update:keyword\', $event.target.value)" /><button class="toolbar-filter" type="button" @click="$emit(\'filter\', $event.target)">筛选</button><slot name="actions" /></div>',
  },
  PerformanceCreateButton: {
    template: '<button class="create-button"><slot /><span>{{ label }}</span></button>',
    props: ['label'],
  },
  PerformanceRoleFormDialog: {
    props: ['modelValue', 'title', 'initial', 'loading'],
    emits: ['update:modelValue', 'submit'],
    template: '<div v-if="modelValue" class="role-form-dialog" :data-title="title" :data-initial="initial.name.zh"><button class="role-form-confirm" type="button" @click="$emit(\'submit\', { name: { zh: initial.name.zh, en: initial.name.en }, description: { zh: initial.description.zh, en: initial.description.en } })">确定</button><button class="role-form-cancel" type="button" @click="$emit(\'update:modelValue\', false)">取消</button></div>',
  },
  PerformanceExportIcon: { template: '<svg class="export-icon" />' },
  UiButton: {
    props: ['disabled'],
    template: '<button class="performance-button" :disabled="disabled"><slot /></button>',
  },
  PerformanceManagementTable: {
    props: ['rows', 'columns', 'emptyText', 'total'],
    template: '<div class="role-table" :data-total="total"><div v-for="col in columns" :key="col.key" class="table-column">{{ col.label }}</div><div v-for="row in rows" :key="row.id" class="role-row"><template v-for="col in columns" :key="col.key"><slot name="cell" :row="row" :column="col" :value="row[col.key]"></slot></template></div><div v-if="!rows.length" class="empty">{{ emptyText }}</div></div>',
  },
  PerformancePermissionButton: {
    props: ['disabled'],
    emits: ['click'],
    template: '<button class="permission-button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
  },
  ElDropdown: {
    emits: ['command'],
    template: '<div class="el-dropdown"><slot /><slot name="dropdown" /></div>',
  },
  ElDropdownMenu: { template: '<div class="dropdown-menu"><slot /></div>' },
  ElDropdownItem: {
    props: ['disabled'],
    emits: ['click'],
    template: '<button class="dropdown-item" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
  },
  ElTooltip: { template: '<div><slot /></div>' },
  PerformanceFilterPopover: {
    props: ['visible', 'anchor', 'width', 'bodyPadding'],
    emits: ['close'],
    template: '<div v-if="visible" class="filter-popover" :data-width="width" :data-body-padding="bodyPadding"><slot /><slot name="footer" /></div>',
  },
  PerformanceFilterField: {
    props: ['field', 'modelValue'],
    emits: ['update:modelValue'],
    template: '<div class="filter-field"><span>{{ field.label }}</span><button v-for="o in field.options" :key="o.value" class="field-option" :class="{ selected: modelValue.includes(o.value) }" :data-value="o.value" @click="$emit(\'update:modelValue\', [$event.currentTarget.dataset.value])">{{ o.label }}</button></div>',
  },
  PerformanceFilterActions: {
    props: ['size', 'showClear'],
    emits: ['confirm', 'cancel', 'clear'],
    template: '<div class="filter-actions" :data-size="size"><button class="fa-confirm" @click="$emit(\'confirm\')">确定</button><button class="fa-cancel" @click="$emit(\'cancel\')">取消</button><button v-if="showClear" class="fa-clear" @click="$emit(\'clear\')">清除</button></div>',
  },
}

const customRole = { id: 8, code: 'custom.test', name: '自定义角色', description: '角色说明', role_type: 'MANAGEMENT', member_source: null, is_system: false, is_active: true, updated_at: '2026-11-04T00:00:00Z', function_permission_keys: [] }

describe('PerformanceRoleDetail', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    route.query = { tab: 'authorization', listPage: '3', listPageSize: '20' }
    performanceRoleApi.get.mockResolvedValue(customRole)
    roleAuthorizationApi.list.mockResolvedValue({ items: [], total: 0 })
  })

  it.each([
    ['custom.test', true, true, true],
    ['custom.inactive', true, true, false],
    ['performance.admin', true, false, true],
    ['performance.hrbp', false, false, true],
    ['performance.project_admin', false, false, true],
  ])('shows only supported tabs and actions for %s', async (code, users, rules, active) => {
    performanceRoleApi.get.mockResolvedValue({ ...customRole, code, is_system: code.startsWith('performance.'), is_active: active })
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs } })
    await flushPromises()
    expect(wrapper.findAll('[role="tab"]').map(tab => tab.text())).toEqual(users ? ['角色信息', '授权详情'] : ['角色信息'])
    expect(wrapper.text().includes('指定用户授权')).toBe(users)
    expect(wrapper.text().includes('按规则授权')).toBe(rules)
    expect(wrapper.get('.ui-tag--small').text()).toBe(active ? '已启用' : '已停用')
    expect(wrapper.get('.ui-tag--small').classes()).toContain(active ? 'ui-tag--success' : 'ui-tag--danger')
    expect(wrapper.get<HTMLButtonElement>('.dropdown-item').element.disabled).toBe(active || code.startsWith('performance.'))
    if (users) {
      expect(roleAuthorizationApi.list).toHaveBeenCalledWith(8, 1, 10)
      expect(wrapper.find('.role-authorization-toolbar button:disabled').exists()).toBe(!active)
    } else {
      expect(roleAuthorizationApi.list).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('角色说明')
    }
    wrapper.unmount()
  })

  it('uses the neutral icon action for basic information and keeps the edit route', async () => {
    route.query = { listPage: '3', listPageSize: '20' }
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs } })
    await flushPromises()
    const edit = wrapper.get('button[aria-label="编辑基本信息"]')
    expect(edit.classes()).toEqual(expect.arrayContaining(['other-settings-icon-action', 'is-neutral']))
    expect(edit.get('svg').attributes('viewBox')).toBe('0 0 24 24')
    expect(edit.get('svg path:last-child').attributes('d')).toMatch(/h18a1 1 0 1 0 0-2H3Z$/)
    await edit.trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'PerformancePermissionRoleEdit', params: { roleId: 8 }, query: { listPage: '3', listPageSize: '20', returnTo: 'detail' } })
    wrapper.unmount()
  })

  it('returns to the original list page', async () => {
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs } })
    await flushPromises()
    await wrapper.get('button[aria-label="返回"]').trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'PerformancePermissionRoles', query: { page: '3', pageSize: '20' } })
    wrapper.unmount()
  })

  it('does not describe a failed load as an empty list and allows retry', async () => {
    roleAuthorizationApi.list.mockRejectedValueOnce({ response: { data: { detail: '读取失败' } } })
    const { PerformanceManagementTable: _table, ...detailStubs } = stubs
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs: detailStubs } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('读取失败')
    expect(wrapper.text()).not.toContain('暂无数据')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.role-authorization-empty').text()).toBe('暂无数据')
    expect(wrapper.get('th.is-fixed-right').text()).toBe('操作')
    wrapper.unmount()
  })

  it('uses the centered role confirmation and only removes the role on confirmation', async () => {
    performanceRoleApi.get.mockResolvedValue({ ...customRole, is_active: false })
    performanceRoleApi.remove.mockRejectedValueOnce({ response: { data: { detail: '角色仍有关联授权' } } }).mockResolvedValueOnce(undefined)
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs }, attachTo: document.body })
    const dialog = () => document.querySelector<HTMLElement>('.performance-confirm-overlay--role-delete [role="alertdialog"]')
    const button = (name: string) => [...dialog()!.querySelectorAll('button')].find(el => el.textContent === name)!
    try {
      await flushPromises()
      const open = () => wrapper.get('.dropdown-item').trigger('click')
      await open()
      expect(dialog()?.textContent).toContain('确定删除吗?')
      expect(dialog()?.textContent).toContain('删除后，该角色将从角色管理页面移除。')
      button('保留').click()
      await flushPromises()
      expect(dialog()).toBeNull()
      await open()
      button('保留').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await flushPromises()
      expect(dialog()).toBeNull()
      expect(performanceRoleApi.remove).not.toHaveBeenCalled()
      await open()
      button('删除').click()
      await flushPromises()
      expect(dialog()?.querySelector('[role="alert"]')?.textContent).toBe('角色仍有关联授权')
      button('删除').click()
      await flushPromises()
      expect(dialog()).toBeNull()
      expect(performanceRoleApi.remove.mock.calls).toEqual([[8], [8]])
      expect(roleAuthorizationApi.revokeUser).not.toHaveBeenCalled()
      expect(push).toHaveBeenCalledWith({ name: 'PerformancePermissionRoles', query: { page: '3', pageSize: '20' } })
    } finally {
      wrapper.unmount()
    }
  })

  it('renders direct-grant avatars from the first page without requesting rule options', async () => {
    const subject = { user_id: 8, employee_no: 'E8', display_name: '同名', updated_by: '同名', updated_at: customRole.updated_at }
    roleAuthorizationApi.list.mockResolvedValue({ total: 2, items: [
      { kind: 'user', authorization: { ...subject, subject_type: 'EMPLOYEE', avatar_url: 'https://images.test/employee', avatar_fallback_text: '员' } },
      { kind: 'user', authorization: { ...subject, subject_type: 'PORTAL_USER', avatar_url: 'https://images.test/portal' } },
    ] })
    const { PerformanceManagementTable: _table, ...detailStubs } = stubs
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs: detailStubs } })
    await flushPromises()
    expect(roleAuthorizationApi.list.mock.calls).toEqual([[8, 1, 10]])
    expect(authRuleApi.options).not.toHaveBeenCalled()
    const [employee, portal] = wrapper.findAll('tbody tr').map(row => row.findAll('td'))
    expect(portal[0].get('.member-name').text()).toBe('同名（旧 Portal 授权）')
    const employeeImage = employee[0].get('.member-avatar img')
    const portalImage = portal[0].get('.member-avatar img')
    expect(employeeImage.attributes('src')).toBe('https://images.test/employee')
    expect(portalImage.attributes('src')).toBe('https://images.test/portal')
    expect(employee[2].find('.ui-person-avatar__icon').exists()).toBe(true)
    await employeeImage.trigger('error')
    await portalImage.trigger('error')
    expect(employee[0].get('.member-avatar').text()).toBe('员')
    expect(portal[0].find('.ui-person-avatar__icon').exists()).toBe(true)
    wrapper.unmount()
  })

  it('renders both authorization kinds in the user column rather than the authorization scope', async () => {
    authRuleApi.options.mockResolvedValue({ fields: [], people: [{ value: 'E8', label: '规则员工（E8）' }], organization_tree: [] })
    roleAuthorizationApi.list.mockResolvedValue({ total: 2, items: [
      { kind: 'user', authorization: { user_id: 12, display_name: '指定员工', updated_by: '更新人甲', updated_at: customRole.updated_at } },
      { kind: 'rule', rule: { id: 1, or_scope: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E8'] }, { field: 'department', operator: 'include', values: ['研发'] }] }], updated_at: customRole.updated_at } },
    ] })
    const { PerformanceManagementTable: _table, ...detailStubs } = stubs
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs: detailStubs } })
    await flushPromises()
    const [user, rule] = wrapper.findAll('tbody tr')
    expect(user.findAll('td')[0].get('.member-identity.is-tag').text()).toBe('指定员工')
    expect(user.findAll('td')[2].get('.member-identity.is-tag').text()).toBe('更新人甲')
    expect(rule.findAll('td')[0].get('.auth-rule-summary__row').text()).toContain('规则员工')
    expect(rule.findAll('td')[0].find('button[aria-label="查看完整授权规则"]').exists()).toBe(true)
    expect(user.findAll('td')[1].text()).toBe('')
    expect(rule.findAll('td')[1].text()).toBe('')
    expect(authRuleApi.options).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('cancels deletion without writing, preserves failures, then revokes only the current role', async () => {
    roleAuthorizationApi.list.mockResolvedValueOnce({ items: [{ kind: 'user', authorization: { user_id: 12, subject_type: 'EMPLOYEE', display_name: '测试员工', updated_at: customRole.updated_at } }], total: 1 })
    roleAuthorizationApi.revokeUser.mockRejectedValueOnce({ response: { data: { detail: '删除失败' } } }).mockResolvedValueOnce(undefined)
    const { UiButton: _button, ...detailStubs } = stubs
    const wrapper = mount(PerformanceRoleDetail, { global: { stubs: detailStubs }, attachTo: document.body })
    try {
      await flushPromises()
      const remove = () => wrapper.findAll('.role-authorization-actions button')[1].trigger('click')
      const confirmButtons = () => document.querySelectorAll<HTMLButtonElement>('.performance-anchored-confirm button')
      await remove()
      confirmButtons()[0].click()
      await flushPromises()
      expect(confirmButtons()).toHaveLength(0)
      expect(roleAuthorizationApi.revokeUser).not.toHaveBeenCalled()
      await remove()
      confirmButtons()[1].click()
      await flushPromises()
      expect(document.querySelector('.performance-anchored-confirm [role="alert"]')?.textContent).toBe('删除失败')
      confirmButtons()[1].click()
      await flushPromises()
      expect(roleAuthorizationApi.revokeUser.mock.calls).toEqual([[8, 12, 'EMPLOYEE'], [8, 12, 'EMPLOYEE']])
      expect(authRuleApi.remove).not.toHaveBeenCalled()
      expect(roleAuthorizationApi.list).toHaveBeenCalledTimes(2)
      expect(confirmButtons()).toHaveLength(0)
    } finally {
      wrapper.unmount()
    }
  })
})

describe('PerformanceRoleConfiguration', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    route.query = {}
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    performanceRoleApi.create.mockResolvedValue({})
    performanceRoleApi.update.mockResolvedValue({})
    performanceRoleApi.updateStatus.mockResolvedValue({})
    performanceRoleApi.remove.mockResolvedValue(undefined)
  })

  it('renders the role configuration framework without fixture rows', () => {
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })

    expect(wrapper.get('h1').text()).toBe('角色配置')
    expect(wrapper.find('[role="tablist"]').text()).toContain('管理角色')
    expect(wrapper.find('[role="tablist"]').text()).toContain('评估角色')
    expect(wrapper.find('input[placeholder="通过角色名称搜索"]').exists()).toBe(true)
    expect(wrapper.find('.create-button').text()).toContain('新建角色')
    expect(wrapper.find('.export-icon').exists()).toBe(true)
    expect(wrapper.find('.role-table').attributes('data-total')).toBe('0')
    expect(wrapper.find('.empty').text()).toBe('暂无管理角色')
    const columnLabels = wrapper.findAll('.table-column').map(column => column.text().replace(/编辑停用···?$/, ''))
    expect(columnLabels).toEqual(expect.arrayContaining(['角色', '描述', '状态', '更新人', '最近更新时间']))
    expect(wrapper.findAll('.table-column').some(column => column.text().startsWith('操作'))).toBe(true)
    expect(pageSource).toContain('PerformanceListToolbar')
    expect(pageSource).toContain('PerformanceCreateButton')
    expect(pageSource).toContain('PerformanceExportButton')
  })

  it('opens a management role with the restored list pagination', async () => {
    route.query = { page: '3', pageSize: '20' }
    performanceRoleApi.list.mockResolvedValue({ items: [customRole], total: 41 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    expect(performanceRoleApi.list).toHaveBeenCalledWith('', 3, 20, 'MANAGEMENT', undefined)
    await wrapper.get('.role-name-button').trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'PerformancePermissionRoleDetail', params: { roleId: 8 }, query: { listPage: 3, listPageSize: 20 } })
    wrapper.unmount()
  })

  it('exports all 101 searched roles across pages and rejects a failed page', async () => {
    const all = Array.from({ length: 101 }, (_, index) => ({ id: index + 1, name: `角色${index}`, description: '', is_active: true, updated_at: '2026-11-04T00:00:00Z' }))
    performanceRoleApi.list.mockImplementation(async (_keyword, page, size) => ({ items: all.slice((page - 1) * size, page * size), total: all.length }))
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('input').setValue('角色')
    await flushPromises()
    const loadRows = wrapper.getComponent({ name: 'PerformanceExportButton' }).props('loadRows') as () => Promise<string[][]>
    const rows = await loadRows()
    expect(rows).toHaveLength(102)
    expect(rows.at(-1)?.[0]).toBe('角色100')
    expect(performanceRoleApi.list).toHaveBeenLastCalledWith('角色', 2, 100, 'MANAGEMENT', undefined)
    performanceRoleApi.list.mockResolvedValueOnce({ items: all.slice(0, 100), total: 101 }).mockRejectedValueOnce(new Error('network'))
    await expect(loadRows()).rejects.toThrow('network')
    wrapper.unmount()
  })

  it('renders the assessment role table contract with hint, add button and preset rows', async () => {
    performanceRoleApi.list.mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 }).mockResolvedValueOnce({
      items: [{ id: 1, code: 'assessment.reviewee', name: '被评估人', description: '系统预置角色', role_type: 'ASSESSMENT', member_source: '员工本人', is_system: true, is_active: true, updated_at: '2026-09-23T00:00:00Z', function_permission_keys: [] }],
      total: 1,
      page: 1,
      page_size: 10,
    })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()

    const assessmentLabels = wrapper.findAll('.table-column').map(column => column.text().replace(/被评估人|员工本人|已启用|--|^操作编辑停用$/g, '').trim())
    expect(assessmentLabels).toEqual(
      expect.arrayContaining(['角色', '描述', '如何指定角色成员', '状态', '更新人', '最近更新时间']),
    )
    expect(wrapper.text()).toContain('评估角色可以在绩效模板中被设为环节执行人')
    expect(wrapper.get('.create-button').text()).toContain('添加评估角色')
    expect(wrapper.text()).toContain('被评估人')
    expect(wrapper.text()).toContain('员工本人')
    expect(performanceRoleApi.list).toHaveBeenCalledWith('', 1, 10, 'ASSESSMENT', undefined)
    expect(wrapper.findAll('.performance-button').every(button => button.attributes('disabled') !== undefined)).toBe(true)
    expect(wrapper.findAll('.permission-button')).toHaveLength(0)
    expect(wrapper.findAll('.table-column')).toHaveLength(7)
  })

  it('blocks deletion while active and refreshes after deactivation and confirmed deletion', async () => {
    const active = { id: 8, code: 'custom.test', name: '自定义角色', description: '', role_type: 'MANAGEMENT', member_source: null, is_system: false, is_active: true, updated_at: '2026-10-20T00:00:00Z', function_permission_keys: [] }
    performanceRoleApi.list
      .mockResolvedValueOnce({ items: [active], total: 1, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [{ ...active, is_active: false }], total: 1, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs }, attachTo: document.body })
    await flushPromises()
    expect(wrapper.find('.dropdown-item[disabled]').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'PerformanceDisabledReason' }).props('reason')).toBe('需要先停用角色，再进行删除')
    expect(wrapper.text()).toContain('停用')
    expect(wrapper.get('.role-status').text()).toBe('已启用')
    expect(wrapper.find('.role-status.is-inactive').exists()).toBe(false)
    await wrapper.get('.permission-button[aria-label="停用角色"]').trigger('click')
    await flushPromises()
    expect(performanceRoleApi.updateStatus).toHaveBeenCalledWith(8, false)
    expect(wrapper.get('.role-status.is-inactive').text()).toBe('已停用')
    expect(wrapper.get('.dropdown-item').attributes('disabled')).toBeUndefined()
    await wrapper.get('.dropdown-item').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('确定删除吗？')
    expect(document.body.textContent).toContain('删除后，该角色将从角色管理页面移除')
    expect(performanceRoleApi.remove).not.toHaveBeenCalled()
    ;(document.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click()
    await flushPromises()
    expect(performanceRoleApi.remove).not.toHaveBeenCalled()
    await wrapper.get('.dropdown-item').trigger('click')
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(performanceRoleApi.remove).toHaveBeenCalledOnce()
    expect(performanceRoleApi.remove).toHaveBeenCalledWith(8)
    expect(wrapper.text()).toContain('暂无管理角色')
    wrapper.unmount()
  })

  it('applies a status filter on the management tab and marks the filter active', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('.toolbar-filter').trigger('click')

    expect(wrapper.find('.filter-popover').exists()).toBe(true)
    expect(wrapper.find('.filter-field').text()).toContain('状态')
    expect(wrapper.get('.filter-actions').attributes('data-size')).toBe('small')
    expect(wrapper.find('.fa-clear').exists()).toBe(true)

    await wrapper.get('.field-option[data-value="active"]').trigger('click')
    await wrapper.get('.fa-confirm').trigger('click')
    await flushPromises()

    expect(performanceRoleApi.list).toHaveBeenLastCalledWith('', 1, 10, 'MANAGEMENT', true)
    expect(wrapper.find('.filter-popover').exists()).toBe(false)
    expect(wrapper.get('.role-toolbar').attributes('data-filter-count')).toBe('1')
    wrapper.unmount()
  })

  it('cancels the filter draft without reloading and keeps the applied list untouched', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('.toolbar-filter').trigger('click')
    await wrapper.get('.field-option[data-value="inactive"]').trigger('click')
    await wrapper.get('.fa-cancel').trigger('click')
    await flushPromises()

    expect(wrapper.find('.filter-popover').exists()).toBe(false)
    expect(performanceRoleApi.list).toHaveBeenLastCalledWith('', 1, 10, 'MANAGEMENT', undefined)
    expect(wrapper.get('.role-toolbar').attributes('data-filter-count')).toBe('0')
    wrapper.unmount()
  })

  it('clears the draft and keeps the popover open', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('.toolbar-filter').trigger('click')
    await wrapper.get('.field-option[data-value="active"]').trigger('click')
    expect(wrapper.findAll('.field-option.selected')).toHaveLength(1)
    await wrapper.get('.fa-clear').trigger('click')

    expect(wrapper.find('.filter-popover').exists()).toBe(true)
    expect(wrapper.findAll('.field-option.selected')).toHaveLength(0)
    wrapper.unmount()
  })

  it('renders the assessment tab filter popover with wide actions and no clear button', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    await wrapper.get('.toolbar-filter').trigger('click')

    expect(wrapper.get('.filter-popover').attributes('data-width')).toBe('var(--performance-filter-popover-max-width)')
    expect(wrapper.get('.filter-popover').attributes('data-body-padding')).toBe('var(--performance-filter-body-padding-compact)')
    expect(wrapper.get('.filter-actions').attributes('data-size')).toBe('default')
    expect(wrapper.find('.fa-clear').exists()).toBe(false)
    wrapper.unmount()
  })

  it('resets the applied status filter when switching tabs', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('.toolbar-filter').trigger('click')
    await wrapper.get('.field-option[data-value="active"]').trigger('click')
    await wrapper.get('.fa-confirm').trigger('click')
    await flushPromises()
    expect(wrapper.get('.role-toolbar').attributes('data-filter-count')).toBe('1')

    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('.role-toolbar').attributes('data-filter-count')).toBe('0')
    expect(performanceRoleApi.list).toHaveBeenLastCalledWith('', 1, 10, 'ASSESSMENT', undefined)
    wrapper.unmount()
  })

  it('opens the add assessment dialog and creates a role with ASSESSMENT type', async () => {
    performanceRoleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.role-form-dialog').exists()).toBe(false)
    await wrapper.get('.create-button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.role-form-dialog').exists()).toBe(true)
    expect(wrapper.get('.role-form-dialog').attributes('data-title')).toBe('添加评估角色')
    await wrapper.get('.role-form-confirm').trigger('click')
    await flushPromises()
    expect(performanceRoleApi.create).toHaveBeenCalledWith(expect.objectContaining({ role_type: 'ASSESSMENT' }))
    wrapper.unmount()
  })

  it('edits an assessment role with prefilled values', async () => {
    const custom = { id: 9, code: 'custom.x', name: '自定义评估角色', name_en: 'Custom', description: '描述', description_en: 'Desc', role_type: 'ASSESSMENT', member_source: '在周期中导入', is_system: false, is_active: true, updated_at: '2026-10-20T00:00:00Z', function_permission_keys: [] }
    performanceRoleApi.list
      .mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [custom], total: 1, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    await wrapper.get('.performance-button[aria-label="编辑角色"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.role-form-dialog').attributes('data-title')).toBe('编辑评估角色')
    expect(wrapper.get('.role-form-dialog').attributes('data-initial')).toBe('自定义评估角色')
    await wrapper.get('.role-form-confirm').trigger('click')
    await flushPromises()
    expect(performanceRoleApi.update).toHaveBeenCalledWith(9, expect.objectContaining({ name: '自定义评估角色', name_en: 'Custom' }))
    wrapper.unmount()
  })

  it('copies an assessment role with a suffixed name', async () => {
    const custom = { id: 10, code: 'custom.y', name: '校准辅助', name_en: '', description: '描述', role_type: 'ASSESSMENT', member_source: '在周期中导入', is_system: false, is_active: true, updated_at: '2026-10-20T00:00:00Z', function_permission_keys: [] }
    performanceRoleApi.list
      .mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [custom], total: 1, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs } })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    await wrapper.get('.role-more-button').trigger('click')
    await wrapper.findAll('.dropdown-item').find(item => item.attributes('disabled') === undefined)!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.role-form-dialog').attributes('data-initial')).toBe('校准辅助 副本')
    await wrapper.get('.role-form-confirm').trigger('click')
    await flushPromises()
    expect(performanceRoleApi.create).toHaveBeenCalledWith(expect.objectContaining({ name: '校准辅助 副本', role_type: 'ASSESSMENT' }))
    wrapper.unmount()
  })

  it('deactivates an assessment role through the confirm dialog', async () => {
    const custom = { id: 11, code: 'custom.z', name: '停用测试', description: '', role_type: 'ASSESSMENT', member_source: '在周期中导入', is_system: false, is_active: true, updated_at: '2026-10-20T00:00:00Z', function_permission_keys: [] }
    performanceRoleApi.list
      .mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [custom], total: 1, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs }, attachTo: document.body })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    await wrapper.get('.performance-button[aria-label="停用角色"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('确定停用「停用测试」吗？')
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(performanceRoleApi.updateStatus).toHaveBeenCalledWith(11, false)
    wrapper.unmount()
  })

  it('deletes an inactive assessment role through the confirm dialog', async () => {
    const custom = { id: 12, code: 'custom.w', name: '删除测试', description: '', role_type: 'ASSESSMENT', member_source: '在周期中导入', is_system: false, is_active: false, updated_at: '2026-10-20T00:00:00Z', function_permission_keys: [] }
    performanceRoleApi.list
      .mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [custom], total: 1, page: 1, page_size: 10 })
    const wrapper = mount(PerformanceRoleConfiguration, { global: { stubs }, attachTo: document.body })
    await flushPromises()
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    await flushPromises()
    await wrapper.get('.role-more-button').trigger('click')
    await wrapper.findAll('.dropdown-item').find(item => item.text().includes('删除'))!.trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('确定删除「删除测试」吗？')
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(performanceRoleApi.remove).toHaveBeenCalledWith(12)
    wrapper.unmount()
  })
})
