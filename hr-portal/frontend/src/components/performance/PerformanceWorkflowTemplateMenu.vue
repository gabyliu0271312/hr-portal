<template>
  <UiButton
    ref="trigger" class="template-entry" :disabled="disabled"
    aria-haspopup="menu" :aria-expanded="visible" :aria-controls="visible ? menuId : undefined"
    @mouseenter="openMenu" @mouseleave="scheduleClose" @click="openOnClick"
    @keydown.down.prevent="openByKeyboard" @keydown.esc.stop="closeMenu"
  >
    <template #icon><ReadinfoOutlinedIcon class="template-entry__icon" /></template>
    评估流程模板
  </UiButton>
  <PerformancePopover
    :visible="visible" :anchor="trigger?.$el ?? null" :show-arrow="false" close-on-outside
    width="var(--performance-workflow-menu-width)" gap="var(--spacing-1)"
    align="start" side="bottom" role="dialog" aria-label="选择评估流程模板"
    content-class="workflow-template-menu__content"
    @mouseenter="cancelClose" @mouseleave="scheduleClose" @close="closeMenu"
  >
    <div class="workflow-template-menu__heading">选择评估流程模板</div>
    <div :id="menuId" ref="menu" role="menu" aria-label="选择评估流程模板" @focusout="closeOnBlur" @keydown.esc.stop.prevent="closeAndFocusTrigger">
      <UiButton variant="text" class="workflow-template-menu__option" role="menuitem" tabindex="-1" @click="openConfirmation">
        <template #icon><GroupOutlinedIcon class="workflow-template-menu__icon" /></template>
        360° 评估最佳实践模板
      </UiButton>
    </div>
  </PerformancePopover>
  <PerformanceConfirmDialog
    v-model="confirmationOpen" appearance="workflow-template" confirm-variant="primary" confirm-disabled
    message="使用新模板后，现有评估流程将会被替换，确定使用吗？" cancel-text="取消" confirm-text="确定"
  >
    <template #icon><InfoFilledIcon /></template>
  </PerformanceConfirmDialog>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import GroupOutlinedIcon from './GroupOutlinedIcon.vue'
import InfoFilledIcon from './InfoFilledIcon.vue'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import PerformancePopover from './PerformancePopover.vue'
import ReadinfoOutlinedIcon from './ReadinfoOutlinedIcon.vue'

const props = defineProps<{ disabled?: boolean }>()
const menuId = useId()
const trigger = ref<InstanceType<typeof UiButton> | null>(null)
const menu = ref<HTMLElement | null>(null)
const visible = ref(false)
const confirmationOpen = ref(false)
let closeTimer: ReturnType<typeof setTimeout> | undefined

function cancelClose() { clearTimeout(closeTimer) }
function closeMenu() { cancelClose(); visible.value = false }
function openMenu() {
  if (props.disabled || confirmationOpen.value) return
  cancelClose()
  visible.value = true
}
function scheduleClose() {
  if (!visible.value || menu.value?.contains(document.activeElement)) return
  cancelClose()
  closeTimer = setTimeout(closeMenu, 120)
}
function openByKeyboard() {
  openMenu()
  void nextTick(() => menu.value?.querySelector<HTMLElement>('[role="menuitem"]')?.focus())
}
function openOnClick(event: MouseEvent) {
  if (event.detail === 0) openByKeyboard()
  else openMenu()
}
function closeOnBlur(event: FocusEvent) {
  if (event.relatedTarget instanceof Node && menu.value?.contains(event.relatedTarget)) return
  closeMenu()
}
function closeAndFocusTrigger() {
  closeMenu()
  trigger.value?.$el.focus()
}
function openConfirmation() {
  if (props.disabled) return
  closeAndFocusTrigger()
  confirmationOpen.value = true
}
watch(() => props.disabled, disabled => {
  if (!disabled) return
  closeMenu()
  confirmationOpen.value = false
})
onBeforeUnmount(cancelClose)
</script>

<style scoped>
.template-entry { position: absolute; top: var(--spacing-5); left: var(--spacing-5); border-width: var(--performance-rule-button-border-width); }
.template-entry[aria-expanded='true']:not(:disabled) { background: var(--performance-button-secondary-hover-background); }
.template-entry :deep(.performance-button__content) { gap: var(--spacing-1); }
.template-entry__icon { display: block; width: var(--font-size-md); height: var(--font-size-md); }
:global(.performance-popover__content.workflow-template-menu__content) { padding: var(--performance-workflow-template-menu-padding) 0; border-width: var(--performance-rule-button-border-width); border-radius: var(--radius-md); }
.workflow-template-menu__heading { display: flex; align-items: center; height: var(--performance-workflow-menu-option-height); padding-inline: var(--spacing-4); color: var(--perf-n-600); }
.workflow-template-menu__option { display: flex; justify-content: flex-start; width: calc(100% - 2 * var(--performance-workflow-template-menu-inset)); height: var(--performance-workflow-template-menu-option-height); margin: var(--ui-control-border-width) var(--performance-workflow-template-menu-inset); padding: var(--spacing-1) var(--spacing-2); border: 0; border-radius: var(--radius-sm); color: var(--color-text-primary); }
.workflow-template-menu__option :deep(.performance-button__content) { gap: var(--spacing-2); }
.workflow-template-menu__option:hover:not(:disabled), .workflow-template-menu__option:focus-visible { background: var(--performance-menu-item-hover-background); }
.workflow-template-menu__icon { display: block; width: var(--performance-workflow-template-menu-icon-width); height: var(--performance-popover-line-height); }
</style>
