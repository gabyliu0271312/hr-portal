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
        mode="cycle-remind"
        :stable-loading="!resultKind"
        use-member-picker
        select-all-available
        selection-bar-target="body"
        :description="description"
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
import type { ReminderContext } from '@/components/performance/performanceReminder'

const route = useRoute()
const router = useRouter()
const nodeKey = computed(() => String(route.query.node_key || 'manager-review'))
const cycleId = computed(() => Number(route.query.cycle_id || 0))
const department = computed(() => String(route.query.department || ''))
const resultKind = computed(() => route.query.source === 'team-results' ? 'team' as const : undefined)
const scopeKey = computed(() => JSON.stringify([cycleId.value, nodeKey.value, department.value, resultKind.value, route.query.management_role, route.query.project_id, employeeSwitchEpoch.value]))
const filterOptionsProvider = computed(() => {
  if (!cycleId.value || resultKind.value || route.query.project_id) return undefined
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
const title = computed(() => String(route.query.reminder_title || node.value?.title || '绩效任务'))
const description = computed(() => {
  if (route.query.reminder_description) return String(route.query.reminder_description)
  if (!node.value) return ''
  const rate = route.query.completion_rate ? `${Number(route.query.completion_rate).toFixed(2)}%` : (node.value.completion_rate?.toFixed(2) ?? '--') + '%'
  const completed = route.query.completed ?? node.value.completed_count ?? '--'
  const total = route.query.total ?? node.value.total_count ?? '--'
  const deadline = node.value.deadline_at ? new Date(node.value.deadline_at).toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 16) + '（GMT+8）' : '--'
  return `完成率：${rate}　|　完成情况：${completed}/${total}　|　截止时间：${deadline}`
})
watch(() => [nodeKey.value, cycleId.value, route.query.management_role, route.query.project_id], async () => {
  const current = ++sequence
  node.value = null
  error.value = ''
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
  sectionTitle: '未完成的被评估人',
  departmentPath: department.value || undefined,
  resultKind: resultKind.value,
}))

function goBack() {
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
