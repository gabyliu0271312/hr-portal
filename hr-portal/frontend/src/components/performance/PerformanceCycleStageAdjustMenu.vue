<template>
  <ElPopover v-model:visible="open" :disabled="disabled" :trigger="['hover', 'click']" :trigger-keys="[]"
    placement="bottom-start" :fallback-placements="['top-start']" :offset="4" :hide-after="120"
    :persistent="false" :show-arrow="false" width="var(--performance-cycle-stage-adjust-menu-width)" :popper-style="menuStyle" :popper-options="viewportPosition" role="menu"
    @after-enter="focusMain">
    <template #reference>
      <UiButton ref="trigger" variant="text" class="stage-adjust-trigger" :disabled="disabled" :aria-label="label"
        aria-haspopup="menu" :aria-expanded="open" @keydown.down.stop.prevent="openByKeyboard" @keydown.up.stop.prevent="openByKeyboard"
        @keydown.enter.stop.prevent="openByKeyboard" @keydown.space.stop.prevent="openByKeyboard">调整环节</UiButton>
    </template>
    <div ref="mainMenu" role="group" aria-label="调整环节" @keydown="navigate" @keydown.esc.stop.prevent="close(true)">
      <ElPopover v-if="targets.length" v-model:visible="transferring" trigger="hover" :trigger-keys="[]"
        placement="right-start" :fallback-placements="['left-start']" :offset="0" :hide-after="120" :teleported="false"
        :persistent="false" :show-arrow="false" width="var(--performance-cycle-stage-adjust-menu-width)" :popper-style="menuStyle" role="menu"
        @after-enter="focusTransfer">
        <template #reference>
          <UiButton ref="transfer" variant="text" class="stage-adjust-option" role="menuitem" tabindex="-1"
            aria-haspopup="menu" :aria-expanded="transferring" @click="openTransfer" @keydown.right.stop.prevent="openTransfer"
          ><ArrowRight aria-hidden="true" />转移至</UiButton>
        </template>
        <div ref="transferMenu" role="group" aria-label="转移至" @keydown="navigate"
          @keydown.left.stop.prevent="closeTransfer" @keydown.esc.stop.prevent="closeTransfer">
          <UiButton v-for="target in targets" :key="target.id" variant="text" class="stage-adjust-option"
            role="menuitem" tabindex="-1" :title="target.name" @click="move(target.id)">{{ target.name || '未命名环节' }}</UiButton>
        </div>
      </ElPopover>
      <ElTooltip v-else content="暂无同类型的环节" placement="right" :trigger="['hover', 'focus']" :trigger-keys="[]" :show-after="0" :popper-options="viewportPosition">
        <UiButton variant="text" class="stage-adjust-option" role="menuitem" tabindex="-1" aria-disabled="true"
        ><ArrowRight aria-hidden="true" />转移至</UiButton>
      </ElTooltip>
      <UiButton variant="text" class="stage-adjust-option" role="menuitem" tabindex="-1" :aria-disabled="!canSplit || undefined" @click="canSplit && move()">设为新环节</UiButton>
    </div>
  </ElPopover>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { ElPopover, ElTooltip } from 'element-plus'
import { ArrowRight } from '@element-plus/icons-vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{ label: string; disabled: boolean; canSplit: boolean; targets: { id: string; name: string }[] }>()
const emit = defineEmits<{ move: [targetId?: string] }>()
const viewportPosition = { strategy: 'fixed' } as const
const menuStyle = {
  padding: 'var(--spacing-2) 0',
  borderRadius: 'var(--radius-lg)',
  borderColor: 'var(--perf-n-300)',
  boxShadow: 'var(--performance-cycle-stage-adjust-menu-shadow)',
  minWidth: '0',
}
const open = ref(false)
const transferring = ref(false)
const trigger = ref<InstanceType<typeof UiButton>>()
const transfer = ref<InstanceType<typeof UiButton>>()
const mainMenu = ref<HTMLElement>()
const transferMenu = ref<HTMLElement>()
let keyboardMain = false
let keyboardTransfer = false

function options(menu?: HTMLElement) {
  return [...(menu?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])].filter(item => item.closest('[role="group"]') === menu)
}
function focusMain() { if (keyboardMain && mainMenu.value) { keyboardMain = false; options(mainMenu.value)[0]?.focus() } }
function focusTransfer() { if (keyboardTransfer && transferMenu.value) { keyboardTransfer = false; options(transferMenu.value)[0]?.focus() } }
function openByKeyboard() {
  if (props.disabled) return
  keyboardMain = true
  open.value = true
  void nextTick(focusMain)
}
function openTransfer() {
  keyboardTransfer = true
  transferring.value = true
  void nextTick(focusTransfer)
}
function closeTransfer() {
  keyboardTransfer = false
  transferring.value = false
  transfer.value?.$el.focus()
}
function close(restoreFocus = false) {
  keyboardMain = keyboardTransfer = false
  transferring.value = open.value = false
  if (restoreFocus) trigger.value?.$el.focus()
}
function navigate(event: KeyboardEvent) {
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  const items = options(event.currentTarget as HTMLElement)
  if (!items.length) return
  const index = items.findIndex(item => item === document.activeElement)
  event.preventDefault()
  event.stopPropagation()
  items[event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
}
function move(targetId?: string) {
  if (props.disabled) return
  close()
  emit('move', targetId)
}
watch(open, value => { if (!value) close() })
watch(() => props.disabled, disabled => { if (disabled) close() })
</script>

<style scoped>
.stage-adjust-trigger { height: calc(var(--performance-popover-line-height) + var(--spacing-1)); padding: 0 var(--spacing-1); border: 0; }
.stage-adjust-trigger[aria-expanded="true"] { background: var(--performance-button-text-hover-background); }
.stage-adjust-option { display: flex; width: 100%; height: var(--performance-control-height); justify-content: flex-start; padding: 0 var(--spacing-3); border: 0; border-radius: 0; color: var(--perf-n-900); }
.stage-adjust-option :deep(.performance-button__content) { display: block; width: 100%; overflow: hidden; text-overflow: ellipsis; text-align: start; }
.stage-adjust-option svg { float: inline-end; width: var(--performance-icon-size); height: var(--performance-icon-size); margin-block: calc((var(--performance-popover-line-height) - var(--performance-icon-size)) / 2); }
.stage-adjust-option[aria-disabled="true"] { color: var(--performance-button-link-disabled-color); cursor: default; }
.stage-adjust-option:hover, .stage-adjust-option:focus-visible { background: var(--performance-menu-item-hover-background); }
.stage-adjust-option[aria-disabled="true"]:hover { background: transparent; }
</style>
