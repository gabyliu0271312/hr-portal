<template>
  <component :is="tag" class="performance-content-option-card" :class="{ 'performance-content-option-card--assessment': assessment }">
    <slot name="input" />
    <slot name="leading" />
    <template v-if="assessment">
      <div class="performance-content-option-card__header" :class="{ 'is-expanded': expanded }">
        <div class="performance-content-option-card__content">
          <slot />
          <slot name="description" />
        </div>
        <slot name="actions" />
      </div>
      <div v-if="expanded" class="performance-content-option-card__details"><slot name="details" /></div>
    </template>
    <template v-else>
      <span class="performance-content-option-card__content"><slot /></span>
      <slot name="actions" />
      <slot name="details" />
    </template>
  </component>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{ tag?: string; variant?: 'default' | 'assessment'; expanded?: boolean }>(), { tag: 'article', variant: 'default' })
const assessment = computed(() => props.variant === 'assessment')
</script>

<style>
.performance-content-option-card {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  min-height: var(--performance-content-option-card-min-height);
  padding: 0 var(--performance-content-option-card-padding-inline);
  box-sizing: border-box;
  border: var(--ui-control-border-width) solid var(--performance-content-option-card-border);
  border-radius: var(--performance-content-option-card-radius);
  background: var(--performance-content-option-card-background);
  gap: var(--performance-content-option-card-gap);
}

.performance-content-option-card__content {
  display: block;
  min-width: 0;
}

.performance-content-option-card__content > :first-child {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.performance-content-option-card__details {
  grid-column: 2 / -1;
}

.performance-content-option-card--assessment {
  grid-template-columns: var(--performance-checkbox-size) minmax(0, 1fr);
  align-items: start;
  min-height: 0;
  column-gap: var(--spacing-4);
  row-gap: 0;
  border-radius: var(--radius-lg);
}

.performance-content-option-card--assessment:hover {
  border-color: var(--perf-b-500);
}

.performance-content-option-card__header {
  grid-column: 2;
  grid-row: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-3);
  padding-block: var(--spacing-3);
}

.performance-content-option-card__header.is-expanded {
  border-block-end: var(--ui-control-border-width) dashed var(--color-border);
}

.performance-content-option-card--assessment > .performance-content-option-card__details {
  padding-block: var(--spacing-4);
  min-width: 0;
}
</style>
