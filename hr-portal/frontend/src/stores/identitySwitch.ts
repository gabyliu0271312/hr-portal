import { ref, shallowRef } from 'vue'
import type { PersonAvatarFields } from '@/components/ui/personAvatar'

export interface EmployeeSwitchSession {
  session_id: string
  session_token: string
  expires_at: string
  effective_identity: { employee_no: string; display_name: string } & PersonAvatarFields
  mode: 'TARGET_POLICY'
}

export const employeeSwitchSession = shallowRef<EmployeeSwitchSession | null>(null)
export const employeeSwitchEpoch = ref(0)
export const employeeSwitchTransitioning = ref(false)
export const employeeSwitchNotice = ref('')
export const employeeSwitchRequests = new Set<AbortController>()

let leavingEpoch: number | undefined

async function leaveExpiredView(epoch: number) {
  leavingEpoch = epoch
  employeeSwitchTransitioning.value = true
  try {
    const { default: router } = await import('@/router')
    if (epoch === employeeSwitchEpoch.value) await router.replace('/performance/workbench')
  } finally {
    if (leavingEpoch === epoch) {
      leavingEpoch = undefined
      employeeSwitchTransitioning.value = false
    }
  }
}

export function clearEmployeeSwitch(message = '') {
  if (leavingEpoch !== undefined) {
    leavingEpoch = undefined
    employeeSwitchTransitioning.value = false
  }
  const expired = message && employeeSwitchSession.value && !employeeSwitchTransitioning.value
  employeeSwitchEpoch.value += 1
  if (expired) void leaveExpiredView(employeeSwitchEpoch.value)
  employeeSwitchSession.value = null
  employeeSwitchNotice.value = message
  for (const controller of employeeSwitchRequests) controller.abort()
  employeeSwitchRequests.clear()
}

export function setEmployeeSwitch(session: EmployeeSwitchSession) {
  clearEmployeeSwitch()
  employeeSwitchSession.value = session
}
