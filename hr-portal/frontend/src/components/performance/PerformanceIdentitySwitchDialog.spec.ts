import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import PerformanceIdentitySwitchDialog from './PerformanceIdentitySwitchDialog.vue'
import { clearEmployeeSwitch, employeeSwitchTransitioning, employeeSwitchNotice, employeeSwitchSession, setEmployeeSwitch } from '@/stores/identitySwitch'

const mocks = vi.hoisted(() => ({ people: vi.fn(), favorites: vi.fn(), addFavorite: vi.fn(), removeFavorite: vi.fn(), capability: vi.fn(), create: vi.fn(), end: vi.fn(), replace: vi.fn() }))
vi.mock('@/api/identitySwitch', () => ({ identitySwitchApi: mocks }))
vi.mock('vue-router', () => ({ useRouter: () => ({ replace: mocks.replace }) }))

const saved = { employee_no: 'E-NO-PORTAL', display_name: 'Employee', organization_label: '研发部' }
const searchInput = 'input[role="combobox"]'

function mountDialog(stubTeleport = true) {
  return mount(PerformanceIdentitySwitchDialog, { attachTo: document.body, props: { modelValue: true }, global: { plugins: [ElementPlus], stubs: { Teleport: stubTeleport } } })
}

describe('performance employee switch dialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearEmployeeSwitch()
    mocks.favorites.mockResolvedValue([])
    mocks.people.mockResolvedValue({ items: [saved], total: 1 })
    mocks.addFavorite.mockResolvedValue(saved)
    mocks.removeFavorite.mockResolvedValue(undefined)
    mocks.capability.mockResolvedValue({ generation: 7, can_switch: true })
    mocks.create.mockResolvedValue({ session_id: 's', session_token: 'secret', expires_at: '2099-01-01', mode: 'TARGET_POLICY', effective_identity: saved })
    mocks.replace.mockResolvedValue(undefined)
  })

  it.each([true, false])('holds the page transition until session creation finishes (success=%s)', async succeeds => {
    let resolve!: (value: unknown) => void
    let reject!: (error: Error) => void
    mocks.create.mockImplementationOnce(() => new Promise((done, fail) => { resolve = done; reject = fail }))
    mocks.favorites.mockResolvedValue([saved])
    const wrapper = mountDialog()
    await flushPromises()
    await wrapper.get('.favorite-person').trigger('click')
    await flushPromises()
    expect(employeeSwitchTransitioning.value).toBe(true)
    expect(mocks.replace).not.toHaveBeenCalled()
    if (succeeds) resolve({ session_id: 's', session_token: 'secret', expires_at: '2099-01-01', mode: 'TARGET_POLICY', effective_identity: saved })
    else reject(new Error('creation failed'))
    await flushPromises()
    expect(employeeSwitchTransitioning.value).toBe(false)
    if (succeeds) expect(employeeSwitchSession.value?.session_id).toBe('s')
    else expect(employeeSwitchSession.value).toBeNull()
    wrapper.unmount()
  })

  it('switches to a saved person by clicking it, without creating a Portal account or assigning a role', async () => {
    mocks.favorites.mockResolvedValue([saved])
    const wrapper = mountDialog()
    await flushPromises()
    expect(wrapper.get('.performance-dialog__header').text()).toContain('切换绩效用户')
    await wrapper.get('.favorite-person').trigger('click')
    await flushPromises()
    expect(mocks.create).toHaveBeenCalledWith('E-NO-PORTAL', 7)
    expect(employeeSwitchSession.value?.effective_identity.employee_no).toBe('E-NO-PORTAL')
    expect(mocks.replace).toHaveBeenCalledWith('/performance/workbench')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it('only searches after typing, then saves the selected candidate as a switch entry', async () => {
    const wrapper = mountDialog(false)
    const dom = new DOMWrapper(document.body)
    try {
      await flushPromises()
      expect(mocks.people).not.toHaveBeenCalled()
      expect(dom.find(searchInput).exists()).toBe(false)
      await dom.findAll('button').find(button => button.text() === '+添加用户')!.trigger('click')
      dom.get<HTMLInputElement>(searchInput).element.focus()
      await dom.get(searchInput).setValue('  ')
      expect(dom.get(searchInput).attributes('aria-expanded')).toBe('false')
      expect(mocks.people).not.toHaveBeenCalled()
      await dom.get(searchInput).setValue(' Employee ')
      expect(dom.get(searchInput).attributes('aria-expanded')).toBe('true')
      await vi.waitFor(() => expect(dom.get('[role="option"]').text()).toContain('Employee'))
      expect(mocks.people.mock.calls).toEqual([['Employee', 1]])
      await dom.get('[role="option"]').trigger('click')
      await flushPromises()
      expect(mocks.addFavorite).toHaveBeenCalledWith('E-NO-PORTAL')
      expect(dom.find(searchInput).exists()).toBe(false)
      expect(dom.get('.favorite-person').text()).toContain('Employee')
      await dom.get('.favorite-person').trigger('click')
      await flushPromises()
      expect(mocks.create).toHaveBeenCalledWith('E-NO-PORTAL', 7)
    } finally { wrapper.unmount() }
  })

  it('ignores a response after closing the candidate list and supports the same search again', async () => {
    let resolve!: (value: { items: typeof saved[]; total: number }) => void
    mocks.people.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const wrapper = mountDialog(false)
    const dom = new DOMWrapper(document.body)
    try {
      await dom.findAll('button').find(button => button.text() === '+添加用户')!.trigger('click')
      dom.get<HTMLInputElement>(searchInput).element.focus()
      await dom.get(searchInput).setValue('Employee')
      await vi.waitFor(() => expect(mocks.people).toHaveBeenCalledTimes(1))
      await dom.get(searchInput).trigger('keydown', { key: 'Escape' })
      resolve({ items: [{ ...saved, display_name: 'Old result' }], total: 1 })
      await flushPromises()
      expect(dom.find('[role="option"]').exists()).toBe(false)
      await dom.get(searchInput).setValue('Employee')
      await vi.waitFor(() => expect(dom.get('[role="option"]').text()).toContain('Employee'))
      expect(mocks.people).toHaveBeenCalledTimes(2)
    } finally { wrapper.unmount() }
  })

  it('removes a saved person without switching', async () => {
    mocks.favorites.mockResolvedValue([saved])
    const wrapper = mountDialog()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '删除')!.trigger('click')
    await flushPromises()
    expect(mocks.removeFavorite).toHaveBeenCalledWith('E-NO-PORTAL')
    expect(wrapper.find('.favorite-person').exists()).toBe(false)
    expect(mocks.create).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('creates a fresh session after expiry without refresh or reactivation', async () => {
    mocks.favorites.mockResolvedValue([saved])
    clearEmployeeSwitch('身份切换已到期，请恢复本人')
    const wrapper = mountDialog()
    await flushPromises()
    await wrapper.get('.favorite-person').trigger('click')
    await flushPromises()
    expect(mocks.create).toHaveBeenCalledWith('E-NO-PORTAL', 7)
    expect(mocks.end).not.toHaveBeenCalled()
    expect(employeeSwitchSession.value?.session_token).toBe('secret')
    expect(employeeSwitchNotice.value).toBe('')
    wrapper.unmount()
  })

  it('ends the previous session before switching to another employee', async () => {
    setEmployeeSwitch({ session_id: 'expired', session_token: 'expired-secret', expires_at: '2000-01-01', mode: 'TARGET_POLICY', effective_identity: { employee_no: 'old', display_name: 'Old employee' } })
    mocks.end.mockResolvedValue(undefined)
    mocks.favorites.mockResolvedValue([saved])
    const wrapper = mountDialog()
    await flushPromises()
    await wrapper.get('.favorite-person').trigger('click')
    await flushPromises()
    expect(mocks.end).toHaveBeenCalledWith('expired')
    expect(mocks.end.mock.invocationCallOrder.at(-1)).toBeLessThan(mocks.create.mock.invocationCallOrder.at(-1)!)
    expect(employeeSwitchSession.value?.session_id).toBe('s')
    wrapper.unmount()
  })

})
