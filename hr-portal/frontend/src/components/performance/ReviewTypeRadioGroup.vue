<script setup lang="ts">
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'

withDefaults(defineProps<{ modelValue: string; disabled?: boolean }>(), { disabled: false })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const options = ['评级', '评分', '评分映射等级型'].map(value => ({ value, label: value, showInfo: true }))
</script>

<template>
  <PerformanceRadioGroup
    class="review-type-radio-group"
    name="review-type"
    aria-label="评估类型"
    :model-value="modelValue"
    :disabled="disabled"
    :options="options"
    @update:model-value="emit('update:modelValue', $event)"
  />
</template>
