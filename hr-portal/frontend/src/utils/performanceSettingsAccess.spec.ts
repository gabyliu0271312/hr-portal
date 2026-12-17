import { describe, expect, it } from 'vitest'
import { canAccessSettingsPage, canManagePerformanceSettings, settingsHome } from './performanceSettingsAccess'

const context = (permissions: string[]) => ({
  subject_type: 'PORTAL_USER' as const, subject_id: 8, display_name: '绩效管理员', account_type: null,
  portal_entry_permissions: ['performance.app'], permission_codes: permissions,
})

describe('canManagePerformanceSettings', () => {
  it('拒绝仅有旧菜单、空范围、无身份和模拟身份', () => {
    expect(canManagePerformanceSettings({ ...context([]), portal_entry_permissions: ['performance.admin'] })).toBe(false)
    expect(canManagePerformanceSettings(context(['performance.projects.manage']))).toBe(false)
    expect(canManagePerformanceSettings(null)).toBe(false)
    expect(canManagePerformanceSettings({ ...context(['performance.cycles.manage']), switch_session_id: 'switch' })).toBe(false)
  })
  it('项目范围不开放周期及全局配置', () => {
    const project = { ...context(['performance.projects.manage']), role_grants: [{ code: 'performance.project_admin', scope_type: 'PROJECT', scope_ref: 'p' }] }
    expect(settingsHome(project)).toBe('PerformanceCycles')
    expect(canAccessSettingsPage(project, 'PerformanceProjectEdit')).toBe(true)
    for (const page of ['PerformanceProjectCreate', 'PerformanceCycleEdit', 'PerformancePermissionRoles', 'PerformanceSystemNotifications']) {
      expect(canAccessSettingsPage(project, page)).toBe(false)
    }
  })
  it('按实际业务权限选择落地页', () => {
    expect(settingsHome(context(['performance.cycles.manage']))).toBe('PerformanceCycles')
    expect(settingsHome(context(['performance.authorization.manage']))).toBe('PerformancePermissionRoles')
    expect(settingsHome(context(['performance.configuration.manage']))).toBe('PerformanceTemplates')
  })
})
