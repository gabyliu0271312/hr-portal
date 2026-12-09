<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceWarningFilledIcon from './PerformanceWarningFilledIcon.vue'

const props = defineProps<{ anchor: HTMLElement | null; title: string; variant?: 'role-authorization'; description?: string; pending?: boolean; error?: string }>()
const emit = defineEmits<{ cancel: []; confirm: [] }>()
const actions = ref<HTMLElement | null>(null)

watch(() => props.anchor, async (anchor) => {
  if (!anchor) return
  await nextTick()
  actions.value?.querySelector('button')?.focus()
})
function cancel() {
  if (props.pending) return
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
    :width="variant ? 'var(--performance-role-authorization-confirm-width)' : 'var(--performance-assessment-content-confirm-width)'"
    :side="variant ? 'auto' : 'prefer-bottom'"
    :gap="variant ? '--performance-role-authorization-confirm-anchor-gap' : '--performance-popover-arrow-height'"
    close-on-outside
    @close="cancel"
  >
    <div class="anchored-confirm-body">
      <PerformanceWarningFilledIcon class="anchored-confirm-icon" inline />
      <div v-if="variant">
        <p class="anchored-confirm-title">{{ title }}</p>
        <p v-if="description" class="anchored-confirm-description">{{ description }}</p>
        <p v-if="error" class="anchored-confirm-error" role="alert">{{ error }}</p>
      </div>
      <p v-else class="anchored-confirm-title">{{ title }}</p>
    </div>
    <div ref="actions" class="anchored-confirm-actions" :class="{ 'is-role-authorization': variant }">
      <UiButton size="small" :disabled="pending" @click="cancel">取消</UiButton>
      <UiButton size="small" :variant="variant ? 'outline-danger' : 'primary'" :loading="pending" @click="emit('confirm')">删除</UiButton>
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
.anchored-confirm-description, .anchored-confirm-error { margin: 0; }
.anchored-confirm-title + .anchored-confirm-description { margin-block-start: var(--spacing-1); }
.anchored-confirm-error { color: var(--performance-field-error-color); }
.anchored-confirm-actions.is-role-authorization :deep(.performance-button) {
  min-width: var(--performance-role-authorization-confirm-action-width);
  padding: calc(var(--spacing-1) - var(--ui-control-border-width)) calc(var(--spacing-2) - var(--ui-control-border-width));
  line-height: var(--spacing-5);
}
</style>
