import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PerformanceRoleCreate from './PerformanceRoleCreate.vue'

const performanceRoleApi = vi.hoisted(() => ({ create: vi.fn(), get: vi.fn(), update: vi.fn() }))
const getAccessContext = vi.hoisted(() => vi.fn())
vi.mock('@/api/performance', () => ({ performanceRoleApi, performanceApi: { getAccessContext } }))

const routerPush = vi.hoisted(() => vi.fn())
const routeParams = vi.hoisted(() => ({ value: {} as Record<string, string> }))
const routeQuery = vi.hoisted(() => ({ value: {} as Record<string, string> }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerPush }),
  useRoute: () => ({ params: routeParams.value, query: routeQuery.value }),
}))

const stubs = {
  UiPageHeader: {
    props: ['title'],
    emits: ['back'],
    template: '<header class="page-header"><span>{{ title }}</span><button class="back" @click="$emit(\'back\')">返回</button><slot name="actions" /></header>',
  },
  PerformancePermissionButton: {
    props: ['allowed'],
    emits: ['click'],
    template: '<button v-if="allowed" class="save" @click="$emit(\'click\')"><slot /></button>',
  },
}

describe('PerformanceRoleCreate', () => {
  beforeEach(() => {
    getAccessContext.mockResolvedValue({ permission_codes: ['performance.authorization.manage'] })
    routerPush.mockReset()
    performanceRoleApi.create.mockReset()
    performanceRoleApi.get.mockReset()
    performanceRoleApi.update.mockReset()
    routeParams.value = {}
    routeQuery.value = {}
  })

  it('没有绩效授权管理权限时隐藏保存角色', async () => {
    getAccessContext.mockResolvedValueOnce({ permission_codes: ['performance.projects.manage'] })
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
    await flushPromises()
    expect(wrapper.find('.save').exists()).toBe(false)
  })

  it('renders the public header and empty configuration shell', async () => {
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
    await flushPromises()

    expect(wrapper.find('.page-header').text()).toContain('新建角色')
    expect(wrapper.find('.save').text()).toBe('保存')
    expect(wrapper.find('[aria-label="角色名称"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="角色描述"]').exists()).toBe(true)
    expect(wrapper.get('.role-form-card').classes()).toContain('ui-surface')
    expect(wrapper.get('#performance-role-name').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#performance-role-description').attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('.role-form-card .ui-tag').map(tag => tag.text())).toEqual(['中文', '中文'])
    expect(wrapper.get('#performance-role-description').classes()).toContain('native-textarea--tall')
  })

  it('returns to the role list from the public header', async () => {
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })

    await wrapper.get('.back').trigger('click')

    expect(routerPush).toHaveBeenCalledWith({ name: 'PerformancePermissionRoles' })
  })

  it('returns to the same detail tab and list page after saving an edit', async () => {
    routeParams.value = { roleId: '11' }
    routeQuery.value = { returnTo: 'detail', tab: 'authorization', listPage: '3', listPageSize: '20' }
    performanceRoleApi.get.mockResolvedValue({ id: 11, name: '管理角色', is_system: false, function_permission_keys: [] })
    performanceRoleApi.update.mockResolvedValue({ id: 11 })
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
    await flushPromises()
    await wrapper.get('.save').trigger('click')
    await flushPromises()
    expect(performanceRoleApi.update).toHaveBeenCalledWith(11, expect.objectContaining({ name: '管理角色' }))
    expect(routerPush).toHaveBeenCalledWith({ name: 'PerformancePermissionRoleDetail', params: { roleId: 11 }, query: { tab: 'authorization', listPage: '3', listPageSize: '20' } })
    wrapper.unmount()
  })

  it('saves the selected function permission keys with the role', async () => {
    performanceRoleApi.create.mockResolvedValue({ id: 10, name: '校准人', description: null, is_system: false, is_active: true, updated_at: '2026-09-23T00:00:00Z', function_permission_keys: [] })
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })

    await wrapper.get('#performance-role-name').setValue('校准人')
    await wrapper.findAll('input[type="checkbox"]')[0].setValue(true)
    await wrapper.get('.save').trigger('click')
    await flushPromises()

    const payload = performanceRoleApi.create.mock.calls[0][0]
    expect(payload.function_permission_keys).toContain('performance.backend.cycles-projects')
  })

  it.each(['performance.admin', 'performance.project_admin', 'performance.hrbp', 'custom.admin'])(
    'reads, saves, reopens and revokes task authorization permissions for %s', async code => {
      routeParams.value = { roleId: '11' }
      const evaluationKey = 'performance.frontend.authorize-evaluation-tasks'
      const calibrationKey = 'performance.frontend.authorize-calibration-tasks'
      const storedRole = {
        id: 11, code, name: '管理角色', description: '已保存描述',
        role_type: 'MANAGEMENT', member_source: null, is_system: !code.startsWith('custom.'),
        is_active: true, updated_at: '2026-09-23T00:00:00Z',
        function_permission_keys: ['performance.frontend.progress'],
      }
      performanceRoleApi.get.mockImplementation(async () => ({ ...storedRole, function_permission_keys: [...storedRole.function_permission_keys] }))
      performanceRoleApi.update.mockImplementation(async (_id, payload) => {
        Object.assign(storedRole, payload)
        return storedRole
      })
      const checkbox = (wrapper: ReturnType<typeof mount>, label: string) => wrapper.findAll('label')
        .find(item => item.text() === label)!.get('input[type="checkbox"]')
      let wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
      await flushPromises()
      expect((checkbox(wrapper, '周期与项目').element as HTMLInputElement).disabled).toBe(storedRole.is_system)
      expect((wrapper.get('#performance-role-name').element as HTMLInputElement).disabled).toBe(storedRole.is_system)

      for (const label of ['评估任务授权/转交', '校准任务授权']) {
        expect((checkbox(wrapper, label).element as HTMLInputElement).checked).toBe(false)
        expect(checkbox(wrapper, label).attributes('disabled')).toBeUndefined()
        await checkbox(wrapper, label).setValue(true)
      }
      await wrapper.get('.save').trigger('click')
      await flushPromises()
      expect(performanceRoleApi.update).toHaveBeenLastCalledWith(11, expect.objectContaining({
        function_permission_keys: ['performance.frontend.progress', evaluationKey, calibrationKey],
      }))
      wrapper.unmount()

      wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
      await flushPromises()
      for (const label of ['评估任务授权/转交', '校准任务授权']) {
        expect((checkbox(wrapper, label).element as HTMLInputElement).checked).toBe(true)
        await checkbox(wrapper, label).setValue(false)
      }
      await wrapper.get('.save').trigger('click')
      await flushPromises()
      expect(storedRole.function_permission_keys).toEqual(['performance.frontend.progress'])
      wrapper.unmount()

      wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
      await flushPromises()
      expect((checkbox(wrapper, '评估任务授权/转交').element as HTMLInputElement).checked).toBe(false)
      expect((checkbox(wrapper, '校准任务授权').element as HTMLInputElement).checked).toBe(false)
      wrapper.unmount()
    },
  )

  it('locks system role fields and preserves checked, unchecked and mixed tree states', async () => {
    routeParams.value = { roleId: '11' }
    performanceRoleApi.get.mockResolvedValue({
      id: 11,
      code: 'performance.hrbp',
      name: 'HRBP',
      description: '可以查看部门以及部门下的员工信息',
      role_type: 'MANAGEMENT',
      member_source: null,
      is_system: true,
      is_active: true,
      updated_at: '2026-09-23T00:00:00Z',
      function_permission_keys: ['performance.backend.cycles-projects'],
    })
    const wrapper = mount(PerformanceRoleCreate, { global: { stubs } })
    await flushPromises()

    expect(wrapper.find('.page-header').text()).toContain('编辑角色')
    expect(wrapper.get('#performance-role-name').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.feishu-input-wrap').attributes('aria-disabled')).toBe('true')
    expect((wrapper.get('#performance-role-name').element as HTMLInputElement).value).toBe('HRBP')
    expect(wrapper.get('#performance-role-description').attributes('disabled')).toBeDefined()
    expect((wrapper.get('#performance-role-description').element as HTMLTextAreaElement).value).toBe('可以查看部门以及部门下的员工信息')
    expect(wrapper.get('.textarea-suffix .count').classes()).toContain('ui-tag--muted')
    const disabledCheckboxes = wrapper.findAll<HTMLInputElement>('input[type="checkbox"]:disabled')
    expect(disabledCheckboxes.some(input => input.element.checked)).toBe(true)
    expect(disabledCheckboxes.some(input => !input.element.checked && !input.element.indeterminate)).toBe(true)
    expect(disabledCheckboxes.some(input => input.element.indeterminate)).toBe(true)
    expect(wrapper.find('.permission-node--disabled .ui-checkbox--compact').exists()).toBe(true)
    await wrapper.get('button[aria-label="收起绩效后台"]').trigger('click')
    expect(wrapper.get('button[aria-label="展开绩效后台"]').attributes('aria-expanded')).toBe('false')
    routeParams.value = {}
  })
})
