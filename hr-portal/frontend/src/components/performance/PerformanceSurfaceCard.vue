<template>
  <div class="surface-card" :class="{ 'surface-card--embedded': embedded, 'surface-card--workbench': variant === 'workbench', 'surface-card--framed': framed && !embedded }">
    <PerformanceSectionCardHeader v-if="title" :title="title">
      <slot name="header-extra" />
    </PerformanceSectionCardHeader>
    <slot />
  </div>
</template>

<script setup lang="ts">
import PerformanceSectionCardHeader from './PerformanceSectionCardHeader.vue'

defineProps<{
  title?: string
  embedded?: boolean
  framed?: boolean
  variant?: 'workbench'
}>()
</script>

<style scoped>
.surface-card { display: flex; flex: 1; min-width: 0; min-height: 0; flex-direction: column; box-sizing: border-box; padding: var(--spacing-5); border-radius: var(--radius-lg); background: var(--performance-content-surface-background); box-shadow: var(--shadow-dialog); font-size: var(--font-size-md); line-height: var(--line-height-base); color: var(--color-text-primary); }
.surface-card--workbench { border-radius: var(--performance-workbench-card-radius); }
.surface-card--framed { padding: calc(var(--spacing-5) + var(--performance-workbench-hairline)); }
.surface-card.surface-card--embedded { padding: 0; border-radius: 0; background: transparent; box-shadow: none; }
</style>
