<template>
  <PerformanceFormItem :label="label" :required="required" :invalid="invalid" :error-message="errorMessage" :error-id="`${inputId}-error`">
    <div class="localized-input-field">
      <div class="localized-input-shell ui-field-state" :aria-invalid="invalid || undefined" :aria-disabled="disabled || undefined">
        <label class="localized-input-control">
          <span class="sr-only">{{ label }}</span>
          <input
            :id="inputId"
            :value="modelValue"
            :placeholder="placeholder"
            :disabled="disabled"
            :maxlength="maxlength"
            :aria-required="required || undefined"
            :aria-invalid="invalid || undefined"
            :aria-describedby="invalid ? `${inputId}-error` : undefined"
            @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
          />
          <span class="localized-input-language">中文</span>
        </label>
      </div>
      <PerformanceTextButton class="localized-input-add" :label="addLanguageLabel" aria-label="添加英文" :disabled="disabled" @click="emit('add-language')">
        <template #icon><AddOutlinedIcon /></template>
      </PerformanceTextButton>
    </div>
  </PerformanceFormItem>
</template>

<script setup lang="ts">
import AddOutlinedIcon from './AddOutlinedIcon.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformanceTextButton from './PerformanceTextButton.vue'

withDefaults(defineProps<{
  modelValue: string
  label: string
  inputId: string
  placeholder: string
  required?: boolean
  invalid?: boolean
  errorMessage?: string
  disabled?: boolean
  maxlength?: number
  addLanguageLabel?: string
}>(), { addLanguageLabel: '添加英文' })
const emit = defineEmits<{
  'update:modelValue': [value: string]
  'add-language': []
}>()
</script>

<style scoped>
.localized-input-field { width: 100%; }
.localized-input-shell { width: 100%; height: var(--performance-control-height); box-sizing: border-box; border-radius: var(--performance-control-radius); }
.localized-input-shell:not([aria-disabled]) { background: var(--color-bg-card); color: var(--color-text-primary); }
.localized-input-control { display: flex; align-items: center; width: 100%; min-width: 0; height: var(--performance-input-compact-height); padding: var(--performance-input-padding-y) var(--spacing-2) var(--performance-input-padding-y) var(--performance-input-padding-x); box-sizing: border-box; }
.localized-input-control input { flex: 1; min-width: 0; padding: 0; border: 0; outline: 0; background: transparent; color: inherit; font: 400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.localized-input-control input:disabled { cursor: inherit; }
.localized-input-language { flex: none; margin-left: var(--spacing-2); padding: 0 6px; border-radius: var(--radius-sm); background: var(--color-surface-disabled); color: var(--color-text-secondary); font-size: var(--font-size-xs); line-height: 20px; }
.localized-input-add { margin-top: var(--spacing-2); }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; }
</style>
