<template>
  <PerformanceListPage title="绩效模板">
      <PerformanceListToolbar v-model:keyword="keyword" search-aria-label="通过名称、备注搜索" @filter="showComingSoon('筛选')">
        <template #left>
          <UiButton variant="primary" class="create-button" @click="openCreatePage">
            <el-icon><Plus /></el-icon>
            <span>新建</span>
          </UiButton>
        </template>
      </PerformanceListToolbar>

      <div v-if="loading" class="template-loading" role="status">正在加载绩效模板...</div>
      <div v-else-if="loadError" class="template-empty" role="alert">
        <span>{{ loadError }}</span>
        <UiButton @click="loadTemplates">重试</UiButton>
      </div>
      <div v-else-if="filteredTemplates.length === 0" class="template-empty">
        <el-empty :description="keyword ? '没有找到匹配的绩效模板' : '暂无绩效模板'" />
      </div>
      <UiTable v-else :rows="filteredTemplates" :columns="columns" :row-key="templateRowKey" :max-height="600" aria-label="绩效模板列表">
        <template #cell="{ row, column, value }">
          <span v-if="column.key === 'description'" :title="value">{{ value }}</span>
          <span v-else-if="column.key === 'status'" class="status-badge" :class="`status-${row.status}`">
            <i aria-hidden="true"></i>{{ templateStatusLabel(row.status) }}
          </span>
          <div v-else-if="column.key === 'actions'" class="row-actions">
            <PerformancePermissionButton :allowed="true" op="U" class="template-row-button" @click="openEditPage(row)">编辑</PerformancePermissionButton>
            <PerformancePermissionButton :allowed="true" op="U" class="template-row-button" :disabled="row.status === 'DRAFT'" @click="handleTemplateAction(row.status === 'active' ? '停用' : '启用', row)">{{ row.status === 'active' ? '停用' : '启用' }}</PerformancePermissionButton>
            <el-dropdown trigger="click" @command="(action: string) => handleTemplateAction(action, row)">
              <el-button class="more-button" link aria-label="更多操作"><el-icon><MoreFilled /></el-icon></el-button>
              <template #dropdown>
                <el-dropdown-menu class="template-action-menu">
                  <el-dropdown-item command="复制" :disabled="copyingTemplateId !== null">复制</el-dropdown-item>
                  <el-dropdown-item command="删除" :disabled="!row.deletable" class="template-delete-item">
                    <PerformanceDisabledReason :disabled="!row.deletable" :reason="row.deleteReason" class="template-delete-reason"><span :class="{ 'template-delete-disabled': !row.deletable }">删除</span></PerformanceDisabledReason>
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
          <template v-else>{{ value }}</template>
        </template>
      </UiTable>

      <div class="template-pagination" aria-label="模板分页">
        <span>共 {{ filteredTemplates.length }} 条</span>
        <el-button link disabled aria-label="上一页"><el-icon><ArrowLeftBold /></el-icon></el-button>
        <button class="page-current" type="button" aria-current="page">1</button>
        <el-button link disabled aria-label="下一页"><el-icon><ArrowRightBold /></el-icon></el-button>
        <span class="page-size">10 条/页 <el-icon><ArrowDown /></el-icon></span>
      </div>
    <el-alert v-if="notice" class="template-notice" :title="notice" type="info" show-icon closable @close="notice = ''" />
    <PerformanceConfirmDialog v-model="deleteDialogVisible" :loading="deleting" @confirm="confirmDelete" />
  </PerformanceListPage>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { performanceTemplateApi } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import UiButton from '@/components/ui/UiButton.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceDisabledReason from '@/components/performance/PerformanceDisabledReason.vue'
import PerformanceListPage from '@/components/performance/PerformanceListPage.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'
import { ArrowDown, ArrowLeftBold, ArrowRightBold, MoreFilled, Plus } from '@element-plus/icons-vue'

type TemplateStatus = 'active' | 'inactive' | 'DRAFT'

interface PerformanceTemplate {
  templateId?: number
  name: string
  description: string
  status: TemplateStatus
  createdAt: string
  deletable: boolean
  deleteReason: string
}

const keyword = ref('')
const loading = ref(true)
const loadError = ref('')
const notice = ref('')
const deleteDialogVisible = ref(false)
const deleting = ref(false)
const copyingTemplateId = ref<number | null>(null)
const pendingDeleteTemplate = ref<PerformanceTemplate | null>(null)
const router = useRouter()

const templates = ref<PerformanceTemplate[]>([])
const columns: UiTableColumn[] = [
  { key: 'name', label: '名称', minWidth: 220 },
  { key: 'description', label: '描述', minWidth: 300 },
  { key: 'status', label: '状态', minWidth: 130 },
  { key: 'createdAt', label: '创建时间', minWidth: 170 },
  { key: 'actions', label: '操作', width: 190, fixed: 'right' },
]

const filteredTemplates = computed(() => {
  const normalizedKeyword = keyword.value.trim().toLowerCase()
  return templates.value.filter((template) => !normalizedKeyword || `${template.name} ${template.description}`.toLowerCase().includes(normalizedKeyword))
})

function templateStatusLabel(status: TemplateStatus) {
  return status === 'active' ? '已启用' : status === 'inactive' ? '待启用' : '待完成配置'
}

function templateRowKey(template: PerformanceTemplate) {
  return template.templateId || template.name
}

function openCreatePage() {
  void router.push({ name: 'PerformanceTemplateCreate' })
}

function openEditPage(template: PerformanceTemplate) {
  if (!template.templateId) {
    notice.value = '该行是接口不可用时的参考数据，无法编辑。'
    return
  }
  void router.push({
    name: 'PerformanceTemplateCreate',
    query: { template_id: String(template.templateId) },
  })
}

async function handleTemplateAction(action: string, template: PerformanceTemplate) {
  if (action === '启用' || action === '停用') {
    if (template.status === 'DRAFT') return
    if (!template.templateId) { notice.value = '该模板缺少真实 ID，无法更新状态。'; return }
    try {
      const updated = await performanceTemplateApi.updateStatus(template.templateId, action === '启用' ? 'active' : 'inactive')
      template.status = updated.status
      notice.value = action === '启用' ? '模板已启用' : '模板已停用'
    } catch (error: any) {
      notice.value = error?.response?.data?.detail || '模板状态更新失败，请稍后重试'
    }
    return
  }
  if (action === '复制') {
    if (!template.templateId || copyingTemplateId.value !== null) return
    copyingTemplateId.value = template.templateId
    try {
      const copied = await performanceTemplateApi.copy(template.templateId)
      await router.push({ name: 'PerformanceTemplateCreate', query: { template_id: String(copied.template_id) } })
    } catch (error: any) {
      const detail = error?.response?.data?.detail
      notice.value = (typeof detail === 'string' ? detail : detail?.message) || '模板复制失败，请稍后重试'
    } finally {
      copyingTemplateId.value = null
    }
    return
  }
  if (action !== '删除' || !template.deletable) return
  if (!template.templateId) { notice.value = '该行是接口不可用时的参考数据，无法删除。'; return }
  pendingDeleteTemplate.value = template
  deleteDialogVisible.value = true
}

async function confirmDelete() {
  const template = pendingDeleteTemplate.value
  if (!template?.templateId || !template.deletable || deleting.value) return
  deleting.value = true
  try {
    await performanceTemplateApi.remove(template.templateId)
    templates.value = templates.value.filter(item => item.templateId !== template.templateId)
    deleteDialogVisible.value = false
    pendingDeleteTemplate.value = null
    await loadTemplates()
    notice.value = '模板已删除'
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    notice.value = (typeof detail === 'string' ? detail : detail?.message) || '模板删除失败，请稍后重试'
    if (detail?.code === 'PERFORMANCE_TEMPLATE_USED') {
      template.deletable = false
      template.deleteReason = notice.value
      deleteDialogVisible.value = false
      pendingDeleteTemplate.value = null
    }
  } finally {
    deleting.value = false
  }
}

function showComingSoon(action: string) {
  notice.value = `${action}功能将在后续模板配置阶段开放，当前仅展示列表原型。`
}

async function loadTemplates() {
  loading.value = true
  loadError.value = ''
  try {
    const persisted = await performanceTemplateApi.list()
    const persistedRows = persisted.map((template) => ({
      templateId: template.template_id,
      name: template.name,
      description: template.description || '--',
      status: template.status as TemplateStatus,
      createdAt: formatDisplayDateTime(template.created_at, '--'),
      deletable: template.deletable !== false && !template.is_used,
      deleteReason: template.delete_reason || '此模板已被使用，不允许删除',
    }))
    templates.value = persistedRows
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    loadError.value = (typeof detail === 'string' ? detail : detail?.message) || '绩效模板加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

onMounted(loadTemplates)
</script>

<style scoped>
.row-actions { display: flex; align-items: center; }
.create-button { min-width: var(--performance-button-min-width); height: var(--performance-button-height); padding: var(--spacing-1) var(--performance-button-padding-x); border-radius: var(--performance-button-radius); }
.status-badge { display: inline-flex; align-items: center; gap: var(--performance-project-status-dot-size); color: var(--color-text-tertiary); white-space: nowrap; }
.status-badge i { width: var(--performance-project-status-dot-size); height: var(--performance-project-status-dot-size); border-radius: 50%; background: var(--color-warning); }
.status-inactive i { background: var(--performance-line-tabs-ink); }
.status-active { color: var(--color-text-primary); }.status-active i { background: var(--color-success); }
.row-actions { gap: var(--performance-button-gap); white-space: nowrap; }.more-button { width: var(--performance-button-height-small); }
:global(.template-action-menu) { min-width: 67px; margin: 0; padding: 2px 0; border: var(--performance-popover-border-width) solid var(--performance-popover-border); border-radius: var(--performance-menu-radius); box-shadow: var(--performance-popover-shadow); }
:global(.template-action-menu .el-dropdown-menu__item) { min-width: 60px; height: 37px; margin: 1px 3px; padding: 7px var(--spacing-4); border-radius: var(--performance-menu-item-radius); color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-menu-item-line-height); }
:global(.template-action-menu .el-dropdown-menu__item:not(.is-disabled):hover) { background: var(--performance-menu-item-hover-background); color: var(--color-text-primary); }
:global(.template-action-menu .template-delete-item) { padding: 0; }
.template-delete-disabled { color: var(--performance-button-link-disabled-color); }
.template-delete-reason { display: inline-flex; width: 100%; }
.template-delete-reason :deep(.performance-info-popover__anchor), .template-delete-reason.is-enabled { width: 100%; padding: 7px var(--spacing-4); box-sizing: border-box; }
:global(.template-action-menu .el-dropdown-menu__item.is-disabled) { color: var(--performance-button-link-disabled-color); cursor: not-allowed; }
:global(.template-action-menu .el-dropdown-menu__item.is-disabled:hover) { background: transparent; }
.template-loading, .template-empty { min-height: var(--performance-template-list-state-height); display: grid; place-items: center; color: var(--color-text-tertiary); }
.template-pagination { display: flex; align-items: center; justify-content: flex-end; gap: var(--spacing-2); min-height: var(--performance-template-list-pagination-height); margin-top: var(--spacing-4); color: var(--color-text-tertiary); font-size: var(--font-size-md); }
.template-pagination :deep(.el-button) { width: var(--ui-pagination-item-size); height: var(--ui-pagination-height); padding: 0; }.page-current { width: var(--ui-pagination-item-size); height: var(--ui-pagination-height); border: var(--ui-control-border-width) solid var(--color-primary); border-radius: var(--radius-sm); background: var(--color-bg-card); color: var(--color-primary); }.page-size { display: inline-flex; align-items: center; gap: var(--spacing-1); margin-left: var(--spacing-2); }
.template-notice { position: fixed; right: 24px; bottom: 24px; z-index: 10; width: min(440px, calc(100vw - 48px)); }
@media (max-width: 640px) { }
</style>

