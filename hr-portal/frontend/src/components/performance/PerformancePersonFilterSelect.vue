<template>
  <PerformancePersonSelect
    :model-value="values"
    :options="options"
    :selected-options="modelValue"
    multiple
    options-source="remote"
    option-style="none"
    tag-shape="round"
    :loading="loading"
    :empty-text="failed ? '人员搜索失败，请重试' : undefined"
    :placeholder="placeholder"
    :aria-label="props['aria-label']"
    @search="onSearch"
    @close="cancelSearch"
    @update:model-value="onChange"
  />
</template>

<script setup lang="ts">
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { projectManagementApi } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import PerformancePersonSelect from './PerformancePersonSelect.vue'

export type PerformancePersonFilterOption = PerformanceSearchSelectOption

const props = withDefaults(defineProps<{
  modelValue: PerformancePersonFilterOption[]
  cycleId: number
  placeholder?: string
  'aria-label': string
}>(), { placeholder: '搜索成员' })
const emit = defineEmits<{ 'update:modelValue': [value: PerformancePersonFilterOption[]] }>()

const loading = ref(false)
const failed = ref(false)
const options = ref<PerformancePersonFilterOption[]>([])
const cache = new Map<string, PerformancePersonFilterOption[]>()
const SEARCH_DEBOUNCE_MS = 250
let searchTimer: ReturnType<typeof setTimeout> | undefined
let sequence = 0
const values = computed(() => props.modelValue.map(item => item.value))

function onChange(value: string | string[] | null) {
  const selected = Array.isArray(value) ? value : value ? [value] : []
  emit('update:modelValue', selected.map(item => options.value.find(option => option.value === item) || props.modelValue.find(option => option.value === item) || { value: item, label: item }))
}

function cancelSearch() {
  clearTimeout(searchTimer)
  ++sequence
  options.value = []
  loading.value = failed.value = false
}

function onSearch(query: string) {
  cancelSearch()
  const cached = cache.get(query)
  if (cached) { options.value = cached; return }
  const current = sequence
  loading.value = true
  searchTimer = setTimeout(() => void load(query, current), SEARCH_DEBOUNCE_MS)
}

async function load(query: string, current: number) {
  try {
    const result = await projectManagementApi.authorizationRecordEmployeeOptions(props.cycleId, query)
    if (current !== sequence) return
    const items = result.items.map(item => ({
      value: item.value,
      label: item.label,
      subLabel: [item.sub_label, item.value].filter(Boolean).join(' · '),
      showAvatar: true, avatar_url: item.avatar_url, avatar_fallback_text: item.avatar_fallback_text,
    }))
    if (cache.size > 50) cache.clear()
    cache.set(query, items)
    options.value = items
  } catch {
    if (current === sequence) failed.value = true
  } finally {
    if (current === sequence) loading.value = false
  }
}

watch([() => props.cycleId, employeeSwitchEpoch], () => { cache.clear(); cancelSearch() })
onBeforeUnmount(cancelSearch)
</script>
