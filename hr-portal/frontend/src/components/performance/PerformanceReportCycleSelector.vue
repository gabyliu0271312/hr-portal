<template>
  <div class="report-cycle-selector" :class="`is-${axis}`">
    <ElPopover v-model:visible="open" trigger="click" :trigger-keys="[]" role="menu" placement="bottom-start" :width="240" :show-arrow="false">
      <template #reference><button ref="trigger" class="axis-trigger" type="button" :aria-label="label" aria-haspopup="menu" :aria-expanded="open" @keydown.down.prevent="focusCycleMenu()" @keydown.up.prevent="focusCycleMenu(true)" @keydown.enter.prevent="focusCycleMenu()" @keydown.space.prevent="focusCycleMenu()" @keydown.esc="open && close($event)"><span>{{ label }}</span><DownOutlinedIcon /></button></template>
      <div ref="cycleMenu" role="group" aria-label="绩效周期" @keydown="moveMenuFocus" @keydown.esc.stop.prevent="close">
        <ElPopover v-for="cycle in cycles" :key="cycle.id" v-model:visible="submenus[cycle.id]" :trigger="['hover', 'click']" :trigger-keys="[]" role="menu" placement="right-start" :fallback-placements="['left-start', 'bottom-start']" :width="220" :show-arrow="false" @show="load(cycle.id)">
          <template #reference><UiButton variant="text" class="cycle-option" role="menuitem" :data-cycle-id="cycle.id" tabindex="-1" aria-haspopup="menu" :aria-expanded="Boolean(submenus[cycle.id])" @focus="load(cycle.id)" @keydown.right.stop.prevent="focusAssessmentMenu(cycle.id)" @keydown.enter.stop.prevent="focusAssessmentMenu(cycle.id)" @keydown.space.stop.prevent="focusAssessmentMenu(cycle.id)">{{ cycle.name }}<span aria-hidden="true">›</span></UiButton></template>
          <div :ref="el => { assessmentMenus[cycle.id] = el as HTMLElement | null }" role="group" :aria-label="`${cycle.name}评估项`" tabindex="-1" @keydown="moveMenuFocus" @keydown.esc.stop.prevent="closeAssessmentMenu(cycle.id)" @keydown.left.stop.prevent="closeAssessmentMenu(cycle.id)">
            <p v-if="loading[cycle.id]" role="status">正在加载评估项…</p>
            <div v-else-if="errors[cycle.id]" role="alert">评估项加载失败<UiButton variant="text" class="cycle-option" tabindex="-1" role="menuitem" @click="retry(cycle.id)">重新加载</UiButton></div>
            <template v-else><button v-for="item in options[cycle.id] || []" :key="item.key" class="cycle-option" type="button" role="menuitemradio" tabindex="-1" :aria-checked="cycle.id === selectedCycle && item.key === selectedKey" @click="choose(cycle.id, item.key)">{{ item.label }}<PerformanceSymbol v-if="cycle.id === selectedCycle && item.key === selectedKey" name="ListCheckBoldOutlined" selection /></button><p v-if="options[cycle.id]?.length === 0">暂无可用评估项</p></template>
          </div>
        </ElPopover>
        <p v-if="!cycles.length">暂无可选周期</p>
      </div>
    </ElPopover>
  </div>
</template>
<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { ElPopover } from 'element-plus'
import UiButton from '@/components/ui/UiButton.vue'
import DownOutlinedIcon from './DownOutlinedIcon.vue'
import PerformanceSymbol from './PerformanceSymbol.vue'
import type { ReportIndicator } from './projectStatisticsReport'
const props = defineProps<{ axis: 'x' | 'y'; label: string; cycles: { id: number; name: string }[]; selectedCycle?: number; selectedKey?: string; loadOptions: (cycleId: number) => Promise<ReportIndicator[]> }>()
const emit = defineEmits<{ select: [cycleId: number, key: string] }>()
const open = ref(false)
const trigger = ref<HTMLButtonElement>()
const cycleMenu = ref<HTMLElement>()
const submenus = ref<Partial<Record<number, boolean>>>({})
const assessmentMenus: Record<number, HTMLElement | null> = {}
const options = ref<Record<number, ReportIndicator[]>>({})
const loading = ref<Record<number, boolean>>({})
const errors = ref<Record<number, boolean>>({})
let generation = 0
watch(() => props.loadOptions, () => { generation++; options.value = {}; loading.value = {}; errors.value = {}; open.value = false })
async function load(id: number) {
  if (options.value[id] || loading.value[id]) return
  const version = generation
  loading.value[id] = true; errors.value[id] = false
  try { const value = await props.loadOptions(id); if (version === generation) options.value[id] = value }
  catch { if (version === generation) errors.value[id] = true }
  finally {
    if (version === generation) {
      loading.value[id] = false
      await nextTick()
      const menu = assessmentMenus[id]
      if (submenus.value[id] && menu === document.activeElement) focusAssessmentEntry(menu)
    }
  }
}
function retry(id: number) {
  assessmentMenus[id]?.focus()
  void load(id)
}
function entries(menu?: HTMLElement | null) {
  return Array.from(menu?.querySelectorAll<HTMLButtonElement>(':scope > button[role^="menuitem"], :scope > [role="alert"] > button[role="menuitem"]') || [])
}
async function focusCycleMenu(last = false) {
  open.value = true
  await nextTick()
  const items = entries(cycleMenu.value)
  items[last ? items.length - 1 : 0]?.focus()
}
async function focusAssessmentMenu(id: number) {
  submenus.value[id] = true
  void load(id)
  await nextTick()
  const menu = assessmentMenus[id] || null
  focusAssessmentEntry(menu)
}
function focusAssessmentEntry(menu: HTMLElement | null) {
  const items = entries(menu)
  const target = items.find(item => item.getAttribute('aria-checked') === 'true') || items[0] || menu
  target?.focus()
}
function moveMenuFocus(event: KeyboardEvent) {
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  const items = entries(event.currentTarget as HTMLElement)
  if (!items.length) return
  event.preventDefault()
  event.stopPropagation()
  const index = items.indexOf(event.target as HTMLButtonElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' || (index < 0 && event.key === 'ArrowUp') ? items.length - 1 : (index + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length
  items[next].focus()
}
function closeAssessmentMenu(id: number) {
  submenus.value[id] = false
  cycleMenu.value?.querySelector<HTMLButtonElement>(`[data-cycle-id="${id}"]`)?.focus()
}
watch(open, visible => { if (!visible) submenus.value = {} })
function close(event?: KeyboardEvent) {
  event?.stopPropagation()
  open.value = false
  trigger.value?.focus()
}
function choose(id: number, key: string) { emit('select', id, key); close() }
</script>
<style scoped>
.report-cycle-selector { position: relative; z-index: 3; }
.is-x { height: 48px; margin-left: var(--spacing-2); }
.is-y { position: absolute; top: var(--spacing-3); left: var(--spacing-2); width: 28px; }
.axis-trigger { display: inline-flex; align-items: center; gap: var(--spacing-1); border: 0; padding: var(--spacing-1); background: transparent; color: var(--color-text-primary); cursor: pointer; font: inherit; white-space: nowrap; }
.is-x .axis-trigger { height: 48px; }
.is-y .axis-trigger { writing-mode: vertical-rl; text-orientation: mixed; width: 28px; }
.axis-trigger svg { width: 14px; height: 14px; }
.cycle-option { display: flex; justify-content: space-between; align-items: center; gap: var(--spacing-2); width: 100%; min-height: var(--performance-select-option-height); padding: var(--spacing-1) var(--spacing-2); border: 0; border-radius: var(--performance-control-radius); background: transparent; color: var(--color-text-primary); font: inherit; text-align: left; cursor: pointer; }
.cycle-option.performance-button { height: auto; white-space: normal; }
.cycle-option :deep(.performance-button__content) { display: contents; }
.cycle-option:hover:not(:disabled), .cycle-option:focus-visible { background: var(--performance-button-text-neutral-hover-background); }
.cycle-option.performance-button:focus-visible { outline: revert; box-shadow: none; }
.axis-trigger:focus-visible { outline: none; box-shadow: var(--performance-button-focus-ring); }
p { margin: var(--spacing-2); color: var(--color-text-secondary); }
</style>
