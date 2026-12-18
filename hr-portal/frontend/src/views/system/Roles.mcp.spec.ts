import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import Roles from './Roles.vue'

const roles = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn(), update: vi.fn(), create: vi.fn() }))
const hasOp = vi.hoisted(() => vi.fn())
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ hasOp }) }))
vi.mock('@/api/roles', () => ({
  rolesApi: roles,
  menusApi: { list: async () => [
    { id: 1, parent_id: null, code: 'people.app', label: '花名册' },
    { id: 2, parent_id: null, code: 'data.view', label: '数据查看' },
  ] },
}))
vi.mock('@/api/field_categories', () => ({
  fieldCategoriesApi: { list: async () => [], getRoleVisible: async () => [], setRoleVisible: async () => {} },
}))
vi.mock('@/api/identitySwitch', () => ({ identitySwitchApi: { capability: async () => ({ generation: 1, others_enabled: false }) } }))
vi.mock('@/components/system/AiCapabilityGrantEditor.vue', () => ({ default: { template: '<div />' } }))

const menu = { menu_id: 1, scope_dimension: 'org', can_view: true, can_export: false, can_create: false, can_update: false, can_delete: false }
const role = { id: 1, name: '甲组', is_active: true, ai_capability_ids: [], menus: [menu] }
enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllEnvs())
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubEnv('VITE_MCP_SANDBOX', '022-synthetic')
  hasOp.mockReturnValue(true)
  roles.list.mockResolvedValue({ items: [role], total: 1 })
  roles.get.mockResolvedValue({ ...role, mcp_access: false })
  roles.create.mockResolvedValue(role)
  roles.update.mockResolvedValue(role)
})

async function click(page: VueWrapper, text: string) {
  const button = page.findAll('button').find(b => b.text().trim() === text)
  expect(button, text).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}

async function render() {
  const page = mount(Roles, { global: { plugins: [ElementPlus], stubs: {
    'el-button': { template: '<button :disabled="disabled"><slot /></button>', props: ['disabled', 'loading'] },
  } } })
  await flushPromises()
  return page
}

function access(page: VueWrapper) {
  const label = page.findAll('label.ui-checkbox').find(l => l.text().includes('MCP 接入'))
  expect(label, '原矩阵内的独立 MCP 接入复选框').toBeDefined()
  return label!.get<HTMLInputElement>('input')
}

it('新建角色默认关闭，开启接入不会自动写入菜单或数据权限', async () => {
  const page = await render()
  await click(page, '新建角色')
  expect(access(page).element.checked).toBe(false)
  await page.get('input[type="text"]').setValue('合成角色')
  await access(page).setValue(true)
  await click(page, '保存')
  expect(roles.create).toHaveBeenCalledWith(expect.objectContaining({ mcp_access: true, menus: [], ai_capability_ids: [] }))
})

it('保存后重开按服务端值回显，开启和收回均不改原 V/E 及范围', async () => {
  const page = await render()
  for (const enabled of [true, false]) {
    roles.get.mockResolvedValueOnce({ ...role, mcp_access: !enabled })
    await click(page, '编辑')
    expect(access(page).element.checked).toBe(!enabled)
    await access(page).setValue(enabled)
    await click(page, '保存')
    expect(roles.update).toHaveBeenLastCalledWith(1, expect.objectContaining({ mcp_access: enabled, menus: [menu] }))
  }
})

it('普通装配隐藏接入资格，保存旧角色不发送该字段', async () => {
  vi.stubEnv('VITE_MCP_SANDBOX', '')
  roles.get.mockResolvedValue(role)
  const page = await render()
  await click(page, '编辑')
  expect(page.text()).not.toContain('MCP 接入')
  await click(page, '保存')
  expect(roles.update).toHaveBeenCalledOnce()
  expect(roles.update.mock.calls[0][1]).not.toHaveProperty('mcp_access')
})

it('没有角色 C/U 的用户不能通过接入配置编辑角色', async () => {
  hasOp.mockReturnValue(false)
  const page = await render()
  expect(page.text()).toContain(role.name)
  expect(page.text()).not.toMatch(/新建角色|编辑|MCP 接入/)
})
