<template>
  <component
    :is="compactAction ? PerformancePromptNotice : 'div'"
    v-bind="compactAction ? { type: 'success', multiline: true, actionLayout: true } : {}"
    class="performance-review-completion-notice"
    :class="[`performance-review-completion-notice--${variant}`, compactAction ? 'has-compact-action' : 'is-legacy']"
    role="status"
  >
    <template v-if="compactAction && $slots.icon" #icon><slot name="icon" /></template>
    <template v-if="!compactAction">
    <span v-if="$slots.icon" class="performance-review-completion-notice__icon"><slot name="icon" /></span>
    <svg v-else class="performance-review-completion-notice__icon" width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.996 22.98c-6.067 0-10.983-4.918-10.983-10.984S5.93 1.013 11.996 1.013c6.066 0 10.983 4.917 10.983 10.983 0 6.066-4.917 10.984-10.983 10.984Z" fill="currentColor"/><path d="M17.537 10.746a1.38 1.38 0 0 0-.005-1.95 1.378 1.378 0 0 0-1.95-.005l-4.89 4.89-2.285-2.285a1.375 1.375 0 0 0-1.942.012 1.373 1.373 0 0 0-.013 1.942c1.178 1.175 2.356 2.348 3.53 3.528.392.394 1.03.394 1.422 0 2.037-2.051 4.087-4.09 6.133-6.132Z" fill="#fff"/></svg>
    </template>
    <div class="performance-review-completion-notice__main">
      <div class="performance-review-completion-notice__description"><slot><template v-if="typeof message === 'string'">{{ message }}</template><template v-else>{{ message.before }}<PerformanceMemberIdentity v-if="message.displayName" notice :display-name="message.displayName" />{{ message.after }}</template></slot><slot name="additional" /></div>
      <div v-if="editable" class="performance-review-completion-notice__action">
        <span ref="editAnchor" class="performance-review-completion-notice__anchor">
          <UiButton :variant="compactAction ? 'notice-action' : 'secondary'" :size="compactAction ? 'default' : 'small'" class="performance-review-completion-notice__edit" aria-label="编辑已提交内容" :loading="checking" @click="edit">
            <template #icon><svg width="12" height="12" viewBox="0 0 24 24" fill="none" data-icon="EditOutlined" aria-hidden="true"><path d="m17.57 7.244-.006-.006.37-.37a1 1 0 0 0 .001-1.412l-3.434-3.453-.002-.002a1 1 0 0 0-1.414 0l-.705.706.01.01L2 13.186V17a1 1 0 0 0 1 1h3.814L17.57 7.244Zm-3.273.389-2.015-2.015 1.487-1.515 2.023 2.034-1.495 1.496Zm-3.415-.587 2.002 2.002-6.913 6.92h-.004l-1.934-1.935v-.003l6.849-6.984ZM3 20a1 1 0 1 0 0 2h18a1 1 0 0 0 0-2H3Z" fill="currentColor"/></svg></template>
            编辑
          </UiButton>
        </span>
        <PerformanceDraftChoice v-if="draftTask" :visible="draftOpen" :anchor="editAnchor" :task="draftTask" :employee-no="employeeNo" @close="draftOpen = false; draftTask = null" @choose="choose" />
        <span v-if="draftError" role="alert">{{ draftError }}</span>
      </div>
    </div>
  </component>
</template>
<script lang="ts">
export type PerformanceCompletionMessage = string | { before: string; displayName: string; after: string }
</script>
<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { performanceReviewApi, type PerformanceTaskDraftCheck, type PerformanceTemplateTask } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformanceDraftChoice from './PerformanceDraftChoice.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
const props = withDefaults(defineProps<{ editable: boolean; message: PerformanceCompletionMessage; variant?: 'default' | 'evaluation-drawer'; compactAction?: boolean; taskId?: number | string; taskKind?: string; employeeNo?: string; returnEditDetail?: boolean }>(), { variant: 'default' })
const emit = defineEmits<{ edit: [choice?: 'use' | 'discard', task?: PerformanceTemplateTask] }>()
const editAnchor = ref<HTMLElement | null>(null)
const draftTask = ref<PerformanceTaskDraftCheck | PerformanceTemplateTask | null>(null)
const draftOpen = ref(false)
const checking = ref(false)
const draftError = ref('')
let generation = 0
watch(() => [props.taskId, props.taskKind, props.employeeNo, props.editable, employeeSwitchEpoch.value], () => {
  generation++
  checking.value = draftOpen.value = false
  draftTask.value = null
  draftError.value = ''
}, { flush: 'sync' })
onBeforeUnmount(() => { generation++ })
function choose(choice: 'use' | 'discard' | undefined, task?: PerformanceTemplateTask) {
  draftOpen.value = false
  draftTask.value = null
  if (props.returnEditDetail) emit('edit', choice, task)
  else if (choice) emit('edit', choice)
  else emit('edit')
}
async function edit() {
  if (checking.value || !props.editable) return
  if (!props.taskId) return emit('edit')
  const request = ++generation
  checking.value = true
  draftError.value = ''
  try {
    const loaded = !props.returnEditDetail ? await performanceReviewApi.taskDraftCheck(props.taskId, props.taskKind, props.employeeNo)
      : props.taskKind === 'work_summary' ? await performanceReviewApi.selfSummary(props.taskId, props.employeeNo)
      : await performanceReviewApi.templateTask(props.taskId, props.employeeNo, { view: 'edit' })
    if (request !== generation) return
    if (loaded.final_result_locked || !loaded.editable || !loaded.submit_allowed) { draftError.value = '该任务当前不可编辑'; return }
    if (loaded.has_draft) { draftTask.value = loaded; draftOpen.value = true }
    else choose(undefined, 'form_schema' in loaded ? loaded as PerformanceTemplateTask : undefined)
  } catch { if (request === generation) draftError.value = '草稿检查失败，请重试' }
  finally { if (request === generation) checking.value = false }
}
</script>
<style scoped>
.performance-review-completion-notice:where(.is-legacy){display:flex;align-items:flex-start;overflow:hidden;min-width:0;margin-bottom:var(--spacing-5);padding:var(--performance-prompt-padding-y) 0 var(--performance-prompt-padding-y) var(--performance-prompt-padding-left);box-sizing:border-box;border-radius:var(--radius-md);background:var(--performance-review-completion-bg);color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}
.performance-review-completion-notice__icon{flex:0 0 var(--performance-prompt-icon-size);margin:var(--performance-prompt-icon-margin-top) var(--performance-prompt-icon-gap) 0 0;color:var(--performance-review-completion-icon)}
.performance-review-completion-notice__main{display:flex;min-width:0;flex:1;align-items:flex-start}
.performance-review-completion-notice__description{min-width:0;flex:1;padding-right:var(--performance-prompt-text-padding-right);word-break:break-word}
.performance-review-completion-notice__action{flex:0 0 auto;padding-right:var(--performance-prompt-text-padding-right)}
.performance-review-completion-notice__edit{min-width:var(--performance-button-min-width)}
.performance-review-completion-notice__edit :deep(svg){display:inline-block;width:var(--spacing-3);height:var(--spacing-3);overflow:hidden}
.performance-review-completion-notice--evaluation-drawer{margin-bottom:var(--spacing-3)}
.performance-review-completion-notice--evaluation-drawer .performance-review-completion-notice__description{padding-right:var(--spacing-4)}
.performance-review-completion-notice--evaluation-drawer .performance-review-completion-notice__action{padding-right:0}
.has-compact-action .performance-review-completion-notice__main {
  column-gap: var(--performance-prompt-action-gap);
}
.has-compact-action .performance-review-completion-notice__description {
  padding-right: 0;
  overflow-wrap: anywhere;
}
.has-compact-action .performance-review-completion-notice__description:has(+ .performance-review-completion-notice__action) {
  padding-block-start: calc((var(--performance-button-notice-action-height) - var(--performance-input-line-height)) / 2);
}
.has-compact-action .performance-review-completion-notice__anchor {
  display: flex;
}
.has-compact-action .performance-review-completion-notice__action {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  flex: 0 1 auto;
  min-width: 0;
  margin-inline-start: auto;
  padding-right: 0;
  overflow-wrap: anywhere;
}
</style>
