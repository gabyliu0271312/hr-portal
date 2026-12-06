<script setup lang="ts">
import { isAxiosError, isCancel } from 'axios'
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { ProjectMemberWorkbookKind } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformanceExportIcon from './PerformanceExportIcon.vue'
import PerformancePopover from './PerformancePopover.vue'

const props = defineProps<{
  cycleId?: number
  disabled?: boolean
  loadWorkbook: (kind: ProjectMemberWorkbookKind, signal: AbortSignal) => Promise<{ blob: Blob; disposition?: string }>
}>()
const options = [
  { kind: 'members', label: '导出成员列表' },
  { kind: 'assessment', label: '导出绩效评估详情' },
  { kind: 'changes', label: '导出绩效结果变更详情' },
] as const

const trigger = ref<HTMLElement | null>(null)
const menu = ref<HTMLElement | null>(null)
const opened = ref(false)
const error = ref('')
const request = shallowRef<AbortController>()
const unavailable = computed(() => props.disabled || Boolean(request.value))
let leaveTimer: number | undefined
let restoringFocus = false

function open() {
  window.clearTimeout(leaveTimer)
  if (!unavailable.value && !restoringFocus) opened.value = true
}
function focusTrigger() {
  restoringFocus = true
  trigger.value?.querySelector('button')?.focus()
  restoringFocus = false
}
function close(restoreFocus = false) {
  window.clearTimeout(leaveTimer)
  opened.value = false
  if (restoreFocus) focusTrigger()
}
function containsFocus(target: EventTarget | null) {
  return target instanceof Node && (trigger.value?.contains(target) || menu.value?.contains(target))
}
function onMouseLeave() {
  window.clearTimeout(leaveTimer)
  leaveTimer = window.setTimeout(() => {
    if (!containsFocus(document.activeElement)) close()
  }, 150)
}
function onFocusOut(event: FocusEvent) {
  if (!containsFocus(event.relatedTarget)) close()
}
function menuItems() {
  return Array.from(menu.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])
}
function focusOption(last = false) {
  open()
  void nextTick(() => menuItems().at(last ? -1 : 0)?.focus())
}
function onTriggerKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && opened.value) {
    event.stopPropagation()
    close()
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    focusOption(event.key === 'ArrowUp')
  }
}
function onMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' || event.key === 'Tab') {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation() }
    close(true)
    return
  }
  const items = menuItems()
  const index = items.indexOf(document.activeElement as HTMLButtonElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
    : event.key === 'ArrowDown' ? (index + 1) % items.length
    : event.key === 'ArrowUp' ? (index - 1 + items.length) % items.length : -1
  if (next < 0) return
  event.preventDefault()
  items[next]?.focus()
}

function filename(disposition: string | undefined, fallback: string) {
  let name = disposition?.match(/(?:^|;)\s*filename\s*=\s*(?:"([^"]*)"|([^;]+))/i)?.slice(1).find(Boolean)
  const encoded = disposition?.match(/(?:^|;)\s*filename\*\s*=\s*UTF-8'[^']*'([^;]+)/i)?.[1]
  if (encoded) {
    try { name = decodeURIComponent(encoded.trim()) } catch {}
  }
  const base = (name?.trim() || fallback).replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_')
  return /\.xlsx$/i.test(base) ? base : `${base}.xlsx`
}
async function download(option: typeof options[number]) {
  if (unavailable.value) return
  const hadMenuFocus = menu.value?.contains(document.activeElement)
  close()
  error.value = ''
  const active = new AbortController()
  request.value = active
  try {
    const { blob, disposition } = await props.loadWorkbook(option.kind, active.signal)
    if (active.signal.aborted) return
    const link = document.createElement('a')
    const url = URL.createObjectURL(blob)
    try {
      link.href = url
      link.download = filename(disposition, `${option.label.slice(2)}_${props.cycleId}`)
      document.body.append(link)
      link.click()
    } finally {
      link.remove()
      URL.revokeObjectURL(url)
    }
  } catch (cause) {
    if (active.signal.aborted || isCancel(cause)) return
    error.value = isAxiosError(cause) && cause.response?.status === 403 ? '无权限导出该工作簿' : '导出失败，请稍后重试'
  } finally {
    if (!active.signal.aborted) {
      request.value = undefined
      if (hadMenuFocus) void nextTick(() => { if (document.activeElement === document.body) focusTrigger() })
    }
  }
}
watch(unavailable, value => { if (value) close() })
onBeforeUnmount(() => { window.clearTimeout(leaveTimer); request.value?.abort() })
</script>

<template>
  <p v-if="error" class="member-export-error" role="alert">{{ error }}</p>
  <span ref="trigger" class="member-export-trigger" @mouseenter="open" @mouseleave="onMouseLeave" @focusout="onFocusOut">
    <UiButton aria-label="导出" aria-haspopup="menu" :aria-expanded="opened" :disabled="disabled" :loading="Boolean(request)" @focus="open" @click="focusOption()" @keydown="onTriggerKeydown">
      <PerformanceExportIcon /><span>导出</span>
    </UiButton>
  </span>
  <PerformancePopover :visible="opened" :anchor="trigger" width="auto" gap="var(--performance-menu-gap)" align="end" side="bottom" :show-arrow="false" close-on-outside role="dialog" name="member-export-popover" aria-label="导出" @close="close()" @mouseenter="open" @mouseleave="onMouseLeave">
    <div ref="menu" class="member-export-options" role="menu" aria-label="导出选项" @focusout="onFocusOut" @keydown="onMenuKeydown">
      <UiButton v-for="option in options" :key="option.kind" class="member-export-option" variant="text" role="menuitem" tabindex="-1" @click="download(option)">{{ option.label }}</UiButton>
    </div>
  </PerformancePopover>
</template>

<style scoped>
.member-export-trigger { display: inline-flex; }
.member-export-trigger svg { width: var(--font-size-md); height: var(--font-size-md); margin-right: var(--spacing-1); }
.member-export-trigger :deep([aria-expanded='true']) { background: var(--performance-button-secondary-hover-background); }
:global(.member-export-popover) { --performance-popover-padding-x: var(--spacing-1); --performance-popover-padding-y: var(--spacing-1); --performance-popover-radius: var(--performance-menu-radius); }
.member-export-options { display: grid; }
.member-export-option.performance-button { width: 100%; height: var(--performance-menu-item-height); justify-content: flex-start; padding-inline: var(--performance-menu-item-padding-inline); border-radius: var(--performance-menu-item-radius); color: var(--color-text-primary); }
.member-export-option.performance-button:hover, .member-export-option.performance-button:focus-visible { background: var(--performance-button-secondary-hover-background); }
.member-export-error { align-self: center; margin: 0; color: var(--color-danger); }
</style>
