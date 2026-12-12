import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import PerformanceAuthorizationConfiguration from './PerformanceAuthorizationConfiguration.vue'
import PerformanceAuthorizationRuleSummary from '@/components/performance/PerformanceAuthorizationRuleSummary.vue'
import PerformanceCreateButton from '@/components/performance/PerformanceCreateButton.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import pageSource from './PerformanceAuthorizationConfiguration.vue?raw'
import routerSource from '@/router/index.ts?raw'

const userApi = vi.hoisted(() => ({ list: vi.fn(), exportAll: vi.fn(), revoke: vi.fn() }))
const ruleApi = vi.hoisted(() => ({ list: vi.fn(), options: vi.fn(), exportAll: vi.fn(), remove: vi.fn() }))
vi.mock('@/api/performance', () => ({ performanceUserAuthorizationApi: userApi, performanceAuthRuleApi: ruleApi }))
const messages = vi.hoisted(() => ({ info: vi.fn(), success: vi.fn(), error: vi.fn() }))
vi.mock('element-plus', async (importOriginal) => ({ ...await importOriginal<typeof import('element-plus')>(), ElMessage: messages }))

function mountPage() {
  const emptyView = { template: '<div />' }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: emptyView },
    { path: '/role/:roleId', name: 'PerformancePermissionRoleDetail', component: emptyView },
  ] })
  return mount(PerformanceAuthorizationConfiguration, {
    global: { plugins: [router], stubs: {
      PerformanceManagementTable: { props: ['rows', 'columns', 'emptyText', 'loadingText', 'loading', 'total'], template: '<div class="management-table"><div v-for="column in columns" :key="column.key" class="column">{{ column.label }}</div><div v-for="row in rows" :key="row.subjectKey || row.id || row.user_id"><template v-for="column in columns" :key="column.key"><slot name="cell" :row="row" :column="column" /></template></div><slot v-if="loading || !rows.length" name="empty" :loading="loading" :text="loading ? loadingText : emptyText" /></div>' },
      PerformancePermissionButton: { props: ['ariaLabel'], emits: ['click'], template: '<button :aria-label="ariaLabel" @click="$emit(\'click\')"><slot /></button>' },
      PerformanceAuthorizationDialog: { props: ['modelValue', 'mode', 'authorization', 'rule'], emits: ['update:modelValue', 'saved'], template: '<div v-if="modelValue" role="dialog">{{ mode }}</div>' },
      PerformanceConfirmDialog: { props: ['modelValue'], emits: ['update:modelValue', 'confirm'], template: '<div v-if="modelValue" role="alertdialog"><button class="confirm" @click="$emit(\'confirm\')">确认</button></div>' },
      MetricTemplateEmptyIllustration: { template: '<svg class="empty-illustration" />' },
    } },
  })
}
function labels(wrapper: ReturnType<typeof mountPage>) { return wrapper.findAll('.column').map(column => column.element.firstChild?.textContent?.trim()) }

describe('PerformanceAuthorizationConfiguration', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    userApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    userApi.revoke.mockResolvedValue(undefined)
    ruleApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    ruleApi.options.mockResolvedValue({ fields: [], people: [], organization_tree: [] })
    ruleApi.remove.mockResolvedValue(undefined)
  })

  it('loads user authorizations and keeps the shared table contract', async () => {
    const wrapper = mountPage()
    await flushPromises()
    expect(userApi.list).toHaveBeenCalledWith('', 1, 10)
    expect(wrapper.get('h1').text()).toBe('授权配置')
    expect(labels(wrapper)).toEqual(['选择用户', '授权角色', '更新人', '最近更新时间', '操作'])
    expect(wrapper.findComponent(PerformanceManagementTable).props('rows')).toEqual([])
    expect(wrapper.text()).toContain('暂无用户授权')
  })

  it('reserves the empty illustration space only during the first request', async () => {
    const empty = { items: [], total: 0, page: 1, page_size: 10 }
    let finish = () => {}
    userApi.list.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve(empty) }))
    const wrapper = mountPage()
    const surface = wrapper.get('.authorization-surface').element
    expect(wrapper.get('.authorization-empty--initial-loading').text()).toBe('正在加载授权配置')
    expect(wrapper.find('.empty-illustration').exists()).toBe(true)

    finish()
    await flushPromises()
    expect(wrapper.get('.authorization-surface').element).toBe(surface)
    expect(wrapper.find('.authorization-empty--initial-loading').exists()).toBe(false)
    expect(wrapper.get('.authorization-empty').text()).toBe('暂无用户授权')
    expect(wrapper.find('.empty-illustration').exists()).toBe(true)

    userApi.list.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve(empty) }))
    wrapper.getComponent(PerformanceListToolbar).vm.$emit('update:keyword', '管理员')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.authorization-empty').text()).toBe('正在加载授权配置')
    expect(wrapper.find('.authorization-empty--initial-loading').exists()).toBe(false)
    expect(wrapper.find('.empty-illustration').exists()).toBe(false)
    finish()
    await flushPromises()
    wrapper.unmount()
  })

  it('switches to rule authorization and loads the real rule list', async () => {
    const rule = { id: 5, role_id: 11, role_name: '测试管理角色', or_scope: [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }], updated_at: '2026-11-04T00:00:00Z', updated_by: '管理员' }
    ruleApi.list.mockResolvedValue({ items: [rule], total: 1, page: 1, page_size: 10 })
    ruleApi.options.mockRejectedValueOnce({ response: { status: 403 } })
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('[role="tab"]')[1].trigger('click')
    await flushPromises()
    expect(ruleApi.list).toHaveBeenCalledWith('', 1, 10)
    expect(wrapper.findComponent(PerformanceCreateButton).props('label')).toBe('添加规则')
    expect(labels(wrapper)).toEqual(['用户范围', '授权角色', '更新人', '最近更新时间', '操作'])
    expect(wrapper.getComponent(PerformanceAuthorizationRuleSummary).text()).toContain('研发')
    const link = wrapper.get('a.authorization-role-link')
    expect(link.text()).toBe('测试管理角色')
    expect(link.attributes('href')).toBe('/role/11')
    await link.trigger('click')
    await flushPromises()
    expect(wrapper.vm.$router.currentRoute.value).toMatchObject({ name: 'PerformancePermissionRoleDetail', params: { roleId: '11' }, query: {} })
    expect(wrapper.find('[aria-label="删除规则"]').exists()).toBe(true)
    expect(ruleApi.options).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('renders the direct user and updater as tags, and each role as its own link', async () => {
    userApi.list.mockResolvedValue({ total: 1, items: [{ user_id: 8, display_name: '测试员工', employee_no: 'E8', updated_by: '测试更新人', roles: [{ id: 11, name: '角色一' }, { id: 12, name: '角色二' }] }] })
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.findAll('.member-identity.is-tag').map(tag => tag.text())).toEqual(['测试员工', '测试更新人'])
    expect(wrapper.findAll('a.authorization-role-link').map(link => [link.text(), link.attributes('href')])).toEqual([['角色一', '/role/11'], ['角色二', '/role/12']])
    await wrapper.findAll('a.authorization-role-link')[1].trigger('click')
    await flushPromises()
    expect(wrapper.vm.$router.currentRoute.value).toMatchObject({ name: 'PerformancePermissionRoleDetail', params: { roleId: '12' }, query: {} })
    expect(ruleApi.options).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('distinguishes a legacy Portal grant from the employee grant even when the IDs match', async () => {
    const base = { user_id: 8, display_name: '测试员工', employee_no: 'E8', updated_by: '测试更新人', roles: [{ id: 11, name: '角色一' }] }
    userApi.list.mockResolvedValue({ total: 2, items: [{ ...base, subject_type: 'EMPLOYEE', avatar_url: '/avatar/employee' }, { ...base, subject_type: 'PORTAL_USER', avatar_url: '/avatar/portal' }] })
    const wrapper = mountPage()
    await flushPromises()
    const rows = wrapper.getComponent(PerformanceManagementTable).props('rows')
    expect(rows).toEqual([expect.objectContaining({ subjectKey: 'EMPLOYEE:8' }), expect.objectContaining({ subjectKey: 'PORTAL_USER:8' })])
    const identities = wrapper.findAll('.member-identity.is-tag')
    expect(identities.map(tag => tag.element.querySelector('img')?.getAttribute('src'))).toEqual(['/avatar/employee', undefined, '/avatar/portal', undefined])
    expect(wrapper.text()).toContain('测试员工（旧 Portal 授权）')
    await wrapper.findAll('[aria-label="撤销授权"]')[0].trigger('click')
    await wrapper.get('.confirm').trigger('click')
    expect(userApi.revoke).toHaveBeenCalledWith(8, 'EMPLOYEE')
    wrapper.unmount()
  })

  it('opens the real user dialog and keeps tab searches separate', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findComponent(PerformanceCreateButton).trigger('click')
    expect(wrapper.get('[role="dialog"]').text()).toContain('users')
    wrapper.findComponent(PerformanceListToolbar).vm.$emit('update:keyword', '管理员')
    await wrapper.vm.$nextTick()
    await wrapper.findAll('[role="tab"]')[1].trigger('click')
    expect(wrapper.findComponent(PerformanceListToolbar).props('keyword')).toBe('')
  })

  it('shows load failure and retries instead of treating it as empty', async () => {
    userApi.list.mockRejectedValueOnce({ response: { data: { detail: '无权读取授权' } } })
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('无权读取授权')
    userApi.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(userApi.list).toHaveBeenCalledTimes(2)
  })

  it('confirms revocation and reloads the list', async () => {
    const row = { user_id: 8, display_name: '员工', login_name: 'u8', employee_no: 'E8', role_ids: [11], roles: [{ id: 11, name: '任务管理员', function_permission_keys: [] }], updated_at: '2026-11-04T00:00:00Z' }
    userApi.list.mockResolvedValue({ items: [row], total: 1, page: 1, page_size: 10 })
    const wrapper = mountPage()
    await flushPromises()
    const table = wrapper.findComponent(PerformanceManagementTable)
    table.findAllComponents({ name: 'PerformancePermissionButton' })
    expect(pageSource).toContain('performanceUserAuthorizationApi.revoke')
    expect(pageSource).toContain('PerformanceConfirmDialog')
    expect(routerSource).toContain("import('@/views/performance/PerformanceAuthorizationConfiguration.vue')")
  })

  it('exports all authorizations through the full-result API with the current search', async () => {
    const all = Array.from({ length: 151 }, (_, index) => ({ user_id: index + 1, display_name: `员工${index}`, employee_no: `E${index}`, roles: [{ name: '管理员' }], updated_at: '2026-11-04T00:00:00Z' }))
    userApi.exportAll.mockResolvedValue({ items: all, total: all.length })
    const wrapper = mountPage()
    await flushPromises()
    wrapper.getComponent(PerformanceListToolbar).vm.$emit('update:keyword', '管理员')
    await flushPromises()
    const loadRows = wrapper.getComponent({ name: 'PerformanceExportButton' }).props('loadRows') as () => Promise<string[][]>
    const rows = await loadRows()
    expect(rows).toHaveLength(152)
    expect(rows.at(-1)?.[0]).toBe('员工150（E150）')
    expect(userApi.exportAll).toHaveBeenCalledWith('管理员')
    userApi.exportAll.mockRejectedValueOnce(new Error('denied'))
    await expect(loadRows()).rejects.toThrow('denied')
    wrapper.unmount()
  })

  it('shows the empty illustration on the rule tab and exports real rule rows', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('[role="tab"]')[1].trigger('click')
    await flushPromises()
    expect(wrapper.find('.empty-illustration').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'PerformanceExportButton' }).exists()).toBe(true)
    const rule = { id: 1, role_id: 11, role_name: '测试管理角色', or_scope: [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }], updated_at: '2026-11-04T00:00:00Z', updated_by: '管理员' }
    ruleApi.exportAll.mockResolvedValue({ items: [rule], total: 1 })
    const loadRows = wrapper.getComponent({ name: 'PerformanceExportButton' }).props('loadRows') as () => Promise<string[][]>
    const rows = await loadRows()
    expect(ruleApi.exportAll).toHaveBeenCalledWith('')
    expect(rows).toHaveLength(2)
    expect(rows[1][1]).toBe('测试管理角色')
    expect(pageSource).not.toMatch(/#[\da-fA-F]{3,8}\b|rgba?\(/)
  })

  it('shows the full rule on hover and focus only when the inline rule is incomplete', async () => {
    let available = 190
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => available)
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const width = this.classList.contains('auth-rule-summary__more') ? 18 : this.classList.contains('auth-rule-summary__prefix') ? 70 : 80
      return new DOMRect(0, 0, width, 24)
    })
    const scope = [{ conditions: [{ field: 'employee' as const, operator: 'include' as const, values: ['E8', 'E9'] }] }]
    const options = { fields: new Map(), departments: new Map(), people: new Map([['E8', { value: 'E8', label: '员工甲（E8）' }], ['E9', { value: 'E9', label: '员工乙（E9）' }]]) }
    const wrapper = mount(PerformanceAuthorizationRuleSummary, { props: { scope, options }, attachTo: document.body })
    try {
      await flushPromises()
      const row = wrapper.get('.auth-rule-summary__row:not(.auth-rule-summary__measure)')
      expect(row.text()).toContain('员工甲')
      expect(row.text()).not.toContain('员工乙')
      const button = row.get('button')
      expect(button.text()).toBe('...')
      await button.trigger('mouseenter')
      const tooltip = document.getElementById(button.attributes('aria-describedby') ?? '')
      expect(tooltip?.textContent).toContain('员工乙')
      await button.trigger('keydown.esc')
      expect(document.querySelector('.authorization-rule-popover')).toBeNull()
      await button.trigger('focus')
      expect(document.querySelector('.authorization-rule-popover')?.textContent).toContain('员工乙')
      available = 320
      await wrapper.setProps({ scope: [{ conditions: [...scope[0].conditions] }] })
      expect(row.text()).toContain('员工乙')
      expect(row.find('button').exists()).toBe(false)
      expect(document.querySelector('.authorization-rule-popover')).toBeNull()
    } finally {
      wrapper.unmount()
      width.mockRestore()
      rect.mockRestore()
    }
  })

  it('deletes a rule after confirmation and reloads', async () => {
    const rule = { id: 5, role_id: 11, role_name: '测试管理角色', or_scope: [{ conditions: [{ field: 'department', operator: 'include', values: ['研发'] }] }], updated_at: '2026-11-04T00:00:00Z' }
    ruleApi.list.mockResolvedValue({ items: [rule], total: 1, page: 1, page_size: 10 })
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.findAll('[role="tab"]')[1].trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="删除规则"]').trigger('click')
    expect(ruleApi.remove).not.toHaveBeenCalled()
    await wrapper.get('.confirm').trigger('click')
    await flushPromises()
    expect(ruleApi.remove).toHaveBeenCalledWith(5)
    expect(ruleApi.list).toHaveBeenCalledTimes(2)
  })
})
