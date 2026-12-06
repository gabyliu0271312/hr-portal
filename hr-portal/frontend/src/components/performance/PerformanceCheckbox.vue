<script setup lang="ts">
import UiCheckbox from '../ui/UiCheckbox.vue'

defineProps<{
  modelValue: boolean
  label: string
  disabled?: boolean
  readonly?: boolean
  indeterminate?: boolean
  invalid?: boolean
  hideLabel?: boolean
}>()
defineEmits<{ 'update:modelValue': [value: boolean] }>()
</script>

<template>
  <UiCheckbox
    class="performance-checkbox"
    :class="{ 'performance-checkbox--disabled': disabled, 'performance-checkbox--readonly': readonly && !disabled }"
    :model-value="modelValue"
    :disabled="disabled"
    :readonly="readonly"
    :indeterminate="indeterminate"
    :invalid="invalid"
    :hide-label="hideLabel"
    :aria-label="label"
    compact
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <slot name="label">{{ label }}</slot>
  </UiCheckbox>
</template>

<style scoped>
.performance-checkbox { width: 100%; font-family: var(--font-sans); }
</style>
