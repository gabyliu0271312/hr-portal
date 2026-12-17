import { getPerformanceToken, randomId } from '@/api/client'
import { employeeSwitchSession } from '@/stores/identitySwitch'
import { performanceEntry } from './performanceFeishu'

export const PERFORMANCE_SETTINGS_PATH = '/performance/settings'
export const SETTINGS_SESSION_HASH = '#performance-settings:'

export function openPerformanceSettingsInNewTab(): void {
  const token = getPerformanceToken()
  if (!token) {
    window.open(PERFORMANCE_SETTINGS_PATH, '_blank', 'noopener')
    return
  }
  const id = randomId()
  if (!id || typeof BroadcastChannel === 'undefined') {
    window.open(`${performanceEntry}?redirect=${PERFORMANCE_SETTINGS_PATH}`, '_blank', 'noopener')
    return
  }
  const channel = new BroadcastChannel(SETTINGS_SESSION_HASH + id)
  const timer = setTimeout(() => channel.close(), 30000)
  channel.onmessage = ({ data }) => {
    if (data !== 'ready') return
    clearTimeout(timer)
    channel.postMessage({ token: !employeeSwitchSession.value && getPerformanceToken() === token ? token : null })
    channel.close()
  }
  window.open(`${PERFORMANCE_SETTINGS_PATH}${channel.name}`, '_blank', 'noopener')
}

export function receiveSettingsSession(hash: string): Promise<string | null> {
  const id = hash.slice(SETTINGS_SESSION_HASH.length)
  if (typeof BroadcastChannel === 'undefined' || !/^[a-f0-9-]{36}$/.test(id)) return Promise.resolve(null)
  return new Promise(resolve => {
    const channel = new BroadcastChannel(SETTINGS_SESSION_HASH + id)
    function finish(token: string | null) {
      clearTimeout(timer)
      channel.close()
      resolve(token)
    }
    const timer = setTimeout(() => finish(null), 5000)
    channel.onmessage = ({ data }) => {
      if (data !== 'ready') finish(typeof data?.token === 'string' ? data.token : null)
    }
    channel.postMessage('ready')
  })
}
