<template>
  <UiButton class="manage-reviewers-button" variant="text" aria-haspopup="dialog">
    <svg class="manage-reviewers-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M15.5 6.5a5 5 0 1 0-10.002.002A5 5 0 0 0 15.5 6.5Zm-5 3a3.001 3.001 0 0 1 0-6 3.001 3.001 0 0 1 0 6ZM4 19c0-.346.045-.68.125-1 .445-1.725 2.01-3 3.875-3h3.025a.5.5 0 0 0 .5-.5v-1a.5.5 0 0 0-.5-.5H8a6 6 0 0 0-6 6v2c0 .552.45 1 1 1h8.025a.5.5 0 0 0 .5-.5v-1a.5.5 0 0 0-.5-.5H4v-1Zm10.011 1.669a5.254 5.254 0 0 1-1.071-2.039l.646-.889a1.08 1.08 0 0 0 0-1.274L13 15.662a5.259 5.259 0 0 1 1.253-2.096l.928.101a1.083 1.083 0 0 0 1.11-.642l.378-.863a5.163 5.163 0 0 1 2.435-.034l.393.897a1.082 1.082 0 0 0 1.11.643l1.042-.114a5.258 5.258 0 0 1 1.226 1.989l-.672.924a1.083 1.083 0 0 0 0 1.274l.736 1.014a5.254 5.254 0 0 1-1.047 1.927l-1.285-.141a1.083 1.083 0 0 0-1.11.642l-.534 1.219c-.711.14-1.444.13-2.15-.03l-.522-1.189a1.082 1.082 0 0 0-1.11-.642l-1.17.128Zm3.928-1.319a2.1 2.1 0 1 0 0-4.2 2.1 2.1 0 0 0 0 4.2Z" fill="currentColor" /></svg>
    管理评估人
  </UiButton>
</template>

<script setup lang="ts">
import UiButton from '../ui/UiButton.vue'
</script>

<style scoped>
.manage-reviewers-button.performance-button { flex: none; height: auto; padding: var(--performance-evaluate-ratio-action-padding-y) var(--spacing-1); border: 0; }
.manage-reviewers-button :deep(.performance-button__content) { gap: var(--spacing-1); }
.manage-reviewers-icon { width: var(--performance-evaluate-ratio-action-icon-size); height: var(--performance-evaluate-ratio-action-icon-size); }
</style>
