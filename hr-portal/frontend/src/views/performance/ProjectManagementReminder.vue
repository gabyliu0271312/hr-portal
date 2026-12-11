<template>
  <main class="project-reminder-page">
    <PerformanceTaskHeader :title="title" @back="goBack" />
    <div class="project-reminder-page__body">
      <p v-if="error" role="alert">{{ error }}</p>
      <PerformanceReminderPanel v-else
        :key="scopeKey"
        :context="context"
        :filter-options-provider="filterOptionsProvider"
        :filter-preset-provider="filterPresetProvider"
        :mode="executorMode ? 'communication-executor' : 'cycle-remind'"
        :provider="executorMode ? executorProvider : undefined"
        :stable-loading="!resultKind"
        :use-member-picker="!executorMode"
        :select-all-available="!executorMode"
        selection-bar-target="body"
        :description="description"
        @open-task="openTask"
      />
    </div>
  </main>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { performanceFilterPresetApi, projectManagementApi, resultViewApi, type PerformanceFilterPresetScope, type PerformanceMemberFilters, type ProjectManagementCompletionNode } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { useRoute, useRouter } from 'vue-router'
import PerformanceTaskHeader from '@/components/performance/PerformanceTaskHeader.vue'
import PerformanceReminderPanel from '@/components/performance/PerformanceReminderPanel.vue'
import type { ReminderContext, ReminderPerson, ReminderProvider } from '@/components/performance/performanceReminder'
import { performanceTaskEntryRoute } from '@/components/performance/performanceTaskEntry'

const route = useRoute()
const router = useRouter()
const nodeKey = computed(() => String(route.query.node_key || 'manager-review'))
const cycleId = computed(() => Number(route.query.cycle_id || 0))
const department = computed(() => String(route.query.department || ''))
const resultKind = computed(() => route.query.source === 'team-results' ? 'team' as const : undefined)
const executorMode = computed(() => route.query.source === 'communication-executor')
const noticeKey = computed(() => typeof route.query.notice === 'string' ? route.query.notice : '')
const scopeKey = computed(() => JSON.stringify([cycleId.value, nodeKey.value, department.value, resultKind.value, route.query.management_role, route.query.project_id, employeeSwitchEpoch.value, executorMode.value, noticeKey.value]))
const filterOptionsProvider = computed(() => {
  if (!cycleId.value || resultKind.value || route.query.project_id || executorMode.value) return undefined
  const id = cycleId.value
  return (key?: string, keyword?: string) => projectManagementApi.filterOptions(id, undefined, false, key, keyword)
})
const filterPresetProvider = computed(() => {
  if (!filterOptionsProvider.value) return undefined
  const role = route.query.management_role
  const scope: PerformanceFilterPresetScope = { cycle_id: cycleId.value, source: 'management', management_role: role === 'hrbp' || role === 'project_admin' ? role : undefined }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, filters: PerformanceMemberFilters) => performanceFilterPresetApi.save(scope, name, filters),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
})
const node = ref<ProjectManagementCompletionNode | null>(null)
const error = ref('')
let sequence = 0
const title = computed(() => executorMode.value ? '结果沟通' : String(route.query.reminder_title || node.value?.title || '绩效任务'))
const description = computed(() => {
  if (executorMode.value) return '仅展示这条通知中仍待你完成的结果沟通任务'
  if (route.query.reminder_description) return String(route.query.reminder_description)
  if (!node.value) return ''
  const rate = route.query.completion_rate ? `${Number(route.query.completion_rate).toFixed(2)}%` : (node.value.completion_rate?.toFixed(2) ?? '--') + '%'
  const completed = route.query.completed ?? node.value.completed_count ?? '--'
  const total = route.query.total ?? node.value.total_count ?? '--'
  const deadline = node.value.deadline_at ? new Date(node.value.deadline_at).toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 16) + '（GMT+8）' : '--'
  return `完成率：${rate}　|　完成情况：${completed}/${total}　|　截止时间：${deadline}`
})
watch(() => [nodeKey.value, cycleId.value, route.query.management_role, route.query.project_id, executorMode.value, noticeKey.value], async () => {
  const current = ++sequence
  node.value = null
  error.value = ''
  if (executorMode.value) {
    if (!/^[0-9a-f]{64}$/.test(noticeKey.value) || !Number.isSafeInteger(cycleId.value) || cycleId.value < 1) error.value = '通知不存在或无权查看'
    return
  }
  if (route.query.reminder_title && route.query.reminder_description) return
  try {
    const result = resultKind.value
      ? await resultViewApi.overview(resultKind.value, cycleId.value)
      : await projectManagementApi.overview(cycleId.value)
    if (current === sequence) node.value = result.completion_nodes?.find(item => item.key === nodeKey.value) || null
  } catch { if (current === sequence) error.value = '绩效环节加载失败，请返回后重试' }
}, { immediate: true })
const context = computed<ReminderContext>(() => ({
  projectId: 0,
  cycleId: cycleId.value,
  nodeId: nodeKey.value,
  nodeType: nodeKey.value,
  reviewType: 'project_management_reminder',
  title: title.value,
  sectionTitle: executorMode.value ? '未完成的沟通任务' : '未完成的被评估人',
  departmentPath: department.value || undefined,
  resultKind: resultKind.value,
}))

const executorProvider: ReminderProvider = async ({ context, keyword, page, pageSize }) => {
  const result = await projectManagementApi.communicationNoticeTasks(noticeKey.value, context.cycleId, keyword, page, pageSize)
  return {
    ...result,
    items: result.items.map(task => ({ ...task, employee_no: '', job_family: null, job_category: null,
      job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null })),
    columns: [{ key: 'display_name', label: '姓名', locked: true }, { key: 'project_name', label: '项目' },
      { key: 'node_name', label: '环节' }, { key: 'status', label: '状态' }, { key: 'open_task', label: '操作', locked: true }],
    capabilities: { canRemind: false, canAuthorize: false, canTransfer: false, canExport: false },
  }
}

function openTask(row: ReminderPerson) {
  if (!executorMode.value || !row.node_id) return
  const target = performanceTaskEntryRoute({ node_id: row.node_id, task_id: Number(row.task_id), task_kind: 'result_communication', entry_mode: 'template_task' }, row.project_id)
  if (target) void router.push(target)
}

function goBack() {
  if (executorMode.value) {
    void router.push({ name: 'PerformanceReview', query: { cycle_id: String(cycleId.value) } })
    return
  }
  if (resultKind.value) {
    void router.push({ name: 'PerformanceReview', query: { cycle_id: String(cycleId.value), node: '__team-results__' } })
    return
  }
  void router.push({ name: 'PerformanceProjectManagement', query: { cycle_id: String(cycleId.value), management_role: route.query.management_role, project_id: route.query.project_id, view: String(route.query.view || ''), from_reminder: '1' } })
}
</script>

<style scoped>
:where(.project-management-page, .project-reminder-page, .authorization-records, .calibration-authorization) { font-family: 'Helvetica Neue', Tahoma, 'PingFang SC', 'Microsoft Yahei', Arial, 'Hiragino Sans GB', sans-serif; }

.project-reminder-page { position:relative; display: flex; width: 100vw; height: 100vh; min-width: 0; min-height: 0; flex-direction: column; overflow: hidden; background: var(--ui-page-background); color: var(--perf-n-900); }
.project-reminder-page__body { position: relative; z-index: 0; min-width: 0; min-height: 0; flex: 1; overflow: auto; padding: calc(var(--layout-topbar-height) + var(--spacing-5)) var(--spacing-6) var(--performance-tab-area-height); }
.project-reminder-page__body :deep(.performance-reminder-panel__heading) { margin-bottom: var(--spacing-4); }
</style>
