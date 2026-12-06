<template>
  <div class="segmented-control" :class="[`size-${size}`, `variant-${variant}`, { readonly }]" role="radiogroup" :aria-label="ariaLabel || undefined">
    <label
      v-for="(option, index) in options"
      :key="option.value"
      class="segment"
      :class="{ checked: modelValue === option.value, first: index === 0, last: index === options.length - 1, disabled: option.disabled }"
      :title="option.disabled ? '该功能暂不可用' : undefined"
    >
      <input type="radio" :name="groupName" :value="option.value" :checked="modelValue === option.value" :disabled="readonly || option.disabled" @change="select($event, option)" />
      <span v-if="option.icon" class="segment-icon" aria-hidden="true"><component :is="option.icon" /></span>
      <span class="segment-label">{{ option.label }}</span>
    </label>
  </div>
</template>

<script setup lang="ts">
import { getCurrentInstance, type Component } from 'vue'
import { syncPerformanceRadioSelection } from './PerformanceRadioGroup.vue'

export interface PerformanceSegmentedOption {
  value: string
  label: string
  icon?: Component
  disabled?: boolean
}

const props = withDefaults(defineProps<{
  modelValue: string
  options: PerformanceSegmentedOption[]
  size?: 'md' | 'sm'
  variant?: 'default' | 'calibration' | 'invite'
  ariaLabel?: string
  readonly?: boolean
}>(), {
  size: 'md',
  variant: 'default',
  ariaLabel: '',
})

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const groupName = `performance-segmented-${getCurrentInstance()!.uid}`

function select(event: Event, option: PerformanceSegmentedOption) {
  if (!props.readonly && !option.disabled && option.value !== props.modelValue) emit('update:modelValue', option.value)
  syncPerformanceRadioSelection(event, () => props.modelValue)
}
</script>

<style scoped>
.segmented-control { display: inline-flex; flex-wrap: wrap; min-width: 0; max-width: 100%; background: var(--color-bg-card); border-radius: var(--radius-md); }
.segment { display: inline-flex; position: relative; align-items: center; box-sizing: border-box; min-width: var(--ui-choice-target-size); min-height: var(--ui-choice-target-size); max-width: 100%; border: var(--ui-control-border-width) solid var(--ui-choice-border); background: var(--color-bg-card); color: var(--color-text-primary); cursor: pointer; font-family: inherit; line-height: var(--performance-input-line-height); }
.segment input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: inherit; }
.segment.first { border-radius: var(--radius-md) 0 0 var(--radius-md); }
.segment.last { border-start-end-radius: var(--radius-md); border-end-end-radius: var(--radius-md); }
.segment + .segment { margin-inline-start: calc(-1 * var(--ui-control-border-width)); }
.segmented-control.size-md .segment { padding: var(--spacing-1) var(--spacing-5); font-size: var(--font-size-md); font-weight: var(--font-weight-normal); }
.segmented-control.size-sm .segment { padding: calc(var(--spacing-1) / 2) var(--spacing-2); font-size: var(--font-size-xs); font-weight: var(--font-weight-medium); line-height: var(--spacing-5); }
.segmented-control:not(.readonly) .segment:not(.disabled):hover { z-index: var(--ui-choice-active-layer); background: var(--performance-tag-blue-background); border-color: var(--color-primary); color: var(--color-primary-hover); }
.segmented-control:not(.readonly) .segment:not(.disabled):active { background: var(--performance-report-matrix-heat-medium); }
.segmented-control .segment.checked { z-index: var(--ui-choice-active-layer); border-color: var(--color-primary); color: var(--color-primary-hover); font-weight: var(--font-weight-medium); }
.segment:has(input:focus-visible) { z-index: var(--ui-choice-focus-layer); outline: var(--ui-radio-focus-width) solid var(--color-primary-hover); }
.segment.disabled { border-color: var(--color-border); color: var(--color-text-placeholder); cursor: not-allowed; }
.segmented-control.readonly .segment { cursor: default; }
.segment-icon { display: inline-flex; flex: none; width: var(--performance-inline-choice-icon-size); height: var(--performance-inline-choice-icon-size); margin-right: var(--spacing-1); }
.segment-icon :deep(svg) { width: 100%; height: 100%; }
.segment-label { min-width: 0; max-width: 240px; overflow-wrap: anywhere; }
.segmented-control.variant-calibration { flex-wrap: nowrap; border-radius: var(--performance-calibration-filter-radius); }
.segmented-control.variant-calibration .segment { min-height: var(--performance-calibration-filter-height); padding: 0 var(--performance-calibration-filter-padding-x); font-size: var(--performance-calibration-filter-font-size); line-height: var(--performance-calibration-filter-line-height); }
.variant-calibration .segment.first { border-start-start-radius: var(--performance-calibration-filter-radius); border-end-start-radius: var(--performance-calibration-filter-radius); }
.variant-calibration .segment.last { border-start-end-radius: var(--performance-calibration-filter-radius); border-end-end-radius: var(--performance-calibration-filter-radius); }
.segmented-control.variant-invite .segment { padding-inline: var(--spacing-4); }
.segmented-control.variant-invite.readonly .segment:not(.checked) { border-color: var(--performance-invite-border-color); }
</style>
