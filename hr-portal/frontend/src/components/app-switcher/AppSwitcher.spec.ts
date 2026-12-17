import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, reactive } from 'vue'
import AppSwitcher from './AppSwitcher.vue'
import { APP_CATALOG } from '@/constants/appCatalog'

const push = vi.fn()

vi.mock('vue-router', () => ({
  useRouter: () => ({ push }),
}))

const userStore = reactive({ menus: [] as { code: string }[], standalone: false, performanceContext: { can_switch_to_portal: true }, canEnterPerformanceIndependently: false, refreshAppAccess: vi.fn<() => Promise<boolean>>(), switchToPortal: vi.fn() })

vi.mock('@/stores/user', () => ({
  useUserStore: () => userStore,
}))

const TeleportStub = defineComponent({
  props: ['to', 'disabled'],
  template: '<div class="teleport-stub"><slot /></div>',
})

describe('AppSwitcher', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    userStore.standalone = false
    userStore.canEnterPerformanceIndependently = false
    userStore.refreshAppAccess.mockResolvedValue(true)
  })
  it('独立绩效每次开框重新核验；等待、失效和失败不展示旧 Portal 项', async () => {
    userStore.standalone = true
    userStore.menus = [{ code: 'people.app' }]
    const wrapper = mount(AppSwitcher, { props: { current: 'performance' }, global: { stubs: { Teleport: TeleportStub } } })
    const trigger = wrapper.get('.app-switcher__trigger')
    await trigger.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.app-switcher__item').map(i => i.text())).toEqual(['HR Portal', '创梦绩效'])
    await trigger.trigger('click')
    let resolve!: (value: boolean) => void
    userStore.refreshAppAccess.mockReturnValueOnce(new Promise(done => { resolve = done }))
    await trigger.trigger('click')
    expect(wrapper.text()).not.toContain('HR Portal')
    resolve(false)
    await flushPromises()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    userStore.refreshAppAccess.mockRejectedValueOnce(new Error('offline'))
    await trigger.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
  })
  it.each([true, false])('先兑换再决定能否导航：%s', async allowed => {
    userStore.standalone = true
    userStore.switchToPortal.mockResolvedValue(allowed)
    const wrapper = mount(AppSwitcher, { props: { current: 'performance' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.get('.app-switcher__trigger').trigger('click')
    await flushPromises()
    await wrapper.get('.app-switcher__item').trigger('click')
    await flushPromises()
    expect(userStore.switchToPortal).toHaveBeenCalledOnce()
    expect(push.mock.calls).toEqual(allowed ? [['/home']] : [])
  })
  it.each([true, false])('Portal 有效员工从同一身份的独立入口进入绩效，旧菜单：%s', async hasMenu => {
    userStore.menus = hasMenu ? [{ code: 'performance.app' }] : []
    userStore.canEnterPerformanceIndependently = true
    const wrapper = mount(AppSwitcher, { props: { current: 'portal' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.get('.app-switcher__trigger').trigger('click')
    await flushPromises()
    await wrapper.findAll('.app-switcher__item')[1].trigger('click')
    expect(push).toHaveBeenCalledWith({ path: '/performance/feishu/entry', query: { from: 'portal' } })
  })
  it('仅有旧绩效后台菜单不能切换到绩效', async () => {
    userStore.menus = [{ code: 'performance.admin' }]
    const wrapper = mount(AppSwitcher, { props: { current: 'portal' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.get('.app-switcher__trigger').trigger('click')
    await flushPromises()
    expect(wrapper.find('.app-switcher__panel').exists()).toBe(false)
  })

  it('仅当前一个应用时不弹窗（点击无反应）', async () => {
    userStore.menus = []
    const wrapper = mount(AppSwitcher, { props: { current: 'portal' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.find('.app-switcher__trigger').trigger('click')
    expect(wrapper.find('.app-switcher__panel').exists()).toBe(false)
    expect(push).not.toHaveBeenCalled()
  })

  it('有多个应用时打开弹窗并展示有权应用', async () => {
    userStore.menus = [{ code: 'performance.app' }, { code: 'people.app' }]
    const wrapper = mount(AppSwitcher, { props: { current: 'portal' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.find('.app-switcher__trigger').trigger('click')
    expect(wrapper.find('.app-switcher__panel').exists()).toBe(true)
    const items = wrapper.findAll('.app-switcher__item')
    expect(items.length).toBe(3)
    expect(items[1].text()).toContain('创梦绩效')
    expect(items[2].text()).toContain('创梦人力')
  })

  it('点击其他应用跳转，点击当前应用不跳转', async () => {
    userStore.menus = [{ code: 'performance.app' }, { code: 'people.app' }]
    const wrapper = mount(AppSwitcher, { props: { current: 'performance' }, global: { stubs: { Teleport: TeleportStub } } })
    await wrapper.find('.app-switcher__trigger').trigger('click')
    await wrapper.findAll('.app-switcher__item')[1].trigger('click')
    expect(push).not.toHaveBeenCalled() // 当前应用
    await wrapper.find('.app-switcher__trigger').trigger('click')
    await wrapper.findAll('.app-switcher__item')[2].trigger('click')
    expect(push).toHaveBeenCalledWith(APP_CATALOG[2].entryPath)
  })
})
