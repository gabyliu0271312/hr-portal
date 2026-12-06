<template>
  <PerformanceSurfaceCard variant="workbench" framed class="side-card quick-card">
    <h2 class="quick-title">快捷入口</h2>
    <div v-for="group in groups" :key="group.label" class="quick-group">
      <div class="quick-group-label">{{ group.label }}</div>
      <a v-for="item in group.items" :key="item.key || item.label" class="quick-link" :href="item.href"
        :target="item.external ? '_blank' : undefined" :rel="item.external ? 'noreferrer' : undefined"
        @click="item.route && $emit('navigate', item.href, $event, item.route)">
        <span class="quick-icon-slot" :class="item.tone" aria-hidden="true"><component :is="item.icon" /></span>
        <span class="quick-link-text">{{ item.label }}</span>
        <RightOutlinedIcon class="chevron" />
      </a>
    </div>
  </PerformanceSurfaceCard>
</template>

<script setup lang="ts">
import type { Component } from 'vue'
import type { RouteLocationRaw } from 'vue-router'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import RightOutlinedIcon from './RightOutlinedIcon.vue'

export interface WorkbenchLinkGroup {
  label: string
  items: { key?: number; label: string; href: string; icon: Component; external?: boolean; tone?: 'is-success' | 'is-warning'; route?: RouteLocationRaw }[]
}

defineProps<{ groups: WorkbenchLinkGroup[] }>()
defineEmits<{ navigate: [href: string, event: MouseEvent, route?: RouteLocationRaw] }>()
</script>

<style scoped>
.quick-title { margin: 0 0 var(--spacing-3); color: var(--color-text-primary); font-size: var(--performance-page-title-size); font-weight: var(--font-weight-semibold); line-height: var(--performance-button-line-height); }
.quick-group + .quick-group { margin-top: var(--spacing-3); }
.quick-group-label { color: var(--color-text-tertiary); font-size: var(--font-size-md); line-height: var(--performance-button-line-height); }
.quick-link { display: flex; align-items: center; gap: var(--spacing-2); margin-inline: calc(-1 * var(--spacing-2)); padding: var(--spacing-1) var(--spacing-2); border-radius: var(--radius-sm); color: var(--color-text-primary); text-decoration: none; }
.quick-link:hover { background: var(--ui-page-background); }
.quick-link:focus-visible { outline: 0; box-shadow: var(--performance-button-focus-ring); }
.quick-icon-slot { display: grid; width: var(--spacing-4); flex: 0 0 var(--spacing-4); place-items: center; color: var(--color-primary); }
.quick-icon-slot :deep(svg) { display: block; width: var(--spacing-4); height: var(--spacing-4); }
.quick-icon-slot.is-success { color: var(--performance-status-active); }
.quick-icon-slot.is-warning { color: var(--performance-workbench-quick-warning); }
.quick-link-text { min-width: 0; overflow: hidden; flex: 1; font-size: var(--font-size-md); line-height: var(--performance-button-line-height); text-overflow: ellipsis; white-space: nowrap; }
.chevron { display: block; width: var(--spacing-3); height: var(--spacing-3); flex: 0 0 var(--spacing-3); color: var(--color-text-placeholder); }
</style>
