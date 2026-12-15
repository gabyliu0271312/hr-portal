<template>
  <section v-if="reference.kind === 'more_reference'" class="performance-reference-content performance-reference-content--history" :aria-label="reference.node_name">
    <PerformanceMoreReference runtime :units="moreReferenceUnits">
      <template #unit="{ unit }">
        <PerformanceHistoryReference v-if="unit.key === 'performance' && historySource" :title="unit.name.trim() || unit.label" :source="historySource" :employee-no="reference.employee_no" />
      </template>
    </PerformanceMoreReference>
  </section>
  <section v-else class="performance-reference-content" :class="{ 'performance-reference-content--360': reference.kind === 'reviewer_360' }" :aria-label="reference.node_name">
    <h2 v-if="showTitle" class="reference-content-title">{{ reference.node_name }}</h2>
    <PerformanceChangeHistory v-if="showTitle && reference.result_history?.length" :key="reference.key" :history="reference.result_history" :sections="reference.form_schema" :employee-no="reference.employee_no" :node-name="reference.node_name" />
    <PerformanceComparisonNotice v-if="hasContent || reference.status === 'completed' || reference.final_result_locked" :comparison="reference.comparison" :task-id="reference.task_id" readonly />
    <p v-if="reference.kind === 'okr' && okrLoading" role="status">正在加载 OKR…</p>
    <p v-if="reference.kind === 'okr' && okrError && (okr || okrs.length)" role="alert">OKR 加载失败 <UiButton variant="link" @click="loadOkr">重试</UiButton></p>
    <PerformanceOkrPanel v-if="reference.kind === 'okr' && (okr || okrs.length || !okrLoading)" :okr="okr" :okrs="okrs" :period-options="periodOptions" :error="okrError || accessError" @retry="retryOkr" :task-id="active !== false ? reference.task_id ?? undefined : undefined" />
    <PerformanceTemplateRenderer
      v-else-if="hasContent"
      mode="readonly"
      :sections="reference.form_schema"
      :answers="reference.answers"
    />
    <div v-else-if="reference.kind === 'reviewer_360' && (reference.status !== 'not_started' || reference.reviewers?.length)">
      <PerformanceReviewer360Preview
        :key="reference.key"
        :reviewers="reference.reviewers || []"
        :expected-count="reference.expected_count"
        :visibility="reference.visibility"
        :detail-mode="reference.detail_mode"
        :evaluate-ratio="reference.evaluate_ratio"
        :deadline-at="reference.deadline_at"
        :manager-roster-task-id="readonly ? undefined : reference.manager_roster_task_id"
        :can-remind="!readonly && reference.can_remind && !reference.final_result_locked"
        @remind="emit('remind', reference)"
      />
    </div>
    <div v-else-if="reference.kind !== 'okr'" class="performance-reference-empty">
      <img v-if="reference.status === 'not_started'" src="/performance-not-started.svg" alt="" width="120" height="121">
      <img v-else src="/performance-no-submit.svg" alt="" width="120" height="120">
      <p>{{ reference.status === 'completed' ? '暂无可查看内容' : reference.status === 'not_started' ? '未开始' : '暂未提交' }}</p>
      <UiButton v-if="canFill" variant="primary" @click="emit('fill', reference)">去完成</UiButton>
      <PerformanceReminderButton v-else-if="canRemind" @click="emit('remind', reference)" />
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { performanceOkrApi, type EmployeeOkrResponse, type PerformanceReferenceTab } from '@/api/performance'
import PerformanceChangeHistory from './PerformanceChangeHistory.vue'
import PerformanceComparisonNotice from './PerformanceComparisonNotice.vue'
import PerformanceHistoryReference from './PerformanceHistoryReference.vue'
import PerformanceMoreReference from './PerformanceMoreReference.vue'
import PerformanceOkrPanel from './PerformanceOkrPanel.vue'
import PerformanceReviewer360Preview from './PerformanceReviewer360Preview.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'
import UiButton from '../ui/UiButton.vue'

const props = withDefaults(defineProps<{ reference: PerformanceReferenceTab; showTitle?: boolean; readonly?: boolean; active?: boolean }>(), { active: true })
const hasContent = computed(() => props.reference.form_schema.length > 0 && (
  props.reference.kind === 'reviewer_360'
    ? props.reference.content_loaded !== false
    : props.reference.status === 'completed' || props.reference.final_result_locked || Object.keys(props.reference.answers).length > 0
))
const historySource = computed(() => props.reference.management_reference_source ?? props.reference.task_id)
const moreReferenceUnits = computed(() => props.reference.more_reference_units ?? (historySource.value ? {
  performance: { name: props.reference.performance_title },
  transaction: { viewable: false },
  import: { viewable: false },
} : undefined))
const emit = defineEmits<{ retryOkr: []; remind: [reference: PerformanceReferenceTab]; fill: [reference: PerformanceReferenceTab] }>()
const canFill = computed(() => !props.readonly && props.reference.can_fill === true && Boolean(props.reference.task_id && props.reference.task_kind) && props.reference.status !== 'not_started' && props.reference.status !== 'completed' && !props.reference.final_result_locked)
const canRemind = computed(() => !props.readonly && !canFill.value && props.reference.can_remind && props.reference.status !== 'not_started' && props.reference.status !== 'completed' && !props.reference.final_result_locked)
const okr = ref(props.reference.okr || null)
const okrs = ref(props.reference.okrs || [])
const periodOptions = ref(props.reference.okr_periods)
const okrLoading = ref(false)
const okrError = ref('')
let requestId = 0
const okrRequests = new Map<string, Promise<EmployeeOkrResponse>>()
const accessError = ref(props.reference.okr_error)

function retryOkr() {
  if (props.reference.content_loaded === true || !props.reference.task_id) emit('retryOkr')
  else void loadOkr()
}

async function loadOkr() {
  const reference = props.reference
  if (!props.active || reference.kind !== 'okr' || !reference.task_id || reference.content_loaded === true) return
  const current = ++requestId
  const key = `${employeeSwitchEpoch.value}:${reference.task_id}:${reference.employee_no}:${reference.key}`
  okrLoading.value = true
  okrError.value = ''
  try {
    let pending = okrRequests.get(key)
    if (!pending) {
      pending = performanceOkrApi.taskOkr(reference.task_id)
      okrRequests.set(key, pending)
      const request = pending
      void request.finally(() => { if (okrRequests.get(key) === request) okrRequests.delete(key) }).catch(() => {})
    }
    const result = await pending
    if (current === requestId) {
      accessError.value = result.okr_error
      okr.value = result.okr || null
      okrs.value = result.okrs || []
      periodOptions.value = result.okr_periods
    }
  } catch (error) {
    if (current === requestId) okrError.value = error instanceof Error ? error.message : 'OKR加载失败'
  } finally {
    if (current === requestId) okrLoading.value = false
  }
}
watch([() => props.reference, employeeSwitchEpoch, () => props.active], ([reference, epoch], [previous, oldEpoch]) => {
  ++requestId
  const inline = props.active && !(previous === reference && epoch !== oldEpoch) ? reference : undefined
  okr.value = inline?.okr || null
  okrs.value = inline?.okrs || []
  periodOptions.value = inline?.okr_periods
  accessError.value = inline?.okr_error
  okrLoading.value = false
  okrError.value = ''
  void loadOkr()
}, { immediate: true })
onBeforeUnmount(() => { ++requestId; okrRequests.clear() })
</script>

<style scoped>
.reference-content-title{flex:none;margin:0 0 var(--spacing-5);color:var(--color-text-primary);font:var(--font-weight-semibold) var(--font-size-lg)/var(--performance-header-title-line-height) var(--font-sans)}
.performance-reference-content--360 .reference-content-title{margin-bottom:var(--spacing-4)}
.performance-reference-content{width:100%;min-height:100%;box-sizing:border-box}.performance-reference-content--history{display:flex;flex:1 0 auto;flex-direction:column;min-height:0}.performance-reference-empty{display:flex;min-height:var(--performance-evaluation-placeholder-min-height);flex-direction:column;align-items:center;justify-content:center;color:var(--color-text-tertiary)}.performance-reference-empty p{margin:var(--spacing-2) 0 var(--spacing-5);color:var(--color-text-tertiary);font-size:var(--font-size-lg);line-height:var(--performance-header-title-line-height)}
</style>
