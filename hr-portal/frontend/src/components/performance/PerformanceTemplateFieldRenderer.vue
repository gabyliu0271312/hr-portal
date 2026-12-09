<template>
  <div class="performance-template-field summary-field" :class="{ invalid, 'performance-template-field--tag': field.type === 'tag_with_followup', 'readonly-field-rating': mode === 'readonly' && field.type === 'rating' }">
    <div v-if="!field.hide_name" class="template-field-label field-label performance-item-title" :class="{ 'readonly-label': mode === 'readonly' }"><strong><span>{{ label }}</span></strong><em v-if="mode === 'edit' && field.required" aria-label="必填">*</em></div>
    <p v-if="(field.type === 'tag_with_followup' || field.type === 'single_select') && mode === 'edit' && field.description && !field.hide_description && !props.hideItemDescription" class="template-field-description tag-preview__description">{{ field.description }}</p>
    <p v-if="!registered" class="unsupported-template-field" role="alert">不支持的填写类型</p>
    <template v-else>
    <PerformanceReadonlyAnswer v-if="mode === 'readonly'" :field="field" :value="readonlyValue" :empty-answer-text="props.emptyAnswerText" />
    <template v-else-if="field.type === 'rich_text'">
      <PerformanceRichTextEditor variant="task-entry" :class="{ invalid }" :readonly="!editable" :model-value="String(value || '')" :placeholder="field.placeholder || placeholderFallback" @update:model-value="$emit('update:value', $event)" @queue-save="$emit('queue-save')" />
    </template>
    <template v-else-if="field.type === 'rating'">
      <div class="rating-field"><PerformanceRatingControl :model-value="String(value || '')" :options="field.options || []" :allow-unknown="field.allow_unknown === true" :display-mode="field.display_mode" :interactive="editable" preview-hover :invalid="invalid" :aria-label="field.label" @update:model-value="$emit('update:value', $event)" /><span v-if="!field.options?.length" class="empty-options">暂无可用评级选项</span></div>
    </template>
    <template v-else-if="field.type === 'single_select'">
      <PerformanceSingleSelectControl :model-value="String(value || '')" :options="field.options || []" :interactive="editable" :invalid="invalid" :aria-label="field.label" @update:model-value="$emit('update:value', $event)" />
      <p v-if="!field.options?.length" class="empty-options">暂无可用选项</p>
    </template>
    <template v-else-if="field.type === 'tag_with_followup'">
      <div :class="['tag-followup', { invalid }]">
        <div class="tag-options tag-checks"><PerformanceCheckbox v-for="option in field.options || []" :key="option.id" :model-value="selectedTags.includes(option.id)" :label="option.label" :disabled="!editable && !previewOnly" :readonly="!editable && previewOnly" @update:model-value="checked => toggleTag(option.id, checked)" /><span v-if="!field.options?.length" class="empty-options">暂无可用标签选项</span></div>
        <PerformanceTagRichTextInput :model-value="value" :options="field.options || []" :editable="editable" :invalid="invalid" :assessment-preview="assessmentTagPreview" :placeholder="field.placeholder || '请输入补充说明'" @update:model-value="$emit('update:value', $event)" @queue-save="$emit('queue-save')" />
      </div>
    </template>
    <p v-if="mode === 'edit' && invalid" class="field-error">{{ error }}</p>
    </template>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import type { PerformanceTemplateField } from '@/api/performance'
import PerformanceReadonlyAnswer from './PerformanceReadonlyAnswer.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformanceRatingControl from './PerformanceRatingControl.vue'
import PerformanceRichTextEditor from './PerformanceRichTextEditor.vue'
import PerformanceSingleSelectControl from './PerformanceSingleSelectControl.vue'
import PerformanceTagRichTextInput from './PerformanceTagRichTextInput.vue'
import { isRegisteredPerformanceTemplateField } from './performanceTemplateFieldRegistry'

const props = withDefaults(defineProps<{ mode: 'edit' | 'readonly'; field: PerformanceTemplateField; value: unknown; label: string; editable?: boolean; previewOnly?: boolean; assessmentTagPreview?: boolean; invalid?: boolean; error?: string; emptyAnswerText?: string; hideItemDescription?: boolean; placeholderFallback?: string }>(), { editable: false, previewOnly: false, invalid: false, error: '', emptyAnswerText: '', hideItemDescription: false, placeholderFallback: '提示' })
const emit = defineEmits<{ 'update:value': [value: unknown]; 'queue-save': [] }>()
const registered = computed(() => isRegisteredPerformanceTemplateField(props.field, props.mode))
/** 只读态：value 为空时用字段的 previewValue（评级示例档位 / tag 全选 / 文本占位），对齐 REA read 态 */
const readonlyValue = computed(() => props.mode === 'readonly' && props.field.previewValue !== undefined && (props.value === undefined || props.value === null || props.value === '')
  ? props.field.previewValue
  : props.value)
const selectedTags = computed(() => Array.isArray(props.value) ? props.value as string[] : (props.value as { tags?: string[] } | undefined)?.tags || [])
const tagNotes = computed(() => (props.value as { notes?: Record<string, string> } | undefined)?.notes || {})
const legacyTagNote = computed(() => (props.value as { note?: string } | undefined)?.note || '')
const isLegacyTagAnswer = computed(() => { const value = props.value as { note?: string; notes?: Record<string, string> } | undefined; return Boolean(value && !Array.isArray(value) && 'note' in value && !('notes' in value)) })
function toggleTag(tag: string, checked: boolean) { if (!props.editable) return; const tags = selectedTags.value.filter(item => item !== tag); if (checked) tags.push(tag); emit('update:value', isLegacyTagAnswer.value ? { tags, note: legacyTagNote.value } : { tags, notes: tagNotes.value }) }
</script>
<style scoped>
.template-field-description{margin:var(--spacing-1) 0 var(--spacing-2);color:var(--color-text-secondary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height);white-space:pre-wrap;overflow-wrap:anywhere}
.performance-template-field--tag .template-field-label{margin-bottom:var(--spacing-2)}
.performance-template-field--tag .template-field-label:has(+.template-field-description){margin-bottom:0}
.template-field-label strong{min-width:0;font:inherit;overflow-wrap:anywhere}
.tag-options{display:flex;flex-wrap:wrap;gap:0 var(--spacing-6);margin:0 0 var(--spacing-3);padding:var(--spacing-1) var(--spacing-3) var(--spacing-3);box-sizing:border-box;border-radius:var(--radius-lg);background:var(--perf-n-50)}
.tag-options :deep(.performance-checkbox){width:auto;max-width:100%;height:auto;min-height:var(--performance-input-line-height);margin-top:var(--spacing-2);align-items:flex-start}
.tag-options :deep(.performance-checkbox__label){min-width:0;height:auto;flex:0 1 auto;overflow-wrap:anywhere}
.performance-template-field{min-width:0;max-width:100%;margin-bottom:var(--spacing-4)}
.performance-template-field:last-child{margin-bottom:0}
.template-field-label{font-family:var(--performance-field-title-font-family);display:flex;align-items:center;margin-bottom:var(--spacing-2)}
.template-field-label em{margin-left:var(--performance-required-mark-gap);color:var(--performance-field-error-color);font-style:normal}
:deep(.performance-rich-text-box.invalid),.tag-followup.invalid{border-color:var(--performance-field-border-invalid)}
.rating-field{min-width:0}
.tag-followup{min-width:0}
.selected-tags,.readonly-tags{display:flex;flex-wrap:wrap;gap:var(--spacing-1);margin-bottom:var(--spacing-1)}
.selected-tags span,.readonly-tags span{padding:0 var(--ui-tag-padding-x);border-radius:var(--ui-tag-radius);background:var(--performance-tag-selection-background);color:var(--performance-tag-selection-color);font-size:var(--ui-tag-font-size);line-height:var(--ui-tag-line-height)}
.empty-options{color:var(--color-text-placeholder);font-size:var(--font-size-md)}
.field-error{margin:var(--performance-input-label-gap) 0 0;color:var(--performance-field-error-color);font-size:var(--font-size-xs);line-height:var(--performance-template-field-error-line-height)}
.readonly-field-rating{display:flex;align-items:center;min-height:var(--ui-tag-height);gap:var(--spacing-2)}
.readonly-field-rating .template-field-label{margin-bottom:0}
.readonly-answer{min-height:var(--performance-input-line-height);color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height);white-space:pre-wrap;word-break:break-word}
.rich-answer{padding:var(--performance-readonly-answer-padding);box-sizing:border-box;background:var(--performance-review-readonly-surface);border-radius:var(--radius-md)}
.rich-answer :deep(a){color:var(--color-primary)}
.readonly-rating{display:flex;min-width:0;align-items:center;overflow:hidden;color:var(--performance-member-rating-green-color);font-size:var(--font-size-md);line-height:var(--performance-input-line-height);white-space:nowrap}
.readonly-rating-badge{display:flex;min-width:var(--performance-member-rating-min-width);max-width:100%;align-items:center;justify-content:center;padding:0 var(--spacing-25);box-sizing:border-box;border-radius:var(--performance-readonly-rating-radius);background:var(--rating-background,var(--performance-member-rating-green-background));color:var(--performance-member-rating-green-color);line-height:var(--performance-input-line-height)}
.readonly-rating-description{display:inline-block;margin-left:var(--spacing-2);overflow:hidden;text-overflow:ellipsis;color:var(--performance-member-rating-green-color)}
.readonly-tag-panel{display:flex;flex-direction:column;padding:var(--performance-readonly-answer-padding);box-sizing:border-box;background:var(--performance-review-readonly-surface);border-radius:var(--radius-lg)}
.readonly-tags{gap:0 var(--performance-readonly-tag-gap)}
.readonly-tags span.tag-tone-1,.readonly-tags span.tag-tone-3{background:var(--performance-tag-selection-alt-background);color:var(--performance-tag-selection-alt-color)}
.readonly-tag-panel .rich-answer{padding:0;background:transparent;border-radius:0}
</style>
