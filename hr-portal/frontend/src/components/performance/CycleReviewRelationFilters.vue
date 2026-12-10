<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ReviewRelationFilters, ReviewRelationOptions } from '@/api/performanceReviewRelations'
import PerformanceFilterActions from './PerformanceFilterActions.vue'
import PerformanceFilterButton from './PerformanceFilterButton.vue'
import PerformanceFilterField from './PerformanceFilterField.vue'
import PerformanceFilterPopover from './PerformanceFilterPopover.vue'
import type { PerformanceFilterField as FilterField } from './performanceFilterTypes'

const props = defineProps<{ modelValue: ReviewRelationFilters; options: ReviewRelationOptions }>()
const emit = defineEmits<{ 'update:modelValue': [filters: ReviewRelationFilters] }>()
const button = ref<InstanceType<typeof PerformanceFilterButton> | null>(null)
const visible = ref(false)
const draft = ref<ReviewRelationFilters>({})
const anchor = computed<HTMLElement | null>(() => button.value?.$el ?? null)
const count = computed(() => Object.values(props.modelValue).filter(Boolean).length)
const fields = computed<Array<FilterField & { key: keyof ReviewRelationFilters }>>(() => [
  { key: 'project', label: '项目', type: 'select', options: props.options.projects },
  { key: 'member', label: '项目成员', type: 'person', options: props.options.members, placeholder: '请选择' },
  { key: 'manager', label: '项目上级', type: 'person', options: props.options.managers, placeholder: '请选择' },
])

function toggle() {
  if (!visible.value) draft.value = { ...props.modelValue }
  visible.value = !visible.value
}
function apply(filters: ReviewRelationFilters) {
  visible.value = false
  emit('update:modelValue', filters)
  anchor.value?.focus()
}
</script>

<template>
  <PerformanceFilterButton ref="button" :active="count > 0" :count="count" @click="toggle" />
  <PerformanceFilterPopover :visible="visible" :anchor="anchor" aria-label="评估关系筛选" @close="visible = false">
    <PerformanceFilterField
      v-for="field in fields"
      :key="field.key"
      :field="field"
      :model-value="draft[field.key] ? [draft[field.key]!] : []"
      @update:model-value="draft[field.key] = $event[0]"
    />
    <template #footer>
      <PerformanceFilterActions @confirm="apply({ ...draft })" @cancel="toggle(); anchor?.focus()" @clear="apply({})" />
    </template>
  </PerformanceFilterPopover>
</template>
