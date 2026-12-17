export const triggers = [
  { value: 'SCHEDULED', label: '定时调度', aliases: ['SCHEDULE', 'CRON'] },
  { value: 'MANUAL', label: '手动触发', aliases: [] },
  { value: 'EVENT', label: '事件触发', aliases: ['WEBHOOK', 'PLATFORM_EVENT'] },
]

export function triggerKind(type: string) {
  const key = type.toUpperCase()
  return triggers.find(t => t.value === key || t.aliases.includes(key))?.value || key
}

export function triggerLabel(type: string) {
  return triggers.find(t => t.value === triggerKind(type))?.label || type
}

export const statuses = [
  { value: 'SUCCESS', label: '成功', variant: 'success' },
  { value: 'PARTIAL_SUCCESS', label: '部分成功', variant: 'yellow' },
  { value: 'FAILED', label: '失败', variant: 'danger' },
  { value: 'RUNNING', label: '运行中', variant: 'blue' },
  { value: 'PENDING', label: '待执行', variant: 'neutral' },
  { value: 'WAITING_APPROVAL', label: '待审批', variant: 'yellow' },
  { value: 'CANCELLED', label: '已取消', variant: 'neutral' },
  { value: 'TIMEOUT', label: '超时', variant: 'danger' },
] as const

export function runStatus(status: string) {
  return statuses.find(s => s.value === status) || { label: status, variant: 'neutral' as const }
}
