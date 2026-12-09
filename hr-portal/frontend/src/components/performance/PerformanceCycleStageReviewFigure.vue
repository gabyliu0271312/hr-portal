<template>
  <g>
    <path d="M14 59v-1.2c0-1.4 5.2-1.4 5.2 0V59zm2.6-3.2a1.3 1.3 0 1 1 0-2.6 1.3 1.3 0 0 1 0 2.6Z" fill="none" stroke="var(--color-text-primary)" stroke-width=".55" />
    <text x="26.06" y="58.8">我的绩效</text>
    <rect v-for="y in [65, 77, 89, 120]" :key="y" x="13" :y="y" width="80" height="8" rx="1.2" :fill="skeletonFill" />
    <path d="m13.5 109.2 3.2-1.75 3.2 1.75-3.2 1.8zm0 1.6 3.2 1.8 3.2-1.8m-6.4 1.55 3.2 1.8 3.2-1.8" fill="none" stroke="var(--color-text-primary)" stroke-width=".5" stroke-linejoin="round" />
    <text x="26.06" y="113.9">我团队的绩效</text>
    <rect y="131" width="93" height="15" fill="var(--performance-cycle-stage-figure-selected)" />
    <rect y="131" width="1.55" height="15" fill="var(--color-primary)" />
    <text class="stage-figure__small stage-figure__review-stage" x="13.34" y="141.5">上级评估</text>
    <text v-if="!configured" class="stage-figure__small stage-figure__review-stage" x="13.34" y="157">上级评估</text>
    <rect v-for="y in [150, 162, 174]" :key="y" x="13" :y="y + (configured ? 0 : 13)" width="80" height="8" rx="1.2" :fill="skeletonFill" />
    <g :transform="`translate(0 ${configured ? 0 : 16})`">
      <rect x="13.75" y="189.45" width="5.4" height="6.2" rx="1" fill="none" stroke="var(--color-text-primary)" stroke-width=".55" />
      <path d="M15.3 191.9h2.3m-2.3 1.45h2.3m-2-4.45h1.7v1.2h-1.7z" fill="none" stroke="var(--color-text-primary)" stroke-width=".5" stroke-linecap="round" />
      <text x="26.03" y="196">给他人的评估</text>
      <rect x="13" y="202" width="80" height="8" rx="1.2" :fill="skeletonFill" />
    </g>

    <g class="stage-figure__review-content">
      <text class="stage-figure__title" x="104.42" y="40.84">上级评估</text>
      <rect x="105" y="49" width="348" height="259" fill="var(--color-surface-card)" />
      <rect x="147" y="70.58" width="155.79" height="9.35" :fill="skeletonFill" />
      <rect x="147" y="91.93" width="264.84" height="9.35" :fill="skeletonFill" />
      <g v-for="y in [113.27, 165.42, 217.57, 269.72]" :key="y" :transform="`translate(147 ${y})`" :fill="skeletonFill">
        <rect width="93.47" height="8.57" rx=".7" />
        <rect y="14.57" width="264.84" height="7.79" rx=".7" />
        <rect y="28.36" width="264.84" height="7.79" rx=".7" />
      </g>
    </g>
  </g>
</template>

<script setup lang="ts">
defineProps<{ configured: boolean; skeletonFill: string }>()
</script>
