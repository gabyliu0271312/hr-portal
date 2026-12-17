<template>
  <div class="performance-form-item" :class="{ 'performance-form-item--invalid': invalid, 'performance-form-item--compact': compact }">
    <div v-if="label !== undefined || $slots['label-extra']" class="performance-form-item__label" :class="{ 'performance-form-item__label--global': globalLabel }"><label v-if="inputId" :for="inputId"><PerformanceRequiredLabel :label="label ?? ''" :required="required" /></label><PerformanceRequiredLabel v-else :label="label ?? ''" :required="required" /><slot name="label-extra" /></div>
    <div v-if="$slots.description" class="performance-form-item__description"><slot name="description" /></div>
    <div class="performance-form-item__control" :aria-describedby="describedBy">
      <slot />
    </div>
    <p v-if="warning && !invalid" :id="warningId" class="performance-form-item__warning">{{ warning }}</p>
    <span v-if="hint && !invalid" class="performance-form-item__hint">{{ hint }}</span>
    <span v-if="invalid" :id="errorId" class="performance-form-item__error" role="alert">{{ errorMessage }}</span>
  </div>
</template>

<script setup lang="ts">
import PerformanceRequiredLabel from './PerformanceRequiredLabel.vue'

withDefaults(defineProps<{
  label?: string
  inputId?: string
  required?: boolean
  invalid?: boolean
  errorMessage?: string
  hint?: string
  warning?: string
  warningId?: string
  errorId?: string
  describedBy?: string
  compact?: boolean
  globalLabel?: boolean
}>(), {
  required: false,
  invalid: false,
  errorMessage: '此项为必填',
  hint: '',
  errorId: undefined,
  describedBy: undefined,
  compact: false,
})
</script>

<style scoped>
.performance-form-item { min-width: 0; margin-bottom: var(--performance-input-field-gap); }
.performance-form-item--compact { margin-bottom: 0; }
.performance-form-item__label { display: flex; align-items: baseline; min-height: var(--performance-input-line-height); margin-bottom: var(--performance-field-label-gap); column-gap: var(--performance-info-icon-gap); color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-input-line-height); }
.performance-form-item__label--global { align-items: flex-start; box-sizing: border-box; min-height: var(--ui-form-label-height); margin-bottom: 0; padding-bottom: var(--ui-form-label-gap); font-weight: var(--ui-form-label-weight); line-height: var(--ui-form-label-line-height); }
.performance-form-item__warning { margin: var(--performance-field-warning-gap) 0 0; color: var(--performance-field-warning-color); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.performance-form-item__description { margin: 0 0 var(--spacing-2); color: var(--performance-field-help-color); font-size: var(--font-size-sm); line-height: var(--performance-field-error-line-height); }
.performance-form-item__control { min-width: 0; }
.performance-form-item__hint { display: block; margin-top: var(--performance-field-error-gap); color: var(--performance-field-help-color); font-size: var(--font-size-sm); line-height: var(--performance-field-error-line-height); }
.performance-form-item__error { display: block; margin-top: var(--performance-field-error-gap); color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.performance-form-item--invalid:where(:has(> .performance-form-item__label)) :deep(.performance-search-select__trigger) { border-color: var(--performance-field-border-invalid); }
</style>
