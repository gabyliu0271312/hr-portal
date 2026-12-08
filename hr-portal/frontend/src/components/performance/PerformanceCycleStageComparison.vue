<template>
  <div class="stage-comparison">
    <div v-for="example in examples" :key="example.title" class="stage-comparison__column">
      <div class="stage-comparison__cell">
        <h4>{{ titlePrefix ? `${titlePrefix} - ${example.title}` : example.title }}</h4>
        <p v-if="example.description">{{ example.description }}</p>
      </div>
      <div class="stage-comparison__cell">
        <PerformanceCycleStageScene :scene="scene" :configured="example.configured" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import PerformanceCycleStageScene, { type StageHelpScene } from './PerformanceCycleStageScene.vue'

const props = defineProps<{
  scene: StageHelpScene
  titlePrefix?: string
  beforeDescription?: string
  afterDescription?: string
}>()

const examples = computed(() => [
  { title: '未配置周期环节', configured: false, description: props.beforeDescription },
  { title: '已配置周期环节', configured: true, description: props.afterDescription },
])
</script>

<style scoped>
.stage-comparison {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--performance-cycle-stage-comparison-column-min)), 1fr));
  gap: var(--ui-control-border-width);
  padding: var(--ui-control-border-width);
  background: var(--perf-n-300);
  font-size: var(--font-size-xs);
  line-height: var(--performance-cycle-stage-comparison-line-height);
}
.stage-comparison__column { display: grid; grid-row: span 2; grid-template-rows: subgrid; }
.stage-comparison__cell { min-width: 0; padding: var(--spacing-3); background: var(--color-surface-card); }
.stage-comparison h4 { margin: 0; font-weight: var(--font-weight-semibold); }
.stage-comparison p { margin: var(--spacing-1) 0 0; }
</style>
