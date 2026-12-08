<template>
  <section class="performance-locked-evaluation-content">
    <PerformanceReviewCompletionNotice :editable="false" variant="evaluation-drawer" :compact-action="Boolean(completionMessage)" :message="completionMessage ?? FINAL_RESULT_LOCKED_MESSAGE" />
    <h2 v-if="title" class="locked-evaluation-title">{{ title }}</h2>
    <slot name="after-title" />
    <p v-if="!completionMessage && submissionMessage" class="locked-evaluation-submission">{{ submissionMessage }}</p>
    <PerformanceComparisonNotice :comparison="comparison" :task-id="taskId" readonly />
    <PerformanceTemplateRenderer mode="readonly" :sections="sections" :answers="answers" />
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { FINAL_RESULT_LOCKED_MESSAGE, type PerformanceTemplateTask } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import PerformanceComparisonNotice from './PerformanceComparisonNotice.vue'
import PerformanceReviewCompletionNotice, { type PerformanceCompletionMessage } from './PerformanceReviewCompletionNotice.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'

const props = defineProps<{
  title?: string
  taskId?: number | string | null
  sections: PerformanceTemplateTask['form_schema']
  answers: PerformanceTemplateTask['answers']
  comparison?: PerformanceTemplateTask['comparison']
  submissions?: PerformanceTemplateTask['answer_submissions']
  anonymous?: boolean
  completionMessage?: PerformanceCompletionMessage
}>()

const submissionMessage = computed(() => {
  const latest = props.submissions?.at(-1)
  const time = formatDisplayDateTime(latest?.submitted_at, '')
  if (!latest || !time) return ''
  return props.anonymous ? '该评估内容已提交' : `以下内容由 ${latest.display_name} 在 ${time}（GMT+8） 提交`
})
</script>

<style scoped>
.locked-evaluation-title{margin:0 0 var(--spacing-4);color:var(--color-text-primary);font:600 var(--font-size-lg)/var(--performance-rich-text-line-height) var(--font-sans)}
.locked-evaluation-submission{margin:0 0 var(--spacing-3);color:var(--color-text-secondary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
</style>
