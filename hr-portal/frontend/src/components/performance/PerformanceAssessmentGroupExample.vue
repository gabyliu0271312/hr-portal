<script setup lang="ts">
import { ref, useId } from 'vue'
import groupExample from '@/assets/performance-assessment-group-example.zh-CN.gif'
import UiButton from '../ui/UiButton.vue'
import PerformancePopover from './PerformancePopover.vue'

const anchor = ref<HTMLElement | null>(null)
const visible = ref(false)
const panelId = useId()

function closeWithEscape(event: KeyboardEvent) {
  if (!visible.value) return
  event.stopPropagation()
  visible.value = false
}
</script>

<template>
  <span ref="anchor" class="assessment-group-example">
    <UiButton
      variant="link"
      aria-haspopup="dialog"
      :aria-expanded="visible"
      :aria-controls="visible ? panelId : undefined"
      @click="visible = !visible"
      @keydown.esc="closeWithEscape"
    >查看示例</UiButton>
  </span>
  <PerformancePopover
    :id="panelId"
    :visible="visible"
    :anchor="anchor"
    role="dialog"
    aria-label="项目中使用分组圈人"
    side="left"
    side-min-width="var(--performance-popover-width)"
    width="var(--performance-assessment-group-example-width)"
    close-on-outside
    @close="visible = false"
  >
    <img
      class="assessment-group-example__image"
      :src="groupExample"
      alt="在模板中为各组配置评估内容。设置分组后，在配置项目时按分组选定被评估人范围。"
    />
  </PerformancePopover>
</template>

<style scoped>
.assessment-group-example { display: inline-flex; }
.assessment-group-example__image {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: auto var(--performance-assessment-group-example-aspect-ratio);
  margin-block-start: var(--spacing-2);
}
</style>
