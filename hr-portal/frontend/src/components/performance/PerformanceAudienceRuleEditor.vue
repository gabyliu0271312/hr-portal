<template>
  <div class="performance-audience-rule-editor" :class="{ 'is-disabled': disabled, 'is-scope': scopeMode, 'has-group-delete-gutter': scopeMode || groupDeleteOutside, 'is-embedded': embedded, 'is-authorization': authorizationLayout }">
    <div v-if="scopeMode && showScopeHeading" class="performance-audience-rule-editor__scope-heading">
      <span>人员范围</span>
      <span>满足以下任一条件</span>
    </div>
    <div v-if="loading" class="performance-audience-rule-editor__state" role="status">正在加载范围选项...</div>
    <div v-else>
      <div class="performance-audience-rule-editor__groups">
        <div class="performance-audience-rule-editor__main">
          <div class="performance-audience-rule-editor__rows">
            <template v-for="(group, groupIndex) in modelValue" :key="groupIndex">
              <div class="performance-audience-rule-editor__group">
                <PerformanceIconButton
                  v-if="authorizationLayout || modelValue.length > minGroups"
                  class="performance-audience-rule-editor__group-delete"
                  icon="DeleteTrashOutlined"
                  :label="`删除范围 ${groupIndex + 1}`"
                  :disabled="disabled || modelValue.length <= minGroups"
                  @click="removeGroup(groupIndex)"
                />
                <div class="performance-audience-rule-editor__group-heading">
                  <span>{{ groupTitleText(groupIndex) }}</span>
                  <div class="performance-audience-rule-editor__group-heading-actions">
                    <slot name="group-heading-extra" :group="group" :index="groupIndex" />
                  </div>
                </div>
                <PerformanceConditionLogicGroup :count="group.conditions.length" operator="且">
                  <template #default="{ index: conditionIndex }">
                    <div class="performance-audience-rule-editor__condition" :class="{ 'has-delete': scopeMode || group.conditions.length > 1, 'is-invalid': invalidConditionKeys.has(`${groupIndex}-${conditionIndex}`) }">
                      <PerformanceSearchSelect :model-value="group.conditions[conditionIndex].field || null" :options="fieldOptions" selection-style="plain" :disabled-surface="disabled ? 'muted' : 'white'" aria-label="范围字段" placeholder="请选择范围" :disabled="disabled" @update:model-value="updateField(groupIndex, conditionIndex, String($event || ''))" />
                      <PerformanceSearchSelect :model-value="group.conditions[conditionIndex].operator" :options="isDateConditionField(group.conditions[conditionIndex].field) ? HIRE_DATE_OPERATOR_OPTIONS : operatorOptions" selection-style="plain" :disabled-surface="disabled ? 'muted' : 'white'" aria-label="范围操作" :disabled="disabled || operatorDisabled || !group.conditions[conditionIndex].field" @update:model-value="updateOperator(groupIndex, conditionIndex, String($event || 'include'))" />
                      <div class="performance-audience-rule-editor__value">
                        <PerformanceOrganizationSelect v-if="group.conditions[conditionIndex].field === 'department'" :model-value="group.conditions[conditionIndex].values" :nodes="organizationTree" :placeholder="authorizationLayout ? '' : undefined" aria-label="部门范围" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, $event)" />
                        <component :is="customField(group.conditions[conditionIndex].field)?.component" v-else-if="customField(group.conditions[conditionIndex].field)" :model-value="group.conditions[conditionIndex].values" :options="customField(group.conditions[conditionIndex].field)?.options" :multiple="true" :aria-label="`${fieldLabel(group.conditions[conditionIndex].field)}范围`" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformancePersonSelect v-else-if="leaderOptions && ['directLeader', 'superior'].includes(group.conditions[conditionIndex].field)" :model-value="group.conditions[conditionIndex].values" :options="leaderOptions" open-on-search :remote-search="false" multiple :aria-label="`${fieldLabel(group.conditions[conditionIndex].field)}范围`" placeholder="搜索成员" :disabled="disabled" option-style="checkmark" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformancePersonSelect v-else-if="['employee', 'directLeader', 'superior'].includes(group.conditions[conditionIndex].field)" :model-value="group.conditions[conditionIndex].values" :options="remotePersonOptions ?? personOptions" open-on-search :remote-search="hasRemotePeople" :options-source="remotePersonOptions == null ? 'local' : 'remote'" multiple :aria-label="`${fieldLabel(group.conditions[conditionIndex].field)}范围`" placeholder="搜索成员" :disabled="disabled" option-style="checkmark" @open="openOptions" @search="searchPeople" @close="hasRemotePeople && emit('search-people', '')" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformanceSearchSelect v-else-if="group.conditions[conditionIndex].field === 'employee_type'" :model-value="group.conditions[conditionIndex].values" :options="conditionValueOptions('employee_type', { employeeTypes: employeeTypeOptions })" multiple aria-label="人员类型范围" placeholder="请选择人员类型" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformanceDepartureDateSelect v-else-if="group.conditions[conditionIndex].field === 'departure_date'" :model-value="group.conditions[conditionIndex].values.length === 1 ? group.conditions[conditionIndex].values[0] : ''" :date-range="snapshotOptions?.departure_date_range ?? { min: null, max: null }" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, $event ? [$event] : [])" />
                        <PerformanceDateTimeField v-else-if="group.conditions[conditionIndex].field === 'hire_date'" :model-value="group.conditions[conditionIndex].values.length === 1 ? group.conditions[conditionIndex].values[0] : ''" date-only :initial-date="initialDate(group.conditions[conditionIndex].field)" aria-label="入职日期" placeholder="请选择日期" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, $event ? [$event] : [])" />
                        <component :is="snapshotFieldComponents[group.conditions[conditionIndex].field]" v-else-if="snapshotFieldComponents[group.conditions[conditionIndex].field]" :model-value="group.conditions[conditionIndex].values" :options="valueOptions(group.conditions[conditionIndex].field)" :aria-label="`${fieldLabel(group.conditions[conditionIndex].field)}范围`" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformanceSearchSelect v-else-if="group.conditions[conditionIndex].field" :model-value="group.conditions[conditionIndex].values" :options="valueOptions(group.conditions[conditionIndex].field)" multiple :aria-label="`${fieldLabel(group.conditions[conditionIndex].field)}范围`" :placeholder="`请选择${fieldLabel(group.conditions[conditionIndex].field)}`" :disabled="disabled" @open="openOptions" @update:model-value="updateValues(groupIndex, conditionIndex, normalizeValues($event))" />
                        <PerformanceSearchSelect v-else :model-value="[]" :options="[]" multiple aria-label="范围条件值" placeholder="请选择" disabled :disabled-surface="disabled ? 'muted' : 'white'" />
                        <span v-if="invalidConditionKeys.has(`${groupIndex}-${conditionIndex}`)" class="performance-audience-rule-editor__required" role="alert">必填</span>
                      </div>
                      <PerformanceIconButton v-if="scopeMode || group.conditions.length > 1" icon="DeleteTrashOutlined" :label="`删除范围 ${groupIndex + 1} 条件 ${conditionIndex + 1}`" :disabled="disabled || group.conditions.length <= 1" @click="removeCondition(groupIndex, conditionIndex)" />
                    </div>
                  </template>
                </PerformanceConditionLogicGroup>
                <PerformanceTextButton v-if="allowMultipleConditions" class="performance-audience-rule-editor__add-condition" label="＋ 添加条件" :disabled="disabled" @click="addCondition(groupIndex)" />
              </div>
              <div v-if="groupIndex < modelValue.length - 1" class="performance-audience-rule-editor__or">或</div>
            </template>
          </div>
        </div>
      </div>
      <div class="performance-audience-rule-editor__scope-tools">
        <PerformanceTextButton
          class="performance-audience-rule-editor__scope-add"
          :label="addGroupLabel"
          :aria-label="addGroupLabel"
          :disabled="disabled"
          @click="addGroup"
        >
          <template #icon>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a1 1 0 0 1 1 1v8h8a1 1 0 1 1 0 2h-8v8a1 1 0 1 1-2 0v-8H3a1 1 0 1 1 0-2h8V3a1 1 0 0 1 1-1Z" fill="currentColor" /></svg>
          </template>
        </PerformanceTextButton>
      </div>
      <p v-if="error" class="performance-audience-rule-editor__error" role="alert">{{ error }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'
import type { PerformanceAudienceCondition, PerformanceAudienceField, PerformanceAudienceGroup, PerformanceAudienceOperator, PerformanceEvaluatorOptions, PerformanceHrbpOrganizationNode } from '@/api/performance'
import PerformanceConditionLogicGroup from './PerformanceConditionLogicGroup.vue'
import PerformanceDateTimeField from './PerformanceDateTimeField.vue'
import PerformanceDepartureDateSelect from './PerformanceDepartureDateSelect.vue'
import PerformanceEmploymentStatusSelect from './PerformanceEmploymentStatusSelect.vue'
import PerformanceJobFamilySelect from './PerformanceJobFamilySelect.vue'
import PerformanceJobCategorySelect from './PerformanceJobCategorySelect.vue'
import PerformancePositionLevelSelect from './PerformancePositionLevelSelect.vue'
import PerformanceStandardPositionSelect from './PerformanceStandardPositionSelect.vue'
import { HIRE_DATE_OPERATOR_OPTIONS, PERFORMANCE_CONDITION_FIELDS, conditionValueOptions, isDateConditionField, type PerformanceConditionField } from './performanceConditionFields'
import PerformanceIconButton from './PerformanceIconButton.vue'
import PerformanceOrganizationSelect from './PerformanceOrganizationSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceSearchSelect, { type PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import PerformanceTextButton from './PerformanceTextButton.vue'

export type { PerformanceAudienceCondition, PerformanceAudienceField, PerformanceAudienceGroup, PerformanceAudienceOperator } from '@/api/performance'

export type PerformanceAudienceCustomField = {
  value: string
  label: string
  component: Component
  options?: PerformanceSearchSelectOption[]
}

const props = withDefaults(defineProps<{
  modelValue: PerformanceAudienceGroup[]
  allowedFields: PerformanceAudienceField[]
  customFields?: PerformanceAudienceCustomField[]
  organizationTree?: PerformanceHrbpOrganizationNode[]
  personOptions?: PerformanceSearchSelectOption[]
  remotePersonOptions?: PerformanceSearchSelectOption[] | null
  leaderOptions?: PerformanceSearchSelectOption[]
  employeeTypeOptions?: PerformanceSearchSelectOption[]
  positionLevelOptions?: PerformanceSearchSelectOption[]
  hireDateRange?: { min: string | null; max: string | null }
  snapshotOptions?: PerformanceEvaluatorOptions
  /** 范围模式（REA 形态）：组卡灰底紧凑、组间「或」分隔、底部「添加人员范围」按钮 */
  scopeMode?: boolean
  authorizationLayout?: boolean
  addGroupLabel?: string
  groupDeleteOutside?: boolean
  embedded?: boolean
  showScopeHeading?: boolean
  operatorDisabled?: boolean
  defaultField?: string
  /** 组标题模板，{index} 替换为组序号（1 起）。默认「范围 {index}」。 */
  groupTitlePattern?: string
  /** 组内是否允许添加多条条件（显示「且」rail 与组内「＋添加条件」）。默认 true。 */
  allowMultipleConditions?: boolean
  minGroups?: number
  disabled?: boolean
  /** 提交时行内必填校验：不完整条件行（未选字段或值空）红框 + 值列下「必填」提示 */
  highlightInvalid?: boolean
  loading?: boolean
  error?: string
}>(), {
  organizationTree: () => [],
  personOptions: () => [],
  employeeTypeOptions: () => [],
  scopeMode: false,
  authorizationLayout: false,
  addGroupLabel: '添加人员范围',
  groupDeleteOutside: false,
  embedded: false,
  showScopeHeading: true,
  operatorDisabled: false,
  defaultField: '',
  groupTitlePattern: '范围 {index}',
  allowMultipleConditions: true,
  minGroups: 1,
  disabled: false,
  loading: false,
  error: '',
  highlightInvalid: false,
})
const emit = defineEmits<{ 'update:modelValue': [value: PerformanceAudienceGroup[]]; 'open-options': []; 'search-people': [value: string] }>()
const hasRemotePeople = computed(() => props.remotePersonOptions !== undefined)
const operatorOptions: PerformanceSearchSelectOption[] = [
  { value: 'include', label: '包含' },
  { value: 'exclude', label: '不包含' },
]
const snapshotFieldComponents: Partial<Record<PerformanceAudienceField, Component>> = {
  employment_status: PerformanceEmploymentStatusSelect,
  job_family: PerformanceJobFamilySelect,
  job_category: PerformanceJobCategorySelect,
  position_level: PerformancePositionLevelSelect,
  standard_position: PerformanceStandardPositionSelect,
}
const fieldOptions = computed(() => [
  ...props.allowedFields.map(value => ({ value, label: value ? PERFORMANCE_CONDITION_FIELDS[value].label : '请选择范围' })),
  ...(props.customFields || []).map(({ value, label }) => ({ value, label })),
])

function customField(field: string) { return props.customFields?.find(option => option.value === field) }
/** 不完整条件行集合（提交时行内必填校验用）：未选字段或值空 */
const invalidConditionKeys = computed(() => {
  if (!props.highlightInvalid) return new Set<string>()
  const keys = new Set<string>()
  props.modelValue.forEach((group, groupIndex) => {
    group.conditions.forEach((condition, conditionIndex) => {
      if (!condition.field || condition.values.length === 0) keys.add(`${groupIndex}-${conditionIndex}`)
    })
  })
  return keys
})
function groupTitleText(index: number) {
  return (props.groupTitlePattern || '范围 {index}').replace('{index}', String(index + 1))
}
function fieldLabel(field: string) {
  return customField(field)?.label || (field && field in PERFORMANCE_CONDITION_FIELDS ? PERFORMANCE_CONDITION_FIELDS[field as PerformanceConditionField].label : '')
}
function valueOptions(field: PerformanceAudienceField) {
  return field ? conditionValueOptions(field as PerformanceConditionField, { ...props.snapshotOptions, people: props.personOptions, employeeTypes: props.employeeTypeOptions }) : []
}
function initialDate(field: PerformanceAudienceField) {
  const range = field === 'departure_date' ? props.snapshotOptions?.departure_date_range : props.hireDateRange
  return range?.min || range?.max || undefined
}
function normalizeValues(value: string | string[] | null) {
  return Array.isArray(value) ? value : value ? [value] : []
}
function cloneGroups() {
  return props.modelValue.map(group => ({ conditions: group.conditions.map(condition => ({ ...condition, values: [...condition.values] })) }))
}
function openOptions() {
  if (!props.disabled) emit('open-options')
}
function searchPeople(value: string) {
  if (!props.disabled) emit('search-people', value)
}
function updateCondition(groupIndex: number, conditionIndex: number, patch: Partial<PerformanceAudienceCondition>) {
  if (props.disabled) return
  const groups = cloneGroups()
  groups[groupIndex].conditions[conditionIndex] = { ...groups[groupIndex].conditions[conditionIndex], ...patch }
  emit('update:modelValue', groups)
}
function updateField(groupIndex: number, conditionIndex: number, value: string) {
  const field = props.allowedFields.includes(value as PerformanceAudienceField) || customField(value) ? value as PerformanceAudienceField : ''
  updateCondition(groupIndex, conditionIndex, { field, operator: isDateConditionField(field) ? 'before' : 'include', values: [] })
}
function updateOperator(groupIndex: number, conditionIndex: number, value: string) {
  const field = props.modelValue[groupIndex].conditions[conditionIndex].field
  const options = isDateConditionField(field) ? HIRE_DATE_OPERATOR_OPTIONS : operatorOptions
  if (options.some(option => option.value === value)) updateCondition(groupIndex, conditionIndex, { operator: value as PerformanceAudienceOperator })
}
function updateValues(groupIndex: number, conditionIndex: number, values: string[]) {
  if (!props.modelValue[groupIndex]?.conditions[conditionIndex]?.field) return
  updateCondition(groupIndex, conditionIndex, { values })
}
function addGroup() {
  if (props.disabled) return
  const field = props.allowedFields.includes(props.defaultField as PerformanceAudienceField) || customField(props.defaultField) ? props.defaultField as PerformanceAudienceField : ''
  emit('update:modelValue', [...cloneGroups(), { conditions: [{ field, operator: 'include', values: [] }] }])
}
function removeGroup(index: number) {
  if (props.disabled || props.modelValue.length <= props.minGroups) return
  const groups = cloneGroups()
  groups.splice(index, 1)
  emit('update:modelValue', groups)
}
function addCondition(groupIndex: number) {
  if (props.disabled) return
  const groups = cloneGroups()
  const field = props.allowedFields.includes(props.defaultField as PerformanceAudienceField) ? props.defaultField as PerformanceAudienceField : ''
  groups[groupIndex].conditions.push({ field, operator: isDateConditionField(field) ? 'before' : 'include', values: [] })
  emit('update:modelValue', groups)
}
function removeCondition(groupIndex: number, conditionIndex: number) {
  if (props.disabled || props.modelValue[groupIndex].conditions.length <= 1) return
  const groups = cloneGroups()
  groups[groupIndex].conditions.splice(conditionIndex, 1)
  emit('update:modelValue', groups)
}
</script>

<style scoped>
.performance-audience-rule-editor { min-width: 0; }
.performance-audience-rule-editor__scope-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-2); margin-bottom: var(--spacing-2); color: var(--color-text-primary); font: 400 var(--font-size-md)/22px var(--font-sans); }
.performance-audience-rule-editor__scope-heading span:last-child { color: var(--performance-count-badge-text); }
.performance-audience-rule-editor__groups { min-width: 0; }
.performance-audience-rule-editor__main { min-width: 0; }
.performance-audience-rule-editor__rows { min-width: 0; }
.performance-audience-rule-editor__scope-tools { min-width: 0; }

/* ===== 范围模式（REA 形态）：组卡灰底紧凑、组间「或」分隔、底部「添加人员范围」 ===== */
/* REA 结构：外层容器（无底）包内层灰底(766)，右侧留 26px 按钮区；删除按钮在灰底外右上方与灰底顶对齐 */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__group { margin: 0; padding: 20px; border-radius: 0; }
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__group-heading { color: var(--color-text-primary); }
/* 组级删除按钮：REA delete-btn 灰底外右上方——right:0 使按钮右缘与外层容器右缘对齐，
   按钮左缘 = 灰底右缘(766) + 2px = REA x1212 位置，top:0 与灰底顶对齐 */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__group-delete { position: absolute; top: 0; right: 0; }
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__group-delete :deep(.performance-icon-button) { --performance-icon-button-size: 24px; color: var(--color-text-secondary); }
/* REA「或」分隔：792 宽整行容器、左对齐（text-align:start），透明底 */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__or { display: block; height: var(--performance-scope-or-height); margin: 0; padding: 0; border: 0; color: var(--color-text-primary); line-height: var(--performance-scope-or-height); text-align: start; }
/* REA 条件行三列：128 字段 / 88 操作符 / 值列自适应收缩（内容右缘受 group padding-right 38 约束在灰底内，删除按钮不超出灰底） */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__condition { grid-template-columns: 128px 88px minmax(0, 1fr); }
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__condition.has-delete { grid-template-columns: 128px 88px minmax(0, 1fr) 24px; }
/* REA 条件行删除按钮：正常色（与被评估人一致，非浅灰 disabled 感） */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__condition > :deep(.performance-icon-button) { --performance-icon-button-size: 24px; }
/* REA 组内「添加条件」距上方条件行 8px（TextButton 自带 -2px，补足到 8px） */
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__add-condition { margin-top: 10px; }
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__scope-add { margin-top: var(--spacing-2); }
.performance-audience-rule-editor.is-scope :deep(.performance-select-shell__selector:not(.is-plain) .performance-select-shell__tag) { background: var(--performance-select-tag-background); color: var(--performance-select-tag-text); }
.performance-audience-rule-editor.is-scope :deep(.performance-select-shell__tag-close) { color: var(--performance-select-icon-color); }
.performance-audience-rule-editor.is-scope.is-embedded .performance-audience-rule-editor__scope-add { margin-top: 0; }
/* ===== 默认形态（被评估人）：计数由外部 slot 注入 ===== */
.performance-audience-rule-editor__group { position: relative; margin-top: var(--spacing-3); padding: var(--spacing-4); border-radius: var(--radius-lg); background: var(--performance-evaluation-rule-surface); }
.performance-audience-rule-editor__group:first-child { margin-top: 0; }
.performance-audience-rule-editor__group-delete { position: absolute; top: var(--spacing-2); right: var(--spacing-2); }
.performance-audience-rule-editor__group-delete :deep(.performance-icon-button) { --performance-icon-button-size: 24px; }
.performance-audience-rule-editor__group-heading { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--spacing-3); padding-right: var(--spacing-7); color: var(--color-text-secondary); font: 400 var(--font-size-md)/22px var(--font-sans); }
.performance-audience-rule-editor__group-heading-actions { display: flex; align-items: center; gap: var(--spacing-2); }
.performance-audience-rule-editor.has-group-delete-gutter .performance-audience-rule-editor__group { padding-right: calc(var(--spacing-4) + var(--performance-scope-delete-size) + 2px); background: transparent; }
.performance-audience-rule-editor.has-group-delete-gutter .performance-audience-rule-editor__group::before { content: ''; position: absolute; inset: 0 calc(var(--performance-scope-delete-size) + 2px) 0 0; z-index: 0; border-radius: var(--radius-lg); background: var(--performance-evaluation-rule-surface); pointer-events: none; }
.performance-audience-rule-editor.has-group-delete-gutter .performance-audience-rule-editor__group > :not(.performance-audience-rule-editor__group-delete) { position: relative; z-index: 1; }
.performance-audience-rule-editor.has-group-delete-gutter .performance-audience-rule-editor__group-delete { top: 0; right: 0; z-index: 1; width: var(--performance-scope-delete-size); height: var(--performance-scope-delete-size); }
.performance-audience-rule-editor.is-scope .performance-audience-rule-editor__group { padding-right: calc(var(--performance-scope-delete-size) + 14px); }

.performance-audience-rule-editor__condition { display: grid; grid-template-columns: 112px 96px minmax(0, 1fr) 24px; gap: var(--spacing-2); align-items: start; margin-top: var(--spacing-2); }
.performance-audience-rule-editor__condition:first-child { margin-top: 0; }
.performance-audience-rule-editor__condition > :deep(.performance-select-shell) { min-width: 0; }
.performance-audience-rule-editor__condition > :deep(.performance-organization-tree-select__trigger), .performance-audience-rule-editor__condition > :deep(.performance-search-select__trigger) { min-width: 0; }
/* 行内必填校验：值列容器（grid 项，内嵌选择器 + 必填提示） */
.performance-audience-rule-editor__value { display: flex; flex-direction: column; gap: var(--performance-field-error-gap); min-width: 0; }
.performance-audience-rule-editor__condition.is-invalid > :deep(.performance-search-select__trigger),
.performance-audience-rule-editor__condition.is-invalid > :deep(.performance-organization-tree-select__trigger),
.performance-audience-rule-editor__condition.is-invalid .performance-audience-rule-editor__value :deep(.performance-search-select__trigger),
.performance-audience-rule-editor__condition.is-invalid .performance-audience-rule-editor__value :deep(.performance-organization-tree-select__trigger) { border-color: var(--performance-field-border-invalid); }
.performance-audience-rule-editor__required { color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.performance-audience-rule-editor__or { margin: var(--spacing-2) 0; padding: 0; border: 0; color: var(--color-text-secondary); line-height: 22px; }
.performance-audience-rule-editor__state { padding: var(--spacing-4); color: var(--color-text-secondary); text-align: center; }
.performance-audience-rule-editor__error { margin: var(--spacing-2) 0 0; color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__group-heading { margin-bottom: var(--performance-scope-group-title-gap); padding-right: 0; }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__group { padding-top: var(--spacing-5); padding-bottom: var(--spacing-5); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__group-heading-actions { color: var(--color-text-secondary); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__condition.has-delete { grid-template-columns: var(--performance-scope-field-width) var(--performance-scope-operator-width) minmax(0, 1fr) var(--performance-scope-delete-size); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__scope-tools { display: flex; }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__scope-add { margin-top: var(--spacing-2); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__scope-add,
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__add-condition { height: var(--performance-auth-rule-add-height); line-height: var(--performance-input-line-height); }
.performance-audience-rule-editor.is-authorization .performance-audience-rule-editor__add-condition { margin-top: var(--spacing-2); }
@media (max-width: 720px) { .performance-audience-rule-editor__condition { grid-template-columns: 1fr 1fr 24px; }.performance-audience-rule-editor__condition > :deep(.performance-search-select) { min-width: 0; }.performance-audience-rule-editor__condition > :deep(.performance-select-shell) { grid-column: 1 / -1; }.performance-audience-rule-editor__condition > :deep(.performance-icon-button) { grid-column: 3; grid-row: 1; } }
</style>