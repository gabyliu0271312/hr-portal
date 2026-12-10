<template>
  <PerformanceFormItem compact :label="field.label">
    <PerformanceSearchSelect
      v-if="selectField"
      :model-value="selectValue"
      :options="selectField.options"
      :multiple="selectField.multiple"
      :placeholder="selectField.placeholder || '请选择'"
      :selection-style="selectField.selectionStyle || 'tags'"
      :auto-height="selectField.autoHeight"
      :aria-label="field.label"
      @update:model-value="updateValue"
    />
    <PerformancePersonSelect
      v-else
      :model-value="selectValue"
      :options="personOptions"
      :selected-options="personField?.options"
      :multiple="personMultiple"
      :placeholder="personPlaceholder"
      :loading="personLoading"
      :loading-text="personLoadingText"
      :empty-text="personEmptyText"
      :remote-search="hasRemoteLoader"
      open-on-search
      :options-source="hasRemoteLoader ? 'remote' : 'local'"
      :tag-shape="'round'"
      :auto-height="field.autoHeight"
      :highlight-query="true"
      :aria-label="field.label"
      @update:model-value="updateValue"
      @search="onSearch"
      @close="resetSearch"
    />
  </PerformanceFormItem>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceSearchSelect, { type PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import type { PerformanceFilterField } from './performanceFilterTypes'

const props = defineProps<{ field: PerformanceFilterField; modelValue: string[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const SEARCH_DEBOUNCE_MS = 250
const loadedOptions = ref<PerformanceSearchSelectOption[]>([])
const personLoading = ref(false)
const personError = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | undefined
let searchSequence = 0

const selectField = computed(() => props.field.type === 'select' ? props.field : null)
const personField = computed(() => props.field.type === 'person' ? props.field : null)
const selectValue = computed(() => props.field.multiple ? props.modelValue : (props.modelValue[0] ?? null))
const personOptions = computed(() => hasRemoteLoader.value ? loadedOptions.value : personField.value?.options ?? [])
const personMultiple = computed(() => personField.value?.multiple ?? false)
const personPlaceholder = computed(() => personField.value?.placeholder || '请搜索')
const personEmptyText = computed(() => personError.value ? '人员搜索失败，请重试' : personField.value?.emptyText || '暂无可选人员')
const personLoadingText = computed(() => personField.value?.loadingText || '搜索中')
const hasRemoteLoader = computed(() => Boolean(personField.value?.loadOptions))

function updateValue(value: string | string[] | null) {
  emit('update:modelValue', Array.isArray(value) ? value : value ? [value] : [])
}

function resetSearch() {
  clearTimeout(searchTimer)
  ++searchSequence
  loadedOptions.value = []
  personLoading.value = false
  personError.value = false
}

function onSearch(keyword: string) {
  resetSearch()
  const loader = personField.value?.loadOptions
  if (!loader || !keyword) return
  personLoading.value = true
  const current = searchSequence
  searchTimer = setTimeout(() => void loadOptions(keyword, loader, current), SEARCH_DEBOUNCE_MS)
}

async function loadOptions(query: string, loader: (keyword: string) => Promise<PerformanceSearchSelectOption[]>, current: number) {
  try {
    const options = await loader(query)
    if (current === searchSequence) loadedOptions.value = options
  } catch {
    if (current === searchSequence) personError.value = true
  } finally {
    if (current === searchSequence) personLoading.value = false
  }
}

watch([() => props.field.key, () => personField.value?.loadOptions], resetSearch)
onBeforeUnmount(resetSearch)
</script>
