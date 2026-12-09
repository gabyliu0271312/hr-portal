<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import UiFixedActionBar from './UiFixedActionBar.vue'
import UiPageHeader from './UiPageHeader.vue'

const props = withDefaults(defineProps<{
  title: string
  modal?: boolean
  showFooter?: boolean
  submitting?: boolean
  contentScroll?: 'page' | 'inner'
}>(), {
  showFooter: true,
  submitting: false,
  contentScroll: 'page',
})

const emit = defineEmits<{
  back: []
  submit: []
  preview: []
  cancel: []
}>()
const panel = ref<HTMLElement>()
let previousFocus: HTMLElement | null = null
function keepFocus(event: FocusEvent) {
  if (panel.value && event.target instanceof Node && !panel.value.contains(event.target)) panel.value.focus()
}
onMounted(() => {
  if (!props.modal) return
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  panel.value?.focus()
  document.addEventListener('focusin', keepFocus)
})
onBeforeUnmount(() => {
  if (!props.modal) return
  document.removeEventListener('focusin', keepFocus)
  const fallback = panel.value?.parentElement
  void nextTick(() => (previousFocus?.isConnected ? previousFocus : fallback)?.focus())
})
function onKeydown(event: KeyboardEvent) {
  if (!props.modal || !panel.value || event.defaultPrevented || event.isComposing) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    emit('back')
  }
  if (event.key !== 'Tab') return
  const controls = [...panel.value.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]')]
    .filter(node => node.tabIndex >= 0 && node.getClientRects().length && getComputedStyle(node).visibility !== 'hidden')
  const first = controls[0], last = controls[controls.length - 1]
  const active = document.activeElement
  if (!first || active === panel.value || (!event.shiftKey && active === last) || (event.shiftKey && active === first)) {
    event.preventDefault()
    const next = event.shiftKey ? last : first
    if (next) next.focus()
    else panel.value.focus()
  }
}
</script>

<template>
  <div ref="panel" class="full-screen-modal" :role="modal ? 'dialog' : undefined" :aria-modal="modal || undefined" :tabindex="modal ? -1 : undefined" @keydown="onKeydown">
    <UiPageHeader :title="title" @back="emit('back')">
      <template #subtitle><slot name="subtitle" /></template>
      <template #actions><slot name="actions" /></template>
    </UiPageHeader>

    <main class="full-screen-modal-content" :class="{ 'full-screen-modal-content--inner': contentScroll === 'inner' }">
      <slot />
    </main>

    <UiFixedActionBar v-if="showFooter" :submitting="submitting" @submit="emit('submit')" @preview="emit('preview')" @cancel="emit('cancel')">
      <template v-if="$slots.footer" #default><slot name="footer" /></template>
    </UiFixedActionBar>
  </div>
</template>

<style scoped>
.full-screen-modal {
  position: fixed;
  inset: 0;
  z-index: var(--z-index-drawer);
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100vh;
  padding-top: var(--layout-topbar-height);
  box-sizing: border-box;
  overflow: clip;
  background: var(--ui-fullscreen-background);
  color: var(--color-text-primary);
  font-family: var(--font-sans);
}
.full-screen-modal-content {
  min-width: auto;
  min-height: 0;
  display: flex;
  flex: 1 1 auto;
  overflow: auto;
  padding-bottom: var(--performance-fullscreen-content-bottom-space);
  box-sizing: border-box;
  background: var(--ui-fullscreen-background);
}
.full-screen-modal-content--inner {
  min-width: 0;
  overflow: hidden;
  padding-bottom: 0;
}
</style>

