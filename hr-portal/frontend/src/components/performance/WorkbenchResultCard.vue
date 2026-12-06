<template>
  <PerformanceSurfaceCard framed class="result-card">
    <span class="result-icon performance-workbench-icon-tile" aria-hidden="true"><WorkbenchOutlinedIcon kind="result" /></span>
    <div class="result-copy">
      <strong>{{ projectName ? `${projectName} · 查看绩效结果` : '查看绩效结果' }}</strong>
      <span>查看你的绩效评估结果，请注意信息保密</span>
    </div>
    <UiButton variant="secondary" @click="$emit('open')">查看</UiButton>
  </PerformanceSurfaceCard>
</template>

<script setup lang="ts">
import WorkbenchOutlinedIcon from './WorkbenchOutlinedIcon.vue'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import UiButton from '@/components/ui/UiButton.vue'

defineProps<{ projectName?: string }>()
defineEmits<{ open: [] }>()
</script>

<style scoped>
.result-card.surface-card { flex-direction: row; align-items: center; gap: var(--spacing-4); margin-bottom: var(--spacing-4); }
.result-copy { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: var(--spacing-1); }
.result-copy strong { font-size: var(--font-size-md); font-weight: var(--font-weight-normal); line-height: var(--performance-button-line-height); }
.result-copy span { color: var(--color-text-tertiary); font-size: var(--font-size-xs); line-height: var(--performance-button-line-height-small); }
</style>
