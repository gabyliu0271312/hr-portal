<script setup lang="ts">
import { computed, reactive, watch, ref } from 'vue'
import type { PerformanceAudienceGroup, PerformanceCycleProjectShell, PerformanceHrbpOrganizationNode, PerformanceProjectPayload } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformancePermissionButton from './PerformancePermissionButton.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceSelectTag from './PerformanceSelectTag.vue'
import { ambiguousAdministratorNames, unresolvedProjectAdministrators } from './performanceProjectFilter'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import PerformanceTextField from './PerformanceTextField.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import UiSwitch from '../ui/UiSwitch.vue'
import PerformanceAudienceRuleEditor from './PerformanceAudienceRuleEditor.vue'

const props = withDefaults(defineProps<{
  modelValue: boolean
  mode: 'create' | 'edit' | 'copy'
  saveError?: string
  project?: PerformanceCycleProjectShell | null
  canSubmit: boolean
  saving?: boolean
  evaluatorOptions?: { organization_tree: PerformanceHrbpOrganizationNode[]; people: Array<{ value: string; label: string }>; employee_types: Array<{ value: string; label: string }> }
}>(), {
  project: null,
  saving: false,
  evaluatorOptions: () => ({ organization_tree: [], people: [], employee_types: [] }),
})

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  submit: [payload: PerformanceProjectPayload]
  'open-options': []
}>()

const form = reactive({ name: '', description: '', administratorNos: [] as string[], unresolved: [] as string[], dataManagers: ['HRBP'] as Array<'PROJECT_ADMIN' | 'HRBP'>, scopeLimited: false, scopeRules: [{ conditions: [{ field: '', operator: 'include', values: [] }] }] as PerformanceAudienceGroup[] })
const submitted = ref(false)
const error = computed(() => submitted.value && !form.name.trim() ? '请输入项目名称' : '')
const dataManagersError = computed(() => !form.dataManagers.length ? '请选择谁可管理人员绩效数据' : '')
const accessLocked = computed(() => props.mode === 'edit' && props.project?.can_manage_access === false)
const scopeLocked = computed(() => accessLocked.value || props.mode === 'edit' && ['STARTED', 'ARCHIVED'].includes(props.project?.status || ''))
function updateScopeLimited(value: boolean) { if (!props.saving && !scopeLocked.value) form.scopeLimited = value }
function updateScopeRules(value: PerformanceAudienceGroup[]) { if (!props.saving && !scopeLocked.value) form.scopeRules = value }
const scopeError = computed(() => submitted.value && !scopeLocked.value && form.scopeLimited && (!form.scopeRules.length || form.scopeRules.some(group => !group.conditions.length || group.conditions.some(condition => !condition.field || !condition.values.length))) ? '请完善限定考核范围条件' : '')
const dataManagerOptions = [{ value: 'PROJECT_ADMIN' as const, label: '项目管理员' }, { value: 'HRBP' as const, label: 'HRBP' }]
function administratorOption(no: string, label: string): PerformanceSearchSelectOption {
  const suffix = `（${no}）`
  const name = (label.endsWith(suffix) ? label.slice(0, -suffix.length) : label) || '人员信息不可用'
  return { value: no, label: name, subLabel: no, searchText: `${name} ${no}` }
}
const administratorChoices = computed(() => {
  const saved = (props.project?.administrator_employee_nos ?? []).map((no, index) => administratorOption(no, props.project?.administrators[index] || ''))
  const candidates = props.evaluatorOptions.people.filter(person => person.value).map(({ value, label }) => administratorOption(value, label))
  const ambiguous = ambiguousAdministratorNames([...saved, ...candidates])
  const withLabel = (person: PerformanceSearchSelectOption) => ({ ...person, selectedLabel: ambiguous.has(person.label) ? `${person.label}（${person.value}）` : person.label })
  return { saved: saved.map(withLabel), options: candidates.map(withLabel) }
})
const originalUnresolved = computed(() => unresolvedProjectAdministrators(props.project))

function syncForm(project = props.project) {
  form.name = project ? `${project.name}${props.mode === 'copy' ? ' 副本' : ''}` : ''
  form.description = project?.description || ''
  form.administratorNos = [...(project?.administrator_employee_nos ?? [])]
  form.unresolved = [...originalUnresolved.value]
  form.dataManagers = project?.data_managers ? [...project.data_managers] : ['HRBP']
  form.scopeLimited = project?.scope_limited ?? false
  form.scopeRules = project?.scope_rules?.groups?.length ? JSON.parse(JSON.stringify(project.scope_rules.groups)) : [{ conditions: [{ field: '', operator: 'include', values: [] }] }]
}
function toggleDataManager(value: 'PROJECT_ADMIN' | 'HRBP', checked: boolean) {
  form.dataManagers = checked ? [...new Set([...form.dataManagers, value])] : form.dataManagers.filter(item => item !== value)
}
function close() {
  if (!props.saving) emit('update:modelValue', false)
}
function submit() {
  submitted.value = true
  if (error.value || dataManagersError.value || scopeError.value || !props.canSubmit || props.saving) return
  emit('submit', {
    name: form.name.trim(),
    description: form.description.trim() || null,
    ...(props.mode !== 'edit' || JSON.stringify(form.administratorNos) !== JSON.stringify(props.project?.administrator_employee_nos ?? [])
      ? { administrator_employee_nos: [...form.administratorNos] } : {}),
    ...(props.mode !== 'create' && form.unresolved.length !== originalUnresolved.value.length ? { unresolved_administrators: [...form.unresolved] } : {}),
    ...(!accessLocked.value ? { data_managers: form.dataManagers } : {}),
    ...(scopeLocked.value ? {} : { scope_limited: form.scopeLimited, scope_rules: form.scopeLimited ? { groups: form.scopeRules } : { groups: [] } }),
  })
}
watch(() => [props.modelValue, props.project], () => {
  if (props.modelValue) {
    submitted.value = false
    syncForm()
  }
}, { immediate: true })
</script>

<template>
  <PerformanceDialogShell
    :model-value="modelValue"
    :title="mode === 'edit' ? '编辑项目' : '新建项目'"
    :loading="saving"
    @close="close"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <form class="project-dialog-form" @submit.prevent="submit">
      <p v-if="saveError" class="project-dialog-error" role="alert">{{ saveError }}</p>
      <PerformanceFormItem
        label="项目名称"
        required
        :invalid="Boolean(error)"
        :error-message="error"
        error-id="project-name-error"
      >
        <input
          id="project-name"
          class="ui-field-state"
          v-model="form.name"
          maxlength="128"
          required
          :aria-invalid="Boolean(error)"
          aria-describedby="project-name-error"
        />
      </PerformanceFormItem>
      <PerformanceFormItem label="描述">
        <PerformanceTextField v-model="form.description" type="textarea" input-id="project-description" :maxlength="500" show-count />
      </PerformanceFormItem>
      <PerformanceFormItem label="项目管理员">
        <PerformancePersonSelect
          v-model="form.administratorNos"
          :selected-options="administratorChoices.saved"
          aria-label="项目管理员"
          :options="administratorChoices.options"
          placeholder="请选择项目管理员"
          empty-text="周期人员快照中暂无匹配人员"
          :disabled="saving || accessLocked"
          open-on-search
          :remote-search="false"
          multiple
          @open="emit('open-options')"
        />
        <div v-if="form.unresolved.length" aria-label="待确认旧姓名">
          <p class="project-scope-limit__description">待确认的旧姓名尚未授权。要授权，请按工号选择人员；核实后可移除旧姓名。</p>
          <PerformanceSelectTag v-for="(name, index) in form.unresolved" :key="index" :label="name" :disabled="saving || accessLocked" @remove="form.unresolved.splice(index, 1)" />
        </div>
      </PerformanceFormItem>
      <PerformanceFormItem label="谁可管理人员绩效数据" required :invalid="Boolean(dataManagersError)" :error-message="dataManagersError" error-id="project-data-managers-error">
        <div class="project-data-managers" role="group" aria-label="谁可管理人员绩效数据" aria-required="true" :aria-invalid="Boolean(dataManagersError)">
          <div v-for="option in dataManagerOptions" :key="option.value" class="project-data-manager-option">
            <PerformanceCheckbox :model-value="form.dataManagers.includes(option.value)" :label="option.label" :disabled="saving || accessLocked" @update:model-value="toggleDataManager(option.value, $event)" />
            <p>{{ option.value === 'PROJECT_ADMIN' ? '可管理被评估人在本周期的绩效数据，具体权限以权限管理模块配置为准' : '可管理本项目业务团队成员在本周期的绩效数据（包含对应部门负责人），具体权限以权限管理模块配置为准' }}</p>
          </div>
        </div>
      </PerformanceFormItem>
      <div class="project-scope-limit__field" :class="{ 'project-scope-limit__field--invalid': Boolean(scopeError) }">
        <div class="project-scope-limit__label-row"><span class="project-scope-limit__label">限定考核范围</span><UiSwitch :model-value="form.scopeLimited" aria-label="限定考核范围" :disabled="saving || scopeLocked" @update:model-value="updateScopeLimited" /></div>
        <p class="project-scope-limit__description">开启后，只能在限定范围内圈选被评估人</p>
        <p v-if="accessLocked" class="project-scope-limit__description" role="status">仅周期管理员可修改项目授权和限定考核范围。</p>
        <p v-else-if="scopeLocked" class="project-scope-limit__description" role="status">项目已启动，限定考核范围不可修改。如需调整人员，请前往前台「项目管理」。</p>
        <PerformanceAudienceRuleEditor
          v-if="form.scopeLimited"
          :model-value="form.scopeRules"
          @update:model-value="updateScopeRules"
          :allowed-fields="['department', 'employee']"
          scope-mode
          :organization-tree="evaluatorOptions.organization_tree"
          :person-options="evaluatorOptions.people"
          :disabled="saving || scopeLocked"
          @open-options="$emit('open-options')"
        />
      </div>
    </form>

    <template #footer>
      <div class="project-dialog-footer">
        <UiButton variant="secondary" :disabled="saving" @click="close">取消</UiButton>
        <PerformancePermissionButton :allowed="canSubmit" variant="primary" :disabled="saving || Boolean(error) || Boolean(dataManagersError) || Boolean(scopeError)" @click="submit">{{ saving ? '保存中...' : '确定' }}</PerformancePermissionButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.project-dialog-form { display: grid; gap: 0; }
.project-data-managers { display: grid; gap: var(--spacing-3); }
.project-dialog-error { margin: 0 0 var(--spacing-3); color: var(--performance-field-error-color); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.project-dialog-form :deep(.performance-form-item) { margin-bottom: var(--spacing-5); }
.project-dialog-form :deep(.performance-form-item:last-child .performance-form-item__label) { margin-bottom: 0; }
.project-dialog-form :deep(.performance-form-item:last-child .performance-required-label) { display: inline-flex; align-items: center; gap: var(--spacing-2); }
.project-dialog-form :deep(.performance-form-item:last-child .performance-required-label::after) { content: ''; display: inline-block; width: var(--performance-switch-width); height: var(--performance-switch-height); }
.project-data-manager-option p { margin: var(--performance-required-mark-gap) 0 0 var(--spacing-6); color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.project-scope-limit__field { margin-bottom: var(--spacing-5); }
.project-scope-limit__label-row { display: flex; align-items: center; gap: var(--spacing-2); min-height: var(--performance-input-line-height); color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: 600; line-height: var(--performance-input-line-height); }
.project-scope-limit__label { display: inline-block; }
.project-scope-limit__description { margin: var(--spacing-1) 0 var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.project-scope-limit__field--invalid .performance-audience-rule-editor { outline: var(--ui-control-border-width) solid var(--performance-field-border-invalid); outline-offset: var(--ui-control-border-width); }
.project-dialog-form :deep(#project-name) { box-sizing: border-box; width: 100%; height: var(--performance-control-height); padding: var(--performance-input-padding-y) var(--performance-input-padding-x); border-radius: var(--performance-control-radius); color: var(--color-text-primary); font: inherit; line-height: var(--performance-input-line-height); }
.project-dialog-footer { display: flex; justify-content: flex-end; gap: var(--performance-button-gap); }
</style>
