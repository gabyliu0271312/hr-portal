import { afterEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '@/api/client'
import {
  PERFORMANCE_SETTINGS_PATH,
  openPerformanceSettingsInNewTab,
  receiveSettingsSession,
} from './performanceSettingsNavigation'

describe('openPerformanceSettingsInNewTab', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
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
    expect(await receiveSettingsSession(hash)).toBe(unchanged ? 'employee-session' : null)
    expect(localStorage.getItem('hr_portal.token')).toBe('shared-portal')
    vi.useFakeTimers()
    const replay = receiveSettingsSession(hash)
    await vi.advanceTimersByTimeAsync(5000)
    expect(await replay).toBeNull()
  })

  it('opens the standalone settings route in a new tab without an opener', () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)

    openPerformanceSettingsInNewTab()

    expect(open).toHaveBeenCalledWith(PERFORMANCE_SETTINGS_PATH, '_blank', 'noopener')
  })
})
