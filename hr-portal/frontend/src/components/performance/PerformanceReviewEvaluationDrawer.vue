<template>
  <UiDrawerShell v-model="open" :title="title" aria-label="绩效评估详情" width="720px" :initial-width="1000" variant="evaluation" body-class="performance-drawer__body--flush" :resizable="true" :min-width="720" :mask="false" cache-key="perf-drawer" :keyboard="false" @close="emit('close')" @closed="emit('closed')">
    <template #header>
      <div class="performance-review-evaluation-drawer__person">
        <PerformanceReviewPersonHeader :person="displayPerson" @translate="notifyTranslationUnavailable" @translate-menu="notifyTranslationUnavailable" @copy-link="emit('copy-link')"><template #actions-end><PerformanceMemberMoreMenu v-if="managementMember" :member="managementMember" @authorize="onMoreAuthorize" @transfer="onMoreTransfer" @delete="deleteOpen = true" /></template></PerformanceReviewPersonHeader>
        <PerformancePromptNotice v-if="showResultOpeningNotice && task?.opened_at" type="info" multiline class="performance-review-evaluation-drawer__opening">本次绩效结果已于 {{ formatDate(task.opened_at) }} 开通</PerformancePromptNotice>
      </div>
    </template>
    <div class="performance-review-evaluation-drawer__scroll">
      <PerformanceLineTabs v-model="selectedTab" :tabs="tabs" sticky flush>
        <section v-if="!loading && !error && historyReference" class="performance-review-evaluation-drawer__tab-content performance-review-evaluation-drawer__tab-content--history">
          <PerformanceReferenceContent :reference="historyReference" />
        </section>
        <section v-else-if="task?.management_tabs && !loading && !error && managementTab" class="performance-review-evaluation-drawer__tab-content">
          <div class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title"><span>{{ managementTab.node_name }}</span><PerformanceChangeHistory v-if="managementTab.reconsideration?.history.length || managementTab.result_history?.length" :key="managementTab.key" :history="managementTab.reconsideration?.history || managementTab.result_history || []" :sections="managementTab.reconsideration?.form_schema || managementTab.form_schema" :employee-no="displayPerson.employee_no" :node-name="managementTab.node_name" /></div>
            <PerformanceReconsiderationDetail :key="managementTab.key" v-if="managementTab.reconsideration" :detail="managementTab.reconsideration" :employee-no="displayPerson.employee_no" :node-name="managementTab.node_name" @edit="editReconsideration" @remind="remindReconsideration" />
            <PerformancePromptNotice v-else-if="lockedEmptyFinalOverdue" type="warning" multiline role="status" class="performance-review-evaluation-drawer__stage-deadline">
              该环节已于 {{ formatDate(managementTab.deadline_at) }} 截止；如有疑问，请联系你的 HRBP。
            </PerformancePromptNotice>
            <PerformanceReviewCompletionNotice v-else-if="managementTabLocked" :editable="false" variant="evaluation-drawer" :message="FINAL_RESULT_LOCKED_MESSAGE" />
            <template v-if="!managementTab.reconsideration">
            <PerformanceReviewCompletionNotice v-for="(message, index) in managementCompletionMessages" :key="index" :task-id="currentManagementTab ? task?.task_id ?? undefined : managementTab.task_id ?? undefined" :task-kind="managementTab.task_kind" :employee-no="displayPerson.employee_no" :editable="managementTabEditable && index === managementCompletionMessages.length - 1" variant="evaluation-drawer" :message="message" @edit="edit" />
            <PerformanceComparisonNotice v-if="managementTabLocked && !lockedEmptyFinal" :comparison="managementTab.comparison" :task-id="managementTab.task_id" readonly />
            <PerformanceTemplateRenderer v-if="managementTabLocked && !lockedEmptyFinal" mode="readonly" :sections="managementTab.form_schema" :answers="managementTab.answers" />
            <PerformanceReferenceContent v-else-if="!lockedEmptyFinal && (managementTab.kind === 'okr' || managementTab.kind === 'reviewer_360' || managementTab.form_schema.length || managementTab.status === 'completed')" :reference="managementTab" @retry-okr="load" @fill="fillReference" @remind="forwardReminder" />
            <div v-else-if="lockedEmptyFinal || stageView" class="performance-stage-empty">
              <img src="/performance-no-submit.svg" alt="" width="120" height="120">
              <p>暂未提交</p>
              <div v-if="!managementTabLocked" class="performance-stage-empty__actions">
                <button v-if="stageView?.can_fill" type="button" class="performance-stage-empty__fill" @click="fillStage">填写评估</button>
                <PerformanceReminderButton v-else-if="stageView?.can_remind" @click="openRemind" />
              </div>
            </div>
            </template>
          </div>
        </section>
        <section v-else-if="loading || error || activeTab === 'evaluation'" class="performance-review-evaluation-drawer__tab-content">
          <div v-if="loading" class="performance-review-evaluation-drawer__state">正在加载评估内容…</div>
          <div v-else-if="error" class="performance-review-evaluation-drawer__state performance-review-evaluation-drawer__state--error">
            <p>{{ error }}</p>
            <button type="button" @click="load">重新加载</button>
          </div>
          <div v-else class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title"><span>{{ title }}</span><PerformanceChangeHistory v-if="task?.reconsideration?.history.length" :history="task.reconsideration.history" :sections="task.reconsideration.form_schema" :employee-no="displayPerson.employee_no" :node-name="title" /></div>
            <PerformanceReconsiderationDetail v-if="task?.reconsideration" :detail="task.reconsideration" :employee-no="displayPerson.employee_no" :node-name="title" @edit="editReconsideration" @remind="remindReconsideration" />
            <template v-else>
            <PerformanceReviewCompletionNotice v-if="task?.final_result_locked" :editable="false" variant="evaluation-drawer" :message="FINAL_RESULT_LOCKED_MESSAGE" />
            <PerformanceReviewCompletionNotice v-for="(message, index) in completionMessages" :key="index" :task-id="task?.task_id ?? undefined" :task-kind="task?.task_kind" :employee-no="displayPerson.employee_no" variant="evaluation-drawer" :editable="taskEditable && index === completionMessages.length - 1" :message="message" @edit="edit">
              <template v-if="multipleCalibrationAdjusters && index === completionMessages.length - 1" #additional>，有<CalibrationAdjusterList :key="`${task?.task_id}:${displayPerson.employee_no}`" :adjusters="calibrationAdjusters" /> 人同时校准此员工{{ calibrationCompletionSuffix }}。</template>
            </PerformanceReviewCompletionNotice>
            <PerformanceComparisonNotice :comparison="task?.comparison" :task-id="task?.task_id" readonly />
            <PerformanceTemplateRenderer mode="readonly" :sections="task?.form_schema || []" :answers="task?.answers || {}" />
            </template>
          </div>
        </section>
        <section v-else-if="activeReference" class="performance-review-evaluation-drawer__tab-content">
          <div class="performance-review-evaluation-drawer__card">
            <div class="performance-review-evaluation-drawer__card-title">{{ activeReference.node_name }}</div>
            <PerformanceReviewCompletionNotice v-if="activeReference.final_result_locked" :editable="false" variant="evaluation-drawer" :message="FINAL_RESULT_LOCKED_MESSAGE" />
            <PerformanceComparisonNotice v-if="activeReference.final_result_locked" :comparison="activeReference.comparison" :task-id="activeReference.task_id" readonly />
            <PerformanceTemplateRenderer v-if="activeReference.final_result_locked" mode="readonly" :sections="activeReference.form_schema" :answers="activeReference.answers" />
            <PerformanceReferenceContent v-else :reference="activeReference" @retry-okr="load" @fill="fillReference" @remind="forwardReminder" />
          </div>
        </section>
        <section v-else class="performance-review-evaluation-drawer__tab-content performance-review-evaluation-drawer__tab-placeholder">该页签内容将在后续迭代中开发</section>
      </PerformanceLineTabs>
    </div>
  </UiDrawerShell>
  <PerformanceConfirmDialog v-model="deleteOpen" :message="'确定删除该人员吗？'" description="删除后，系统将清除本周期被评估人数据，且无法恢复。" cancel-text="保留" confirm-text="删除" @confirm="confirmDelete" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { ElMessage } from 'element-plus'
import { performanceReviewApi, FINAL_RESULT_LOCKED_MESSAGE, type PerformanceManagementDetail, type PerformanceReferenceTab, type PerformanceReviewMemberContext, type SelfSummaryPerson } from '@/api/performance'
import UiDrawerShell from '../ui/UiDrawerShell.vue'
import PerformanceLineTabs, { type PerformanceLineTab } from './PerformanceLineTabs.vue'
import PerformanceComparisonNotice from './PerformanceComparisonNotice.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import PerformanceReviewCompletionNotice from './PerformanceReviewCompletionNotice.vue'
import CalibrationAdjusterList from './calibration/CalibrationAdjusterList.vue'
import PerformanceReviewPersonHeader from './PerformanceReviewPersonHeader.vue'
import PerformanceReferenceContent from './PerformanceReferenceContent.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import PerformanceMemberMoreMenu, { type PerformanceMemberContext } from './PerformanceMemberMoreMenu.vue'
import PerformanceChangeHistory from './PerformanceChangeHistory.vue'
import PerformanceReconsiderationDetail from './PerformanceReconsiderationDetail.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'
import { supportsReminderSourceTask } from './performanceReminder'

type DrawerPerson = SelfSummaryPerson & PerformanceReviewMemberContext
const props = withDefaults(defineProps<{
  modelValue: boolean
  readonly?: boolean
  memberManagement?: boolean
  memberListEntry?: boolean
  showResultOpeningNotice?: boolean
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
const managementMember = computed(() => props.memberManagement && props.member && !loading.value && !error.value && task.value?.member_actions
  ? { ...props.member, ...task.value.member_actions }
  : null)
const activeTab = ref(props.activeTab || 'evaluation')
const deleteOpen = ref(false)
const selectedTab = computed({ get: () => activeReference.value?.key || activeTab.value, set: value => { activeTab.value = value; emit('update:activeTab', value) } })
let loadSequence = 0
let contextSequence = 0
const pendingDetails = new Map<string, Promise<PerformanceManagementDetail>>()
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const title = computed(() => task.value?.node_name || props.nodeName || '上级评估')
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
const lockedEmptyFinal = computed(() => props.memberListEntry && managementTabLocked.value && managementTab.value?.result_submitted === false)
const lockedEmptyFinalDeadline = computed(() => lockedEmptyFinal.value && managementTab.value?.task_id
  ? Date.parse(managementTab.value.deadline_at || '') : NaN)
const lockedEmptyFinalOverdue = ref(false)
watch(lockedEmptyFinalDeadline, (deadline, _, onCleanup) => {
  lockedEmptyFinalOverdue.value = Date.now() > deadline
  if (!Number.isFinite(deadline) || lockedEmptyFinalOverdue.value) return
  const timer = window.setInterval(() => {
    if (Date.now() <= deadline) return
    lockedEmptyFinalOverdue.value = true
    window.clearInterval(timer)
  }, 1000)
  onCleanup(() => window.clearInterval(timer))
})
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
const managementCompletionMessages = computed(() => {
  const tab = managementTab.value
  if (!tab || managementTabLocked.value) return []
  const anonymous = task.value?.stage_views?.some(view => view.node_id === tab.node_id && view.anonymous)
  if (anonymous) return tab.submitted_at ? ['该评估内容已提交'] : []
  if (tab.answer_submissions?.length) {
    const deadlineAt = currentManagementTab.value ? task.value?.deadline_at : tab.deadline_at
    const deadline = formatDate(deadlineAt)
    const suffix = deadline && Date.parse(deadlineAt || '') < Date.now() ? `，该环节已在 ${deadline} 截止` : deadline && managementTabEditable.value ? `，你可在 ${deadline} 前继续编辑` : ''
    return tab.answer_submissions.slice(-1).map(item => `以下内容由 ${item.display_name} 在 ${formatDate(item.submitted_at)} 提交${suffix}`)
  }
  if (currentManagementTab.value && task.value?.submitted_at) return completionMessages.value
  return tab.submitted_at ? [`以下内容由 评估人 在 ${formatDate(tab.submitted_at)} 提交`] : []
})
const displayPerson = computed<DrawerPerson>(() => {
  if (task.value) return task.value.person
  const person = error.value ? undefined : props.member ?? props.person
  return { employee_no: props.employeeNo, display_name: error.value ? '' : person?.display_name || props.person.display_name || '', avatar_url: person?.avatar_url, avatar_fallback_text: person?.avatar_fallback_text }
})
const taskEditable = computed(() => Boolean(!props.readonly && !task.value?.final_result_locked && task.value?.editable && task.value?.submit_allowed && (task.value.task_kind !== 'calibration' || !task.value.deadline_at || Date.parse(task.value.deadline_at) >= Date.now())))
const calibrationAdjusters = computed(() => task.value?.task_kind === 'calibration' ? task.value.calibration_adjusters ?? [] : [])
const multipleCalibrationAdjusters = computed(() => calibrationAdjusters.value.length >= 2)
const calibrationCompletionSuffix = computed(() => {
  const current = task.value
  const deadline = formatDate(current?.deadline_at)
  return deadline && Date.parse(current?.deadline_at || '') < Date.now()
    ? `，该环节已在 ${deadline} 截止`
    : deadline && taskEditable.value ? `，你可以在 ${deadline} 前继续编辑` : ''
})
const completionMessages = computed(() => {
  const current = task.value
  if (current?.final_result_locked) return []
  if (current?.stage_views?.some(view => view.node_id === current.node_id && view.anonymous)) return current.submitted_at ? ['该评估内容已提交'] : []
  if (current?.task_kind !== 'calibration') {
    const deadline = formatDate(current?.deadline_at)
    const submissions = current?.answer_submissions?.length ? current.answer_submissions.slice(-1) : [{ display_name: '评估人', submitted_at: current?.submitted_at || '' }]
    return submissions.map(item => {
      const submittedAt = formatDate(item.submitted_at)
      const prefix = submittedAt ? `以下内容由 ${item.display_name} 在 ${submittedAt} 提交` : '该评估内容已提交'
      if (submittedAt && deadline && Date.parse(current?.deadline_at || '') < Date.now()) return `${prefix}，该环节已在 ${deadline} 截止`
      if (submittedAt && deadline && taskEditable.value) return `${prefix}，你可在 ${deadline} 前继续编辑`
      return prefix
    })
  }
  const suffix = multipleCalibrationAdjusters.value ? '' : calibrationCompletionSuffix.value
  const submissions = (current.answer_submissions || []).slice(-1)
  return submissions.length
    ? submissions.map(item => `以下内容由 ${item.display_name}在 ${formatDate(item.submitted_at)} 提交${suffix}`)
    : [`以下为当前绩效结果${suffix}`]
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
    const detail = (errorResponse as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    if (sequence === loadSequence) error.value = detail === 'CALIBRATION_SOURCE_NOT_READY'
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
  const current = task.value
  if (!current || current.task_id == null || !taskEditable.value) return
  emit('edit', { task_id: current.task_id, employee_no: displayPerson.value.employee_no, draft_choice: choice })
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
onBeforeUnmount(() => { ++contextSequence; ++loadSequence; pendingDetails.clear() })
</script>

<style scoped>
.performance-review-evaluation-drawer__person{width:100%;min-width:0;flex:1}.performance-review-evaluation-drawer__opening{margin-top:var(--spacing-3)}
.performance-review-evaluation-drawer__scroll{display:flex;min-width:0;min-height:0;flex:1;flex-direction:column;overflow:auto;background:var(--performance-page-surface)}.performance-review-evaluation-drawer__scroll :deep(.line-tabs){min-height:100%;flex:1 0 auto}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-holder){position:sticky;top:0;z-index:var(--ui-table-header-z-index);flex:none;padding:var(--spacing-3) var(--spacing-5) 0!important;background:var(--color-bg-card)}.performance-review-evaluation-drawer__scroll :deep(.line-tabs.sticky .line-tabs-holder){top:0}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-overflow){flex-wrap:nowrap;width:max-content;min-width:100%;margin-bottom:0}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-wrap){overflow-x:auto;scrollbar-width:none}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-wrap::-webkit-scrollbar){display:none}.performance-review-evaluation-drawer__scroll :deep(.line-tab){padding-bottom:var(--spacing-3)}.performance-review-evaluation-drawer__scroll :deep(.template-section-header--readonly .performance-assessment-preview-header){margin-bottom:var(--spacing-4);padding-left:0}.performance-review-evaluation-drawer__scroll :deep(.template-section-header--readonly .performance-assessment-preview-header::before){display:none}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-ink){top:var(--ui-tabs-ink-top)}.performance-review-evaluation-drawer__scroll :deep(.line-tabs-content),.performance-review-evaluation-drawer__scroll :deep(.line-tabs-pane){display:flex;min-height:0;flex:1 0 auto;flex-direction:column}.performance-review-evaluation-drawer__tab-content{display:flex;min-height:0;flex:1 0 auto;flex-direction:column;padding:var(--spacing-3) var(--spacing-1) var(--spacing-3) var(--spacing-3);box-sizing:border-box;background:var(--performance-page-surface)}.performance-review-evaluation-drawer__card{flex:1 0 auto;padding:var(--spacing-3) var(--spacing-5);box-sizing:border-box;border-radius:var(--radius-lg);background:var(--color-bg-card);box-shadow:var(--performance-member-scope-shadow)}.performance-review-evaluation-drawer__card :deep(.performance-reference-content){min-height:0}.performance-review-evaluation-drawer__card-title{display:flex;align-items:center;justify-content:space-between;gap:var(--spacing-4);margin-bottom:var(--spacing-4);color:var(--color-text-primary);font-size:var(--font-size-lg);font-weight:var(--font-weight-semibold);line-height:var(--ui-tabs-line-height)}.performance-review-evaluation-drawer__card-title>span{min-width:0;overflow-wrap:anywhere}.performance-review-evaluation-drawer__card-title :deep(.reconsideration-detail__history-link){flex:none;margin:0 0 0 auto;font-size:var(--font-size-md);font-weight:var(--font-weight-normal)}.performance-review-evaluation-drawer__state{display:flex;min-height:var(--performance-evaluation-loading-min-height);flex-direction:column;align-items:center;justify-content:center;color:var(--color-text-tertiary);font-size:var(--font-size-md)}.performance-review-evaluation-drawer__state p{margin:0 0 var(--spacing-3)}.performance-review-evaluation-drawer__state button{height:var(--performance-button-height);padding:var(--spacing-1) var(--spacing-4);border:0;border-radius:var(--radius-md);background:var(--color-primary);color:var(--color-bg-card);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-review-evaluation-drawer__state--error{color:var(--performance-completion-error-color)}.performance-review-evaluation-drawer__tab-placeholder{display:grid;min-height:var(--performance-evaluation-placeholder-min-height);place-items:center;color:var(--color-text-placeholder);font-size:var(--font-size-md)}
.performance-stage-empty{display:flex;min-height:var(--performance-evaluation-loading-min-height);flex-direction:column;align-items:center;justify-content:center;color:var(--color-text-tertiary);font-size:var(--font-size-lg);line-height:var(--ui-tabs-line-height)}.performance-stage-empty p{margin:var(--spacing-4) 0 var(--ui-tabs-line-height)}.performance-stage-empty__actions{display:flex;align-items:center;gap:var(--spacing-3)}.performance-stage-empty__fill{display:inline-flex;align-items:center;justify-content:center;min-width:var(--performance-button-min-width);height:var(--performance-button-height);padding:var(--spacing-1) var(--performance-button-padding-x);box-sizing:border-box;border:var(--performance-popover-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-primary);color:var(--color-bg-card);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-stage-empty__fill:hover{background:var(--performance-evaluation-drawer-action-hover)}.performance-stage-empty__remind{display:inline-flex;align-items:center;justify-content:center;min-width:var(--performance-button-min-width);height:var(--performance-button-height);padding:var(--spacing-1) var(--performance-button-padding-x);box-sizing:border-box;border:var(--performance-popover-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-primary);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.performance-stage-empty__remind:hover{background:var(--performance-page-surface)}.performance-stage-empty__remind svg{display:inline-block;width:var(--performance-filter-icon-size);height:var(--performance-filter-icon-size);margin-right:var(--spacing-1)}.performance-remind-preview-link{color:var(--color-primary);cursor:pointer;font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);text-decoration:none}.performance-remind-preview-link:hover{color:var(--performance-evaluation-drawer-action-hover)}
.performance-review-evaluation-drawer__tab-content.performance-review-evaluation-drawer__tab-content--history { padding-inline-end: var(--spacing-3); }
</style>
