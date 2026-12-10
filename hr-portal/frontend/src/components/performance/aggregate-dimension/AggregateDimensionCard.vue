<script setup lang="ts">
import { computed } from 'vue'
import type { AggregateDimensionCard, AggregateDimensionKind, AggregateDimensionLanguage, AggregateDimensionOptions, AggregateTenureMapping, AggregateValueMapping } from '@/api/performance'
import AddOutlinedIcon from '../AddOutlinedIcon.vue'
import PerformanceFormItem from '../PerformanceFormItem.vue'
import PerformanceIconButton from '../PerformanceIconButton.vue'
import PerformanceJobFamilySelect from '../PerformanceJobFamilySelect.vue'
import PerformanceOrganizationTreeSelect from '../PerformanceOrganizationTreeSelect.vue'
import PerformancePositionLevelSelect from '../PerformancePositionLevelSelect.vue'
import PerformanceRequiredLabel from '../PerformanceRequiredLabel.vue'
import PerformanceTextButton from '../PerformanceTextButton.vue'
import PerformanceTextField from '../PerformanceTextField.vue'
import AggregateTenureRange from './AggregateTenureRange.vue'
import { dimensionLabels, mappingValueError, missingChineseName, newMapping } from './aggregateDimensions'

const card = defineModel<AggregateDimensionCard>({ required: true })
const props = defineProps<{ index: number; kind: AggregateDimensionKind; language: AggregateDimensionLanguage; options: AggregateDimensionOptions; disabled: boolean; submitted: boolean }>()
const required = computed(() => props.language === 'zh-CN')
const nameErrorId = computed(() => props.submitted && required.value && missingChineseName(card.value.names) ? `${card.value.id}-name-error` : undefined)
const mappingRows = computed(() => card.value.rows.map((row, index) => {
  const prefix = `${card.value.id}-mapping-${index}`
  const valueError = props.submitted ? mappingValueError(row, props.kind) : ''
  return {
    row, valueError,
    labelErrorId: props.submitted && required.value && missingChineseName(row.names) ? `${prefix}-name-error` : undefined,
    valueErrorId: valueError ? `${prefix}-value-error` : undefined,
  }
}))

function replaceRow(index: number, row: AggregateValueMapping | AggregateTenureMapping) {
  card.value = { ...card.value, rows: card.value.rows.map((item, position) => position === index ? row : item) }
}

function addRow() {
  const row = newMapping(props.kind)
  const last = card.value.rows.at(-1)
  if ('lower' in row && last && 'upper' in last && last.upper) {
    row.lower = { ...last.upper }
    row.lower_inclusive = !last.upper_inclusive
    row.upper = { ...row.lower, amount: row.lower.amount + 1 }
  }
  card.value = { ...card.value, rows: [...card.value.rows, row] }
}
</script>

<template>
  <section class="aggregate-card" :class="{ 'aggregate-card--tenure': kind === 'hire_date' }" :aria-label="`聚合维度 ${index + 1}`">
    <h3 class="aggregate-card-heading">聚合维度 {{ index + 1 }}</h3>
    <PerformanceFormItem label="名称" :input-id="`${card.id}-name`" :required="required" :invalid="!!nameErrorId" :error-id="nameErrorId" compact>
      <PerformanceTextField
        :input-id="`${card.id}-name`" :model-value="card.names[language] ?? ''" aria-label="名称" placeholder="请输入名称" variant="feishu-input"
        :maxlength="128" :required="required" :disabled="disabled" :invalid="!!nameErrorId" :aria-describedby="nameErrorId"
        @update:model-value="card = { ...card, names: { ...card.names, [language]: $event } }"
      />
    </PerformanceFormItem>
    <div class="aggregate-mappings">
      <div class="aggregate-mapping-row aggregate-mapping-labels">
        <PerformanceRequiredLabel label="聚合维度值名称" :required="required" />
        <PerformanceRequiredLabel :label="dimensionLabels[kind]" required />
      </div>
      <div v-for="({ row, labelErrorId, valueError, valueErrorId }, rowIndex) in mappingRows" :key="rowIndex" class="aggregate-mapping-row">
        <PerformanceFormItem :invalid="!!labelErrorId" :error-id="labelErrorId" compact>
          <PerformanceTextField
            :model-value="row.names[language] ?? ''" aria-label="聚合维度值名称" placeholder="请输入名称" variant="feishu-input"
            :maxlength="128" :required="required" :disabled="disabled" :invalid="!!labelErrorId" :aria-describedby="labelErrorId"
            @update:model-value="replaceRow(rowIndex, { ...row, names: { ...row.names, [language]: $event } })"
          />
        </PerformanceFormItem>
        <PerformanceFormItem :invalid="!!valueErrorId" :error-id="valueErrorId" :error-message="valueError" compact>
          <div class="aggregate-mapping-values" :role="valueErrorId ? 'group' : undefined" :aria-label="valueErrorId ? dimensionLabels[kind] : undefined" :aria-describedby="valueErrorId">
            <AggregateTenureRange v-if="'lower' in row" :row="row" :disabled="disabled" :invalid="!!valueErrorId" @update:row="replaceRow(rowIndex, $event)" />
            <PerformanceJobFamilySelect
              v-else-if="kind === 'job_family'" :model-value="row.values" :options="options.job_family" aria-label="序列" placeholder="请选择" :disabled="disabled"
              :aria-invalid="valueErrorId ? true : undefined"
              @update:model-value="replaceRow(rowIndex, { ...row, values: Array.isArray($event) ? $event : [] })"
            />
            <PerformancePositionLevelSelect
              v-else-if="kind === 'position_level'" :model-value="row.values" :options="options.position_level" aria-label="职级" placeholder="请选择" :disabled="disabled"
              :aria-invalid="valueErrorId ? true : undefined"
              @update:model-value="replaceRow(rowIndex, { ...row, values: Array.isArray($event) ? $event : [] })"
            />
            <PerformanceOrganizationTreeSelect
              v-else :model-value="row.values" :nodes="options.department" :disabled="disabled" placeholder="请选择" aria-label="部门" popup-label="部门组织架构"
              :aria-invalid="valueErrorId ? true : undefined"
              @update:model-value="replaceRow(rowIndex, { ...row, values: $event })"
            />
            <PerformanceIconButton
              v-if="card.rows.length > 1" class="aggregate-mapping-delete" icon="DeleteTrashOutlined" :label="`删除第 ${rowIndex + 1} 个映射`" :disabled="disabled"
              @click="card = { ...card, rows: card.rows.filter((_, position) => position !== rowIndex) }"
            />
          </div>
        </PerformanceFormItem>
      </div>
      <PerformanceTextButton label="添加" :disabled="disabled || card.rows.length >= 100" @click="addRow">
        <template #icon><AddOutlinedIcon /></template>
      </PerformanceTextButton>
    </div>
  </section>
</template>

<style scoped>
.aggregate-card { flex: 1; min-width: 0; padding: var(--spacing-5); border-radius: var(--radius-lg); background: var(--perf-n-50); }
.aggregate-card-heading { display: flex; align-items: center; min-height: var(--performance-control-height); margin: 0 0 var(--spacing-2); font: var(--font-weight-semibold) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.aggregate-card :deep(.performance-form-item__label) { font-weight: var(--font-weight-normal); }
.aggregate-card :deep(.performance-text-field > .feishu-input-wrap:not([aria-disabled])) { background: var(--color-bg-card); }
.aggregate-mappings { margin-top: var(--spacing-4); }
.aggregate-mapping-row { display: grid; grid-template-columns: minmax(0, var(--performance-aggregate-mapping-label-width)) minmax(0, 1fr); gap: var(--spacing-2); align-items: start; margin-bottom: var(--spacing-2); }
.aggregate-mapping-labels { margin-bottom: 0; }
.aggregate-mapping-values { display: flex; min-width: 0; align-items: center; gap: var(--spacing-2); }
.aggregate-mapping-values > :first-child { flex: 1; min-width: 0; }
.aggregate-mapping-delete { flex: none; }
@media (max-width: 42.5em) {
  .aggregate-mapping-row { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); }
  .aggregate-card--tenure .aggregate-mapping-row:not(.aggregate-mapping-labels) { grid-template-columns: minmax(0, 1fr); }
  .aggregate-mapping-values { flex-wrap: wrap; }
}
</style>
