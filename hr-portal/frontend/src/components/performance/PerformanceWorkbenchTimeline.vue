<template>
  <section class="workbench-timeline" aria-label="绩效流程节点">
    <div ref="viewport" class="timeline-viewport">
      <div ref="track" class="timeline-track" :style="{ transform: `translateX(${-offset}px)` }">
        <div v-for="(node, index) in nodes" :key="node.node_id" class="timeline-node" :class="{ ended: node.ended, current: node.current }">
          <div class="node-copy">
            <strong :title="node.node_name">{{ node.node_name }}</strong>
            <span :title="node.range">{{ node.range }}</span>
          </div>
          <div class="node-rail" aria-hidden="true">
            <i class="node-segment" :class="{ 'is-hidden': index === 0 }"></i>
            <span class="node-marker">
              <svg v-if="node.ended" class="node-success" viewBox="0 0 24 24" fill="none" data-icon="SucceedFilled">
                <path d="M11.996 22.98c-6.067 0-10.983-4.918-10.983-10.984S5.93 1.013 11.996 1.013c6.066 0 10.983 4.917 10.983 10.983 0 6.066-4.917 10.984-10.983 10.984Z" fill="currentColor" />
                <path d="M17.537 10.746a1.38 1.38 0 0 0-.005-1.95 1.378 1.378 0 0 0-1.95-.005l-4.89 4.89-2.285-2.285a1.375 1.375 0 0 0-1.942.012 1.373 1.373 0 0 0-.013 1.942c1.178 1.175 2.356 2.348 3.53 3.528.392.394 1.03.394 1.422 0 2.037-2.051 4.087-4.09 6.133-6.132Z" fill="#fff" />
              </svg>
              <span v-else-if="node.current" class="node-current"><i></i></span>
              <span v-else class="node-dot"></span>
            </span>
            <i class="node-segment" :class="{ 'is-hidden': index === nodes.length - 1 }"></i>
          </div>
        </div>
      </div>
    </div>
    <div v-if="showPrevious" class="timeline-navigation is-previous">
      <UiButton class="timeline-arrow" aria-label="查看前序节点" @click="move(-1)">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M16.293 2.293a1 1 0 0 1 0 1.414L8 12l8.293 8.293a1 1 0 1 1-1.414 1.414l-8.293-8.293a2 2 0 0 1 0-2.828l8.293-8.293a1 1 0 0 1 1.414 0Z" fill="currentColor" /></svg>
      </UiButton>
    </div>
    <div v-if="showNext" class="timeline-navigation is-next">
      <UiButton class="timeline-arrow" aria-label="查看后续节点" @click="move(1)">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7.707 21.707a1 1 0 0 1 0-1.414L16 12 7.707 3.707a1 1 0 1 1 1.414-1.414l8.293 8.293a2 2 0 0 1 0 2.828l-8.293 8.293a1 1 0 0 1-1.414 0Z" fill="currentColor" /></svg>
      </UiButton>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'

export interface WorkbenchTimelineNode {
  node_id: string
  node_name: string
  range: string
  ended: boolean
  current: boolean
}

const props = defineProps<{ nodes: WorkbenchTimelineNode[] }>()
const viewport = ref<HTMLElement>()
const track = ref<HTMLElement>()
const viewportWidth = ref(0)
const maxOffset = ref(0)
const offset = ref(0)
const showPrevious = computed(() => offset.value > 0)
const showNext = computed(() => offset.value < maxOffset.value)
let observer: ResizeObserver | undefined
let manuallyMoved = false

function move(direction: number) {
  manuallyMoved = true
  offset.value = Math.max(0, Math.min(maxOffset.value, offset.value + direction * viewportWidth.value))
}

function measureOverflow() {
  if (!viewport.value?.clientWidth || !track.value) return
  viewportWidth.value = viewport.value.clientWidth
  maxOffset.value = Math.max(0, track.value.offsetWidth - viewportWidth.value)
  if (manuallyMoved) {
    offset.value = Math.min(offset.value, maxOffset.value)
    return
  }
  const current = track.value.querySelector<HTMLElement>('.timeline-node.current')
  const center = current ? current.offsetLeft + current.offsetWidth / 2 : 0
  offset.value = Math.max(0, Math.min(maxOffset.value, Math.round(center - viewportWidth.value / 2)))
}

watch(() => props.nodes.map(node => `${node.node_id}:${node.current}`).join('|'), () => {
  manuallyMoved = false
  void nextTick(measureOverflow)
})

onMounted(() => {
  void nextTick(measureOverflow)
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(measureOverflow)
    if (viewport.value) observer.observe(viewport.value)
    if (track.value) observer.observe(track.value)
  }
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<style scoped>
.workbench-timeline { position: relative; width: 100%; min-width: 0; }
.timeline-viewport, .timeline-track { height: var(--performance-workbench-timeline-height); }
.timeline-viewport { width: 100%; overflow: hidden; }
.timeline-track { position: relative; display: flex; width: max-content; padding: 0 var(--radius-xs); box-sizing: border-box; margin: 0 auto; transition: transform var(--performance-workbench-timeline-duration) ease-in-out; }
.timeline-node { width: var(--performance-workbench-timeline-node-width); flex: 0 0 var(--performance-workbench-timeline-node-width); margin-inline: var(--performance-workbench-timeline-node-gap); }
.timeline-node:first-child { margin-inline-start: 0; }
.timeline-node:last-child { margin-inline-end: 0; }
.node-copy { margin-bottom: var(--spacing-2); color: var(--color-text-primary); text-align: center; }
.node-copy strong, .node-copy span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: var(--font-weight-normal); }
.node-copy strong { font-size: var(--font-size-md); line-height: var(--performance-button-line-height); }
.node-copy span { font-size: var(--font-size-xs); line-height: var(--ui-tag-small-height); }
.node-rail { display: flex; align-items: center; height: var(--spacing-4); margin-inline: calc(-1 * var(--performance-workbench-timeline-node-gap)); }
.node-segment { flex: 1 1 0; height: var(--radius-xs); background: var(--perf-n-200); }
.node-segment.is-hidden { visibility: hidden; }
.node-marker { position: relative; z-index: 1; display: flex; flex: 0 0 0; width: 0; align-items: center; justify-content: center; }
.node-dot { flex: 0 0 var(--spacing-2); width: var(--spacing-2); height: var(--spacing-2); border-radius: var(--radius-pill); background: var(--color-border); }
.node-current { display: grid; width: var(--spacing-4); height: var(--spacing-4); flex: 0 0 var(--spacing-4); place-items: center; border-radius: var(--radius-pill); background: var(--performance-workbench-timeline-current-background); }
.node-current i { width: var(--spacing-2); height: var(--spacing-2); border-radius: var(--radius-pill); background: var(--color-primary); }
.node-success { display: block; flex: 0 0 var(--spacing-3); width: var(--spacing-3); height: var(--spacing-3); color: var(--performance-status-active); }
.timeline-navigation { position: absolute; inset-block: 0; z-index: 2; display: flex; align-items: center; }
.timeline-navigation::before { content: ''; position: absolute; inset-block: 0; width: var(--performance-workbench-timeline-fade-width); pointer-events: none; }
.is-next { right: 0; }
.is-previous { left: 0; }
.is-next::before { right: 0; background: linear-gradient(to left, var(--color-bg-card), var(--performance-workbench-timeline-fade)); }
.is-previous::before { left: 0; background: linear-gradient(to right, var(--color-bg-card), var(--performance-workbench-timeline-fade)); }
.timeline-navigation .timeline-arrow { position: relative; display: grid; place-items: center; min-width: 0; width: var(--spacing-6); height: var(--spacing-6); padding: 0; border: var(--performance-workbench-hairline) solid var(--perf-n-200); border-radius: var(--radius-pill); background: var(--color-bg-card); color: var(--color-text-placeholder); box-shadow: var(--performance-workbench-timeline-arrow-shadow); }
.timeline-navigation .timeline-arrow:hover:not(:disabled), .timeline-navigation .timeline-arrow:active:not(:disabled) { color: var(--color-primary); background: var(--color-bg-card); }
.timeline-navigation .timeline-arrow:focus-visible { outline: 0; box-shadow: var(--performance-button-focus-ring); }
@media (prefers-reduced-motion: reduce) { .timeline-track { transition: none; } }
</style>
