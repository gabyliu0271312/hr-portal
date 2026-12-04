<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import type { PerformanceMemberFilters, PerformanceReviewMemberContext, PerformanceReviewNode } from '@/api/performance'
import { performanceFilterPresetApi } from '@/api/performance'
import { calibrationReviewNode, performanceCalibrationApi, type CalibrationMember, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import ProjectMemberListPanel from '../ProjectMemberListPanel.vue'
import CalibrationScopeAnalysis from './CalibrationScopeAnalysis.vue'
import { providePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'

const props = withDefaults(defineProps<{ tasks: PerformanceCalibrationTaskScope[]; cycleId: number; tab?: 'members' | 'matrix' | 'report' }>(), { tab: 'members' })
const emit = defineEmits<{ 'open-member': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext }] }>()
const taskKey = computed(() => JSON.stringify([props.cycleId, employeeSwitchEpoch.value, props.tasks.map(task => [task.project_id, task.scope_key, task.node_id, task.phase_id])]))
const filters = ref<PerformanceMemberFilters>({ logic: 'and', conditions: [] })
watch(taskKey, () => { filters.value = { logic: 'and', conditions: [] } })
const presetProvider = computed(() => {
  const scope = { cycle_id: props.cycleId, source: 'calibration' as const, scope_keys: JSON.stringify(props.tasks.map(task => task.scope_key)) }
  return {
    list: () => performanceFilterPresetApi.list(scope),
    save: (name: string, value: PerformanceMemberFilters) => performanceFilterPresetApi.save(scope, name, value),
    remove: (id: number) => performanceFilterPresetApi.remove(scope, id),
  }
})
const provider = computed(() => {
  const scopes = [...props.tasks], cycleId = props.cycleId
  return (query: Parameters<typeof performanceCalibrationApi.scopeMembers>[2]) => performanceCalibrationApi.scopeMembers(scopes, cycleId, query)
})
const filterOptionsProvider = computed(() => {
  const scopes = [...props.tasks], cycleId = props.cycleId
  return (key?: string, keyword?: string) => performanceCalibrationApi.scopeFilterOptions(scopes, cycleId, key, keyword)
})
providePerformanceFilterPreparation(() => props.cycleId && props.tasks.length ? taskKey.value : null, () => filterOptionsProvider.value)
function openMember(member: CalibrationMember) {
  const scope = props.tasks.find(task => task.project_id === member.project_id && task.scope_key === member.scope_key && task.node_id === member.node_id && task.phase_id === member.phase_id)
  if (scope && member.can_view_detail) emit('open-member', { node: calibrationReviewNode(scope), member })
}
</script>

<template>
  <section class="calibration-all-people" aria-label="全部被校准人">
    <ProjectMemberListPanel v-if="tab === 'members'" stable-loading variant="embedded" member-picker :key="taskKey" v-model:filters="filters" :project-id="0" :cycle-id="cycleId" readonly :show-export="false" :provider="provider" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="presetProvider" @select-member="openMember($event as CalibrationMember)" />
    <CalibrationScopeAnalysis v-else v-model:filters="filters" :scopes="tasks" :cycle-id="cycleId" :tab="tab" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="presetProvider" @open-member="emit('open-member', $event)" />
  </section>
</template>

<style scoped>
.calibration-all-people { min-width: 0; }
</style>
