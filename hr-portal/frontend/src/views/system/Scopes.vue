<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Edit, Delete, Close } from '@element-plus/icons-vue'
import PermissionButton from '@/components/PermissionButton.vue'
import HierarchyTreePicker from '@/components/HierarchyTreePicker.vue'
import {
  scopesApi,
  type ScopeTagItem,
  type ScopePayload,
  type ScopeFilterField,
  type ScopeFilterOp,
  type PersonReference,
} from '@/api/scopes'
import { treesApi, distinctApi, type TreeNode, type DistinctValue, type PersonItem } from '@/api/data'
import PersonReferencePicker from '@/components/master-data/PersonReferencePicker.vue'
import TreeComparisonDrawer from '@/components/master-data/OrgComparisonDrawer.vue'
import { useUserStore } from '@/stores/user'
const comparing = ref<'org' | 'cost_center'>()
const canCompare = (dimension: 'org' | 'cost_center') => canView.value &&
  [`people.${dimension === 'org' ? 'organization' : 'cost_center'}`, 'system.users'].every(code => store.menus.some(m => m.code === code))
const store = useUserStore()
let identity = 0
let listRequest = 0
const canView = computed(() => store.menus.some(m => m.code === 'system.scopes'))
const canSave = computed(() => canView.value && store.hasOp('system.scopes', editing.value ? 'U' : 'C'))

const list = ref<ScopeTagItem[]>([])
const loading = ref(false)

const DIM_OPTS = [
  { value: '', label: '全部' },
  { value: 'cost_center', label: '成本中心' },
  { value: 'org', label: '组织' },
]
const filterDim = ref('')

const FIELD_OPTS: { value: ScopeFilterField; label: string }[] = [
  { value: 'employment_type', label: '用工类型' },
  { value: 'employment_entity', label: '用工主体' },
  { value: 'person', label: '人员' },
]
const OP_OPTS: { value: ScopeFilterOp; label: string }[] = [
  { value: 'eq', label: '等于' },
  { value: 'neq', label: '不等于' },
]

const drawerOpen = ref(false)
const editing = ref<ScopeTagItem | null>(null)
const saving = ref(false)

interface FilterRow {
  field_code: ScopeFilterField
  operator: ScopeFilterOp
  values: string[]
}

interface FormState {
  name: string
  description: string
  dimension: 'cost_center' | 'org'
  org_scope_enabled: boolean
  org_scope_unlimited: boolean
  selections: { node_id: number; include_descendants: boolean }[]
  person_scope_enabled: boolean
  filters: FilterRow[]
  person_references: PersonReference[]
  person_reference_mode: boolean
}

const form = reactive<FormState>({
  name: '',
  description: '',
  dimension: 'cost_center',
  org_scope_enabled: true,
  org_scope_unlimited: false,
  selections: [],
  person_scope_enabled: false,
  filters: [],
  person_references: [],
  person_reference_mode: false,
})

const currentTree = shallowRef<TreeNode[]>([])
const include_inactive = ref(false)

const employmentTypes = ref<DistinctValue[]>([])
const employmentEntities = ref<DistinctValue[]>([])
const personOptionsByRow = ref<Record<number, PersonItem[]>>({})
const personLoadingByRow = ref<Record<number, boolean>>({})

const filteredList = computed(() => {
  if (!filterDim.value) return list.value
  return list.value.filter((s) => s.dimension === filterDim.value)
})

const treeLabel = computed(() => form.dimension === 'org' ? '组织' : '成本中心')

async function loadList() {
  const current = ++listRequest
  list.value = []; loading.value = false
  if (!canView.value) return
  loading.value = true
  try {
    const rows = await scopesApi.list()
    if (current === listRequest) list.value = rows
  } catch {
    if (current === listRequest) ElMessage.error('标签加载失败，请核对权限后重试。')
  } finally {
    if (current === listRequest) loading.value = false
  }
}

let treeRequest = 0
const orgLoading = ref(false)
const orgError = ref('')
const selectingTree = computed(() => drawerOpen.value && !form.person_reference_mode && form.org_scope_enabled)
const nodesById = computed(() => {
  const candidates = new Map<number, TreeNode>()
  function collect(nodes: TreeNode[]) {
    for (const node of nodes) { candidates.set(node.id, node); collect(node.children) }
  }
  collect(currentTree.value)
  return candidates
})
const orgProblem = computed(() => {
  if (!selectingTree.value) return ''
  if (orgLoading.value) return `正在加载可用${treeLabel.value}…`
  if (orgError.value) return orgError.value
  if (!currentTree.value.length || !currentTree.value.some(n => n.can_select || n.children.length)) return `暂无可用${treeLabel.value}。`
  if (form.org_scope_unlimited) return currentTree.value[0].can_unlimited ? '' : '没有授予不限范围的权限。'
  for (const selection of form.selections) {
    const node = nodesById.value.get(selection.node_id)
    if (!node?.can_select || (selection.include_descendants && !node.can_include_descendants)) return `原${treeLabel.value}或下级范围已失效，请重新核对。`
  }
  return ''
})
async function loadTree(dimension: 'org' | 'cost_center') {
  const request = ++treeRequest
  orgError.value = ''
  orgLoading.value = true
  try {
    const rows = await (dimension === 'org' ? treesApi.org : treesApi.costCenter)(include_inactive.value)
    if (request !== treeRequest) return
    if (JSON.stringify(rows) !== JSON.stringify(currentTree.value)) currentTree.value = rows
  } catch (cause: any) {
    if (request !== treeRequest) return
    currentTree.value = []
    const label = dimension === 'org' ? '组织' : '成本中心'
    const status = cause?.response?.status
    orgError.value = status === 403 ? `没有${label}选择权限或可用范围。` : status === 409 ? `${label}树异常，无法核验范围。` : `${label}加载失败，请重新打开标签。`
  } finally { if (request === treeRequest) orgLoading.value = false }
  return request === treeRequest
}
watch([() => form.dimension, () => form.org_scope_enabled, include_inactive], ([dimension], [previous]) => {
  if (!drawerOpen.value) return
  if (dimension !== previous) {
    form.selections = []; form.org_scope_unlimited = false; currentTree.value = []
  }
  if (selectingTree.value) void loadTree(dimension)
  else { ++treeRequest; orgLoading.value = false; currentTree.value = [] }
}, { flush: 'sync' })
watch(drawerOpen, open => {
  if (!open) { ++treeRequest; orgLoading.value = false }
}, { flush: 'sync' })

watch([drawerOpen, () => form.person_scope_enabled, include_inactive], async ([open, enabled, inactive], _, onCleanup) => {
  employmentTypes.value = []; employmentEntities.value = []
  if (!open || !enabled || form.person_reference_mode) return
  let stale = false
  onCleanup(() => { stale = true })
  try {
    const [types, entities] = await Promise.all([distinctApi.employmentTypes(inactive), distinctApi.employmentEntities(inactive)])
    if (!stale) { employmentTypes.value = types; employmentEntities.value = entities }
  } catch {
    if (!stale) ElMessage.warning('人员筛选选项不可用，请核对权限。')
  }
})

function resetForm() {
  Object.assign(form, {
    name: '',
    description: '',
    dimension: 'cost_center',
    org_scope_enabled: true,
    org_scope_unlimited: false,
    selections: [],
    person_scope_enabled: false,
    filters: [],
    person_references: [],
    person_reference_mode: false,
  })
  personOptionsByRow.value = {}
  personLoadingByRow.value = {}
  editing.value = null
}

function openCreate(stable = false) {
  if (!canView.value || !store.hasOp('system.scopes', 'C')) return
  ++treeRequest; orgLoading.value = false
  resetForm()
  if (stable) Object.assign(form, { dimension: 'org', org_scope_enabled: false, person_scope_enabled: true, person_reference_mode: true })
  else {
    currentTree.value = []
    void loadTree('cost_center')
  }
  drawerOpen.value = true
}

async function openEdit(row: ScopeTagItem) {
  if (!canView.value || !store.hasOp('system.scopes', 'U')) return
  if (row.org_scope_enabled) {
    if (!await loadTree(row.dimension)) return
  } else {
    ++treeRequest; orgLoading.value = false; currentTree.value = []
  }
  editing.value = row
  form.name = row.name
  form.description = row.description ?? ''
  form.dimension = row.dimension
  form.org_scope_enabled = row.org_scope_enabled
  form.org_scope_unlimited = row.org_scope_unlimited
  const unchanged = row.selections.length === form.selections.length && row.selections.every((s, i) =>
    s.node_id === form.selections[i].node_id && s.include_descendants === form.selections[i].include_descendants)
  if (!unchanged) form.selections = row.selections.map(({ node_id, include_descendants }) => ({ node_id, include_descendants }))
  form.person_scope_enabled = row.person_scope_enabled
  form.filters = row.filters.map((f) => ({
    field_code: f.field_code,
    operator: f.operator,
    values: [...f.values],
  }))
  form.person_references = (row.person_references || []).map(r => ({ ...r }))
  form.person_reference_mode = form.person_references.length > 0
  // 编辑模式：把已选 person 值预填到 options，避免回显成空
  personOptionsByRow.value = {}
  form.filters.forEach((f, idx) => {
    if (f.field_code === 'person' && f.values.length) {
      personOptionsByRow.value[idx] = f.values.map((v) => ({
        value: v,
        label: v,
        department: null,
        active: true,
      }))
    }
  })
  drawerOpen.value = true
}

function dimLabel(s: ScopeTagItem): string {
  return s.dimension === 'cost_center' ? '成本中心' : '组织'
}

function summary(s: ScopeTagItem): string {
  const parts: string[] = []
  if (s.org_scope_enabled) {
    const label = dimLabel(s)
    parts.push(s.org_scope_unlimited ? `${label}不限` : `${label} ${s.selections.length} 节点`)
  }
  if (s.person_scope_enabled) {
    parts.push(s.person_references?.length ? `稳定人员 ${s.person_references.length} 条记录` : `人员 ${s.filters.length} 条筛选`)
  }
  return parts.join(' / ') || '—'
}

function fieldLabel(f: ScopeFilterField): string {
  return FIELD_OPTS.find((x) => x.value === f)?.label || f
}

function addFilter() {
  form.filters.push({ field_code: 'employment_type', operator: 'eq', values: [] })
}

function removeFilter(idx: number) {
  form.filters.splice(idx, 1)
  // 重排 personOptionsByRow / personLoadingByRow 的 key
  const rebuiltOpts: Record<number, PersonItem[]> = {}
  const rebuiltLoading: Record<number, boolean> = {}
  form.filters.forEach((_, i) => {
    if (personOptionsByRow.value[i]) rebuiltOpts[i] = personOptionsByRow.value[i]
    if (personLoadingByRow.value[i]) rebuiltLoading[i] = personLoadingByRow.value[i]
  })
  personOptionsByRow.value = rebuiltOpts
  personLoadingByRow.value = rebuiltLoading
}

function onFieldChange(idx: number) {
  // 切换字段后清空已选值，避免脏数据
  form.filters[idx].values = []
  if (form.filters[idx].field_code === 'person') {
    personOptionsByRow.value[idx] = []
  }
}

function valueOptionsFor(idx: number): { value: string; label: string }[] {
  const f = form.filters[idx]
  if (f.field_code === 'employment_type') {
    return employmentTypes.value.map((d) => ({
      value: d.value,
      label: `${d.value} (在职 ${d.active_count})`,
    }))
  }
  if (f.field_code === 'employment_entity') {
    return employmentEntities.value.map((d) => ({
      value: d.value,
      label: `${d.value} (在职 ${d.active_count})`,
    }))
  }
  // person：来自远程搜索
  return (personOptionsByRow.value[idx] || []).map((p) => ({
    value: p.value,
    label: p.value + (p.department ? `（${p.department}）` : '') + (p.active ? '' : ' [离职]'),
  }))
}

async function remoteSearchPerson(idx: number, keyword: string) {
  personLoadingByRow.value[idx] = true
  try {
    const list = await distinctApi.persons({
      keyword,
      include_inactive: include_inactive.value,
      limit: 50,
    })
    // 保留已选项，避免下拉里看不到自己选的（如果搜索结果不含）
    const selected = new Set(form.filters[idx].values)
    const seen = new Set(list.map((p) => p.value))
    const merged = [...list]
    selected.forEach((v) => {
      if (!seen.has(v)) merged.push({ value: v, label: v, department: null, active: true })
    })
    personOptionsByRow.value[idx] = merged
  } catch {
    personOptionsByRow.value[idx] = []
  } finally {
    personLoadingByRow.value[idx] = false
  }
}

async function onPersonFocus(idx: number) {
  if (form.filters[idx].field_code !== 'person') return
  if (!personOptionsByRow.value[idx] || personOptionsByRow.value[idx].length === 0) {
    await remoteSearchPerson(idx, '')
  }
}

const filterPreview = computed(() => {
  if (!form.person_scope_enabled || !form.filters.length) return ''
  return form.filters
    .map((f) => {
      const op = f.operator === 'eq' ? '∈' : '∉'
      const vals = f.values.length ? `(${f.values.join(', ')})` : '(未选)'
      return `${fieldLabel(f.field_code)} ${op} ${vals}`
    })
    .join('  AND  ')
})

function buildPayload(): ScopePayload {
  return {
    name: form.name.trim(),
    description: form.description.trim() || null,
    dimension: form.person_reference_mode ? 'org' : form.dimension,
    org_scope_enabled: form.person_reference_mode ? false : form.org_scope_enabled,
    org_scope_unlimited: form.person_reference_mode ? false : form.org_scope_unlimited,
    selections:
      !form.person_reference_mode && form.org_scope_enabled && !form.org_scope_unlimited
        ? form.selections.map((s) => ({
            node_id: s.node_id,
            include_descendants: s.include_descendants,
          }))
        : [],
    person_scope_enabled: form.person_reference_mode || form.person_scope_enabled,
    person_references: form.person_references.map(r => ({ ...r })),
    filters: !form.person_reference_mode && form.person_scope_enabled
      ? form.filters.map((f, i) => ({
          field_code: f.field_code,
          operator: f.operator,
          values: f.values,
          order_index: i,
        }))
      : [],
  }
}

function validate(): string | null {
  if (!form.name.trim()) return '请填写名称'
  if (form.person_reference_mode) return form.person_references.length ? null : '请至少添加 1 条稳定人员记录'
  if (!form.org_scope_enabled && !form.person_scope_enabled)
    return '至少启用「管理组织范围」或「管理人员范围」之一'
  if (
    form.org_scope_enabled &&
    !form.org_scope_unlimited &&
    form.selections.length === 0
  )
    return `请勾选${treeLabel.value}节点，或选择「不限范围」`
  if (form.person_scope_enabled) {
    if (!form.filters.length && !form.person_references.length) return '请至少添加 1 条人员筛选条件或稳定人员记录'
    for (let i = 0; i < form.filters.length; i++) {
      if (form.filters[i].values.length === 0)
        return `第 ${i + 1} 条筛选条件未选值`
    }
  }
  return null
}

async function save() {
  if (!drawerOpen.value || saving.value || !canSave.value || orgProblem.value) return
  const current = identity
  const err = validate()
  if (err) {
    ElMessage.warning(err)
    return
  }
  saving.value = true
  try {
    const payload = buildPayload()
    if (editing.value) {
      await scopesApi.update(editing.value.id, payload)
      if (current !== identity) return
      ElMessage.success('已保存')
    } else {
      await scopesApi.create(payload)
      if (current !== identity) return
      ElMessage.success('已创建')
    }
    drawerOpen.value = false
    await loadList()
  } catch (e: any) {
    if (current !== identity) return
    const status = e?.response?.status
    if (selectingTree.value && (status === 403 || status === 409)) {
      ++treeRequest; currentTree.value = []; list.value = []
      orgError.value = `${treeLabel.value}范围或权限已变化，请重新打开标签。`
      await loadList()
    } else ElMessage.error(status === 400 && e.response.data?.detail === '标签名已存在' ? '标签名已存在' : '标签保存失败，请核对填写内容。')
  } finally {
    if (current === identity) saving.value = false
  }
}

async function handleDelete(row: ScopeTagItem) {
  try {
    await ElMessageBox.confirm(`确认删除标签「${row.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await scopesApi.remove(row.id)
    ElMessage.success('已删除')
    await loadList()
  } catch (e: any) {
    ElMessage.error(e?.response?.status === 403 ? '没有删除权限或范围已失效。' : '删除失败，请核对标签引用。')
    await loadList()
  }
}

async function onDimensionChange(dimension: 'org' | 'cost_center') {
  const current = treeRequest
  if (form.selections.length || form.org_scope_unlimited) {
    try {
      await ElMessageBox.confirm('切换维度会清空当前节点及不限范围设置，确认继续？', '提示', { type: 'warning' })
    } catch { return }
  }
  if (drawerOpen.value && current === treeRequest) form.dimension = dimension
}

watch(() => [store.user?.id, JSON.stringify(store.menus)], () => {
  comparing.value = undefined
  ++identity; ++listRequest; ++treeRequest; orgLoading.value = false
  drawerOpen.value = false; saving.value = false; resetForm()
  list.value = []; currentTree.value = []; employmentTypes.value = []; employmentEntities.value = []
  void loadList()
}, { flush: 'sync' })
onBeforeUnmount(() => { ++identity; ++listRequest; ++treeRequest })
onMounted(loadList)
</script>

<template>
  <div style="padding: 24px">
    <el-card>
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center">
          <span style="font-size: 16px; font-weight: 600">
            管理单元（数据范围标签，共 {{ filteredList.length }} 个）
          </span>
          <div style="display: flex; gap: var(--spacing-2)">
            <PermissionButton v-if="canCompare('org')" menu="system.scopes" op="V" @click="comparing = 'org'">组织树对照</PermissionButton>
            <PermissionButton v-if="canCompare('cost_center')" menu="system.scopes" op="V" @click="comparing = 'cost_center'">成本中心树对照</PermissionButton>
            <PermissionButton menu="system.scopes" op="C" @click="openCreate(true)">新建稳定人员标签</PermissionButton><PermissionButton menu="system.scopes" op="C" type="primary" @click="openCreate()">
            <el-icon style="margin-right: 4px"><Plus /></el-icon>新建标签
          </PermissionButton></div>
        </div>
      </template>

      <el-alert type="info" :closable="false" show-icon style="margin-bottom: 16px">
        <p style="margin: 0; line-height: 1.6">
          每个标签包含「管理组织范围」和「管理人员范围」两段，可独立启用。
          管理组织范围按成本中心或组织树勾选；管理人员范围按用工类型 / 用工主体 / 人员添加筛选条件。
          单标签内两段取交集，多标签之间取并集。
        </p>
      </el-alert>

      <el-form inline style="margin-bottom: 16px">
        <el-form-item label="维度">
          <el-select v-model="filterDim" placeholder="全部" clearable style="width: 200px">
            <el-option v-for="d in DIM_OPTS" :key="d.value" :label="d.label" :value="d.value" />
          </el-select>
        </el-form-item>
      </el-form>

      <div style="overflow-x: auto">
        <el-table v-loading="loading" :data="filteredList" stripe style="width: 100%" max-height="600">
          <el-table-column label="标签名" min-width="200">
            <template #default="{ row }">
              <strong>{{ row.name }}</strong>
              <div v-if="row.description" style="color: var(--color-text-secondary); font-size: 12px; margin-top: 2px">
                {{ row.description }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="组织维度" width="120">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ dimLabel(row) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="范围概要" min-width="240">
            <template #default="{ row }">{{ summary(row) }}</template>
          </el-table-column>
          <el-table-column label="使用用户" width="100">
            <template #default="{ row }">{{ row.used_by_users }}</template>
          </el-table-column>
          <el-table-column label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <PermissionButton menu="system.scopes" op="U" size="small" @click="openEdit(row)">
                <el-icon style="margin-right: 4px"><Edit /></el-icon>编辑
              </PermissionButton>
              <PermissionButton menu="system.scopes" op="D" size="small" type="danger" @click="handleDelete(row)">
                <el-icon style="margin-right: 4px"><Delete /></el-icon>删除
              </PermissionButton>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-card>
    <TreeComparisonDrawer v-if="comparing && canCompare(comparing)" :key="comparing" :dimension="comparing" @close="comparing = undefined" />

    <el-drawer
      v-model="drawerOpen"
      :title="editing ? `编辑标签 · ${editing.name}` : '新建标签'"
      direction="rtl"
      size="720px"
    >
      <el-form label-position="top">
        <el-form-item label="标签名" required>
          <el-input v-model="form.name" maxlength="64" placeholder="如：研发部正式员工" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>

        <PersonReferencePicker v-if="form.person_reference_mode" v-model="form.person_references" :op="editing ? 'U' : 'C'" :disabled="saving" />
        <template v-else>
        <el-checkbox v-model="include_inactive" style="margin-bottom: 12px">
          含停用组织 / 失效成本中心 / 离职人员（影响下方树和人员下拉）
        </el-checkbox>

        <!-- ===== 管理组织范围 ===== -->
        <el-card shadow="never" style="margin-bottom: 16px">
          <template #header>
            <div style="display: flex; justify-content: space-between; align-items: center">
              <strong>管理组织范围</strong>
              <el-switch v-model="form.org_scope_enabled" />
            </div>
          </template>

          <template v-if="form.org_scope_enabled">
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 12px">
              <el-form-item label="维度" required style="margin-bottom: 0">
                <el-select :model-value="form.dimension" style="width: 100%" @change="onDimensionChange">
                  <el-option label="成本中心" value="cost_center" />
                  <el-option label="组织" value="org" />
                </el-select>
              </el-form-item>
              <el-form-item label="不限范围" style="margin-bottom: 0">
                <el-switch
                  v-model="form.org_scope_unlimited"
                  :disabled="(orgLoading || !currentTree[0]?.can_unlimited) && !form.org_scope_unlimited"
                  active-text="不限（该维度无约束）"
                  inactive-text="按下方勾选"
                />
              </el-form-item>
            </div>

            <p v-if="orgProblem" role="status">{{ orgProblem }}</p>
            <div v-if="!form.org_scope_unlimited && currentTree.length" v-show="!orgLoading">
              <div style="margin-bottom: 8px; font-size: 13px; color: var(--color-text-secondary)">
                选择节点（{{ form.selections.length }} 个已勾选）
              </div>
              <HierarchyTreePicker :key="`${form.dimension}:${editing?.id}`" v-model="form.selections" :tree="currentTree" class="tree-scope-picker" />
            </div>
          </template>
          <div v-else style="color: var(--color-text-placeholder); font-size: 13px">
            未启用 — 该标签将不约束组织范围
          </div>
        </el-card>

        <!-- ===== 管理人员范围 ===== -->
        <el-card shadow="never">
          <template #header>
            <div style="display: flex; justify-content: space-between; align-items: center">
              <strong>管理人员范围</strong>
              <el-switch v-model="form.person_scope_enabled" />
            </div>
          </template>

          <template v-if="form.person_scope_enabled">
            <div style="margin-bottom: 8px; font-size: 13px; color: var(--color-text-secondary)">
              筛选条件（满足全部）
            </div>
            <div
              v-for="(f, idx) in form.filters"
              :key="idx"
              style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 8px"
            >
              <el-select
                v-model="f.field_code"
                style="width: 130px; flex-shrink: 0"
                @change="onFieldChange(idx)"
              >
                <el-option v-for="o in FIELD_OPTS" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
              <el-select v-model="f.operator" style="width: 100px; flex-shrink: 0">
                <el-option v-for="o in OP_OPTS" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
              <el-select
                v-model="f.values"
                multiple
                filterable
                :remote="f.field_code === 'person'"
                :remote-method="f.field_code === 'person' ? (kw: string) => remoteSearchPerson(idx, kw) : undefined"
                :loading="!!personLoadingByRow[idx]"
                placeholder="选择值"
                style="flex: 1; min-width: 200px"
                @focus="onPersonFocus(idx)"
              >
                <el-option
                  v-for="o in valueOptionsFor(idx)"
                  :key="o.value"
                  :label="o.label"
                  :value="o.value"
                />
              </el-select>
              <el-button link type="danger" @click="removeFilter(idx)">
                <el-icon><Close /></el-icon>
              </el-button>
            </div>
            <el-button type="primary" plain size="small" @click="addFilter">
              <el-icon style="margin-right: 4px"><Plus /></el-icon>添加条件
            </el-button>

            <div
              v-if="filterPreview"
              style="margin-top: 12px; padding: 8px 12px; background: var(--el-fill-color-light); border-radius: 4px; font-size: 12px; color: var(--color-text-secondary); font-family: monospace"
            >
              {{ filterPreview }}
            </div>
          </template>
          <div v-else style="color: var(--color-text-placeholder); font-size: 13px">
            未启用 — 该标签将不约束人员范围
          </div>
        </el-card>
        </template>
      </el-form>

      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <PermissionButton menu="system.scopes" :op="editing ? 'U' : 'C'" @click="drawerOpen = false">取消</PermissionButton>
          <PermissionButton menu="system.scopes" :op="editing ? 'U' : 'C'" type="primary" :disabled="!!orgProblem" :loading="saving" @click="save">保存</PermissionButton>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.tree-scope-picker :deep(.tree-body) {
  contain: layout paint style;
}
.tree-scope-picker :deep(.tree-row) {
  content-visibility: auto;
  contain-intrinsic-block-size: auto var(--ui-tree-name-height);
}
</style>
