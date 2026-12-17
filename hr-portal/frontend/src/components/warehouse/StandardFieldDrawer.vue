<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import PermissionButton from '@/components/PermissionButton.vue'
import { standardFieldsApi, type FieldGroup, type StandardFieldDefinitionPayload, type StandardFieldDetail, type StandardFieldSummary } from '@/api/standardFields'
import { fieldCategoriesApi, type FieldCategory } from '@/api/field_categories'
import { useUserStore } from '@/stores/user'
import { masterDataApi, type EntityDefinition } from '@/api/masterData'
import StandardFieldDefinitionForm from './StandardFieldDefinitionForm.vue'
import StandardFieldRelation from './StandardFieldRelation.vue'
import StandardFieldValueDomain from './StandardFieldValueDomain.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{ modelValue: boolean; fieldId: number | null; entityId?: number; groupId?: number }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; changed: [] }>()
const userStore = useUserStore()
const detail = ref<StandardFieldDetail | null>(null)
const categories = ref<FieldCategory[]>([])
const groups = ref<FieldGroup[]>([])
const entities = ref<EntityDefinition[]>([])
const canEntityView = computed(() => userStore.menus.some(menu => menu.code === 'system.master_entities'))
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const mode = ref<'view' | 'create' | 'edit'>('view')
const canView = computed(() => userStore.menus.some(menu => menu.code === 'warehouse.standard_fields.catalog'))
const canWrite = computed(() => canView.value && userStore.hasOp('warehouse.standard_fields.catalog', mode.value === 'edit' ? 'U' : 'C') && (!(detail.value?.entity_id || form.entity_id) || (canEntityView.value && userStore.hasOp('system.master_entities', mode.value === 'edit' ? 'U' : 'C'))))
let requestId = 0
let contextId = 0
const form = reactive<StandardFieldDefinitionPayload>({
  field_code: '', field_name: '', business_definition: '', data_type: 'string', category_ids: [], value_domain: null,
})
const groupOnly = computed(() => !!detail.value?.entity_id && !!entities.value.find(e => e.id === detail.value?.entity_id)?.published_at)
const incomplete = computed(() => groupOnly.value ? (detail.value?.group_id ?? null) === form.group_id : form.data_type === 'relation' && !form.relation)
const writable = () => mode.value !== 'view' && canWrite.value
const categoryNames = computed(() => (detail.value?.category_ids || []).map(id => categories.value.find(category => category.id === id)?.name || `分类 #${id}`))
const referenceCount = computed(() => detail.value?.bindings.length || 0)
const migrationRequired = computed(() => [form.value_domain, detail.value?.value_domain].some(domain => domain != null && !Array.isArray(domain.items)))

function message(cause: any, fallback: string) {
  let value = cause?.response?.data?.detail
  if (typeof value === 'string') { try { value = JSON.parse(value) } catch { return value || fallback } }
  return typeof value === 'string' ? value : typeof value?.message === 'string' ? value.message : fallback
}

function fill(field?: StandardFieldSummary) {
  form.entity_id = field?.entity_id || props.entityId || null
  form.group_id = field?.group_id ?? (!props.fieldId ? props.groupId ?? null : null)
  form.field_code = detail.value?.field_code || ''
  form.field_name = field?.field_name || ''
  form.business_definition = field?.business_definition || ''
  form.relation = field?.relation ? { ...field.relation } : null
  form.data_type = field?.data_type || 'string'
  form.category_ids = [...(field?.category_ids || [])]
  form.value_domain = field?.value_domain ? JSON.parse(JSON.stringify(field.value_domain)) : null
}

async function load() {
  const current = ++requestId
  detail.value = null; categories.value = []; groups.value = []; entities.value = []; loading.value = false; error.value = ''
  mode.value = 'view'; fill()
  if (!props.modelValue || !canView.value) return
  loading.value = true
  try {
    const [record, categoryList, entityList, groupList] = await Promise.all([
      props.fieldId ? standardFieldsApi.get(props.fieldId) : Promise.resolve(null),
      fieldCategoriesApi.list().catch(() => [] as FieldCategory[]),
      canEntityView.value ? masterDataApi.list({ limit: 100 }) : Promise.resolve({ items: [] as EntityDefinition[], total: 0 }),
      standardFieldsApi.groups().catch(() => ({ items: [] as FieldGroup[], total: 0 })),
    ])
    if (current !== requestId) return
    detail.value = record
    categories.value = categoryList
    entities.value = entityList.items
    groups.value = groupList.items.filter(g => g.is_active)
    fill(record || undefined)
    mode.value = props.fieldId ? 'view' : 'create'
  } catch (cause: any) {
    if (current === requestId) error.value = message(cause, '标准字段详情加载失败，请重试')
  } finally {
    if (current === requestId) loading.value = false
  }
}

function close() { if (!saving.value) { ++contextId; ++requestId; emit('update:modelValue', false) } }
function beginEdit() {
  if (saving.value || !canView.value || !userStore.hasOp('warehouse.standard_fields.catalog', 'U') || !detail.value || (detail.value.entity_id && (!canEntityView.value || !userStore.hasOp('system.master_entities', 'U')))) return
  if (!detail.value.is_active || migrationRequired.value) return
  fill(detail.value); mode.value = 'edit'
}

function cancel() { if (detail.value) { fill(detail.value); mode.value = 'view' } else close() }
function normalizedForm(): StandardFieldDefinitionPayload {
  const valueDomain = form.value_domain ? { items: (form.value_domain.items || []).map(item => ({ code: item.code.trim(), name: item.name.trim(), enabled: item.enabled, sort_order: item.sort_order })) } : null
  return {
    ...(form.entity_id ? { entity_id: form.entity_id } : {}),
    ...(detail.value && form.group_id !== (detail.value.group_id ?? null)
      ? { group_id: form.group_id ?? null, expected_group_id: detail.value.group_id ?? null }
      : form.group_id ? { group_id: form.group_id } : {}),
    field_name: form.field_name.trim(), business_definition: form.business_definition.trim(),
    data_type: form.data_type, category_ids: [...(form.category_ids || [])],
    ...(form.data_type === 'relation' ? { relation: form.relation } : { value_domain: valueDomain }),
  }
}
async function save() {
  if (incomplete.value || migrationRequired.value || saving.value || loading.value || !writable()) return
  if (!form.field_name.trim() || !form.business_definition.trim() || (mode.value === 'create' && !form.field_code?.trim())) {
    ElMessage.warning('请填写字段编码、名称与业务定义')
    return
  }
  const items = form.data_type === 'enum' ? form.value_domain?.items || [] : []
  if (items.length > 1000 || items.some(item => !item.code.trim() || !item.name.trim() || item.code.trim().length > 128 || item.name.trim().length > 128 || !Number.isInteger(item.sort_order) || item.sort_order < 0) || new Set(items.map(item => item.code.trim())).size !== items.length) {
    ElMessage.warning('最多维护1000项；编码和名称须为1–128字符、编码不重复，排序须为非负整数')
    return
  }
  const context = contextId
  saving.value = true
  try {
    const payload = normalizedForm()
    if (mode.value === 'create') {
      await standardFieldsApi.create({ ...payload, field_code: form.field_code?.trim() })
    } else if (detail.value && mode.value === 'edit') {
      await standardFieldsApi.update(detail.value.id, { ...payload, expected_revision: detail.value.revision })
    }
    if (context !== contextId || !canWrite.value) return
    ElMessage.success('字段定义已保存；发布和查询权限仍由服务端统一校验')
    emit('changed')
    emit('update:modelValue', false)
  } catch (cause: any) {
    if (context === contextId) error.value = message(cause, '保存失败，请核对当前字段后重试')
  } finally {
    if (context === contextId) saving.value = false
  }
}
watch(() => [props.modelValue, props.fieldId, props.entityId, canView.value, canEntityView.value, userStore.user?.id], () => { ++contextId; saving.value = false; void load() }, { immediate: true, flush: 'sync' })
watch(canWrite, allowed => {
  if (allowed || mode.value === 'view') return
  ++contextId; saving.value = false; error.value = ''; mode.value = 'view'; fill(detail.value || undefined)
  if (!detail.value) emit('update:modelValue', false)
}, { flush: 'sync' })
watch(() => form.data_type, (value, previous) => { if (writable() && previous === 'enum' && value !== 'enum') form.value_domain = null })
onBeforeUnmount(() => { ++contextId; ++requestId })
</script>

<template>
  <UiDialogShell :model-value="modelValue" :title="mode === 'create' ? '新建字段' : '字段详情'" width="var(--ui-dialog-width)" :loading="saving" @close="close">
    <div v-loading="loading" class="standard-field-drawer">
      <el-alert v-if="error" :title="String(error)" type="error" :closable="false" show-icon />
      <p class="standard-field-drawer__note">此处维护字段定义和敏感分类；来源映射由资产/Mapping流程负责，发布和查询权限由服务端统一校验。</p>
      <p v-if="!canView" role="alert">无权限查看标准字段目录。</p>
      <p v-else-if="migrationRequired" role="status">旧格式值域仅支持读取，请先完成值域格式迁移；定义暂不可保存。</p>
      <template v-if="canView && !loading">
        <StandardFieldDefinitionForm v-if="writable() && mode !== 'view'" :model-value="form" :mode="mode" :saving="saving" :categories="categories" :groups="groups" :entities="entities" :entity-locked="!!detail?.entity_id" :group-only="groupOnly" @update:model-value="Object.assign(form, $event)" @submit="save" />
        <template v-else-if="detail">
          <section class="field-summary">
            <div><span>字段编码</span><strong>{{ detail.field_code }}</strong></div>
            <div><span>字段名称</span><strong>{{ detail.field_name }}</strong></div>
            <div><span>归属实体</span><strong>{{ detail.entity_name || '未归属' }}</strong></div>
            <div><span>业务分组</span><strong>{{ detail.group_name || '未分组' }}</strong></div>
            <div><span>数据类型</span><strong>{{ detail.data_type }}</strong></div>
            <div class="field-summary__definition"><span>业务定义</span><p>{{ detail.business_definition }}</p></div>
            <div><span>敏感字段分类</span><strong>{{ categoryNames.length ? categoryNames.join('、') : '未分类' }}</strong></div>
            <div><span>引用关系</span><strong>{{ referenceCount }} 个已登记引用</strong></div>
          </section>
          <StandardFieldRelation v-if="detail.data_type === 'relation'" :model-value="detail.relation" :owner-id="detail.entity_id" :entities="entities" readonly />
          <StandardFieldValueDomain v-if="detail.data_type === 'enum'" :model-value="detail.value_domain" readonly />
        </template>
      </template>
    </div>
    <template #footer>
      <div class="standard-field-drawer__footer">
        <PermissionButton v-if="detail && mode === 'view'" menu="warehouse.standard_fields.catalog" op="U" :disabled="saving || !detail.is_active || migrationRequired" @click="beginEdit">编辑</PermissionButton>
        <UiButton v-if="writable()" variant="secondary" @click="cancel">取消</UiButton>
        <PermissionButton v-if="writable()" menu="warehouse.standard_fields.catalog" :op="mode === 'edit' ? 'U' : 'C'" type="primary" :disabled="saving || migrationRequired || incomplete" @click="save">{{ saving ? '保存中…' : '保存字段' }}</PermissionButton>
      </div>
    </template>
  </UiDialogShell>
</template>

<style scoped>
.field-summary { display: grid; gap: var(--spacing-3); padding: var(--spacing-4); border: var(--ui-control-border-width) solid var(--color-border-light); border-radius: var(--radius-md); background: var(--color-bg-subtle); }
.field-summary > div { display: grid; grid-template-columns: var(--ui-form-summary-label-width) minmax(0, 1fr); gap: var(--spacing-2); align-items: start; }
.field-summary span { color: var(--color-text-secondary); font-size: var(--font-size-xs); }
.field-summary strong, .field-summary p { margin: 0; overflow-wrap: anywhere; }
.field-summary__definition p { color: var(--color-text-regular); line-height: var(--ui-form-description-line-height); }
.standard-field-drawer { display: grid; gap: var(--spacing-4); color: var(--color-text-primary); }
.standard-field-drawer__note { margin: 0; color: var(--color-text-secondary); font-size: var(--font-size-sm); line-height: var(--ui-form-description-line-height); }
.standard-field-drawer__footer { display: flex; align-items: center; justify-content: flex-end; gap: var(--performance-button-gap); }
</style>
