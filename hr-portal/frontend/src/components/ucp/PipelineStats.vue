<script setup lang="ts">
defineProps<{ stats: Record<string, number | string> }>()
</script>

<template>
  <dl class="pipeline-stats">
    <div v-for="(value, label) in stats" :key="label">
      <dt>{{ label }}</dt>
      <dd>{{ value }}</dd>
    </div>
  </dl>
</template>

<style scoped>
.pipeline-stats { display: flex; gap: var(--spacing-4); margin: var(--spacing-4) 0; }
.pipeline-stats div { flex: 1; text-align: center; }
dt { color: var(--color-text-secondary); font-size: var(--font-size-sm); }
dd { margin: var(--spacing-1) 0 0; font-size: var(--font-size-2xl); font-weight: var(--font-weight-semibold); }
</style>
