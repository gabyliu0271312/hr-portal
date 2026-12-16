<template>
  <component :is="referencePage ? UiSurface : UiDrawerShell" v-bind="shellProps" @update:model-value="open = $event" @close="emit('close')" @closed="emit('closed')">
    <template v-if="!referencePage" #header>
      <div class="performance-review-evaluation-drawer__person">
        <PerformanceReviewPersonHeader :person="displayPerson" @translate="notifyTranslationUnavailable" @translate-menu="notifyTranslationUnavailable" @copy-link="emit('copy-link')"><template #actions-end><PerformanceMemberMoreMenu v-if="managementMember" :member="managementMember" :deferred="task?.member_actions_deferred" :status-text="actionsStatus" @request="loadActions" @authorize="onMoreAuthorize" @transfer="onMoreTransfer" @delete="deleteOpen = true" /></template></PerformanceReviewPersonHeader>
        <PerformancePromptNotice v-if="showResultNotices && task?.opened_at" type="info" multiline class="performance-review-evaluation-drawer__opening">
          <template v-if="task.opening_method === 'manual' && task.opened_by">本次绩效结果已由 <PerformanceMemberIdentity notice :display-name="task.opened_by" /> 在 {{ formatDate(task.opened_at) }} 开通。</template>
          <template v-else>本次绩效结果已于 {{ formatDate(task.opened_at) }} 开通</template>
        </PerformancePromptNotice>
      </div>
    </template>
    <header v-if="referencePage && task && !error" class="performance-review-evaluation-drawer__reference-header">
      <h1>{{ task.cycle?.name || '绩效详情' }}</h1>
      <PerformanceReviewPersonHeader :person="displayPerson" reference />
    </header>
    <div class="performance-review-evaluation-drawer__scroll">
      <PerformanceLineTabs v-model="selectedTab" :tabs="referencePage && (!task || error) ? [] : tabs" evaluation label="评估详情页签" sticky>
        <section v-if="!loading && !error && historyReference" class="performance-review-evaluation-drawer__tab-content performance-review-evaluation-drawer__tab-content--history">
          <PerformanceReferenceContent :reference="historyReference" />
        </section>
        <section v-else-if="task?.management_tabs && !loading && !error && managementTab" class="performance-review-evaluation-drawer__tab-content">
          <div class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title"><span>{{ managementTab.node_name }}</span><PerformanceChangeHistory v-if="managementTab.reconsideration?.history.length || managementTab.result_history?.length" :key="managementTab.key" :history="managementTab.reconsideration?.history || managementTab.result_history || []" :sections="managementTab.reconsideration?.form_schema || managementTab.form_schema" :employee-no="displayPerson.employee_no" :node-name="managementTab.node_name" /></div>
            <PerformancePromptNotice v-if="stageDeadlinePassed" type="warning" multiline role="status" class="performance-review-evaluation-drawer__stage-deadline">
              <template #icon><PerformanceWarningFilledIcon inline /></template>
              该环节已于 {{ formatDate(managementTab.deadline_at) }} 截止；如有疑问，请联系你的 HRBP。
            </PerformancePromptNotice>
            <PerformanceReconsiderationDetail :key="managementTab.key" v-if="managementTab.reconsideration" :detail="managementTab.reconsideration" :employee-no="displayPerson.employee_no" :node-name="managementTab.node_name" :readonly="referencePage" @edit="editReconsideration" @remind="remindReconsideration" />
            <PerformanceLockedEvaluationContent v-else-if="managementTabLocked && !lockedEmptyFinal" :sections="managementTab.form_schema" :answers="managementTab.answers" :comparison="managementTab.comparison" :task-id="managementTab.task_id" :submissions="managementTab.answer_submissions" :anonymous="managementTabAnonymous" :completion-message="lockedFinalCompletionMessage" />
            <template v-else>
            <PerformanceReviewCompletionNotice v-if="lockedEmptyFinal && !stageDeadlinePassed" :editable="false" variant="evaluation-drawer" :message="FINAL_RESULT_LOCKED_MESSAGE" />
            <PerformanceReviewCompletionNotice v-for="(message, index) in managementCompletionMessages" :key="index" :task-id="currentManagementTab ? task?.task_id ?? undefined : managementTab.task_id ?? undefined" :task-kind="managementTab.task_kind" :employee-no="displayPerson.employee_no" :editable="managementTabEditable && index === managementCompletionMessages.length - 1" variant="evaluation-drawer" compact-action :message="message" @edit="edit" />
            <PerformanceReferenceContent v-if="!lockedEmptyFinal && (!stageView || managementTab.kind === 'okr' || managementTab.kind === 'reviewer_360' || managementTab.form_schema.length || managementTab.status === 'completed')" :reference="managementTab" :readonly="referencePage" @retry-okr="load" @fill="fillReference" @remind="forwardReminder" />
            <div v-else class="performance-stage-empty">
              <img v-if="managementStageNotStarted" src="/performance-not-started.svg" alt="" width="120" height="121">
              <img v-else src="/performance-no-submit.svg" alt="" width="120" height="120">
              <p>{{ managementStageNotStarted ? '未开始' : '暂未提交' }}</p>
              <div v-if="!referencePage && !managementStageNotStarted && !managementTabLocked" class="performance-stage-empty__actions">
                <UiButton v-if="stageView?.can_fill" variant="primary" class="performance-stage-empty__fill" @click="fillStage">填写评估</UiButton>
                <PerformanceReminderButton v-else-if="stageView?.can_remind" @click="openRemind" />
              </div>
            </div>
            </template>
          </div>
        </section>
        <section v-else-if="loading || error || activeTab === 'evaluation'" class="performance-review-evaluation-drawer__tab-content">
          <PerformanceLoadingIndicator v-if="loading" class="performance-review-evaluation-drawer__loading" :class="{ 'performance-review-evaluation-drawer__card': !referencePage }" label="正在加载评估内容" />
          <div v-else-if="error" class="performance-review-evaluation-drawer__state performance-review-evaluation-drawer__state--error" role="alert">
            <p>{{ error }}</p>
            <UiButton v-if="!readDenied" variant="primary" @click="load">重新加载</UiButton>
          </div>
          <div v-else class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title"><span>{{ title }}</span><PerformanceChangeHistory v-if="task?.reconsideration?.history.length || task?.result_history?.length" :history="task.reconsideration?.history || task.result_history || []" :sections="task.reconsideration?.form_schema || task.form_schema" :employee-no="displayPerson.employee_no" :node-name="title" /></div>
            <PerformanceReconsiderationDetail v-if="task?.reconsideration" :detail="task.reconsideration" :employee-no="displayPerson.employee_no" :node-name="title" :readonly="referencePage" @edit="editReconsideration" @remind="remindReconsideration" />
            <template v-else-if="unsubmittedCalibrationResult">
              <PerformancePromptNotice v-if="calibrationDeadlinePassed" type="warning" multiline role="status">
                <template #icon><PerformanceWarningFilledIcon inline /></template>
                该环节已于 {{ formatDate(task?.deadline_at) }} 截止；如有疑问，请联系你的 HRBP。
              </PerformancePromptNotice>
              <div class="performance-stage-empty">
                <img v-if="unsubmittedCalibrationResult.status === 'not_started'" src="/performance-not-started.svg" alt="" width="120" height="121">
                <img v-else src="/performance-no-submit.svg" alt="" width="120" height="120">
                <p>{{ unsubmittedCalibrationResult.status === 'not_started' ? '未开始' : '暂未提交' }}</p>
                <div v-if="!referencePage && unsubmittedCalibrationResult.status !== 'not_started'" class="performance-stage-empty__actions">
                  <UiButton v-if="taskEditable" variant="primary" @click="fillCalibrationResult">填写评估</UiButton>
                  <PerformanceReminderButton v-else-if="!calibrationDeadlinePassed && calibrationReminderTarget" @click="remindCalibrationResult" />
                </div>
              </div>
            </template>
            <PerformanceLockedEvaluationContent v-else-if="task?.final_result_locked" :sections="task.form_schema" :answers="task.answers" :comparison="task.comparison" :task-id="task.task_id" :submissions="task.answer_submissions" :anonymous="task.stage_views?.some(view => view.node_id === task?.node_id && view.anonymous)" />
            <template v-else>
            <PerformanceReviewCompletionNotice v-for="(message, index) in completionMessages" :key="index" :task-id="task?.task_id ?? undefined" :task-kind="task?.task_kind" :employee-no="displayPerson.employee_no" variant="evaluation-drawer" compact-action :editable="taskEditable && index === completionMessages.length - 1" :message="message" @edit="edit">
              <template v-if="multipleCalibrationAdjusters && index === completionMessages.length - 1" #additional>，有<CalibrationAdjusterList :key="`${task?.task_id}:${displayPerson.employee_no}:${task?.phase_id}`" :adjusters="calibrationAdjusters" /> 人同时校准此员工{{ calibrationCompletionSuffix }}。</template>
            </PerformanceReviewCompletionNotice>
            <PerformanceComparisonNotice :comparison="task?.comparison" :task-id="task?.task_id" readonly />
            <PerformanceTemplateRenderer mode="readonly" :sections="task?.form_schema || []" :answers="task?.answers || {}" />
            </template>
          </div>
        </section>
        <section v-else-if="activeReference" class="performance-review-evaluation-drawer__tab-content">
          <div class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title"><span>{{ activeReference.node_name }}</span><PerformanceChangeHistory v-if="activeReference.result_history?.length" :key="activeReference.key" :history="activeReference.result_history" :sections="activeReference.form_schema" :employee-no="displayPerson.employee_no" :node-name="activeReference.node_name" /></div>
            <PerformanceLockedEvaluationContent v-if="activeReference.final_result_locked" :sections="activeReference.form_schema" :answers="activeReference.answers" :comparison="activeReference.comparison" :task-id="activeReference.task_id" :submissions="activeReference.answer_submissions" :anonymous="task?.stage_views?.some(view => view.node_id === activeReference?.node_id && view.anonymous)" />
            <PerformanceReferenceContent v-else :reference="activeReference" :readonly="referencePage" @retry-okr="load" @fill="fillReference" @remind="forwardReminder" />
          </div>
        </section>
        <section v-else class="performance-review-evaluation-drawer__tab-content performance-review-evaluation-drawer__tab-placeholder">该页签内容将在后续迭代中开发</section>
      </PerformanceLineTabs>
    </div>
  </component>
  <PerformanceConfirmDialog v-if="!referencePage" v-model="deleteOpen" :message="'确定删除该人员吗？'" description="删除后，系统将清除本周期被评估人数据，且无法恢复。" cancel-text="保留" confirm-text="删除" @confirm="confirmDelete" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { ElMessage } from 'element-plus'
import { FINAL_RESULT_LOCKED_MESSAGE, performanceReviewApi, projectManagementApi, type PerformanceManagementDetail, type PerformanceReferenceTab, type PerformanceReviewMemberContext, type SelfSummaryPerson } from '@/api/performance'
import UiDrawerShell from '../ui/UiDrawerShell.vue'
import UiSurface from '../ui/UiSurface.vue'
import PerformanceLineTabs, { type PerformanceLineTab } from './PerformanceLineTabs.vue'
import PerformanceLockedEvaluationContent from './PerformanceLockedEvaluationContent.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceComparisonNotice from './PerformanceComparisonNotice.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import CalibrationAdjusterList from './calibration/CalibrationAdjusterList.vue'
import PerformanceReviewCompletionNotice, { type PerformanceCompletionMessage } from './PerformanceReviewCompletionNotice.vue'
import PerformanceReviewPersonHeader from './PerformanceReviewPersonHeader.vue'
import PerformanceReferenceContent from './PerformanceReferenceContent.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import PerformanceMemberMoreMenu, { type PerformanceMemberContext } from './PerformanceMemberMoreMenu.vue'
import PerformanceChangeHistory from './PerformanceChangeHistory.vue'
import PerformanceReconsiderationDetail from './PerformanceReconsiderationDetail.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'
import PerformanceWarningFilledIcon from './PerformanceWarningFilledIcon.vue'
import UiButton from '../ui/UiButton.vue'
import { supportsReminderSourceTask } from './performanceReminder'

type DrawerPerson = SelfSummaryPerson & PerformanceReviewMemberContext
const props = withDefaults(defineProps<{
  modelValue: boolean
  readonly?: boolean
  referencePage?: boolean
  memberManagement?: boolean
  memberListEntry?: boolean
  showResultNotices?: boolean
  lockedFinalNoticeScope?: 'current' | 'team'
  taskId?: number | string | null
  employeeNo?: string
  projectId?: number | string
  nodeName?: string
  activeTab?: string
  person?: Partial<DrawerPerson>
  detailLoader?: (tab?: string) => Promise<PerformanceManagementDetail>
  member?: PerformanceMemberContext | null
}>(), { readonly: false, taskId: null, employeeNo: '', projectId: undefined, nodeName: '', person: () => ({}), member: null })
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  'update:activeTab': [value: string]
  close: []
  closed: []
  edit: [payload: { task_id: string | number; employee_no: string; node_id?: string; node_name?: string; task_kind?: string; phase_id?: string | null; project_id?: number; draft_choice?: 'use' | 'discard' }]
  'copy-link': []
  remind: [reference: PerformanceReferenceTab, sourceTaskId?: number]
  authorize: [payload: PerformanceMemberContext]
  transfer: [payload: PerformanceMemberContext]
  delete: [payload: PerformanceMemberContext]
}>()
function notifyTranslationUnavailable() { ElMessage.info('当前尚未接入翻译服务，评估内容保留原文') }
const task = ref<PerformanceManagementDetail | null>(null)
const loading = ref(false)
const error = ref('')
const readDenied = computed(() => props.referencePage && error.value === '该绩效详情不可查看')
const deferredActions = ref<PerformanceManagementDetail['member_actions']>()
const actionsStatus = ref('')
let actionsSequence = 0
const managementMember = computed(() => {
  if (!props.memberManagement || !props.member || loading.value || error.value || !task.value) return null
  const actions = task.value.member_actions_deferred ? deferredActions.value : task.value.member_actions
  if (!actions && !task.value.member_actions_deferred) return null
  return { ...props.member, root_review_id: task.value.root_review_id ?? props.member.root_review_id, can_remove: actions?.can_remove === true, task_map: actions?.task_map ?? [] }
})
async function loadActions() {
  const member = managementMember.value
  const root = task.value?.root_review_id
  if (!task.value?.member_actions_deferred || !member || !root) return
  const sequence = ++actionsSequence
  deferredActions.value = undefined
  actionsStatus.value = '正在加载操作…'
  try {
    const actions = await projectManagementApi.memberActions(member.project_id, member.employee_no, root)
    if (sequence !== actionsSequence) return
    deferredActions.value = actions
    actionsStatus.value = actions.can_remove || actions.task_map.some(option => option.can_authorize) ? '' : '暂无可用操作'
  } catch {
    if (sequence === actionsSequence) actionsStatus.value = '操作加载失败，请重新打开'
  }
}
const activeTab = ref(props.activeTab || 'evaluation')
const deleteOpen = ref(false)
const selectedTab = computed({ get: () => activeReference.value?.key || activeTab.value, set: value => { activeTab.value = value; emit('update:activeTab', value) } })
let loadSequence = 0
let contextSequence = 0
const pendingDetails = new Map<string, Promise<PerformanceManagementDetail>>()
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const title = computed(() => task.value?.calibration_result?.node_name || task.value?.node_name || props.nodeName || '上级评估')
const shellProps = computed(() => props.referencePage ? { radius: 'all' as const, padding: '0', minWidth: '0' } : {
  modelValue: open.value, title: title.value, ariaLabel: '绩效评估详情', width: '720px', initialWidth: 1000,
  variant: 'evaluation' as const, bodyClass: 'performance-drawer__body--flush', resizable: true, minWidth: 720,
  mask: false, cacheKey: 'perf-drawer', keyboard: false,
})
const referenceTabs = computed(() => task.value?.reference_tabs || [])
const activeReference = computed<PerformanceReferenceTab | null>(() => referenceTabs.value.find(reference => reference.key === activeTab.value) || referenceTabs.value.find(reference => Boolean(reference.node_id) && reference.node_id === activeTab.value) || null)
const managementTab = computed(() => task.value?.management_tabs?.find(tab => tab.key === activeTab.value || tab.node_id === activeTab.value))
const historyReference = computed(() => {
  const selected = managementTab.value || activeReference.value
  return selected?.kind === 'more_reference' ? selected : null
})
const currentManagementTab = computed(() => Boolean(task.value?.task_id != null && managementTab.value && (task.value.node_id ? managementTab.value.node_id === task.value.node_id : managementTab.value.task_id === task.value.task_id)))
const managementTabEditable = computed(() => currentManagementTab.value && !managementTabLocked.value && taskEditable.value)
const managementTabLocked = computed(() => Boolean(managementTab.value?.final_result_locked || currentManagementTab.value && task.value?.final_result_locked || task.value?.stage_views?.some(view => view.node_id === managementTab.value?.node_id && view.final_result_locked)))
const lockedEmptyFinal = computed(() => props.memberListEntry && managementTabLocked.value && managementTab.value?.is_final_evaluation === true && managementTab.value.result_submitted === false)
const managementStageNotStarted = computed(() => !lockedEmptyFinal.value && managementTab.value?.status === 'not_started')
const stageView = computed(() => {
  const tab = managementTab.value
  if (!tab || tab.status === 'completed') return null
  return task.value?.stage_views?.find(view => view.node_id === tab.node_id) || null
})
const tabs = computed<PerformanceLineTab[]>(() => task.value?.management_tabs
  ? task.value.management_tabs.map(tab => ({ key: tab.key, label: tab.node_name }))
  : [
    { key: 'evaluation', label: title.value },
    ...referenceTabs.value.map(reference => ({ key: reference.key, label: reference.node_name })),
  ])
const managementTabAnonymous = computed(() => task.value?.stage_views?.some(view => view.node_id === managementTab.value?.node_id && view.anonymous))
function managementSubmissionMessage(submission: { display_name: string; submitted_at: string }, suffix: string): PerformanceCompletionMessage {
  return { before: '以下内容由 ', displayName: submission.display_name, after: ` 在 ${formatDate(submission.submitted_at)} 提交${suffix}` }
}
const managementCompletionMessages = computed<PerformanceCompletionMessage[]>(() => {
  const tab = managementTab.value
  if (!tab || managementTabLocked.value) return []
  if (managementTabAnonymous.value) return tab.submitted_at ? ['该评估内容已提交'] : []
  const submission = tab.answer_submissions?.at(-1)
  if (submission) {
    const deadlineAt = currentManagementTab.value ? task.value?.deadline_at : tab.deadline_at
    const deadline = formatDate(deadlineAt)
    const suffix = deadline && Date.parse(deadlineAt || '') < Date.now() ? `，该环节已在 ${deadline} 截止` : deadline && managementTabEditable.value ? `，你可在 ${deadline} 前继续编辑` : ''
    return [managementSubmissionMessage(submission, suffix)]
  }
  if (currentManagementTab.value && task.value?.submitted_at) return completionMessages.value
  return tab.submitted_at ? [`以下内容由 评估人 在 ${formatDate(tab.submitted_at)} 提交`] : []
})
const displayPerson = computed<DrawerPerson>(() => {
  if (task.value) return task.value.person
  const person = error.value ? undefined : props.member ?? props.person
  return { employee_no: props.employeeNo, display_name: error.value ? '' : person?.display_name || props.person.display_name || '', avatar_url: person?.avatar_url, avatar_fallback_text: person?.avatar_fallback_text }
})
const unsubmittedCalibrationResult = computed(() => {
  const result = task.value?.calibration_result
  return result && !result.submitted ? result : null
})
const calibrationReminderTarget = computed(() => {
  const result = unsubmittedCalibrationResult.value
  return result?.can_remind && result.task_id && result.task_id !== Number(task.value?.task_id) ? result.task_id : null
})
const calibrationDeadline = computed(() => task.value?.task_kind === 'calibration' ? Date.parse(task.value.deadline_at || '') : NaN)
const unsubmittedStageDeadline = computed(() => {
  const tab = managementTab.value
  if (!props.showResultNotices || !tab) return NaN
  if (!lockedEmptyFinal.value && (!tab.task_id || tab.kind === 'reviewer_360'
    || !(tab.task_kind === 'result_communication' || tab.is_final_evaluation)
    || (props.memberListEntry && tab.result_submitted === true)
    || tab.status === 'completed' || tab.submitted_at || tab.answer_submissions?.length)) return NaN
  return Date.parse(tab.deadline_at || '')
})
const lockedFinalDeadline = computed(() => {
  const tab = managementTab.value
  if (!props.lockedFinalNoticeScope || (props.lockedFinalNoticeScope === 'current' && !currentManagementTab.value)
    || !managementTabLocked.value || !tab?.is_final_evaluation
    || !(tab.status === 'completed' || tab.submitted_at || tab.answer_submissions?.length)) return NaN
  return Date.parse(tab.deadline_at || '')
})
const clock = ref(Date.now())
const stageDeadlinePassed = computed(() => clock.value > unsubmittedStageDeadline.value)
const lockedFinalCompletionMessage = computed<PerformanceCompletionMessage | undefined>(() => {
  const tab = managementTab.value
  if (!tab || !(clock.value > lockedFinalDeadline.value)) return
  const suffix = `，该环节已在 ${formatDate(tab.deadline_at)} 截止`
  if (managementTabAnonymous.value) return `该评估内容已提交${suffix}`
  const submission = tab.answer_submissions?.at(-1)
  if (submission) return managementSubmissionMessage(submission, suffix)
  return tab.submitted_at ? `以下内容由 评估人 在 ${formatDate(tab.submitted_at)} 提交${suffix}` : `该评估内容已提交${suffix}`
})
const calibrationDeadlinePassed = computed(() => clock.value > calibrationDeadline.value)
watch([calibrationDeadline, unsubmittedStageDeadline, lockedFinalDeadline], (deadlines, _, onCleanup) => {
  const hasUpcomingDeadline = () => deadlines.some(deadline => deadline >= clock.value)
  clock.value = Date.now()
  if (!hasUpcomingDeadline()) return
  const timer = window.setInterval(() => {
    clock.value = Date.now()
    if (!hasUpcomingDeadline()) window.clearInterval(timer)
  }, 1000)
  onCleanup(() => window.clearInterval(timer))
})
const taskEditable = computed(() => Boolean(!props.readonly && !props.referencePage && !task.value?.final_result_locked && task.value?.editable && task.value?.submit_allowed && !calibrationDeadlinePassed.value))
const calibrationAdjusters = computed(() => !props.referencePage && task.value?.task_kind === 'calibration' ? task.value.calibration_adjusters ?? [] : [])
const multipleCalibrationAdjusters = computed(() => calibrationAdjusters.value.length >= 2)
const calibrationCompletionSuffix = computed(() => {
  const deadline = formatDate(task.value?.deadline_at)
  return deadline && calibrationDeadlinePassed.value
    ? `，该环节已在 ${deadline} 截止`
    : deadline && taskEditable.value ? `，你可以在 ${deadline} 前继续编辑` : ''
})
const completionMessages = computed<PerformanceCompletionMessage[]>(() => {
  const current = task.value
  if (current?.final_result_locked) return []
  if (current?.stage_views?.some(view => view.node_id === current.node_id && view.anonymous)) return current.submitted_at ? ['该评估内容已提交'] : []
  const submission = current?.answer_submissions?.at(-1)
  const deadline = formatDate(current?.deadline_at)
  if (current?.task_kind !== 'calibration') {
    const submittedAt = formatDate(submission ? submission.submitted_at : current?.submitted_at)
    if (!submittedAt) return ['该评估内容已提交']
    const suffix = deadline && Date.parse(current?.deadline_at || '') < Date.now() ? `，该环节已在 ${deadline} 截止` : deadline && taskEditable.value ? `，你可在 ${deadline} 前继续编辑` : ''
    const after = ` 在 ${submittedAt} 提交${suffix}`
    return [submission ? { before: '以下内容由 ', displayName: submission.display_name, after } : `以下内容由 评估人${after}`]
  }
  const suffix = multipleCalibrationAdjusters.value ? '' : calibrationCompletionSuffix.value
  return [submission
    ? { before: '以下内容由 ', displayName: submission.display_name, after: `在 ${formatDate(submission.submitted_at)} 提交${suffix}` }
    : `以下为当前绩效结果${suffix}`]
})
function formatDate(value?: string | null) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(date)
  const part = (type: string) => parts.find(item => item.type === type)?.value || ''
  return `${part('year')}-${part('month')}-${part('day')} ${part('hour')}:${part('minute')}（GMT+8）`
}
function mergeTabs(previous: PerformanceReferenceTab[] | undefined, next: PerformanceReferenceTab[] | undefined) {
  return next?.map(tab => {
    const cached = previous?.find(item => item.key === tab.key)
    return tab.kind !== 'okr' && tab.content_loaded === false && cached && cached.content_loaded !== false ? cached : tab
  })
}
async function load() {
  const taskId = props.taskId
  if (!props.modelValue || (!props.detailLoader && (taskId === null || taskId === undefined || taskId === ''))) return
  const requestedTab = activeTab.value
  const selected = managementTab.value || activeReference.value
  const sequence = ++loadSequence
  if (task.value && (selected ? selected.kind !== 'okr' && selected.content_loaded !== false : requestedTab === 'evaluation')) {
    loading.value = false
    error.value = ''
    return
  }
  const context = contextSequence
  const tab = requestedTab === 'evaluation' ? undefined : requestedTab
  const key = tab || ''
  loading.value = true
  error.value = ''
  try {
    let pending = pendingDetails.get(key)
    if (!pending) {
      pending = props.detailLoader
        ? props.detailLoader(tab)
        : performanceReviewApi.templateTask(taskId!, props.employeeNo || undefined, { view: 'drawer', ...(tab ? { tab } : {}) })
      pendingDetails.set(key, pending)
      const request = pending
      void request.finally(() => { if (pendingDetails.get(key) === request) pendingDetails.delete(key) }).catch(() => {})
    }
    const loaded = await pending
    if (context !== contextSequence || !props.modelValue || sequence !== loadSequence) return
    task.value = {
      ...loaded,
      management_tabs: mergeTabs(task.value?.management_tabs, loaded.management_tabs),
      reference_tabs: mergeTabs(task.value?.reference_tabs, loaded.reference_tabs),
    }
    if (loaded.management_tabs) {
      const selected = loaded.management_tabs.find(tab => tab.key === activeTab.value || tab.node_id === activeTab.value)
      selectedTab.value = selected?.key || loaded.default_active_tab || loaded.management_tabs[0]?.key || 'evaluation'
    } else if (activeTab.value !== 'evaluation') {
      const selected = loaded.reference_tabs?.find(reference => reference.key === activeTab.value)
        || loaded.reference_tabs?.find(reference => Boolean(reference.node_id) && reference.node_id === activeTab.value)
      selectedTab.value = selected?.key || 'evaluation'
    }
  } catch (errorResponse) {
    const response = (errorResponse as { response?: { status?: number; data?: { detail?: string } } })?.response
    const detail = response?.data?.detail
    if (sequence === loadSequence) error.value = props.referencePage && [403, 404, 422].includes(response?.status ?? 0)
      ? '该绩效详情不可查看'
      : detail === 'CALIBRATION_SOURCE_NOT_READY'
      ? '终评或前一校准阶段尚未全部提交，请完成后重试'
      : detail === 'CALIBRATION_SOURCE_CONFLICT' ? '终评或前一校准阶段存在不一致的结果，请先核对后重试' : '评估内容加载失败，请稍后重试'
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}
const activeReconsideration = computed(() => managementTab.value?.reconsideration || (!task.value?.management_tabs ? task.value?.reconsideration : null))
function editReconsideration(choice?: 'use' | 'discard') {
  const detail = activeReconsideration.value
  if (!detail?.can_edit || detail.edit_task_id == null || detail.deadline_at && Date.parse(detail.deadline_at) < Date.now()) return
  emit('edit', { task_id: detail.edit_task_id, employee_no: displayPerson.value.employee_no, node_id: managementTab.value?.node_id || task.value?.node_id, node_name: managementTab.value?.node_name || title.value, task_kind: 'result_reconsideration', draft_choice: choice })
}
function remindReconsideration(taskId: number) {
  const tab = managementTab.value
  const detail = activeReconsideration.value
  if (!detail?.handlers.some(handler => handler.task_id === taskId && handler.can_remind)) return
  forwardReminder({ ...(tab || { key: 'evaluation', node_id: task.value?.node_id || '', node_name: title.value, status: 'pending' as const, form_schema: [], answers: {} }), employee_no: displayPerson.value.employee_no, task_id: taskId, can_remind: true })
}
function edit(choice?: 'use' | 'discard') {
  clock.value = Date.now()
  const current = task.value
  if (!current || current.task_id == null || !taskEditable.value) return
  emit('edit', { task_id: current.task_id, employee_no: displayPerson.value.employee_no, draft_choice: choice })
}
function fillCalibrationResult() {
  clock.value = Date.now()
  const current = task.value
  if (!unsubmittedCalibrationResult.value || !current || current.task_id == null || !taskEditable.value) return
  emit('edit', { task_id: current.task_id, employee_no: displayPerson.value.employee_no, task_kind: current.task_kind, node_id: current.node_id, phase_id: current.phase_id, project_id: current.project_id })
}
function remindCalibrationResult() {
  clock.value = Date.now()
  const result = unsubmittedCalibrationResult.value
  const target = calibrationReminderTarget.value
  if (!result || !target || taskEditable.value || calibrationDeadlinePassed.value) return
  forwardReminder({ key: 'evaluation', node_id: result.node_id, task_id: target, node_name: result.node_name, employee_no: displayPerson.value.employee_no, status: 'pending', form_schema: [], answers: {}, can_remind: true })
}
function fillStage() {
  const stage = stageView.value
  if (!stage || !task.value || managementTabLocked.value || stage.final_result_locked || !stage.can_fill || stage.task_id == null) return
  emit('edit', { task_id: stage.task_id, employee_no: displayPerson.value.employee_no, node_id: stage.node_id, task_kind: stage.task_kind || stage.node_type })
}
function fillReference(reference: PerformanceReferenceTab) {
  if (!reference.can_fill || !reference.task_id || !reference.task_kind || reference.final_result_locked || ['completed', 'not_started'].includes(reference.status)) return
  emit('edit', { task_id: reference.task_id, employee_no: reference.employee_no || displayPerson.value.employee_no, node_id: reference.node_id, task_kind: reference.task_kind, phase_id: reference.phase_id, project_id: reference.project_id || task.value?.project_id })
}
function forwardReminder(reference: PerformanceReferenceTab) {
  const source = task.value
  emit('remind', { ...reference, employee_no: reference.employee_no || displayPerson.value.employee_no }, source && supportsReminderSourceTask(source.task_kind) ? Number(source.task_id) || undefined : undefined)
}
function openRemind() {
  const stage = stageView.value
  const tab = managementTab.value
  if (!stage?.can_remind || !tab) return
  forwardReminder({ ...tab, task_id: stage.task_id ?? tab.task_id, can_remind: stage.can_remind })
}
function onMoreAuthorize(payload: PerformanceMemberContext) {
  emit('authorize', payload)
}
function onMoreTransfer(payload: PerformanceMemberContext) {
  emit('transfer', payload)
}
function confirmDelete() {
  if (!managementMember.value?.can_remove) return
  deleteOpen.value = false
  emit('delete', { ...managementMember.value })
}
watch(() => [props.modelValue, props.taskId, props.employeeNo, props.projectId, props.detailLoader, employeeSwitchEpoch.value], () => {
  ++contextSequence
  ++loadSequence
  ++actionsSequence
  deferredActions.value = undefined
  actionsStatus.value = ''
  pendingDetails.clear()
  task.value = null
  deleteOpen.value = false
  loading.value = false
  error.value = ''
  if (props.modelValue) {
    activeTab.value = props.activeTab || 'evaluation'
    void load()
  }
}, { immediate: true })
watch(activeTab, () => { if (props.modelValue) void load() })
watch(() => props.activeTab, value => { activeTab.value = value || 'evaluation' })
onBeforeUnmount(() => { ++contextSequence; ++loadSequence; ++actionsSequence; pendingDetails.clear() })
</script>

<style scoped>
.performance-review-evaluation-drawer__reference-header { padding: var(--spacing-5) var(--spacing-5) var(--spacing-3); }
.performance-review-evaluation-drawer__reference-header h1 { margin: 0 0 var(--spacing-4); font: var(--font-weight-semibold) var(--font-size-xl)/var(--page-title-line-height) var(--font-sans); }
.performance-review-evaluation-drawer__loading{min-block-size:var(--performance-evaluation-loading-min-height);border-radius:var(--ui-surface-radius-all)}
.performance-review-evaluation-drawer__person{width:100%;min-width:0;flex:1}.performance-review-evaluation-drawer__opening{margin-top:var(--spacing-3)}
.performance-review-evaluation-drawer__scroll{display:flex;min-width:0;min-height:0;flex:1;flex-direction:column;overflow:auto;background:var(--performance-page-surface)}.performance-review-evaluation-drawer__scroll :deep(.line-tabs){min-height:100%;flex:1 0 auto}.performance-review-evaluation-drawer__scroll :deep(.template-section-header--readonly .performance-assessment-preview-header){margin-bottom:var(--spacing-4);padding-left:0}.performance-review-evaluation-drawer__scroll :deep(.template-section-header--readonly .performance-assessment-preview-header::before){display:none}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-content),.performance-review-evaluation-drawer__scroll :deep(.line-tabs-pane){display:flex;min-height:0;flex:1 0 auto;flex-direction:column}.performance-review-evaluation-drawer__tab-content{display:flex;min-height:0;flex:1 0 auto;flex-direction:column;padding:var(--spacing-3) var(--spacing-1) var(--spacing-3) var(--spacing-3);box-sizing:border-box;background:var(--performance-page-surface)}.performance-review-evaluation-drawer__card{flex:1 0 auto;padding:var(--spacing-3) var(--spacing-5);box-sizing:border-box;border-radius:var(--radius-lg);background:var(--color-bg-card);box-shadow:var(--performance-member-scope-shadow)}.performance-review-evaluation-drawer__card :deep(.performance-reference-content){min-height:0}.performance-review-evaluation-drawer__card-title{display:flex;align-items:center;justify-content:space-between;gap:var(--spacing-4);margin-bottom:var(--spacing-4);color:var(--color-text-primary);font-size:var(--font-size-lg);font-weight:var(--font-weight-semibold);line-height:var(--ui-tabs-line-height)}.performance-review-evaluation-drawer__card-title>span{min-width:0;overflow-wrap:anywhere}.performance-review-evaluation-drawer__card-title :deep(.reconsideration-detail__history-link){flex:none;margin:0 0 0 auto;font-size:var(--font-size-md);font-weight:var(--font-weight-normal)}.performance-review-evaluation-drawer__state{display:flex;min-height:var(--performance-evaluation-loading-min-height);flex-direction:column;align-items:center;justify-content:center;color:var(--color-text-tertiary);font-size:var(--font-size-md)}.performance-review-evaluation-drawer__state p{margin:0 0 var(--spacing-3)}.performance-review-evaluation-drawer__state button{height:var(--performance-button-height);padding:var(--spacing-1) var(--spacing-4);border:0;border-radius:var(--radius-md);background:var(--color-primary);color:var(--color-bg-card);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-review-evaluation-drawer__state--error{color:var(--performance-completion-error-color)}.performance-review-evaluation-drawer__tab-placeholder{display:grid;min-height:var(--performance-evaluation-placeholder-min-height);place-items:center;color:var(--color-text-placeholder);font-size:var(--font-size-md)}
.performance-stage-empty{display:flex;min-height:var(--performance-evaluation-loading-min-height);flex-direction:column;align-items:center;justify-content:center;color:var(--color-text-tertiary);font-size:var(--font-size-lg);line-height:var(--ui-tabs-line-height)}.performance-stage-empty p{margin:var(--spacing-4) 0 var(--spacing-6)}.performance-stage-empty__actions{display:flex;align-items:center;gap:var(--spacing-3)}.performance-stage-empty__fill{display:inline-flex;align-items:center;justify-content:center;min-width:var(--performance-button-min-width);height:var(--performance-button-height);padding:var(--spacing-1) var(--performance-button-padding-x);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-primary);color:var(--color-bg-card);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-stage-empty__fill:hover{background:var(--performance-evaluation-drawer-action-hover)}.performance-stage-empty__remind{display:inline-flex;align-items:center;justify-content:center;min-width:var(--performance-button-min-width);height:var(--performance-button-height);padding:var(--spacing-1) var(--performance-button-padding-x);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-primary);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-stage-empty__remind:hover{background:var(--performance-page-surface)}.performance-stage-empty__remind svg{display:inline-block;width:var(--performance-filter-icon-size);height:var(--performance-filter-icon-size);margin-right:var(--spacing-1)}.performance-remind-preview-link{color:var(--color-primary);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);text-decoration:none}.performance-remind-preview-link:hover{color:var(--performance-evaluation-drawer-action-hover)}
.performance-review-evaluation-drawer__loading.performance-review-evaluation-drawer__card {
  min-block-size: calc(var(--performance-evaluation-loading-min-height) + var(--ui-tabs-line-height) + var(--spacing-4) + 2 * var(--spacing-3));
}
.performance-review-evaluation-drawer__tab-content.performance-review-evaluation-drawer__tab-content--history { padding-inline-end: var(--spacing-3); }
</style>
