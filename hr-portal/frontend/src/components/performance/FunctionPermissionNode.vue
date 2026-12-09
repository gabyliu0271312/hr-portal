<template>
  <div class="permission-node" :class="{ 'permission-node--disabled': disabled, 'permission-node--summary': summary }" role="treeitem" :aria-level="level" :aria-expanded="hasChildren ? expandedKeys.has(node.key) : undefined">
    <span v-for="index in level - 1" :key="index" class="tree-indent" aria-hidden="true" />
    <span class="tree-expand-slot">
      <PerformanceExpandButton
        v-if="hasChildren"
        :expanded="expandedKeys.has(node.key)"
        :label="`${expandedKeys.has(node.key) ? '收起' : '展开'}${node.label}`"
        variant="table"
        @toggle="emit('toggle-expand', node.key)"
      />
    </span>
    <span v-if="summary" class="tree-checkbox-label">{{ node.label }}</span>
    <UiCheckbox
      v-else
      class="tree-checkbox-label"
      :model-value="checked"
      :indeterminate="partial"
      :disabled="disabled"
      compact
      @update:model-value="emit('toggle-select', node)"
    >{{ node.label }}</UiCheckbox>
    <PerformanceInfoPopover v-if="node.info" class="tree-info-popover" :content="node.info" icon-color="var(--performance-info-icon-color)" />
  </div>
  <div v-if="hasChildren && expandedKeys.has(node.key)" class="permission-children" :class="{ 'permission-children--summary': summary }" role="group">
    <FunctionPermissionNode
      v-for="child in node.children"
      :key="child.key"
      :node="child"
      :level="level + 1"
      :expanded-keys="expandedKeys"
      :selected-keys="selectedKeys"
      :disabled-keys="disabledKeys"
      :summary="summary"
      @toggle-expand="emit('toggle-expand', $event)"
      @toggle-select="emit('toggle-select', $event)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import PerformanceExpandButton from './PerformanceExpandButton.vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import type { FunctionPermissionTreeNode } from './PerformanceFunctionPermissionTree.vue'

const props = withDefaults(defineProps<{
  node: FunctionPermissionTreeNode
  level?: number
  expandedKeys: Set<string>
  selectedKeys: Set<string>
  disabledKeys: Set<string>
  summary?: boolean
}>(), { level: 1 })

const emit = defineEmits<{
  'toggle-expand': [key: string]
  'toggle-select': [node: FunctionPermissionTreeNode]
}>()

const hasChildren = computed(() => Boolean(props.node.children?.length))
function leafKeys(node: FunctionPermissionTreeNode): string[] {
  if (!node.children?.length) return [node.key]
  return node.children.flatMap(leafKeys)
}
const nodeLeafKeys = computed(() => leafKeys(props.node))
const disabled = computed(() => nodeLeafKeys.value.every(key => props.disabledKeys.has(key)))
const selectedLeafCount = computed(() => nodeLeafKeys.value.filter(key => props.selectedKeys.has(key)).length)
const checked = computed(() => selectedLeafCount.value === nodeLeafKeys.value.length)
const partial = computed(() => selectedLeafCount.value > 0 && !checked.value)
</script>

<style scoped>
.permission-node { display: flex; min-width: 0; min-height: var(--performance-tree-node-height); align-items: center; margin: var(--ui-control-border-width) var(--spacing-1); padding: var(--spacing-1) var(--spacing-2); border-radius: var(--radius-sm); transition: background-color var(--duration-fast) var(--ease-standard); }
.permission-node:not(.permission-node--disabled):hover { background: var(--ui-tree-expand-hover-background); }
.permission-node--summary .tree-indent, .permission-node--summary .tree-expand-slot { flex-basis: var(--performance-tree-indent); }
.permission-node--summary .tree-checkbox-label { margin-inline-start: var(--spacing-1); }
.tree-indent, .tree-expand-slot { flex: 0 0 var(--performance-authorization-tree-indent); }
.tree-expand-slot { display: grid; place-items: center; }
.tree-checkbox-label { flex: 0 1 auto; min-width: 0; }
.tree-info-popover { margin-left: var(--performance-info-icon-gap); color: var(--performance-info-icon-color); }
.permission-children { display: grid; gap: var(--performance-tree-row-gap); }
.permission-children--summary { gap: 0; }
</style>
