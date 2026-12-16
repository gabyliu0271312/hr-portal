import type { PerformanceReviewNode } from '@/api/performance'

export function performanceTaskEntryRoute(node: Partial<PerformanceReviewNode> & Pick<PerformanceReviewNode, 'node_id'>, projectId: number | undefined, employeeNo?: string) {
  if (node.entry_mode !== 'template_task' || !node.task_id) return null
  const routes: Record<string, string> = {
    work_summary: '/performance/review/self-summary',
    evaluation: '/performance/review/template-task',
    reviewer_360_invite: '/performance/review/template-task',
    reviewer_360_confirm: '/performance/review/template-task',
    calibration: '/performance/review/template-task',
    result_communication: '/performance/review/template-task',
    result_reconsideration: '/performance/review/template-task',
  }
  const path = node.task_kind ? routes[node.task_kind] : undefined
  return path ? `${path}?task_id=${encodeURIComponent(String(node.task_id))}&project_id=${encodeURIComponent(String(projectId || ''))}&node=${encodeURIComponent(node.node_id)}${employeeNo ? `&employee_no=${encodeURIComponent(employeeNo)}` : ''}${node.draft_choice ? `&draft_choice=${node.draft_choice}` : ''}` : null
}
