<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceAuthRuleApi, performanceUserAuthorizationApi, type PerformanceAuthRule, type PerformanceUserAuthorization } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import PerformanceAuthorizationDialog from '@/components/performance/PerformanceAuthorizationDialog.vue'
import PerformanceAuthorizationRoleLinks from '@/components/performance/PerformanceAuthorizationRoleLinks.vue'
import PerformanceAuthorizationRuleSummary from '@/components/performance/PerformanceAuthorizationRuleSummary.vue'
import PerformanceMemberIdentity from '@/components/performance/PerformanceMemberIdentity.vue'
import { usePerformanceAuthorizationRuleOptions } from '@/composables/usePerformanceAuthorizationRuleOptions'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import PerformanceContentSurface from '@/components/performance/PerformanceContentSurface.vue'
import PerformanceCreateButton from '@/components/performance/PerformanceCreateButton.vue'
import PerformanceExportButton from '@/components/performance/PerformanceExportButton.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'
import MetricTemplateEmptyIllustration from '@/components/performance/MetricTemplateEmptyIllustration.vue'
import { formatAuthorizationRuleScope } from '@/components/performance/performanceConditionFields'
import type { PerformanceTableColumn } from '@/components/performance/performanceTableColumns'

const tabs = [{ key: 'users', label: '指定用户授权' }, { key: 'rules', label: '按规则授权' }]
const activeTab = ref('users')
const keywords = ref({ users: '', rules: '' })
const keyword = computed({
  get: () => activeTab.value === 'users' ? keywords.value.users : keywords.value.rules,
  set: (value: string) => { if (activeTab.value === 'users') keywords.value.users = value; else keywords.value.rules = value },
})
const isRuleTab = computed(() => activeTab.value === 'rules')
const pageSize = ref(10)
const searchPlaceholder = computed(() => isRuleTab.value ? '通过角色名称搜索' : '通过用户、授权角色搜索')
const dialogVisible = ref(false)
const dialogMode = ref<'users' | 'rules'>('users')
const userRows = ref<PerformanceUserAuthorization[]>([])
const keyedUserRows = computed(() => userRows.value.map(row => ({ ...row, subjectKey: `${row.subject_type ?? 'PORTAL_USER'}:${row.user_id}` })))
const ruleRows = ref<PerformanceAuthRule[]>([])
const ruleOptions = usePerformanceAuthorizationRuleOptions(computed(() => isRuleTab.value && ruleRows.value.length > 0))
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const isInitialRequest = ref(true)
const loadError = ref('')
const editing = ref<PerformanceUserAuthorization | null>(null)
const editingRule = ref<PerformanceAuthRule | null>(null)
const pendingRevoke = ref<PerformanceUserAuthorization | null>(null)
const revokeVisible = ref(false)
const revoking = ref(false)
const revokeError = ref('')
const pendingDeleteRule = ref<PerformanceAuthRule | null>(null)
const deleteRuleVisible = ref(false)
const deletingRule = ref(false)
const deleteRuleError = ref('')
let sequence = 0
const columns = computed<PerformanceTableColumn[]>(() => [
  { key: 'subject', label: isRuleTab.value ? '用户范围' : '选择用户', widthToken: isRuleTab.value ? '--performance-authorization-list-rule-width' : '--performance-authorization-list-column-width' },
  { key: 'roles', label: '授权角色', widthToken: '--performance-authorization-list-column-width' },
  { key: 'updated_by', label: '更新人', widthToken: '--performance-authorization-list-column-width' },
  { key: 'updated_at', label: '最近更新时间', widthToken: '--performance-authorization-list-column-width' },
  { key: 'actions', label: '操作', widthToken: '--performance-authorization-list-actions-width', fixed: 'right' },
])

async function loadRows() {
  const current = ++sequence
  isInitialRequest.value = current === 1
  if (isRuleTab.value) ruleRows.value = []
  else userRows.value = []
  total.value = 0
  loadError.value = ''
  loading.value = true
  try {
    if (isRuleTab.value) {
      const result = await performanceAuthRuleApi.list(keyword.value, page.value, pageSize.value)
      if (current !== sequence) return
      ruleRows.value = result.items
      total.value = result.total
    } else {
      const result = await performanceUserAuthorizationApi.list(keyword.value, page.value, pageSize.value)
      if (current !== sequence) return
      userRows.value = result.items
      total.value = result.total
    }
  } catch (e: any) {
    if (current === sequence) loadError.value = e?.response?.data?.detail || e?.message || (isRuleTab.value ? '规则列表加载失败' : '授权列表加载失败')
  } finally {
    if (current === sequence) loading.value = false
  }
}

watch([activeTab, keyword], () => { page.value = 1; dialogVisible.value = false; void loadRows() }, { immediate: true })

function openCreateDialog() {
  editing.value = null; editingRule.value = null
  dialogMode.value = isRuleTab.value ? 'rules' : 'users'; dialogVisible.value = true
}
function openEditUser(row: PerformanceUserAuthorization) { editing.value = row; editingRule.value = null; dialogMode.value = 'users'; dialogVisible.value = true }
function openEditRule(row: PerformanceAuthRule) { editing.value = null; editingRule.value = row; dialogMode.value = 'rules'; dialogVisible.value = true }
function openRevoke(row: PerformanceUserAuthorization) { pendingRevoke.value = row; revokeError.value = ''; revokeVisible.value = true }
function openDeleteRule(row: PerformanceAuthRule) { pendingDeleteRule.value = row; deleteRuleError.value = ''; deleteRuleVisible.value = true }

async function revoke() {
  if (!pendingRevoke.value || revoking.value) return
  revoking.value = true
  try {
    await performanceUserAuthorizationApi.revoke(pendingRevoke.value.user_id, pendingRevoke.value.subject_type)
    revokeVisible.value = false
    if (userRows.value.length === 1 && page.value > 1) page.value -= 1
    await loadRows()
  } catch (e: any) {
    revokeError.value = e?.response?.data?.detail || e?.message || '撤销授权失败'
  } finally {
    revoking.value = false
  }
}

async function deleteRule() {
  if (!pendingDeleteRule.value || deletingRule.value) return
  deletingRule.value = true
  try {
    await performanceAuthRuleApi.remove(pendingDeleteRule.value.id)
    deleteRuleVisible.value = false
    if (ruleRows.value.length === 1 && page.value > 1) page.value -= 1
    await loadRows()
  } catch (e: any) {
    deleteRuleError.value = e?.response?.data?.detail || e?.message || '删除规则失败'
  } finally {
    deletingRule.value = false
  }
}

async function exportRows() {
  if (isRuleTab.value) {
    const result = await performanceAuthRuleApi.exportAll(keyword.value)
    return [
      ['用户范围', '授权角色', '更新人', '最近更新时间'],
      ...result.items.map(item => [formatAuthorizationRuleScope(item.or_scope), item.role_name, item.updated_by || '--', formatDisplayDateTime(item.updated_at)]),
    ]
  }
  const result = await performanceUserAuthorizationApi.exportAll(keyword.value)
  return [
    ['选择用户', '授权角色', '更新人', '最近更新时间'],
    ...result.items.map(item => [`${item.display_name}（${item.employee_no}）${item.subject_type === 'PORTAL_USER' ? '（旧 Portal 授权）' : ''}`, item.roles.map(role => role.name).join('、'), item.updated_by || '--', formatDisplayDateTime(item.updated_at)]),
  ]
}

</script>
<template>
  <section class="authorization-configuration" tabindex="-1">
    <h1 class="authorization-title">授权配置</h1>
    <PerformanceLineTabs v-model="activeTab" :tabs="tabs" class="authorization-tabs" flush>
      <PerformanceContentSurface class="authorization-surface">
        <PerformanceListToolbar v-model:keyword="keyword" :search-placeholder="searchPlaceholder" :search-aria-label="searchPlaceholder" :show-filter="false">
          <template #left><PerformanceCreateButton :label="isRuleTab ? '添加规则' : '添加授权'" @click="openCreateDialog" /></template>
          <template #actions>
            <PerformanceExportButton :load-rows="exportRows" :filename="isRuleTab ? '绩效规则授权' : '绩效用户授权'" :disabled="loading || !total" @success="ElMessage.success('导出成功')" @error="ElMessage.error('导出失败，请稍后重试')" />
          </template>
        </PerformanceListToolbar>
        <p v-if="loadError" role="alert">{{ loadError }} <UiButton variant="text" @click="loadRows">重试</UiButton></p>
        <PerformanceManagementTable
          :key="activeTab" :rows="isRuleTab ? ruleRows : keyedUserRows" :columns="columns" :row-key="isRuleTab ? 'id' : 'subjectKey'" :loading="loading" loading-text="正在加载授权配置"
          :empty-text="keyword.trim() ? '暂无匹配结果' : isRuleTab ? '暂无授权规则' : '暂无用户授权'"
          :table-aria-label="`${isRuleTab ? '按规则授权' : '指定用户授权'}列表`" pagination-aria-label="授权配置分页"
          :page="page" :page-size="pageSize" :total="total"
          @page-change="page = $event; void loadRows()" @page-size-change="pageSize = $event; page = 1; void loadRows()"
        >
          <template #empty="{ loading: isLoading, text }">
            <div class="authorization-empty" :class="{ 'authorization-empty--initial-loading': isLoading && isInitialRequest }">
              <MetricTemplateEmptyIllustration v-if="!isLoading || isInitialRequest" />
              <span>{{ text }}</span>
            </div>
          </template>
          <template #cell="{ row, column }">
            <template v-if="column.key === 'subject'">
              <PerformanceAuthorizationRuleSummary v-if="isRuleTab" :scope="row.or_scope" :options="ruleOptions" />
              <PerformanceMemberIdentity v-else size="sm" record tag v-bind="personAvatarProps(row)" :display-name="row.subject_type === 'PORTAL_USER' ? `${row.display_name}（旧 Portal 授权）` : row.display_name" />
            </template>
            <PerformanceAuthorizationRoleLinks v-else-if="column.key === 'roles'" :roles="isRuleTab ? [{ id: row.role_id, name: row.role_name }] : row.roles" />
            <template v-else-if="column.key === 'updated_by'">
              <PerformanceMemberIdentity v-if="row.updated_by" size="sm" record tag :display-name="row.updated_by" />
              <template v-else>--</template>
            </template>
            <template v-else-if="column.key === 'updated_at'">{{ formatDisplayDateTime(row.updated_at) }}</template>
            <div v-else-if="column.key === 'actions'" class="authorization-actions">
              <PerformancePermissionButton allowed op="U" :aria-label="isRuleTab ? '编辑规则' : '编辑授权'" @click="isRuleTab ? openEditRule(row) : openEditUser(row)">编辑</PerformancePermissionButton>
              <PerformancePermissionButton allowed op="D" :aria-label="isRuleTab ? '删除规则' : '撤销授权'" @click="isRuleTab ? openDeleteRule(row) : openRevoke(row)">{{ isRuleTab ? '删除' : '撤销' }}</PerformancePermissionButton>
            </div>
          </template>
        </PerformanceManagementTable>
      </PerformanceContentSurface>
    </PerformanceLineTabs>
    <PerformanceAuthorizationDialog v-model="dialogVisible" :mode="dialogMode" :authorization="editing" :rule="editingRule" @saved="loadRows" />
    <PerformanceConfirmDialog v-model="revokeVisible" message="确定撤销授权吗？" :description="`撤销${pendingRevoke?.display_name || ''}在「指定用户授权」中获得的角色，不影响独立管理员账号、其他来源或范围的授权及历史任务。`" cancel-text="取消" confirm-text="撤销" :loading="revoking" :error-message="revokeError" @confirm="revoke" />
    <PerformanceConfirmDialog v-model="deleteRuleVisible" message="确定删除此授权规则吗？" :description="`删除后，满足该规则范围的用户将不再获得「${pendingDeleteRule?.role_name || ''}」角色的授权。`" cancel-text="保留" confirm-text="确定" :loading="deletingRule" :error-message="deleteRuleError" @confirm="deleteRule" />
  </section>
</template>
<style scoped>
.authorization-configuration { min-width: 0; color: var(--color-text-primary); font-family: var(--font-sans); }
.authorization-title { margin: 0 0 var(--spacing-4); font-size: var(--font-size-xl); font-weight: var(--performance-page-title-weight); line-height: var(--performance-page-title-line-height); }
.authorization-tabs { --performance-line-tabs-surface: transparent; }
.authorization-surface { margin-top: var(--spacing-4); padding: var(--spacing-25); }
.authorization-surface :deep(.list-toolbar) { margin-bottom: var(--spacing-2); }
.authorization-actions { display: inline-flex; align-items: center; gap: var(--spacing-4); white-space: nowrap; }
.authorization-actions :deep(.performance-button--text) { height: var(--performance-button-line-height); padding: 0; border: 0; }
.authorization-empty { display: flex; flex-direction: column; align-items: center; gap: var(--spacing-3); padding: var(--spacing-8) 0; color: var(--color-text-secondary); }
.authorization-empty--initial-loading { display: grid; place-items: center; }
.authorization-empty--initial-loading::after { content: '\00a0'; grid-area: 2 / 1; }
.authorization-empty--initial-loading > svg { grid-area: 1 / 1; visibility: hidden; }
.authorization-empty--initial-loading > span { grid-area: 1 / 1 / span 2; }
@media (max-width: 45rem) { .authorization-surface :deep(.list-toolbar) { flex-wrap: wrap; } }
</style>
