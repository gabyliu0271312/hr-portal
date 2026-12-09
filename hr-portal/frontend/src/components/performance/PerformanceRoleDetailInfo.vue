<script setup lang="ts">
import { EditPen } from '@element-plus/icons-vue'
import type { PerformanceRoleListItem } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import UiSurface from '../ui/UiSurface.vue'
import PerformanceFunctionPermissionTree from './PerformanceFunctionPermissionTree.vue'

const props = defineProps<{ role: PerformanceRoleListItem }>()
const emit = defineEmits<{ edit: [] }>()
</script>

<template>
  <div class="role-detail-information">
    <UiSurface class="role-detail-basic" radius="all" min-width="0" shadow aria-labelledby="role-detail-basic-title">
      <header class="role-detail-basic-header">
        <h2 id="role-detail-basic-title">基本信息</h2>
        <UiButton variant="link" aria-label="编辑基本信息" @click="emit('edit')">
          <template #icon><EditPen /></template>编辑
        </UiButton>
      </header>
      <dl class="role-detail-fields">
        <div><dt>角色名称</dt><dd>{{ props.role.name }}</dd></div>
        <div><dt>描述</dt><dd>{{ props.role.description || '--' }}</dd></div>
      </dl>
    </UiSurface>
    <PerformanceFunctionPermissionTree class="role-detail-permissions" :model-value="props.role.function_permission_keys ?? []" summary />
  </div>
</template>

<style scoped>
.role-detail-information { display: grid; gap: var(--spacing-4); }
.role-detail-basic { border: var(--ui-control-border-width) solid transparent; }
.role-detail-basic-header { display: flex; align-items: center; justify-content: space-between; min-height: var(--ui-page-title-line-height); }
.role-detail-basic-header h2 { margin: 0; font: var(--font-weight-semibold) var(--font-size-lg)/var(--ui-tabs-line-height) var(--performance-ui-font-family); }
.role-detail-basic-header :deep(.performance-button__content) { gap: var(--spacing-1); }
.role-detail-basic-header svg { display: block; width: var(--font-size-md); height: var(--font-size-md); }
.role-detail-fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin: var(--spacing-4) 0 0; font: var(--font-weight-normal) var(--font-size-md)/var(--performance-popover-line-height) var(--performance-ui-font-family); }
.role-detail-fields > div { display: grid; gap: var(--spacing-2); align-content: start; padding-inline-end: var(--spacing-2); }
.role-detail-fields dt { color: var(--performance-text-secondary); }
.role-detail-fields dd { margin: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
.role-detail-permissions { width: 100%; }
</style>
