<template>
  <svg class="stage-scene" :viewBox="viewBoxes[scene]" role="img" :aria-label="descriptions[scene][configured ? 1 : 0]">
    <defs>
      <linearGradient :id="skeletonId" x2="1" y2="1">
        <stop offset="0" stop-color="var(--color-text-primary)" stop-opacity="var(--performance-cycle-stage-skeleton-start-opacity)" />
        <stop offset="1" stop-color="var(--color-text-primary)" stop-opacity="var(--performance-cycle-stage-skeleton-end-opacity)" />
      </linearGradient>
    </defs>

    <rect width="100%" height="100%" fill="var(--performance-page-surface)" />
    <rect width="460" height="22.52" fill="var(--color-surface-card)" />
    <path d="M0 22.52h460" stroke="var(--perf-n-300)" stroke-width=".4" />
    <g fill="var(--color-primary)">
      <rect x="9.5" y="7.2" width="2.7" height="7.3" rx="1.35" />
      <rect x="13.1" y="5" width="2.7" height="10.2" rx="1.35" />
      <circle cx="10.85" cy="5.4" r="1.05" />
      <circle cx="14.45" cy="3.45" r="1.05" />
    </g>
    <rect x="16.7" y="6.8" width="2.7" height="6.7" rx="1.35" fill="var(--performance-brand-accent)" />
    <text class="stage-figure__brand" x="23" y="13.4">创梦绩效</text>
    <text
      v-for="item in navigation" v-show="scene !== 'workbench' || item.key !== 'overview'" :key="item.key"
      :x="item.x" y="13.4" class="stage-figure__small" :class="{ 'stage-figure__link': scene === item.key }"
    >{{ item.label }}</text>
    <rect x="309.01" y="5.03" width="96.1" height="12.47" rx="2" fill="none" stroke="var(--perf-n-300)" stroke-width=".4" />
    <g stroke="var(--color-text-placeholder)" fill="none" stroke-linecap="round" stroke-width=".5">
      <circle cx="316" cy="10.8" r="1.7" />
      <path d="m317.2 12 1.3 1.3" />
    </g>
    <text x="321" y="13.2" class="stage-figure__meta">搜索</text>
    <g stroke="var(--color-text-tertiary)" fill="none" stroke-linejoin="round" stroke-width=".55">
      <path d="m415.6 8.5 2.5-1.1 2.5 1.1v3.6l-2.5 1.2-2.5-1.2z" />
      <circle cx="418.1" cy="10.55" r="1" />
      <rect x="427.5" y="8.5" width="6" height="4.8" rx=".8" />
      <path d="M429.5 8.5v-1h2v1m-4 2.2h6" />
    </g>
    <circle cx="446" cy="11.1" r="4.3" fill="var(--perf-n-200)" />

    <rect x="12.87" y="32.17" width="80" height="11.25" rx="2" :fill="skeletonFill" />
    <component :is="scenes[scene]" :configured="configured" :skeleton-fill="skeletonFill" />
  </svg>
</template>

<script lang="ts">
export type StageHelpScene = 'workbench' | 'review' | 'overview'
</script>

<script setup lang="ts">
import { useId } from 'vue'
import PerformanceCycleStageOverviewFigure from './PerformanceCycleStageOverviewFigure.vue'
import PerformanceCycleStageReviewFigure from './PerformanceCycleStageReviewFigure.vue'
import PerformanceCycleStageWorkbenchFigure from './PerformanceCycleStageWorkbenchFigure.vue'

const { scene, configured } = defineProps<{ scene: StageHelpScene; configured: boolean }>()
const skeletonId = `cycle-stage-skeleton-${useId()}`
const skeletonFill = `url(#${skeletonId})`
const viewBoxes = { workbench: '0 0 460 308', review: '0 0 460 309', overview: '0 0 460 309' }
const navigation = [
  { key: 'workbench', x: 68, label: '首页' },
  { key: 'review', x: 93.5, label: '绩效评估' },
  { key: 'overview', x: 132, label: '绩效项目管理' },
]
const scenes = {
  workbench: PerformanceCycleStageWorkbenchFigure,
  review: PerformanceCycleStageReviewFigure,
  overview: PerformanceCycleStageOverviewFigure,
}
const descriptions = {
  workbench: ['工作台示意：有两个独立的上级评估待办入口', '工作台示意：两个项目的上级评估合为一个待办入口'],
  review: ['绩效评估示意：左侧列表有两个上级评估环节', '绩效评估示意：左侧列表合为一个上级评估环节，右侧内容不变'],
  overview: ['周期概览示意：两个上级评估进度卡片', '周期概览示意：保留一个上级评估进度卡片，本期未接入'],
}
</script>

<style scoped>
.stage-scene {
  display: block;
  width: min(100%, var(--performance-cycle-stage-figure-width));
  height: auto;
  fill: var(--color-text-primary);
  font: var(--performance-cycle-stage-figure-font-size) var(--font-sans);
}
.stage-scene :deep(.stage-figure__brand) { font-weight: var(--font-weight-semibold); }
.stage-scene :deep(.stage-figure__small) { font-size: var(--performance-cycle-stage-figure-small-size); }
.stage-scene :deep(.stage-figure__meta) { fill: var(--color-text-tertiary); font-size: var(--performance-cycle-stage-figure-meta-size); }
.stage-scene :deep(.stage-figure__title) { font-size: var(--performance-cycle-stage-figure-title-size); font-weight: var(--font-weight-medium); }
.stage-scene :deep(.stage-figure__rate) { fill: var(--color-primary); font-size: var(--performance-cycle-stage-figure-rate-size); }
.stage-scene :deep(.stage-figure__link) { fill: var(--color-primary); }
</style>
