import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { getToken, setToken } from '@/api/client'
import { clearEmployeeSwitch, setEmployeeSwitch } from '@/stores/identitySwitch'
import {
  PERFORMANCE_SETTINGS_PATH,
  openPerformanceSettingsInNewTab,
  openPerformanceTab,
  receiveSettingsSession,
} from './performanceSettingsNavigation'

describe('openPerformanceSettingsInNewTab', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    clearEmployeeSwitch()
    sessionStorage.clear()
    localStorage.clear()
  })

  it.each([true, false])('独立后台仅交接一次，且发起身份必须仍然有效：%s', async unchanged => {
    setToken('shared-portal')
    setToken('employee-session', 'performance')
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    openPerformanceSettingsInNewTab()
    const url = String(open.mock.calls[0]![0])
    expect(open).toHaveBeenCalledWith(expect.stringMatching(/^\/performance\/settings#performance-settings:[a-f0-9-]{36}$/), '_blank', 'noopener')
    const hash = new URL(url, location.origin).hash
    if (!unchanged) setToken('other-employee', 'performance')
    expect(await receiveSettingsSession(hash)).toEqual(unchanged ? { app: 'performance', token: 'employee-session' } : null)
    expect(localStorage.getItem('hr_portal.token')).toBe('shared-portal')
    vi.useFakeTimers()
    const replay = receiveSettingsSession(hash)
    await vi.advanceTimersByTimeAsync(5000)
    expect(await replay).toBeNull()
  })

  it('从绩效切回 Portal 后只交接本标签的 Portal 会话', async () => {
    setToken('shared-portal')
    setToken('employee-session', 'performance')
    setToken('exchanged-portal')
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    openPerformanceSettingsInNewTab()
    const hash = new URL(String(open.mock.calls[0]![0]), location.origin).hash
    expect(await receiveSettingsSession(hash)).toEqual({ app: 'portal', token: 'exchanged-portal' })
    expect(localStorage.getItem('hr_portal.token')).toBe('shared-portal')
  })

  it('进入模拟状态立即阻止交接，不能再打开后台', async () => {
    setToken('employee-session', 'performance')
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    openPerformanceSettingsInNewTab()
    const hash = new URL(String(open.mock.calls[0]![0]), location.origin).hash
    setEmployeeSwitch({ session_id: 's', session_token: 'switch', expires_at: '', effective_identity: { employee_no: 'E', display_name: '测试' }, mode: 'TARGET_POLICY' })
    openPerformanceSettingsInNewTab()
    expect(open).toHaveBeenCalledOnce()
    expect(await receiveSettingsSession(hash)).toBeNull()
  })

  it('不支持交接时走绩效登录，不回落到共享 Portal', () => {
    setToken('shared-portal')
    setToken('employee-session', 'performance')
    vi.stubGlobal('BroadcastChannel', undefined)
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    openPerformanceSettingsInNewTab()
    expect(open).toHaveBeenCalledWith('/performance/feishu/entry?redirect=/performance/settings', '_blank', 'noopener')
    setToken(null, 'performance')
    expect(getToken()).toBeNull()
    openPerformanceSettingsInNewTab()
    expect(open).toHaveBeenCalledOnce()
  })

  it('详情页不支持交接时仅携带完整站内回跳路径', () => {
    setToken('employee-session', 'performance')
    vi.stubGlobal('BroadcastChannel', undefined)
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    const path = '/performance/review/reference-detail?task_id=10&opening_id=7'
    openPerformanceTab(path)
    const entry = new URL(String(open.mock.calls[0]![0]), location.origin)
    expect(entry.pathname).toBe('/performance/feishu/entry')
    expect(entry.searchParams.get('redirect')).toBe(path)
    expect(entry.href).not.toContain('employee-session')
  })

  it('新标签交接失败走绩效登录并隔离共享 Portal', async () => {
    setActivePinia(createPinia())
    setToken('shared-portal')
    const router = (await import('@/router')).default
    await router.push('/performance/settings#performance-settings:invalid')
    expect(router.currentRoute.value.path).toBe('/performance/feishu/entry')
    expect(router.currentRoute.value.query.redirect).toBe('/performance/settings/cycles')
    expect(getToken()).toBeNull()
    expect(localStorage.getItem('hr_portal.token')).toBe('shared-portal')
  }, 30_000)

  it('opens the standalone settings route in a new tab without an opener', () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)

    openPerformanceSettingsInNewTab()

    expect(open).toHaveBeenCalledWith(PERFORMANCE_SETTINGS_PATH, '_blank', 'noopener')
  })
})
