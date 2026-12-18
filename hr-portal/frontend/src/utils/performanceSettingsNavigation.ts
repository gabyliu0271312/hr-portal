import { getPerformanceToken, getToken, hasTabSession, randomId } from '@/api/client'
import { employeeSwitchEpoch, employeeSwitchSession, employeeSwitchTransitioning } from '@/stores/identitySwitch'
import { performanceEntry } from './performanceFeishu'

export const PERFORMANCE_SETTINGS_PATH = '/performance/settings'
export const SETTINGS_SESSION_HASH = '#performance-settings:'

type SettingsSession = { app: 'portal' | 'performance'; token: string }

export function openPerformanceSettingsInNewTab(): void {
  openPerformanceTab(PERFORMANCE_SETTINGS_PATH)
}

export function openPerformanceTab(path: string): void {
  if (employeeSwitchSession.value || employeeSwitchTransitioning.value) return
  if (path !== PERFORMANCE_SETTINGS_PATH && !path.startsWith('/performance/review/reference-detail?')) return
  if (!hasTabSession()) {
    window.open(path, '_blank', 'noopener')
    return
  }
  const token = getToken('performance')
  if (!token) return
  const app = getPerformanceToken() ? 'performance' : 'portal'
  const epoch = employeeSwitchEpoch.value
  const id = randomId()
  if (!id || typeof BroadcastChannel === 'undefined') {
    const redirect = path === PERFORMANCE_SETTINGS_PATH ? path : encodeURIComponent(path)
    window.open(`${performanceEntry}?redirect=${redirect}`, '_blank', 'noopener')
    return
  }
  const channel = new BroadcastChannel(SETTINGS_SESSION_HASH + id)
  const timer = setTimeout(() => channel.close(), 30000)
  channel.onmessage = ({ data }) => {
    if (data !== 'ready') return
    clearTimeout(timer)
    const current = epoch === employeeSwitchEpoch.value && !employeeSwitchSession.value && !employeeSwitchTransitioning.value && getToken('performance') === token
    channel.postMessage(current ? { app, token } : null)
    channel.close()
  }
  window.open(`${path}${channel.name}`, '_blank', 'noopener')
}

export function receiveSettingsSession(hash: string): Promise<SettingsSession | null> {
  const id = hash.slice(SETTINGS_SESSION_HASH.length)
  if (typeof BroadcastChannel === 'undefined' || !/^[a-f0-9-]{36}$/.test(id)) return Promise.resolve(null)
  return new Promise(resolve => {
    const channel = new BroadcastChannel(SETTINGS_SESSION_HASH + id)
    function finish(session: SettingsSession | null) {
      clearTimeout(timer)
      channel.close()
      resolve(session)
    }
    const timer = setTimeout(() => finish(null), 5000)
    channel.onmessage = ({ data }) => {
      if (data !== 'ready') finish((data?.app === 'performance' || data?.app === 'portal') && typeof data.token === 'string' && data.token ? data : null)
    }
    channel.postMessage('ready')
  })
}
