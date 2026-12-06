<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PerformanceTableColumn } from './performanceTableColumns'
import PerformanceCreateButton from './PerformanceCreateButton.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformancePermissionButton from './PerformancePermissionButton.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

type HrbpPermissionRow = {
  id: string | number
  hrbp: string
  scope: string
  invisiblePeople: string
}

const columns: PerformanceTableColumn[] = [
  { key: 'hrbp', label: 'HRBP', width: 300 },
  { key: 'scope', label: '本周期负责范围', width: 856 },
  { key: 'invisiblePeople', label: '不可见人员', width: 150 },
  { key: 'actions', label: '操作', width: 128, fixed: 'right' },
]

const props = withDefaults(defineProps<{
  rows: HrbpPermissionRow[]
  page?: number
  pageSize?: number
  total?: number
  allowed?: boolean
}>(), {
  page: 1,
  pageSize: 10,
  total: 0,
  allowed: true,
})

const emit = defineEmits<{
  create: []
  edit: [row: HrbpPermissionRow]
  remove: [row: HrbpPermissionRow]
  'selection-change': [rows: HrbpPermissionRow[]]
  'page-change': [page: number]
  'page-size-change': [pageSize: number]
}>()

const tableRows = computed(() => props.rows.map(row => ({ ...row, display_name: row.hrbp })))
const selectedKeys = ref<string[]>([])
watch([() => props.page, () => props.pageSize, () => props.rows], () => {
  if (!selectedKeys.value.length) return
  selectedKeys.value = []
  emit('selection-change', [])
})

function create() { emit('create') }
function edit(row: HrbpPermissionRow) { const original = props.rows.find(item => item.id === row.id); if (original) emit('edit', original) }
function remove(row: HrbpPermissionRow) { const original = props.rows.find(item => item.id === row.id); if (original) emit('remove', original) }
function selectionChange(rows: HrbpPermissionRow[]) {
  const selected = new Set(rows.map(row => row.id))
  emit('selection-change', props.rows.filter(row => selected.has(row.id)))
}
function pageChange(page: number) { emit('page-change', page) }
function pageSizeChange(pageSize: number) { emit('page-size-change', pageSize) }
</script>

<template>
  <section class="hrbp-permission-list" aria-label="HRBP 权限列表">
    <PerformancePromptNotice class="permission-notice" type="info">
      <span class="permission-count">{{ total }}</span>
    </PerformancePromptNotice>

    <div class="permission-toolbar">
      <PerformanceCreateButton class="permission-create-button" label="新建 HRBP" @click="create" />
    </div>

    <PerformanceManagementTable
      v-model:selected-keys="selectedKeys"
      :rows="tableRows"
      :columns="columns"
      selectable
      :loading="false"
      loading-text="正在加载 HRBP 权限配置..."
      empty-text="暂无 HRBP 权限配置"
      table-aria-label="HRBP 权限表格"
      pagination-aria-label="HRBP 权限分页"
      :page="page"
      :page-size="pageSize"
      :total="total"
      @selection-change="selectionChange"
      @page-change="pageChange"
      @page-size-change="pageSizeChange"
    >
      <template #cell="{ row, column, value }">
        <div v-if="column.key === 'actions'" class="permission-row-actions">
          <PerformancePermissionButton :allowed="allowed" op="U" class="row-action" :aria-label="`编辑${row.hrbp}`" @click="edit(row)">编辑</PerformancePermissionButton>
          <PerformancePermissionButton :allowed="allowed" op="D" class="row-action" :aria-label="`删除${row.hrbp}`" @click="remove(row)">删除</PerformancePermissionButton>
        </div>
        <span v-else class="permission-cell-value" :title="String(value ?? '')">{{ value }}</span>
      </template>
    </PerformanceManagementTable>
  </section>
</template>

<style scoped>
.hrbp-permission-list { min-width: 0; }
.permission-notice { width: 100%; height: 40px; margin-bottom: 16px; }
.permission-count { color: var(--color-primary); }
.permission-toolbar { display: flex; align-items: center; justify-content: flex-start; min-height: 32px; margin-bottom: 16px; }
.permission-create-button { min-width: 109px; }
.permission-row-actions { display: flex; align-items: center; gap: var(--performance-button-gap); white-space: nowrap; }
.permission-cell-value { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
