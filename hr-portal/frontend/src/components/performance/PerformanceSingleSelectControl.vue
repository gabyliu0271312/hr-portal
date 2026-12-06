<script setup lang="ts">
import { computed } from 'vue'
import type { PerformanceTemplateOption } from '@/api/performance'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'

const props = withDefaults(defineProps<{
  modelValue?: string
  options?: PerformanceTemplateOption[]
  interactive?: boolean
  invalid?: boolean
  ariaLabel?: string
}>(), { modelValue: '', options: () => [], interactive: false, invalid: false, ariaLabel: '' })

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const radioOptions = computed(() => props.options.map(option => ({ value: option.id, label: option.label })))
</script>

<template>
  <PerformanceRadioGroup
    class="performance-single-select"
    name="performance-single-select"
    :model-value="modelValue"
    :options="radioOptions"
    :readonly="!interactive"
    :invalid="invalid"
    :aria-label="ariaLabel"
    gap="0 var(--spacing-6)"
    @update:model-value="emit('update:modelValue', $event)"
  />
</template>
