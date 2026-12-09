<template>
  <section class="performance-role-configuration">
    <h1 class="role-page-title">角色配置</h1>

    <div class="role-tabs" role="tablist" aria-label="角色类型">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="role-tab"
        :class="{ active: activeTab === tab.key }"
        type="button"
        role="tab"
        :aria-selected="activeTab === tab.key"
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
      </button>
    </div>

    <section class="role-card">
      <PerformancePromptNotice v-if="activeTab === 'assessment'" class="role-hint" type="info">评估角色可以在绩效模板中被设为环节执行人</PerformancePromptNotice>
      <PerformanceListToolbar
        class="role-toolbar"
        :keyword="keyword"
        :search-placeholder="'通过角色名称搜索'"
        :search-aria-label="'通过角色名称搜索'"
        :filter-active="filterCount > 0"
        :filter-count="filterCount"
        @update:keyword="keyword = $event"
        @filter="toggleFilter"
      >
        <template #left>
          <PerformanceCreateButton v-if="activeTab === 'management'" label="新建角色" @click="goCreate" />
          <PerformanceCreateButton v-else label="添加评估角色" @click="openCreateDialog" />
        </template>
        <template #actions>
          <PerformanceExportButton v-if="activeTab === 'management'" :load-rows="exportRows" filename="绩效管理角色" :disabled="loading || !total" @success="ElMessage.success('导出成功')" @error="ElMessage.error('导出失败，请稍后重试')" />
        </template>
      </PerformanceListToolbar>

      <PerformanceFilterPopover
        :visible="filterOpen"
        :anchor="filterAnchor"
        aria-label="角色筛选"
        :width="activeTab === 'assessment' ? 'var(--performance-filter-popover-max-width)' : 'var(--performance-filter-popover-width)'"
        :body-padding="activeTab === 'assessment' ? 'var(--performance-filter-body-padding-compact)' : undefined"
        @close="cancelFilter"
      >
        <PerformanceFilterField v-for="field in filterFields" :key="field.key" v-model="draftFilters[field.key]" :field="field" />
        <template #footer>
          <PerformanceFilterActions
            :size="activeTab === 'assessment' ? 'default' : 'small'"
            :show-clear="activeTab === 'management'"
            @confirm="confirmFilter"
            @cancel="cancelFilter"
            @clear="clearFilter"
          />
        </template>
      </PerformanceFilterPopover>

      <PerformanceManagementTable
        :rows="filteredRows"
        :columns="tableColumns"
        :loading="loading"
        loading-text="正在加载角色"
        :empty-text="activeTab === 'management' ? '暂无管理角色' : '暂无评估角色'"
        table-aria-label="角色配置列表"
        pagination-aria-label="角色配置分页"
        :page="page"
        :page-size="pageSize"
        :total="total"
        @page-change="page = $event; void loadRoles()"
        @page-size-change="pageSize = $event; page = 1; void loadRoles()"
      >
        <template #cell="{ row, column, value }">
          <template v-if="column.key === 'name'">
            <span v-if="activeTab === 'assessment'">{{ row.name }}</span>
            <UiButton v-else class="role-name-button" variant="link" @click="goDetail(row)">{{ row.name }}</UiButton>
          </template>
          <span v-else-if="column.key === 'status'" class="role-status" :class="{ 'is-inactive': !row.isActive }"><i aria-hidden="true" />{{ row.status }}</span>
          <span v-else-if="column.key === 'updatedBy'" class="role-updater">{{ value }}</span>
          <div v-else-if="column.key === 'action'" class="role-actions">
            <template v-if="activeTab === 'assessment'">
              <template v-if="row.isSystem">
                <UiButton variant="text" aria-label="编辑角色" disabled>编辑</UiButton>
                <UiButton variant="text" aria-label="停用角色" disabled>停用</UiButton>
              </template>
              <template v-else>
                <UiButton variant="text" aria-label="编辑角色" @click="openEditDialog(row)">编辑</UiButton>
                <UiButton variant="text" :aria-label="row.isActive ? '停用角色' : '启用角色'" @click="openDeactivateDialog(row)">{{ row.isActive ? '停用' : '启用' }}</UiButton>
                <div class="role-more-wrap">
                  <el-dropdown trigger="click" placement="bottom-end" popper-class="performance-role-action-popper">
                    <button class="role-more-button" type="button" aria-label="更多操作">···</button>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item @click="openCopyDialog(row)">复制</el-dropdown-item>
                        <PerformanceDisabledReason :disabled="row.isActive" :reason="'需要先停用角色，再进行删除'">
                          <el-dropdown-item :disabled="row.isActive" @click="openAssessmentDeleteDialog(row)">删除</el-dropdown-item>
                        </PerformanceDisabledReason>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                </div>
              </template>
            </template>
            <template v-else>
              <PerformancePermissionButton allowed op="U" aria-label="编辑角色" @click="goEdit(row)">编辑</PerformancePermissionButton>
              <PerformancePermissionButton
                allowed
                op="U"
                :aria-label="row.isActive ? '停用角色' : '启用角色'"
                :disabled="row.isSystem || updatingRoleId === row.id"
                :title="row.isSystem ? '系统创建的角色不支持停用' : undefined"
                @click="toggleRoleStatus(row)"
              >{{ row.isActive ? '停用' : '启用' }}</PerformancePermissionButton>
              <div class="role-more-wrap">
                <el-dropdown trigger="click" :disabled="updatingRoleId === row.id" placement="bottom-end" popper-class="performance-role-action-popper">
                  <button class="role-more-button" type="button" aria-label="更多操作" :disabled="updatingRoleId === row.id">···</button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <PerformanceDisabledReason
                        :disabled="row.isSystem || row.isActive"
                        :reason="row.isSystem ? '系统创建的角色不支持删除' : '需要先停用角色，再进行删除'"
                      >
                        <el-dropdown-item :disabled="row.isSystem || row.isActive || updatingRoleId === row.id" @click="openDeleteDialog(row)">删除</el-dropdown-item>
                      </PerformanceDisabledReason>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </template>
          </div>
          <span v-else>{{ value }}</span>
        </template>
      </PerformanceManagementTable>
    </section>
    <PerformanceConfirmDialog
      v-model="deleteDialogVisible"
      message="确定删除吗？"
      description="删除后，该角色将从角色管理页面移除"
      :loading="deleting"
      :error-message="deleteError"
      @confirm="confirmDelete"
    />
    <PerformanceRoleFormDialog
      v-model="roleFormDialogVisible"
      :title="roleFormTitle"
      :initial="roleFormInitial"
      :loading="formSaving"
      @submit="submitRoleForm"
    />
    <PerformanceConfirmDialog
      v-model="deactivateDialogVisible"
      :message="deactivateMessage"
      description="停用后，后续配置的模板将不能在环节执行人中选择。"
      confirm-text="停用"
      cancel-text="取消"
      :loading="deactivating"
      :error-message="deactivateError"
      @confirm="confirmDeactivate"
    />
    <PerformanceConfirmDialog
      v-model="assessmentDeleteDialogVisible"
      :message="assessmentDeleteMessage"
      description="停用后，后续配置的模板将不能在环节执行人中选择此角色。"
      confirm-text="删除"
      cancel-text="取消"
      :loading="deleting"
      :error-message="deleteError"
      @confirm="confirmAssessmentDelete"
    />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { formatDisplayDateTime } from '@/utils/datetime'
import {
  performanceRoleApi,
  type PerformanceRoleListItem,
} from '@/api/performance'
import type { PerformanceTableColumn } from '@/components/performance/performanceTableColumns'
import PerformanceCreateButton from '@/components/performance/PerformanceCreateButton.vue'
import PerformancePromptNotice from '@/components/performance/PerformancePromptNotice.vue'
import PerformanceRoleFormDialog, { type PerformanceRoleFormValue } from '@/components/performance/PerformanceRoleFormDialog.vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'
import PerformanceDisabledReason from '@/components/performance/PerformanceDisabledReason.vue'
import PerformanceExportButton from '@/components/performance/PerformanceExportButton.vue'
import PerformanceFilterPopover from '@/components/performance/PerformanceFilterPopover.vue'
import PerformanceFilterField from '@/components/performance/PerformanceFilterField.vue'
import PerformanceFilterActions from '@/components/performance/PerformanceFilterActions.vue'
import type { PerformanceFilterField as PerformanceFilterFieldConfig, PerformanceFilterValues } from '@/components/performance/performanceFilterTypes'
import type { PerformanceSearchSelectOption } from '@/components/performance/PerformanceSearchSelect.vue'
import { usePerformanceFilterDraft } from '@/composables/usePerformanceFilterDraft'

type RoleTab = 'management' | 'assessment'

type RoleRow = {
  id: number
  name: string
  nameEn: string
  isActive: boolean
  isSystem: boolean
  description: string
  descriptionEn: string
  status: '已启用' | '已停用'
  memberSource: string
  updatedBy: string
  updatedAt: string
}

const tabs: Array<{ key: RoleTab; label: string }> = [
  { key: 'management', label: '管理角色' },
  { key: 'assessment', label: '评估角色' },
]

const tableColumns = computed<PerformanceTableColumn[]>(() => {
  const isAssessment = activeTab.value === 'assessment'
  const columns: PerformanceTableColumn[] = [
    { key: 'name', label: '角色', width: 180 },
    { key: 'description', label: '描述', width: isAssessment ? 180 : 280 },
  ]
  if (isAssessment) columns.push({ key: 'memberSource', label: '如何指定角色成员', width: 220 })
  columns.push(
    { key: 'status', label: '状态', width: 120 },
    { key: 'updatedBy', label: '更新人', width: isAssessment ? 120 : 180 },
  )
  columns.push({ key: 'updatedAt', label: '最近更新时间', width: 180 })
  columns.push({ key: 'action', label: '操作', width: 180, fixed: 'right' })
  return columns
})

const router = useRouter()
const route = useRoute()
const activeTab = ref<RoleTab>('management')
const keyword = ref('')
function queryPage(value: unknown, fallback: number) {
  const number = typeof value === 'string' ? Number(value) : NaN
  return Number.isSafeInteger(number) && number > 0 ? number : fallback
}
const page = ref(queryPage(route.query.page, 1))
const pageSize = ref(Math.min(100, queryPage(route.query.pageSize, 10)))
const total = ref(0)
const loading = ref(false)
const filteredRows = ref<RoleRow[]>([])
const updatingRoleId = ref<number | null>(null)
const pendingDeleteRole = ref<RoleRow | null>(null)
const deleteDialogVisible = ref(false)
const deleteError = ref('')
const deleting = ref(false)
const roleFormDialogVisible = ref(false)
const roleFormMode = ref<'create' | 'edit' | 'copy'>('create')
const roleFormTitle = ref('添加评估角色')
const roleFormInitial = ref<PerformanceRoleFormValue>({ name: { zh: '', en: '' }, description: { zh: '', en: '' } })
const formSaving = ref(false)
const pendingEditRole = ref<RoleRow | null>(null)
const deactivateDialogVisible = ref(false)
const pendingDeactivateRole = ref<RoleRow | null>(null)
const deactivating = ref(false)
const deactivateError = ref('')
const deactivateMessage = computed(() => pendingDeactivateRole.value ? `确定停用「${pendingDeactivateRole.value.name}」吗？` : '')
const assessmentDeleteDialogVisible = ref(false)
const pendingAssessmentDeleteRole = ref<RoleRow | null>(null)
const assessmentDeleteMessage = computed(() => pendingAssessmentDeleteRole.value ? `确定删除「${pendingAssessmentDeleteRole.value.name}」吗？` : '')
let requestId = 0

const STATUS_OPTIONS: PerformanceSearchSelectOption[] = [
  { value: 'active', label: '已启用' },
  { value: 'inactive', label: '已停用' },
]
const filterFields: PerformanceFilterFieldConfig[] = [
  { key: 'status', label: '状态', type: 'select', options: STATUS_OPTIONS, placeholder: '请选择' },
]
type RoleFilterValues = PerformanceFilterValues & { status: string[] }
const filterDraft = usePerformanceFilterDraft<RoleFilterValues>(() => ({ status: [] }))
const { applied: appliedFilters, draft: draftFilters, activeCount: filterCount, open: openFilterDraft, confirm: confirmFilterDraft, cancel: cancelFilterDraft, clear: clearFilterDraft, reset: resetFilterDraft } = filterDraft
const filterOpen = ref(false)
const filterAnchor = ref<HTMLElement | null>(null)

function toggleFilter(anchor?: HTMLElement) {
  if (filterOpen.value) { cancelFilter(); return }
  if (anchor instanceof HTMLElement) filterAnchor.value = anchor
  openFilterDraft()
  filterOpen.value = true
}
function confirmFilter() {
  confirmFilterDraft()
  filterOpen.value = false
  page.value = 1
  void loadRoles()
}
function cancelFilter() {
  cancelFilterDraft()
  filterOpen.value = false
}
function clearFilter() {
  clearFilterDraft()
}

function toRoleRow(item: PerformanceRoleListItem): RoleRow {
  return {
    id: item.id,
    name: item.name,
    nameEn: item.name_en || '',
    isActive: item.is_active,
    isSystem: item.is_system,
    description: item.description || '--',
    descriptionEn: item.description_en || '',
    memberSource: item.member_source || '--',
    status: item.is_active ? '已启用' : '已停用',
    updatedBy: '--',
    updatedAt: formatDisplayDateTime(item.updated_at),
  }
}

async function loadRoles() {
  const currentRequest = ++requestId
  loading.value = true
  try {
    const roleType = activeTab.value === 'assessment' ? 'ASSESSMENT' : 'MANAGEMENT'
    const status = appliedFilters.value.status[0]
    const isActive = status === 'active' ? true : status === 'inactive' ? false : undefined
    const result = await performanceRoleApi.list(keyword.value, page.value, pageSize.value, roleType, isActive)
    if (currentRequest !== requestId) return
    filteredRows.value = result.items.map(toRoleRow)
    total.value = result.total
  } catch (error: any) {
    if (currentRequest !== requestId) return
    filteredRows.value = []
    total.value = 0
    ElMessage.error(error?.response?.data?.detail || '角色列表加载失败')
  } finally {
    if (currentRequest === requestId) loading.value = false
  }
}

watch(keyword, () => {
  page.value = 1
  void loadRoles()
})

watch(activeTab, () => {
  resetFilterDraft()
  page.value = 1
  void loadRoles()
})

onMounted(() => void loadRoles())

async function exportRows() {
  const exported = [['角色', '描述', '状态', '更新人', '最近更新时间']]
  let currentPage = 1
  let expected: number | undefined
  let count = 0
  const status = appliedFilters.value.status[0]
  const isActive = status === 'active' ? true : status === 'inactive' ? false : undefined
  do {
    const result = await performanceRoleApi.list(keyword.value, currentPage, 100, 'MANAGEMENT', isActive)
    if (expected === undefined) expected = result.total
    if (result.total !== expected || (count < expected && !result.items.length)) throw new Error('角色列表已变化，请刷新后重试')
    exported.push(...result.items.map(item => [item.name, item.description || '--', item.is_active ? '已启用' : '已停用', '--', formatDisplayDateTime(item.updated_at)]))
    count += result.items.length
    currentPage += 1
  } while (count < expected)
  return exported
}

function goCreate() {
  void router.push({ name: 'PerformancePermissionRoleCreate' })
}

function goEdit(row: RoleRow) {
  void router.push({ name: 'PerformancePermissionRoleEdit', params: { roleId: row.id } })
}

async function toggleRoleStatus(row: RoleRow) {
  if (row.isSystem || updatingRoleId.value !== null) return
  updatingRoleId.value = row.id
  try {
    await performanceRoleApi.updateStatus(row.id, !row.isActive)
    filteredRows.value = filteredRows.value.map(item => item.id === row.id
      ? { ...item, isActive: !row.isActive, status: row.isActive ? '已停用' : '已启用' }
      : item)
    ElMessage.success(row.isActive ? '角色已停用' : '角色已启用')
    await loadRoles()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '角色状态更新失败')
  } finally {
    updatingRoleId.value = null
  }
}

function openDeleteDialog(row: RoleRow) {
  if (row.isActive || row.isSystem || updatingRoleId.value === row.id) return
  pendingDeleteRole.value = row
  deleteError.value = ''
  deleteDialogVisible.value = true
}

async function confirmDelete() {
  const role = pendingDeleteRole.value
  if (!role || deleting.value) return
  deleting.value = true
  try {
    await performanceRoleApi.remove(role.id)
  } catch (error: any) {
    deleteError.value = error?.response?.data?.detail || '角色删除失败'
    deleting.value = false
    return
  }
  deleteDialogVisible.value = false
  pendingDeleteRole.value = null
  filteredRows.value = filteredRows.value.filter(item => item.id !== role.id)
  if (filteredRows.value.length === 0 && page.value > 1) page.value -= 1
  total.value = Math.max(0, total.value - 1)
  deleting.value = false
  ElMessage.success('角色已删除')
  await loadRoles()
}

function toFormValue(row: RoleRow): PerformanceRoleFormValue {
  return { name: { zh: row.name, en: row.nameEn }, description: { zh: row.description === '--' ? '' : row.description, en: row.descriptionEn } }
}

function openCreateDialog() {
  roleFormMode.value = 'create'
  roleFormTitle.value = '添加评估角色'
  roleFormInitial.value = { name: { zh: '', en: '' }, description: { zh: '', en: '' } }
  roleFormDialogVisible.value = true
}

function openEditDialog(row: RoleRow) {
  roleFormMode.value = 'edit'
  roleFormTitle.value = '编辑评估角色'
  roleFormInitial.value = toFormValue(row)
  pendingEditRole.value = row
  roleFormDialogVisible.value = true
}

function openCopyDialog(row: RoleRow) {
  roleFormMode.value = 'copy'
  roleFormTitle.value = '添加评估角色'
  roleFormInitial.value = { name: { zh: `${row.name} 副本`, en: row.nameEn ? `${row.nameEn} Copy` : '' }, description: { zh: row.description === '--' ? '' : row.description, en: row.descriptionEn } }
  roleFormDialogVisible.value = true
}

async function submitRoleForm(payload: PerformanceRoleFormValue) {
  if (formSaving.value) return
  formSaving.value = true
  try {
    if (roleFormMode.value === 'edit' && pendingEditRole.value) {
      await performanceRoleApi.update(pendingEditRole.value.id, {
        name: payload.name.zh,
        name_en: payload.name.en || undefined,
        description: payload.description.zh || null,
        description_en: payload.description.en || undefined,
      })
      ElMessage.success('评估角色已更新')
    } else {
      await performanceRoleApi.create({
        name: payload.name.zh,
        name_en: payload.name.en || undefined,
        description: payload.description.zh || null,
        description_en: payload.description.en || undefined,
        role_type: 'ASSESSMENT',
      })
      ElMessage.success(roleFormMode.value === 'copy' ? '评估角色已复制' : '评估角色已创建')
    }
    roleFormDialogVisible.value = false
    pendingEditRole.value = null
    await loadRoles()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '保存失败')
  } finally {
    formSaving.value = false
  }
}

function openDeactivateDialog(row: RoleRow) {
  if (row.isSystem) return
  pendingDeactivateRole.value = row
  deactivateError.value = ''
  deactivateDialogVisible.value = true
}

async function confirmDeactivate() {
  const role = pendingDeactivateRole.value
  if (!role || deactivating.value) return
  deactivating.value = true
  try {
    await performanceRoleApi.updateStatus(role.id, !role.isActive)
  } catch (error: any) {
    deactivateError.value = error?.response?.data?.detail || '角色状态更新失败'
    deactivating.value = false
    return
  }
  deactivateDialogVisible.value = false
  pendingDeactivateRole.value = null
  deactivating.value = false
  ElMessage.success(role.isActive ? '角色已停用' : '角色已启用')
  await loadRoles()
}

function openAssessmentDeleteDialog(row: RoleRow) {
  if (row.isActive || row.isSystem) return
  pendingAssessmentDeleteRole.value = row
  deleteError.value = ''
  assessmentDeleteDialogVisible.value = true
}

async function confirmAssessmentDelete() {
  const role = pendingAssessmentDeleteRole.value
  if (!role || deleting.value) return
  deleting.value = true
  try {
    await performanceRoleApi.remove(role.id)
  } catch (error: any) {
    deleteError.value = error?.response?.data?.detail || '角色删除失败'
    deleting.value = false
    return
  }
  assessmentDeleteDialogVisible.value = false
  pendingAssessmentDeleteRole.value = null
  deleting.value = false
  ElMessage.success('评估角色已删除')
  await loadRoles()
}

function goDetail(row: RoleRow) {
  void router.push({ name: 'PerformancePermissionRoleDetail', params: { roleId: row.id }, query: { listPage: page.value, listPageSize: pageSize.value } })
}
</script>

<style scoped>
.performance-role-configuration { min-height: 0; color: var(--color-text-primary); font-family: var(--font-sans); }
.role-page-title { margin: 0 0 16px; font-size: 20px; font-weight: 600; line-height: 28px; }
.role-tabs { display: flex; height: 48px; align-items: stretch; border-bottom: 1px solid rgba(31, 35, 41, .15); }
.role-tab { position: relative; min-width: 104px; padding: 0 16px; border: 0; background: transparent; color: var(--color-text-tertiary); cursor: pointer; font: 400 16px/24px var(--font-sans); }
.role-tab.active { color: var(--color-primary); font-weight: 600; }
.role-tab.active::after { position: absolute; right: 16px; bottom: -1px; left: 16px; height: 3px; border-radius: 3px 3px 0 0; background: var(--color-primary); content: ''; }
.role-card { box-sizing: border-box; margin-top: 16px; padding: 10px; border-radius: 8px; background: var(--color-bg-card); box-shadow: rgba(31, 35, 41, .02) 0 1px 2px -2px, rgba(31, 35, 41, .02) 0 2px 4px, rgba(31, 35, 41, .02) 0 2px 8px 2px; }
.role-toolbar :deep(.list-toolbar) { margin-bottom: 8px; }
.role-hint { margin-bottom: var(--spacing-2); }
.role-name-button { font: inherit; text-align: left; }
.role-status { display: inline-flex; align-items: center; gap: var(--spacing-2); line-height: var(--performance-button-line-height); white-space: nowrap; }
.role-status i { display: block; flex: none; width: var(--performance-role-status-dot-size); height: var(--performance-role-status-dot-size); border-radius: var(--radius-pill); background: var(--performance-role-status-active-dot); }
.role-status.is-inactive i { background: var(--color-text-danger-strong); }
.role-updater { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.role-actions { display: inline-flex; align-items: center; gap: 2px; white-space: nowrap; }
.role-actions :deep(.performance-button--text:disabled) { color: var(--performance-button-link-disabled-color); opacity: 1; }
.role-actions :deep(.performance-button--text[title]) { cursor: not-allowed; }
.role-more-wrap { position: relative; }
.role-more-button { width: 24px; height: 24px; padding: 0; border: 0; border-radius: var(--performance-button-radius); background: transparent; color: var(--color-text-tertiary); cursor: pointer; font-size: 16px; line-height: 18px; }
.role-more-button:hover:not(:disabled), .role-more-button:focus-visible { background: var(--performance-button-text-hover-background); outline: 0; }
.role-more-button:disabled { color: var(--performance-button-link-disabled-color); cursor: not-allowed; }
@media (max-width: 720px) { .role-toolbar :deep(.list-toolbar) { flex-wrap: wrap; }.role-card { padding: 8px; } }
</style>
