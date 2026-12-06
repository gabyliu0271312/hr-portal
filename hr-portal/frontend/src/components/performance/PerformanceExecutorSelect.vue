<template>
  <div ref="root" class="ud__select__selector ud__select__selector-md ud__select__selector-border-normal ud__select__selector-not-empty" :class="{ 'is-open': open, 'is-disabled': disabled }" role="combobox" aria-label="环节执行人" :aria-controls="open ? listId : undefined" :aria-expanded="open" :aria-disabled="disabled" tabindex="0" @mouseenter="show" @mouseover="show" @mouseleave="close()" @click="show" @keydown.enter.self.prevent="show" @keydown.space.self.prevent="show" @keydown.down.self.prevent="show" @keydown="moveFocus" @keydown.esc.stop="close(true)">
    <span class="ud__empty-inline-element">&nbsp;</span>
    <div class="ud__select__selector__content">
      <div class="ud__text ud__select__selector__selectItem">{{ modelValue }}</div>
      <div class="ud__select__selector__search">
        <input ref="searchInput" v-model="query" class="ud__select__selector__search__input ud__native-input" autocomplete="off" type="search" aria-label="搜索环节执行人" :tabindex="open ? 0 : -1" @click.stop @keydown.esc="close" @keydown.enter.prevent="chooseFirst" />
      </div>
    </div>
    <div class="ud__select__selector__arrow"><span class="universe-icon"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" data-icon="DownBoldOutlined"><path d="m3.414 7.086-.707.707a1 1 0 0 0 0 1.414l7.778 7.778a2 2 0 0 0 2.829 0l7.778-7.778a1 1 0 0 0-1.414-1.414l-.707-.707a1 1 0 0 0-1.415 0l-7.07 7.07-7.072-7.07a1 1 0 0 0-1.414 0Z" fill="currentColor" /></svg></span></div>
    <div v-if="open" :id="listId" class="executor-options" :class="{ 'has-hovered': hoveredOption !== null }" role="listbox" @mouseleave="hoveredOption = null">
      <button v-for="option in filteredOptions" :key="option.type" class="executor-option" :class="{ 'is-hovered': hoveredOption === option.type, 'is-selected-visible': option.label === modelValue && hoveredOption === null }" type="button" role="option" :aria-selected="option.label === modelValue" @mouseenter="hoveredOption = option.type" @mousemove="hoveredOption = option.type" @click.stop="choose(option.label)"><span class="executor-option__content">{{ option.label }}</span><PerformanceSymbol v-if="option.label === modelValue" name="ListCheckBoldOutlined" selection /></button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId } from 'vue'
import PerformanceSymbol from './PerformanceSymbol.vue'
import type { PerformanceExecutorOption } from './performanceExecutorOptions'

const props = defineProps<{ modelValue: string; options: readonly PerformanceExecutorOption[]; disabled?: boolean }>()
const emit = defineEmits<{ (event: 'update:modelValue', value: string): void }>()
const root = ref<HTMLElement | null>(null)
const listId = useId()
const searchInput = ref<HTMLInputElement | null>(null)
const open = ref(false)
const query = ref('')
const hoveredOption = ref<string | null>(null)
const filteredOptions = computed(() => {
  const keyword = query.value.trim()
  return keyword ? props.options.filter((option) => option.label.includes(keyword)) : props.options
})
function show() { if (props.disabled || open.value) return; open.value = true; query.value = ''; hoveredOption.value = null; void nextTick(() => searchInput.value?.focus()) }
function close(restoreFocus = false) {
  if (!open.value) return
  open.value = false
  query.value = ''
  hoveredOption.value = null
  if (restoreFocus) root.value?.focus()
}
function choose(value: string) { if (props.disabled) return; emit('update:modelValue', value); close(true) }
function moveFocus(event: KeyboardEvent) {
  if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return
  const options = Array.from(root.value?.querySelectorAll<HTMLButtonElement>('[role="option"]') || [])
  if (!options.length) return
  event.preventDefault()
  event.stopPropagation()
  const index = options.indexOf(event.target as HTMLButtonElement)
  options[index < 0 ? (event.key === 'ArrowUp' ? options.length - 1 : 0) : (index + (event.key === 'ArrowUp' ? -1 : 1) + options.length) % options.length].focus()
}
function chooseFirst() { const first = filteredOptions.value[0]; if (first) choose(first.label) }
function handleOutside(event: MouseEvent) { if (root.value && event.target instanceof Node && !root.value.contains(event.target)) close() }
document.addEventListener('mousedown', handleOutside)
onBeforeUnmount(() => document.removeEventListener('mousedown', handleOutside))
</script>

<style scoped>
.ud__select__selector{position:relative;display:flex;align-items:flex-start;width:263.333px;height:var(--performance-select-option-height);min-width:0;min-height:0;padding:1px 11px;box-sizing:border-box;font:400 14px/22.001px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;color:var(--color-text-primary);background:var(--color-bg-card);border:.666667px solid var(--performance-field-border);border-radius:var(--performance-control-radius);cursor:text;transition:border .2s cubic-bezier(.34,.69,.1,1),background .2s cubic-bezier(.34,.69,.1,1)}
.ud__select__selector.is-open,.ud__select__selector:focus-visible{border-color:var(--performance-select-check-color);outline:none}.ud__select__selector.is-disabled{background:var(--performance-select-option-hover);color:var(--color-text-placeholder);cursor:not-allowed}
.ud__empty-inline-element{display:block;overflow:hidden;box-sizing:border-box;line-height:28px}.ud__select__selector__content{position:relative;width:220px;height:28.667px;overflow:hidden;box-sizing:border-box}.ud__text{display:block;width:220px;height:28px;overflow:hidden;box-sizing:border-box;font:400 14px/28px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;white-space:nowrap;word-break:keep-all;color:var(--color-text-primary)}.ud__select__selector__search{position:absolute;inset:0;width:220px;height:28px;box-sizing:border-box}.ud__select__selector__search__input{display:block;width:220px;height:28px;padding:0;border:0;outline:0;background:transparent;color:transparent;font:400 14px/22.001px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;caret-color:transparent}.ud__select__selector.is-open .ud__select__selector__search__input{color:var(--color-text-primary);caret-color:var(--color-text-primary)}.ud__select__selector__arrow{display:flex;position:sticky;top:0;align-items:center;width:12px;height:28px;margin-left:8px;box-sizing:border-box;font-size:12px;line-height:18.858px;color:var(--color-text-tertiary)}.universe-icon{display:block;width:12px;height:12px;font-size:12px;line-height:12px;text-align:center;color:var(--color-text-tertiary)}.universe-icon svg{display:inline-block;overflow:hidden;width:12px;height:12px;box-sizing:border-box}.executor-options{position:absolute;top:31px;left:-.666667px;z-index:20;width:263.333px;max-height:220px;overflow:auto;padding:4px 0;box-sizing:border-box;border:.666667px solid var(--performance-field-border);border-radius:var(--performance-control-radius);background:var(--color-bg-card);box-shadow:var(--performance-choice-popover-shadow)}.executor-option{display:block;width:100%;height:var(--performance-select-option-height);padding:0 11px;border:0;background:var(--color-bg-card);color:var(--color-text-primary);text-align:left;font:400 14px/32px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;cursor:pointer}.executor-option:hover,.executor-option[aria-selected=true]{background:var(--performance-cycle-item-selected-background);color:var(--color-text-primary)}
</style>

<style scoped>
.executor-options{top:32px;left:-.666667px;z-index:1050;width:263.323px;min-width:263.328px;max-width:420px;height:auto;max-height:165.333px;overflow:auto;padding:2px 0;background:transparent;transform:none;transform-origin:49.9406% 0;box-shadow:none}
.executor-options::before{position:absolute;inset:0;z-index:0;border-radius:var(--performance-control-radius);background:var(--color-bg-card);box-shadow:var(--performance-choice-popover-shadow);content:""}
.executor-option{position:relative;z-index:1;display:flex;align-items:center;width:calc(100% - 6px);height:30px;margin:1px 3px;padding:4px 8px;border-radius:4px;line-height:22px}
.executor-option:hover,.executor-option.is-hovered{background:var(--performance-select-option-hover)}
.executor-option[aria-selected=true]{background:var(--color-bg-card)}
.executor-option.is-selected-visible{background:var(--performance-select-option-selected);color:var(--performance-select-check-color)}
.executor-options.has-hovered .executor-option[aria-selected=true]{background:var(--color-bg-card) !important}
.executor-option__content{display:block;flex:1;min-width:0;overflow:hidden;line-height:22px;white-space:nowrap}
</style>
