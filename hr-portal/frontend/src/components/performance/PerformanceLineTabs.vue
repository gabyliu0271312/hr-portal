<template>
  <div class="line-tabs" :class="{ sticky, flush, fill, 'line-tabs--embedded': embedded, 'line-tabs--evaluation': evaluation, 'line-tabs--workbench': workbench, 'line-tabs--role-detail': roleDetail }">
    <div class="line-tabs-holder">
      <div ref="wrapRef" class="line-tabs-wrap">
        <div class="line-tabs-overflow" :role="evaluation || workbench || roleDetail ? 'tablist' : undefined" :aria-label="label">
          <div v-for="tab in tabs" :key="tab.key" class="line-tabs-item">
            <button
              type="button"
              class="line-tab"
              :class="{ active: tab.key === modelValue, disabled: tab.disabled }"
              :disabled="tab.disabled"
              :aria-selected="tab.key === modelValue"
              role="tab"
              @click="select(tab)"
            >{{ tab.label }}</button>
          </div>
          <div class="line-tabs-ink" :style="inkStyle"></div>
        </div>
        <div class="line-tabs-divider" aria-hidden="true"></div>
      </div>
    </div>
    <div v-if="!evaluation || $slots.default" class="line-tabs-content">
      <div class="line-tabs-pane">
        <slot />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

export interface PerformanceLineTab {
  key: string
  label: string
  disabled?: boolean
}

const props = withDefaults(defineProps<{
  tabs: PerformanceLineTab[]
  modelValue: string
  sticky?: boolean
  flush?: boolean
  fill?: boolean
  embedded?: boolean
  evaluation?: boolean
  workbench?: boolean
  roleDetail?: boolean
  label?: string
}>(), {
  sticky: false,
  flush: false,
  fill: false,
})

const emit = defineEmits<{
  'update:modelValue': [key: string]
}>()

const wrapRef = ref<HTMLElement | null>(null)
const ink = ref({ left: 0, width: 0, ready: false })

function measureInk() {
  const root = wrapRef.value
  if (!root) return
  const active = root.querySelector<HTMLElement>('.line-tab.active')
  if (!active) {
    ink.value = { left: 0, width: 0, ready: false }
    return
  }
  ink.value = { left: active.offsetLeft, width: active.offsetWidth, ready: true }
}

const inkStyle = computed(() => ink.value.ready
  ? { left: `${ink.value.left}px`, width: `${ink.value.width}px` }
  : { opacity: '0' })

function select(tab: PerformanceLineTab) {
  if (tab.disabled || tab.key === props.modelValue) return
  emit('update:modelValue', tab.key)
}

let resizeObserver: ResizeObserver | null = null

onMounted(async () => {
  await nextTick()
  measureInk()
  if (typeof ResizeObserver !== 'undefined' && wrapRef.value) {
    resizeObserver = new ResizeObserver(() => measureInk())
    resizeObserver.observe(wrapRef.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})

watch(() => [props.modelValue, props.tabs], async () => {
  await nextTick()
  measureInk()
}, { deep: true })
</script>

<style scoped>
.line-tabs { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.line-tabs.sticky .line-tabs-holder { position: sticky; top: calc(-1 * var(--performance-review-surface-inset)); z-index: 30; }
.line-tabs.sticky .line-tabs-overflow { flex-wrap: nowrap; overflow: hidden; }
.line-tabs-holder { display: flex; position: relative; margin: 0 calc(-1 * var(--performance-review-surface-inset)); padding-top: var(--ui-tabs-holder-padding-top); padding-right: var(--performance-review-surface-inset); padding-left: var(--performance-review-surface-inset); background: var(--performance-line-tabs-surface); }
.line-tabs.flush .line-tabs-holder { margin-right: 0; margin-left: 0; padding-right: 0; padding-left: 0; }
.line-tabs-wrap { position: relative; flex: 1; min-width: 0; }
.line-tabs-overflow { display: flex; position: relative; flex-wrap: wrap; min-width: 0; min-height: 0; margin-bottom: var(--ui-tabs-overflow-bottom-gap); }
.line-tabs-item { min-width: 0; min-height: 0; }
.line-tab { display: inline-flex; position: relative; align-items: center; max-width: var(--ui-tabs-tab-max-width); margin-right: var(--ui-tabs-tab-gap); padding: var(--ui-tabs-tab-padding); overflow: hidden; border: 0; background: transparent; color: var(--performance-line-tabs-text); cursor: pointer; font-family: inherit; font-size: var(--ui-tabs-font-size); font-weight: 400; line-height: var(--ui-tabs-line-height); text-overflow: ellipsis; transition: color 0.1s linear, background-color 0.1s linear, border-color 0.1s linear; white-space: nowrap; }
.line-tab:hover { color: var(--performance-line-tabs-ink); }
.line-tab.active { color: var(--performance-line-tabs-ink); font-weight: var(--ui-tabs-active-weight); }
.line-tab.disabled { color: var(--performance-line-tabs-text); cursor: not-allowed; opacity: 0.55; }
.line-tabs-ink { position: absolute; top: var(--ui-tabs-ink-top); bottom: 0; left: 0; z-index: 1; overflow: hidden; width: 0; height: var(--ui-tabs-ink-height); min-width: 0; min-height: 0; background: var(--performance-line-tabs-ink); transition: width 0.3s cubic-bezier(0.34, 0.69, 0.1, 1), left 0.3s cubic-bezier(0.34, 0.69, 0.1, 1), top 0.3s cubic-bezier(0.34, 0.69, 0.1, 1); }
.line-tabs-divider { position: absolute; top: var(--ui-tabs-divider-top); right: 0; bottom: 0; left: 0; z-index: 0; height: var(--ui-control-border-width); background: var(--performance-line-tabs-divider); }
.line-tabs-content { min-height: 0; padding-top: 0; background: var(--performance-line-tabs-surface); }
.line-tabs-pane { min-width: 0; min-height: 0; }
.line-tabs--embedded.sticky .line-tabs-holder { top: 0; background: var(--color-bg-card); padding-top: var(--performance-calibration-content-inset); }
.line-tabs--embedded .line-tabs-overflow { margin-bottom: 0; }
.line-tabs--embedded .line-tabs-content { background: transparent; }
.line-tabs.line-tabs--evaluation .line-tabs-holder { flex: none; margin-inline: 0; padding: var(--ui-tabs-holder-padding-top) var(--spacing-5) 0; background: var(--color-bg-card); }
.line-tabs.line-tabs--evaluation.sticky .line-tabs-holder { top: 0; z-index: 20; }
.line-tabs.line-tabs--evaluation .line-tabs-overflow { flex-wrap: nowrap; width: max-content; min-width: 100%; margin-bottom: 0; overflow: visible; }
.line-tabs--evaluation .line-tabs-wrap { overflow-x: auto; scrollbar-width: none; }
.line-tabs--evaluation .line-tabs-wrap::-webkit-scrollbar { display: none; }
.line-tabs.fill { flex: 1 1 auto; overflow: hidden; }
.line-tabs.fill .line-tabs-holder { flex-shrink: 0; }
.line-tabs.fill .line-tabs-content { display: flex; flex: 1 1 auto; padding-top: var(--performance-table-tabs-gap); overflow: hidden; }
.line-tabs.fill .line-tabs-pane { display: flex; flex-direction: column; flex: 1 1 auto; overflow: hidden; }
.line-tabs--workbench .line-tabs-holder { height: var(--performance-workbench-tabbar-height); box-sizing: border-box; margin: 0; padding: var(--spacing-1) 0 0 var(--spacing-4); }
.line-tabs--workbench .line-tabs-holder, .line-tabs--workbench .line-tabs-content { background: var(--color-bg-card); }
.line-tabs--workbench .line-tabs-overflow { margin: 0; }
.line-tabs--workbench .line-tab { height: var(--performance-workbench-tab-height); margin-right: var(--performance-workbench-tab-gap); padding: 0; font-family: var(--performance-ui-font-family); }
.line-tabs--workbench .line-tab.active, .line-tabs--workbench .line-tab:hover { color: var(--color-action-primary-hover); }
.line-tabs--workbench .line-tab:focus-visible { outline: 0; box-shadow: inset var(--performance-button-focus-ring); }
.line-tabs--workbench .line-tabs-ink { top: auto; height: var(--performance-workbench-tab-ink-height); border-radius: var(--performance-workbench-tab-radius) var(--performance-workbench-tab-radius) 0 0; background: var(--color-action-primary-hover); }
.line-tabs--workbench .line-tabs-divider { top: auto; height: var(--performance-workbench-hairline); margin-inline-start: calc(-1 * var(--spacing-4)); }
.line-tabs--role-detail .line-tabs-holder { height: var(--performance-workbench-tab-height); margin: 0; padding: 0; }
.line-tabs--role-detail .line-tabs-holder, .line-tabs--role-detail .line-tabs-content { background: transparent; }
.line-tabs--role-detail .line-tabs-overflow { margin: 0; }
.line-tabs--role-detail .line-tab { height: var(--performance-workbench-tab-height); margin-right: var(--performance-workbench-tab-gap); padding: 0; font-family: var(--performance-ui-font-family); }
.line-tabs--role-detail .line-tab.active, .line-tabs--role-detail .line-tab:hover { color: var(--color-action-primary-hover); }
.line-tabs--role-detail .line-tabs-ink { top: auto; height: var(--performance-workbench-tab-ink-height); border-radius: var(--performance-workbench-tab-radius) var(--performance-workbench-tab-radius) 0 0; background: var(--color-action-primary-hover); }
.line-tabs--role-detail .line-tabs-divider { top: auto; height: var(--performance-workbench-hairline); }
.line-tabs--role-detail .line-tabs-content { padding-top: var(--spacing-4); }
</style>
