<template>
  <UiButton
    variant="link"
    class="calibration-adjusters__trigger"
    :aria-label="`${adjusters.length} 人同时校准此员工，查看校准人`"
    :aria-describedby="anchor ? panelId : undefined"
    @mouseenter="open"
    @mouseleave="scheduleClose"
    @focus="focus"
    @blur="blur"
    @click="open"
    @keydown.esc="escape"
  >{{ adjusters.length }}</UiButton>
  <PerformancePopover
    :id="panelId"
    :visible="!!anchor"
    :anchor="anchor"
    width="auto"
    side="bottom"
    align="start"
    :show-arrow="false"
    close-on-outside
    content-class="calibration-adjusters__panel"
    @mouseenter="cancelClose"
    @mouseleave="scheduleClose"
    @close="close"
  >
    <ul class="calibration-adjusters__list">
      <li v-for="person in adjusters" :key="person.adjuster_id" class="calibration-adjusters__row">
        <div class="calibration-adjusters__heading">
          <PerformanceMemberIdentity :display-name="person.display_name" :show-avatar="false" />
          <span class="calibration-adjusters__status" :class="{ 'is-completed': person.adjust_finished }">{{ person.adjust_finished ? '已校准' : '待校准' }}</span>
        </div>
        <div v-if="person.adjust_finished && person.finished_time" class="calibration-adjusters__date">{{ formatDisplayDateTime(person.finished_time, '') }}</div>
      </li>
    </ul>
  </PerformancePopover>
</template>

<script setup lang="ts">
import { onBeforeUnmount, shallowRef, useId } from 'vue'
import type { PerformanceCalibrationAdjuster } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import UiButton from '../../ui/UiButton.vue'
import PerformanceMemberIdentity from '../PerformanceMemberIdentity.vue'
import PerformancePopover from '../PerformancePopover.vue'

defineProps<{ adjusters: PerformanceCalibrationAdjuster[] }>()
const panelId = useId()
const anchor = shallowRef<HTMLElement | null>(null)
let focused = false
let timer: ReturnType<typeof setTimeout> | undefined

function cancelClose() { clearTimeout(timer) }
function close() { cancelClose(); anchor.value = null }
function open(event: Event) {
  cancelClose()
  if (event.currentTarget instanceof HTMLElement) anchor.value = event.currentTarget
}
function focus(event: FocusEvent) { focused = true; open(event) }
function blur() { focused = false; close() }
function scheduleClose() {
  cancelClose()
  if (!anchor.value || focused) return
  const delay = Number.parseFloat(getComputedStyle(anchor.value).getPropertyValue('--performance-member-hover-close-delay'))
  timer = setTimeout(close, delay)
}
function escape(event: KeyboardEvent) {
  if (!anchor.value) return
  event.stopPropagation()
  close()
}
onBeforeUnmount(cancelClose)
</script>

<style scoped>
.calibration-adjusters__trigger { font: inherit; }
:global(.calibration-adjusters__panel) {
  --performance-popover-padding-y: var(--performance-calibration-adjuster-list-padding-block);
  --performance-popover-padding-x: 0;
  --performance-popover-border-width: 0;
  --performance-popover-radius: var(--performance-menu-radius);
}
.calibration-adjusters__list { list-style: none; margin: 0; padding: 0; }
.calibration-adjusters__row { padding: var(--spacing-1) var(--performance-menu-item-padding-inline); }
.calibration-adjusters__heading { display: flex; align-items: baseline; gap: var(--spacing-1); }
.calibration-adjusters__heading :deep(.member-identity) { min-inline-size: 0; }
.calibration-adjusters__status {
  flex: none;
  color: var(--performance-calibration-adjuster-status-pending);
  font-size: var(--font-size-xs);
  line-height: var(--performance-menu-item-line-height);
}
.calibration-adjusters__status.is-completed { color: var(--performance-calibration-adjuster-status-completed); }
.calibration-adjusters__date {
  color: var(--color-text-placeholder);
  font-size: var(--font-size-xs);
  line-height: var(--performance-calibration-adjuster-date-line-height);
}
</style>
