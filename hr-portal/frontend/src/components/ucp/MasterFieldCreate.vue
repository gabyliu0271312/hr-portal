<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { pipelineTemplateApi, type MasterCreateOptions, type MasterMatch } from '@/api/ucp'
import PermissionButton from '@/components/PermissionButton.vue'
import PerformanceAssessmentSelect from '@/components/performance/PerformanceAssessmentSelect.vue'
import PerformanceMultiSelect from '@/components/performance/PerformanceMultiSelect.vue'
import PerformanceRequiredLabel from '@/components/performance/PerformanceRequiredLabel.vue'
import PerformanceTextField from '@/components/performance/PerformanceTextField.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiTable from '@/components/ui/UiTable.vue'

const props = defineProps<{ result: MasterMatch; selected: string[] }>()
const emit = defineEmits<{ close: []; created: [] }>()
const sources = new Map(props.result.rows.map(row => [row.source_id, row]))
const types = [{ id: 'string', label: '字符串' }, { id: 'number', label: '数值' }, { id: 'date', label: '日期' }, { id: 'datetime', label: '日期时间' }, { id: 'bool', label: '布尔' }]
const columns = [
  { key: 'source_id', label: '来源字段', minWidth: 150 }, { key: 'field_name', label: '字段名称', minWidth: 170 },
  { key: 'field_code', label: '英文编码', minWidth: 190 }, { key: 'data_type', label: '数据类型', minWidth: 140 },
  { key: 'business_definition', label: '业务定义', minWidth: 240, fill: true },
]
const options = ref<MasterCreateOptions>()
const items = ref<MasterCreateOptions['items']>([])
const entityId = ref('')
const groupId = ref('')
const categoryIds = ref<string[]>([])
const entity = computed(() => options.value?.entities.find(e => String(e.id) === entityId.value))
const categories = computed(() => options.value?.categories.map(c => ({ value: String(c.id), label: c.is_sensitive ? `${c.name}（敏感）` : c.name })))
const option = (item: { id: number; name: string }) => ({ id: String(item.id), label: item.name })
const commonType = computed(() => items.value.every(i => i.data_type === items.value[0]?.data_type) ? items.value[0]?.data_type : '')
function setType(type: string) { items.value.forEach(i => i.data_type = type) }
const page = ref(1)
const size = 10
const rows = computed(() => items.value.slice((page.value - 1) * size, page.value * size))
const rowNumbers = computed(() => new Map(items.value.map((item, i) => [item.source_id, i + 1])))
const loading = ref(false)
const saving = ref(false)
const error = ref('')
let active = true
onBeforeUnmount(() => active = false)
function message(e: any) {
  const detail = e.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || '操作失败，请核对字段和权限后重试'
}
async function load() {
  if (!active || loading.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await pipelineTemplateApi.masterCreateOptions({ match_state: props.result.match_state })
    if (!active) return
    const selected = new Set(props.selected)
    const drafts = data.items.filter(i => selected.has(i.source_id))
    if (drafts.length !== selected.size) {
      error.value = '所选字段已变化或不支持批量创建，请返回重新匹配。枚举和关联请在字段设置中创建。'
      return
    }
    options.value = data
    items.value = drafts.map(i => ({ ...i }))
  } catch (e) {
    error.value = message(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)
async function submit() {
  if (!active || saving.value || !entity.value || !groupId.value || !items.value.length) return
  const codes = new Set<string>()
  const names = new Set<string>()
  const definitions = items.value.map(i => ({ source_id: i.source_id, field_name: i.field_name.trim(), field_code: i.field_code.trim(),
    data_type: i.data_type, business_definition: i.business_definition.trim() }))
  for (const [index, item] of definitions.entries()) {
    const name = item.field_name.normalize('NFKC').toLowerCase()
    const reason = !name || !item.business_definition ? '请填写字段名称和业务定义'
      : !/^[a-z][a-z0-9_]{0,63}$/.test(item.field_code) ? '编码须以小写字母开头，仅支持小写字母、数字和下划线'
      : codes.has(item.field_code) || names.has(name) ? '本批次内名称或编码重复'
      : !types.some(t => t.id === item.data_type) ? '请选择数据类型' : ''
    if (reason) {
      page.value = Math.floor(index / size) + 1
      error.value = `${sources.get(item.source_id)?.name}：${reason}`
      return
    }
    codes.add(item.field_code)
    names.add(name)
  }
  error.value = ''
  saving.value = true
  try {
    const result = await pipelineTemplateApi.masterCreate({ match_state: props.result.match_state,
      entity_id: entity.value.id, expected_revision: entity.value.revision, group_id: Number(groupId.value),
      category_ids: categoryIds.value.map(Number), items: definitions })
    if (!active) return
    ElMessage.success(`已创建 ${result.items.length} 个标准字段定义，尚未发布，不能直接写入`)
    emit('created')
  } catch (e) {
    error.value = message(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UiDialogShell :model-value="true" :title="`批量创建标准字段（${selected.length}）`" width="90vw" :loading="saving" :close-on-outside="false" @close="emit('close')">
    <template #description>本批字段归属同一实体和分组。仅创建定义，不发布、不绑定表单、不授权写入。枚举和关联请在字段设置中创建。</template>
    <div v-if="loading" role="status">正在核验待创建字段…</div>
    <template v-else-if="options">
      <div class="settings">
        <PerformanceAssessmentSelect v-model="entityId" label="归属实体" required :options="options.entities.map(option)" placeholder="选择权威实体" empty-text="暂无有权实体" :disabled="saving" />
        <PerformanceAssessmentSelect v-model="groupId" label="业务分组" required :options="options.groups.map(option)" placeholder="选择已有分组" empty-text="暂无可用分组" :disabled="saving" />
        <div class="categories">
          <PerformanceRequiredLabel label="字段分类" :required="false" />
          <PerformanceMultiSelect v-model="categoryIds" :options="categories || []" placeholder="敏感字段须选择敏感分类" :disabled="saving" />
        </div>
        <PerformanceAssessmentSelect label="批量设置类型" :model-value="commonType" :options="types" placeholder="保留逐项设置" :disabled="saving" @update:model-value="setType" />
      </div>
      <UiTable :rows="rows" :columns="columns" row-key="source_id" max-height="42vh">
        <template #cell="{ row, column }">
          <template v-if="column.key === 'source_id'">
            {{ rowNumbers.get(row.source_id) }}. {{ sources.get(row.source_id)?.name }}<span class="detail">{{ sources.get(row.source_id)?.code }} · {{ sources.get(row.source_id)?.data_type || '类型未知' }}</span>
          </template>
          <PerformanceAssessmentSelect v-else-if="column.key === 'data_type'" v-model="row.data_type" label="" :aria-label="`${sources.get(row.source_id)?.name} 数据类型`" :options="types" placeholder="请选择" :disabled="saving" />
          <PerformanceTextField v-else v-model="row[column.key]" :aria-label="`${sources.get(row.source_id)?.name} ${column.label}`" :disabled="saving" required
            :type="column.key === 'business_definition' ? 'textarea' : 'input'" :maxlength="column.key === 'field_code' ? 64 : column.key === 'field_name' ? 128 : 4000"
            :placeholder="column.key === 'field_code' ? '请填写英文编码' : `请填写${column.label}`" />
        </template>
      </UiTable>
    </template>
    <template #footer>
      <div v-if="error" class="error" role="alert">{{ error }}</div>
      <div class="actions">
        <UiPagination v-if="items.length > size" :page="page" :page-size="size" :total="items.length" :show-size="false" @page-change="page = $event" />
        <UiButton :disabled="saving" @click="emit('close')">返回匹配</UiButton>
        <UiButton v-if="!options && !loading" @click="load">重试</UiButton>
        <PermissionButton v-if="options" menu="warehouse.standard_fields.catalog" op="C" type="primary" :disabled="saving || !entity || !groupId" @click="submit">{{ saving ? '创建中…' : '确认创建' }}</PermissionButton>
      </div>
    </template>
  </UiDialogShell>
</template>

<style scoped>
.settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(var(--search-input-width), 1fr)); gap: var(--spacing-4); margin-bottom: var(--spacing-4); }
.categories { display: grid; min-width: 0; gap: var(--ui-form-label-gap); }
.detail { display: block; white-space: normal; overflow-wrap: anywhere; color: var(--color-text-secondary); font-size: var(--font-size-xs); }
.error { margin-bottom: var(--spacing-2); color: var(--color-danger); overflow-wrap: anywhere; }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--spacing-3); }
</style>
