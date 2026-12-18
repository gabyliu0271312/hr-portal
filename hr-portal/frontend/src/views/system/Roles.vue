<template>
  <div class="roles-page">
    <UiSurface>
      <template v-if="editingId === null">
        <header>
          <h2>角色配置（共 {{ list.length }} 个）</h2>
          <PermissionButton menu="system.roles" op="C" type="primary" @click="open()">新建角色</PermissionButton>
        </header>
        <UiTable :columns="columns" :rows="list" :loading="loading" max-height="65vh" sticky-header-top="0" aria-label="角色配置">
          <template #cell="{ column, row, value }">
            <template v-if="column.key === 'name'"><strong>{{ row.name }}</strong> <el-tag v-if="!row.is_active" size="small" type="info">已停用</el-tag></template>
            <div v-else-if="column.key === 'actions'" class="actions">
              <PermissionButton menu="system.roles" op="U" variant="link" @click="open(row.id)">编辑</PermissionButton>
              <PermissionButton menu="system.roles" op="U" variant="link" @click="onToggleActive(row)">{{ row.is_active ? '停用' : '启用' }}</PermissionButton>
            </div>
            <template v-else>{{ value ?? '—' }}</template>
          </template>
        </UiTable>
      </template>
      <template v-else>
        <header>
          <h2>{{ editingId === 'new' ? '新建角色' : `编辑角色 · ${form.name}` }}</h2>
          <div class="actions">
            <UiButton :disabled="saving" @click="editingId = null">取消</UiButton>
            <PermissionButton menu="system.roles" :op="editingId === 'new' ? 'C' : 'U'" type="primary" :disabled="saving" @click="save">保存</PermissionButton>
          </div>
        </header>
        <el-form label-position="top">
          <div class="actions">
            <el-form-item label="角色名" required><el-input v-model="form.name" /></el-form-item>
            <el-form-item v-if="editingId !== 'new'" label="状态">
              <UiSwitch v-model="form.is_active" aria-label="启用角色" />{{ form.is_active ? '启用' : '停用' }}
            </el-form-item>
          </div>
          <el-form-item label="描述"><el-input v-model="form.description" type="textarea" :rows="2" placeholder="该角色的职责说明" /></el-form-item>
        </el-form>
        <h3>AI 能力授权</h3>
        <AiCapabilityGrantEditor v-model="form.ai_capability_ids" />
        <h3>菜单与操作权限矩阵</h3>
        <div v-if="showAccess" class="access">
          <UiCheckbox v-model="form.mcp_access">MCP 接入</UiCheckbox>
          <span>仅允许本人连接，不会增加查看、导出或人员范围权限。</span>
        </div>
        <RoleMenuMatrix v-model="form.menus" :menus="menus" :switch-enabled="switchEnabled" />
        <h3>可见字段分类</h3>
        <p v-if="!categories.length">暂无字段分类。请到系统设置 → 字段分类管理创建后再配置。</p>
        <div v-else class="actions">
          <UiCheckbox v-for="c in categories" :key="c.id" :model-value="selected.includes(c.id)"
            @update:model-value="toggleCategory(c.id, $event)">
            {{ c.name }} <el-tag v-if="c.is_sensitive" size="small" type="danger">敏感</el-tag>（{{ c.field_count }} 字段）
          </UiCheckbox>
        </div>
      </template>
    </UiSurface>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import RoleMenuMatrix from '@/components/system/RoleMenuMatrix.vue'
import AiCapabilityGrantEditor from '@/components/system/AiCapabilityGrantEditor.vue'
import { rolesApi, menusApi, type MenuNode, type RoleListItem, type RoleMenuItem } from '@/api/roles'
import { identitySwitchApi } from '@/api/identitySwitch'
import { fieldCategoriesApi, type FieldCategory } from '@/api/field_categories'

const columns: UiTableColumn[] = [
  { key: 'name', label: '角色名', minWidth: 160 }, { key: 'description', label: '描述', minWidth: 220, fill: true },
  { key: 'user_count', label: '绑定用户', width: 110 }, { key: 'menu_count', label: '菜单数', width: 90 },
  { key: 'actions', label: '操作', fixed: 'right', width: 170 },
]
const list = ref<RoleListItem[]>([])
const menus = ref<MenuNode[]>([])
const categories = ref<FieldCategory[]>([])
const selected = ref<number[]>([])
let categoriesChanged = false
function toggleCategory(id: number, checked: boolean) {
  selected.value = checked ? [...selected.value, id] : selected.value.filter(item => item !== id)
  categoriesChanged = true
}
const switchEnabled = ref(false)
const showAccess = ref(false)
const editingId = ref<number | 'new' | null>(null)
const form = ref({ name: '', description: '', is_active: true, menus: [] as RoleMenuItem[], identity_switch_generation: 0, ai_capability_ids: [] as string[], mcp_access: false })
const loading = ref(false)
const saving = ref(false)

async function loadList() {
  loading.value = true
  try {
    list.value = (await rolesApi.list()).items
  } catch {
    ElMessage.error('加载角色失败')
  } finally {
    loading.value = false
  }
}

async function open(id?: number) {
  try {
    const [capability, items, detail, fields, visible] = await Promise.all([
      identitySwitchApi.capability(), menusApi.list(), id ? rolesApi.get(id) : null,
      fieldCategoriesApi.list().catch(() => []), id ? fieldCategoriesApi.getRoleVisible(id).catch(() => []) : [],
    ])
    menus.value = items
    switchEnabled.value = capability.others_enabled
    categories.value = fields
    selected.value = visible
    categoriesChanged = false
    showAccess.value = import.meta.env.VITE_MCP_SANDBOX === '022-synthetic' && (!detail || typeof detail.mcp_access === 'boolean')
    form.value = {
      name: detail?.name ?? '', description: detail?.description ?? '', is_active: detail?.is_active ?? true,
      menus: detail?.menus.map(item => ({ ...item })) ?? [], ai_capability_ids: detail?.ai_capability_ids ?? [],
      identity_switch_generation: detail?.identity_switch_generation ?? capability.generation, mcp_access: detail?.mcp_access ?? false,
    }
    editingId.value = id ?? 'new'
  } catch {
    ElMessage.error('加载角色配置失败')
  }
}

async function save() {
  if (saving.value || editingId.value === null) return
  if (!form.value.name.trim()) return ElMessage.warning('请填写角色名')
  saving.value = true
  try {
    const { is_active, mcp_access, description, ...rest } = form.value
    const payload = { ...rest, description: description || undefined, ...(showAccess.value ? { mcp_access } : {}) }
    if (editingId.value === 'new') {
      const created = await rolesApi.create(payload)
      if (selected.value.length) await fieldCategoriesApi.setRoleVisible(created.id, selected.value).catch(() => ElMessage.warning('字段分类未保存'))
      ElMessage.success('角色已创建')
    } else {
      await rolesApi.update(editingId.value, { ...payload, is_active })
      if (categoriesChanged) await fieldCategoriesApi.setRoleVisible(editingId.value, selected.value).catch(() => ElMessage.warning('字段分类未保存'))
      ElMessage.success('角色已更新')
    }
    editingId.value = null
    await loadList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function onToggleActive(row: RoleListItem) {
  const action = row.is_active ? '停用' : '启用'
  try {
    await ElMessageBox.confirm(`${action}角色 "${row.name}"？`, '提示', { type: 'warning', confirmButtonText: action, cancelButtonText: '取消' })
  } catch { return }
  try {
    if (row.is_active) await rolesApi.deactivate(row.id)
    else await rolesApi.activate(row.id)
    ElMessage.success(`已${action}`)
    await loadList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || `${action}失败`)
  }
}
onMounted(loadList)
</script>

<style scoped>
.roles-page { padding: var(--spacing-6); }
header, .actions, .access { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-3); }
header { justify-content: space-between; margin-bottom: var(--spacing-4); }
h2, h3 { font-weight: var(--font-weight-semibold); margin: 0; font-size: var(--font-size-lg); }
h3 { margin: var(--spacing-6) 0 var(--spacing-2); font-size: var(--font-size-md); }
.access { margin-bottom: var(--spacing-3); }
p, .access span { color: var(--color-text-secondary); font-size: var(--font-size-sm); }
</style>
