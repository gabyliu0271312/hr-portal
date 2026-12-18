<template>
  <UiTable
    :columns="columns"
    :rows="rows"
    row-key="id"
    :loading="loading"
    :empty-text="emptyText"
    :sticky-header-top="0"
    :aria-label="mode === 'cc' ? '成本中心' : '组织架构'"
  >
    <template #cell="{ row, column, value }">
      <div
        v-if="column.key === 'name'"
        class="org-table__name"
        :style="{ paddingLeft: `calc(${row.depth} * var(--ui-tree-indent))` }"
      >
        <UiButton
          v-if="row.children.length"
          variant="link"
          class="org-table__expand"
          :aria-expanded="isExpanded(row)"
          :aria-label="`${isExpanded(row) ? '收起' : '展开'}${row.name}`"
          @click="setExpanded(row, !isExpanded(row))"
          @keydown.right.prevent="setExpanded(row, true)"
          @keydown.left.prevent="setExpanded(row, false)"
        >
          <svg :class="{ 'is-collapsed': !isExpanded(row) }" viewBox="0 0 24 24" fill="none" data-icon="ExpandDownFilled" aria-hidden="true">
            <path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor" />
          </svg>
        </UiButton>
        <span v-else class="org-table__expand org-table__expand--placeholder" aria-hidden="true"></span>
        <span class="org-table__label" :title="row.name">{{ row.name }}</span>
        <el-tag v-if="!row.is_active" type="info" size="small" class="org-table__inactive">停用</el-tag>
      </div>
      <span v-else-if="column.key === 'synced_at'" class="org-table__time">{{ formatDisplayDateTime(row.synced_at) }}</span>
      <span v-else-if="column.key === 'action' && mode === 'cc'" class="org-table__actions">
        <PermissionButton v-if="canEdit && row.editable_fields?.length" menu="people.cost_center" op="U" variant="link" :aria-label="`编辑${row.name}`" @click.stop="$emit('edit', row)">编辑</PermissionButton>
        <PermissionButton v-if="canAddChild" menu="people.cost_center" op="C" variant="link" :aria-label="`为${row.name}添加子成本中心`" @click.stop="$emit('add-child', row)">添加子成本中心</PermissionButton>
        <PermissionButton v-if="canDelete && row.code !== 'root costcenter'" menu="people.cost_center" op="D" variant="link" :aria-label="`删除${row.name}`" @click.stop="$emit('delete', row)">删除</PermissionButton>
        <span v-if="(!canEdit || !row.editable_fields?.length) && !canAddChild && (!canDelete || row.code === 'root costcenter')" class="org-table__action-placeholder">只读</span>
      </span>
      <span v-else-if="column.key === 'action'" class="org-table__action-placeholder">--</span>
      <template v-else>{{ value ?? '--' }}</template>
    </template>
  </UiTable>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TreeNode } from '@/api/data'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import { formatDisplayDateTime } from '@/utils/datetime'

const props = withDefaults(defineProps<{
  nodes: TreeNode[]; searching?: boolean; mode?: 'org' | 'cc';
  loading?: boolean; emptyText?: string; revealId?: number;
  canEdit?: boolean; canAddChild?: boolean; canDelete?: boolean;
}>(), { mode: 'org' })
defineEmits<{ edit: [row: TreeNode]; 'add-child': [row: TreeNode]; delete: [row: TreeNode] }>()

const columns = computed<UiTableColumn[]>(() => props.mode === 'cc'
  ? [
      { key: 'name', label: '名称', width: 220, fixed: 'left' },
      { key: 'code', label: '编码', minWidth: 180 },
      { key: 'synced_at', label: '更新时间', minWidth: 180 },
      { key: 'action', label: '操作', width: 194, fixed: 'right' },
    ]
  : [
      { key: 'name', label: '名称', width: 220, fixed: 'left' },
      { key: 'manager', label: '部门负责人', minWidth: 150 },
      { key: 'hrbp', label: '部门 HRBP', minWidth: 150 },
      { key: 'employee_count', label: '人数', minWidth: 100 },
      { key: 'updated_by', label: '更新人', minWidth: 150 },
      { key: 'synced_at', label: '更新时间', minWidth: 150 },
      { key: 'action', label: '操作', width: 194, fixed: 'right' },
    ])

const expandedKeys = ref(new Set<number>())
function isExpanded(row: TreeNode) {
  return expandedKeys.value.has(row.id)
}
function setExpanded(row: TreeNode, expanded: boolean) {
  if (expanded) expandedKeys.value.add(row.id)
  else expandedKeys.value.delete(row.id)
}

watch([() => props.nodes, () => props.searching], ([nodes, searching], [previous, wasSearching]) => {
  if (props.mode === 'org' && !searching && !wasSearching && previous?.[0]?.children.length && previous[0].id === nodes[0]?.id) return
  const keys = new Set<number>()
  function expand(list: TreeNode[]) {
    for (const node of list) {
      if (!node.children.length) continue
      keys.add(node.id)
      if (searching) expand(node.children)
    }
  }
  expand(nodes)
  if (!searching && props.revealId != null) {
    function reveal(node: TreeNode): boolean {
      if (node.id === props.revealId) return true
      if (!node.children.some(reveal)) return false
      keys.add(node.id)
      return true
    }
    nodes.some(reveal)
  }
  expandedKeys.value = keys
}, { immediate: true })

const rows = computed(() => {
  const visible: (TreeNode & { depth: number })[] = []
  function walk(nodes: TreeNode[], depth: number) {
    for (const node of nodes) {
      visible.push({ ...node, depth })
      if (isExpanded(node)) walk(node.children, depth + 1)
    }
  }
  walk(props.nodes, 0)
  return visible
})
</script>

<style scoped>
.org-table__name { display: flex; align-items: center; gap: var(--ui-tree-expand-gap); min-width: 0; height: var(--ui-tree-name-height); box-sizing: border-box; }
.org-table__name .org-table__expand { width: var(--ui-tree-expand-size); height: var(--ui-tree-expand-size); flex: 0 0 var(--ui-tree-expand-size); border-radius: var(--ui-tree-expand-radius); color: var(--ui-tree-expand-color); }
.org-table__expand:hover { background: var(--ui-tree-expand-hover-background); }
.org-table__expand svg { width: var(--ui-tree-expand-icon-size); height: var(--ui-tree-expand-icon-size); transition: transform var(--motion-duration-standard) var(--motion-easing-standard); }
.org-table__expand svg.is-collapsed { transform: rotate(-90deg); }
.org-table__expand--placeholder { pointer-events: none; }
.org-table__label { overflow: hidden; min-width: 0; flex: 1; color: var(--color-text-primary); font: inherit; text-align: left; text-overflow: ellipsis; white-space: nowrap; }
.org-table__time { color: var(--color-text-regular); font: inherit; }
.org-table__inactive { margin-left: var(--ui-tree-tag-gap); }
.org-table__action-placeholder { color: var(--color-text-placeholder); }
.org-table__actions { display: inline-flex; align-items: center; gap: var(--spacing-1); }
</style>
