<template>
  <div class="permission-node" role="treeitem" :aria-level="level" :aria-expanded="hasChildren ? expandedKeys.has(node.key) : undefined">
    <span v-for="index in level - 1" :key="index" class="tree-indent" aria-hidden="true" />
    <button
      v-if="hasChildren"
      class="tree-expand-button"
      :class="{ expanded: expandedKeys.has(node.key) }"
      type="button"
      :aria-label="`${expandedKeys.has(node.key) ? '收起' : '展开'}${node.label}`"
      :aria-expanded="expandedKeys.has(node.key)"
      @click.stop="emit('toggle-expand', node.key)"
    >
      <svg viewBox="0 0 24 24" aria-hidden="true" data-icon="ExpandDownFilled"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" /></svg>
    </button>
    <span v-else class="tree-expand-placeholder" aria-hidden="true" />
    <UiCheckbox
      class="tree-checkbox-label"
      :model-value="checked"
      :indeterminate="partial"
      :disabled="disabled"
      @update:model-value="emit('toggle-select', node)"
    >{{ node.label }}</UiCheckbox>
    <PerformanceInfoPopover v-if="node.info" class="tree-info-popover" :content="node.info" icon-color="var(--performance-info-icon-color)" />
  </div>
  <div v-if="hasChildren && expandedKeys.has(node.key)" class="permission-children" role="group">
    <FunctionPermissionNode
      v-for="child in node.children"
      :key="child.key"
      :node="child"
      :level="level + 1"
      :expanded-keys="expandedKeys"
      :selected-keys="selectedKeys"
      :disabled-keys="disabledKeys"
      @toggle-expand="emit('toggle-expand', $event)"
      @toggle-select="emit('toggle-select', $event)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import type { FunctionPermissionTreeNode } from './PerformanceFunctionPermissionTree.vue'

const props = withDefaults(defineProps<{
  node: FunctionPermissionTreeNode
  level?: number
  expandedKeys: Set<string>
  selectedKeys: Set<string>
  disabledKeys: Set<string>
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
.permission-node { display: flex; position: relative; min-width: 0; min-height: 30px; align-items: center; margin: 1px 3px; padding: 4px 8px; border-radius: 4px; color: var(--color-text-primary); cursor: pointer; font-size: 14px; line-height: 22px; transition: background-color .12s cubic-bezier(.34,.69,.1,1); }
.permission-node:hover { background: rgba(31, 35, 41, .08); }
.tree-indent { width: 24px; height: 1px; flex: 0 0 24px; }
.tree-expand-placeholder { width: 24px; height: 24px; flex: 0 0 24px; }
.tree-expand-button { display: flex; width: 24px; height: 24px; flex: 0 0 24px; align-items: center; justify-content: center; margin-right: 3px; padding: 3px; border: 0; border-radius: 4px; background: transparent; color: var(--color-text-tertiary); cursor: pointer; }
.tree-expand-button svg { width: 10px; height: 10px; fill: currentColor; transform: rotate(-90deg); transition: transform .2s cubic-bezier(.34,.69,.1,1); }
.tree-expand-button.expanded svg { transform: rotate(0deg); }
.tree-expand-button:hover, .tree-expand-button:focus-visible { background: rgba(31, 35, 41, .08); outline: 0; }
.tree-checkbox-label { flex: 0 1 auto; min-width: 0; }
.tree-info-popover { margin-left: var(--performance-info-icon-gap); color: var(--performance-info-icon-color); }
.permission-children { display: grid; gap: 2px; }
</style>
