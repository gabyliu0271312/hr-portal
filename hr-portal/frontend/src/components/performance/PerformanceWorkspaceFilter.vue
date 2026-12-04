<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PerformanceMemberFilters } from '@/api/performance'
import type { PerformanceFilterOptionsProvider, PerformanceFilterPresetProvider } from './performanceFilterTypes'
import PerformanceFilterButton from './PerformanceFilterButton.vue'
import PerformanceMemberFilter from './PerformanceMemberFilter.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { usePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'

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
const preparation = usePerformanceFilterPreparation(() => props.optionsProvider)
const status = computed(() => preparation.value?.state.value.status)
const ready = computed(() => Boolean(props.cycleId && props.optionsProvider) && (!preparation.value || status.value === 'ready'))
function open() {
  if (!ready.value) return
  anchor.value = root.value?.querySelector<HTMLElement>('.filter-button') || null
  visible.value = true
}
watch([() => props.cycleId, () => props.contextKey, () => props.optionsProvider, ready], () => {
  visible.value = false
})
</script>

<template>
  <span ref="root" class="workspace-filter">
    <UiButton v-if="status === 'error'" aria-label="重试加载筛选" @click="preparation?.retry()">筛选加载失败，重试</UiButton>
    <PerformanceFilterButton v-else :disabled="!ready" :label="status === 'loading' ? '正在准备筛选…' : status === 'denied' ? '无筛选权限' : '筛选'" :active="filters.conditions.length > 0" :count="filters.conditions.length" @click="open" />
    <PerformanceMemberFilter v-if="cycleId && optionsProvider" :visible="visible && ready" :anchor="anchor" :cycle-id="cycleId" :context-key="contextKey || ''" :model-value="filters" :options-provider="optionsProvider" :preset-provider="presetProvider" :default-conditions="defaultConditions" @close="visible = false" @apply="emit('update:modelValue', $event)" />
  </span>
</template>

<style scoped>
.workspace-filter { display: inline-flex; flex: none; }
</style>
