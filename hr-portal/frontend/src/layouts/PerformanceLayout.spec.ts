import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import { useUserStore } from '@/stores/user'
import PerformanceLayout from './PerformanceLayout.vue'
import { api } from '@/api/client'
import { performanceApi } from '@/api/performance'
import { identitySwitchApi } from '@/api/identitySwitch'
import { clearEmployeeSwitch, employeeSwitchTransitioning, employeeSwitchNotice, employeeSwitchSession, setEmployeeSwitch } from '@/stores/identitySwitch'

enableAutoUnmount(afterEach)

const push = vi.fn()
const replace = vi.fn()
const route = { path: '/performance/workbench', name: 'PerformanceWorkbench', meta: { hideAside: false } }
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({ push, replace }) }))
vi.mock('@/router', () => ({ default: { replace } }))
vi.mock('@/api/identitySwitch', () => ({ identitySwitchApi: { capability: vi.fn().mockResolvedValue({ can_switch: false }), end: vi.fn() } }))
vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, performanceApi: { ...actual.performanceApi, getAccessContext: vi.fn().mockResolvedValue({ permission_codes: [], portal_entry_permissions: ['performance.app'] }) } }
})
vi.mock('@/api/client', () => ({ api: { get: vi.fn() }, getToken: () => null, getPerformanceToken: () => null }))

function navigation(canReview: boolean, canManage: boolean) {
  const cycle = { cycle_id: 2, cycle_name: '2026周期', cycle_start_at: '2026-01-01', cycle_end_at: '2026-12-31' }
  return { cycles: [cycle], active_cycle: cycle, can_review: canReview, can_manage: canManage, review_projects: [] }
}

let pinia: ReturnType<typeof createPinia>
function mountLayout() {
  return mount(PerformanceLayout, {
    global: {
      plugins: [pinia],
      stubs: {
        'router-view': { template: '<div />' },
        'el-container': { template: '<div><slot /></div>' },
        'el-main': { template: '<main><slot /></main>' },
        'el-aside': { template: '<aside><slot /></aside>' },
        'el-avatar': { template: '<span><slot /></span>' },
        'el-dropdown': { template: '<div><slot /><slot name="dropdown" /></div>' },
        'el-dropdown-menu': { template: '<div><slot /></div>' },
        'el-dropdown-item': { template: '<button><slot /></button>' },
        GlobalAiAssistant: true,
        PerformanceIdentitySwitchDialog: true,
        PerformanceIdentitySwitchRecords: true,
      },
    },
  })
}

describe('PerformanceLayout cycle navigation', () => {
  beforeEach(() => {
    pinia = createPinia()
    setActivePinia(pinia)
    localStorage.clear()
    Object.assign(route, { path: '/performance/workbench', name: 'PerformanceWorkbench', meta: { hideAside: false } })
    push.mockReset()
    replace.mockReset()
  })

  it.each([true, false].flatMap(standalone => [true, false].map(project => ({ standalone, project }))))('绩效内部授权显示后台管理：%o', async ({ standalone, project }) => {
    const user = useUserStore()
    user.standalone = standalone
    const context = {
      subject_type: standalone ? 'EMPLOYEE' as const : 'PORTAL_USER' as const, subject_id: 7, display_name: '管理员', account_type: null,
      portal_entry_permissions: ['performance.app'], permission_codes: [project ? 'performance.projects.manage' : 'performance.cycles.manage'],
      role_grants: project ? [{ code: 'performance.project_admin', scope_type: 'PROJECT', scope_ref: 'p' }] : [],
    }
    user.performanceContext = context
    vi.mocked(performanceApi.getAccessContext).mockResolvedValueOnce(context)
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.text()).toContain('后台管理')
  })

  it('独立员工显示绩效身份，不调用 Portal 专用身份接口或助手', async () => {
    const user = useUserStore()
    user.standalone = true
    user.performanceContext = { subject_type: 'EMPLOYEE', subject_id: -91, display_name: '员工', account_type: null, portal_entry_permissions: ['performance.app'], permission_codes: [], avatar_url: 'https://example.test/me.png', avatar_fallback_text: '刘' }
    vi.mocked(identitySwitchApi.capability).mockClear()
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.get('.user-name').text()).toBe('员工')
    const image = wrapper.get('.ui-person-avatar img')
    expect(image.attributes('src')).toBe('https://example.test/me.png')
    await image.trigger('error')
    expect(wrapper.get('.ui-person-avatar').text()).toBe('刘')
    user.performanceContext = { ...user.performanceContext, subject_id: -92, avatar_url: null, avatar_fallback_text: null }
    await flushPromises()
    expect(wrapper.find('.ui-person-avatar svg').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('消息测试记录')
    expect(wrapper.findComponent({ name: 'GlobalAiAssistant' }).exists()).toBe(false)
    expect(identitySwitchApi.capability).not.toHaveBeenCalled()
  })

  it.each([true, false])('飞书关联操作者按后端授权显示切换用户：%s', async allowed => {
    const user = useUserStore()
    user.standalone = true
    const operator = { subject_type: 'PORTAL_USER' as const, subject_id: 7, display_name: '实际员工', account_type: null, portal_entry_permissions: ['performance.app'], role_grants: [], permission_codes: [] }
    user.performanceContext = operator
    vi.mocked(performanceApi.getAccessContext).mockResolvedValueOnce(operator)
    vi.mocked(identitySwitchApi.capability).mockResolvedValueOnce({ can_switch: allowed, can_manage_control: false, others_enabled: true, generation: 1, test_delivery_enabled: false })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.text().includes('切换用户')).toBe(allowed)
    if (allowed) {
      setEmployeeSwitch(switchedSession('目标员工'))
      await flushPromises()
      expect(wrapper.get('.user-name').text()).toBe('目标员工')
      expect(wrapper.get('.identity-switch-banner').text()).toContain('实际操作者：实际员工')
      clearEmployeeSwitch()
      await flushPromises()
      expect(wrapper.get('.user-name').text()).toBe('实际员工')
    }
  })

  it('shows tabs only from the selected cycle navigation context', async () => {
    const context = usePerformanceProjectContextStore()
    context.setNavigation(navigation(true, false))
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台', '绩效评估'])
    context.setNavigation(navigation(false, true))
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台', '项目管理'])
  })

  it('falls back to workbench when the current tab is hidden after a cycle change', async () => {
    route.path = '/performance/review'
    const context = usePerformanceProjectContextStore()
    context.setNavigation(navigation(true, true))
    mountLayout()
    await flushPromises()
    context.setNavigation(navigation(false, true))
    await flushPromises()
    expect(replace).toHaveBeenCalledWith('/performance/workbench')
  })

  it('keeps an independently authorized historical route in the layout without activating a top tab', async () => {
    Object.assign(route, { path: '/performance/review/reference-detail', name: 'PerformanceReferenceDetail', meta: { hideAside: true } })
    vi.mocked(api.get).mockResolvedValueOnce({ data: navigation(true, true) })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台', '绩效评估', '项目管理'])
    expect(wrapper.find('.tab-button.active').exists()).toBe(false)
    expect(wrapper.find('aside').exists()).toBe(false)
    usePerformanceProjectContextStore().setNavigation(navigation(false, true))
    await flushPromises()
    expect(replace).not.toHaveBeenCalled()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台', '项目管理'])
  })

  it('hides protected tabs while navigation is loading or failed', async () => {
    const context = usePerformanceProjectContextStore()
    context.setNavigation(navigation(true, true))
    const wrapper = mountLayout()
    context.setNavigationLoading(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台'])
    context.setNavigationError('加载失败')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.tab-button').map(tab => tab.text())).toEqual(['工作台'])
  })
})

function switchedSession(id = 'current') {
  return { session_id: id, session_token: `secret-${id}`, expires_at: '2099-01-01', effective_identity: { employee_no: id, display_name: id }, mode: 'TARGET_POLICY' as const }
}

describe('PerformanceLayout identity recovery', () => {
  beforeEach(() => {
    pinia = createPinia()
    setActivePinia(pinia)
    clearEmployeeSwitch()
    vi.mocked(identitySwitchApi.capability).mockReset().mockResolvedValue({ can_switch: true, can_manage_control: false, others_enabled: true, generation: 7, test_delivery_enabled: false })
    vi.mocked(api.get).mockReset().mockResolvedValue({ data: { expires_at: '2099-02-01' } })
  })

  it('uses the shared avatar and never shows the operator photo for an effective identity', async () => {
    useUserStore().user = { id: 1, login_name: 'operator', display_name: 'Operator', email: null, is_active: true, avatar_url: 'https://example.com/operator.png', avatar_fallback_text: '员' }
    const wrapper = mountLayout()
    expect(wrapper.get('.ui-person-avatar img').attributes('src')).toBe('https://example.com/operator.png')
    await wrapper.get('.ui-person-avatar img').trigger('error')
    expect(wrapper.get('.ui-person-avatar').text()).toBe('员')
    setEmployeeSwitch({ ...switchedSession(), effective_identity: { employee_no: 'target', display_name: 'Target', avatar_url: 'https://example.com/target.png', avatar_fallback_text: '张' } })
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.ui-person-avatar img').attributes('src')).toBe('https://example.com/target.png')
    await wrapper.get('.ui-person-avatar img').trigger('error')
    expect(wrapper.get('.ui-person-avatar').text()).toBe('张')
    setEmployeeSwitch(switchedSession('unmapped'))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.ui-person-avatar img').exists()).toBe(false)
    expect(wrapper.find('.ui-person-avatar svg').exists()).toBe(true)
    clearEmployeeSwitch()
  })

  it('unmounts business pages throughout the session transition and restores them afterward', async () => {
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.find('main > div').exists()).toBe(true)
    employeeSwitchTransitioning.value = true
    clearEmployeeSwitch()
    await flushPromises()
    expect(wrapper.get('main').text()).toContain('正在切换绩效用户')
    expect(wrapper.find('main > div').attributes('role')).toBe('status')
    employeeSwitchTransitioning.value = false
    await flushPromises()
    expect(wrapper.get('main').text()).not.toContain('正在切换绩效用户')
  })

  it('checks immediately on focus and keeps the server renewal expiry', async () => {
    setEmployeeSwitch(switchedSession())
    mountLayout()
    await flushPromises()
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(api.get).toHaveBeenCalledWith('/performance/identity-switch/session', { headers: { 'X-App-Switch-Session': 'secret-current' } })
    expect(employeeSwitchSession.value?.expires_at).toBe('2099-02-01')
  })

  it('clears an expired session while leaving switching available without reloading', async () => {
    vi.mocked(api.get).mockRejectedValueOnce({ response: { status: 410, data: { detail: '身份切换已到期，请恢复本人' } } })
    setEmployeeSwitch(switchedSession('expired'))
    const wrapper = mountLayout()
    await flushPromises()
    replace.mockClear()
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    await vi.dynamicImportSettled()
    expect(replace).toHaveBeenCalledWith('/performance/workbench')
    expect(employeeSwitchTransitioning.value).toBe(false)
    expect(employeeSwitchSession.value).toBeNull()
    expect(employeeSwitchNotice.value).toContain('已到期')
    expect(wrapper.findAll('button').some(button => button.text() === '切换用户')).toBe(true)
    setEmployeeSwitch(switchedSession('replacement'))
    await flushPromises()
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(employeeSwitchSession.value?.session_id).toBe('replacement')
    expect(employeeSwitchNotice.value).toBe('')
  })

  it.each([undefined, 503])('keeps the session on a transient heartbeat failure (%s)', async status => {
    vi.mocked(api.get).mockRejectedValueOnce(status ? { response: { status } } : new Error('network error'))
    setEmployeeSwitch(switchedSession())
    mountLayout()
    await flushPromises()
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(employeeSwitchSession.value?.session_id).toBe('current')
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(api.get).toHaveBeenCalledTimes(2)
    expect(employeeSwitchSession.value?.expires_at).toBe('2099-02-01')
  })

  it('deduplicates the same heartbeat and ignores old-session 410 after replacement', async () => {
    let rejectOld!: (error: unknown) => void
    vi.mocked(api.get).mockImplementationOnce(() => new Promise((_, reject) => { rejectOld = reject }))
    setEmployeeSwitch(switchedSession('old'))
    mountLayout()
    await flushPromises()
    window.dispatchEvent(new Event('focus'))
    window.dispatchEvent(new Event('focus'))
    expect(api.get).toHaveBeenCalledTimes(1)
    setEmployeeSwitch(switchedSession('new'))
    await flushPromises()
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(api.get).toHaveBeenCalledTimes(2)
    rejectOld({ response: { status: 410, data: { detail: '旧会话到期' } } })
    await flushPromises()
    expect(employeeSwitchSession.value?.session_id).toBe('new')
    expect(employeeSwitchNotice.value).toBe('')
  })

  it('does not hide the new switch entry when an old capability request fails late', async () => {
    let rejectOld!: (error: unknown) => void
    vi.mocked(identitySwitchApi.capability).mockImplementationOnce(() => new Promise((_, reject) => { rejectOld = reject }))
    const wrapper = mountLayout()
    await flushPromises()
    setEmployeeSwitch(switchedSession('new'))
    await flushPromises()
    expect(wrapper.findAll('button').some(button => button.text() === '切换用户')).toBe(true)
    rejectOld(new Error('old context network error'))
    await flushPromises()
    expect(wrapper.findAll('button').some(button => button.text() === '切换用户')).toBe(true)
  })

  it('removes resume listeners on unmount', async () => {
    setEmployeeSwitch(switchedSession())
    const wrapper = mountLayout()
    await flushPromises()
    wrapper.unmount()
    window.dispatchEvent(new Event('focus'))
    document.dispatchEvent(new Event('visibilitychange'))
    expect(api.get).not.toHaveBeenCalled()
  })
})
