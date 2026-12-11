<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { performanceAuthRuleApi, performanceRoleAuthorizationApi, type PerformanceRoleAuthorization, type PerformanceRoleListItem } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import UiButton from '../ui/UiButton.vue'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'
import PerformanceAnchoredConfirm from './PerformanceAnchoredConfirm.vue'
import PerformanceAuthorizationDialog from './PerformanceAuthorizationDialog.vue'
import PerformanceContentSurface from './PerformanceContentSurface.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceAuthorizationRuleSummary from './PerformanceAuthorizationRuleSummary.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import { usePerformanceAuthorizationRuleOptions } from '@/composables/usePerformanceAuthorizationRuleOptions'
import type { PerformanceTableColumn } from './performanceTableColumns'

const props = defineProps<{ role: PerformanceRoleListItem; allowRules: boolean }>()
const columns: PerformanceTableColumn[] = [
  { key: 'person', label: '选择用户', widthToken: '--performance-role-authorization-person-width' },
  { key: 'scope', label: '授权范围', widthToken: '--performance-role-authorization-scope-width' },
  { key: 'updatedBy', label: '更新人', widthToken: '--performance-role-authorization-audit-width' },
  { key: 'updatedAt', label: '最近更新时间', widthToken: '--performance-role-authorization-audit-width' },
  { key: 'actions', label: '操作', widthToken: '--performance-role-authorization-actions-width', fixed: 'right' },
]
const page = ref(1)
const pageSize = ref(10)
const total = ref(0)
const records = ref<PerformanceRoleAuthorization[]>([])
const ruleOptions = usePerformanceAuthorizationRuleOptions(computed(() => records.value.some(record => record.kind === 'rule')))
const rows = computed(() => records.value.map(record => {
  const item = record.kind === 'user' ? record.authorization : record.rule
  return {
    id: record.kind === 'user' ? `user-${record.authorization.subject_type ?? 'PORTAL_USER'}-${record.authorization.user_id}` : `rule-${record.rule.id}`,
    record,
    updatedBy: item.updated_by,
    updatedAt: formatDisplayDateTime(item.updated_at),
  }
}))
const loading = ref(false)
const loadError = ref('')
const dialogOpen = ref(false)
const dialogMode = ref<'users' | 'rules'>('users')
const editing = ref<PerformanceRoleAuthorization | null>(null)
const deleting = ref<PerformanceRoleAuthorization | null>(null)
const deleteAnchor = ref<HTMLElement | null>(null)
const deletePending = ref(false)
const deleteError = ref('')
let sequence = 0

async function load() {
  const current = ++sequence
  loading.value = true
  loadError.value = ''
  try {
    const result = await performanceRoleAuthorizationApi.list(props.role.id, page.value, pageSize.value)
    if (current !== sequence) return
    const lastPage = Math.max(1, Math.ceil(result.total / pageSize.value))
    if (page.value > lastPage) { page.value = lastPage; return }
    records.value = result.items
    total.value = result.total
  } catch (error) {
    if (current !== sequence) return
    records.value = []
    total.value = 0
    loadError.value = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '授权列表加载失败'
  } finally {
    if (current === sequence) loading.value = false
  }
}
watch([page, pageSize], () => { closeDelete(); void load() }, { immediate: true })
onBeforeUnmount(() => { ++sequence })

function openForm(mode: 'users' | 'rules', record: PerformanceRoleAuthorization | null = null) {
  if (mode === 'rules' && (!props.allowRules || !props.role.is_active)) return
  if (!record && !props.role.is_active) return
  closeDelete()
  editing.value = record
  dialogMode.value = mode
  dialogOpen.value = true
}
function openDelete(record: PerformanceRoleAuthorization, event: MouseEvent) {
  if (deletePending.value || !(event.currentTarget instanceof HTMLElement)) return
  deleteError.value = ''
  deleting.value = record
  deleteAnchor.value = event.currentTarget
}
function closeDelete() {
  deleting.value = null
  deleteAnchor.value = null
  deleteError.value = ''
}
async function confirmDelete() {
  const record = deleting.value
  if (!record || deletePending.value) return
  deletePending.value = true
  try {
    if (record.kind === 'user') await performanceRoleAuthorizationApi.revokeUser(props.role.id, record.authorization.user_id, record.authorization.subject_type)
    else await performanceAuthRuleApi.remove(record.rule.id)
    closeDelete()
    await load()
  } catch (error) {
    deleteError.value = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '删除授权失败'
  } finally {
    deletePending.value = false
  }
}
</script>

<template>
  <PerformanceContentSurface variant="table" class="role-authorization-surface" aria-label="授权详情">
    <div class="role-authorization-toolbar">
      <UiButton :disabled="!role.is_active" @click="openForm('users')">指定用户授权</UiButton>
      <UiButton v-if="allowRules" :disabled="!role.is_active" @click="openForm('rules')">按规则授权</UiButton>
    </div>
    <div v-if="loadError" class="role-authorization-state" role="alert">
      {{ loadError }} <UiButton variant="link" @click="load">重试</UiButton>
    </div>
    <PerformanceManagementTable v-else :rows="rows" :columns="columns" :loading="loading" loading-text="正在加载授权" empty-text="暂无数据" table-aria-label="角色授权列表" pagination-aria-label="角色授权分页" :page="page" :page-size="pageSize" :total="total" :show-pagination="total > 0" scroll-mode="page" @page-change="page = $event" @page-size-change="pageSize = $event; page = 1">
      <template #empty="{ loading: isLoading, text }">
        <span v-if="isLoading" role="status">{{ text }}</span>
        <div v-else class="role-authorization-empty">
          <MetricTemplateEmptyIllustration />
          <span>{{ text }}</span>
        </div>
      </template>
      <template #cell="{ row, column, value }">
        <template v-if="column.key === 'person'">
          <PerformanceMemberIdentity v-if="row.record.kind === 'user'" size="sm" record tag :display-name="row.record.authorization.subject_type === 'PORTAL_USER' ? `${row.record.authorization.display_name}（旧 Portal 授权）` : row.record.authorization.display_name" v-bind="personAvatarProps(ruleOptions.people.get(row.record.authorization.employee_no))" />
          <PerformanceAuthorizationRuleSummary v-else :scope="row.record.rule.or_scope" :options="ruleOptions" />
        </template>
        <template v-else-if="column.key === 'updatedBy'">
          <PerformanceMemberIdentity v-if="row.updatedBy" size="sm" record tag :display-name="row.updatedBy" />
          <template v-else>--</template>
        </template>
        <div v-else-if="column.key === 'actions'" class="role-authorization-actions">
          <UiButton variant="link" :disabled="loading || deletePending || (row.record.kind === 'rule' && !role.is_active)" @click="openForm(row.record.kind === 'user' ? 'users' : 'rules', row.record)">编辑</UiButton>
          <UiButton variant="link" :disabled="loading || deletePending" @click="openDelete(row.record, $event)">删除</UiButton>
        </div>
        <template v-else>{{ value }}</template>
      </template>
    </PerformanceManagementTable>
    <PerformanceAuthorizationDialog v-model="dialogOpen" :mode="dialogMode" :locked-role="role" :authorization="editing?.kind === 'user' ? editing.authorization : null" :rule="editing?.kind === 'rule' ? editing.rule : null" @saved="load" />
    <PerformanceAnchoredConfirm variant="role-authorization" :anchor="deleteAnchor" title="确认删除授权吗？" :description="deleting?.kind === 'rule' ? '删除后，符合条件的用户将失去此规则授予的权限。' : '删除后，该用户将失去已有的权限。'" :pending="deletePending" :error="deleteError" @cancel="closeDelete" @confirm="confirmDelete" />
  </PerformanceContentSurface>
</template>

<style scoped>
.role-authorization-surface { --performance-table-surface-padding: var(--performance-content-surface-padding); --performance-content-surface-shadow: var(--ui-surface-shadow); --ui-table-empty-height: var(--performance-role-authorization-empty-height); }
.role-authorization-toolbar { display: flex; flex-wrap: wrap; gap: var(--spacing-2); margin-bottom: var(--spacing-4); }
.role-authorization-surface :deep(.is-overflowing-inline > .ui-table__viewport) { border-block-end: var(--ui-control-border-width) solid var(--ui-table-border-color); scrollbar-width: auto; }
.role-authorization-surface :deep(.is-overflowing-inline > .ui-table__viewport::-webkit-scrollbar) { height: var(--performance-table-scrollbar-size); }
.role-authorization-surface :deep(.is-overflowing-inline > .ui-table__viewport::-webkit-scrollbar-thumb) { border-radius: var(--radius-pill); background: transparent; }
.role-authorization-surface :deep(.is-overflowing-inline > .ui-table__viewport:is(:hover, :focus-within)::-webkit-scrollbar-thumb) { background: var(--performance-table-scrollbar-thumb); }
.role-authorization-surface :deep(.is-overflowing-inline .is-fixed-right) { box-shadow: calc(-1 * var(--ui-control-border-width)) 0 var(--spacing-1) var(--ui-table-border-color), calc(-1 * var(--ui-control-border-width)) 0 var(--color-border); }
.role-authorization-empty { display: flex; flex-direction: column; justify-content: center; align-items: center; gap: var(--spacing-4); padding-inline: var(--performance-role-authorization-empty-inset) var(--ui-table-cell-padding-inline); color: var(--performance-text-secondary); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-popover-line-height) var(--performance-ui-font-family); }
.role-authorization-empty svg { display: block; max-width: 100%; }
.role-authorization-actions { display: flex; gap: var(--spacing-2); }
.role-authorization-actions :deep(.performance-button) { color: var(--color-action-primary-hover); }
.role-authorization-actions :deep(.performance-button:disabled) { color: var(--performance-button-link-disabled-color); }
.role-authorization-state { padding: var(--spacing-4); color: var(--performance-field-error-color); }
</style>
