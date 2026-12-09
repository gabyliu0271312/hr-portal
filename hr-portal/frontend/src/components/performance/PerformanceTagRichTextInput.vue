<template>
  <div class="tag-rich-text-input tag-preview__editor" :class="{ 'has-selection': selectedOptions.length, invalid, 'is-display-only': displayOnly, 'is-editable': editable && !displayOnly, 'tag-rich-text-input--assessment-preview': assessmentPreview }" aria-label="标签填写区域">
    <PerformanceRichTextToolbar v-if="selectedOptions.length && !displayOnly" :readonly="!editable" :active="currentEditor()?.active" @before-command="currentEditor()?.rememberSelection()" @command="currentEditor()?.command($event)" />
    <div class="tag-preview__selected-groups tag-answers">
      <div v-if="legacy && selectedOptions.length" class="tag-preview__selected-group tag-answer legacy-tag-answer">
        <div class="tag-preview__selected selected-tags"><span v-for="option in selectedOptions" :key="option.id" class="tag-preview__selected-tag">{{ option.label }}<button v-if="editable && !displayOnly" type="button" :aria-label="`删除${option.label}`" @click="remove(option.id)">×</button></span></div>
        <slot name="answer" :value="legacyNote"><PerformanceRichTextEditor :ref="element => setEditor('legacy', element)" variant="tag" hide-toolbar input-class="tag-rich-input" :readonly="!editable || displayOnly" :model-value="legacyNote" :placeholder="displayOnly && !legacyNote ? emptyAnswerText : selectedOptions[0]?.placeholder || placeholder" @update:model-value="updateLegacy" @activate="activeId = 'legacy'" @queue-save="$emit('queue-save')" /></slot>
      </div>
      <template v-else>
        <div v-for="option in selectedOptions" :key="option.id" class="tag-preview__selected-group tag-answer">
          <div class="tag-preview__selected"><span class="tag-preview__selected-tag">{{ option.label }}<em v-if="option.required && !displayOnly" aria-label="必填">*</em><button v-if="editable && !displayOnly" type="button" :aria-label="`删除${option.label}`" @click="remove(option.id)">×</button></span></div>
          <slot name="answer" :value="notes[option.id] || ''"><PerformanceRichTextEditor :ref="element => setEditor(option.id, element)" variant="tag" hide-toolbar input-class="tag-rich-input" :readonly="!editable || displayOnly" :model-value="notes[option.id] || ''" :placeholder="displayOnly && !notes[option.id] ? emptyAnswerText : option.placeholder || placeholder" @update:model-value="value => updateNote(option.id, value)" @activate="activeId = option.id" @queue-save="$emit('queue-save')" /></slot>
        </div>
      </template>
    </div>
    <div v-if="!selectedOptions.length && !displayOnly" class="tag-preview__hint tag-editor-placeholder">勾选标签后填写</div>
  </div>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PerformanceTemplateOption } from '@/api/performance'
import PerformanceRichTextEditor from './PerformanceRichTextEditor.vue'
import PerformanceRichTextToolbar from './PerformanceRichTextToolbar.vue'

const props = withDefaults(defineProps<{ modelValue: unknown; options: PerformanceTemplateOption[]; editable?: boolean; invalid?: boolean; placeholder?: string; displayOnly?: boolean; assessmentPreview?: boolean; emptyAnswerText?: string }>(), { editable: true, invalid: false, placeholder: '请输入补充说明', displayOnly: false, emptyAnswerText: '' })
const emit = defineEmits<{ 'update:modelValue': [value: { tags: string[]; notes?: Record<string, string>; note?: string }]; 'queue-save': [] }>()
const selectedTags = computed<string[]>(() => Array.isArray(props.modelValue) ? props.modelValue : (props.modelValue as { tags?: string[] } | undefined)?.tags || [])
const selectedOptions = computed(() => props.options.filter(option => selectedTags.value.includes(option.id)))
const notes = computed(() => (props.modelValue as { notes?: Record<string, string> } | undefined)?.notes || {})
const legacy = computed(() => { const value = props.modelValue; return Boolean(value && !Array.isArray(value) && typeof value === 'object' && 'note' in value && !('notes' in value)) })
const legacyNote = computed(() => (props.modelValue as { note?: string } | undefined)?.note || '')
const activeId = ref('')
const editors: Record<string, InstanceType<typeof PerformanceRichTextEditor>> = {}
function setEditor(id: string, element: unknown) { if (element) editors[id] = element as InstanceType<typeof PerformanceRichTextEditor>; else delete editors[id] }
function currentEditor() { const id = legacy.value ? 'legacy' : selectedOptions.value.some(option => option.id === activeId.value) ? activeId.value : selectedOptions.value[0]?.id; return id ? editors[id] : undefined }
function updateNote(id: string, value: string) { if (props.editable && !props.displayOnly) emit('update:modelValue', { tags: selectedTags.value, notes: { ...notes.value, [id]: value } }) }
function updateLegacy(value: string) { if (props.editable && !props.displayOnly) emit('update:modelValue', { tags: selectedTags.value, note: value }) }
function remove(id: string) { if (props.editable && !props.displayOnly) { const tags = selectedTags.value.filter(tag => tag !== id); emit('update:modelValue', legacy.value ? { tags, note: legacyNote.value } : { tags, notes: notes.value }); emit('queue-save') } }
</script>
<style scoped>
.tag-rich-text-input{display:flex;flex-direction:column;width:100%;min-width:0;max-width:100%;min-height:var(--performance-tag-rich-text-min-height);padding:var(--ui-tag-padding-x) var(--spacing-2) 0;box-sizing:border-box;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card)}
.tag-rich-text-input.is-editable:hover,.tag-rich-text-input.is-editable:focus-within{border-color:var(--color-primary)}
.tag-rich-text-input.invalid,.tag-rich-text-input.invalid:hover,.tag-rich-text-input.invalid:focus-within{border-color:var(--performance-field-border-invalid)}
.has-selection{min-height:0}.tag-rich-text-input.is-display-only{min-height:0;padding:var(--performance-readonly-answer-padding);border:0;background:var(--performance-review-readonly-surface);pointer-events:none}
.tag-rich-text-input.is-display-only .tag-preview__selected-groups{gap:var(--performance-readonly-tag-gap)}
.tag-rich-text-input.is-display-only .tag-preview__selected-group{margin-bottom:0}
.tag-rich-text-input.is-display-only .tag-preview__selected{min-height:0;margin-bottom:var(--spacing-1)}
.tag-rich-text-input> :deep(.performance-rich-toolbar){flex:none;height:var(--control-height);gap:0;padding:0 calc(var(--spacing-1) / 2) var(--spacing-2) 0}
.tag-rich-text-input> :deep(.performance-rich-toolbar button),.tag-rich-text-input> :deep(.performance-rich-toolbar .rich-toolbar-icon){margin:0 var(--spacing-1);border-radius:var(--radius-md)}
.tag-preview__selected-groups{display:flex;flex:none;flex-direction:column;min-width:0;gap:var(--spacing-1)}
.tag-preview__selected-group{display:flex;flex-direction:column;min-width:0;max-width:100%;margin-bottom:var(--spacing-2)}
.tag-preview__selected{display:flex;flex-wrap:wrap;align-items:center;min-width:0;min-height:var(--ui-tag-height);margin:0 0 var(--spacing-1);gap:var(--spacing-1)}
.tag-preview__selected-tag{display:inline-flex;align-items:center;max-width:100%;padding:0 var(--ui-tag-padding-x);border-radius:var(--ui-tag-radius);background:var(--performance-tag-selection-background);color:var(--performance-tag-selection-color);font-size:var(--ui-tag-font-size);line-height:var(--ui-tag-line-height);overflow-wrap:anywhere}
.tag-preview__selected-group:nth-child(even) .tag-preview__selected-tag{background:var(--performance-tag-selection-alt-background);color:var(--performance-tag-selection-alt-color)}
.tag-preview__selected-tag button{flex:none;width:var(--performance-icon-size);height:var(--performance-icon-size);margin-left:var(--spacing-1);padding:0;border:0;border-radius:50%;background:transparent;color:currentColor;font-size:var(--font-size-lg);line-height:var(--font-size-md);cursor:pointer}
.tag-preview__selected-tag button:hover,.tag-preview__selected-tag button:focus-visible{background:var(--performance-tag-selection-remove-hover)}
.tag-preview__selected-tag em{margin-left:var(--performance-required-mark-gap);color:var(--performance-field-error-color);font-style:normal}
.tag-preview__hint{margin:0;color:var(--color-text-placeholder);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}
.tag-rich-text-input--assessment-preview {
  min-height: 0;
  border-width: var(--ui-control-border-width);
  border-radius: var(--performance-assessment-tag-preview-radius);
  background: transparent;
}
.tag-rich-text-input--assessment-preview .tag-preview__hint {
  margin-block-end: var(--performance-assessment-tag-preview-empty-space);
}
.tag-rich-text-input--assessment-preview .tag-preview__selected-groups { gap: 0; }
.tag-rich-text-input--assessment-preview .tag-preview__selected-tag { min-height: var(--ui-tag-height); }
.tag-rich-text-input--assessment-preview :deep(.rich-editor-host--tag :is(.performance-rich-text-box, .performance-rich-text-box__content, .next-remix-rich-text-editor-content, .rich-input)) {
  min-height: var(--performance-assessment-tag-preview-answer-min-height);
}
</style>
