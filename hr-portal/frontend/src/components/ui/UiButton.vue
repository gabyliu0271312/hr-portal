<script setup lang="ts">
withDefaults(defineProps<{
  variant?: 'primary' | 'secondary' | 'outline-primary' | 'outline-danger' | 'text' | 'link' | 'danger' | 'continue' | 'notice-action'
  size?: 'default' | 'small'
  href?: string
  type?: 'button' | 'submit' | 'reset'
  disabled?: boolean
  loading?: boolean
  ariaLabel?: string
}>(), {
  variant: 'secondary',
  size: 'default',
  type: 'button',
  disabled: false,
  loading: false,
  ariaLabel: undefined,
})

defineEmits<{ click: [event: MouseEvent] }>()
</script>

<template>
  <component
    :is="href && !disabled && !loading ? 'a' : 'button'"
    class="performance-button"
    :class="[`performance-button--${variant}`, { 'is-small': size === 'small', 'is-loading': loading }]"
    :href="!disabled && !loading ? href : undefined"
    :type="href && !disabled && !loading ? undefined : type"
    :disabled="disabled || loading || undefined"
    :aria-label="ariaLabel"
    :aria-busy="loading || undefined"
    @click="$emit('click', $event)"
  >
    <span v-if="loading && (variant !== 'notice-action' || !$slots.icon)" class="performance-button__spinner" aria-hidden="true" />
    <span class="performance-button__content">
      <span v-if="$slots.icon" class="performance-button__icon" aria-hidden="true">
        <span v-if="loading && variant === 'notice-action'" class="performance-button__spinner" />
        <slot v-else name="icon" />
      </span>
      <slot />
    </span>
  </component>
</template>

<style scoped>
.performance-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: var(--performance-button-min-width);
  height: var(--performance-button-height);
  padding: var(--spacing-1) var(--performance-button-padding-x);
  box-sizing: border-box;
  border: var(--ui-control-border-width) solid transparent;
  border-radius: var(--performance-button-radius);
  font: var(--performance-button-font-weight) var(--performance-button-font-size)/var(--performance-button-line-height) var(--font-sans);
  white-space: nowrap;
  text-decoration: none;
  cursor: pointer;
  transition: color var(--duration-fast) var(--ease-standard), background-color var(--duration-fast) var(--ease-standard), border-color var(--duration-fast) var(--ease-standard);
}
.performance-button__content { display: inline-flex; align-items: center; min-width: 0; }
.performance-button.is-small { height: var(--performance-button-height-small); line-height: var(--performance-button-line-height-small); }
.performance-button:focus-visible { outline: 0; box-shadow: var(--performance-button-focus-ring); }
.performance-button:disabled { cursor: not-allowed; }
.performance-button:where(:not(.performance-button--text, .performance-button--link)):disabled { opacity: var(--ui-control-disabled-opacity); }
.performance-button--primary { border-color: var(--performance-button-primary-background); background: var(--performance-button-primary-background); color: var(--performance-button-primary-text); }
.performance-button--primary:hover:not(:disabled) { border-color: var(--performance-button-primary-hover-background); background: var(--performance-button-primary-hover-background); }
.performance-button--primary:active:not(:disabled) { border-color: var(--performance-button-primary-active-background); background: var(--performance-button-primary-active-background); }
.performance-button--primary:disabled { border-color: var(--performance-button-primary-disabled-background); background: var(--performance-button-primary-disabled-background); color: var(--performance-button-primary-disabled-text, var(--color-text-disabled)); opacity: var(--performance-button-primary-disabled-opacity); }
.performance-button--secondary { border-color: var(--performance-button-secondary-border); background: var(--performance-button-secondary-background); color: var(--performance-button-secondary-text); }
.performance-button--outline-primary { border-color: var(--performance-button-outline-primary-border); background: var(--performance-button-outline-primary-background); color: var(--performance-button-outline-primary-text); }
.performance-button--outline-primary:hover:not(:disabled) { background: var(--performance-button-outline-primary-hover-background); }
.performance-button--secondary:hover:not(:disabled) { background: var(--performance-button-secondary-hover-background); }
.performance-button--secondary:active:not(:disabled) { background: var(--performance-button-secondary-active-background); }
.performance-button--outline-primary:active:not(:disabled) { background: var(--performance-button-outline-primary-active-background); }
.performance-button--continue { border-color: var(--performance-button-continue-border); background: var(--performance-button-continue-background); color: var(--performance-button-continue-text); }
.performance-button--continue:hover:not(:disabled) { border-color: var(--performance-button-continue-hover-border); background: var(--performance-button-continue-hover-background); }
.performance-button--notice-action {
  height: var(--performance-button-notice-action-height);
  padding: 0 var(--performance-button-notice-action-padding-x);
  border: 0;
  background: var(--performance-button-secondary-background);
  color: var(--color-primary-active);
  font-size: var(--font-size-xs);
}
.performance-button--notice-action .performance-button__content { gap: var(--spacing-1); }
.performance-button--notice-action .performance-button__icon { display: inline-flex; }
.performance-button--notice-action .performance-button__icon > .performance-button__spinner {
  box-sizing: border-box;
  width: var(--font-size-xs);
  height: var(--font-size-xs);
  margin: 0;
}
.performance-button--notice-action:hover:not(:disabled) { background: var(--performance-button-outline-primary-hover-background); }
.performance-button--notice-action:active:not(:disabled) { background: var(--performance-button-outline-primary-active-background); }
.performance-button--text { min-width: 0; padding-inline: var(--spacing-1); border-color: transparent; background: transparent; color: var(--performance-button-text-color); }
.performance-button--text:hover:not(:disabled) { background: var(--performance-button-text-hover-background); }
.performance-button--text:active:not(:disabled) { background: var(--performance-button-text-active-background); }
.performance-button--link { min-width: 0; height: var(--performance-button-line-height); padding: 0; border: 0; background: transparent; color: var(--performance-button-text-color); }
.performance-button--link:hover:not(:disabled), .performance-button--link:focus-visible:not(:disabled) { color: var(--performance-button-link-hover-color); }
.performance-button--link:active:not(:disabled) { color: var(--performance-button-link-active-color); }
.performance-button--text:disabled, .performance-button--link:disabled { color: var(--performance-button-link-disabled-color); }
.performance-button--outline-danger { border-color: var(--color-text-danger-strong); color: var(--color-text-danger-strong); background: var(--color-bg-card); }
.performance-button--outline-danger:hover:not(:disabled) { background: var(--performance-button-danger-outline-hover-background); }
.performance-button--danger { border-color: var(--performance-button-danger-background); background: var(--performance-button-danger-background); color: var(--performance-button-danger-text); }
.performance-button--danger:hover:not(:disabled) { border-color: var(--performance-button-danger-hover-background); background: var(--performance-button-danger-hover-background); }
.performance-button__spinner { width: var(--spacing-3); height: var(--spacing-3); margin-right: var(--spacing-2); border: calc(2 * var(--ui-control-border-width)) solid currentColor; border-right-color: transparent; border-radius: 50%; animation: performance-button-spin var(--performance-button-spin-duration) linear infinite; }
@keyframes performance-button-spin { to { transform: rotate(360deg); } }
</style>
