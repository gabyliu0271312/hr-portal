<template>
  <UiSurface class="function-permission-card" :class="{ 'function-permission-card--summary': summary }" role="region" aria-labelledby="function-permission-title" radius="all" min-width="0" shadow>
    <h2 id="function-permission-title">功能权限</h2>
    <p v-if="!summary" class="function-permission-description">选择该角色在系统中看到的模块入口、菜单、列表等</p>
    <p v-else-if="!visibleNodes.length" class="function-permission-description">暂无功能权限</p>

    <div v-if="visibleNodes.length" class="function-tree" role="tree" aria-label="功能权限选项">
      <FunctionPermissionNode
        v-for="node in visibleNodes"
        :key="node.key"
        :node="node"
        :summary="summary"
        :expanded-keys="expandedKeys"
        :selected-keys="selectedKeys"
        :disabled-keys="disabledKeys"
        @toggle-expand="toggleExpand"
        @toggle-select="toggleSelect"
      />
    </div>
  </UiSurface>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import UiSurface from '../ui/UiSurface.vue'
import FunctionPermissionNode from './FunctionPermissionNode.vue'

export interface FunctionPermissionTreeNode {
  key: string
  label: string
  info?: string
  children?: FunctionPermissionTreeNode[]
}

const props = withDefaults(defineProps<{
  modelValue: string[]
  disabledKeys?: string[]
  summary?: boolean
}>(), {
  disabledKeys: () => [],
})

const emit = defineEmits<{
  'update:modelValue': [value: string[]]
}>()

const nodes: FunctionPermissionTreeNode[] = [
  {
    key: 'performance.backend',
    label: '绩效后台',
    children: [
      { key: 'performance.backend.cycles-projects', label: '周期与项目' },
      {
        key: 'performance.backend.people-groups',
        label: '人员组管理',
        children: [
          { key: 'performance.backend.people-groups.cycle', label: '周期级人员组管理', info: '周期内人员组配置' },
          { key: 'performance.backend.people-groups.project', label: '关联评估项目的人员组管理', info: '评估项目关联人员组配置' },
        ],
      },
      { key: 'performance.backend.metrics', label: '指标库' },
      { key: 'performance.backend.metric-templates', label: '指标模版' },
      { key: 'performance.backend.templates', label: '绩效模板' },
      { key: 'performance.backend.evaluation-questions', label: '评估题管理' },
      { key: 'performance.backend.permissions', label: '权限管理' },
      { key: 'performance.backend.subject-visibility', label: '被评估人信息可见性设置' },
      { key: 'performance.backend.system', label: '系统设置' },
    ],
  },
  {
    key: 'performance.frontend',
    label: '绩效前台',
    children: [
      { key: 'performance.frontend.progress', label: '进度管理与催办' },
      { key: 'performance.frontend.result-open', label: '开通绩效结果' },
      { key: 'performance.frontend.data-view', label: '绩效数据查看（列表/报表/矩阵/详情）' },
      { key: 'performance.frontend.export-members', label: '导出成员列表' },
      { key: 'performance.frontend.export-details', label: '导出绩效详情' },
      { key: 'performance.frontend.manage-evaluatees', label: '添加/删除/转移被评估人' },
      { key: 'performance.frontend.manage-reviewers-360', label: '添加/删除360 评估人' },
      { key: 'performance.frontend.authorize-evaluation-tasks', label: '评估任务授权/转交' },
      { key: 'performance.frontend.authorize-calibration-tasks', label: '校准任务授权' },
    ],
  },
]

const expandedKeys = ref(new Set<string>([
  'performance.backend',
  'performance.backend.people-groups',
  'performance.frontend',
]))
const selectedKeys = computed(() => new Set(props.modelValue))
const disabledKeys = computed(() => new Set(props.disabledKeys))
const visibleNodes = computed(() => props.summary ? assignedNodes(nodes) : nodes)

function assignedNodes(tree: FunctionPermissionTreeNode[]): FunctionPermissionTreeNode[] {
  return tree.flatMap(node => {
    if (!node.children?.length) return selectedKeys.value.has(node.key) ? [node] : []
    const children = assignedNodes(node.children)
    return children.length ? [{ ...node, children }] : []
  })
}

function leafKeys(node: FunctionPermissionTreeNode): string[] {
  if (!node.children?.length) return [node.key]
  return node.children.flatMap(leafKeys)
}

function toggleExpand(key: string) {
  if (expandedKeys.value.has(key)) expandedKeys.value.delete(key)
  else expandedKeys.value.add(key)
}

function toggleSelect(node: FunctionPermissionTreeNode) {
  const next = new Set(props.modelValue)
  const keys = leafKeys(node).filter(key => !disabledKeys.value.has(key))
  const checked = keys.every(key => next.has(key))
  keys.forEach(key => checked ? next.delete(key) : next.add(key))
  emit('update:modelValue', [...next])
}
</script>

<style scoped>
.function-permission-card { width: min(100%, var(--performance-form-surface-width)); }
.function-permission-card h2 { margin: 0; font-size: var(--font-size-lg); font-weight: var(--font-weight-semibold); line-height: var(--performance-header-title-line-height); }
.function-permission-description { margin: var(--spacing-1) 0 var(--spacing-4); color: var(--color-text-tertiary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.function-tree { display: grid; gap: var(--performance-tree-row-gap); }
.function-permission-card--summary { border: var(--ui-control-border-width) solid transparent; }
.function-permission-card--summary h2 { line-height: var(--ui-tabs-line-height); }
.function-permission-card--summary .function-tree { gap: 0; margin-block-start: var(--spacing-4); margin-inline-start: calc(-1 * var(--spacing-3)); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-popover-line-height) var(--performance-ui-font-family); }
</style>
