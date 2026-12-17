import axios, { CanceledError, type AxiosInstance, type InternalAxiosRequestConfig, AxiosError } from 'axios'
import { employeeSwitchSession, employeeSwitchEpoch, employeeSwitchRequests, clearEmployeeSwitch } from '@/stores/identitySwitch'

type SwitchRequestConfig = InternalAxiosRequestConfig & { authStamp?: string | null; switchEpoch?: number; switchAbort?: AbortController; managementContextKey?: string; suppressServerErrorToast?: boolean }
import { clearPerformanceOAuth, getPerformanceToken, hasTabSession, performanceTokenKey, PORTAL_TOKEN_KEY } from '@/utils/performanceFeishu'
export { getPerformanceToken, hasTabSession, PORTAL_TOKEN_KEY }
import { ElMessage } from 'element-plus'

declare module 'axios' {
  interface AxiosRequestConfig {
    suppressErrorToast?: boolean
    exchangedPortalToken?: string
  }
}

export function getToken(app: 'portal' | 'performance' = 'portal'): string | null {
  const performance = getPerformanceToken()
  if (performance) return app === 'performance' ? performance : null
  return (sessionStorage.getItem(PORTAL_TOKEN_KEY) ?? localStorage.getItem(PORTAL_TOKEN_KEY)) || null
}
function authStamp() {
  return getPerformanceToken() || getToken()
}
export function setToken(t: string | null, app: 'portal' | 'performance' = 'portal') {
  clearPerformanceOAuth()
  sessionStorage.removeItem('feishu_oauth_state')
  sessionStorage.removeItem('feishu_oauth_redirect')
  const tabOnly = app === 'performance' || hasTabSession()
  sessionStorage.removeItem(performanceTokenKey)
  if (t && app === 'performance') sessionStorage.setItem(performanceTokenKey, t)
  if (tabOnly) {
    // 空值也属于本标签：退出、过期或授权失败时不能回落到共享管理员身份。
    sessionStorage.setItem(PORTAL_TOKEN_KEY, app === 'portal' && t ? t : '')
  } else if (t) localStorage.setItem(PORTAL_TOKEN_KEY, t)
  else localStorage.removeItem(PORTAL_TOKEN_KEY)
  sessionStorage.removeItem('performance.active-cycle-id')
  if (!tabOnly) localStorage.removeItem('performance.active-cycle-id')
  clearEmployeeSwitch()
}

function managementRouteContext() {
  if (!window.location.pathname.startsWith('/performance/')) return null
  const query = new URLSearchParams(window.location.search)
  const role = query.get('management_role')
  if (!role) return null
  return { management_role: role, cycle_id: query.get('cycle_id') || undefined, project_id: query.get('project_id') || undefined }
}

function managementContextKey() {
  return JSON.stringify(managementRouteContext())
}

export const api: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  timeout: 15000,
})

const uuid4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
type DistributionAttempt = { request_id?: string; operation_id?: string; attempt: 'first' | 'retry'; status?: number; stale?: boolean }
let dispatching: DistributionAttempt | undefined
const distributionAttempts = new WeakMap<InternalAxiosRequestConfig, DistributionAttempt>()

export function distributionTrace() {
  let operation: string | undefined
  return async function run<T>(load: () => Promise<T>, stale: () => boolean, retry = false) {
    if (!retry || !operation) operation = randomId()
    const trace: DistributionAttempt = { request_id: randomId(), operation_id: operation, attempt: retry ? 'retry' : 'first' }
    const start = performance.now()
    let result = 'success'
    try {
      // Axios evaluates runWhen during dispatch, before awaiting any interceptor.
      const previous = dispatching
      dispatching = trace
      let pending: Promise<T>
      try { pending = load() } finally { dispatching = previous }
      return await pending
    } catch (error) {
      result = axios.isCancel(error) ? 'cancel' : ['ECONNABORTED', 'ETIMEDOUT'].includes((error as AxiosError)?.code || '') ? 'timeout' : 'error'
      throw error
    } finally {
      console.info('request_trace', { action: 'distribution_read', stage: 'client', request_id: trace.request_id,
        operation_id: trace.operation_id, attempt: trace.attempt, status: trace.status,
        result: stale() || trace.stale ? 'stale' : result, duration_ms: Math.round(performance.now() - start) })
    }
  }
}

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const trace = distributionAttempts.get(config)
  const id = trace?.request_id || randomId()
  if (id) config.headers.set('X-Request-ID', id)
  else config.headers.delete('X-Request-ID')
  if (trace?.operation_id) {
    config.headers.set('X-Operation-ID', trace.operation_id)
    config.headers.set('X-Request-Attempt', trace.attempt)
  }
  const path = config.url || ''
  const isPerformanceRequest = path.startsWith('/performance/')
  const performanceSession = getPerformanceToken()
  const publicOAuth = path === '/performance/auth/feishu/url' || path === '/performance/auth/feishu/callback'
  const switchApi = '/performance/identity-switch/'
  const supportsPerformance = isPerformanceRequest && (!path.startsWith(switchApi)
    || /^(capability|people|session|sessions(?:\/[^/]+)?|favorites(?:\/[^/]+)?)$/.test(path.slice(switchApi.length)))
  const portalLogin = ['/auth/login', '/auth/feishu/url', '/auth/feishu/callback'].includes(path)
  const exchanged = path === '/auth/me' && config.exchangedPortalToken !== performanceSession ? config.exchangedPortalToken : undefined
  if (performanceSession && !supportsPerformance && !portalLogin && !exchanged) throw new CanceledError('此接口需要 Portal 会话')
  const token = publicOAuth ? null : exchanged || (supportsPerformance && performanceSession) || getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  ;(config as SwitchRequestConfig).authStamp = authStamp()
  const session = publicOAuth ? null : employeeSwitchSession.value
  if (isPerformanceRequest) {
    const tracked = config as SwitchRequestConfig
    const management = managementRouteContext()
    const scopedRequest = /^\/performance\/(project-management(?:\/|$)|projects(?:\/|$)|cycles\/\d+\/result-opening(?:\/|$)|tasks\/)/.test(config.url || '')
    const explicitlyScopedFocusGroup = /^\/performance\/cycles\/\d+\/focus-groups\//.test(config.url || '') && config.params?.management_role
    if (management && scopedRequest) config.params = { ...management, ...config.params }
    if ((management && scopedRequest) || explicitlyScopedFocusGroup) tracked.managementContextKey = managementContextKey()
    tracked.switchEpoch = employeeSwitchEpoch.value
    if (!config.signal) {
      tracked.switchAbort = new AbortController()
      config.signal = tracked.switchAbort.signal
      employeeSwitchRequests.add(tracked.switchAbort)
    }
    if (session && !config.url?.startsWith('/performance/identity-switch/')) {
      config.headers.set('X-App-Switch-Session', session.session_token)
      if (!config.headers.has('X-App-Switch-Request')) config.headers.set('X-App-Switch-Request', `${Date.now()}-${Math.random().toString(36).slice(2)}`)
    }
  }
  if (isPerformanceRequest || config.url?.startsWith('/identity-switch/')) {
    config.headers = config.headers || {}
    config.headers.set('Cache-Control', 'no-cache')
    config.headers.set('Pragma', 'no-cache')
  }
  return config
}, undefined, { runWhen: config => {
  if (dispatching && /^\/performance\/workbench\/tasks\/[^/]+\/distribution-tips$/.test(config.url || '')) distributionAttempts.set(config, dispatching)
  return true
} })

function recordResponse(config: SwitchRequestConfig | undefined, response?: { status: number; headers: Record<string, any> }) {
  if (!config) return false
  const stale = config.authStamp !== authStamp() || (config.switchEpoch !== undefined && config.switchEpoch !== employeeSwitchEpoch.value) || (config.managementContextKey !== undefined && config.managementContextKey !== managementContextKey())
  const trace = distributionAttempts.get(config)
  if (trace) {
    trace.stale = stale
    trace.status = response?.status
    const id = response?.headers?.['x-request-id']
    if (typeof id === 'string' && uuid4.test(id)) trace.request_id = id
  }
  return stale
}

let onUnauthorized: ((performance: boolean) => void) | null = null
export function setUnauthorizedHandler(fn: (performance: boolean) => void) {
  onUnauthorized = fn
}

function formatDetail(data: any, fallback: string): string {
  if (!data) return fallback
  const d = data.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) {
    // FastAPI/Pydantic 422：[{loc, msg, type}, ...]
    return d
      .map((it: any) => {
        const loc = Array.isArray(it.loc) ? it.loc.filter((x: any) => x !== 'body').join('.') : ''
        const msg = it.msg || it.message || JSON.stringify(it)
        return loc ? `${loc}: ${msg}` : msg
      })
      .join('；')
  }
  if (typeof d === 'object') return d.message || JSON.stringify(d)
  return fallback
}

api.interceptors.response.use(
  (resp) => {
    const config = resp.config as SwitchRequestConfig
    if (config.switchAbort) employeeSwitchRequests.delete(config.switchAbort)
    if (recordResponse(config, resp)) throw new CanceledError('旧身份或管理范围响应已丢弃')
    return resp
  },
  (error: AxiosError<any>) => {
    const config = error.config as SwitchRequestConfig | undefined
    if (config?.switchAbort) employeeSwitchRequests.delete(config.switchAbort)
    if (recordResponse(config, error.response) || axios.isCancel(error)) return Promise.reject(new CanceledError('身份或管理范围已变化'))
    const rawDetail = (error.response?.data as any)?.detail
    const status = error.response?.status
    // 5xx 属于服务端瞬时故障，不能据此结束切换会话；只有明确拒绝才作废
    if (employeeSwitchSession.value && config?.switchEpoch !== undefined && status && status < 500 && rawDetail?.code?.startsWith('SWITCH_')) clearEmployeeSwitch(rawDetail.message || '身份切换已失效，请恢复本人')
    const detail = formatDetail(error.response?.data, error.message || '网络异常')

    // 把格式化后的字符串挂回 response.data.detail，方便业务页面统一读
    if (error.response) {
      if (error.response.data && typeof error.response.data === 'object') {
        ;(error.response.data as any).detail = detail
      } else {
        error.response.data = { detail } as any
      }
    }

    if (status === 401 && config?.headers.Authorization && !config.exchangedPortalToken && config.url !== '/performance/auth/switch-to-portal') {
      const standalone = Boolean(getPerformanceToken())
      setToken(null)
      onUnauthorized?.(standalone)
    } else if (!config?.suppressErrorToast) {
      if (status === 403) {
        ElMessage.error(`无权限：${detail}`)
      } else if (status === 422) {
        ElMessage.error(`参数校验失败：${detail}`)
      } else if (status === 423) {
        ElMessage.error(detail)
      } else if (status && status >= 500 && !config?.suppressServerErrorToast) {
        ElMessage.error(`服务器错误：${detail}`)
      }
    }
    return Promise.reject(error)
  }
)
export function randomId() {
  const bytes = globalThis.crypto?.getRandomValues(new Uint8Array(16))
  if (!bytes) return undefined
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, n => n.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
