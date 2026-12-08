<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { projectManagementApi, type PerformanceMemberFilterOption, type PerformanceMemberFilterCondition, type PerformanceMemberFilterField as MemberFilterField, type PerformanceMemberFilters } from '@/api/performance'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformanceMemberFilterField from './PerformanceMemberFilterField.vue'
import PerformanceMemberFilterValue from './PerformanceMemberFilterValue.vue'
import PerformanceMemberFilterPresets from './PerformanceMemberFilterPresets.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { getPerformanceFilterConditions, performanceFilterConditionsRevision } from '@/api/performanceFieldSettings'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import type { PerformanceFilterCondition } from './performanceFieldSettings'
import { defaultMemberFilterRows, memberFilterSettingKeys, orderMemberFilterFields } from './performanceMemberFilterSettings'
import { memberListWarmFields, type PerformanceFilterPresetProvider } from './performanceFilterTypes'
import { usePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'

const props = withDefaults(defineProps<{
  visible: boolean
  anchor: HTMLElement | null
  cycleId: number
  modelValue: PerformanceMemberFilters
  contextKey: string
  optionsProvider?: (key?: string, keyword?: string, selectedValues?: string[]) => ReturnType<typeof projectManagementApi.cycleMemberFilterOptions>
  presetProvider?: PerformanceFilterPresetProvider
  defaultConditions?: boolean
}>(), { defaultConditions: true })
const emit = defineEmits<{ close: []; apply: [filters: PerformanceMemberFilters] }>()
const form = ref<HTMLElement | null>(null)
const fieldControls = ref<InstanceType<typeof PerformanceMemberFilterField>[]>([])
const preparation = usePerformanceFilterPreparation(() => props.optionsProvider)
const preparedFields = computed(() => preparation.value?.fields.value)
const localFields = ref<MemberFilterField[] | null>(null)
const candidateCache = shallowReactive(new Map<string, PerformanceMemberFilterOption[]>())
const selectedPeopleCache = shallowReactive(new Map<string, Map<string, PerformanceMemberFilterOption>>())
function rememberPeople(key: string, options: PerformanceMemberFilterOption[]) {
  const people = new Map(selectedPeopleCache.get(key))
  for (const option of options) people.set(option.value, option)
  selectedPeopleCache.set(key, people)
}
const localSettings = ref<PerformanceFilterCondition[] | null>(null)
const authorizedFields = computed(() => preparedFields.value ? (preparedFields.value.status === 'ready' ? preparedFields.value.value : null) : localFields.value)
const filterSettings = computed(() => preparation.value ? preparation.value.defaults.value : localSettings.value)
const fields = computed(() => orderMemberFilterFields(authorizedFields.value || [], memberFilterSettingKeys(filterSettings.value).ordered))
const draft = ref<PerformanceMemberFilters>({ logic: 'and', conditions: [] })
const presetsMounted = ref(false)
const loading = ref(false)
const denied = ref(false)
const error = ref('')
const validationError = ref('')
const preparedStatus = computed(() => preparedFields.value?.status)
const editBlocked = computed(() => denied.value || Boolean(preparedStatus.value && preparedStatus.value !== 'ready'))
const applyBlocked = computed(() => editBlocked.value || (completeFilters.value.conditions.length > 0 && authorizedFields.value === null))
let sequence = 0
let settingsSequence = 0
let draftEdited = false
const relationOptions = [{ value: 'and', label: '所有' }, { value: 'or', label: '任意' }]
const fieldFor = (condition: PerformanceMemberFilterCondition) => fields.value.find(field => field.key === condition.key)
const completeFilters = computed<PerformanceMemberFilters>(() => ({ logic: draft.value.logic, conditions: draft.value.conditions.filter(condition => {
  if (!condition.values.some(Boolean)) return false
  if (fieldFor(condition)?.kind !== 'date') return true
  return condition.values.length === 2 && condition.values.every(value => /^\d{4}-\d{2}-\d{2}$/.test(value)) && condition.values[0] <= condition.values[1]
}).map(condition => ({ ...condition, values: [...condition.values] })) }))
function resetDraft() {
  draftEdited = false
  draft.value = { logic: props.modelValue.logic, conditions: props.modelValue.conditions.map(condition => ({ ...condition, values: [...condition.values] })) }
  validationError.value = ''
  if (authorizedFields.value === null && props.defaultConditions && !draft.value.conditions.length) {
    draft.value.conditions = [{ key: '', op: 'in', values: [] }]
  }
  fillDefaults()
}
function fillDefaults() {
  if (draftEdited || !props.defaultConditions || authorizedFields.value === null) return
  const { defaults: keys } = memberFilterSettingKeys(filterSettings.value)
  const rows = defaultMemberFilterRows(fields.value, keys)
  for (const condition of props.modelValue.conditions) {
    const target = rows.find(row => row.key === condition.key)
    if (target) { target.op = condition.op; target.values = [...condition.values] }
    else rows.push({ ...condition, values: [...condition.values] })
  }
  draft.value.conditions = rows
}
async function loadFilterSettings() {
  const request = ++settingsSequence
  try {
    const result = await getPerformanceFilterConditions()
    if (request !== settingsSequence) return
    localSettings.value = result
    if (props.visible) fillDefaults()
  } catch {
    if (request === settingsSequence) localSettings.value = null
  }
}
async function load() {
  if (preparation.value) return
  const request = ++sequence
  loading.value = true
  error.value = ''
  try {
    const result = await (props.optionsProvider ? props.optionsProvider() : projectManagementApi.cycleMemberFilterOptions(props.cycleId))
    if (request === sequence) {
      localFields.value = result.fields
      denied.value = false
      if (props.visible) fillDefaults()
    }
  } catch (cause: any) {
    if (request === sequence) {
      denied.value = cause?.response?.status === 403 || cause?.response?.status === 401
      error.value = denied.value ? '你没有当前成员范围的筛选权限' : '筛选字段加载失败'
    }
  } finally { if (request === sequence) loading.value = false }
}
watch([preparation, employeeSwitchEpoch], () => {
  ++settingsSequence
  localSettings.value = null
  if (!preparation.value) void loadFilterSettings()
}, { immediate: true })
watch(performanceFilterConditionsRevision, () => { if (!preparation.value) void loadFilterSettings() })
watch([() => props.cycleId, () => props.contextKey, () => props.optionsProvider, preparation, employeeSwitchEpoch], () => {
  ++sequence
  localFields.value = null
  loading.value = false
  denied.value = false
  error.value = ''
  candidateCache.clear()
  selectedPeopleCache.clear()
  presetsMounted.value = props.visible
  resetDraft()
  void load()
}, { immediate: true })
watch([authorizedFields, filterSettings], ([current], [previous]) => {
  if (!preparation.value) return
  if (current !== previous) {
    ++sequence
    candidateCache.clear()
    selectedPeopleCache.clear()
  }
  if (props.visible) fillDefaults()
})
watch(() => props.visible, (visible, _, onCleanup) => {
  if (!visible) return
  resetDraft()
  presetsMounted.value = true
  document.addEventListener('pointerdown', outside)
  onCleanup(() => document.removeEventListener('pointerdown', outside))
}, { immediate: true })
function outside(event: PointerEvent) {
  if (!props.visible || !(event.target instanceof Element)) return
  const target = event.target
  if (form.value?.contains(target) || props.anchor?.contains(target) || target.closest('.performance-select-shell__popup, .performance-datetime-panel, .member-filter-date-popup, [data-member-filter-layer]')) return
  emit('close')
}
onBeforeUnmount(() => { ++sequence; ++settingsSequence })
function changeField(index: number, key: string) {
  const field = fields.value.find(item => item.key === key)
  if (!field) return
  draftEdited = true
  const previous = fieldFor(draft.value.conditions[index])
  const preserve = previous?.kind === 'sequence' && field.kind === 'sequence'
  draft.value.conditions[index] = { key: field.key, op: field.operators[0].value, values: preserve ? [...draft.value.conditions[index].values] : [] }
}
async function add() {
  if (editBlocked.value || draft.value.conditions.length >= 30) return
  draftEdited = true
  draft.value.conditions.push({ key: '', op: 'in', values: [] })
  await nextTick()
  fieldControls.value[fieldControls.value.length - 1]?.open()
}
function clearSelectedValues() {
  draftEdited = true
  validationError.value = ''
  for (const condition of draft.value.conditions) condition.values = []
}
function apply() {
  if (applyBlocked.value) return
  validationError.value = ''
  for (const condition of completeFilters.value.conditions) {
    const field = fieldFor(condition)
    if (!field || !field.operators.some(operator => operator.value === condition.op)) { validationError.value = '筛选配置已变化，请重新选择条件'; return }
    if (field.value_format === 'department_path' && condition.values.some(value => !value.startsWith('org:') || value.length === 4)) { validationError.value = '请在组织树中重新选择所属部门'; return }
  }
  emit('apply', completeFilters.value)
  emit('close')
}
</script>

<template>
  <PerformancePopover :visible="visible" :anchor="anchor" keep-mounted width="var(--performance-member-filter-width)" align="end" side="bottom" role="dialog" name="member-advanced-filter" aria-label="成员筛选" content-class="member-filter-popover-content" @close="emit('close')">
    <form ref="form" class="member-filter" novalidate @submit.prevent="apply">
      <div class="member-filter__header">
        <div class="member-filter__relation"><span>符合以下</span><PerformanceSearchSelect :model-value="draft.logic" :options="relationOptions" :disabled="editBlocked" selection-style="plain" aria-label="条件关系" @update:model-value="draftEdited = true; draft.logic = $event === 'or' ? 'or' : 'and'" /><span>条件</span></div>
        <PerformanceMemberFilterPresets v-if="presetsMounted && (!preparation || preparedStatus === 'ready') && (presetProvider || !optionsProvider)" :cycle-id="cycleId" :context-key="contextKey" :visible="visible" :filters="completeFilters" :disabled="authorizedFields === null || editBlocked" :provider="presetProvider" @select="draftEdited = true; draft = $event" />
      </div>
      <p v-if="preparedStatus === 'loading'" role="status">正在加载可用字段…</p>
      <p v-else-if="preparedStatus === 'idle'" role="status">当前范围暂无可用筛选</p>
      <p v-else-if="preparedStatus === 'error'" role="alert" class="member-filter__error">筛选字段加载失败 <UiButton variant="text" aria-label="重试加载筛选字段" @click="preparation?.retryFields()">重试</UiButton></p>
      <p v-else-if="preparedStatus === 'denied'" role="alert">你没有当前成员范围的筛选权限</p>
      <p v-else-if="denied" role="alert">{{ error }}</p>
      <div v-else-if="visible" class="member-filter__rows">
        <div v-for="(condition, index) in draft.conditions" :key="index" class="member-filter__row">
          <PerformanceMemberFilterField ref="fieldControls" :model-value="condition.key" :fields="fields" :loading="loading" :error="error" :ariaLabel="`条件${index + 1}字段`" @retry="load" @update:model-value="changeField(index, $event)" />
          <PerformanceSearchSelect :model-value="condition.key ? condition.op : null" :options="fieldFor(condition)?.operators || []" :disabled="!fieldFor(condition)" :aria-label="`条件${index + 1}操作符`" selection-style="plain" @update:model-value="draftEdited = true; condition.op = $event as PerformanceMemberFilterCondition['op']" />
          <PerformanceMemberFilterValue v-if="fieldFor(condition)" :key="`${sequence}:${condition.key}:${index}`" :model-value="condition.values" :field="fieldFor(condition)!" :cycle-id="cycleId" :options-provider="optionsProvider" :loaded-options="candidateCache.get(condition.key)" :cached-people="selectedPeopleCache.get(condition.key)" :quiet-loading="preparation?.quietCandidates" :refresh-options="preparation?.quietCandidates && memberListWarmFields.has(condition.key)" @update:model-value="draftEdited = true; condition.values = $event" @options-loaded="candidateCache.set(condition.key, $event)" @people-resolved="rememberPeople(condition.key, $event)" />
          <PerformanceSearchSelect v-else :model-value="null" disabled :aria-label="`条件${index + 1}取值`" />
          <PerformanceIconButton icon="DeleteTrashOutlined" :label="`删除条件${index + 1}`" @click="draftEdited = true; draft.conditions.splice(index, 1)" />
        </div>
      </div>
      <p v-if="validationError" role="alert" class="member-filter__error">{{ validationError }}</p>
      <div class="member-filter__footer">
        <UiButton variant="text" :disabled="editBlocked || draft.conditions.length >= 30" @click="add">＋ 添加条件</UiButton>
        <div class="member-filter__actions">
          <UiButton size="small" variant="text" :disabled="editBlocked || !draft.conditions.some(condition => condition.values.some(Boolean))" @click="clearSelectedValues">清除已选内容</UiButton>
          <UiButton size="small" @click="emit('close')">取消</UiButton>
          <UiButton size="small" variant="primary" type="submit" :disabled="applyBlocked">确定</UiButton>
        </div>
      </div>
    </form>
  </PerformancePopover>
</template>

<style scoped>
.member-filter{container-type:inline-size;display:flex;flex-direction:column;gap:var(--spacing-2);padding:var(--spacing-2);font-size:var(--font-size-md);line-height:var(--performance-popover-line-height)}
.member-filter__header,.member-filter__relation{display:flex;align-items:center;gap:var(--spacing-2)}
.member-filter__header{justify-content:space-between;margin-bottom:var(--spacing-2)}
.member-filter__relation{white-space:nowrap}
.member-filter__relation>:nth-child(2){width:var(--performance-member-filter-relation-width)}
.member-filter__relation :deep(.performance-select-shell__selector){height:var(--performance-button-height-small);font-size:var(--font-size-xs);border-radius:var(--radius-md)}
.member-filter__relation :deep(.performance-select-shell__tag){font-size:var(--font-size-xs);line-height:var(--performance-popover-line-height)}
.member-filter__rows{display:flex;flex-direction:column;gap:var(--spacing-2)}
.member-filter__row{display:grid;grid-template-columns:var(--performance-member-filter-field-width) var(--performance-member-filter-operator-width) var(--performance-member-filter-value-width) var(--performance-icon-button-size);align-items:center;gap:var(--spacing-2)}
.member-filter__row>*{min-width:0}
.member-filter__footer,.member-filter__actions{display:flex;align-items:center;justify-content:space-between;gap:var(--spacing-3);flex-wrap:wrap}
.member-filter__actions :deep(.performance-button.is-small),.member-filter__header :deep(.performance-button.is-small){height:var(--performance-button-height-small);min-width:var(--performance-member-filter-action-width);padding-inline:var(--spacing-2);font-size:var(--font-size-sm);line-height:var(--performance-button-height-small);border-radius:var(--radius-md)}
.member-filter__actions :deep(.performance-button--text){min-width:0}
.member-filter__error{margin:0;color:var(--color-danger)}
:global(.member-filter-popover-content){padding:var(--spacing-3) var(--spacing-3)}
@container (max-width: 40rem){.member-filter__row{grid-template-columns:minmax(0,1fr) var(--performance-member-filter-operator-width) var(--performance-icon-button-size)}.member-filter__row>:nth-child(3){grid-row:2;grid-column:1/3}.member-filter__row>:last-child{grid-row:1/3;grid-column:3}.member-filter__header{flex-wrap:wrap}}
</style>
