<script setup lang="ts">
import { nextTick, type LabelHTMLAttributes } from 'vue'

defineOptions({ inheritAttrs: false })
const props = defineProps<{
  modelValue: boolean
  disabled?: boolean
  readonly?: boolean
  indeterminate?: boolean
  invalid?: boolean
  hideLabel?: boolean
  compact?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

function inputAttrs({ class: _class, style: _style, onClick: _onClick, ...attrs }: Record<string, unknown>) {
  if (props.invalid) attrs['aria-invalid'] = 'true'
  return attrs
}

async function change(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  if (!props.disabled && !props.readonly) emit('update:modelValue', input.checked)
  await nextTick()
  input.checked = props.modelValue
  input.indeterminate = !!props.indeterminate
}
</script>

<template>
  <label
    class="ui-checkbox"
    :class="{ 'is-disabled': disabled, 'is-readonly': readonly && !disabled, 'ui-checkbox--compact': compact, 'ui-checkbox--icon-only': hideLabel || !$slots.default }"
    v-bind="{ class: $attrs.class, style: $attrs.style, onClick: $attrs.onClick as LabelHTMLAttributes['onClick'] }"
  >
    <span class="ui-checkbox__control">
      <input
        v-bind="inputAttrs($attrs)"
        class="ui-checkbox__input ud__checkbox__input"
        type="checkbox"
        :checked="modelValue"
        :indeterminate="indeterminate"
        :disabled="disabled || readonly"
        :aria-readonly="readonly && !disabled ? 'true' : undefined"
        :aria-checked="indeterminate ? 'mixed' : undefined"
        @change="change"
      />
      <span
        class="ui-checkbox__box ud__checkbox__wallpaper"
        :class="{ 'is-marked': modelValue || indeterminate, 'ud__checkbox__wallpaper--checked': modelValue && !indeterminate }"
        aria-hidden="true"
      >
        <svg v-if="indeterminate" width="12" height="12" viewBox="0 0 12 12" data-icon="CheckboxIndeterminate">
          <path d="M2 5.4c0-.22.18-.4.4-.4h7.2c.22 0 .4.18.4.4v1.2a.4.4 0 01-.4.4H2.4a.4.4 0 01-.4-.4V5.4z" fill="currentColor" />
        </svg>
        <svg v-else-if="modelValue" width="12" height="12" viewBox="0 0 12 12" class="ud__checkbox__checked-svg" data-icon="CheckboxChecked">
          <path d="M9.589 2.903l.808.809a.35.35 0 010 .495L5.18 9.425a.35.35 0 01-.495 0l-2.981-2.98a.35.35 0 010-.496l.808-.808a.35.35 0 01.495 0l1.925 1.925 4.163-4.163a.35.35 0 01.495 0z" fill="currentColor" />
        </svg>
      </span>
    </span>
    <span v-if="!hideLabel && $slots.default" class="ui-checkbox__label performance-checkbox__label"><slot /></span>
  </label>
</template>

<style scoped>
.ui-checkbox { display: inline-grid; box-sizing: border-box; grid-template-columns: var(--ui-checkbox-size) minmax(0, 1fr); align-items: start; align-content: center; gap: var(--ui-checkbox-gap); min-height: var(--ui-toolbar-control-height); min-width: 0; max-width: 100%; color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--ui-checkbox-line-height); cursor: pointer; }
.ui-checkbox--compact { min-height: var(--ui-choice-target-size); }
.ui-checkbox--icon-only { grid-template-columns: var(--ui-checkbox-size); min-width: var(--ui-choice-target-size); justify-content: center; }
.ui-checkbox__label { min-width: 0; white-space: normal; overflow-wrap: anywhere; }
.ui-checkbox__control { position: relative; display: grid; place-items: center; margin-block: calc((var(--ui-checkbox-line-height) - var(--ui-checkbox-size)) / 2); width: var(--ui-checkbox-size); height: var(--ui-checkbox-size); }
.ui-checkbox__input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: inherit; }
.ui-checkbox__box { display: grid; place-items: center; box-sizing: border-box; width: 100%; height: 100%; border: var(--ui-control-border-width) solid var(--ui-checkbox-border); border-radius: var(--ui-checkbox-radius); background: var(--color-bg-card); color: var(--color-bg-card); pointer-events: none; }
.ui-checkbox__box svg { display: block; width: var(--ui-checkbox-icon-size); height: var(--ui-checkbox-icon-size); }
.ui-checkbox__box.is-marked { background: var(--ui-checkbox-checked); border-color: var(--ui-checkbox-checked); }
.ui-checkbox:not(.is-disabled, .is-readonly):hover .ui-checkbox__box { border-color: var(--ui-checkbox-hover); }
.ui-checkbox:not(.is-disabled, .is-readonly):hover .ui-checkbox__box.is-marked { background: var(--ui-checkbox-hover); }
.ui-checkbox:not(.is-disabled, .is-readonly):active .ui-checkbox__box { border-color: var(--ui-checkbox-active); }
.ui-checkbox:not(.is-disabled, .is-readonly):active .ui-checkbox__box.is-marked { background: var(--ui-checkbox-active); }
.ui-checkbox__input:focus-visible + .ui-checkbox__box { outline: var(--ui-radio-focus-width) solid var(--ui-checkbox-hover); outline-offset: var(--ui-radio-focus-width); }
.ui-checkbox:not(.is-disabled, .is-readonly) .ui-checkbox__input[aria-invalid='true'] + .ui-checkbox__box { border-color: var(--performance-field-error-color); }
.ui-checkbox.is-disabled { color: var(--color-text-disabled); cursor: not-allowed; }
.ui-checkbox.is-disabled .ui-checkbox__box { background: var(--color-surface-disabled); border-color: var(--ui-checkbox-disabled); color: var(--color-surface-disabled); }
.ui-checkbox.is-disabled .ui-checkbox__box.is-marked { background: var(--ui-checkbox-disabled); }
.ui-checkbox.is-readonly { cursor: default; }
</style>
