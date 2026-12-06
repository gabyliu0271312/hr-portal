<template>
  <div class="readonly-setting-row">
    <PerformanceCheckbox :model-value="checked" :label="label" :disabled="disabled" @update:model-value="$emit('update:checked', $event)" />
  </div>
</template>

<script setup lang="ts">
import PerformanceCheckbox from './PerformanceCheckbox.vue'

defineProps<{ label: string; checked: boolean; disabled?: boolean }>()
defineEmits<{ 'update:checked': [value: boolean] }>()
</script>

<style scoped>
.readonly-setting-row { min-width: 0; }
</style>
