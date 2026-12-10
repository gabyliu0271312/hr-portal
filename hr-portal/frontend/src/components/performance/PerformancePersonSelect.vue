<template>
  <PerformanceSearchSelect
    v-bind="$attrs"
    :model-value="modelValue"
    :options="remoteSearch ? normalizedOptions : personOptions"
    :selected-options="selectedPeople"
    :keep-selected-on-search="keepSelectedOnSearch"
    :aria-label="ariaLabel"
    :placeholder="placeholder"
    :empty-text="emptyText ?? (remoteSearch ? '没有找到相关结果' : undefined)"
    :multiple="multiple"
    :disabled="disabled"
    :loading="loading"
    :loading-text="loadingText"
    :hide-arrow="hideArrow"
    :remote-search="remoteSearch"
    :open-on-search="openOnSearch"
    :options-source="optionsSource"
    :option-style="optionStyle"
    :tag-shape="tagShape"
    @open="$emit('open')"
    @close="$emit('close')"
    @search="$emit('search', $event)"
    @update:model-value="updateSelection"
  >
    <template v-if="$slots.footer" #footer><slot name="footer" /></template>
  </PerformanceSearchSelect>
</template>

<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import PerformanceSearchSelect, { type PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'

const props = withDefaults(defineProps<{
  modelValue: string | string[] | null
  options: PerformanceSearchSelectOption[]
  selectedOptions?: PerformanceSearchSelectOption[]
  ariaLabel?: string
  placeholder?: string
  emptyText?: string
  keepSelectedOnSearch?: boolean
  multiple?: boolean
  disabled?: boolean
  loading?: boolean
  loadingText?: string
  hideArrow?: boolean
  remoteSearch?: boolean
  openOnSearch?: boolean
  optionsSource?: 'local' | 'remote'
  optionStyle?: 'checkmark' | 'none'
  tagShape?: 'default' | 'round'
}>(), {
  options: () => [],
  placeholder: '请选择',
  multiple: false,
  disabled: false,
  loading: false,
  loadingText: undefined,
  hideArrow: false,
  remoteSearch: true,
  openOnSearch: undefined,
  optionStyle: 'checkmark',
  tagShape: 'default',
})
const emit = defineEmits<{ 'update:modelValue': [value: string | string[] | null]; open: []; close: []; search: [value: string] }>()
const selectedPeople = shallowRef<PerformanceSearchSelectOption[]>([])
const asArray = (value: string | string[] | null) => Array.isArray(value) ? value : value ? [value] : []
const selectedValues = computed(() => asArray(props.modelValue))
function normalizePerson(person: PerformanceSearchSelectOption) {
  const suffix = `（${person.value}）`
  const asciiSuffix = `(${person.value})`
  const label = person.display_name || (person.label.endsWith(suffix) ? person.label.slice(0, -suffix.length) : person.label.endsWith(asciiSuffix) ? person.label.slice(0, -asciiSuffix.length).trimEnd() : person.label)
  return { ...person, label: label || '人员信息不可用', searchText: person.searchText || `${person.value} ${person.label} ${person.subLabel || ''}` }
}
const normalizedOptions = computed(() => props.options.map(normalizePerson))
const availableSelectedOptions = computed(() => props.selectedOptions?.map(normalizePerson) ?? normalizedOptions.value)
function rememberSelection(values: string[]) {
  selectedPeople.value = values.map(value => normalizedOptions.value.find(person => person.value === value) || availableSelectedOptions.value.find(person => person.value === value) || selectedPeople.value.find(person => person.value === value) || { value, label: '人员信息不可用', searchText: value })
}
watch([availableSelectedOptions, normalizedOptions, selectedValues], () => rememberSelection(selectedValues.value), { immediate: true })
function updateSelection(value: string | string[] | null) {
  rememberSelection(asArray(value))
  emit('update:modelValue', value)
}
const personOptions = computed(() => [...normalizedOptions.value, ...selectedPeople.value.filter(person => !normalizedOptions.value.some(option => option.value === person.value))])
</script>
