<template>
  <div class="performance-rating-control" :class="[`is-${normalizedMode}`, { 'is-interactive': interactive, 'is-invalid': invalid }]" :aria-label="ariaLabel">
    <template v-if="normalizedMode === 'dropdown'">
      <div v-if="interactive" ref="dropdownPreview" class="performance-rating-control__shared-select" :style="{ '--rating-color': selectedOption?.color || 'var(--color-primary)', '--rating-background': levelBackground(selectedOption?.color) }" @mouseenter="showSelectedHover" @mouseleave="hideHover" @focusin="showSelectedHover" @focusout="hideHover"><PerformanceSearchSelect :model-value="modelValue || null" :options="selectableOptions.map(option => ({ value: option.id, label: option.code || option.label }))" selection-style="plain" :placeholder="placeholder" :aria-label="ariaLabel" @open="hideHover" @update:model-value="hideHover(); $emit('update:modelValue', String($event || ''))" /></div>
      <div v-else ref="dropdownPreview" class="rating-select-preview performance-rating-control__dropdown-preview" aria-label="下拉样式预览" :tabindex="previewHover ? 0 : undefined" @mouseenter="showSelectedHover" @mouseleave="hideHover" @focus="showSelectedHover" @blur="hideHover">
        <span>{{ selectedLabel || placeholder }}</span>
        <DownBoldOutlinedIcon class="performance-rating-control__arrow" :size="12" />
      </div>
    </template>
    <div v-else ref="labelsRow" class="performance-rating-control__labels" role="radiogroup" :aria-label="ariaLabel" :aria-invalid="invalid || undefined" @keydown="onPreviewKeydown">
      <template v-for="(option, index) in selectableOptions" :key="option.id">
        <component
          :is="interactive ? 'label' : 'button'"
          :type="interactive ? undefined : 'button'"
          :role="interactive ? undefined : 'radio'"
          :aria-checked="interactive ? undefined : modelValue === option.id"
          :tabindex="interactive || !previewHover ? undefined : previewTabStop === option.id ? 0 : -1"
          :class="['performance-rating-control__option', 'rating-option', { selected: modelValue === option.id, hovered: hoveredOptionId === option.id }]"
          :style="{ '--rating-color': option.color || 'var(--color-primary)', '--rating-background': levelBackground(option.color), ...capsuleWidthStyle }"
          :disabled="!interactive && !previewHover ? true : undefined"
          :aria-disabled="!interactive ? 'true' : undefined"
          @mouseenter="showHover(option, $event)"
          @mouseleave="hideHover"
          @focus.capture="focusOption(option, $event)"
          @blur.capture="hideHover"
        >
          <input v-if="interactive" type="radio" :name="groupName" :value="option.id" :checked="modelValue === option.id" @change="select($event, option.id)" />
          {{ option.code || option.label }}
        </component>
        <span v-if="index < selectableOptions.length - 1" class="performance-rating-control__connector rating-connector" aria-hidden="true"></span>
      </template>
    </div>
    <PerformancePopover v-if="(interactive || previewHover) && hoveredOption && hoverAnchor" :visible="true" :anchor="hoverAnchor" :width="420" :gap="8" name="performance-rating-popover" content-class="performance-rating-control__popover-content">
      <div class="performance-rating-control__popover-heading"><PerformanceRatingTag class="performance-rating-control__code" :label="hoveredOption.code || hoveredOption.label" :color="hoveredOption.color" /><strong>{{ hoveredOption.name || hoveredOption.label }}</strong></div>
      <div v-if="hoveredOption.description" class="performance-rating-control__description">{{ hoveredOption.description }}</div>
    </PerformancePopover>
  </div>
</template>

<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onMounted, ref, watch } from 'vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import DownBoldOutlinedIcon from './DownBoldOutlinedIcon.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformancePopover from './PerformancePopover.vue'
import { performanceLevelBackground } from './performanceColorOptions'
import { syncPerformanceRadioSelection } from './PerformanceRadioGroup.vue'

export interface PerformanceRatingOption {
  id: string
  label: string
  code?: string
  name?: string
  description?: string
  color?: string
}

const props = withDefaults(defineProps<{
  modelValue?: string
  options: PerformanceRatingOption[]
  allowUnknown?: boolean
  displayMode?: '标签样式' | '下拉样式'
  interactive?: boolean
  previewHover?: boolean
  invalid?: boolean
  placeholder?: string
  ariaLabel?: string
}>(), {
  modelValue: '',
  displayMode: '标签样式',
  interactive: false,
  previewHover: false,
  invalid: false,
  placeholder: '请选择等级',
  ariaLabel: '评级选项',
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
function select(event: Event, value: string) {
  if (props.interactive) emit('update:modelValue', value)
  syncPerformanceRadioSelection(event, () => props.modelValue)
}
const normalizedMode = computed(() => props.displayMode === '下拉样式' ? 'dropdown' : 'labels')
const selectableOptions = computed(() => props.allowUnknown === true ? [...props.options.filter(option => option.id !== '__unknown__'), { id: '__unknown__', label: '不了解' }] : props.options)
const hoveredOptionId = ref<string | null>(null)
const hoveredOption = computed(() => selectableOptions.value.find(option => option.id === hoveredOptionId.value))
const selectedOption = computed(() => selectableOptions.value.find(option => option.id === props.modelValue))
const hoverAnchor = ref<HTMLElement | null>(null)
const labelsRow = ref<HTMLElement | null>(null)
const groupName = `performance-rating-${getCurrentInstance()!.uid}`
const previewFocusId = ref('')
const previewTabStop = computed(() => [previewFocusId.value, props.modelValue].find(id => selectableOptions.value.some(option => option.id === id)) ?? selectableOptions.value[0]?.id)
function focusOption(option: PerformanceRatingOption, event: FocusEvent) {
  if (!props.interactive && props.previewHover) previewFocusId.value = option.id
  showHover(option, event)
}
function onPreviewKeydown(event: KeyboardEvent) {
  if (props.interactive || !props.previewHover || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  const options = Array.from(labelsRow.value?.querySelectorAll<HTMLButtonElement>('button[role="radio"]') ?? [])
  const index = options.indexOf(event.target as HTMLButtonElement)
  if (index < 0) return
  event.preventDefault()
  const offset = ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : (index + offset + options.length) % options.length
  options[next]?.focus()
}
/** 最宽档位标签的渲染宽度：REA 里所有胶囊等宽（= 最宽标签 + 左右内缩 26），短标签居中 */
const widestLabelWidth = ref(0)
const capsuleWidthStyle = computed(() => widestLabelWidth.value > 0
  ? { minWidth: `calc(${widestLabelWidth.value}px + 26px)` }
  : {})
function measureCapsules() {
  const row = labelsRow.value
  if (!row || normalizedMode.value !== 'labels') return
  const chip = row.querySelector('.performance-rating-control__option') as HTMLElement | null
  if (!chip) return
  const cs = getComputedStyle(chip)
  const probe = document.createElement('span')
  probe.style.cssText = 'position:absolute;left:-9999px;top:0;visibility:hidden;white-space:nowrap'
  probe.style.fontFamily = cs.fontFamily
  probe.style.fontSize = cs.fontSize
  probe.style.fontWeight = cs.fontWeight
  probe.style.fontStyle = cs.fontStyle
  probe.style.letterSpacing = cs.letterSpacing
  probe.style.fontFeatureSettings = cs.fontFeatureSettings
  probe.style.fontVariantNumeric = cs.fontVariantNumeric
  document.body.appendChild(probe)
  let widest = 0
  for (const option of selectableOptions.value) {
    probe.textContent = option.code || option.label
    widest = Math.max(widest, probe.getBoundingClientRect().width)
  }
  probe.remove()
  widestLabelWidth.value = widest > 0 ? Math.round(widest * 100) / 100 : 0
}
onMounted(() => requestAnimationFrame(measureCapsules))
watch([selectableOptions, normalizedMode], () => nextTick(measureCapsules), { deep: true })
const dropdownPreview = ref<HTMLElement | null>(null)
const levelBackground = (color?: string) => performanceLevelBackground(color)
function showHover(option: PerformanceRatingOption, event: MouseEvent | FocusEvent) {
  if (!props.interactive && !props.previewHover) return
  hoveredOptionId.value = option.id
  hoverAnchor.value = event.currentTarget as HTMLElement
}
function showSelectedHover() {
  if ((props.interactive || props.previewHover) && selectedOption.value && dropdownPreview.value && !dropdownPreview.value.querySelector('[aria-expanded="true"]')) {
    hoveredOptionId.value = selectedOption.value.id
    hoverAnchor.value = dropdownPreview.value
  }
}
function hideHover() { hoveredOptionId.value = null; hoverAnchor.value = null }
const selectedLabel = computed(() => {
  const selected = selectedOption.value
  return selected ? selected.code || selected.label : ''
})
</script>

<style scoped>
.performance-rating-control__shared-select :deep(.performance-select-shell__selector.has-value){border-color:var(--rating-color);background:var(--rating-background)}

.performance-rating-control{width:100%;min-width:0}.performance-rating-control__labels{display:flex;min-height:38px;align-items:center;overflow-x:auto;padding:4px 0}.performance-rating-control__option{position:relative;display:inline-flex;box-sizing:border-box;align-items:center;justify-content:center;min-width:42px;height:var(--performance-control-height);flex:0 0 auto;padding:0 var(--spacing-3);border:var(--ui-control-border-width) solid var(--performance-field-border);border-radius:var(--radius-pill);background:var(--color-bg-card);color:var(--color-text-tertiary);font-family:inherit;font-size:var(--font-size-md);font-weight:var(--font-weight-semibold);line-height:var(--line-height-tight);white-space:nowrap}.performance-rating-control__option input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:inherit}.performance-rating-control__option:focus-visible,.performance-rating-control__option:has(input:focus-visible){outline:var(--ui-radio-focus-width) solid var(--color-primary-hover);outline-offset:calc(-1 * var(--ui-radio-focus-width))}.performance-rating-control__option:disabled{cursor:default;opacity:1}.performance-rating-control__option.is-interactive,.is-interactive .performance-rating-control__option{cursor:pointer}.performance-rating-control__option.selected{border-color:var(--rating-color);background:var(--rating-background);color:var(--color-text-primary)}.performance-rating-control__option.hovered,.performance-rating-control__option:hover,.performance-rating-control__option:focus-visible{border-color:var(--rating-color);background:var(--rating-background);color:var(--color-text-primary)}.performance-rating-control__connector{width:clamp(12px,6vw,88px);height:var(--ui-control-border-width);flex:1 0 var(--spacing-3);background:var(--performance-field-border)}
.performance-rating-control__dropdown-preview{display:flex;align-items:center;justify-content:space-between;width:336px;max-width:100%;height:var(--performance-control-height);padding:var(--spacing-1) var(--spacing-3);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--performance-field-border);border-radius:var(--radius-md);background:var(--ui-page-background);color:var(--color-text-placeholder);font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.performance-rating-control__arrow{display:block;width:var(--spacing-3);height:var(--spacing-3);flex:0 0 var(--spacing-3);color:var(--color-text-tertiary)}
.performance-rating-control__shared-select{width:336px;max-width:100%}
.performance-rating-control.is-invalid .performance-rating-control__labels,.performance-rating-control.is-invalid :deep(.performance-select-shell__selector){border-color:var(--performance-field-border-invalid)}
.performance-rating-control__popover-heading{display:flex;flex-wrap:wrap;align-items:center;gap:var(--spacing-2)}
.performance-rating-control__code{min-width:42px;max-width:132px;height:var(--performance-input-line-height);padding:0 var(--spacing-2)}
.performance-rating-control__popover-heading strong{color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}
.performance-rating-control__description{margin-top:var(--spacing-1);color:var(--color-text-tertiary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}
</style>
