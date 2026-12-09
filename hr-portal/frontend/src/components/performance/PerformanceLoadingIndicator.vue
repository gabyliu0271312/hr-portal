<template>
  <div class="performance-loading" :class="{ 'performance-loading--page': page }" role="progressbar" :aria-label="label">
    <div class="performance-loading__ring" aria-hidden="true">
      <svg width="100%" height="100%" viewBox="0 0 100 100">
        <circle cx="50" cy="50" r="35" fill="none" stroke="currentColor" stroke-width="11" stroke-linecap="round" stroke-miterlimit="10" />
      </svg>
    </div>
  </div>
</template>

<script setup lang="ts">
defineProps<{ label: string; page?: boolean }>()
</script>

<style scoped>
.performance-loading { display: grid; min-block-size: var(--performance-loading-size); place-items: center; background: var(--color-bg-card); }
.performance-loading--page { flex: 1; min-block-size: 100%; }
.performance-loading__ring { display: flex; inline-size: var(--performance-loading-size); block-size: var(--performance-loading-size); color: var(--performance-loading-color); animation: performance-loading-rotate 1.2s linear infinite; }
.performance-loading__ring circle { stroke-dasharray: 55 220; stroke-dashoffset: 0; animation: performance-loading-dash 2.5s ease-in-out infinite; }
@keyframes performance-loading-rotate { to { transform: rotate(1turn); } }
@keyframes performance-loading-dash {
  0% { stroke-dasharray: 1 220; stroke-dashoffset: 0; }
  50% { stroke-dasharray: 150 220; stroke-dashoffset: -68; }
  100% { stroke-dasharray: 150 220; stroke-dashoffset: -218; }
}
@media (prefers-reduced-motion: reduce) {
  .performance-loading__ring, .performance-loading__ring circle { animation: none; }
  .performance-loading__ring circle { stroke-dasharray: 150 220; }
}
</style>
