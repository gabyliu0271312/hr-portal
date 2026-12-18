import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import Default from './Default.vue'

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }))
const route = vi.hoisted(() => ({ path: '/', meta: {}, query: {} as Record<string, string> }))
vi.mock('@/api/client', () => ({ api }))
vi.mock('@/api/auth', () => ({ authApi: {} }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ user: { display_name: '甲' }, roles: ['甲组'], menus: [], topMenus: [] }) }))
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({ replace: vi.fn() }) }))
vi.mock('@/components/GlobalAiAssistant.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/app-switcher/AppSwitcher.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/app-switcher/AppBrand.vue', () => ({ default: { template: '<div />' } }))

const address = 'https://portal.test/mcp'
const endpoint = '/me/mcp/grants'
const request = '/me/mcp/requests/s1-request'
const grant = {
  grant_id: 's1-grant', client_name: '合成客户端', scope: 'hr.read', status: 'active',
  confirmed_at: '2026-12-17T09:00:00+08:00', expires_at: '2026-12-17T11:00:00+08:00', last_used_at: '2026-12-17T09:31:00+08:00',
}
const list = { eligible: true, address, grants: [grant] }
const pending = { client_name: grant.client_name, display_name: '甲', resource: address, scope: grant.scope, csrf: 's1-nonce' }

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllEnvs())
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubEnv('VITE_MCP_SANDBOX', '022-synthetic')
  route.query = {}
  api.get.mockImplementation(async url => {
    if (url === endpoint) return { data: list }
    if (url === request) return { data: pending }
    throw Error('unexpected request')
  })
})

async function render() {
  const page = mount(Default, { global: { plugins: [ElementPlus], stubs: {
    RouterView: true, UiPersonAvatar: true, teleport: true,
    ElDropdown: { name: 'AccountMenu', template: '<div><slot /><slot name="dropdown" /></div>', emits: ['command'] },
    ElDropdownMenu: { template: '<div><slot /></div>' },
    ElDropdownItem: { template: '<button :data-cmd="command"><slot /></button>', props: ['command'] },
  } } })
  await flushPromises()
  return page
}

async function settings() {
  const page = await render()
  const entry = page.findAll('button[data-cmd]').find(b => b.text() === '个人设置')
  expect(entry, '账号菜单中的个人设置').toBeDefined()
  page.getComponent({ name: 'AccountMenu' }).vm.$emit('command', entry!.attributes('data-cmd'))
  await flushPromises()
  expect(api.get.mock.calls.map(([url]) => url)).toContain(endpoint)
  return page
}

async function click(page: VueWrapper, text: RegExp) {
  const button = page.findAll('[role="dialog"] button').find(b => text.test(b.text().trim()))
  expect(button, String(text)).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}

it('非验收装配即使带请求参数也不展示入口、不请求授权', async () => {
  vi.stubEnv('VITE_MCP_SANDBOX', '')
  route.query = { mcp_request: 's1-request' }
  const page = await render()
  expect(page.text()).not.toMatch(/个人设置|MCP 接入/)
  expect(api.get).not.toHaveBeenCalled()
  expect(api.post).not.toHaveBeenCalled()
})

it('个人设置显示地址、接入指引、风险、本人授权与最近使用时间', async () => {
  const page = await settings()
  const text = page.get('[role="dialog"]').text()
  for (const item of ['MCP 接入', address, grant.client_name, grant.scope, '最近使用', '09:31', '确认时间', '到期', '状态']) expect(text).toContain(item)
  expect(text).toMatch(/连接|添加.*服务/)
  for (const item of ['合成', '模型', '留存', '训练', '复制', '转发']) expect(text).toContain(item)
  expect(text).toMatch(/撤销.*(无法|不能|不可).*收回/)
})

it('资格失效时不展示地址，仍能撤销；取消不请求，确认成功才刷新', async () => {
  api.get.mockResolvedValueOnce({ data: { ...list, eligible: false, address: null } })
  const page = await settings()
  expect(page.text()).not.toContain(address)
  expect(page.text()).toMatch(/无.*资格|未获.*接入|无权|不可.*连接/)
  await click(page, /^撤销(授权)?$/)
  await click(page, /^取消$/)
  expect(api.delete).not.toHaveBeenCalled()
  expect(page.text()).toContain(grant.client_name)
  api.delete.mockResolvedValueOnce({ status: 204 })
  api.get.mockResolvedValueOnce({ data: { eligible: false, address: null, grants: [] } })
  await click(page, /^撤销(授权)?$/)
  await click(page, /^确认撤销/)
  expect(api.delete.mock.calls.map(([url]) => url)).toEqual([`${endpoint}/${grant.grant_id}`])
  expect(api.get.mock.calls.map(([url]) => url)).toEqual([endpoint, endpoint])
  expect(page.text()).not.toContain(grant.client_name)
})

it('撤销失败保留原授权和可重试操作', async () => {
  const page = await settings()
  api.delete.mockRejectedValueOnce(new Error('failure'))
  await click(page, /^撤销(授权)?$/)
  await click(page, /^确认撤销/)
  expect(api.delete).toHaveBeenCalledOnce()
  expect(page.text()).toContain(grant.client_name)
  expect(page.text()).toMatch(/撤销|重试/)
  expect(api.get).toHaveBeenCalledOnce()
})

it.each([true, false])('本人确认或取消仅提交绑定的挑战，approve=%s', async approve => {
  route.query = { mcp_request: 's1-request' }
  api.post.mockResolvedValueOnce({ data: { redirect_uri: '#callback' } })
  const page = await render()
  expect(api.get.mock.calls.map(([url]) => url)).toContain(request)
  const text = page.get('[role="dialog"]').text()
  for (const value of [pending.display_name, pending.client_name, address, pending.scope, '只读', '合成', '撤销']) expect(text).toContain(value)
  expect(api.post).not.toHaveBeenCalled()
  await click(page, approve ? /同意|确认授权/ : /^取消/)
  expect(api.post).toHaveBeenCalledOnce()
  expect(api.post.mock.calls[0].slice(0, 2)).toEqual([request, { approve, csrf: pending.csrf }])
})

it('请求已失效时不提供同意按钮，不回显上游原文', async () => {
  route.query = { mcp_request: 's1-request' }
  api.get.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'HIDDEN-S1' } } })
  const page = await render()
  expect(api.get.mock.calls.map(([url]) => url)).toContain(request)
  expect(page.text()).toMatch(/失效|不可用|无权|无法|拒绝/)
  expect(page.text()).not.toContain('HIDDEN-S1')
  expect(page.findAll('button').some(button => /同意|确认授权/.test(button.text()))).toBe(false)
  expect(api.post).not.toHaveBeenCalled()
})
