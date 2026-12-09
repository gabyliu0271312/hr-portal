<template>
  <span class="performance-info-popover-root" :class="{ 'performance-info-popover-root--action': isAction, 'performance-info-popover-root--text': isText, 'performance-info-popover-root--empty': !hasContent }">
    <span ref="anchor" class="performance-info-popover__anchor" :class="{ 'performance-info-popover__anchor--action': isAction, 'invite-info-icon': !isAction && !isText, 'performance-info-popover__anchor--empty': !hasContent }" :tabindex="hasContent ? 0 : -1" :style="isText ? { color: 'inherit' } : { '--performance-info-icon-color': iconColor }" :aria-label="hasContent ? ariaLabel : undefined" :aria-hidden="!hasContent" :aria-describedby="visible ? tooltipId : undefined" @mouseenter="scheduleOpen" @mouseleave="scheduleClose" @focusin="scheduleOpen" @focusout="close">
      <slot><svg width="16" height="16" viewBox="0 0 24 24" fill="none" data-icon="InfoOutlined" aria-hidden="true"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0 2C5.925 23 1 18.075 1 12S5.925 1 12 1s11 4.925 11 11-4.925 11-11 11Zm-1-7.5v-4a1 1 0 1 1 0-2h1.004c.55 0 .998.445.998.996.003 1.668-.002 3.336-.002 5.004h.5a1 1 0 1 1 0 2h-3a1 1 0 1 1 0-2h.5Zm1-7a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" fill="currentColor" /></svg></slot>
    </span>
    <PerformancePopover v-if="hasContent && !superseded" :id="tooltipId" :visible="visible" :anchor="anchor" :fade="fade" :keep-mounted="retainPanel" :aria-hidden="fade && !visible ? true : undefined" :width="width" :max-width="maxWidth" :max-height="imageList.length ? 'var(--performance-popover-max-height)' : undefined" :side="side" :gap="gap" :viewport-margin="viewportMargin" name="performance-info-popover" :class="[panelClass, { 'performance-info-popover--action': isAction, 'performance-info-popover--text': isText, 'performance-info-popover--grouped': groups?.length, 'invite-info-tooltip': !isAction && !isText }]" :style="popoverStyle" content-class="performance-info-popover__content" arrow-class="performance-info-popover__arrow" @close="close" @after-leave="retainPanel = false" @mouseenter="keepOpen(); emit('popover-enter')" @mouseleave="scheduleClose(); emit('popover-leave')">
      <template v-if="groups?.length">
        <section v-for="group in groups" :key="group.title" class="performance-info-popover__group">
          <div class="performance-info-popover__heading">{{ group.title }}</div>
          <div v-for="line in group.lines" :key="line">{{ line }}</div>
        </section>
      </template>
      <template v-else-if="Array.isArray(content)">
        <div v-for="line in content" :key="line" class="performance-info-popover__line invite-info-line"><span class="performance-info-popover__dot invite-info-dot" aria-hidden="true" /><span>{{ line }}</span></div>
      </template>
      <span v-else-if="preserveNewlines" class="performance-info-popover__multiline">{{ content }}</span>
      <div v-else-if="imageList.length && content" :class="imageTitle ? 'performance-info-popover__image-title' : imageInset ? 'performance-info-popover__image-caption' : 'performance-info-popover__image-text'">{{ content }}</div>
      <template v-else-if="content">{{ content }}</template>
      <img v-for="src in imageList" :key="src" class="performance-info-popover__image" :src="src" :style="imageStyle" :alt="imageAlt || ''" />
    </PerformancePopover>
  </span>
</template>

<script setup lang="ts">
import { computed, getCurrentInstance, onBeforeUnmount, ref, watch, type CSSProperties } from 'vue'
import PerformancePopover from './PerformancePopover.vue'

const props = withDefaults(defineProps<{ content?: string | string[]; image?: string | string[]; imageTitle?: boolean; imageFlush?: boolean; imageInset?: boolean; imageAlt?: string; imagePaddingX?: number | string; groups?: Array<{ title: string; lines: string[] }>; delay?: number; width?: number | string; maxWidth?: number | string; variant?: 'info' | 'disabled-action' | 'text'; overflowOnly?: boolean; fade?: boolean; superseded?: boolean; side?: 'auto' | 'bottom' | 'right'; gap?: number | string; viewportMargin?: number; iconColor?: string; ariaLabel?: string; preserveNewlines?: boolean; panelClass?: string }>(), { content: '', delay: 124, width: 420, variant: 'info', overflowOnly: false, side: 'auto', gap: 10, viewportMargin: 16, ariaLabel: '查看说明', preserveNewlines: false, imageFlush: false, imagePaddingX: 0 })
const emit = defineEmits<{ open: []; 'popover-enter': []; 'popover-leave': [] }>()
const tooltipId = `performance-info-popover-${getCurrentInstance()!.uid}`
const isAction = computed(() => props.variant === 'disabled-action')
const isText = computed(() => props.variant === 'text')
const imageList = computed(() => (Array.isArray(props.image) ? props.image : props.image ? [props.image] : []).filter(Boolean))
const imageStyle = computed<CSSProperties | undefined>(() => {
  if (!props.imagePaddingX) return undefined
  const pad = typeof props.imagePaddingX === 'number' ? `${props.imagePaddingX}px` : props.imagePaddingX
  return { width: 'var(--performance-popover-width)', padding: `0 ${pad}`, boxSizing: 'border-box' }
})
const interactive = computed(() => isAction.value || isText.value || imageList.value.length > 0)
const hasContent = computed(() => props.groups?.some(group => group.lines.length) || (Array.isArray(props.content) ? props.content.some(line => line.trim()) : Boolean(props.content.trim())) || imageList.value.length > 0)
const popoverStyle = computed(() => {
  if (isText.value) return { fontFamily: 'var(--performance-popover-text-font-family)' }
  if (props.groups?.length) return { fontFamily: '-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, PingFang SC, Hiragino Sans GB, Microsoft YaHei, sans-serif' }
  if (imageList.value.length && !props.imageTitle && !props.imageInset) return { '--performance-popover-padding-y': props.imageFlush ? '0' : 'var(--spacing-5)', '--performance-popover-padding-x': '0' }
  return undefined
})
const anchor = ref<HTMLElement | null>(null)
const visible = ref(false)
const retainPanel = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null
let closeTimer: ReturnType<typeof setTimeout> | null = null

function keepOpen() { if (closeTimer !== null) clearTimeout(closeTimer); closeTimer = null }
function scheduleClose() {
  if (!interactive.value) return close()
  if (timer !== null) clearTimeout(timer)
  timer = null
  keepOpen()
  if (visible.value) closeTimer = setTimeout(close, 124)
}
function scheduleOpen() {
  if (!hasContent.value) return
  if (props.overflowOnly && (!anchor.value || anchor.value.scrollWidth <= anchor.value.clientWidth)) return
  keepOpen()
  if (timer !== null) clearTimeout(timer)
  timer = null
  if (retainPanel.value) { visible.value = true; return }
  timer = setTimeout(() => {
    timer = null
    emit('open')
    retainPanel.value = props.fade
    visible.value = true
  }, props.delay)
}
function close() {
  keepOpen()
  if (timer !== null) clearTimeout(timer)
  timer = null
  visible.value = false
}
watch(() => props.superseded, superseded => {
  if (!superseded) return
  close()
  retainPanel.value = false
})
onBeforeUnmount(close)
</script>

<style scoped>
.performance-info-popover-root{display:inline-flex;flex:0 0 var(--performance-info-icon-size);width:var(--performance-info-icon-size);height:var(--performance-info-icon-size);vertical-align:middle}.performance-info-popover-root--empty{flex:none;width:auto;height:auto}.performance-info-popover__anchor{display:block;flex:0 0 var(--performance-info-icon-size);width:var(--performance-info-icon-size);height:var(--performance-info-icon-size);color:var(--performance-info-icon-color);line-height:var(--performance-info-icon-size);cursor:default}.performance-info-popover__anchor svg{display:block;width:var(--performance-info-icon-size);height:var(--performance-info-icon-size)}.performance-info-popover__anchor:focus-visible{outline:var(--performance-info-icon-focus-size) solid var(--color-primary-hover);outline-offset:var(--performance-info-icon-focus-size);border-radius:var(--radius-pill)}.performance-info-popover__anchor--empty{cursor:inherit}.performance-info-popover-root:not(.performance-info-popover-root--text):not(.performance-info-popover-root--action) .performance-info-popover__anchor:hover{color:var(--color-primary)}.performance-info-popover__line{display:flex;align-items:flex-start}.performance-info-popover__dot{display:block;flex:0 0 var(--spacing-1);width:var(--spacing-1);height:var(--spacing-1);margin:calc((var(--performance-popover-line-height) - var(--spacing-1)) / 2) var(--spacing-2) 0 0;border-radius:var(--radius-pill);background:var(--color-text-placeholder)}.performance-info-popover__multiline{display:block;white-space:pre-line}
.performance-info-popover__image-text{padding:0 var(--spacing-6) var(--spacing-5);color:var(--performance-text-secondary)}
.performance-info-popover__image-title{margin-bottom:var(--spacing-1);font-weight:var(--font-weight-semibold)}
.performance-info-popover__image-caption{margin-bottom:var(--spacing-4)}
.performance-info-popover__image{display:block;flex:none;width:100%}.performance-info-popover-root--action{display:inline-flex;flex:none;width:auto;height:auto}.performance-info-popover__anchor--action{display:inline-flex;flex:none;width:auto;height:auto;line-height:var(--performance-popover-line-height);cursor:not-allowed}.performance-info-popover__anchor--action:focus-visible{outline:0;border-radius:var(--performance-button-radius);box-shadow:var(--performance-button-focus-ring)}.performance-info-popover__anchor--action :deep(button:disabled){pointer-events:none}.performance-info-popover--action{max-width:calc(100vw - var(--spacing-7))}
.performance-info-popover.performance-info-popover--text{font-family:var(--performance-popover-text-font-family)}
.performance-info-popover-root--text{display:flex;align-items:center;flex:0 1 auto;min-width:0;width:auto;height:auto;overflow:hidden;font-family:var(--performance-ellipsis-font-family);font-feature-settings:var(--performance-ellipsis-font-feature-settings);font-variant-numeric:var(--performance-ellipsis-font-variant-numeric);text-rendering:var(--performance-ellipsis-text-rendering);text-size-adjust:100%}
.performance-info-popover-root--text .performance-info-popover__anchor{display:block;flex:1 1 0%;min-width:auto;width:auto;height:auto;overflow:hidden;overflow-wrap:break-word;text-overflow:ellipsis;white-space:nowrap;line-height:inherit;cursor:inherit}
.performance-info-popover--grouped{font-family:var(--performance-popover-text-font-family)}
.performance-info-popover__group + .performance-info-popover__group{margin-top:var(--spacing-2);padding-top:var(--spacing-2);border-top:var(--ui-control-border-width) dashed var(--color-line-divider)}.performance-info-popover__heading{font-weight:var(--font-weight-semibold)}
</style>
