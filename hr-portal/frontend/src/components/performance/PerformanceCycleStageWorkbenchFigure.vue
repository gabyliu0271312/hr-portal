<template>
  <g>
    <rect x="12.87" y="51.47" width="305.59" height="41.82" rx="1.6" fill="var(--color-surface-card)" />
    <rect x="326.5" y="51.87" width="120.63" height="102.94" rx="1.6" fill="var(--color-surface-card)" />
    <rect x="12.87" y="99.72" width="305.59" height="199.44" rx="1.6" fill="var(--color-surface-card)" />

    <path d="M45.75 82h223.36" stroke="var(--perf-n-300)" stroke-width=".5" />
    <g v-for="(state, index) in progress" :key="index" :transform="`translate(${22.52 + index * 55.83} 59.51)`">
      <rect width="45.83" height="7.5" rx="1.25" :fill="skeletonFill" />
      <rect x="6.25" y="10.72" width="33.33" height="6.67" rx="1.25" :fill="skeletonFill" />
      <template v-if="state === 'done'">
        <circle cx="23.23" cy="22.51" r="2.42" fill="var(--performance-status-active)" />
        <path d="m22 22.4 .8 .7 1.65-1.65" fill="none" stroke="var(--color-surface-card)" stroke-linecap="round" stroke-linejoin="round" stroke-width=".55" />
      </template>
      <template v-else-if="state === 'current'">
        <circle cx="23.23" cy="22.51" r="3.05" fill="var(--performance-cycle-stage-figure-selected)" />
        <circle cx="23.23" cy="22.51" r="1.61" fill="var(--color-primary)" />
      </template>
      <circle v-else cx="23.23" cy="22.51" r="1.61" fill="var(--color-border)" />
    </g>
    <circle cx="304" cy="72.2" r="5.05" fill="var(--color-surface-card)" stroke="var(--perf-n-200)" stroke-width=".5" />
    <path d="m303 70.5 1.8 1.7-1.8 1.8" fill="none" stroke="var(--color-text-tertiary)" stroke-linecap="round" stroke-linejoin="round" stroke-width=".5" />

    <circle cx="386.82" cy="73.02" r="11.5" :fill="skeletonFill" />
    <rect x="364.82" y="87.85" width="44" height="10" rx="1.5" :fill="skeletonFill" />
    <rect x="350.82" y="101.07" width="72" height="8" rx="1.5" :fill="skeletonFill" />
    <path d="M336.15 115.6h101" stroke="var(--perf-n-300)" stroke-dasharray="1.2 1.4" stroke-width=".45" />
    <rect x="336.15" y="121.94" width="24" height="7" rx="1.5" :fill="skeletonFill" />
    <rect x="336.15" y="134.94" width="72" height="7" rx="1.5" :fill="skeletonFill" />

    <text class="stage-figure__link" x="22.52" y="115">待完成 1</text>
    <text x="58.51" y="115">已完成 3</text>
    <path d="M22.52 122.24h286.47" stroke="var(--perf-n-300)" stroke-width=".4" />
    <path d="M22.52 122.24h24" stroke="var(--color-primary)" stroke-width="1" />
    <g
      v-for="index in (configured ? 1 : 2)" :key="index" class="stage-figure__task"
      :transform="`translate(0 ${(index - 1) * 30.54})`"
    >
      <rect x="22.52" y="132.24" width="20.55" height="20.55" rx="3" fill="var(--ui-page-background)" />
      <path d="M32.8 137.4c1.1 1.2 2.9 1.6 4.4 2v2.3c0 2.8-2.3 4.7-4.4 5.7-2.2-1-4.4-2.9-4.4-5.7v-2.3c1.5-.4 3.3-.8 4.4-2Z" fill="none" stroke="var(--color-primary)" stroke-width=".5" />
      <path d="m30.9 142.1 1.3 1.3 2.45-2.6" fill="none" stroke="var(--color-primary)" stroke-linecap="round" stroke-width=".5" />
      <text class="stage-figure__title" x="50.93" y="142.2">上级评估</text>
      <text class="stage-figure__meta" x="50.93" y="150.2">截止时间：2021-07-09 下午 10:00</text>
      <path d="M137 146.2v5" stroke="var(--color-text-placeholder)" stroke-width=".35" />
      <text class="stage-figure__meta" x="143.73" y="150.2">待评估：4 人</text>
      <rect x="277.2" y="136.44" width="31.79" height="12.62" rx="1.5" fill="var(--color-surface-card)" stroke="var(--color-primary)" stroke-width=".45" />
      <text class="stage-figure__small stage-figure__link" x="293.1" y="144.85" text-anchor="middle">去完成</text>
    </g>
  </g>
</template>

<script setup lang="ts">
defineProps<{ configured: boolean; skeletonFill: string }>()

const progress = ['done', 'done', 'done', 'current', 'pending']
</script>
