<script setup lang="ts">
import type { AggregateDuration, AggregateTenureMapping } from '@/api/performance'
import PerformanceNumberInput from '../PerformanceNumberInput.vue'
import PerformanceSearchSelect from '../PerformanceSearchSelect.vue'

const props = defineProps<{ row: AggregateTenureMapping; disabled: boolean; invalid: boolean }>()
const emit = defineEmits<{ 'update:row': [row: AggregateTenureMapping] }>()
const units = [{ value: 'month', label: '月' }, { value: 'year', label: '年' }]
const upperUnits = [...units, { value: 'until', label: '至今' }]
const operators = [{ value: 'lt', label: '<' }, { value: 'lte', label: '≤' }]

function updateOperator(bound: 'lower_inclusive' | 'upper_inclusive', value: string | string[] | null) {
  if (value === 'lt' || value === 'lte') emit('update:row', { ...props.row, [bound]: value === 'lte' })
}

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
    <PerformanceNumberInput
      class="aggregate-tenure-bound" :model-value="Number.isFinite(row.lower.amount) ? row.lower.amount : ''"
      aria-label="入职时长下限" :disabled="disabled" :max="1200" suffix-variant="addon"
      :invalid="invalid && !Number.isInteger(row.lower.amount)"
      control-height="var(--performance-aggregate-range-bound-height)" @update:model-value="updateLower('amount', $event)"
    >
      <template #suffix>
        <PerformanceSearchSelect :model-value="row.lower.unit" aria-label="入职时长下限单位" :options="units" :disabled="disabled" selection-style="plain" @update:model-value="typeof $event === 'string' && updateLower('unit', $event)" />
      </template>
    </PerformanceNumberInput>
    <div class="aggregate-tenure-operator">
      <PerformanceSearchSelect :model-value="row.lower_inclusive === false ? 'lt' : 'lte'" aria-label="入职时长下限比较符" :options="operators" :disabled="disabled" selection-style="plain" @update:model-value="updateOperator('lower_inclusive', $event)" />
    </div>
    <span class="aggregate-tenure-label">入职时长</span>
    <div class="aggregate-tenure-operator">
      <PerformanceSearchSelect :model-value="row.upper_inclusive ? 'lte' : 'lt'" aria-label="入职时长上限比较符" :options="operators" :disabled="disabled || !row.upper" selection-style="plain" @update:model-value="updateOperator('upper_inclusive', $event)" />
    </div>
    <PerformanceNumberInput
      class="aggregate-tenure-bound" :model-value="row.upper ? (Number.isFinite(row.upper.amount) ? row.upper.amount : '') : '--'"
      :aria-label="row.upper ? '入职时长上限' : '无入职时长上限'" :disabled="disabled || !row.upper" :max="1200" suffix-variant="addon"
      :invalid="invalid && !!row.upper && !Number.isInteger(row.upper.amount)"
      control-height="var(--performance-aggregate-range-bound-height)" @update:model-value="updateUpperAmount"
    >
      <template #suffix>
        <PerformanceSearchSelect :class="{ 'aggregate-tenure-unit--until': !row.upper }" :model-value="row.upper?.unit ?? 'until'" aria-label="入职时长上限单位" :options="upperUnits" :disabled="disabled" selection-style="plain" @update:model-value="updateUpperUnit" />
      </template>
    </PerformanceNumberInput>
  </div>
</template>

<style scoped>
.aggregate-tenure-range { display: flex; flex-wrap: wrap; align-items: center; min-width: 0; gap: var(--spacing-2); }
.aggregate-tenure-bound { flex: 1 1 var(--performance-aggregate-range-bound-min-width); min-width: min(100%, var(--performance-aggregate-range-bound-min-width)); --performance-number-addon-width: var(--performance-aggregate-range-select-width); }
.aggregate-tenure-bound :deep(.number-stepper) { inset-inline-end: calc(var(--performance-number-addon-width) + var(--ui-control-border-width)); border-inline-start: var(--ui-control-border-width) solid var(--performance-field-border); }
.aggregate-tenure-bound :deep(.number-input-suffix > .performance-select-shell) { width: 100%; min-width: 0; }
.aggregate-tenure-bound :deep(.performance-select-shell__selector) { height: 100%; border: 0; border-radius: 0 var(--performance-control-radius) var(--performance-control-radius) 0; }
.aggregate-tenure-bound :deep(.performance-select-shell__selector:not(.disabled, .is-open, :focus-within)) { background: transparent; }
.aggregate-tenure-bound :deep(.aggregate-tenure-unit--until.is-plain.has-value) { padding-inline: var(--spacing-1); }
.aggregate-tenure-bound :deep(.performance-select-shell__arrow), .aggregate-tenure-operator :deep(.performance-select-shell__arrow) { margin-inline-start: auto; }
.aggregate-tenure-label { white-space: nowrap; }
.aggregate-tenure-operator { flex: 0 0 var(--performance-aggregate-range-select-width); min-width: 0; }
@media (max-width: 42.5em) {
  .aggregate-tenure-range { display: grid; grid-template-columns: var(--performance-aggregate-range-select-width) minmax(0, 1fr) var(--performance-aggregate-range-select-width); }
  .aggregate-tenure-bound:first-child { grid-column: 1 / 3; }
  .aggregate-tenure-label { grid-column: 1 / -1; text-align: center; }
  .aggregate-tenure-bound:last-child { grid-column: 2 / 4; }
}
</style>
