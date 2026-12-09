<template>
  <label class="search-input ui-field-state" :class="`is-${variant}`" :aria-disabled="disabled || undefined" :style="{ width }">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" class="search-input__icon" aria-hidden="true">
      <path d="M16.473 17.887A9.46 9.46 0 0 1 10.5 20a9.5 9.5 0 1 1 9.5-9.5 9.46 9.46 0 0 1-2.113 5.973l3.773 3.773a.996.996 0 0 1-.007 1.407.996.996 0 0 1-1.407.007l-3.773-3.773ZM18 10.5a7.5 7.5 0 1 0-15 0 7.5 7.5 0 0 0 15 0Z" fill="currentColor" />
    </svg>
    <input
      ref="input"
      :value="modelValue"
      :placeholder="placeholder"
      :aria-label="ariaLabel"
      :disabled="disabled"
      @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
      @keyup.enter="emit('search')"
    />
    <UiButton v-if="modelValue && !disabled" class="search-input__clear" variant="text" aria-label="清除搜索" @click="clearSearch">×</UiButton>
  </label>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import UiButton from '../ui/UiButton.vue'

const input = ref<HTMLInputElement | null>(null)

withDefaults(defineProps<{
  modelValue: string
  placeholder: string
  width?: string
  variant?: 'default' | 'compact'
  ariaLabel?: string
  disabled?: boolean
}>(), {
  width: 'var(--search-input-width)',
  ariaLabel: '搜索',
  disabled: false,
  variant: 'default',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  search: []
  clear: []
}>()

function clearSearch() {
  input.value?.focus()
  emit('update:modelValue', '')
  emit('clear')
}
</script>

<style scoped>
.search-input { display: inline-flex; align-items: center; box-sizing: border-box; min-width: 0; height: var(--ui-search-height); padding: var(--ui-search-padding-y) var(--ui-search-padding-right) var(--ui-search-padding-y) var(--input-padding-x); border-radius: var(--control-radius); }
.search-input:not([aria-disabled]) { background: var(--color-bg-card); color: var(--color-text-primary); }
.search-input.is-compact { height: var(--input-compact-height); }
.search-input__icon { flex: 0 0 var(--icon-size); width: var(--icon-size); height: var(--icon-size); color: var(--color-text-secondary); }
.search-input[aria-disabled='true'] .search-input__icon { color: inherit; }
.search-input input { min-width: 0; flex: 1; height: var(--input-line-height); margin-left: var(--field-label-gap); padding: 0; border: 0; outline: 0; background: transparent; color: inherit; font: inherit; line-height: var(--input-line-height); }
.search-input input:disabled { cursor: not-allowed; }
.search-input .search-input__clear { flex: 0 0 var(--icon-size); width: var(--icon-size); height: var(--icon-size); padding: 0; border: 0; border-radius: var(--button-radius); color: var(--ui-field-placeholder-text); font-size: var(--font-size-lg); line-height: var(--icon-size); }
.search-input .search-input__clear:hover:not(:disabled) { background: var(--color-surface-disabled); color: var(--color-action-primary-hover); }
.search-input .search-input__clear:focus-visible { outline: var(--ui-control-border-width) solid var(--control-focus-border); box-shadow: none; }
.search-input .search-input__clear:active:not(:disabled) { background: var(--color-primary-light); color: var(--color-primary-active); }
</style>
