<template>
  <h3 class="report-secondary-heading performance-report-section-title">
    <span>{{ label }}</span>
    <PerformanceInfoPopover class="performance-report-section-title__icon" :content="info" :preserve-newlines="info?.includes('\n')" :aria-label="`${label}说明`" />
  </h3>
</template>

<script setup lang="ts">
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'

defineProps<{ label: string; info?: string }>()
</script>

<style scoped>
.performance-report-section-title { display: flex; align-items: center; gap: var(--performance-info-icon-gap); height: var(--spacing-8); margin: 0; color: var(--color-text-primary); font-size: var(--font-size-lg); line-height: var(--spacing-6); font-weight: var(--font-weight-medium); }
.performance-report-section-title__icon { flex: 0 0 var(--performance-info-icon-size); color: var(--performance-info-icon-color); }
</style>
