<template>
  <PerformanceSelectShell
    ref="shell"
    :model-value="selectedValues"
    :selected-items="selectedItems"
    :placeholder="placeholder"
    :aria-label="ariaLabel"
    :popup-label="`${ariaLabel}选项`"
    :clear-label="clearLabel ?? `${ariaLabel}清空已选`"
    :locked-values="lockedValues"
    :selection-style="selectionStyle"
    :tag-shape="tagShape"
    :search-prefix="searchPrefix"
    :tag-closable="tagClosable"
    :clearable="clearable"
    :input-fill="!multiple && !keepSelectedOnSearch"
    :hide-selected-on-query="!multiple && !keepSelectedOnSearch"
    :preserve-tag="!multiple && keepSelectedOnSearch"
    :inline-popup="inlinePopup"
    :disabled-surface="disabledSurface"
    :hide-arrow="hideArrow"
    :auto-height="autoHeight"
    :open-on-search="requiresQuery"
    :listbox-id="requiresQuery ? listboxId : undefined"
    :active-option-id="activeOptionId"
    class="performance-search-select__trigger"
    :disabled="disabled"
    @update:query="onQueryChange"
    @open="onOpen"
    @close="onClose"
    @keydown="onKeydown"
    @update:model-value="updateValues"
  >
    <template #default="{ close }">
      <div :id="listboxId" ref="optionList" class="performance-flat-option-list" :class="{ 'performance-flat-option-list--checkmark': optionStyle === 'checkmark', 'performance-flat-option-list--detailed': optionLayout === 'detailed' }" role="listbox" :aria-label="`${ariaLabel}选项`" :aria-multiselectable="multiple ? !singleChoice : undefined" :aria-busy="loading || undefined">
        <UiButton
          v-for="(option, index) in visibleOptions"
          :id="`${listboxId}-${index}`"
          :key="option.value"
          :tabindex="requiresQuery ? -1 : undefined"
          :data-active="activeValue === option.value || undefined"
          :data-option-value="option.value"
          class="performance-flat-option-list__option"
          :class="[
            { 'is-selected': selectedValues.includes(option.value), 'is-active': highlightActiveOption && activeValue === option.value, 'is-disabled': isOptionDisabled(option), 'has-avatar': option.showAvatar, 'has-sublabel': Boolean(option.subLabel) && !$slots['option-content'] },
            option.optionClass,
          ]"
          variant="text"
          role="option"
          :aria-selected="selectedValues.includes(option.value)"
          :disabled="isOptionDisabled(option)"
          :title="option.title"
          @focus="activeValue = option.value"
          @mouseenter="activeValue = isOptionDisabled(option) ? activeValue : option.value"
          @mousedown="requiresQuery && $event.preventDefault()"
          @click="select(option)"
        >
          <UiPersonAvatar v-if="option.showAvatar" class="performance-flat-option-list__avatar" v-bind="personAvatarProps(option)" />
          <span class="performance-flat-option-list__body">
            <slot name="option-content" :option="option">
              <span class="performance-flat-option-list__name" :class="{ 'has-sub': Boolean(option.subLabel) }">
                <template v-if="highlightQuery && searchQuery">
                  <template v-for="(part, index) in highlightParts(option.label)" :key="index">
                    <mark v-if="part.match" class="performance-flat-option-list__highlight">{{ part.text }}</mark>
                    <template v-else>{{ part.text }}</template>
                  </template>
                </template>
                <template v-else>{{ option.label }}</template>
              </span>
              <span v-if="option.subLabel" class="performance-flat-option-list__sub">{{ option.subLabel }}</span>
            </slot>
          </span>
          <span v-if="option.disabled && option.disabledText" class="performance-flat-option-list__disabled-reason">{{ option.disabledText }}</span>
          <span v-if="optionStyle === 'checkmark'" class="performance-flat-option-list__check" aria-hidden="true"><PerformanceSymbol v-if="selectedValues.includes(option.value)" name="ListCheckBoldOutlined" selection class="performance-flat-option-list__checkmark" /></span>
        </UiButton>
        <slot v-if="!requiresQuery" name="status" />
      </div>
      <slot v-if="loading && $slots.loading" name="loading" />
      <div v-else-if="!visibleOptions.length && (loading || emptyText)" class="performance-flat-option-list__empty" role="status">{{ loading ? loadingText : emptyText }}</div>
      <slot v-if="requiresQuery" name="status" />
      <div v-if="$slots.footer" class="performance-flat-option-list__footer" @click.capture="onFooterClick"><slot name="footer" :close="close" :clear-query="clearQuery" /></div>
    </template>
  </PerformanceSelectShell>
</template>

<script setup lang="ts">
import UiButton from '@/components/ui/UiButton.vue'
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, nextTick, ref, useId, useSlots, watch } from 'vue'
import PerformanceSelectShell, { type PerformanceSelectItem } from './PerformanceSelectShell.vue'
import PerformanceSymbol from './PerformanceSymbol.vue'

export type PerformanceSearchSelectOption = PerformanceSelectItem & {
  display_name?: string
  searchText?: string
  selectedLabel?: string
  title?: string
  color?: string | null
  disabled?: boolean
  subLabel?: string
  /** 附加选项 class（如高亮关键词） */
  optionClass?: string
  /** 禁用条目右侧展示原因（REA 员工搜索项「已在项目中」） */
  disabledText?: string
}
type SelectValue = string | string[] | null

const props = withDefaults(defineProps<{
  modelValue: SelectValue
  options?: PerformanceSearchSelectOption[]
  selectedOptions?: PerformanceSearchSelectOption[]
  placeholder?: string
  emptyText?: string
  /** 远程搜索请求进行中（结果未返回时列表显示 loadingText 而非空态） */
  loading?: boolean
  loadingText?: string
  multiple?: boolean
  singleChoice?: boolean
  closeOnSelect?: boolean
  lockedValues?: string[]
  clearLabel?: string
  keepSelectedOnSearch?: boolean
  inlinePopup?: boolean
  highlightActiveOption?: boolean
  optionStyle?: 'checkmark' | 'none'
  optionLayout?: 'default' | 'detailed'
  remoteSearch?: boolean
  openOnSearch?: boolean
  optionsSource?: 'local' | 'remote'
  disabled?: boolean
  selectionStyle?: 'tags' | 'plain'
  /** 已选标签形态：员工多选使用 round（REA 实测胶囊 chip） */
  tagShape?: 'default' | 'round'
  /** 前置放大镜（搜索成员 combobox） */
  searchPrefix?: boolean
  /** 是否在标签上渲染单个移除 ×（单选用 false，仅右侧整体清除） */
  tagClosable?: boolean
  clearable?: boolean
  disabledSurface?: 'muted' | 'white'
  hideArrow?: boolean
  /** 多选时按内容换行展示全部标签（筛选弹窗多选状态实测行为） */
  autoHeight?: boolean
  /** 远程搜索时高亮匹配关键词（员工搜索项实测行为） */
  highlightQuery?: boolean
  ariaLabel?: string
}>(), {
  options: () => [],
  placeholder: '请选择',
  emptyText: '暂无可选项',
  loading: false,
  loadingText: '搜索中',
  multiple: false,
  closeOnSelect: false,
  lockedValues: () => [],
  highlightActiveOption: true,
  optionStyle: 'checkmark',
  optionLayout: 'default',
  remoteSearch: false,
  openOnSearch: undefined,
  disabled: false,
  selectionStyle: 'tags',
  tagShape: 'default',
  searchPrefix: false,
  tagClosable: true,
  clearable: true,
  disabledSurface: 'muted',
  hideArrow: false,
  autoHeight: false,
  highlightQuery: false,
  ariaLabel: '选择器',
})
const emit = defineEmits<{ 'update:modelValue': [value: SelectValue]; search: [value: string]; open: []; close: [] }>()
const shell = ref<InstanceType<typeof PerformanceSelectShell> | null>(null)
const activeValue = ref<string | null>(null)
const optionList = ref<HTMLElement | null>(null)
const listboxId = `performance-options-${useId()}`
const requiresQuery = computed(() => props.openOnSearch ?? (props.remoteSearch || props.optionsSource === 'remote'))
const searchQuery = ref('')
const selectedValues = computed(() => props.multiple ? (Array.isArray(props.modelValue) ? props.modelValue : []) : (typeof props.modelValue === 'string' && props.modelValue ? [props.modelValue] : []))
const selectedItems = computed(() => selectedValues.value.map(value => {
  const option = (props.selectedOptions ?? props.options).find(item => item.value === value)
  return option?.selectedLabel ? { ...option, label: option.selectedLabel } : option || { value, label: value }
}))

function filteredOptions(query: string) {
  const keyword = query.trim().toLowerCase()
  if (!keyword) return requiresQuery.value ? [] : props.options
  if (props.optionsSource === 'remote') return props.options
  return props.options.filter(option => (option.searchText || option.label).toLowerCase().includes(keyword))
}
function highlightParts(label: string) {
  const query = searchQuery.value.trim()
  if (!query) return [{ text: label, match: false }]
  const index = label.toLowerCase().indexOf(query.toLowerCase())
  if (index < 0) return [{ text: label, match: false }]
  const parts: Array<{ text: string; match: boolean }> = []
  if (index > 0) parts.push({ text: label.slice(0, index), match: false })
  parts.push({ text: label.slice(index, index + query.length), match: true })
  if (index + query.length < label.length) parts.push({ text: label.slice(index + query.length), match: false })
  return parts
}
const slots = useSlots()
const visibleOptions = computed(() => props.loading && (props.optionsSource === 'remote' || slots.loading) ? [] : filteredOptions(searchQuery.value))
const activeOptionId = computed(() => {
  if (!requiresQuery.value || !activeValue.value) return undefined
  const index = visibleOptions.value.findIndex(option => option.value === activeValue.value)
  return index < 0 ? undefined : `${listboxId}-${index}`
})
function isOptionDisabled(option: PerformanceSearchSelectOption) {
  return option.disabled || props.lockedValues.includes(option.value)
}
const enabledOptions = computed(() => visibleOptions.value.filter(option => !isOptionDisabled(option)))
watch(enabledOptions, options => {
  if (!options.some(option => option.value === activeValue.value)) {
    activeValue.value = options[0]?.value || null
  }
})
function onOpen() {
  const enabled = enabledOptions.value
  activeValue.value = enabled.find(option => selectedValues.value.includes(option.value))?.value || enabled[0]?.value || null
  emit('open')
}
function onClose() {
  activeValue.value = null
  searchQuery.value = ''
  emit('close')
}
function onKeydown(event: KeyboardEvent) {
  if (props.disabled || event.defaultPrevented || event.isComposing) return
  if (!(event.target instanceof HTMLElement) || !event.target.matches('[role="combobox"], [role="option"]')) return
  const inputTarget = event.target instanceof HTMLInputElement && !event.target.readOnly
  if (event.key === ' ' && inputTarget) return
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Enter', ' ', 'Escape'].includes(event.key)) return
  if ((event.key === 'Home' || event.key === 'End') && inputTarget) return
  if (!shell.value?.isOpen) {
    if (!['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) return
    event.preventDefault()
    shell.value?.openMenu()
    return
  }
  event.preventDefault()
  event.stopPropagation()
  if (event.key === 'Escape') { shell.value.close(); return }
  const options = enabledOptions.value
  if (!options.length) return
  const targetValue = event.target.dataset.optionValue ?? activeValue.value
  const current = options.findIndex(option => option.value === targetValue)
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length
    activeValue.value = options[Math.max(0, next)].value
    void nextTick(() => {
      const option = optionList.value?.querySelector<HTMLButtonElement>('[data-active="true"]')
      if (event.target instanceof HTMLElement && event.target.matches('[role="option"]')) option?.focus()
      else option?.scrollIntoView?.({ block: 'nearest' })
    })
    return
  }
  if (current >= 0) select(options[current], true)
}
function onQueryChange(query: unknown) {
  if (typeof query !== 'string') return
  searchQuery.value = query
  if (props.remoteSearch || props.optionsSource === 'remote') {
    const keyword = query.trim()
    if (keyword) emit('search', keyword)
  }
}
function updateValues(values: string[]) {
  emit('update:modelValue', props.multiple ? values : (values[0] || null))
}
function clearQuery() { shell.value?.clearQuery() }
function onFooterClick(event: MouseEvent) {
  if (requiresQuery.value && event.target instanceof Element && event.target.closest('button') === document.activeElement) shell.value?.focusSearch(true)
}
function select(option: PerformanceSearchSelectOption, byKeyboard = false) {
  if (props.disabled || isOptionDisabled(option)) return
  const { value } = option
  if (props.multiple) {
    const values = new Set(selectedValues.value)
    if (values.has(value)) values.delete(value)
    else if (props.singleChoice) {
      if (props.lockedValues.length) return
      values.clear()
      values.add(value)
    } else values.add(value)
    emit('update:modelValue', [...values])
    if (props.closeOnSelect) shell.value?.close(true, !byKeyboard)
    else void nextTick(() => {
      clearQuery()
      shell.value?.focusSearch()
    })
  } else {
    emit('update:modelValue', value)
    shell.value?.close(true, !byKeyboard)
  }
}
</script>

<style scoped>
.performance-flat-option-list { display: flex; flex-direction: column; min-width: 0; max-height: var(--performance-select-popup-max-height); overflow: auto; padding: calc(var(--spacing-1) / 2) 0; }
.performance-flat-option-list__option { position: relative; display: flex; flex-shrink: 0; align-items: center; gap: var(--spacing-2); width: calc(100% - 2 * var(--performance-select-option-margin-inline)); min-height: var(--performance-select-option-height); margin: var(--performance-select-option-margin-block) var(--performance-select-option-margin-inline); padding: var(--performance-select-option-padding-block) var(--performance-select-option-padding-x); box-sizing: border-box; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--color-text-primary); font: 400 var(--font-size-md)/var(--performance-popover-line-height) var(--font-sans); text-align: left; cursor: pointer; }
.performance-flat-option-list__option.performance-button { height: auto; justify-content: flex-start; white-space: normal; }
.performance-flat-option-list__option :deep(.performance-button__content) { display: contents; }
.performance-flat-option-list__option.is-selected { color: var(--performance-select-check-color); }
.performance-flat-option-list__option.is-active { background: var(--performance-select-option-hover); }
.performance-flat-option-list__option:hover:not(:disabled) { background: var(--performance-select-option-hover); }
.performance-flat-option-list__option.is-disabled { color: var(--performance-field-disabled-text); cursor: not-allowed; }
/* REA 员工搜索项（ud__select__list__item 441×52）：头像 32 圆 + 姓名 14 + 部门 12 */
.performance-flat-option-list__option.has-avatar, .performance-flat-option-list__option.has-sublabel { min-height: var(--performance-scope-search-item-height); }
.performance-flat-option-list__avatar { display: inline-flex; width: var(--performance-scope-search-avatar-size); height: var(--performance-scope-search-avatar-size); flex: 0 0 var(--performance-scope-search-avatar-size); align-items: center; justify-content: center; border-radius: 50%; background: var(--performance-member-avatar-background); color: var(--performance-member-avatar-color); font-size: var(--performance-member-avatar-font-size); }
.performance-flat-option-list__body { display: flex; min-width: 0; flex: 1; flex-direction: column; }
.performance-flat-option-list__name { overflow: hidden; color: inherit; font-size: var(--font-size-md); line-height: var(--performance-scope-search-name-line-height); text-overflow: ellipsis; white-space: nowrap; }
.performance-flat-option-list__name.has-sub { line-height: var(--performance-scope-search-name-line-height); }
.performance-flat-option-list__highlight { background: transparent; color: var(--performance-select-check-color); }
.performance-flat-option-list__sub { overflow: hidden; color: var(--performance-scope-search-dept-color); font-size: var(--font-size-xs); line-height: var(--performance-scope-search-dept-line-height); text-overflow: ellipsis; white-space: nowrap; }
.performance-flat-option-list__check { display: flex; align-items: center; flex: 0 0 var(--performance-select-check-size); margin-inline-start: auto; }
.performance-flat-option-list__disabled-reason { flex: none; margin-left: auto; color: var(--performance-scope-search-dept-color); font-size: var(--font-size-md); line-height: var(--performance-scope-search-name-line-height); white-space: nowrap; }
.performance-flat-option-list__empty { padding: var(--spacing-2) var(--performance-select-option-padding-x); color: var(--color-text-secondary); line-height: var(--performance-popover-line-height); }
.performance-flat-option-list--detailed { flex: 0 1 auto; padding-block: var(--performance-select-option-margin-block); }
.performance-flat-option-list--detailed .performance-flat-option-list__option { box-sizing: border-box; width: calc(100% - var(--performance-select-option-margin-inline) * 2); min-height: var(--performance-select-option-detailed-height); margin: var(--performance-select-option-margin-block) var(--performance-select-option-margin-inline); padding: var(--performance-select-option-padding-block) var(--performance-select-option-detailed-padding-inline); border-radius: var(--radius-sm); }
.performance-flat-option-list--detailed .performance-flat-option-list__option.is-active { background: var(--performance-select-option-active-background); }
.performance-flat-option-list--detailed .performance-flat-option-list__sub { color: var(--performance-select-option-description-color); line-height: var(--performance-select-option-description-line-height); }
.performance-flat-option-list__footer { flex-shrink: 0; padding: var(--performance-select-footer-padding); border-top: var(--performance-popover-border-width) solid var(--performance-popover-border); }
.performance-flat-option-list__footer :deep(button) { display: flex; justify-content: flex-start; width: 100%; height: var(--performance-select-footer-height); }
</style>
