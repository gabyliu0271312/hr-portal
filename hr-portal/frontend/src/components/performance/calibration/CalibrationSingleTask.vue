<script setup lang="ts">
import { computed } from 'vue'
import type { PerformanceReviewMemberContext, PerformanceReviewNode } from '@/api/performance'
import { calibrationReviewNode, performanceCalibrationApi, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import UiTag from '@/components/ui/UiTag.vue'
import { formatReviewDeadline } from '@/utils/datetime'
import CalibrationScopeAnalysis from './CalibrationScopeAnalysis.vue'
import PerformanceReviewContent from '../PerformanceReviewContent.vue'
import CalibrationTaskCompletion from './CalibrationTaskCompletion.vue'
const props = defineProps<{ scope: PerformanceCalibrationTaskScope; cycleId: number; pendingMemberCount: number | null }>()
const emit = defineEmits<{
  completed: []
  'open-member': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext }]
  'remind-evaluate': [payload: { node: PerformanceReviewNode; member: PerformanceReviewMemberContext; pendingCount: number }]
}>()
const node = computed(() => calibrationReviewNode(props.scope))
const isCompleted = computed(() => props.scope.status === 'completed')
const memberProvider = computed(() => { const scopes = [props.scope], cycleId = props.cycleId; return (query: Parameters<typeof performanceCalibrationApi.scopeMembers>[2]) => performanceCalibrationApi.scopeMembers(scopes, cycleId, query) })
const memberFilterOptionsProvider = computed(() => { const scopes = [props.scope], cycleId = props.cycleId; return (key?: string, keyword?: string) => performanceCalibrationApi.scopeFilterOptions(scopes, cycleId, key, keyword) })
</script>
<template>
  <PerformanceReviewContent :loading="false" stable-loading error="" template-name="" :node="node" :project-id="scope.project_id" :member-provider="memberProvider" :cycle-id="cycleId" :member-filter-options-provider="memberFilterOptionsProvider" :member-preference-scope="{ cycle_ref: cycleId, scene: 'evaluation', project_id: scope.project_id, node_id: scope.node_id }" @open-member="emit('open-member', $event)" @remind-evaluate="emit('remind-evaluate', $event)">
    <template v-if="isCompleted" #heading-status><UiTag class="calibration-heading-status">已校准</UiTag></template>
    <template #heading-meta>
      <div class="calibration-heading-meta">
        <span class="calibration-heading-meta__item">校准范围：{{ scope.scope_label }}</span>
        <span class="calibration-heading-meta__item"><span class="calibration-heading-meta__divider" aria-hidden="true" />截止时间：{{ formatReviewDeadline(scope.end_at) ?? '--' }}</span>
        <span class="calibration-heading-meta__item"><span class="calibration-heading-meta__divider" aria-hidden="true" />待校准：{{ isCompleted ? 0 : pendingMemberCount ?? '--' }} 人</span>
      </div>
    </template>
    <template #analysis="{ tab, filters, setFilters, filterOptionsProvider, filterPresetProvider }">
      <CalibrationScopeAnalysis :scope="scope" :cycle-id="cycleId" :tab="tab === 'matrix' ? 'matrix' : 'report'" :filters="filters" :filter-options-provider="filterOptionsProvider" :filter-preset-provider="filterPresetProvider" @update:filters="setFilters" @open-member="emit('open-member', $event)" />
    </template>
    <template #heading-actions="{ distributionTips, refreshDistribution }">
      <CalibrationTaskCompletion :scope="scope" :distribution-tips="distributionTips" @completed="emit('completed')" @refresh-distribution="refreshDistribution" />
    </template>
  </PerformanceReviewContent>
</template>

<style scoped>
.calibration-heading-status { min-height: var(--ui-tag-line-height); background: var(--performance-review-status-completed-background); color: var(--performance-review-status-completed-text); font-size: var(--font-size-xs); }
.calibration-heading-meta { display: flex; flex-wrap: wrap; align-items: center; padding: 0; }
.calibration-heading-meta__item { display: inline-flex; align-items: center; min-width: 0; overflow-wrap: anywhere; }
.calibration-heading-meta__divider { flex: none; height: calc(var(--font-size-md) * 0.9); margin-inline: var(--spacing-2); padding: 0; border-inline-start: var(--ui-control-border-width) solid var(--color-line-divider); }
</style>
