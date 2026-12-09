<script lang="ts">
import { nextTick } from 'vue'

export function syncPerformanceRadioSelection(event: Event, getValue: () => string) {
  const target = event.target as HTMLInputElement
  const group = target.closest('[role="radiogroup"]')
  void nextTick(() => {
    const value = getValue()
    for (const radio of group?.querySelectorAll<HTMLInputElement>('input[type="radio"]') ?? []) {
      if (radio.name === target.name) radio.checked = radio.value === value
    }
  })
}
</script>

<script setup lang="ts">
import { getCurrentInstance } from 'vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import { PERFORMANCE_INFO_PLACEHOLDER } from './performanceInfoPlaceholder'

export interface PerformanceRadioOption {
  value: string
  label: string
  description?: string | null
  disabled?: boolean
  showInfo?: boolean
  info?: string | string[]
  image?: string | string[]
  imageFlush?: boolean
  imageInset?: boolean
  imageAlt?: string
  infoWidth?: number | string
}

const props = withDefaults(defineProps<{
  modelValue: string
  options: PerformanceRadioOption[]
  name?: string
  disabled?: boolean
  readonly?: boolean
  invalid?: boolean
  gap?: number | string
  infoWidth?: number | string
  direction?: 'horizontal' | 'vertical'
  ariaLabel?: string
  variant?: 'default' | 'card'
}>(), {
  name: 'performance-radio',
  disabled: false,
  gap: 'var(--spacing-6)',
  direction: 'horizontal',
  ariaLabel: '',
  variant: 'default',
})

const groupId = getCurrentInstance()!.uid
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

function select(event: Event, option: PerformanceRadioOption) {
  if (!props.disabled && !props.readonly && !option.disabled) emit('update:modelValue', option.value)
  syncPerformanceRadioSelection(event, () => props.modelValue)
}
</script>

<template>
  <div class="performance-radio-group" :class="[`performance-radio-group--${direction}`, { 'performance-radio-group--card': variant === 'card', 'performance-radio-group--invalid': invalid }]" role="radiogroup" :aria-label="ariaLabel || undefined" :aria-invalid="invalid || undefined" :style="{ gap: typeof gap === 'number' ? `${gap}px` : gap }">
    <div v-for="option in options" :key="option.value" class="performance-radio-entry" :class="{ checked: modelValue === option.value }">
      <label class="performance-radio-option" :class="{ checked: modelValue === option.value, disabled: disabled || option.disabled, readonly, 'has-preview': $slots.preview }">
        <span class="performance-radio-choice">
          <input type="radio" :name="`${name}-${groupId}`" :value="option.value" :checked="modelValue === option.value" :disabled="disabled || readonly || option.disabled" @change="select($event, option)" />
          <span class="radio-wallpaper" aria-hidden="true"></span>
          <span class="radio-label"><slot name="label" :option="option">{{ option.label }}</slot></span>
          <PerformanceInfoPopover
            v-if="option.showInfo || option.info || option.image"
            class="info-icon"
            :content="option.image ? option.info || '' : option.info || PERFORMANCE_INFO_PLACEHOLDER"
            :image="option.image"
            :image-flush="option.imageFlush"
            :image-inset="option.imageInset"
            :image-alt="option.imageAlt"
            :width="option.infoWidth ?? infoWidth"
            @click.prevent.stop
          />
        </span>
        <span v-if="$slots.preview" class="performance-radio-preview" aria-hidden="true"><slot name="preview" :option="option" /></span>
      </label>
      <span v-if="$slots['after-option']" class="performance-radio-after"><slot name="after-option" :option="option" /></span>
    </div>
  </div>
</template>

<style scoped>
.performance-radio-group { display: inline-flex; flex-wrap: wrap; align-items: center; min-width: 0; max-width: 100%; min-height: var(--ui-choice-target-size); }
.performance-radio-group--vertical { flex-flow: column nowrap; align-items: flex-start; }
.performance-radio-option { position: relative; display: inline-flex; align-items: center; min-width: 0; min-height: var(--ui-choice-target-size); color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); cursor: pointer; }
.performance-radio-choice { display: contents; }
.performance-radio-option input { position: absolute; width: var(--performance-workbench-editor-radio-size); height: var(--performance-workbench-editor-radio-size); margin: 0; opacity: 0; cursor: inherit; }
.radio-wallpaper { pointer-events: none; flex: 0 0 var(--performance-workbench-editor-radio-size); width: var(--performance-workbench-editor-radio-size); height: var(--performance-workbench-editor-radio-size); margin-right: var(--performance-field-label-gap); box-sizing: border-box; border: var(--ui-control-border-width) solid var(--ui-choice-border); border-radius: 50%; background: var(--color-bg-card); }
.performance-radio-option.checked .radio-wallpaper { border: var(--ui-radio-checked-border-width) solid var(--color-primary-hover); }
.performance-radio-group--invalid .radio-wallpaper { border-color: var(--performance-field-border-invalid); }
.performance-radio-option input:focus-visible + .radio-wallpaper { outline: var(--ui-radio-focus-width) solid var(--color-primary-hover); outline-offset: var(--ui-radio-focus-width); }
.performance-radio-option.disabled { color: var(--color-text-placeholder); cursor: not-allowed; }
.performance-radio-option.disabled .radio-wallpaper { border-color: var(--color-border); background: var(--color-surface-disabled); }
.performance-radio-option.readonly { cursor: default; }
.radio-label { min-width: 0; overflow-wrap: anywhere; }
.performance-radio-option.has-preview { display: flex; flex: 1; flex-direction: column; align-items: stretch; }
.has-preview .performance-radio-choice { position: relative; display: flex; align-items: center; min-height: var(--ui-choice-target-size); }
.performance-radio-preview { display: block; }
.info-icon { display:inline-flex; flex: 0 0 var(--performance-info-icon-size); width: var(--performance-info-icon-size); height: var(--performance-info-icon-size); margin-left: var(--performance-radio-info-gap, var(--performance-info-icon-gap)); color: var(--performance-info-icon-color); }
.info-icon :deep(.performance-info-popover__anchor:hover){color:var(--color-primary) !important}
.performance-radio-entry { display: inline-flex; align-items: center; min-width: 0; }
.performance-radio-after { display: inline-flex; align-items: center; margin-left: var(--performance-info-icon-gap); }
.performance-radio-after:empty { display: none; }
.performance-radio-group--card { display: flex; width: 100%; }
.performance-radio-group--card .performance-radio-entry { display: flex; align-items: center; width: 100%; min-width: 0; padding: var(--spacing-4); box-sizing: border-box; border: var(--ui-control-border-width) solid var(--performance-template-option-border); border-radius: var(--radius-lg); }
.performance-radio-group--card .performance-radio-entry.checked { border-color: var(--color-primary); }
.performance-radio-group--card .performance-radio-option { flex: 1; min-width: 0; height: auto; align-items: baseline; margin-right: var(--spacing-6); }
.performance-radio-group--card .radio-wallpaper { position: relative; top: var(--ui-radio-focus-width); }
.performance-radio-group--card .radio-label { min-width: 0; white-space: normal; }
</style>
