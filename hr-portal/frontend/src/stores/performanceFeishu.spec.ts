import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import FeishuCallback from '@/views/auth/FeishuCallback.vue'
import { AxiosError, AxiosHeaders, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, getPerformanceToken, getToken, setToken } from '@/api/client'
import { authApi } from '@/api/auth'
import { performanceWorkbenchApi } from '@/api/performance'
import { useUserStore } from './user'
import { usePerformanceProjectContextStore } from './performanceProjectContext'
import { employeeSwitchSession, setEmployeeSwitch } from './identitySwitch'
import { consumePerformanceOAuth, performanceHome, performanceReturnPath, rememberPerformanceOAuth } from '@/utils/performanceFeishu'

const originalAdapter = api.defaults.adapter
const reply = (config: InternalAxiosRequestConfig, data: unknown) => ({ config, data, headers: new AxiosHeaders(), status: 200, statusText: 'OK' })
const context = { subject_type: 'EMPLOYEE', display_name: '员工', can_switch_to_portal: false, portal_entry_permissions: ['performance.app'], permission_codes: [] }
const me = { user: { id: 2, display_name: '门户用户', is_active: true }, roles: [], menus: [], can_enter_performance_independently: true }

beforeEach(() => { sessionStorage.clear(); localStorage.clear(); setActivePinia(createPinia()) })
afterEach(() => { api.defaults.adapter = originalAdapter; setToken(null); vi.restoreAllMocks() })

describe('绩效飞书双应用', () => {
  it('绩效入口和回调使用绩效页签标题，返回 Portal 后恢复平台标题', async () => {
    const router = (await import('@/router')).default
    for (const path of ['/performance/feishu/entry', '/auth/performance/feishu/callback/?code=test']) {
      await router.push(path)
      expect(document.title).toBe('创梦绩效')
    }
    for (const path of ['/auth/feishu/callback', '/login?redirect=/performance/review']) {
      await router.push(path)
      expect(document.title).toBe('HR 提效工具')
    }
  }, 30_000)
  it('绩效 state 独立且一次性，保留任务参数及锚点', () => {
    const task = '/performance/review/template-task?task_id=3&name=%E4%BA%BA#section'
    sessionStorage.setItem('feishu_oauth_state', 'portal-state')
    rememberPerformanceOAuth('perf-state', task)
    expect(consumePerformanceOAuth('portal-state')).toBeNull()
    rememberPerformanceOAuth('perf-state', task)
    expect(consumePerformanceOAuth('perf-state')).toBe(task)
    expect(consumePerformanceOAuth('perf-state')).toBeNull()
    expect(sessionStorage.getItem('feishu_oauth_state')).toBe('portal-state')
  })
  it.each(['https://example.invalid', '//example.invalid', '/home', '/performance/../home', '/performance/%2e%2e/home', '/performance/feishu/entry?redirect=/home', '/performance/\\home'])('拒绝非绩效回跳 %s', path => {
    expect(performanceReturnPath(path)).toBe(performanceHome)
  })
  it('旧 Portal 使用原 GET 回调，独立应用使用独立 GET URL / POST code+state', async () => {
    const calls: unknown[] = []
    api.defaults.adapter = async cfg => { calls.push([cfg.method, cfg.url, cfg.params, cfg.data]); return reply(cfg, {}) }
    await authApi.feishuUrl(); await authApi.feishuCallback('old'); await authApi.performanceFeishuUrl(); await authApi.performanceFeishuCallback('new', 'state')
    expect(calls).toEqual([
      ['get', '/auth/feishu/url', undefined, undefined], ['get', '/auth/feishu/callback', { code: 'old' }, undefined],
      ['get', '/performance/auth/feishu/url', undefined, undefined], ['post', '/performance/auth/feishu/callback', undefined, JSON.stringify({ code: 'new', state: 'state' })],
    ])
  })
  it('仅两个 OAuth 端点匿名，目录刷新保留鉴权', async () => {
    setToken('portal')
    const sent: unknown[] = []
    api.defaults.adapter = async cfg => { sent.push(cfg.headers.Authorization); return reply(cfg, {}) }
    await authApi.performanceFeishuUrl(); await authApi.performanceFeishuCallback('code', 'state')
    await api.post('/performance/auth/feishu/directory/refresh')
    expect(sent).toEqual([undefined, undefined, 'Bearer portal'])
  })
  it('Portal 菜单深链使用同人校验入口，回调前清除本标签旧身份', async () => {
    const router = (await import('@/router')).default
    await router.push('/login')
    setToken('portal')
    const calls: unknown[] = []
    api.defaults.adapter = async cfg => {
      calls.push([cfg.url, cfg.headers.Authorization])
      return reply(cfg, cfg.url === '/auth/me' ? { ...me, can_enter_performance_independently: true } : { state: 'p.example', url: window.location.href })
    }
    await router.push(performanceHome)
    expect(router.currentRoute.value.query).toMatchObject({ from: 'portal', redirect: performanceHome })
    const wrapper = mount(FeishuCallback, { global: { plugins: [router], stubs: { ElButton: true } } })
    try {
      await flushPromises()
      expect(calls).toEqual([['/auth/me', 'Bearer portal'], ['/performance/auth/feishu/portal-url', 'Bearer portal']])
      expect(getToken()).toBeNull()
      expect(consumePerformanceOAuth('p.example')).toBe(performanceHome)
    } finally { wrapper.unmount() }
  })
  it('Portal 原会话从绩效返回也必须先兑换，允许服务端确认并返回原 Portal 令牌', async () => {
    setToken('portal')
    const calls: string[] = []
    api.defaults.adapter = async cfg => { calls.push(cfg.url!); return reply(cfg, cfg.url === '/auth/me' ? me : { access_token: 'portal' }) }
    expect(await useUserStore().switchToPortal()).toBe(true)
    expect(calls).toEqual(['/performance/auth/switch-to-portal', '/auth/me'])
  })
  it('员工登录替换旧角色、周期与模拟身份；重载只走绩效 context/工作台，不发 Portal 请求', async () => {
    const user = useUserStore(), projects = usePerformanceProjectContextStore()
    setToken('old-portal'); user.roles = ['旧角色']; user.menus = [{ code: 'people.app' } as never]
    projects.setActiveCycleId(19)
    setEmployeeSwitch({ session_id: 's', session_token: 'impersonated', mode: 'TARGET_POLICY', effective_identity: { employee_no: '1', display_name: '模拟人' }, expires_at: '' })
    projects.setActiveCycleId(42)
    const calls: string[] = []
    api.defaults.adapter = async cfg => {
      calls.push(cfg.url!)
      expect(cfg.headers.has('X-App-Switch-Session')).toBe(false)
      if (cfg.url?.endsWith('callback')) { expect(cfg.headers.Authorization).toBeUndefined(); return reply(cfg, { access_token: 'perf' }) }
      expect(cfg.headers.Authorization).toBe('Bearer perf')
      return reply(cfg, cfg.url?.endsWith('context') ? context : { projects: [] })
    }
    await user.loginPerformance('code', 'state')
    expect([getToken(), localStorage.getItem('hr_portal.token'), employeeSwitchSession.value, projects.activeCycleId]).toEqual([null, 'old-portal', null, null])
    expect(localStorage.getItem('performance.active-cycle-id')).toBe('19')
    expect(user.roles.concat(user.menus.map(m => m.code))).toEqual([])
    setActivePinia(createPinia())
    const reloaded = useUserStore()
    expect(reloaded.standalone).toBe(true)
    expect((await reloaded.refreshPerformance()).display_name).toBe('员工')
    await performanceWorkbenchApi.summary(2)
    await expect(authApi.me()).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    await api.get('/performance/identity-switch/capability')
    for (const path of ['/identity-switch/control', '/performance/identity-switch/notification-tests']) {
      await expect(api.get(path)).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    }
    expect(calls).not.toContain('/auth/me')
    expect(calls).toContain('/performance/workbench/summary')
  })
  it('独立会话仅向绩效业务传递模拟凭证，操作切换接口仍使用本人令牌', async () => {
    setToken('other-tab'); setToken('feishu', 'performance')
    setEmployeeSwitch({ session_id: 's', session_token: 'secret', mode: 'TARGET_POLICY', effective_identity: { employee_no: '2', display_name: '目标' }, expires_at: '' })
    const calls: unknown[] = []
    api.defaults.adapter = async cfg => {
      calls.push([cfg.url, cfg.headers.Authorization, cfg.headers.get('X-App-Switch-Session')])
      return reply(cfg, {})
    }
    expect(await useUserStore().refreshAppAccess(true)).toBe(false)
    await api.get('/performance/auth/context'); await api.get('/performance/identity-switch/capability')
    expect(calls).toEqual([['/performance/auth/context', 'Bearer feishu', 'secret'], ['/performance/identity-switch/capability', 'Bearer feishu', undefined]])
  })
  it.each([true, false])('兑换后用新 token 核验 Portal，拒绝时不破坏员工会话：%s', async allowed => {
    setToken('other-tab-admin'); setToken('perf', 'performance')
    const user = useUserStore()
    api.defaults.adapter = async cfg => {
      if (cfg.url?.endsWith('/switch-to-portal')) {
        expect(cfg.headers.Authorization).toBe('Bearer perf')
        return reply(cfg, { access_token: 'exchanged' })
      }
      expect(cfg.url).toBe('/auth/me')
      expect(cfg.headers.Authorization).toBe('Bearer exchanged')
      if (!allowed) throw new AxiosError('disabled', undefined, cfg, null, { ...reply(cfg, {}), status: 401 })
      return reply(cfg, me)
    }
    if (allowed) {
      expect(await user.switchToPortal()).toBe(true)
      expect([getToken(), getPerformanceToken(), user.canEnterPerformanceIndependently, user.menus.length]).toEqual(['exchanged', null, true, 0])
    } else {
      await expect(user.switchToPortal()).rejects.toThrow('disabled')
      expect([getToken(), getPerformanceToken(), user.user]).toEqual([null, 'perf', null])
    }
    expect(localStorage.getItem('hr_portal.token')).toBe('other-tab-admin')
  })
  it.each([null, 'other-tab-admin'])('外部浏览器打开绩效时独立授权并回到原周期、项目和锚点，共享 Portal：%s', async portal => {
    setToken(portal)
    const router = (await import('@/router')).default
    const target = '/performance/workbench?lang=zh-CN&open_in_browser=true&cycle_id=19&project_id=42#tasks'
    await router.push(target)
    expect([router.currentRoute.value.name, router.currentRoute.value.query.redirect]).toEqual(['PerformanceFeishuEntry', target])
    const calls: string[] = []
    api.defaults.adapter = async cfg => {
      calls.push(cfg.url!)
      if (cfg.url === '/performance/auth/feishu/url') return reply(cfg, { state: 'perf-state', url: window.location.href })
      if (cfg.url === '/performance/auth/feishu/callback') return reply(cfg, { access_token: 'perf' })
      return reply(cfg, context)
    }
    const wrapper = mount(FeishuCallback, { global: { plugins: [router], stubs: { ElButton: true } } })
    try {
      await flushPromises()
      await router.push('/auth/performance/feishu/callback?code=test-code&state=perf-state')
      await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe(target), { timeout: 15_000 })
      expect(calls).toEqual(['/performance/auth/feishu/url', '/performance/auth/feishu/callback', '/performance/auth/context'])
      expect([getToken(), getPerformanceToken()]).toEqual([null, 'perf'])
      await useUserStore().logout()
      expect([getToken(), getToken('performance'), localStorage.getItem('hr_portal.token')]).toEqual([null, null, portal])
      expect(calls).toContain('/performance/auth/feishu/logout')
      expect(calls).not.toContain('/auth/logout')
    } finally { wrapper.unmount() }
  }, 30_000)
  it('绩效 API 返回 401 只清本标签，不能复用或清除其他标签的管理员会话', async () => {
    const router = (await import('@/router')).default
    await router.push('/login')
    setToken('other-tab-admin'); setToken('expired-employee', 'performance')
    api.defaults.adapter = async cfg => {
      expect(cfg.headers.Authorization).toBe('Bearer expired-employee')
      throw new AxiosError('过期', undefined, cfg, null, { ...reply(cfg, {}), status: 401 })
    }
    await expect(useUserStore().refreshPerformance()).rejects.toThrow('过期')
    expect([getToken(), getToken('performance'), localStorage.getItem('hr_portal.token')]).toEqual([null, null, 'other-tab-admin'])
    await router.push('/performance/review?open_in_browser=true')
    expect(router.currentRoute.value.name).toBe('PerformanceFeishuEntry')
  })
  it('绩效授权拒绝后本标签不能沿用共享 Portal 身份', async () => {
    setToken('other-tab-admin')
    const router = (await import('@/router')).default
    await router.push('/login')
    await router.push('/performance/review?open_in_browser=true')
    expect(router.currentRoute.value.name).toBe('PerformanceFeishuEntry')
    api.defaults.adapter = async cfg => { throw new AxiosError('未获绩效授权', undefined, cfg, null, { ...reply(cfg, {}), status: 403 }) }
    await expect(useUserStore().loginPerformance('denied', 'state')).rejects.toThrow('未获绩效授权')
    expect([getToken(), getToken('performance'), localStorage.getItem('hr_portal.token')]).toEqual([null, null, 'other-tab-admin'])
    await router.push('/home')
    expect(router.currentRoute.value.name).toBe('Login')
  })
  it.each(['/performance/workbench', '/performance/workbench?open_in_browser=false', '/home?open_in_browser=true'])('无会话时 %s 保留 Portal 登录', async path => {
    const router = (await import('@/router')).default
    await router.push(path)
    expect([router.currentRoute.value.name, router.currentRoute.value.query.redirect]).toEqual(['Login', path])
  })
  it('新应用关闭时未包装的旧书签仍走 Portal Login；显式绩效入口独立，未获菜单不能直接访问', async () => {
    const router = (await import('@/router')).default
    const task = '/performance/review/template-task?task_id=9#summary'
    const disabledUrl = vi.fn(async (cfg: InternalAxiosRequestConfig) => { throw new AxiosError('disabled', undefined, cfg, null, { ...reply(cfg, {}), status: 503 }) })
    api.defaults.adapter = disabledUrl
    await router.push(task)
    expect([router.currentRoute.value.name, router.currentRoute.value.query.redirect]).toEqual(['Login', task])
    expect(disabledUrl).not.toHaveBeenCalled()
    await router.push({ path: '/performance/feishu/entry', query: { redirect: task } })
    expect([router.currentRoute.value.name, router.currentRoute.value.query.redirect]).toEqual(['PerformanceFeishuEntry', task])
    setToken('portal')
    api.defaults.adapter = async cfg => reply(cfg, cfg.url === '/auth/me' ? { ...me, can_enter_performance_independently: false } : context)
    await router.push(task)
    expect(router.currentRoute.value.fullPath).toBe(task)
    await router.push(performanceHome)
    expect(router.currentRoute.value.name).toBe('Home')
    await router.push('/people')
    expect(router.currentRoute.value.name).toBe('Home')
    await router.push(`${performanceHome}?open_in_browser=true`)
    expect(router.currentRoute.value.name).toBe('PerformanceFeishuEntry')
    setToken('perf', 'performance'); setActivePinia(createPinia())
    await router.push(task)
    expect(router.currentRoute.value.fullPath).toBe(task)
    await router.push('/people')
    expect(router.currentRoute.value.path).toBe(performanceHome)
    expect(useUserStore().menus).toEqual([])
  }, 30_000)
  it('员工 B 登录后不接收 A 的延迟响应，不保留 A 的待办或周期', async () => {
    setToken('a', 'performance')
    const projects = usePerformanceProjectContextStore()
    projects.setActiveCycleId(18)
    projects.setWorkbenchProjects([{ project_id: 18 } as never])
    let release!: () => void
    const request = api.get('/performance/workbench/summary', { adapter: cfg => new Promise(resolve => { release = () => resolve(reply(cfg, { projects: ['A'] })) }) })
    const rejected = expect(request).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    await vi.waitFor(() => expect(release).toBeTypeOf('function'))
    setToken('b', 'performance'); release(); await rejected
    expect([projects.activeCycleId, projects.workbenchProjects, projects.navigation]).toEqual([null, null, null])
  })
})
