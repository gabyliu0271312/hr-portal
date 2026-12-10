<template>
  <div ref="root" class="performance-select-shell" :class="{ 'is-open': open, 'performance-select-shell--tag-round': tagShape === 'round', 'performance-select-shell--auto-height': autoHeight, 'performance-select-shell--input-fill': inputFill && selectedItems.length > 0, 'performance-select-shell--selection-focus': selectionFocus, 'performance-select-shell--preserve-tag': preserveTag }" @focusout="onFocusOut" @keydown="emit('keydown', $event)">
    <div class="performance-select-shell__selector ui-field-state" :class="[$attrs.class, { 'has-value': selectedItems.length, 'is-open': open, disabled, 'disabled-white': disabledSurface === 'white', 'is-plain': selectionStyle === 'plain', 'has-search-prefix': searchPrefix }]" :aria-disabled="disabled || undefined" :aria-invalid="$attrs['aria-invalid'] === true || $attrs['aria-invalid'] === 'true' ? 'true' : undefined" @click="openMenu">
      <span v-if="searchPrefix" class="performance-select-shell__search-icon" aria-hidden="true">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M16.473 17.887A9.46 9.46 0 0 1 10.5 20a9.5 9.5 0 1 1 9.5-9.5 9.46 9.46 0 0 1-2.113 5.973l3.773 3.773a.996.996 0 0 1-.007 1.407.996.996 0 0 1-1.407.007l-3.773-3.773ZM18 10.5a7.5 7.5 0 1 0-15 0 7.5 7.5 0 0 0 15 0Z" fill="currentColor" /></svg>
      </span>
      <div ref="content" class="performance-select-shell__content">
        <span v-if="!selectedItems.length && !query && !hasCompositionText" class="performance-select-shell__placeholder">{{ placeholder }}</span>
        <PerformanceSelectTag v-for="item in visibleItems" v-show="(!query && !hasCompositionText) || !hideSelectedOnQuery" :key="item.value" :label="item.label" :title="preserveTag ? item.label : undefined" :show-avatar="item.showAvatar" v-bind="personAvatarProps(item)" :closable="tagClosable && selectionStyle !== 'plain'" :stop-click="!inputFill" :disabled="disabled || lockedValues.includes(item.value)" @remove="removeValue(item.value)" />
        <ElPopover v-if="overflowItems.length" placement="top" trigger="hover" :width="'auto'" :show-after="0" :hide-after="100" :teleported="true" :popper-style="{ zIndex: 'calc(var(--performance-popover-z-index) + 1)' }" popper-class="performance-select-overflow-popper">
          <template #reference><button class="performance-select-shell__overflow-count" type="button" :aria-label="`${ariaLabel}还有${overflowItems.length}项`" @click.stop>+{{ overflowItems.length }}</button></template>
          <div class="performance-select-shell__overflow-items" :aria-label="`${ariaLabel}已选隐藏项`" @pointerdown.stop>
            <PerformanceSelectTag v-for="item in overflowItems" :key="item.value" :label="item.label" :show-avatar="item.showAvatar" v-bind="personAvatarProps(item)" :disabled="disabled || lockedValues.includes(item.value)" @remove="removeValue(item.value, false)" />
          </div>
        </ElPopover>
        <input ref="searchInput" v-model="query" class="performance-select-shell__input" type="search" role="combobox" autocomplete="off" :disabled="disabled" :readonly="selectionStyle === 'plain'" :aria-label="ariaLabel" :aria-invalid="$attrs['aria-invalid'] === true || $attrs['aria-invalid'] === 'true' ? 'true' : undefined" :aria-expanded="open" :aria-autocomplete="listboxId ? 'list' : undefined" :aria-controls="open ? listboxId : undefined" :aria-activedescendant="open && listboxId ? activeOptionId : undefined" :placeholder="selectedItems.length || hasCompositionText ? undefined : placeholder" :style="inputFill ? undefined : { width: query ? `${Math.max(6, query.length * 14)}px` : '6px' }"
          @focus="onInputFocus"
          @blur="hasCompositionText = false"
          @compositionupdate="hasCompositionText = Boolean($event.data)"
          @input="onCompositionInput"
          @compositionend="hasCompositionText = false"
          @keydown.esc="onInputEscape"
        />
      </div>
      <button v-if="clearable && selectedItems.length && selectionStyle !== 'plain'" class="performance-select-shell__clear" type="button" :disabled="disabled || lockedValues.length > 0" :aria-label="clearLabel" @click.stop="clearAll">
        <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="currentColor" /><path d="m8 8 8 8M16 8l-8 8" stroke="white" stroke-width="2" /></svg>
      </button>
      <DownBoldOutlinedIcon v-if="!hideArrow" :size="12" class="performance-select-shell__arrow" />
    </div>
    <div ref="measureRoot" class="performance-select-shell__measure" aria-hidden="true" inert>
      <span v-for="item in selectedItems" :key="item.value" class="performance-select-shell__measure-tag"><PerformanceSelectTag :label="item.label" :show-avatar="item.showAvatar" v-bind="personAvatarProps(item)" :closable="selectionStyle !== 'plain'" measuring /></span>
      <span v-for="count in selectedItems.length" :key="`count-${count}`" class="performance-select-shell__overflow-count">+{{ count }}</span>
    </div>
    <Teleport to="body" :disabled="inlinePopup">
      <div v-if="open" ref="popup" class="performance-select-shell__popup" :style="{ height: popupHeightStyle, maxHeight: `${popupMaxHeight}px`, ...popupStyle }">
        <div class="performance-select-shell__dialog" :role="listboxId ? undefined : 'dialog'" :aria-label="listboxId ? undefined : popupLabel" @focusout="!inlinePopup && onFocusOut($event)" @keydown="onPopupKeydown"><slot :query="query" :close="close" :focus="focusSearch" /></div>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { personAvatarProps, type PersonAvatarFields } from '@/components/ui/personAvatar'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElPopover } from 'element-plus'
import DownBoldOutlinedIcon from './DownBoldOutlinedIcon.vue'
import PerformanceSelectTag from './PerformanceSelectTag.vue'

defineOptions({ inheritAttrs: false })
export type PerformanceSelectItem = PersonAvatarFields & { value: string; label: string; showAvatar?: boolean }
const props = withDefaults(defineProps<{
  modelValue: string[]
  selectedItems?: PerformanceSelectItem[]
  placeholder?: string
  ariaLabel?: string
  popupLabel?: string
  listboxId?: string
  activeOptionId?: string
  clearLabel?: string
  clearable?: boolean
  popupHeight?: number | 'auto'
  popupWidth?: number
  popupMaxHeight?: number
  /** 可见标签上限（0=按宽度自适应，与飞书多选一致；>0 可强制折叠） */
  maxVisibleTags?: number
  /** 多选时按内容换行展示全部标签（筛选弹窗多选状态实测行为） */
  autoHeight?: boolean
  selectionStyle?: 'tags' | 'plain'
  /** 已选标签形态：员工多选使用 round（REA 实测胶囊 chip） */
  tagShape?: 'default' | 'round'
  openOnFocus?: boolean
  /** 远程搜索模式：仅当输入搜索词后才打开弹层（REA 员工选择器 active 态不弹层） */
  openOnSearch?: boolean
  hideArrow?: boolean
  disabledSurface?: 'muted' | 'white'
  disabled?: boolean
  lockedValues?: string[]
  /** 前置放大镜（搜索成员 combobox，REA 实采：左内距 35 + 图标 16 偏移 13，色 placeholder） */
  searchPrefix?: boolean
  /** 是否在标签上渲染单个移除 ×（单选用飞书行为：仅右侧整体清除，标签无 ×） */
  tagClosable?: boolean
  /** 单选 combobox：已选后输入框占剩余宽度（飞书实测 688 宽，光标可见可点） */
  inputFill?: boolean
  /** 单选 combobox：开始输入时隐藏已选值（飞书实测输入即切换为搜索态，清空后恢复） */
  hideSelectedOnQuery?: boolean
  preserveTag?: boolean
  inlinePopup?: boolean
}>(), {
  selectedItems: () => [], placeholder: '请选择', ariaLabel: '选择器', popupLabel: '选项', clearLabel: '清空已选',
  clearable: true,
  popupHeight: 'auto', popupWidth: undefined, popupMaxHeight: 320, maxVisibleTags: 0, autoHeight: false, selectionStyle: 'tags', tagShape: 'default', openOnFocus: true, openOnSearch: false, hideArrow: false, disabledSurface: 'muted', disabled: false, lockedValues: () => [], searchPrefix: false, tagClosable: true, inputFill: false, hideSelectedOnQuery: false,
})
const emit = defineEmits<{ 'update:modelValue': [value: string[]]; 'update:query': [value: string]; open: []; close: []; keydown: [event: KeyboardEvent] }>()
const root = ref<HTMLElement | null>(null)
const content = ref<HTMLElement | null>(null)
const measureRoot = ref<HTMLElement | null>(null)
const popup = ref<HTMLElement | null>(null)
const searchInput = ref<HTMLInputElement | null>(null)
const open = ref(false)
const selectionFocus = ref(false)
let restoringFocus = false
let popupObserver: ResizeObserver | undefined
const visibleCount = ref(props.selectedItems.length)
const query = defineModel<string>('query', { default: '' })
const hasCompositionText = ref(false)
const popupStyle = ref<Record<string, string>>({ visibility: 'hidden' })
const popupHeightStyle = computed(() => props.popupHeight === 'auto' ? 'auto' : `${props.popupHeight}px`)
const visibleItems = computed(() => props.selectedItems.slice(0, props.selectionStyle === 'plain' ? 1 : visibleCount.value))
const overflowItems = computed(() => props.selectionStyle === 'plain' ? [] : props.selectedItems.slice(visibleCount.value))

function measureVisibleItems() {
  if (props.autoHeight || props.inputFill || props.preserveTag) { visibleCount.value = props.selectedItems.length; return }
  const width = content.value?.getBoundingClientRect().width
  const limit = props.maxVisibleTags > 0 ? props.maxVisibleTags : Number.POSITIVE_INFINITY
  if (!width || props.selectionStyle === 'plain') { visibleCount.value = Math.min(props.selectedItems.length, limit); return }
  if (props.maxVisibleTags > 0 && props.selectedItems.length <= limit) { visibleCount.value = props.selectedItems.length; return }
  const tags = Array.from(measureRoot.value?.querySelectorAll<HTMLElement>('.performance-select-shell__measure-tag') || [])
  const counters = Array.from(measureRoot.value?.querySelectorAll<HTMLElement>('.performance-select-shell__overflow-count') || [])
  const available = width - (searchInput.value?.getBoundingClientRect().width || 6)
  const widths = tags.map(tag => tag.getBoundingClientRect().width)
  if (widths.reduce((sum, width) => sum + width, 0) <= available) { visibleCount.value = Math.min(tags.length, limit); return }
  let used = 0
  let count = 0
  for (; count < tags.length; count += 1) {
    const next = used + widths[count]
    const remaining = tags.length - count - 1
    const counter = counters[remaining - 1]
    const reserve = remaining && counter ? counter.getBoundingClientRect().width + (Number.parseFloat(getComputedStyle(counter).marginRight) || 0) : 0
    if (next + reserve > available) break
    used = next
  }
  visibleCount.value = Math.min(count, limit)
}
function updatePosition() {
  if (!open.value || !root.value) return
  const box = root.value.getBoundingClientRect()
  const style = getComputedStyle(root.value)
  const gap = Number.parseFloat(style.getPropertyValue('--performance-select-popup-gap')) || 4
  const margin = Number.parseFloat(style.getPropertyValue('--performance-select-popup-viewport-margin')) || 8
  const viewport = window.visualViewport
  const topEdge = (viewport?.offsetTop ?? 0) + margin
  const bottomEdge = (viewport?.offsetTop ?? 0) + (viewport?.height ?? window.innerHeight) - margin
  const leftEdge = (viewport?.offsetLeft ?? 0) + margin
  const viewportWidth = viewport?.width ?? window.innerWidth
  const below = Math.max(0, bottomEdge - box.bottom - gap)
  const above = Math.max(0, box.top - gap - topEdge)
  const popupContentHeight = props.popupHeight === 'auto' ? Math.min(props.popupMaxHeight, popup.value?.getBoundingClientRect().height || props.popupMaxHeight) : props.popupHeight
  const opensBelow = popupContentHeight <= below || below >= above
  const maxHeight = Math.min(props.popupMaxHeight, opensBelow ? below : above)
  const top = opensBelow ? Math.max(topEdge, box.bottom + gap) : Math.max(topEdge, box.top - Math.min(popupContentHeight, maxHeight) - gap)
  const width = Math.min(props.popupWidth ?? box.width, Math.max(0, viewportWidth - margin * 2))
  const left = Math.max(leftEdge, Math.min(box.left, leftEdge + viewportWidth - width - margin * 2))
  popupStyle.value = { position: 'fixed', top: `${top}px`, left: `${left}px`, width: `${width}px`, maxHeight: `${maxHeight}px`, visibility: 'visible' }
}
function openMenu() {
  if (props.disabled || open.value) return
  // 远程搜索模式：无搜索词不打开弹层（REA 员工选择器 active 态无面板，输入后才弹），
  // 但聚焦输入框并触发 open（供外部加载选项，如项目管理员 picker 依赖 @open 加载）
  if (props.openOnSearch && !query.value.trim()) { emit('open'); focusSearch(); return }
  open.value = true
  popupStyle.value = { visibility: 'hidden' }
  emit('open')
  void nextTick(() => { measureVisibleItems(); updatePosition(); focusSearch() })
}
function onInputEscape(event: KeyboardEvent) {
  if (event.isComposing) { event.stopPropagation(); return }
  if (!open.value && props.inlinePopup) return
  event.stopPropagation()
  if (open.value) event.preventDefault()
  close()
}
function onPopupKeydown(event: KeyboardEvent) {
  if ((props.inlinePopup || props.listboxId) && event.key === 'Escape') {
    event.stopPropagation()
    if (event.isComposing) return
    event.preventDefault()
    close()
  } else if (!props.inlinePopup) emit('keydown', event)
}
function clearQuery() { query.value = '' }
function close(restoreFocus = true, fromSelection = false) {
  if (!open.value) return
  open.value = false
  clearQuery()
  emit('close')
  popupStyle.value = { visibility: 'hidden' }
  if (fromSelection && props.inputFill && props.openOnSearch) {
    selectionFocus.value = false
    void nextTick(() => searchInput.value?.blur())
    return
  }
  if (restoreFocus) {
    selectionFocus.value = fromSelection
    restoringFocus = true
    void nextTick(() => { searchInput.value?.focus(); restoringFocus = false })
  }
}
function onCompositionInput(event: Event) {
  if ((event as InputEvent).isComposing) hasCompositionText.value = Boolean((event.target as HTMLInputElement).value)
}
function onInputFocus() {
  if (!restoringFocus) selectionFocus.value = false
  if (props.openOnFocus && !restoringFocus) openMenu()
}
function focusSearch(immediate = false) {
  if (immediate) searchInput.value?.focus()
  else void nextTick(() => searchInput.value?.focus())
}
defineExpose({ openMenu, close, clearQuery, focusSearch, isOpen: open })
function removeValue(value: string, focus = true) {
  if (props.disabled || props.lockedValues.includes(value)) return
  emit('update:modelValue', props.modelValue.filter(item => item !== value))
  if (focus) focusSearch()
}
function clearAll() { if (!props.disabled && !props.lockedValues.length) { emit('update:modelValue', []); focusSearch() } }
function onOutside(event: PointerEvent) {
  const target = event.target
  if (!(target instanceof Node) || root.value?.contains(target) || popup.value?.contains(target)) return
  close(false)
}
function onFocusOut(event: FocusEvent) {
  if (!props.listboxId || !open.value) return
  const target = event.relatedTarget
  if (target instanceof Node && (root.value?.contains(target) || popup.value?.contains(target))) return
  close(false)
}
function onViewportChange() { if (open.value) updatePosition() }
watch([() => props.selectedItems, () => props.selectionStyle, query], () => { visibleCount.value = props.selectedItems.length; void nextTick(measureVisibleItems) }, { deep: true })
watch(query, value => {
  // 远程搜索模式：输入关键词才弹层（REA 员工选择器）
  if (!props.openOnSearch) return
  if (value.trim() && !open.value && !props.disabled) openMenu()
  else if (!value.trim() && open.value) close()
})
watch(popup, element => {
  popupObserver?.disconnect()
  if (element && typeof ResizeObserver !== 'undefined') {
    popupObserver = new ResizeObserver(updatePosition)
    popupObserver.observe(element)
  }
}, { flush: 'post' })
watch(() => props.popupWidth, () => { if (open.value) void nextTick(updatePosition) })
watch(() => props.maxVisibleTags, () => { void nextTick(measureVisibleItems) })
watch(() => props.disabled, disabled => { if (disabled) close() })
onMounted(() => {
  void nextTick(measureVisibleItems)
  document.addEventListener('pointerdown', onOutside)
  window.addEventListener('resize', onViewportChange)
  window.addEventListener('scroll', onViewportChange, true)
  window.visualViewport?.addEventListener('resize', onViewportChange)
  window.visualViewport?.addEventListener('scroll', onViewportChange)
})
onBeforeUnmount(() => {
  popupObserver?.disconnect()
  document.removeEventListener('pointerdown', onOutside)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onViewportChange, true)
  window.visualViewport?.removeEventListener('resize', onViewportChange)
  window.visualViewport?.removeEventListener('scroll', onViewportChange)
})
</script>

<style scoped>
.performance-select-shell { position: relative; width: 100%; min-width: 0; }
.performance-select-shell__selector { position: relative; display: flex; align-items: center; overflow: hidden; width: 100%; height: var(--performance-select-height); padding: var(--ui-control-border-width) var(--performance-select-padding-x); box-sizing: border-box; border-radius: var(--performance-control-radius); font: 400 var(--font-size-md)/var(--input-line-height) var(--font-sans); }
.performance-select-shell__selector:not(.disabled) { background: var(--color-bg-card); color: var(--color-text-primary); cursor: text; }
.performance-select-shell__selector.has-value { padding-left: var(--performance-select-padding-value-left); }
.performance-select-shell--auto-height .performance-select-shell__selector { height: auto; min-height: var(--performance-select-height); max-height: var(--performance-select-multiple-max-height); overflow: hidden auto; }
.performance-select-shell--auto-height .performance-select-shell__content { flex-wrap: wrap; height: auto; min-height: var(--performance-select-content-height); align-items: flex-start; overflow: visible; }
.performance-select-shell--auto-height .performance-select-shell__input { height: var(--performance-select-content-height); }
.performance-select-shell__selector.is-plain:not(.disabled) { cursor: pointer; }
.performance-select-shell__selector.is-plain.has-value { padding-left: var(--performance-select-padding-x); }
.performance-select-shell__selector.is-plain :deep(.performance-select-shell__tag) { flex-shrink: 1; margin: 0; padding: 0; background: transparent; }
.performance-select-shell__selector.is-plain :deep(.performance-select-shell__tag-content) { max-width: none; }
.performance-select-shell__selector.is-plain .performance-select-shell__input { position: absolute; inset: 0; width: 100% !important; color: transparent; caret-color: transparent; cursor: pointer; }
.performance-select-shell__selector.disabled .performance-select-shell__input { cursor: not-allowed; }
.performance-select-shell__selector.is-plain .performance-select-shell__placeholder { position: relative; pointer-events: none; }
.performance-select-shell__selector.is-plain .performance-select-shell__input::placeholder { color: transparent; }
.performance-select-shell__selector.disabled.disabled-white { background: var(--color-bg-card); color: var(--color-text-primary); }
.performance-select-shell__selector.has-search-prefix { padding-left: var(--performance-select-search-prefix-padding-left); }
.performance-select-shell__search-icon { position: absolute; left: var(--performance-select-search-prefix-icon-left); top: 50%; display: flex; width: var(--icon-size); height: var(--icon-size); transform: translateY(-50%); color: var(--color-text-placeholder); pointer-events: none; }
.performance-select-shell__search-icon svg { width: var(--icon-size); height: var(--icon-size); }
.performance-select-shell__content { position: relative; display: flex; overflow: hidden; min-width: 0; flex: 1; flex-wrap: nowrap; align-items: center; height: var(--performance-select-content-height); }
.performance-select-shell__placeholder { overflow: hidden; min-width: 0; max-width: 100%; color: var(--ui-field-placeholder-text); line-height: var(--performance-select-content-height); text-overflow: ellipsis; white-space: nowrap; }
.performance-select-shell__selector.disabled:not(.disabled-white) .performance-select-shell__placeholder { color: inherit; }
.performance-select-shell__overflow-count { display: inline-flex; align-items: center; height: var(--performance-select-tag-height); flex: 0 0 auto; margin: 2px var(--performance-select-tag-gap) 2px 0; padding: 0 var(--performance-select-tag-padding-x); border: 0; border-radius: var(--performance-select-tag-radius); background: var(--performance-select-tag-background); color: var(--performance-select-tag-text); font: inherit; white-space: nowrap; cursor: pointer; }
.performance-select-shell--tag-round :deep(.performance-select-shell__tag) { padding-right: var(--performance-select-tag-round-padding-right); padding-left: var(--performance-select-tag-round-padding-left); border-radius: var(--performance-select-tag-round-radius); }
.performance-select-shell--tag-round :deep(.performance-select-shell__tag-avatar) { width: var(--performance-select-tag-round-avatar-size); height: var(--performance-select-tag-round-avatar-size); flex-basis: var(--performance-select-tag-round-avatar-size); }
.performance-select-shell--tag-round .performance-select-shell__overflow-count { border-radius: var(--performance-select-tag-round-radius); }
.performance-select-shell__input { height: var(--performance-select-content-height); min-width: 6px; max-width: 100%; flex-shrink: 0; margin: 0; padding: 0; border: 0; outline: 0; background: transparent; color: inherit; font: inherit; cursor: text; }
/* 偏差①（修正）：单选 combobox 输入框绝对覆盖整个 content，起点与已选同 x → 光标在最前（飞书实测）
   失焦 pointer-events:none（已选 tag 可被悬停/点击）；聚焦 pointer-events:auto（输入框拦截覆盖区） */
.performance-select-shell--input-fill .performance-select-shell__input { position: absolute; inset: 0; width: 100% !important; pointer-events: none; }
.performance-select-shell--input-fill .performance-select-shell__selector:focus-within .performance-select-shell__input { pointer-events: auto; }
/* 蒙版：主动聚焦时已选 tag 半透明；选择后自动回焦保持正常（飞书选择完成态无蒙版） */
.performance-select-shell--input-fill:not(.performance-select-shell--selection-focus) .performance-select-shell__selector:focus-within :deep(.performance-select-shell__tag) { opacity: 0.5; }
/* 聚焦抑制 tag hover 变暗（输入框已覆盖拦截，冗余兜底） */
.performance-select-shell--input-fill .performance-select-shell__selector:focus-within :deep(.performance-select-shell__tag:hover) { background: var(--performance-select-tag-background); }
.performance-select-shell--preserve-tag :deep(.performance-select-shell__tag) { flex-shrink: 1; max-inline-size: 65%; }
.performance-select-shell--preserve-tag .performance-select-shell__input { flex: 1; min-inline-size: 0; }
.performance-select-shell__input::-webkit-search-cancel-button { display: none; }
.performance-select-shell__placeholder ~ .performance-select-shell__input::placeholder { color: transparent; }
.performance-select-shell__selector:not(.has-value) .performance-select-shell__input { position: absolute; inset: 0; width: 100% !important; }
.performance-select-shell__clear { position: absolute; right: var(--performance-select-padding-x); display: flex; width: 12px; height: 28px; flex: 0 0 12px; align-items: center; margin-left: var(--spacing-2); padding: 0; border: 0; background: transparent; color: var(--performance-select-icon-color); cursor: pointer; opacity: 0; pointer-events: none; }
.performance-select-shell__clear svg { width: 12px; height: 12px; }
.performance-select-shell__selector:hover .performance-select-shell__clear:not(:disabled), .performance-select-shell__selector:focus-within .performance-select-shell__clear:not(:disabled), .performance-select-shell__clear:focus-visible { opacity: var(--performance-select-clear-visible-opacity); pointer-events: auto; }
.performance-select-shell__clear:hover:not(:disabled) { color: var(--control-focus-border); }
.performance-select-shell__clear:active:not(:disabled) { color: var(--color-primary-active); }
.performance-select-shell:has([aria-autocomplete='list']) .performance-select-shell__clear { justify-content: center; width: var(--spacing-6); right: calc(var(--performance-select-padding-x) - var(--spacing-3) / 2); }
@media (hover: none) {
  .performance-select-shell:has([aria-autocomplete='list']) .performance-select-shell__clear:not(:disabled) { opacity: var(--performance-select-clear-visible-opacity); pointer-events: auto; }
  .performance-select-shell:has([aria-autocomplete='list']) .performance-select-shell__selector:has(.performance-select-shell__clear:not(:disabled)) .performance-select-shell__arrow { visibility: hidden; }
}
.performance-select-shell__selector:where(:hover, :focus-within):has(.performance-select-shell__clear:not(:disabled)) .performance-select-shell__arrow { visibility: hidden; }
.performance-select-shell__arrow { flex: 0 0 12px; margin-left: var(--spacing-2); color: var(--performance-select-icon-color); }
.performance-select-shell__popup { z-index: var(--performance-popover-z-index); display: flex; flex-direction: column; box-sizing: border-box; }
.performance-select-shell__dialog { display: flex; min-width: 0; min-height: 0; flex: 1; flex-direction: column; overflow: hidden; border: var(--performance-popover-border-width) solid var(--performance-popover-border); border-radius: var(--performance-select-popup-radius); outline: 0; background: var(--performance-popover-background); box-shadow: var(--performance-popover-shadow); }
.performance-select-shell__overflow-items { display: flex; flex-wrap: wrap; max-width: min(var(--performance-select-overflow-popup-max-width), calc(100vw - 48px)); }
.performance-select-shell__measure { position: absolute; top: 0; left: 0; display: flex; width: max-content; height: 0; overflow: hidden; visibility: hidden; pointer-events: none; font: 400 var(--font-size-md)/22px var(--font-sans); }
.performance-select-shell__measure-tag { display: inline-flex; }
:global(.performance-select-overflow-popper.el-popover) { min-width: 0; max-width: calc(100vw - 24px); padding: var(--performance-select-overflow-popup-padding); border: var(--performance-popover-border-width) solid var(--performance-popover-border); border-radius: var(--performance-popover-radius); background: var(--performance-popover-background); box-shadow: var(--performance-popover-shadow); }
</style>
