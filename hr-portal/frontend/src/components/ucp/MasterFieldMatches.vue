<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import type { MasterMatch, MasterMatchDecision } from '@/api/ucp'
import { createEmptyDocument, createEmptyRule, type MappingCallerPolicy } from '@/api/mapping'
import { useUserStore } from '@/stores/user'
import MappingWorkspace from '@/components/mapping/MappingWorkspace.vue'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiTable from '@/components/ui/UiTable.vue'

const MasterFieldCreate = defineAsyncComponent(() => import('./MasterFieldCreate.vue'))
type Row = MasterMatch['rows'][number]
const props = defineProps<{ result: MasterMatch; readonly: boolean; op: 'C' | 'U'; loading: boolean }>()
const emit = defineEmits<{ decide: [decision?: MasterMatchDecision] }>()
const status = { auto: '自动匹配', confirmed: '已确认', pending: '待确认', missing: '待创建', skipped: '暂不接入', invalid: '已失效' }
const types: Record<string, string> = { string: '文本', number: '数字', date: '日期', datetime: '日期时间', enum: '枚举', relation: '关联', bool: '布尔' }
const columns = [
  { key: 'name', label: '来源字段', minWidth: 140 }, { key: 'target', label: '标准字段', minWidth: 150 },
  { key: 'entity', label: '归属与用途', minWidth: 145 }, { key: 'reason', label: '匹配结果与依据', minWidth: 220, fill: true },
  { key: 'included', label: '本流程同步', width: 110 }, { key: 'actions', label: '差异处理', width: 160 },
]
const catalog = computed(() => new Map(props.result.catalog.map(f => [f.id, f])))
const matched = computed(() => props.result.rows.filter(r => ['auto', 'confirmed'].includes(r.status)).length)
const attention = (r: Row) => ['pending', 'invalid', 'missing'].includes(r.status)
const count = computed(() => props.result.rows.filter(attention).length)
const visible = ref(false)
const user = useUserStore()
const canCreate = computed(() => !props.readonly && user.hasOp('ucp.pipelines', props.op)
  && user.hasOp('warehouse.standard_fields.catalog', 'C') && user.hasOp('system.master_entities', 'C')
  && user.menus.some(m => m.code === 'system.field_categories') && props.result.rows.some(isMissing))
function isMissing(row: Row) { return row.status === 'missing' && !['enum', 'relation'].includes(row.data_type) }
const selected = ref<string[]>([])
const creating = ref(false)
watch([() => props.result, canCreate, visible], () => {
  selected.value = []
  creating.value = false
})
function created() {
  creating.value = false
  selected.value = []
  emit('decide')
}
const keyword = ref('')
const filter = ref('all')
const page = ref(1)
const size = 20
const filtered = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  return props.result.rows.filter(row => {
    if (filter.value !== 'all' && (filter.value === 'attention' ? !attention(row) : filter.value !== row.status)) return false
    const target = row.target_id && catalog.value.get(row.target_id)
    return !query || [row.name, row.code, row.reason, row.role, ...(target ? [target.name, target.code, target.entity, target.role] : [])]
      .join(' ').toLowerCase().includes(query)
  })
})
const rows = computed(() => filtered.value.slice((page.value - 1) * size, page.value * size)
  .map(row => ({ ...row, target: row.target_id && catalog.value.get(row.target_id), state: status[row.status] })))
watch([keyword, filter], () => page.value = 1)
watch(filtered, items => page.value = Math.min(page.value, Math.ceil(items.length / size) || 1))
const editing = ref<Row>()
const draft = ref(createEmptyDocument())
const options = computed(() => {
  const suggestions = new Set(editing.value?.candidate_ids)
  return [...props.result.catalog].sort((a, b) => Number(suggestions.has(b.id)) - Number(suggestions.has(a.id)))
    .map(f => ({ code: String(f.id), label: `${suggestions.has(f.id) ? '候选 · ' : ''}${f.name}（${f.code}）· ${f.entity} · ${types[f.data_type] || f.data_type} · ${f.role}` }))
})
const choice = computed(() => catalog.value.get(Number(draft.value.ruleSet.rules[0]?.targetFields[0])))
const policy = computed<MappingCallerPolicy>(() => ({
  caller: 'workflow', allowedRuleTypes: ['field'],
  source: { schemaHash: '', allowedFieldIds: editing.value ? [editing.value.source_id] : [] },
  target: { schemaHash: '', allowedFieldIds: options.value.map(f => f.code), readonlyFieldIds: [], protectedKeyFieldIds: [] },
  referenceLookup: { allowedDatasetIds: [], allowedFieldIds: [], maxRules: 0 },
  effects: { allowSave: !props.readonly, allowExecute: false, allowPreview: false, allowPublish: false, allowRebuild: false },
  legacy: { allowLegacyRead: false, allowLegacyWrite: true, allowMigration: false },
  metadata: { policyVersion: 1, permissionScope: 'ucp.pipelines', issuedAt: new Date().toISOString() },
}))
function edit(row: Row) {
  if (props.readonly || props.loading) return
  const doc = createEmptyDocument()
  doc.ruleSet.rules = [{ ...createEmptyRule('field'), sourceFields: [row.source_id], targetFields: row.target_id ? [String(row.target_id)] : [] }]
  draft.value = doc
  editing.value = row
}
function decide(row: Row, action: MasterMatchDecision['action']) {
  if (props.readonly || props.loading || (action === 'confirm' && !choice.value)) return
  emit('decide', { source_id: row.source_id, action, ...(action === 'confirm' && { target_id: choice.value!.id }) })
  editing.value = undefined
}
</script>

<template>
  <strong>来源字段 {{ result.rows.length }} 项 · 已匹配 {{ matched }} 项{{ readonly ? ' · 只读' : '' }}</strong>
  <div>待处理 {{ count }} 项，纳入同步 {{ result.rows.filter(r => r.included).length }} 项</div>
  <div v-if="!result.ready" role="alert">仅可保存配置，暂不能执行。{{ result.reason }}</div>
  <UiButton variant="outline-primary" :disabled="loading" @click="visible = true">查看匹配与差异</UiButton>
  <MasterFieldCreate v-if="creating && canCreate && !loading" :result="result" :selected="selected" @close="creating = false" @created="created" />
  <UiDialogShell v-else v-model="visible" title="人员信息 · 来源字段匹配" width="90vw" :loading="loading" @close="editing = undefined">
    <template #description>匹配不授予写入权限。更改将在保存流程后生效。{{ result.reason }}</template>
    <template v-if="editing">
      <p>{{ editing.name }}（{{ editing.code }}）· {{ types[editing.data_type] || editing.data_type }}：{{ editing.reason }}</p>
      <MappingWorkspace fixed-source :model-value="draft" :policy="policy" :target-fields="options" />
      <p v-if="choice">{{ choice.definition || choice.name }} · {{ choice.applied ? '已应用到人员信息' : '未应用到人员信息' }}</p>
    </template>
    <template v-else>
      <UiListToolbar v-model:keyword="keyword" search-placeholder="搜索来源、标准字段或归属" wrap>
        <template #left>
          <el-select v-model="filter" aria-label="匹配状态" popper-class="ui-dialog-tree-popper" class="filter">
            <el-option label="全部字段" value="all" />
            <el-option :label="`待处理（${count}）`" value="attention" />
            <el-option v-for="(label, value) in status" :key="value" :label="label" :value="value" />
          </el-select>
          <span role="status">{{ loading ? '正在核验匹配…' : `共 ${filtered.length} 项` }}</span>
        </template>
        <template #actions>
          <span v-if="selected.length > 200" role="alert" class="attention">每批最多 200 项，请分批创建</span>
          <PermissionButton v-if="canCreate" menu="warehouse.standard_fields.catalog" op="C" type="primary" :disabled="loading || !selected.length || selected.length > 200"
            @click="creating = true">批量创建标准字段（{{ selected.length }}）</PermissionButton>
          <PermissionButton v-if="!readonly" menu="ucp.pipelines" :op="op" :disabled="loading" @click="emit('decide')">重新匹配</PermissionButton>
        </template>
      </UiListToolbar>
      <UiTable v-model:selected-keys="selected" :selectable="canCreate" selection-key="source_id" selection-label-key="name"
        :is-row-selectable="isMissing" :selection-disabled="loading" :columns="readonly ? columns.slice(0, -1) : columns"
        :rows="rows" row-key="source_id" max-height="55vh" empty-text="没有符合筛选条件的字段">
        <template #cell="{ row, column }">
          <div v-if="column.key === 'name'">{{ row.name }}<span class="detail">{{ row.code }} · {{ types[row.data_type] || row.data_type }}</span></div>
          <div v-else-if="column.key === 'target' && row.target">{{ row.target.name }}<span class="detail">{{ row.target.code }} · {{ types[row.target.data_type] || row.target.data_type }}</span></div>
          <div v-else-if="column.key === 'entity' && row.target">{{ row.target.entity }} · {{ row.role || row.target.role }}<span class="detail">{{ row.target.applied ? '已应用' : '可直接引用 · 未应用' }}</span></div>
          <div v-else-if="column.key === 'reason'">
            <strong :class="{ attention: attention(row) }">{{ row.state }}</strong><span class="detail">{{ row.reason }}</span>
          </div>
          <template v-else-if="column.key === 'included'">
            <UiCheckbox v-if="row.writable" :model-value="row.included" :readonly="readonly || row.required || loading"
              :aria-label="`同步${row.name}`" @update:model-value="decide(row, $event ? 'include' : 'exclude')">{{ row.required ? '必选' : '同步' }}</UiCheckbox>
            <span v-else>不可写入</span>
          </template>
          <div v-else-if="column.key === 'actions'" class="row-actions">
            <PermissionButton menu="ucp.pipelines" :op="op" variant="link" :disabled="loading" @click="edit(row)">{{ row.target ? '调整' : '选择字段' }}</PermissionButton>
            <PermissionButton v-if="row.status === 'skipped' || row.status === 'invalid'" menu="ucp.pipelines" :op="op" variant="link" :disabled="loading" @click="decide(row, 'reset')">重新核验</PermissionButton>
            <PermissionButton v-else-if="!row.required" menu="ucp.pipelines" :op="op" variant="link" :disabled="loading" @click="decide(row, 'skip')">暂不接入</PermissionButton>
          </div>
          <template v-else>—</template>
        </template>
      </UiTable>
    </template>
    <template #footer>
      <div v-if="editing" class="actions">
        <UiButton @click="editing = undefined">返回</UiButton>
        <PermissionButton menu="ucp.pipelines" :op="op" type="primary" :disabled="!choice || loading" @click="decide(editing, 'confirm')">确认映射</PermissionButton>
      </div>
      <div v-else class="actions">
        <UiPagination v-if="filtered.length > size" :page="page" :page-size="size" :total="filtered.length" :show-size="false" @page-change="page = $event" />
        <UiButton :disabled="loading" @click="visible = false">返回设计器</UiButton>
      </div>
    </template>
  </UiDialogShell>
</template>

<style scoped>
.filter { width: var(--search-input-width); }
.detail { display: block; color: var(--color-text-secondary); font-size: var(--font-size-xs); white-space: normal; overflow-wrap: anywhere; }
.attention { color: var(--color-text-warning-strong); }
.row-actions { display: flex; flex-wrap: wrap; gap: var(--spacing-2); }
.actions { display: flex; align-items: center; justify-content: flex-end; gap: var(--spacing-3); }
</style>
