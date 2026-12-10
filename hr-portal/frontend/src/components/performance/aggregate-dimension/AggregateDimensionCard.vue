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
import { defaultTenureId, dimensionLabels, newMapping } from './aggregateDimensions'

const card = defineModel<AggregateDimensionCard>({ required: true })
const props = defineProps<{ index: number; kind: AggregateDimensionKind; language: AggregateDimensionLanguage; options: AggregateDimensionOptions; disabled: boolean; removable: boolean; submitted: boolean }>()
const emit = defineEmits<{ remove: [] }>()
const locked = computed(() => card.value.id === defaultTenureId)
const required = computed(() => props.language === 'zh-CN')

function replaceRow(index: number, row: AggregateValueMapping | AggregateTenureMapping) {
  card.value = { ...card.value, rows: card.value.rows.map((item, position) => position === index ? row : item) }
}

function addRow() {
  const row = newMapping(props.kind)
  const last = card.value.rows.at(-1)
  if ('lower' in row && last && 'upper' in last && last.upper) {
    row.lower = { ...last.upper }
    row.upper = { ...row.lower, amount: row.lower.amount + 1 }
  }
  card.value = { ...card.value, rows: [...card.value.rows, row] }
}
</script>

<template>
  <section class="aggregate-card" :aria-label="`聚合维度 ${index + 1}`">
    <div class="aggregate-card-heading">
      <h3>聚合维度 {{ index + 1 }}</h3>
      <PerformanceIconButton v-if="removable && !locked" icon="DeleteTrashOutlined" :label="`删除聚合维度 ${index + 1}`" :disabled="disabled" @click="emit('remove')" />
    </div>
    <PerformanceFormItem label="名称" :input-id="`${card.id}-name`" :required="required" compact>
      <PerformanceTextField
        :input-id="`${card.id}-name`" :model-value="card.names[language] ?? ''" aria-label="名称" placeholder="请输入名称" variant="feishu-input"
        :maxlength="128" :required="required" :disabled="disabled" :invalid="submitted && required && !card.names[language]?.trim()"
        @update:model-value="card = { ...card, names: { ...card.names, [language]: $event } }"
      />
    </PerformanceFormItem>
    <div class="aggregate-mappings">
      <div class="aggregate-mapping-row aggregate-mapping-labels">
        <PerformanceRequiredLabel label="聚合维度值名称" :required="required" />
        <PerformanceRequiredLabel :label="dimensionLabels[kind]" required />
      </div>
      <div v-for="(row, rowIndex) in card.rows" :key="rowIndex" class="aggregate-mapping-row">
        <PerformanceTextField
          :model-value="row.names[language] ?? ''" aria-label="聚合维度值名称" placeholder="请输入名称" variant="feishu-input"
          :maxlength="128" :required="required" :disabled="disabled" :invalid="submitted && required && !row.names[language]?.trim()"
          @update:model-value="replaceRow(rowIndex, { ...row, names: { ...row.names, [language]: $event } })"
        />
        <div class="aggregate-mapping-values">
          <AggregateTenureRange v-if="'lower' in row" :row="row" :disabled="locked || disabled" @update:row="replaceRow(rowIndex, $event)" />
          <PerformanceJobFamilySelect
            v-else-if="kind === 'job_family'" :model-value="row.values" :options="options.job_family" aria-label="序列" placeholder="请选择" :disabled="disabled"
            @update:model-value="replaceRow(rowIndex, { ...row, values: Array.isArray($event) ? $event : [] })"
          />
          <PerformancePositionLevelSelect
            v-else-if="kind === 'position_level'" :model-value="row.values" :options="options.position_level" aria-label="职级" placeholder="请选择" :disabled="disabled"
            @update:model-value="replaceRow(rowIndex, { ...row, values: Array.isArray($event) ? $event : [] })"
          />
          <PerformanceOrganizationTreeSelect
            v-else :model-value="row.values" :nodes="options.department" :disabled="disabled" placeholder="请选择" aria-label="部门" popup-label="部门组织架构"
            @update:model-value="replaceRow(rowIndex, { ...row, values: $event })"
          />
          <PerformanceIconButton
            v-if="locked || card.rows.length > 1" class="aggregate-mapping-delete" icon="DeleteTrashOutlined" :label="`删除第 ${rowIndex + 1} 个映射`" :disabled="locked || disabled"
            @click="card = { ...card, rows: card.rows.filter((_, position) => position !== rowIndex) }"
          />
        </div>
      </div>
      <PerformanceTextButton label="添加" :disabled="locked || disabled || card.rows.length >= 100" @click="addRow">
        <template #icon><AddOutlinedIcon /></template>
      </PerformanceTextButton>
    </div>
  </section>
</template>

<style scoped>
.aggregate-card { padding: var(--spacing-5); border-radius: var(--radius-lg); background: var(--perf-n-50); }
.aggregate-card-heading { display: flex; justify-content: space-between; align-items: center; min-height: var(--performance-control-height); margin-bottom: var(--spacing-2); }
.aggregate-card-heading h3 { margin: 0; font: var(--font-weight-semibold) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.aggregate-card :deep(.performance-form-item__label) { font-weight: var(--font-weight-normal); }
.aggregate-mappings { margin-top: var(--spacing-4); }
.aggregate-mapping-row { display: grid; grid-template-columns: minmax(0, var(--performance-aggregate-mapping-label-width)) minmax(0, 1fr); gap: var(--spacing-2); align-items: start; margin-bottom: var(--spacing-2); }
.aggregate-mapping-labels { margin-bottom: 0; }
.aggregate-mapping-values { display: flex; min-width: 0; align-items: center; gap: var(--spacing-2); }
.aggregate-mapping-values > :first-child { flex: 1; min-width: 0; }
.aggregate-mapping-delete { flex: none; }
@media (max-width: 42.5em) {
  .aggregate-mapping-row { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); }
  .aggregate-mapping-values { flex-wrap: wrap; }
}
</style>
