<script setup lang="ts">
import { ref } from 'vue'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'
import ReviewQuestionOrderPreview from './ReviewQuestionOrderPreview.vue'

type Order = 'top' | 'bottom'
const props = withDefaults(defineProps<{ fillOrder?: Order; viewOrder?: Order }>(), { fillOrder: 'top', viewOrder: 'top' })
const emit = defineEmits<{ 'update:fillOrder': [value: Order]; 'update:viewOrder': [value: Order] }>()

const fillOrder = ref(props.fillOrder)
const viewOrder = ref(props.viewOrder)
const groups = [
  { label: '填写顺序', model: fillOrder, update: (value: Order) => emit('update:fillOrder', value) },
  { label: '查看顺序', model: viewOrder, update: (value: Order) => emit('update:viewOrder', value) },
]
const orderOptions = [{ value: 'top', label: '总项在上' }, { value: 'bottom', label: '总项在下' }]

function selectOrder(group: typeof groups[number], value: string) {
  group.model.value = value as Order
  group.update(value as Order)
}
</script>

<template>
  <div class="order-section" data-component="review-question-order-section">
    <div class="order-section-title">评估项的填写和查看顺序</div>
    <div class="order-columns">
      <div v-for="group in groups" :key="group.label" class="order-column">
        <div class="order-label">{{ group.label }}</div>
        <PerformanceRadioGroup class="order-options" :model-value="group.model.value" :options="orderOptions" :aria-label="group.label" gap="var(--spacing-2)" @update:model-value="selectOrder(group, $event)">
          <template #preview="{ option }">
            <span class="order-preview"><ReviewQuestionOrderPreview :total-position="option.value as Order" /></span>
          </template>
        </PerformanceRadioGroup>
      </div>
    </div>
  </div>
</template>

<style scoped>
.order-section { width: 758px; max-width: 100%; margin-top: var(--spacing-6); color: var(--color-text-primary); }
.order-section-title { margin-bottom: var(--spacing-1); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-input-line-height); }
.order-columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--spacing-4); }
.order-column { min-width: 0; }
.order-label { margin-bottom: var(--spacing-2); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.order-options { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); width: 368px; }
.order-options :deep(.performance-radio-entry) { align-items: stretch; }
.order-options :deep(.performance-radio-option) { box-sizing: border-box; overflow: hidden; border: var(--ui-control-border-width) solid var(--performance-content-option-card-border); border-radius: var(--radius-lg); background: var(--color-bg-card); }
.order-options :deep(.performance-radio-option.checked) { border-color: var(--color-primary); }
.order-options :deep(.performance-radio-choice) { padding: var(--spacing-2) var(--spacing-3); min-height: var(--spacing-8); box-sizing: border-box; border-bottom: var(--ui-control-border-width) solid var(--performance-content-option-card-border); }
.order-options :deep(.checked .performance-radio-choice) { background: var(--performance-notice-info-background); border-bottom-color: transparent; }
.order-preview { display: flex; align-items: center; justify-content: center; height: 92px; }
.order-preview svg { max-width: 100%; }
@media (max-width: 820px) {
  .order-columns { grid-template-columns: minmax(0, 1fr); }
}
</style>
