<script setup lang="ts">
import { computed } from 'vue'
import type { PerformanceRoleListItem } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import UiPageHeader from '../ui/UiPageHeader.vue'
import UiTag from '../ui/UiTag.vue'
import PerformanceDisabledReason from './PerformanceDisabledReason.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'

const props = defineProps<{ role?: PerformanceRoleListItem | null; pending?: boolean }>()
const emit = defineEmits<{ back: []; edit: []; status: []; remove: [] }>()
const deleteReason = computed(() => props.role?.is_system
  ? '系统创建的角色不支持删除'
  : props.role?.is_active ? '需要先停用角色，再进行删除' : '')
</script>

<template>
  <UiPageHeader :title="role?.name ?? '角色详情'" embedded @back="emit('back')">
    <template v-if="role" #subtitle>
      <UiTag size="small" :variant="role.is_active ? 'success' : 'danger'">{{ role.is_active ? '已启用' : '已停用' }}</UiTag>
    </template>
    <template v-if="role" #actions>
      <UiButton :disabled="pending" @click="emit('edit')">编辑</UiButton>
      <PerformanceDisabledReason :disabled="role.is_system" reason="系统创建的角色不支持停用">
        <UiButton :disabled="role.is_system || pending" @click="emit('status')">{{ role.is_active ? '停用' : '启用' }}</UiButton>
      </PerformanceDisabledReason>
      <el-dropdown trigger="hover" placement="bottom-end" :show-arrow="false" :disabled="pending" popper-class="performance-role-detail-menu">
        <PerformanceIconButton class="role-detail-more" variant="outlined" icon="MoreOutlined" label="更多操作" :disabled="pending" />
        <template #dropdown>
          <el-dropdown-menu>
            <PerformanceDisabledReason :disabled="Boolean(deleteReason)" :reason="deleteReason">
              <el-dropdown-item :disabled="Boolean(deleteReason) || pending" @click="emit('remove')">删除</el-dropdown-item>
            </PerformanceDisabledReason>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </template>
  </UiPageHeader>
</template>

<style scoped>
.role-detail-more.is-outlined { width: var(--performance-button-height); }
.role-detail-more.is-outlined svg { width: var(--performance-cycle-more-icon-size); height: var(--performance-cycle-more-icon-size); }
.role-detail-more[aria-expanded='true'] { background: var(--performance-button-secondary-hover-background); }
:global(.performance-role-detail-menu.el-popper) { border-color: var(--performance-popover-border); border-radius: var(--performance-button-radius); box-shadow: var(--performance-popover-shadow); }
:global(.performance-role-detail-menu .el-dropdown-menu) { padding: var(--performance-dropdown-menu-padding-y) var(--performance-dropdown-menu-padding-y); border-radius: var(--performance-button-radius); }
:global(.performance-role-detail-menu .el-dropdown-menu__item) { padding: var(--spacing-1) var(--spacing-2); border-radius: var(--radius-sm); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-popover-line-height) var(--font-sans); }
:global(.performance-role-detail-menu .el-dropdown-menu__item.is-disabled) { color: var(--performance-button-link-disabled-color); cursor: not-allowed; }
</style>
