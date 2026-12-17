import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi, type MeResp, type MenuItem, type UserInfo } from '@/api/auth'
import { getToken, setToken } from '@/api/client'
import { employeeSwitchSession } from './identitySwitch'
import { getPerformanceToken } from '@/utils/performanceFeishu'
import { performanceApi, type PerformanceAccessContext } from '@/api/performance'

export const useUserStore = defineStore('user', () => {
  const user = ref<UserInfo | null>(null)
  const roles = ref<string[]>([])
  const menus = ref<MenuItem[]>([])
  const canEnterPerformanceIndependently = ref(false)
  const standalone = ref(Boolean(getPerformanceToken()))
  const performanceContext = ref<PerformanceAccessContext | null>(null)
  const loading = ref(false)

  function installSession(token: string, app: 'portal' | 'performance') {
    if (!token) throw new Error('登录响应缺少令牌')
    clearIdentity()
    setToken(token, app)
    standalone.value = app === 'performance'
  }

  async function loginPerformance(code: string, state: string, isCurrent = () => true) {
    const result = await authApi.performanceFeishuCallback(code, state)
    if (!isCurrent()) return
    installSession(result.access_token, 'performance')
    const context = await refreshPerformance()
    if (!context.portal_entry_permissions.includes('performance.app')) throw new Error('当前身份没有绩效应用权限')
  }

  async function refreshPerformance() {
    const token = getPerformanceToken()
    if (!token) throw new Error('绩效会话不存在')
    if (performanceContext.value) performanceContext.value.can_switch_to_portal = false
    const context = await performanceApi.getAccessContext()
    if (getPerformanceToken() !== token) throw new Error('绩效会话已变更')
    performanceContext.value = context
    return context
  }

  async function switchToPortal() {
    const independent = getPerformanceToken()
    const source = getToken('performance')
    if (!source) return false
    const result = await authApi.switchToPortal()
    if (!result.access_token || source !== getToken('performance') || result.access_token === independent) return false
    const me = await authApi.me(result.access_token)
    if (source !== getToken('performance') || !me.user.is_active) return false
    installSession(result.access_token, 'portal')
    applyMe(me)
    return true
  }

  const isLoggedIn = computed(() => user.value !== null)
  const isSuperAdmin = computed(() => roles.value.includes('超级管理员'))

  /** 顶级菜单（parent_id 为 null） */
  const topMenus = computed(() =>
    menus.value
      .filter((m) => m.parent_id === null)
      .sort((a, b) => a.order - b.order)
  )

  /** 给定 parent，返回其直接子菜单 */
  function childrenOf(parentId: number): MenuItem[] {
    return menus.value
      .filter((m) => m.parent_id === parentId)
      .sort((a, b) => a.order - b.order)
  }

  /** 检查是否对某菜单有某操作 */
  function hasOp(code: string, op: 'C' | 'U' | 'D' | 'E'): boolean {
    const m = menus.value.find((x) => x.code === code)
    if (!m) return false
    return op === 'C'
      ? m.can_create
      : op === 'U'
        ? m.can_update
        : op === 'D'
          ? m.can_delete
          : m.can_export
  }

  async function login(login_name: string, password: string): Promise<void> {
    loading.value = true
    try {
      const resp = await authApi.login(login_name, password)
      installSession(resp.access_token, 'portal')
      await refresh()
    } finally {
      loading.value = false
    }
  }

  async function loginByFeishu(code: string): Promise<void> {
    loading.value = true
    try {
      const resp = await authApi.feishuCallback(code)
      installSession(resp.access_token, 'portal')
      await refresh()
    } finally {
      loading.value = false
    }
  }

  function applyMe(me: MeResp) {
    user.value = me.user
    roles.value = me.roles
    menus.value = me.menus
    canEnterPerformanceIndependently.value = me.can_enter_performance_independently === true
  }

  async function refreshAppAccess(fromPerformance: boolean) {
    if (employeeSwitchSession.value) return false
    if (standalone.value) return (await refreshPerformance()).can_switch_to_portal === true
    if (fromPerformance && (await performanceApi.getAccessContext()).can_switch_to_portal !== true) return false
    const token = getToken()
    if (!token) return false
    const me = await authApi.me()
    if (token !== getToken() || !me.user.is_active) return false
    applyMe(me)
    return true
  }

  async function refresh(): Promise<MeResp | null> {
    const token = getToken()
    if (!token) return null
    try {
      const me = await authApi.me()
      if (getToken() !== token) return null
      applyMe(me)
      return me
    } catch {
      if (getToken() === token) reset()
      return null
    }
  }

  async function logout() {
    const token = getToken('performance')
    try {
      if (standalone.value) await authApi.performanceFeishuLogout()
      else await authApi.logout()
    } catch {
      /* 忽略 */
    }
    if (token === getToken('performance')) reset()
  }

  function clearIdentity() {
    canEnterPerformanceIndependently.value = false
    standalone.value = false
    performanceContext.value = null
    user.value = null
    roles.value = []
    menus.value = []
  }

  function reset(app: 'portal' | 'performance' = 'portal') {
    clearIdentity()
    setToken(null, app)
  }

  return {
    refreshAppAccess, standalone, performanceContext, refreshPerformance, loginPerformance, switchToPortal, clearIdentity, canEnterPerformanceIndependently,
    user,
    roles,
    menus,
    loading,
    isLoggedIn,
    isSuperAdmin,
    topMenus,
    childrenOf,
    hasOp,
    login,
    loginByFeishu,
    refresh,
    logout,
    reset,
  }
})