<template>
  <div class="multi-executor-field">
    <div class="multi-executor-label">环节执行人<span class="required-mark">*</span></div>
    <div class="multi-executor-help">若有多名执行人，他们共同填写一份复议结果，截止时间前允许相互修改，并以最后提交内容为准</div>
    <div class="executor-role-list">
      <div v-for="role in roleOrder" :key="role" class="executor-role">
        <UiCheckbox :model-value="hasRole(role)" :disabled="disabled" compact @update:model-value="toggleRole(role, $event)">{{ roleLabels[role] }}</UiCheckbox>
        <div v-if="role === 'REAL_LINE_MANAGER' && hasRole(role)" class="nested-options">
          <UiCheckbox v-for="level in managerLevels" :key="level.value" :model-value="hasLevel(role, level.value)" :disabled="disabled" compact @update:model-value="toggleLevel(role, level.value, $event)">{{ level.label }}</UiCheckbox>
        </div>
        <div v-if="role === 'DEPARTMENT_HEAD' && hasRole(role)" class="nested-select">
          <PerformanceSearchSelect :model-value="departmentLevel" :options="[...departmentLevels]" :disabled="disabled" selection-style="plain" aria-label="部门负责人层级" @update:model-value="setDepartmentLevel(String($event || ''))" />
        </div>
        <div v-if="role === 'SPECIFIED_PERSON' && hasRole(role)" class="nested-select">
          <PerformancePersonSelect :model-value="people.map(person => person.employee_no)" :options="personOptions" :disabled="disabled" multiple aria-label="指定人员" placeholder="请选择人员" open-on-search :remote-search="false" @open="emit('open-people')" @update:model-value="setPeople($event)" />
        </div>
      </div>
    </div>
    <div v-if="error" class="executor-error">{{ error }}</div>
  </div>
</template>

<script setup lang="ts">
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import { computed } from 'vue'
import type { PerformanceExecutorConfig, PerformanceExecutorPerson, PerformanceExecutorRole, PerformanceExecutorRoleType } from '@/api/performance'

const props = withDefaults(defineProps<{ modelValue: PerformanceExecutorConfig; disabled?: boolean; peopleOptions?: PerformanceExecutorPerson[]; error?: string }>(), { disabled: false, peopleOptions: () => [], error: '' })
const emit = defineEmits<{ (event: 'update:modelValue', value: PerformanceExecutorConfig): void; (event: 'open-people'): void }>()
const roleOrder: PerformanceExecutorRoleType[] = ['REAL_LINE_MANAGER', 'HRBP', 'DEPARTMENT_HEAD', 'SPECIFIED_PERSON']
const roleLabels: Record<PerformanceExecutorRoleType, string> = { REAL_LINE_MANAGER: '实线上级', HRBP: 'HRBP', DEPARTMENT_HEAD: '部门负责人', SPECIFIED_PERSON: '指定人员' }
const managerLevels = [{ value: 'DIRECT_MANAGER', label: '直属上级' }, { value: 'LEVEL_1_MANAGER', label: '隔 1 级上级' }] as const
const departmentLevels = [{ value: 'CURRENT_DEPARTMENT', label: '所属部门负责人' }, { value: 'PARENT_DEPARTMENT', label: '隔级部门负责人' }, { value: 'LEVEL_1_DEPARTMENT', label: '所属一级部门负责人' }] as const
const roles = computed(() => props.modelValue.roles)
const personOptions = computed(() => Array.from(new Map([...props.peopleOptions, ...people.value].map(person => [person.employee_no, { value: person.employee_no, label: person.display_name }])).values()))
const people = computed(() => (roles.value.find((role): role is Extract<PerformanceExecutorRole, { type: 'SPECIFIED_PERSON' }> => role.type === 'SPECIFIED_PERSON')?.people || []))
const departmentLevel = computed(() => (roles.value.find((role): role is Extract<PerformanceExecutorRole, { type: 'DEPARTMENT_HEAD' }> => role.type === 'DEPARTMENT_HEAD')?.levels[0] || 'CURRENT_DEPARTMENT'))
function hasRole(type: PerformanceExecutorRoleType) { return roles.value.some((role) => role.type === type) }
function hasLevel(type: 'REAL_LINE_MANAGER' | 'DEPARTMENT_HEAD', value: string) { const role = roles.value.find((item) => item.type === type); return !!role && 'levels' in role && role.levels.includes(value as never) }
function update(nextRoles: PerformanceExecutorRole[]) { emit('update:modelValue', { mode: 'MULTI_ROLE', roles: nextRoles }) }
function toggleRole(type: PerformanceExecutorRoleType, checked: boolean) {
  const next = roles.value.filter((role) => role.type !== type)
  if (checked) {
    next.push(type === 'HRBP' ? { type } : type === 'REAL_LINE_MANAGER' ? { type, levels: ['DIRECT_MANAGER'] } : type === 'DEPARTMENT_HEAD' ? { type, levels: ['CURRENT_DEPARTMENT'] } : { type, people: [] })
  }
  update(next)
}
function toggleLevel(type: 'REAL_LINE_MANAGER', value: 'DIRECT_MANAGER' | 'LEVEL_1_MANAGER', checked: boolean) {
  const role = roles.value.find((item): item is Extract<PerformanceExecutorRole, { type: 'REAL_LINE_MANAGER' }> => item.type === type)
  if (!role) return
  const levels = checked ? [...new Set([...role.levels, value])] : role.levels.filter((item) => item !== value)
  update(roles.value.map((item) => item.type === type ? { type, levels } : item))
}
function setDepartmentLevel(value: string) { update(roles.value.map((item) => item.type === 'DEPARTMENT_HEAD' ? { type: item.type, levels: [value as 'CURRENT_DEPARTMENT' | 'PARENT_DEPARTMENT' | 'LEVEL_1_DEPARTMENT'] } : item)) }
function setPeople(value: string | string[] | null) {
  const employeeNos = Array.isArray(value) ? value : value ? [value] : []
  const selected = employeeNos.map(employeeNo => [...props.peopleOptions, ...people.value].find(item => item.employee_no === employeeNo)).filter((item): item is PerformanceExecutorPerson => Boolean(item))
  update(roles.value.map(item => item.type === 'SPECIFIED_PERSON' ? { type: item.type, people: selected } : item))
}
</script>

<style scoped>
.multi-executor-field { width: 100%; color: var(--color-text-primary); font: var(--font-weight-normal) var(--font-size-md)/var(--input-line-height) var(--font-sans); }
.multi-executor-label { font-weight: var(--font-weight-medium); }
.required-mark { margin-left: var(--performance-required-mark-gap); color: var(--color-danger); }
.multi-executor-help { width: min(100%, var(--performance-multi-executor-width)); margin: calc(-1 * var(--spacing-2)) 0 var(--spacing-2); color: var(--color-text-tertiary); }
.executor-role-list, .executor-role, .nested-options { display: flex; flex-direction: column; gap: var(--spacing-2); }
.executor-role-list { width: min(100%, var(--performance-multi-executor-width)); }
.nested-options, .nested-select { margin-left: var(--spacing-6); }
.executor-error { margin-top: var(--spacing-2); color: var(--color-danger); font-size: var(--font-size-sm); }
</style>
