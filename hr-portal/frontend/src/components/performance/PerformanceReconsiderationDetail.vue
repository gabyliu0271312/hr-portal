<template>
  <section class="reconsideration-detail">
    <PerformanceReviewCompletionNotice v-if="!detail.submitted_at" class="reconsideration-detail__pending" :editable="editable" :task-id="detail.edit_task_id ?? undefined" task-kind="result_reconsideration" :employee-no="employeeNo" message="复议处理中" variant="evaluation-drawer" @edit="choice => emit('edit', choice)">
      <template #icon><InfoFilledIcon /></template>
      <strong class="reconsideration-detail__heading">复议处理中</strong>
      <div v-for="handler in detail.handlers" :key="`${handler.task_id}:${handler.role_key}:${handler.employee_no}`" class="reconsideration-detail__handler">
        <span>处理人：{{ handler.role_label }} <PerformanceMemberIdentity v-if="handler.display_name && handler.display_name !== handler.employee_no" notice :display-name="handler.display_name" /><template v-else>{{ handler.display_name }}</template></span>
        <PerformanceReminderButton v-if="!readonly && handler.can_remind && !editable" variant="text" @click="emit('remind', handler.task_id)" />
      </div>
      <div v-if="detail.deadline_at">复议处理截止时间：{{ formatDate(detail.deadline_at) }}</div>
    </PerformanceReviewCompletionNotice>
    <PerformanceReviewCompletionNotice v-else :editable="editable" :task-id="detail.edit_task_id ?? undefined" task-kind="result_reconsideration" :employee-no="employeeNo" :message="completionMessage" variant="evaluation-drawer" @edit="choice => emit('edit', choice)" />
    <section v-if="detail.submitted_at && detail.adjustments.length" class="reconsideration-detail__section" aria-label="结果调整">
      <PerformanceAssessmentPreviewHeader name="结果调整" heading-tag="h3" />
      <PerformanceReconsiderationAdjustments :adjustments="detail.adjustments" :sections="detail.form_schema" />
    </section>
    <section class="reconsideration-detail__section"><h3>复议理由</h3><PerformanceReadonlyAnswer :field="reasonField" :value="detail.reason" /></section>
    <section v-if="detail.submitted_at && detail.form_schema.length" class="reconsideration-detail__section"><h3>绩效结果</h3><PerformanceTemplateRenderer mode="readonly" :sections="detail.form_schema" :answers="detail.answers" /></section>
  </section>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import type { PerformanceReconsiderationDetail, PerformanceTemplateField } from '@/api/performance'
import InfoFilledIcon from './InfoFilledIcon.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceReadonlyAnswer from './PerformanceReadonlyAnswer.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'
import PerformanceReviewCompletionNotice, { type PerformanceCompletionMessage } from './PerformanceReviewCompletionNotice.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'
import PerformanceAssessmentPreviewHeader from './PerformanceAssessmentPreviewHeader.vue'
import PerformanceReconsiderationAdjustments from './PerformanceReconsiderationAdjustments.vue'
const props = defineProps<{ detail: PerformanceReconsiderationDetail; employeeNo: string; nodeName: string; readonly?: boolean }>()
const emit = defineEmits<{ edit: [choice?: 'use' | 'discard']; remind: [taskId: number] }>()
const clock = ref(Date.now())
const timer = window.setInterval(() => { clock.value = Date.now() }, 1000)
onBeforeUnmount(() => window.clearInterval(timer))
const expired = computed(() => Boolean(props.detail.deadline_at && Date.parse(props.detail.deadline_at) < clock.value))
const editable = computed(() => !props.readonly && props.detail.can_edit && !expired.value && props.detail.edit_task_id != null)
const completionMessage = computed<PerformanceCompletionMessage>(() => {
  const detail = props.detail
  const deadline = formatDate(detail.deadline_at)
  const suffix = !deadline ? '' : expired.value ? `，该环节已在 ${deadline} 截止` : editable.value ? `，你可在 ${deadline} 前继续编辑` : ''
  const after = ` 在 ${formatDate(detail.submitted_at)} 提交${suffix}`
  return detail.submitted_by ? { before: '以下内容由 ', displayName: detail.submitted_by, after } : `以下内容由 处理人${after}`
})
const reasonField: PerformanceTemplateField = { id: 'reconsideration-reason', type: 'rich_text', label: '复议理由' }
function formatDate(value?: string | null) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(date)}（GMT+8）`
}
</script>
<style scoped>
.reconsideration-detail{min-width:0}.reconsideration-detail__pending{background:var(--performance-prompt-info-background);padding-right:16px}.reconsideration-detail__pending :deep(.performance-review-completion-notice__icon){color:var(--performance-prompt-info-icon)}.reconsideration-detail__pending :deep(.performance-review-completion-notice__description){display:block;text-align:left;line-height:22px}.reconsideration-detail__heading{display:block;min-height:24px;font-size:14px;font-weight:600;line-height:22px}.reconsideration-detail__handler{display:flex;align-items:center;gap:4px;min-width:0;line-height:22px}.reconsideration-detail__handler>span{min-width:0;overflow-wrap:anywhere}.reconsideration-detail__handler :deep(.performance-remind-button){flex:none;gap:4px;padding:2px 4px}.reconsideration-detail__section{margin-top:24px}.reconsideration-detail__section[aria-label="结果调整"]{margin-top:16px;margin-bottom:32px}.reconsideration-detail__section[aria-label="结果调整"]>:deep(.performance-assessment-preview-header)::before{top:4px;height:16px}.reconsideration-detail__section>h3{margin:0 0 16px;font-size:16px;line-height:24px;font-weight:600}
</style>
