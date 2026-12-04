<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CaretRight, Plus } from '@element-plus/icons-vue'
import { useUserStore } from '@/stores/user'
import { standardFieldsApi, type StandardFieldSummary } from '@/api/standardFields'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiSortableTable, { type UiSortableColumn } from '@/components/ui/UiSortableTable.vue'

const props = defineProps<{
  title?: string
  groupId?: number
  entityId?: number
  keyword: string
  status?: boolean
  reload: number
  canEntityView: boolean
  allowReorder?: boolean
  pageScroll?: boolean
}>()
const emit = defineEmits<{ create: []; detail: [id: number] }>()
const userStore = useUserStore()
const menu = 'warehouse.standard_fields.catalog'
const rows = ref<StandardFieldSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')
const reordering = ref(false)
const expanded = ref(false)
const filteredExpanded = ref<boolean>()
const filtering = computed(() => Boolean(props.keyword || props.entityId || props.status !== undefined))
const contentVisible = computed(() => !props.title || (filtering.value
  ? filteredExpanded.value ?? (expanded.value || total.value > 0 || Boolean(error.value))
  : expanded.value))
const bodyId = computed(() => props.title ? `standard-field-group-${props.groupId}` : undefined)
let requestId = 0

function toggleSection() {
  if (filtering.value) filteredExpanded.value = !contentVisible.value
  else expanded.value = !expanded.value
}

async function load() {
  const current = ++requestId
  loading.value = true
  error.value = ''
  try {
    const response = await standardFieldsApi.list({
      entity_id: props.entityId,
      group_id: props.groupId,
      keyword: props.keyword || undefined,
      is_active: props.status,
      offset: (page.value - 1) * pageSize.value,
      limit: pageSize.value,
    })
    if (current !== requestId) return
    rows.value = response.items
    total.value = response.total
    const lastPage = Math.max(1, Math.ceil(response.total / pageSize.value))
    if (page.value > lastPage) page.value = lastPage
  } catch (cause: any) {
    if (current !== requestId) return
    rows.value = []
    total.value = 0
    let detail = cause?.response?.data?.detail
    if (typeof detail === 'string') { try { detail = JSON.parse(detail) } catch { detail = { message: detail } } }
    error.value = detail?.message || (cause?.response?.status === 404 && props.entityId ? '所选实体不存在或无权访问。' : '加载标准字段失败，请重试。')
  } finally {
    if (current === requestId) loading.value = false
  }
}

watch(() => [props.entityId, props.groupId, props.keyword, props.status], () => {
  filteredExpanded.value = undefined
  rows.value = []
  total.value = 0
  if (page.value !== 1) page.value = 1
  else void load()
})
watch([page, pageSize, () => props.reload], () => { void load() }, { immediate: true })
onBeforeUnmount(() => { ++requestId })

const types: Record<string, string> = { string: '字符串', number: '数值', date: '日期', datetime: '日期时间', bool: '布尔', enum: '枚举' }
const columns: UiSortableColumn[] = [
  { key: 'field_code', label: '字段编码', minWidth: 160 },
  { key: 'field_name', label: '字段名称', minWidth: 170 },
  { key: 'entity_name', label: '归属实体', minWidth: 130 },
  { key: 'group_name', label: '业务分组', minWidth: 120 },
  { key: 'data_type', label: '数据类型', minWidth: 105 },
  { key: 'business_definition', label: '业务定义', minWidth: 260 },
  { key: 'category', label: '敏感分类', minWidth: 110 },
  { key: 'action', label: '操作', width: 80 },
]
function cellValue(row: StandardFieldSummary, key: string, value: unknown) {
  if (key === 'data_type') return types[row.data_type] || row.data_type
  if (key === 'category') return row.category_ids?.length ? `${row.category_ids.length} 个` : '未分类'
  if (key === 'entity_name') return row.entity_name || '未归属'
  if (key === 'group_name') return row.group_name || '未分组'
  return value ?? '--'
}

async function reorder(from: number, to: number) {
  if (!props.allowReorder || !userStore.hasOp(menu, 'U') || loading.value || reordering.value || from === to) return
  const next = rows.value.slice()
  const [moved] = next.splice(from, 1)
  if (!moved) return
  next.splice(to, 0, moved)
  const previous = rows.value
  const current = requestId
  rows.value = next
  reordering.value = true
  try {
    await standardFieldsApi.reorder(next.map(row => row.id))
  } catch {
    if (current === requestId) {
      rows.value = previous
      error.value = '排序保存失败，请重试。'
    }
  } finally {
    reordering.value = false
  }
}
</script>

<template>
  <div class="field-catalog-table">
    <header v-if="title" class="field-catalog-table__header">
      <h3>
        <UiButton class="field-catalog-table__toggle" variant="text" :aria-expanded="contentVisible" :aria-controls="bodyId" @click="toggleSection">
          <CaretRight class="field-catalog-table__caret" aria-hidden="true" />
          {{ title }}<span v-if="!loading && !error"> ({{ total }})</span>
        </UiButton>
      </h3>
      <PermissionButton v-if="!entityId || (canEntityView && userStore.hasOp('system.master_entities', 'C'))" class="field-catalog-table__add" :menu="menu" op="C" type="primary" link @click="emit('create')">
        <el-icon><Plus /></el-icon>添加字段
      </PermissionButton>
    </header>
    <div :hidden="!contentVisible" :id="bodyId" class="field-catalog-table__body">
      <template v-if="contentVisible">
        <div v-if="error" class="field-catalog-table__error">
          <el-alert :title="error" type="error" :closable="false" show-icon />
          <UiButton variant="secondary" @click="load">重试</UiButton>
        </div>
        <div :class="{ 'field-catalog-table__scroll': !pageScroll }">
          <UiSortableTable :columns="columns" :rows="rows" :loading="loading" :disabled="!allowReorder || !userStore.hasOp(menu, 'U') || reordering" :aria-label="title ? `${title}字段` : '标准字段表格'" :empty-text="error ? '暂无法展示字段。' : '暂无字段。'" @reorder="reorder">
            <template #cell="{ row, column, value }">
              <template v-if="column.key === 'action'">
                <PermissionButton v-if="!row.entity_id || (canEntityView && userStore.hasOp('system.master_entities', 'U'))" :menu="menu" op="U" type="primary" link @click="emit('detail', row.id)">编辑</PermissionButton>
              </template>
              <template v-else>{{ cellValue(row, column.key, value) }}</template>
            </template>
          </UiSortableTable>
        </div>
        <UiPagination v-if="total > pageSize || pageSize !== 20" class="field-catalog-table__pagination" :page="page" :page-size="pageSize" :total="total" @page-change="page = $event" @page-size-change="pageSize = $event; page = 1" />
      </template>
    </div>
  </div>
</template>

<style scoped>
.field-catalog-table { min-width: 0; }
.field-catalog-table__header { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-4); }
.field-catalog-table__header h3 { margin: 0; font-size: var(--font-size-lg); color: var(--color-text-primary); }
.field-catalog-table__toggle { font: inherit; color: inherit; }
.field-catalog-table__toggle span { color: var(--color-text-secondary); font-weight: var(--font-weight-normal); white-space: pre; }
.field-catalog-table__caret { inline-size: 1em; block-size: 1em; margin-inline-end: var(--spacing-1); }
.field-catalog-table__toggle[aria-expanded='true'] .field-catalog-table__caret { transform: rotate(90deg); }
.field-catalog-table__header .field-catalog-table__add {
  font: var(--performance-button-font-weight) var(--performance-button-font-size)/var(--performance-button-line-height) var(--ui-field-settings-action-font-family);
}
.field-catalog-table__header :deep(.el-icon) { margin-right: var(--spacing-1); }
.field-catalog-table__header + .field-catalog-table__body { margin-top: var(--page-gap-toolbar-table); }
.field-catalog-table__scroll { overflow-x: auto; }
.field-catalog-table__error { display: flex; align-items: center; gap: var(--spacing-3); margin-bottom: var(--page-gap-toolbar-table); }
.field-catalog-table__pagination { margin-top: var(--page-gap-toolbar-table); }
</style>
