<script setup lang="ts">
import type { AggregateDuration, AggregateTenureMapping } from '@/api/performance'
import PerformanceNumberInput from '../PerformanceNumberInput.vue'
import PerformanceSearchSelect from '../PerformanceSearchSelect.vue'

const props = defineProps<{ row: AggregateTenureMapping; disabled: boolean }>()
const emit = defineEmits<{ 'update:row': [row: AggregateTenureMapping] }>()
const units = [{ value: 'month', label: '月' }, { value: 'year', label: '年' }]
const upperUnits = [...units, { value: 'until', label: '至今' }]

function updateLower(key: 'amount' | 'unit', value: string) {
  const lower = { ...props.row.lower }
  if (key === 'amount') lower.amount = value === '' ? NaN : Number(value)
  else if (value === 'month' || value === 'year') lower.unit = value
  emit('update:row', { ...props.row, lower })
}

function updateUpperUnit(value: string | string[] | null) {
  let upper: AggregateDuration | null = props.row.upper
  if (value === 'until') upper = null
  if (value === 'month' || value === 'year') upper = { amount: upper?.amount ?? 1, unit: value }
  emit('update:row', { ...props.row, upper })
}

function updateUpperAmount(value: string) {
  if (props.row.upper) emit('update:row', { ...props.row, upper: { ...props.row.upper, amount: value === '' ? NaN : Number(value) } })
}
</script>

<template>
  <div class="aggregate-tenure-range" :class="{ 'is-disabled': disabled }">
    <div class="aggregate-tenure-bound">
      <PerformanceNumberInput :model-value="Number.isFinite(row.lower.amount) ? row.lower.amount : ''" aria-label="入职时长下限" :disabled="disabled" :max="1200" :show-controls="false" @update:model-value="updateLower('amount', $event)" />
      <PerformanceSearchSelect :model-value="row.lower.unit" aria-label="入职时长下限单位" :options="units" :disabled="disabled" selection-style="plain" @update:model-value="typeof $event === 'string' && updateLower('unit', $event)" />
    </div>
    <span class="aggregate-tenure-operator">≤</span>
    <span class="aggregate-tenure-label">入职时长</span>
    <span class="aggregate-tenure-operator">&lt;</span>
    <div class="aggregate-tenure-bound">
      <PerformanceNumberInput v-if="row.upper" :model-value="Number.isFinite(row.upper.amount) ? row.upper.amount : ''" aria-label="入职时长上限" :disabled="disabled" :max="1200" :show-controls="false" @update:model-value="updateUpperAmount" />
      <PerformanceNumberInput v-else model-value="--" aria-label="无入职时长上限" disabled :show-controls="false" />
      <PerformanceSearchSelect :model-value="row.upper?.unit ?? 'until'" aria-label="入职时长上限单位" :options="upperUnits" :disabled="disabled" selection-style="plain" @update:model-value="updateUpperUnit" />
    </div>
  </div>
</template>

<style scoped>
.aggregate-tenure-range, .aggregate-tenure-bound { display: flex; align-items: center; min-width: 0; gap: var(--spacing-1); }
.aggregate-tenure-range { flex-wrap: wrap; gap: var(--spacing-2); }
.aggregate-tenure-bound > :first-child { flex: 0 0 var(--performance-aggregate-range-number-width); }
.aggregate-tenure-bound > :last-child { flex: 0 0 var(--performance-aggregate-range-unit-width); }
.aggregate-tenure-bound :deep(.performance-select-shell__selector.is-plain.has-value) { padding-inline: var(--spacing-1); }
.aggregate-tenure-bound :deep(.performance-select-shell__arrow) { margin-left: var(--spacing-1); }
.aggregate-tenure-label { padding-inline: var(--spacing-1); white-space: nowrap; }
.aggregate-tenure-operator { display: grid; place-items: center; width: var(--performance-control-height); height: var(--performance-control-height); border: var(--ui-control-border-width) solid var(--performance-control-border); border-radius: var(--radius-md); background: var(--color-bg-card); box-sizing: border-box; }
.is-disabled .aggregate-tenure-operator { color: var(--color-text-quaternary); background: var(--performance-field-disabled-background); border-color: var(--color-line-divider); }
</style>
