import type { OkrProfileConfig } from '@/api/performance'

type Sdk = {
  config: (options: OkrProfileConfig) => Promise<unknown>
  render: (component: 'UserProfile', options: { openId: string }, mount: HTMLElement) => { unmount: () => void }
  onError: (handler: () => void) => void
  onAuthError: (handler: () => void) => void
}

let loading: Promise<Sdk> | undefined
const listeners = new Set<() => void>()
let configuring = Promise.resolve<unknown>(undefined)

function loadSdk(): Promise<Sdk> {
  if (!loading) {
    loading = new Promise<Sdk>((resolve, reject) => {
      const script = document.createElement('script')
      script.src = 'https://lf3-cdn-tos.bytegoofy.com/obj/goofy/locl/lark/external_js_sdk/h5-js-sdk-1.2.21.js'
      script.integrity = 'sha384-OI+hXwk4HM6UA2vZDyRRxWflubh6XnMSA3TPaVBZ612YK+CiReVmvWOwidanl6X7'
      script.crossOrigin = 'anonymous'
      script.referrerPolicy = 'no-referrer'
      const fail = () => { window.clearTimeout(timer); script.remove(); reject(new Error('SDK unavailable')) }
      const timer = window.setTimeout(fail, 8000)
      script.onerror = fail
      script.onload = () => {
        const sdk = (window as Window & { webComponent?: Sdk }).webComponent
        if (!sdk || typeof sdk.config !== 'function' || typeof sdk.render !== 'function') { fail(); return }
        const notify = () => listeners.forEach(listener => listener())
        try {
          sdk.onAuthError(notify)
          sdk.onError(notify)
        } catch {
          fail()
          return
        }
        window.clearTimeout(timer)
        resolve(sdk)
      }
      document.body.appendChild(script)
    }).catch(error => { loading = undefined; throw error })
  }
  return loading
}

export function watchOkrProfileError(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export async function configureOkrProfile(config: OkrProfileConfig, isCurrent: () => boolean) {
  const sdk = await loadSdk()
  const configure = configuring.catch(() => {}).then(async () => {
    if (!isCurrent()) return
    let timer = 0
    try {
      await Promise.race([
        sdk.config(config),
        new Promise<never>((_, reject) => { timer = window.setTimeout(() => reject(new Error('SDK authorization timed out')), 8000) }),
      ])
    } finally {
      window.clearTimeout(timer)
    }
  })
  configuring = configure
  await configure
  return sdk
}
