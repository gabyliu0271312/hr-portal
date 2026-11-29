<template>
  <span class="feature-example-popover">
    <span
      ref="anchor"
      class="feature-example-popover__trigger"
      tabindex="0"
      :style="{ marginLeft: gap }"
      :aria-expanded="visible ? 'true' : 'false'"
      @mouseenter="scheduleOpen"
      @mouseleave="scheduleClose"
      @focusin="scheduleOpen"
      @focusout="close"
    >查看功能示例</span>
    <PerformancePopover
      v-if="image"
      :visible="visible"
      :anchor="anchor"
      role="dialog"
      aria-label="功能示例"
      content-class="feature-example-popover__content"
      @mouseenter="keepOpen"
      @mouseleave="scheduleClose"
      @close="close"
    >
      <h3 class="feature-example-popover__title">示例</h3>
      <img class="feature-example-popover__image" :src="image" alt="功能示例" />
    </PerformancePopover>
  </span>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import PerformancePopover from './PerformancePopover.vue'

const props = withDefaults(defineProps<{
  image: string
  gap?: number | string
}>(), { gap: 'var(--spacing-2)' })

const anchor = ref<HTMLElement | null>(null)
const visible = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null
let closeTimer: ReturnType<typeof setTimeout> | null = null

function keepOpen() { if (closeTimer !== null) clearTimeout(closeTimer); closeTimer = null }
function scheduleClose() {
  if (timer !== null) clearTimeout(timer)
  timer = null
  keepOpen()
  if (visible.value) closeTimer = setTimeout(close, 124)
}
function scheduleOpen() {
  keepOpen()
  if (timer !== null) clearTimeout(timer)
  timer = setTimeout(() => { visible.value = true; timer = null }, 124)
}
function close() {
  keepOpen()
  if (timer !== null) clearTimeout(timer)
  timer = null
  visible.value = false
}
onBeforeUnmount(close)
</script>

<style scoped>
.feature-example-popover { display: inline; }
.feature-example-popover__trigger { color: var(--perf-b-500); cursor: pointer; }
.feature-example-popover__title { margin: 0 0 var(--spacing-2); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-popover-line-height); color: var(--performance-heading-color); }
.feature-example-popover__image { display: block; width: var(--performance-example-image-width); height: var(--performance-example-image-height); }
/* 白卡 500px 宽（wrapper 420px 居中锚定触发文本，内容向右溢出）——与飞书实测一致 */
:global(.feature-example-popover__content) { width: var(--performance-example-popover-width); overflow: visible; }
</style>
