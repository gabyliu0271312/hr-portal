<script setup lang="ts">
withDefaults(defineProps<{ variant?: 'neutral' | 'yellow'; size?: 'default' | 'small' }>(), { variant: 'neutral', size: 'default' })
</script>

<template>
  <span class="ui-tag ud__tag ud__tag-rect" :class="[`ui-tag--${variant}`, `ud__tag-${variant}-option`, size === 'small' ? 'ui-tag--small ud__tag-sm' : 'ud__tag-md']">
    <span class="ui-tag__content ud__tag__content"><slot /></span>
  </span>
</template>

<style scoped>
.ui-tag { display: inline-flex; align-items: center; overflow: hidden; min-width: 0; min-height: var(--ui-tag-height); max-width: 100%; padding: 0 var(--ui-tag-padding-x); box-sizing: border-box; border-radius: var(--ui-tag-radius); background: var(--ui-tag-background); color: var(--ui-tag-text); font: var(--font-weight-normal) var(--ui-tag-font-size)/var(--ui-tag-line-height) var(--font-sans); white-space: nowrap; cursor: text; transition: var(--duration-base) var(--ease-standard); }
.ui-tag--small { min-height: var(--ui-tag-small-height); font-size: var(--font-size-xs); }
.ui-tag--small .ui-tag__content { line-height: var(--ui-tag-small-height); }
.ui-tag--yellow { background: var(--ui-tag-yellow-background); color: var(--ui-tag-yellow-text); }
.ui-tag__content { display: block; overflow: hidden; min-width: 0; box-sizing: border-box; color: inherit; font: inherit; line-height: var(--ui-tag-line-height); text-overflow: ellipsis; white-space: nowrap; word-break: keep-all; }
</style>
