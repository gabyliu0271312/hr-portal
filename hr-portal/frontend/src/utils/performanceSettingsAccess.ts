import type { PerformanceAccessContext } from '@/api/performance'

export function canAccessSettingsPage(context: PerformanceAccessContext | null, name: string): boolean {
  if (!context || context.switch_session_id || context.operator_user_id) return false
  const permissions = context.permission_codes
  if (name === 'PerformanceCycles' || name === 'PerformanceProjectEdit') {
    return permissions.includes('performance.cycles.manage') || (
      permissions.includes('performance.projects.manage') &&
      !!context.role_grants?.some(grant => grant.scope_type === 'PROJECT' && grant.scope_ref)
    )
  }
  if (name.startsWith('PerformanceCycle') || name === 'PerformanceProjectCreate' || name === 'PerformanceActivityFocusPeopleDetail') {
    return permissions.includes('performance.cycles.manage')
  }
  if (name.startsWith('PerformancePermissionRole') || name === 'PerformancePermissionAuthorization') {
    return permissions.includes('performance.authorization.manage')
  }
  return permissions.includes('performance.configuration.manage')
}

export function settingsHome(context: PerformanceAccessContext | null) {
  return ['PerformanceCycles', 'PerformancePermissionRoles', 'PerformanceTemplates'].find(name => canAccessSettingsPage(context, name))
}

export function canManagePerformanceSettings(context: PerformanceAccessContext | null) {
  return !!settingsHome(context)
}
