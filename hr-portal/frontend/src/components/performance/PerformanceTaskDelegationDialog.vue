<template>
  <PerformanceDialogShell v-model="open" :title="calibration ? '新建授权' : `${verb}他人处理`" :loading="locked" dialog-class="delegation-dialog">
    <template v-if="!calibration" #description>{{ action === 'TRANSFER' ? '转交后，原评估人将失去任务权限' : '授权后，原评估人在截止时间之前仍有该任务的操作权限。' }}</template>
    <PerformancePromptNotice v-if="calibration && readOnly" type="warning" multiline class="stage-notice" role="alert">校准任务已完成。授权后，被授权人仅有查看权限，无法修改被评估人的绩效结果。</PerformancePromptNotice>
    <PerformanceFormItem v-if="!calibration && displayedReviewees.length" label="被评估人">
      <div class="reviewee-tags"><PerformanceMemberIdentity v-for="reviewee in displayedReviewees" :key="`${reviewee.project_id}:${reviewee.employee_no}`" v-bind="personAvatarProps(reviewee)" :display-name="reviewee.display_name || reviewee.employee_no || ''" size="sm" tag /></div>
    </PerformanceFormItem>
    <PerformanceFormItem :label="calibration ? '授权给' : `${verb}给`" required>
      <PerformanceSearchSelect v-model="recipient" :options="options" open-on-search :placeholder="calibration ? '请选择被授权人' : '搜索成员'" aria-label="选择授权接收人" :disabled="locked || (loading && !allowRecipientSearchWhileLoading)" :loading="loading" />
    </PerformanceFormItem>
    <PerformanceFormItem v-if="!calibration && mapped" :label="`${verb}环节`" class="stage-field">
      <PerformancePromptNotice v-if="hasNoOriginReviewer" class="stage-notice" type="warning">存在无原处理人的任务：授权前需选择是否授权；无原处理人的任务不可转交。</PerformancePromptNotice>
      <PerformancePromptNotice v-else class="stage-notice" type="warning">请确保{{ verb }}对象有所选环节的操作资格，避免错误授权泄露敏感数据。</PerformancePromptNotice>
      <PerformanceDelegationStages :model-value="activeRole" :roles="roles" :stages="visibleStages" :selected="selectedStages" :selected-tasks="selectedTasks" :disabled="locked" @update:model-value="selectRole" @toggle="toggleStage" @toggle-task="toggleTask" />
    </PerformanceFormItem>
    <div v-if="!calibration" class="notification-setting"><span>通知原评估人任务将{{ verb }}他人处理</span><UiSwitch v-model="notifyOriginal" :disabled="locked" :aria-label="`通知原评估人任务将${verb}他人处理`" /></div>
    <template v-if="calibration">
      <PerformanceFormItem label="授权范围" class="scope-field">
        <template #label-extra><span class="scope-count">总人数：{{ filteredTasks.length }} 人</span></template>
        <PerformanceRadioGroup v-model="scopeMode" class="scope-options" :options="[{ value:'PARTIAL', label:'任务内的部分人员' },{ value:'ALL', label:'任务内的全部人员' }]" direction="vertical" gap="var(--spacing-2)" name="authorization-scope" aria-label="授权范围">
          <template #after-option="{ option }"><div v-if="option.value === 'PARTIAL' && scopeMode === 'PARTIAL'" class="scope-detail">
            <PerformanceRadioGroup v-model="scopeKind" class="scope-kind-options" :options="[{ value:'DIRECT_SUBORDINATES', label:'被授权人的全部实线下级' },{ value:'DEPARTMENT', label:'指定部门' },{ value:'PEOPLE', label:'指定人员' }]" direction="vertical" gap="var(--spacing-2)" name="authorization-scope-kind" aria-label="部分人员范围">
              <template #after-option="{ option: kind }">
                <div v-if="scopeKind === kind.value && kind.value !== 'DIRECT_SUBORDINATES'" class="scope-picker">
                  <PerformanceOrganizationTreeSelect v-if="kind.value === 'DEPARTMENT'" v-model="departments" :nodes="departmentNodes" placeholder="" aria-label="指定部门" popup-label="指定部门组织架构" description="筛选所选部门及其下级部门内的员工" selection-indicator="checkbox" :default-expanded="false" :disabled="locked" />
                  <PerformancePersonSelect v-else v-model="employees" :options="personOptions" multiple aria-label="指定人员" placeholder="请选择" open-on-search :remote-search="false" :disabled="locked" />
                </div>
              </template>
            </PerformanceRadioGroup>
          </div></template>
        </PerformanceRadioGroup>
      </PerformanceFormItem>
      <PerformanceFormItem v-if="hasDistributionRules !== false" label="强制 / 建议分布规则" required><PerformanceRadioGroup v-model="distribution" :options="distributionOptions" name="authorization-distribution" /></PerformanceFormItem>
      <div class="switch-setting"><span>允许继续授权他人校准</span><UiSwitch v-model="allowReauthorize" aria-label="允许继续授权他人校准" /></div>
      <p class="helper">开启后，被授权人和项目管理角色可以继续授权他人对校准范围内的人员进行校准</p>
      <div class="switch-setting"><span>协助授权时通知这项任务的直接父校准人</span><UiSwitch v-model="notifyOriginal" aria-label="协助授权时通知这项任务的直接父校准人" /></div>
    </template>
    <p v-if="requestMessage" class="error" role="status">{{ requestMessage }}</p>
    <UiButton v-if="pending.length" :disabled="locked" @click="retry">重试未确认项</UiButton>
    <ul v-if="pending.length" class="retry-details"><li v-for="entry in unresolved" :key="`${entry.request.project_id}:${entry.request.task_id}:${entry.request.action}`">{{ entry.request.action === 'TRANSFER' ? '转交' : '授权' }} · {{ entry.request.taskLabel || `${entry.request.project_id}:${entry.request.task_id}` }} → {{ entry.request.recipientLabel || entry.request.recipient }}</li></ul>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template #footer><div class="actions"><UiButton :disabled="locked" @click="open = false">取消</UiButton><UiButton variant="primary" :disabled="!canSubmit || locked" @click="openConfirmation">确定</UiButton></div></template>
  </PerformanceDialogShell>
  <PerformanceConfirmDialog v-model="confirmationOpen" appearance="delegation" confirm-variant="primary" :message="`确定${verb}吗?`" :description="`请确保${verb}对象有所选环节的操作资格，避免泄露敏感数据。`" cancel-text="取消" confirm-text="确定" :loading="saving" :confirm-disabled="!canSubmit || (noOriginTasks.length > 0 && !noOriginChoice)" @confirm="submit">
    <template v-if="noOriginTasks.length" #check><PerformanceDelegationNoOriginChoice v-model="noOriginChoice" :tasks="noOriginTasks" :recipient="options.find(option => option.value === recipient)?.label || String(recipient)" :disabled="saving" /></template>
  </PerformanceConfirmDialog>
</template>

<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { projectManagementApi, type PerformanceTaskDelegationTarget } from '@/api/performance'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import PerformanceDelegationStages from './PerformanceDelegationStages.vue'
import PerformanceDelegationNoOriginChoice from './PerformanceDelegationNoOriginChoice.vue'
import { useTaskDelegationRequests, type DelegationRequest } from './useTaskDelegationRequests'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceOrganizationTreeSelect from './PerformanceOrganizationTreeSelect.vue'
import type { PerformanceHrbpOrganizationNode } from '@/api/performance'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'
import UiSwitch from '../ui/UiSwitch.vue'

const props = defineProps<{ modelValue: boolean; action: 'AUTHORIZE' | 'TRANSFER'; tasks: Array<PerformanceTaskDelegationTarget & { source_rule_id?: string; source_authorization_id?: number; direct_supervisor_employee_no?: string; department_path?: string }>; calibration?: boolean; readOnly?: boolean; distributionLines?: string[]; hasDistributionRules?: boolean; allowRecipientSearchWhileLoading?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; completed: [count: number, notificationStatus?: string, recordId?: number | string, skippedCount?: number]; refresh: [] }>()
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const verb = computed(() => props.action === 'TRANSFER' ? '转交' : '授权')
const recipient = ref<string | string[] | null>(null)
type Person = { employee_no: string; display_name: string; department_path?: string; direct_supervisor_employee_no?: string }
const people = ref<Person[]>([])
const options = computed(() => people.value.map(person => ({ value: person.employee_no, label: person.display_name, subLabel: person.department_path, searchText: `${person.display_name} ${person.employee_no} ${person.department_path || ''}` })))
const scopeMode = ref('PARTIAL'), scopeKind = ref('DIRECT_SUBORDINATES'), distribution = ref('INHERIT')
const distributionOptions = computed(() => [{ value: 'INHERIT', label: '沿用此任务的分布规则', showInfo: true, info: (props.distributionLines?.length ? props.distributionLines : ['该任务未配置分布规则']) } as const, { value: 'NONE', label: '无需满足分布规则' } as const])
const departments = ref<string[]>([]), employees = ref<string | string[] | null>([])
const allowReauthorize = ref(false), notifyOriginal = ref(true), confirmationOpen = ref(false)
const selectedStages = ref<string[]>([]), selectedTasks = ref<string[]>([]), activeRole = ref(''), noOriginChoice = ref('')
const error = ref(''), loading = ref(false)
const { saving, message: requestMessage, pending, isUncertain, submit: sendRequests, retry: retryRequests, stop } = useTaskDelegationRequests((count, notification, id, skipped) => {
  confirmationOpen.value = false
  emit('completed', count, notification, id, skipped)
  if (!props.calibration) open.value = false
}, () => {
  confirmationOpen.value = false
  if (props.calibration) open.value = true
  emit('refresh')
}, !props.calibration)
const unresolved = computed(() => props.calibration ? pending.value.filter(entry => !entry.result) : pending.value)
defineExpose({ saving })
onBeforeUnmount(() => { if (props.calibration) stop() })
const locked = computed(() => saving.value || confirmationOpen.value)
const roles = computed(() => [...new Map(stageOptions.value.filter(option => option.role_key).map(option => [option.role_key!, { key: option.role_key!, label: option.role_label || option.role_key! }])).values()])
function isOtherReviewee(task: PerformanceTaskDelegationTarget) { return task.employee_no !== recipient.value }
const eligibleTasks = computed(() => props.tasks.filter(isOtherReviewee))
watch(recipient, no => {
  if (typeof no === 'string' && Array.isArray(employees.value)) employees.value = employees.value.filter(value => value !== no)
})
const departmentNodes = computed(() => {
  const roots: PerformanceHrbpOrganizationNode[] = []
  for (const task of eligibleTasks.value) {
    const segments = task.department_path?.split('/').filter(Boolean) || []
    let nodes = roots
    segments.forEach((label, index) => {
      const value = segments.slice(0, index + 1).join('/')
      let node = nodes.find(item => item.value === value)
      if (!node) { node = { value, label, level: index + 1, children: [] }; nodes.push(node) }
      nodes = node.children
    })
  }
  return roots
})
const personOptions = computed(() => eligibleTasks.value.filter(task => task.employee_no).map(task => ({ value: task.employee_no!, label: task.display_name || task.employee_no! })))
const reviewees = computed(() => [...new Map(props.tasks.filter(task => task.employee_no).map(task => [`${task.project_id}:${task.employee_no}`, task])).values()])
const displayedReviewees = computed(() => reviewees.value.filter(isOtherReviewee))
const mapped = computed(() => props.tasks.some(task => task.task_map !== undefined))
const hasNoOriginReviewer = computed(() => stageOptions.value.some(option => !option.handler_ref))
const stageOptions = computed(() => [...new Map(props.tasks.flatMap(task => (task.task_map || []).map(option => ({ ...option, project_id: task.project_id, employee_no: task.employee_no, display_name: task.display_name }))).map(option => [`${option.project_id}:${option.task_id}:${option.role_key}`, option])).values()])
function stageKey(option: typeof stageOptions.value[number]) { return `${option.role_key}:${option.stage_id || option.stage_key}` }
function taskKey(task: { project_id: number; task_id: number }) { return `${task.project_id}:${task.task_id}` }
function requestTaskLabel(task: PerformanceTaskDelegationTarget & { stage_label?: string; role_label?: string | null; role_key?: string | null }) { return `${task.display_name || task.employee_no || `项目${task.project_id}`} · ${task.stage_label || '原任务'} · ${task.role_label || task.role_key || ''}（${taskKey(task)}）` }
function actionable(option: typeof stageOptions.value[number]) { return Boolean(option.can_authorize && option.task_id && (props.action !== 'TRANSFER' || option.handler_ref)) }
const visibleStages = computed(() => {
  const keys = [...new Set(stageOptions.value.filter(option => option.role_key === activeRole.value).map(stageKey))]
  return keys.map(key => {
    const tasks = stageOptions.value.filter(option => stageKey(option) === key)
    const handlers = reviewees.value.length <= 1 && tasks.length > 1 ? tasks.map(task => ({ key: taskKey(task), label: task.handler_name || task.handler_ref || '无原处理人', disabled: !actionable(task) })) : []
    return { key, label: tasks[0].stage_label, disabled: !tasks.some(actionable), handlers }
  })
})
function selectRole(roleKey: string) {
  if (locked.value || activeRole.value === roleKey) return
  activeRole.value = roleKey; selectedStages.value = []; selectedTasks.value = []
}
function toggleStage(key: string, checked: boolean) {
  if (locked.value) return
  selectedStages.value = checked ? [...new Set([...selectedStages.value, key])] : selectedStages.value.filter(value => value !== key)
}
function toggleTask(key: string, checked: boolean) {
  if (!locked.value) selectedTasks.value = checked ? [...new Set([...selectedTasks.value, key])] : selectedTasks.value.filter(value => value !== key)
}
const evaluationTasks = computed(() => {
  const tasks = mapped.value ? stageOptions.value.filter(option => option.role_key === activeRole.value && selectedStages.value.includes(stageKey(option)) && actionable(option) && (!visibleStages.value.find(stage => stage.key === stageKey(option))?.handlers.length || selectedTasks.value.includes(taskKey(option)))) : props.tasks.filter(task => task.task_id)
  return [...new Map(tasks.map(task => [taskKey(task), task])).values()]
})
const filteredTasks = computed(() => {
  if (!props.calibration) return evaluationTasks.value.filter(isOtherReviewee)
  if (typeof recipient.value !== 'string') return []
  if (scopeMode.value === 'ALL') return eligibleTasks.value
  const selected = new Set(Array.isArray(employees.value) ? employees.value : []), paths = Array.isArray(departments.value) ? departments.value : []
  return eligibleTasks.value.filter(task => {
    const person = task.department_path || task.direct_supervisor_employee_no ? task : people.value.find(person => person.employee_no === task.employee_no)
    return scopeKind.value === 'PEOPLE' ? Boolean(task.employee_no && selected.has(task.employee_no)) : scopeKind.value === 'DEPARTMENT' ? Boolean(person?.department_path && paths.some(path => person.department_path === path || person.department_path!.startsWith(path + '/'))) : person?.direct_supervisor_employee_no === recipient.value
  })
})
const selectedEmployeeNos = computed(() => [...new Set(filteredTasks.value.flatMap(task => task.employee_no ? [task.employee_no] : []))])
const noOriginTasks = computed(() => props.action === 'AUTHORIZE' && !props.calibration ? [...new Map(stageOptions.value.filter(task => task.role_key === activeRole.value && !task.handler_ref && filteredTasks.value.some(selected => taskKey(selected) === taskKey(task))).map(task => [taskKey(task), task])).values()] : [])
const candidateTasks = computed(() => props.calibration ? props.tasks : evaluationTasks.value.length ? evaluationTasks.value : mapped.value ? stageOptions.value.filter(option => option.role_key === activeRole.value && actionable(option)) : props.tasks)
const requests = computed<DelegationRequest[]>(() => filteredTasks.value.map(task => ({ project_id: task.project_id, task_id: task.task_id, action: props.action, recipient: String(recipient.value), options: { ...(props.calibration ? { ...('source_rule_id' in task && task.source_rule_id ? { source_rule_id: task.source_rule_id as string } : {}), ...('source_authorization_id' in task && task.source_authorization_id ? { source_authorization_id: task.source_authorization_id as number } : {}), scope_mode: scopeMode.value as 'PARTIAL' | 'ALL', scope_kind: scopeKind.value, selected_employee_nos: scopeMode.value === 'PARTIAL' && scopeKind.value === 'PEOPLE' ? selectedEmployeeNos.value : [], department_paths: Array.isArray(departments.value) ? departments.value : [], distribution_mode: distribution.value, allow_reauthorize: allowReauthorize.value } : {}), notify_original: notifyOriginal.value, ...(noOriginTasks.value.some(item => taskKey(item) === taskKey(task)) && noOriginChoice.value ? { no_origin_reviewer_authorize: noOriginChoice.value === 'AUTHORIZE' } : {}) }, taskLabel: requestTaskLabel(task), recipientLabel: `${options.value.find(option => option.value === recipient.value)?.label || String(recipient.value)}（${String(recipient.value)}）` })))
const canSubmit = computed(() => typeof recipient.value === 'string' && options.value.some(option => option.value === recipient.value) && filteredTasks.value.length > 0 && !visibleStages.value.some(stage => selectedStages.value.includes(stage.key) && stage.handlers.length && !stage.handlers.some(handler => selectedTasks.value.includes(handler.key) && !handler.disabled)) && !loading.value && !error.value && !isUncertain(requests.value))
let version = 0
watch(() => [props.modelValue, props.action, props.tasks, props.calibration], () => {
  ++version; confirmationOpen.value = false
  if (pending.value.length || (props.calibration && saving.value)) return
  recipient.value = null; people.value = []; error.value = ''; noOriginChoice.value = ''; requestMessage.value = ''
  scopeMode.value = 'PARTIAL'; scopeKind.value = 'DIRECT_SUBORDINATES'; departments.value = []; employees.value = []; distribution.value = 'INHERIT'; allowReauthorize.value = false; notifyOriginal.value = true; selectedStages.value = []; selectedTasks.value = []
  activeRole.value = stageOptions.value.find(option => actionable(option) && option.role_key)?.role_key || roles.value[0]?.key || ''
}, { immediate: true, deep: true })
watch(() => JSON.stringify([props.modelValue, props.action, props.tasks, candidateTasks.value.map(task => [task.project_id, task.task_id])]), async () => {
  const current = ++version
  loading.value = false
  if ((props.calibration && saving.value) || (pending.value.length && isUncertain(requests.value))) return
  people.value = []; error.value = ''
  if (!props.modelValue) return
  const tasks = [...new Map(candidateTasks.value.map(task => [`${task.project_id}:${task.task_id}`, task])).values()]
  if (!tasks.length) { recipient.value = null; return }
  loading.value = true
  try {
    let lists: Array<Array<Person>>
    if (tasks.length > 1 && tasks.every(task => task.project_id === tasks[0].project_id)) {
      const groups = await projectManagementApi.delegationCandidatesBatch(tasks[0].project_id, tasks.map(task => task.task_id))
      const byTask = new Map(groups.map(group => [group.task_id, group.candidates]))
      lists = tasks.map(task => byTask.get(task.task_id) ?? [])
      if (tasks.some(task => !byTask.has(task.task_id))) {
        if (current === version) recipient.value = null
        return
      }
    } else {
      lists = await Promise.all(tasks.map(task => projectManagementApi.delegationCandidates(task.project_id, task.task_id)))
    }
    if (current !== version) return
    const candidates = new Map<string, Person>()
    const coverage = new Map<string, number>()
    for (const [index, list] of lists.entries()) {
      const reviewee = tasks[index].employee_no
      const covered = new Set<string>()
      if (reviewee) covered.add(reviewee)
      for (const person of list) {
        if (covered.has(person.employee_no)) continue
        covered.add(person.employee_no)
        if (!candidates.has(person.employee_no)) candidates.set(person.employee_no, person)
      }
      for (const no of covered) coverage.set(no, (coverage.get(no) || 0) + 1)
    }
    people.value = [...candidates.values()].filter(person => coverage.get(person.employee_no) === tasks.length)
    if (!people.value.some(person => person.employee_no === recipient.value)) recipient.value = null
  } catch { if (current === version) { recipient.value = null; error.value = '加载可授权人员失败，请重新打开后重试' } }
  finally { if (current === version) loading.value = false }
}, { immediate: true })
function openConfirmation() {
  if (!canSubmit.value || locked.value) return
  if (props.calibration) void submit()
  else confirmationOpen.value = true
}
async function submit() {
  if (!canSubmit.value || saving.value || (!props.calibration && !confirmationOpen.value) || (noOriginTasks.value.length && !noOriginChoice.value)) return
  const batch = requests.value
  if (props.calibration) open.value = false
  await sendRequests(batch)
}
function retry() {
  if (saving.value || !pending.value.length) return
  if (props.calibration) open.value = false
  void retryRequests()
}
</script>

<style scoped>
.reviewee-tags { display:flex; flex-wrap:wrap; gap:var(--spacing-1); }
.reviewee-tags :deep(.member-identity) { min-height:var(--spacing-6); }
.stage-notice { margin-bottom:var(--spacing-3); }
.stage-notice :deep(.prompt-notice__text) { margin-bottom:0; padding-right:var(--spacing-3); white-space:normal; }
.stage-field { margin-bottom:0; }
.notification-setting { display:flex; align-items:center; gap:var(--spacing-1); margin-top:var(--spacing-5); font-weight:var(--font-weight-medium); line-height:var(--input-line-height); }
.retry-details { margin:var(--spacing-3) 0; padding-left:var(--spacing-5); color:var(--color-text-secondary); font-size:var(--font-size-md); overflow-wrap:anywhere; }
.error { color:var(--color-text-danger-strong); font-size:var(--font-size-md); }
.actions { display:flex; justify-content:flex-end; gap:var(--performance-dialog-footer-button-gap); }
.scope-count { margin-left:auto; color:var(--color-text-secondary); font-size:var(--font-size-md); font-weight:var(--font-weight-normal); }
.scope-options, .scope-kind-options { display:flex; width:100%; }
.scope-options :deep(.performance-radio-entry), .scope-kind-options :deep(.performance-radio-entry) { flex-direction:column; align-items:stretch; width:100%; }
.scope-options :deep(.performance-radio-after), .scope-kind-options :deep(.performance-radio-after) { display:block; margin-left:0; }
.scope-field :deep(.performance-form-item__label) { margin-bottom:var(--spacing-4); }
.scope-detail { margin:var(--spacing-1) var(--spacing-6) 0; padding:var(--spacing-4); border-radius:var(--radius-md); background:var(--color-bg-page); }
.scope-picker { margin:var(--spacing-2) 0 0 var(--spacing-6); }
.switch-setting { display:flex; align-items:center; gap:var(--spacing-1); margin-top:var(--spacing-4); font-weight:var(--font-weight-medium); line-height:var(--input-line-height); }
.helper { color:var(--color-text-secondary); font-size:var(--font-size-md); line-height:var(--input-line-height); margin:0 0 var(--spacing-4); }
</style>
