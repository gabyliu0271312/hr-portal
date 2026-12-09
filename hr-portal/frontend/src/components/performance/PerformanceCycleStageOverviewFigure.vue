<template>
  <g>
    <rect y="48" width="93" height="15" fill="var(--performance-cycle-stage-figure-selected)" />
    <rect y="48" width="1.55" height="15" fill="var(--color-primary)" />
    <text x="13.29" y="58.7">周期概览</text>
    <rect v-for="y in [67, 85, 103]" :key="y" x="13" :y="y" width="80" height="12" rx="1.2" :fill="skeletonFill" />

    <text class="stage-figure__title" x="104.34" y="40.88">周期概览</text>
    <text
      v-for="(tab, index) in tabs" :key="tab.label" :x="tab.x" y="58.4"
      :class="{ 'stage-figure__link': index === 0 }"
    >{{ tab.label }}</text>
    <path d="M104 66.5h346" stroke="var(--perf-n-300)" stroke-width=".45" />
    <path d="M104 66.5h14" stroke="var(--color-primary)" stroke-width="1" />
    <rect x="103" y="72" width="348" height="259" fill="var(--color-surface-card)" />

    <g v-for="cell in grid" :key="cell.index" class="stage-figure__overview-cell" :transform="`translate(${cell.x} ${cell.y})`">
      <g v-if="rates[cell.index]" class="stage-figure__overview-card">
        <rect width="100.67" height="45" rx="1.1" fill="var(--color-surface-card)" stroke="var(--perf-n-300)" stroke-width=".5" />
        <text x="6.67" y="13.7">上级评估</text>
        <text class="stage-figure__small stage-figure__link" x="96.2" y="13.7" text-anchor="end">去催办</text>
        <text class="stage-figure__rate" x="6.67" y="27.6">{{ rates[cell.index] }}</text>
        <rect x="6.33" y="34" width="80" height="4" rx="2" :fill="skeletonFill" />
      </g>
      <rect v-else width="100.67" height="45" :fill="skeletonFill" />
    </g>
  </g>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ configured: boolean; skeletonFill: string }>()
const tabs = [
  { x: 104.34, label: '总览' }, { x: 131, label: '成员列表' },
  { x: 173, label: '矩阵分析' }, { x: 215, label: '统计报表' },
]
const columns = [115, 227.67, 340.33]
const rows = [84, 142, 200]
const grid = rows.flatMap((y, row) => columns.map((x, col) => ({ x, y, index: row * columns.length + col })))
const rates = computed<Partial<Record<number, string>>>(() => props.configured ? { 4: '23.2%' } : { 3: '23.2%', 4: '32.2%' })
</script>
