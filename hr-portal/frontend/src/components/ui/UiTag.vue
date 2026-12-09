<script setup lang="ts">
withDefaults(defineProps<{ variant?: 'neutral' | 'neutral-filled' | 'yellow' | 'success' | 'blue' | 'danger'; size?: 'default' | 'small' | 'xs'; muted?: boolean }>(), { variant: 'neutral', size: 'default' })
</script>

<template>
  <span class="ui-tag ud__tag ud__tag-rect" :class="[`ui-tag--${variant}`, variant === 'blue' ? 'ud__tag-blue' : variant === 'yellow' ? 'ud__tag-yellow-option' : variant === 'danger' ? 'ud__tag-red' : 'ud__tag-neutral-option', size === 'xs' ? 'ui-tag--xs ud__tag-xs' : size === 'small' ? 'ui-tag--small ud__tag-sm' : 'ud__tag-md', { 'ui-tag--muted': muted }]">
    <span class="ui-tag__content ud__tag__content"><slot /></span>
  </span>
</template>

<style scoped>
.ui-tag { display: inline-flex; align-items: center; overflow: hidden; min-width: 0; min-height: var(--ui-tag-height); max-width: 100%; padding: 0 var(--ui-tag-padding-x); box-sizing: border-box; border-radius: var(--ui-tag-radius); background: var(--ui-tag-background); color: var(--ui-tag-text); font: var(--font-weight-normal) var(--ui-tag-font-size)/var(--ui-tag-line-height) var(--font-sans); white-space: nowrap; cursor: text; transition: var(--duration-base) var(--ease-standard); }
.ui-tag--small { min-height: var(--ui-tag-small-height); font-size: var(--font-size-xs); }
.ui-tag--small .ui-tag__content { line-height: var(--ui-tag-small-height); }
.ui-tag--xs { height: var(--ui-tag-xs-height); min-height: 0; padding-inline: var(--spacing-1); font-size: var(--font-size-xs); font-weight: var(--font-weight-medium); }
.ui-tag--xs .ui-tag__content { line-height: var(--ui-tag-xs-height); }
.ui-tag--muted { color: var(--color-text-tertiary); }
.ui-tag--neutral-filled { background: var(--color-surface-disabled); }
.ui-tag--blue { background: var(--ui-tag-blue-background); color: var(--color-primary-hover); }
.ui-tag--yellow { background: var(--ui-tag-yellow-background); color: var(--ui-tag-yellow-text); }
.ui-tag--success { background: var(--performance-member-status-delegation-background); color: var(--performance-role-status-active-text); }
.ui-tag--danger { background: var(--ui-tag-danger-background); color: var(--ui-tag-danger-text); }
.ui-tag__content { display: block; overflow: hidden; min-width: 0; box-sizing: border-box; color: inherit; font: inherit; line-height: var(--ui-tag-line-height); text-overflow: ellipsis; white-space: nowrap; word-break: keep-all; }
</style>
