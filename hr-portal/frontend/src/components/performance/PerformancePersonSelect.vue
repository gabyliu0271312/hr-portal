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
    :option-style="optionStyle"
    :tag-shape="tagShape"
    @open="$emit('open')"
    @close="$emit('close')"
    @search="$emit('search', $event)"
    @update:model-value="$emit('update:modelValue', $event)"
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
  ariaLabel?: string
  placeholder?: string
  emptyText?: string
  keepSelectedOnSearch?: boolean
  multiple?: boolean
  disabled?: boolean
  loading?: boolean
  loadingText?: string
  hideArrow?: boolean
  /** 员工搜索组件固有行为（REA 交互）：有搜索关键词才显示结果（输入→请求→列表）。
   *  默认开启，所有使用方一致；个别场景需点击即展开时传 false。 */
  remoteSearch?: boolean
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
  optionStyle: 'checkmark',
  tagShape: 'default',
})
const selectedPeople = shallowRef<PerformanceSearchSelectOption[]>([])
const selectedValues = computed(() => Array.isArray(props.modelValue) ? props.modelValue : props.modelValue ? [props.modelValue] : [])
const normalizedOptions = computed(() => props.options.map(person => {
  const suffix = `（${person.value}）`
  const asciiSuffix = `(${person.value})`
  const label = person.display_name || (person.label.endsWith(suffix) ? person.label.slice(0, -suffix.length) : person.label.endsWith(asciiSuffix) ? person.label.slice(0, -asciiSuffix.length).trimEnd() : person.label)
  return { ...person, label: label || '人员信息不可用', searchText: person.searchText || `${person.value} ${person.label} ${person.subLabel || ''}` }
}))
watch([normalizedOptions, selectedValues], () => {
  selectedPeople.value = selectedValues.value.map(value => normalizedOptions.value.find(person => person.value === value) || selectedPeople.value.find(person => person.value === value) || { value, label: '人员信息不可用', searchText: value })
}, { immediate: true })
const personOptions = computed(() => [...normalizedOptions.value, ...selectedPeople.value.filter(person => !normalizedOptions.value.some(option => option.value === person.value))])
defineEmits<{ 'update:modelValue': [value: string | string[] | null]; open: []; close: []; search: [value: string] }>()
</script>
