<script setup lang="ts">
import { computed } from 'vue'
import type { MenuNode, RoleMenuItem } from '@/api/roles'
import UiButton from '@/components/ui/UiButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiTable from '@/components/ui/UiTable.vue'

const props = defineProps<{ menus: MenuNode[]; switchEnabled: boolean }>()
const grants = defineModel<RoleMenuItem[]>({ required: true })
const operations = [
  { key: 'can_create', label: '增', width: 60 }, { key: 'can_update', label: '改', width: 60 },
  { key: 'can_delete', label: '删', width: 60 }, { key: 'can_export', label: '导出', width: 76 },
]
const columns = [
  { key: 'label', label: '菜单', minWidth: 280, fill: true }, { key: 'can_view', label: '可访问', width: 90 },
  { key: 'scope_dimension', label: '数据范围', width: 180 }, ...operations, { key: 'batch', label: '批量', width: 140 },
]
const rows = computed(() => {
  const parents = new Map(props.menus.map(menu => [menu.id, menu.parent_id]))
  const groups = new Set(parents.values())
  const assigned = new Map(grants.value.map(item => [item.menu_id, item]))
  return props.menus.map(menu => {
    let parent = menu.parent_id, depth = 0
    while (parent != null && depth < parents.size) {
      depth++
      parent = parents.get(parent) ?? null
    }
    return { ...menu, depth, leaf: !groups.has(menu.id), identity: menu.code === 'performance.identity_switch', grant: assigned.get(menu.id) }
  })
})
function toggle(id: number, enabled: boolean) {
  const remaining = grants.value.filter(item => item.menu_id !== id)
  if (enabled) remaining.push({ menu_id: id, scope_dimension: 'none', can_view: true, can_create: false, can_update: false, can_delete: false, can_export: false })
  grants.value = remaining
}
function batch(grant: RoleMenuItem, enabled: boolean) {
  Object.assign(grant, { can_create: enabled, can_update: enabled, can_delete: enabled, can_export: enabled })
}
</script>

<template>
  <UiTable :columns="columns" :rows="rows" aria-label="菜单与操作权限矩阵" max-height="60vh" sticky-header-top="0">
    <template #cell="{ row, column }">
      <span v-if="column.key === 'label'" :style="{ paddingInlineStart: `calc(${row.depth} * var(--spacing-4))` }">
        <strong v-if="!row.leaf">{{ row.label }}</strong><template v-else>{{ row.label }}</template>
        <small>{{ row.code }}</small>
      </span>
      <template v-else-if="row.leaf">
        <UiCheckbox v-if="column.key === 'can_view'" :model-value="!!row.grant?.can_view" :aria-label="`${row.label} 可访问`" :disabled="row.identity && !switchEnabled" @update:model-value="toggle(row.id, $event)" />
        <template v-else-if="row.identity"><span v-if="column.key === 'scope_dimension'">不适用</span></template>
        <el-select v-else-if="column.key === 'scope_dimension'" :model-value="row.grant?.scope_dimension ?? 'none'" :disabled="!row.grant?.can_view" :aria-label="`${row.label} 数据范围`" @update:model-value="row.grant.scope_dimension = $event">
          <el-option label="不限" value="none" /><el-option label="成本中心" value="cost_center" /><el-option label="组织架构" value="org" />
        </el-select>
        <template v-else-if="column.key === 'batch'">
          <UiButton variant="link" size="small" :disabled="!row.grant?.can_view" @click="batch(row.grant, true)">全开</UiButton>
          <UiButton variant="link" size="small" :disabled="!row.grant?.can_view" @click="batch(row.grant, false)">全关</UiButton>
        </template>
        <UiCheckbox v-else :aria-label="`${row.label} ${column.label}`" :model-value="!!row.grant?.[column.key]" :disabled="!row.grant?.can_view" @update:model-value="row.grant[column.key] = $event" />
      </template>
    </template>
  </UiTable>
</template>

<style scoped>
small { margin-inline-start: var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-xs); }
</style>
