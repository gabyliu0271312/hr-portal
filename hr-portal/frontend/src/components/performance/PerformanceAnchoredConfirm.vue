<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceWarningFilledIcon from './PerformanceWarningFilledIcon.vue'

const props = defineProps<{ anchor: HTMLElement | null; title: string }>()
const emit = defineEmits<{ cancel: []; confirm: [] }>()
const actions = ref<HTMLElement | null>(null)

watch(() => props.anchor, async (anchor) => {
  if (!anchor) return
  await nextTick()
  actions.value?.querySelector('button')?.focus()
})
function cancel() {
  props.anchor?.focus()
  emit('cancel')
}
</script>

<template>
  <PerformancePopover
    :visible="Boolean(anchor)"
    :anchor="anchor"
    role="dialog"
    :aria-label="title"
    name="performance-anchored-confirm"
    content-class="anchored-confirm-content"
    width="var(--performance-assessment-content-confirm-width)"
    side="prefer-bottom"
    gap="--performance-popover-arrow-height"
    close-on-outside
    @close="cancel"
  >
    <div class="anchored-confirm-body">
      <PerformanceWarningFilledIcon class="anchored-confirm-icon" inline />
      <p class="anchored-confirm-title">{{ title }}</p>
    </div>
    <div ref="actions" class="anchored-confirm-actions">
      <UiButton size="small" @click="cancel">取消</UiButton>
      <UiButton size="small" variant="primary" @click="emit('confirm')">删除</UiButton>
    </div>
  </PerformancePopover>
</template>

<style scoped>
:global(.performance-anchored-confirm > .anchored-confirm-content) { padding: var(--spacing-5) var(--spacing-6); box-shadow: var(--performance-cycle-stage-adjust-menu-shadow); }
.anchored-confirm-body { display: grid; grid-template-columns: var(--spacing-6) minmax(0, 1fr); }
.anchored-confirm-body .anchored-confirm-icon { align-self: start; margin-top: calc((var(--performance-popover-line-height) - var(--performance-prompt-icon-size)) / 2); color: var(--performance-dialog-warning-icon); }
.anchored-confirm-title { margin: 0; font-weight: var(--font-weight-medium); }
.anchored-confirm-actions { display: flex; justify-content: flex-end; gap: var(--spacing-3); margin-top: var(--spacing-4); }
.anchored-confirm-actions :deep(.performance-button) { min-width: var(--performance-assessment-content-confirm-action-width); padding-inline: var(--spacing-1); font-size: var(--font-size-xs); }
</style>
