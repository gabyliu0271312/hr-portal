<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PerformanceMemberFilters } from '@/api/performance'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import PerformanceFilterButton from './PerformanceFilterButton.vue'
import PerformanceMemberFilter from './PerformanceMemberFilter.vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'

const props = withDefaults(defineProps<{
  cycleId?: number
  contextKey?: string
  modelValue?: PerformanceMemberFilters
  optionsProvider?: PerformanceFilterOptionsProvider
  presetProvider?: PerformanceFilterPresetProvider
  defaultConditions?: boolean
}>(), { defaultConditions: true })
const emit = defineEmits<{ 'update:modelValue': [filters: PerformanceMemberFilters] }>()
const root = ref<HTMLElement | null>(null)
const visible = ref(false)
const anchor = ref<HTMLElement | null>(null)
const filters = computed(() => props.modelValue || { logic: 'and' as const, conditions: [] })
const canOpen = computed(() => Boolean(props.cycleId && props.optionsProvider))
function open() {
  if (!canOpen.value) return
  anchor.value = root.value?.querySelector<HTMLElement>('.filter-button') || null
  visible.value = true
}
watch([() => props.cycleId, () => props.contextKey, () => props.optionsProvider, employeeSwitchEpoch], () => {
  visible.value = false
})
</script>

<template>
  <span ref="root" class="workspace-filter">
    <PerformanceFilterButton :disabled="!canOpen" :active="filters.conditions.length > 0" :count="filters.conditions.length" @click="open" />
    <PerformanceMemberFilter v-if="cycleId && optionsProvider" :visible="visible" :anchor="anchor" :cycle-id="cycleId" :context-key="contextKey || ''" :model-value="filters" :options-provider="optionsProvider" :preset-provider="presetProvider" :default-conditions="defaultConditions" @close="visible = false" @apply="emit('update:modelValue', $event)" />
  </span>
</template>

<style scoped>
.workspace-filter { display: inline-flex; flex: none; }
</style>
