<template>
  <div class="performance-brand" :class="`performance-brand--${theme}`" :aria-label="label">
    <span class="brand-mark" aria-hidden="true">
      <svg viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
        <g clip-path="url(#performance-brand-clip)">
          <path d="M5.988 13.97a2.708 2.708 0 1 0 0-5.415 2.708 2.708 0 0 0 0 5.416ZM14.329 7.416a2.708 2.708 0 1 0 0-5.416 2.708 2.708 0 0 0 0 5.416Z" fill="var(--color-primary)"/>
          <path d="M22.704 10.974a2.708 2.708 0 1 0 0-5.416 2.708 2.708 0 0 0 0 5.416ZM8.979 24.425C7.126 23.902 3 21.567 3 18.085v.088c0-1.914 1.389-3.376 3.13-3.376 1.74 0 2.849 1.41 2.849 3.14v6.488ZM17.349 25.107a9.6 9.6 0 0 1-6.04 0v-13.85a3.02 3.02 0 1 1 6.04 0v13.85Z" fill="var(--color-primary)"/>
          <path d="M19.684 24.416V14.82a3.022 3.022 0 0 1 3.029-3.02 3.02 3.02 0 0 1 3.02 3.02v.949c-.007 5.292-2.713 7.497-6.049 8.648Z" fill="var(--performance-brand-accent)"/>
        </g>
        <defs><clipPath id="performance-brand-clip"><path fill="#fff" d="M0 0h28v28H0z"/></clipPath></defs>
      </svg>
    </span>
    <span class="brand-divider" aria-hidden="true"></span>
    <span class="brand-name">{{ label }}</span>
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ label?: string; theme?: 'light' | 'dark' }>(), {
  label: '创梦绩效',
  theme: 'light',
})
</script>

<style scoped>
.performance-brand { display: inline-flex; flex: none; align-items: center; margin-inline: var(--spacing-2); white-space: nowrap; }
.brand-mark, .brand-mark svg { display: block; width: var(--performance-brand-mark-size); height: var(--performance-brand-mark-size); }
.brand-divider { width: var(--ui-control-border-width); height: var(--performance-brand-mark-size); margin-inline: var(--spacing-2); background: var(--performance-brand-divider-color); }
.brand-name { color: var(--perf-n-900); }
.performance-brand--light .brand-divider { width: var(--performance-workbench-hairline); }
.performance-brand--light .brand-name { font-size: var(--font-size-lg); font-weight: var(--font-weight-medium); line-height: var(--line-height-base); }
.performance-brand--dark .brand-divider { background: var(--performance-brand-dark-divider-color); }
.performance-brand--dark .brand-name { color: var(--performance-brand-dark-text); }
</style>
