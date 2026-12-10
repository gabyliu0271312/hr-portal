<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { projectManagementApi, type PerformanceMemberFilterField, type PerformanceMemberFilterOption, type PerformanceHrbpOrganizationNode } from '@/api/performance'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformanceOrganizationSelect from './PerformanceOrganizationSelect.vue'
import PerformanceDateRangeField from './PerformanceDateRangeField.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{ modelValue: string[]; field: PerformanceMemberFilterField; cycleId: number; optionsProvider?: (key?: string, keyword?: string) => ReturnType<typeof projectManagementApi.cycleMemberFilterOptions> }>()
const emit = defineEmits<{ 'update:modelValue': [values: string[]]; 'options-loaded': [options: PerformanceMemberFilterOption[]] }>()
const options = ref<PerformanceMemberFilterOption[]>([])
const loading = ref(false)
const error = ref('')
let sequence = 0
let timer: ReturnType<typeof setTimeout> | undefined
let lastQuery = ''
watch(() => [props.field, props.cycleId, props.optionsProvider], () => { ++sequence; clearTimeout(timer); options.value = [...props.field.options]; error.value = ''; loading.value = false }, { immediate: true })
onBeforeUnmount(() => { ++sequence; clearTimeout(timer) })
async function search(query: string) {
  clearTimeout(timer)
  lastQuery = query
  const request = ++sequence
  loading.value = true
  error.value = ''
  timer = setTimeout(async () => {
    try {
      const result = await (props.optionsProvider ? props.optionsProvider(props.field.key, query) : projectManagementApi.cycleMemberFilterOptions(props.cycleId, props.field.key, query))
      if (request !== sequence) return
      const incoming = result.fields.find(field => field.key === props.field.key)?.options || []
      options.value = [...options.value.filter(option => props.modelValue.includes(option.value)), ...incoming.filter(option => !props.modelValue.includes(option.value))]
      emit('options-loaded', options.value)
    } catch { if (request === sequence) error.value = '人员搜索失败，请重试' }
    finally { if (request === sequence) loading.value = false }
  }, 250)
}
const nodes = computed(() => {
  function convert(items: PerformanceMemberFilterOption[], level = 0): PerformanceHrbpOrganizationNode[] {
    return items.map(item => ({ value: item.value, label: item.label, level, children: convert(item.children || [], level + 1) }))
  }
  if (options.value.some(option => option.children?.length)) return convert(options.value)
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
const isRatingField = computed(() => props.field.key.startsWith('rating:') || props.field.key.startsWith('history_rating:'))
const selectableOptions = computed(() => options.value.map(option => ({
  ...option, searchText: `${option.label} ${option.subLabel || ''}`,
})))
const allSelected = computed(() => options.value.length > 0 && options.value.every(option => props.modelValue.includes(option.value)))
</script>

<template>
  <div class="member-filter-value">
    <PerformanceDateRangeField v-if="field.kind === 'date'" :model-value="modelValue" :aria-label="field.label" @update:model-value="emit('update:modelValue', $event)" />
    <PerformanceOrganizationSelect v-else-if="field.kind === 'organization' || field.kind === 'sequence'" :model-value="modelValue" :nodes="nodes" :aria-label="field.label" :popup-label="`${field.label}选项`" placeholder="" selection-indicator="checkmark" @update:model-value="emit('update:modelValue', $event)" />
    <PerformanceSearchSelect v-else-if="field.kind === 'person'" :model-value="modelValue" :options="options" multiple remote-search :loading="loading" :aria-label="field.label" placeholder="搜索成员" @search="search" @update:model-value="emit('update:modelValue', Array.isArray($event) ? $event : [])" />
    <PerformanceSearchSelect v-else :model-value="modelValue" :options="selectableOptions" :selected-options="options" multiple :aria-label="field.label" placeholder="请选择" empty-text="" @update:model-value="emit('update:modelValue', Array.isArray($event) ? $event : [])">
      <template #option-content="{ option }">
        <span class="member-filter-value__option-content">
          <PerformanceRatingTag v-if="isRatingField" :label="option.label" :color="option.color || undefined" />
          <span v-else class="member-filter-value__option-label">{{ option.label }}</span>
          <span v-if="option.subLabel" class="member-filter-value__description">{{ option.subLabel }}</span>
        </span>
      </template>
      <template #status>
        <p v-if="!options.length" class="member-filter-value__empty">暂无可选项</p>
      </template>
      <template v-if="options.length" #footer="{ clearQuery }">
        <PerformanceCheckbox :model-value="allSelected" :indeterminate="modelValue.length > 0 && !allSelected" :label="`全选 (${options.length})`" @update:model-value="emit('update:modelValue', $event ? options.map(option => option.value) : []); clearQuery()" />
      </template>
    </PerformanceSearchSelect>
    <p v-if="error" role="alert" class="member-filter-value__error">{{ error }} <UiButton variant="text" @click="search(lastQuery)">重试</UiButton></p>
  </div>
</template>

<style scoped>
.member-filter-value{min-width:0;flex:1}
.member-filter-value__dates{display:flex;align-items:center;gap:var(--spacing-2);min-width:0}
.member-filter-value__dates>*{min-width:0}
.member-filter-value__option-content{display:flex;align-items:center;gap:var(--spacing-3);color:var(--color-text-primary)}
.member-filter-value__option-label,.member-filter-value__description{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.member-filter-value__description{color:var(--color-text-secondary)}
.member-filter-value__empty{margin:0;padding:var(--spacing-2);color:var(--color-text-placeholder)}
.member-filter-value__error{margin:0;color:var(--color-danger);font-size:var(--font-size-sm)}
</style>
