<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { projectManagementApi, type PerformanceMemberFilterField, type PerformanceMemberFilterOption, type PerformanceHrbpOrganizationNode } from '@/api/performance'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformanceOrganizationSelect from './PerformanceOrganizationSelect.vue'
import PerformanceDateRangeField from './PerformanceDateRangeField.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{ modelValue: string[]; field: PerformanceMemberFilterField; cycleId: number; optionsProvider?: (key?: string, keyword?: string, selectedValues?: string[]) => ReturnType<typeof projectManagementApi.cycleMemberFilterOptions>; loadedOptions?: PerformanceMemberFilterOption[]; cachedPeople?: ReadonlyMap<string, PerformanceMemberFilterOption>; quietLoading?: boolean; refreshOptions?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [values: string[]]; 'options-loaded': [options: PerformanceMemberFilterOption[]]; 'people-resolved': [options: PerformanceMemberFilterOption[]] }>()
const options = computed(() => props.loadedOptions ?? props.field.options)
const peopleOptions = ref<PerformanceMemberFilterOption[]>([])
const resolvedPeople = ref<PerformanceMemberFilterOption[]>([])
const unavailablePeople = ref(new Set<string>())
const resolutionFailed = ref(false)
const retryResolution = ref(0)
const unavailableLabel = '人员信息不可用'
const hasPersonLabel = ({ value, label }: PerformanceMemberFilterOption) => Boolean(label.trim() && label.trim() !== value && label.trim() !== unavailableLabel)
const knownPeople = computed(() => {
  const people = new Map(props.cachedPeople)
  for (const option of [...peopleOptions.value, ...resolvedPeople.value]) {
    if (hasPersonLabel(option)) people.set(option.value, option)
  }
  return people
})
const unresolvedValues = computed(() => [...new Set(props.modelValue)].filter(value => !knownPeople.value.has(value)))
const personOption = (option: PerformanceMemberFilterOption) => ({ ...option, showAvatar: hasPersonLabel(option) })
const selectedPeopleOptions = computed(() => props.field.resolve_selected ? props.modelValue.map(value => {
  const person = knownPeople.value.get(value)
  return person ? personOption(person) : { value, label: unavailablePeople.value.has(value) ? unavailableLabel : resolutionFailed.value ? '姓名获取失败' : '正在获取姓名…' }
}) : peopleOptions.value.map(personOption))
const personSearchOptions = ref<PerformanceMemberFilterOption[]>([])
const loading = ref(false)
const pending = ref(false)
const showSpinner = ref(false)
const error = ref('')
watch([pending, () => props.quietLoading], ([active, quiet], _, onCleanup) => {
  showSpinner.value = false
  if (!active || !quiet) return
  const delay = setTimeout(() => { showSpinner.value = true }, 150)
  onCleanup(() => clearTimeout(delay))
}, { flush: 'sync' })
let sequence = 0
let timer: ReturnType<typeof setTimeout> | undefined
let lastQuery = ''
function resetSearch() {
  ++sequence
  clearTimeout(timer)
  personSearchOptions.value = []
  error.value = ''
  loading.value = pending.value = false
}
watch(() => [props.field.key, props.cycleId, props.optionsProvider], () => { resetSearch(); peopleOptions.value = [...options.value]; resolvedPeople.value = [] }, { immediate: true })
onBeforeUnmount(() => { ++sequence; clearTimeout(timer) })
function fetchOptions(query?: string, selectedValues?: string[]) {
  if (props.optionsProvider) return selectedValues ? props.optionsProvider(props.field.key, query, selectedValues) : props.optionsProvider(props.field.key, query)
  return selectedValues ? projectManagementApi.cycleMemberFilterOptions(props.cycleId, props.field.key, query, selectedValues) : projectManagementApi.cycleMemberFilterOptions(props.cycleId, props.field.key, query)
}
watch([() => props.field, () => props.cycleId, () => props.optionsProvider, () => [...props.modelValue], retryResolution], async (_, __, onCleanup) => {
  resolutionFailed.value = false
  unavailablePeople.value = new Set()
  if (!props.field.resolve_selected || !unresolvedValues.value.length) return
  const values = unresolvedValues.value
  let active = true
  onCleanup(() => { active = false })
  try {
    const requests = []
    for (let i = 0; i < values.length; i += 50) requests.push(fetchOptions(undefined, values.slice(i, i + 50)))
    const results = await Promise.all(requests)
    if (!active) return
    const requested = new Set(values)
    const loaded = results.flatMap(result => result.fields.find(field => field.key === props.field.key)?.options || [])
      .filter(option => requested.has(option.value) && hasPersonLabel(option))
    resolvedPeople.value = [...resolvedPeople.value, ...loaded]
    unavailablePeople.value = new Set(values.filter(value => !knownPeople.value.has(value)))
    if (loaded.length) emit('people-resolved', loaded)
  } catch { if (active) resolutionFailed.value = true }
}, { immediate: true })
async function loadOptions() {
  if (loading.value || (!props.refreshOptions && props.loadedOptions !== undefined) || props.field.options.length) return
  const request = ++sequence
  loading.value = pending.value = true
  error.value = ''
  try {
    const result = await fetchOptions()
    if (request === sequence) emit('options-loaded', result.fields.find(field => field.key === props.field.key)?.options || [])
  } catch { if (request === sequence) error.value = '选项加载失败' }
  finally { if (request === sequence) loading.value = pending.value = false }
}
function search(query: string) {
  resetSearch()
  lastQuery = query
  const request = sequence
  loading.value = true
  timer = setTimeout(async () => {
    pending.value = true
    try {
      const result = await fetchOptions(query)
      if (request !== sequence) return
      const incoming = result.fields.find(field => field.key === props.field.key)?.options || []
      const retained = peopleOptions.value.filter(option => props.modelValue.includes(option.value))
      const candidates = new Map(retained.map(option => [option.value, option]))
      for (const option of incoming) {
        if (!candidates.has(option.value) || hasPersonLabel(option)) candidates.set(option.value, option)
      }
      personSearchOptions.value = incoming
      peopleOptions.value = [...candidates.values()]
      emit('options-loaded', peopleOptions.value)
    } catch { if (request === sequence) error.value = '人员搜索失败' }
    finally { if (request === sequence) loading.value = pending.value = false }
  }, 250)
}
const nodes = computed(() => {
  function convert(items: PerformanceMemberFilterOption[], level = 0): PerformanceHrbpOrganizationNode[] {
    return items.map(item => ({ value: item.value, label: item.label, level, children: convert(item.children || [], level + 1) }))
  }
  if (options.value.some(option => option.children !== undefined)) return convert(options.value)
  const roots: PerformanceHrbpOrganizationNode[] = []
  for (const option of options.value) {
    const parts = option.value.split('/').filter(Boolean)
    let siblings = roots
    parts.forEach((label, level) => {
      const value = parts.slice(0, level + 1).join('/')
      let node = siblings.find(item => item.value === value)
      if (!node) { node = { value, label: level === parts.length - 1 ? option.label.split('/').pop() || label : label, level, children: [] }; siblings.push(node) }
      siblings = node.children
    })
  }
  return roots
})
const organizationFallbackLabel = (value: string) => value.startsWith('org:') ? value.slice(4).split('/').at(-1) || value : value
const singleChoice = computed(() => props.field.operators.every(({ value }) => value === 'eq' || value === 'ne'))
const isRatingField = computed(() => props.field.key.startsWith('rating:') || props.field.key.startsWith('history_rating:'))
const selectableOptions = computed(() => props.quietLoading && (loading.value || error.value) ? [] : options.value.map(option => ({
  ...option, searchText: `${option.label} ${option.subLabel || ''}`,
})))
const allSelected = computed(() => options.value.length > 0 && options.value.every(option => props.modelValue.includes(option.value)))
</script>

<template>
  <div class="member-filter-value">
    <PerformanceDateRangeField v-if="field.kind === 'date'" :model-value="modelValue" :aria-label="field.label" @update:model-value="emit('update:modelValue', $event)" />
    <PerformanceOrganizationSelect v-else-if="field.kind === 'organization' || field.kind === 'sequence'" :model-value="modelValue" :nodes="quietLoading && (loading || error) ? [] : nodes" :aria-label="field.label" :popup-label="`${field.label}选项`" placeholder="" selection-indicator="checkmark" :fallback-label="field.value_format === 'department_path' ? organizationFallbackLabel : undefined" @open="loadOptions" @update:model-value="emit('update:modelValue', $event)">
      <template #empty>
        <div v-if="loading && quietLoading" class="member-filter-value__pending" aria-busy="true"><PerformanceLoadingIndicator v-if="showSpinner" label="正在加载选项" /></div>
        <p v-else-if="loading" role="status" class="member-filter-value__empty">正在加载选项…</p>
        <p v-else-if="error" role="alert" class="member-filter-value__error">{{ error }} <UiButton variant="text" @click="loadOptions">重试</UiButton></p>
        <p v-else class="member-filter-value__empty">暂无内容</p>
      </template>
    </PerformanceOrganizationSelect>
    <PerformanceSearchSelect v-else-if="field.kind === 'person'" :model-value="modelValue" :options="personSearchOptions.map(personOption)" :selected-options="selectedPeopleOptions" multiple options-source="remote" :loading="loading" :empty-text="error || '没有找到相关成员'" :aria-label="field.label" placeholder="搜索成员" @search="search" @close="resetSearch" @update:model-value="emit('update:modelValue', Array.isArray($event) ? $event : [])">
      <template v-if="quietLoading" #loading>
        <div class="member-filter-value__pending" aria-busy="true"><PerformanceLoadingIndicator v-if="showSpinner" label="正在搜索人员" /></div>
      </template>
      <template v-if="error" #footer><UiButton variant="text" @click="search(lastQuery)">重试</UiButton></template>
    </PerformanceSearchSelect>
    <PerformanceSearchSelect v-else :model-value="modelValue" :options="selectableOptions" :selected-options="options" :single-choice="singleChoice" multiple :aria-label="field.label" placeholder="请选择" empty-text="" @open="loadOptions" @update:model-value="emit('update:modelValue', Array.isArray($event) ? $event : [])">
      <template #option-content="{ option }">
        <span class="member-filter-value__option-content">
          <PerformanceRatingTag v-if="isRatingField" :label="option.label" :color="option.color || undefined" />
          <span v-else class="member-filter-value__option-label">{{ option.label }}</span>
          <span v-if="option.subLabel" class="member-filter-value__description">{{ option.subLabel }}</span>
        </span>
      </template>
      <template #status>
        <div v-if="loading && quietLoading" class="member-filter-value__pending" aria-busy="true"><PerformanceLoadingIndicator v-if="showSpinner" label="正在加载选项" /></div>
        <p v-else-if="loading" role="status" class="member-filter-value__empty">正在加载选项…</p>
        <p v-else-if="error" role="alert" class="member-filter-value__error">{{ error }} <UiButton variant="text" @click="loadOptions">重试</UiButton></p>
        <p v-else-if="!options.length" class="member-filter-value__empty">暂无可选项</p>
      </template>
      <template v-if="!singleChoice && selectableOptions.length" #footer="{ clearQuery }">
        <PerformanceCheckbox :model-value="allSelected" :indeterminate="modelValue.length > 0 && !allSelected" :label="`全选 (${options.length})`" @update:model-value="emit('update:modelValue', $event ? options.map(option => option.value) : []); clearQuery()" />
      </template>
    </PerformanceSearchSelect>
    <p v-if="resolutionFailed && unresolvedValues.length" role="alert" class="member-filter-value__error">已选人员姓名加载失败 <UiButton variant="text" @click="retryResolution++">重试</UiButton></p>
  </div>
</template>

<style scoped>
.member-filter-value{min-width:0;flex:1}
.member-filter-value__dates{display:flex;align-items:center;gap:var(--spacing-2);min-width:0}
.member-filter-value__dates>*{min-width:0}
.member-filter-value__option-content{display:flex;align-items:center;gap:var(--spacing-3);color:var(--color-text-primary)}
.member-filter-value__option-label,.member-filter-value__description{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.member-filter-value__description{color:var(--color-text-secondary)}
.member-filter-value__pending { display: grid; place-items: center; min-block-size: var(--performance-select-option-height); --performance-loading-size: var(--spacing-4); }
.member-filter-value__pending :deep(circle) { animation: none; stroke-dasharray: 150 220; }
.member-filter-value__empty{margin:0;padding:var(--spacing-2);color:var(--color-text-placeholder)}
.member-filter-value__error{margin:0;color:var(--color-danger);font-size:var(--font-size-sm)}
</style>
