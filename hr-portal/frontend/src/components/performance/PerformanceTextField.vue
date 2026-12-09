<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import UiTag from '../ui/UiTag.vue'

const props = withDefaults(defineProps<{
  modelValue: string
  type?: 'input' | 'textarea'
  width?: string
  maxlength?: number
  inputId?: string
  placeholder?: string
  ariaLabel?: string
  ariaDescribedby?: string
  showCount?: boolean
  required?: boolean
  disabled?: boolean
  invalid?: boolean
  variant?: 'default' | 'feishu-input' | 'fixed-score'
  focusStyle?: 'default' | 'border-only'
  textareaSize?: 'default' | 'tall'
  /** 关闭后固定高度（REA 描述框 50 高不随内容撑高） */
  autoResize?: boolean
}>(), {
  type: 'input',
  width: '100%',
  maxlength: undefined,
  inputId: undefined,
  placeholder: '',
  ariaLabel: undefined,
  showCount: false,
  disabled: false,
  invalid: false,
  variant: 'default',
  autoResize: true,
})

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const textareaRef = ref<HTMLTextAreaElement | null>(null)

function resizeTextarea(textarea = textareaRef.value) {
  if (!textarea || !props.autoResize) return
  textarea.style.height = 'auto'
  textarea.style.height = `${textarea.scrollHeight}px`
}

function updateTextarea(event: Event) {
  const textarea = event.target as HTMLTextAreaElement
  emit('update:modelValue', textarea.value)
  if (props.autoResize) resizeTextarea(textarea)
}

onMounted(() => { if (props.autoResize) void nextTick(() => resizeTextarea()) })
watch(() => props.modelValue, () => { if (props.autoResize) void nextTick(() => resizeTextarea()) })
</script>

<template>
  <div class="performance-text-field" :class="{ 'is-textarea': type === 'textarea', 'is-feishu-input': variant === 'feishu-input', 'is-fixed-score': variant === 'fixed-score' }" :style="{ width }">
    <label v-if="type === 'input' && variant === 'feishu-input'" class="feishu-input-wrap ui-field-state" :class="{ 'ui-field-state--border-only': focusStyle === 'border-only' }" :aria-invalid="invalid || undefined" :aria-disabled="disabled || undefined">
      <div class="feishu-input-placeholder-wrapper">
        <div v-if="!modelValue && placeholder" class="feishu-input-placeholder">{{ placeholder }}</div>
        <input class="native-input" :class="{ error: invalid }" :id="inputId" :value="modelValue" :maxlength="maxlength" :required="required" :disabled="disabled" :aria-label="ariaLabel || undefined" :aria-describedby="ariaDescribedby || undefined" :aria-invalid="invalid || undefined" @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)" />
      </div>
      <span class="feishu-input-suffix" aria-hidden="true"><slot name="suffix" /></span>
    </label>
    <input
      v-else-if="type === 'input'"
      class="native-input ui-field-state"
      :class="{ error: invalid, 'ui-field-state--border-only': focusStyle === 'border-only' }"
      :id="inputId"
      :value="modelValue"
      :maxlength="maxlength"
      :required="required"
      :placeholder="placeholder"
      :disabled="disabled"
      :aria-label="ariaLabel || undefined" :aria-describedby="ariaDescribedby || undefined"
      :aria-invalid="invalid || undefined"
      @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
    />
    <textarea
      v-else
      class="native-textarea ui-field-state"
      :class="{ error: invalid, 'ui-field-state--border-only': focusStyle === 'border-only', 'native-textarea--tall': textareaSize === 'tall' }"
      :id="inputId"
      :value="modelValue"
      :maxlength="maxlength"
      :required="required"
      :placeholder="placeholder"
      :disabled="disabled"
      :aria-label="ariaLabel || undefined" :aria-describedby="ariaDescribedby || undefined"
      :aria-invalid="invalid || undefined"
      ref="textareaRef"
      @input="updateTextarea"
    />
    <span v-if="type === 'textarea' && ($slots.suffix || (showCount && maxlength))" class="textarea-suffix">
      <slot name="suffix" />
      <template v-if="showCount && maxlength">
        <UiTag v-if="disabled" class="count" size="small" muted>{{ modelValue.length }}/{{ maxlength }}</UiTag>
        <span v-else class="count count--editable">{{ modelValue.length }}/{{ maxlength }}</span>
      </template>
    </span>
  </div>
</template>

<style scoped>
.performance-text-field { position: relative; max-width: 100%; min-width: 0; }
.native-input, .native-textarea, .feishu-input-wrap { width: 100%; box-sizing: border-box; border-radius: var(--performance-control-radius); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.native-input, .native-textarea { display: block; }
.native-input:not(:disabled), .native-textarea:not(:disabled), .feishu-input-wrap:not([aria-disabled]) { color: var(--color-text-primary); }
.native-input { height: var(--performance-input-height); padding: var(--performance-input-padding-y) var(--performance-input-padding-x); }
.feishu-input-wrap { display: flex; height: var(--performance-input-compact-height); padding: var(--performance-input-padding-y) var(--spacing-2) var(--performance-input-padding-y) var(--performance-input-padding-x); }
.feishu-input-wrap:not([aria-disabled]) { cursor: text; }
.feishu-input-placeholder-wrapper { position: relative; display: flex; flex: 1 1 auto; align-items: center; min-width: 0; box-sizing: border-box; }
.feishu-input-placeholder { position: absolute; inset: 0; overflow: hidden; color: var(--ui-field-state-placeholder); white-space: nowrap; pointer-events: none; }
.feishu-input-wrap .native-input { position: relative; width: 100%; min-width: var(--spacing-5); height: var(--performance-input-line-height); margin: 0; padding: 0; border: 0; outline: 0; background: transparent; color: inherit; }
.feishu-input-wrap .native-input:disabled { cursor: inherit; }
.feishu-input-suffix { display: flex; align-items: center; margin-left: var(--performance-field-label-gap); }
.feishu-input-wrap[aria-disabled='true'] .feishu-input-suffix { pointer-events: none; }
.native-textarea { height: var(--performance-textarea-min-height); min-height: var(--performance-textarea-min-height); padding: var(--performance-input-padding-y) var(--performance-input-padding-x) var(--performance-input-textarea-padding-bottom); resize: none; overflow-y: hidden; }
.native-textarea--tall { height: var(--performance-textarea-tall-min-height); min-height: var(--performance-textarea-tall-min-height); }
.native-textarea--tall:has(+ .textarea-suffix) { padding-bottom: calc(var(--ui-tag-small-height) + var(--spacing-2)); }
.textarea-suffix { position: absolute; inset: auto var(--spacing-2) var(--spacing-2) auto; display: flex; align-items: center; gap: var(--spacing-1); pointer-events: none; }
.count--editable { display: inline-flex; align-items: center; height: var(--performance-count-badge-height); padding: 0 var(--spacing-1); border-radius: var(--radius-sm); background: var(--performance-count-badge-bg); color: var(--performance-count-badge-text); font-size: var(--performance-count-badge-font-size); font-weight: var(--font-weight-normal); white-space: nowrap; }
</style>

