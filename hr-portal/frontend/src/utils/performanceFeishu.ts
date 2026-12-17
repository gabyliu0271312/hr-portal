export const performanceTokenKey = 'performance.feishu.token'
export function getPerformanceToken() {
  return sessionStorage.getItem(performanceTokenKey)
}

export const PORTAL_TOKEN_KEY = 'hr_portal.token'
export function hasTabSession() {
  return sessionStorage.getItem(PORTAL_TOKEN_KEY) !== null || Boolean(getPerformanceToken())
}

export const performanceEntry = '/performance/feishu/entry'
export const performanceHome = '/performance/workbench'
const stateKey = 'performance.feishu.state'
const redirectKey = 'performance.feishu.redirect'

export function performanceReturnPath(value: unknown) {
  if (typeof value !== 'string' || !value.startsWith('/performance/')) return performanceHome
  const path = value.split(/[?#]/, 1)[0]!
  if (/[\\%]|\/\.{1,2}(?:\/|$)|\/\//.test(path) || /[\u0000-\u001f\u007f]/.test(value) || /^\/performance\/feishu(?:\/|$)/i.test(path)) return performanceHome
  return value
}

export function clearPerformanceOAuth() {
  sessionStorage.removeItem(stateKey)
  sessionStorage.removeItem(redirectKey)
}

export function rememberPerformanceOAuth(state: string, redirect: unknown) {
  if (!state) throw new Error('登录校验信息缺失')
  sessionStorage.setItem(stateKey, state)
  sessionStorage.setItem(redirectKey, performanceReturnPath(redirect))
}

export function consumePerformanceOAuth(state: unknown) {
  const expected = sessionStorage.getItem(stateKey)
  const redirect = performanceReturnPath(sessionStorage.getItem(redirectKey))
  clearPerformanceOAuth()
  return expected && expected === state ? redirect : null
}
