import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import McpAccessDialog from './McpAccessDialog.vue'

const api = vi.hoisted(() => ({ grants: vi.fn(), revoke: vi.fn() }))
vi.mock('@/api/mcp', () => ({ mcpApi: api }))
enableAutoUnmount(afterEach)
const time = '2026-12-17T09:00:00+08:00'
const grants = ['A1', 'A2'].map(id => ({grant_id:id, client_name:id, scope:'hr.read', status:'active',
  confirmed_at:time, expires_at:'2026-12-17T11:00:00+08:00', last_used_at:null as string | null}))
async function open() {
  const page = mount(McpAccessDialog, {global:{plugins:[ElementPlus],stubs:{teleport:true}}})
  await flushPromises()
  return page
}
it('另一端使用后重开刷新，失去资格仍可单独撤销且保留另一个客户端', async () => {
  let eligible = true
  api.grants.mockImplementation(async () => ({eligible, address:eligible?'https://portal.test/mcp':null, grants:structuredClone(grants)}))
  const first = await open()
  expect(first.text()).toContain('https://portal.test/mcp')
  expect(first.text().match(/尚未使用/g)).toHaveLength(2)
  first.unmount()
  grants[1].last_used_at='2026-12-17T09:30:00+08:00'
  eligible=false
  const page = await open()
  const row = (id:string) => page.findAll('tbody tr').find(r=>r.text().includes(id))!
  expect(page.text()).not.toContain('https://portal.test/mcp')
  expect(row('A1').text()).toContain('尚未使用')
  expect(row('A2').text()).toContain('09:30')
  api.revoke.mockImplementation(async () => {grants[0].status='revoked'})
  await row('A1').get('button').trigger('click')
  await page.findAll('button').find(b=>b.text()==='确认撤销')!.trigger('click')
  await flushPromises()
  expect(api.revoke.mock.calls).toEqual([['A1']])
  expect(row('A1').text()).toContain('已撤销')
  expect(row('A1').find('button').exists()).toBe(false)
  expect(row('A2').text()).toMatch(/有效.*09:30.*撤销/)
})
