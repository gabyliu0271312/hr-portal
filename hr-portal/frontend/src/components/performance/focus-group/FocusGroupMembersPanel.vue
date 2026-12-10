<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceFocusGroupApi, type PerformanceFocusGroupMember } from '@/api/performance'
import PerformanceManagementTable from '../PerformanceManagementTable.vue'
import PerformanceSearchInput from '../PerformanceSearchInput.vue'
import PerformanceListToolbar from '../PerformanceListToolbar.vue'
import PerformanceConfirmDialog from '../PerformanceConfirmDialog.vue'
import MetricTemplateEmptyIllustration from '../MetricTemplateEmptyIllustration.vue'
import UiButton from '@/components/ui/UiButton.vue'
import type { PerformanceTableColumn } from '../performanceTableColumns'
import FocusGroupMemberAddDialog from './FocusGroupMemberAddDialog.vue'

const props = defineProps<{
  cycleId: number | null
  groupId: number | null
  groupName: string
  /** 是否可手动添加成员（scope_setting_mode === 1）。 */
  maintainable?: boolean
  /** 是否可手动移除成员。周期级规则组允许移除，但不允许添加。 */
  removable?: boolean
}>()

const rows = ref<PerformanceFocusGroupMember[]>([])
const loading = ref(false)
const error = ref('')
const keyword = ref('')
const employeeNo = ref<string | null>(null)
const memberSearchKey = computed(() => `${props.cycleId}:${props.groupId}:${keyword.value.trim()}`)
let requestId = 0
const removeOpen = ref(false)
const removeTarget = ref<PerformanceFocusGroupMember | null>(null)
const removing = ref(false)
const addOpen = ref(false)

const columns = computed<PerformanceTableColumn[]>(() => [
  { key: 'display_name', label: '姓名', width: 195, fixed: 'left' },
  { key: 'direct_supervisor_name', label: '直属上级', width: 195 },
  { key: 'department', label: '一级部门', width: 240 },
  { key: 'leaf_department', label: '末级部门', width: 240 },
  { key: 'job_sequence', label: '序列', width: 240 },
  { key: 'added_by', label: '添加人', width: 195 },
  { key: 'added_at', label: '添加时间', width: 195 },
  ...(props.removable ? [{ key: 'action', label: '操作', width: 102, fixed: 'right' } as PerformanceTableColumn] : []),
])

const matchingRows = computed(() => {
  const query = keyword.value.trim()
  if (!query) return rows.value
  return rows.value.filter(person =>
    [person.display_name, person.value, person.direct_supervisor_name, person.department, person.department_2, person.leaf_department, person.job_sequence]
      .filter(Boolean)
      .some(value => String(value).includes(query)))
})
const filteredRows = computed(() => employeeNo.value ? matchingRows.value.filter(person => person.value === employeeNo.value) : matchingRows.value)

function searchMembers(query: string) {
  const needle = query.toLowerCase()
  return matchingRows.value
    .map(person => ({ ...person, employee_no: person.value, display_name: person.display_name || person.label }))
    .filter(person => person.display_name.toLowerCase().includes(needle) || person.employee_no.toLowerCase().includes(needle))
}

async function load() {
  const request = ++requestId
  error.value = ''
  if (!props.cycleId || !props.groupId) { loading.value = false; return }
  loading.value = true
  try {
    const result = await performanceFocusGroupApi.members(props.cycleId, props.groupId)
    if (request === requestId) rows.value = result.people
  } catch (e: any) {
    if (request !== requestId) return
    rows.value = []
    error.value = e?.response?.data?.detail || '成员加载失败，请稍后重试'
  } finally {
    if (request === requestId) loading.value = false
  }
}

function search() { /* 本地过滤已实时生效，搜索按钮仅触发一次（对齐工具栏语义） */ }

function clearSearch() {
  keyword.value = ''
}

function openRemove(person: PerformanceFocusGroupMember) {
  removeTarget.value = person
  removeOpen.value = true
}

async function confirmRemove() {
  const target = removeTarget.value
  if (!props.cycleId || !props.groupId || !target || removing.value) return
  removing.value = true
  try {
    await performanceFocusGroupApi.removeMember(props.cycleId, props.groupId, target.value)
    removeOpen.value = false
    removeTarget.value = null
    await load()
    ElMessage.success('移除成功')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '移除失败，请稍后重试')
  } finally {
    removing.value = false
  }
}

function formatDateTime(value: string | null | undefined) {
  if (!value) return '--'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '--'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function refreshAfterAdd() {
  keyword.value = ''
  employeeNo.value = null
  void load()
}

watch(() => [props.cycleId, props.groupId], () => {
  keyword.value = ''
  employeeNo.value = null
  addOpen.value = false
  removeOpen.value = false
  removeTarget.value = null
  rows.value = []
  void load()
}, { immediate: true })
</script>

<template>
  <div class="focus-group-members-panel">
    <PerformanceListToolbar class="focus-group-members-toolbar" keyword="" :employee-no="employeeNo" :member-search="searchMembers" :member-search-key="memberSearchKey" :member-search-disabled="loading || Boolean(error)" search-placeholder="搜索成员" search-aria-label="搜索成员" search-width="var(--search-input-width-wide)" @update:employee-no="employeeNo = $event">
      <template v-if="maintainable" #left>
        <UiButton variant="outline-primary" :disabled="!cycleId || !groupId" @click="addOpen = true">添加</UiButton>
      </template>
      <template #filters><UiButton variant="secondary" class="focus-group-members-filter" @click="search">筛选</UiButton></template>
      <template #actions><PerformanceSearchInput v-model="keyword" placeholder="按部门、上级等搜索" aria-label="按部门、上级等搜索" @clear="clearSearch" /></template>
    </PerformanceListToolbar>
    <PerformanceManagementTable
      :rows="filteredRows"
      :columns="columns"
      :loading="loading"
      loading-text="正在加载成员…"
      :empty-text="error || '暂无人员'"
      table-aria-label="人员组成员表格"
      pagination-aria-label="人员组成员分页"
      scroll-mode="page"
      row-key="value"
      :show-pagination="false"
      selectable
      selection-key="value"
      class="focus-group-members-table"
    >
      <template #cell="{ row, column }">
        <template v-if="column.key === 'action'">
          <button class="focus-group-members-row-action" type="button" :disabled="loading" @click="openRemove(row as PerformanceFocusGroupMember)">移除</button>
        </template>
        <span v-else-if="column.key === 'added_at'">{{ formatDateTime((row as PerformanceFocusGroupMember).added_at) }}</span>
        <span v-else-if="column.key === 'added_by'">{{ (row as PerformanceFocusGroupMember).added_by || '--' }}</span>
        <span v-else>{{ (row as any)[column.key] || '--' }}</span>
      </template>
      <template #empty="{ loading: isLoading, text }">
        <div v-if="!isLoading" class="focus-group-empty">
          <MetricTemplateEmptyIllustration />
          <span class="focus-group-empty__text">{{ text }}</span>
        </div>
      </template>
    </PerformanceManagementTable>

    <FocusGroupMemberAddDialog
      v-if="maintainable"
      v-model="addOpen"
      :cycle-id="cycleId"
      :group-id="groupId"
      @added="refreshAfterAdd"
    />

    <PerformanceConfirmDialog
      v-model="removeOpen"
      :message="`确定要将 ${removeTarget?.display_name || ''} 从人员组移除嘛`"
      confirm-text="移除"
      cancel-text="取消"
      :loading="removing"
      confirm-variant="primary"
      @confirm="confirmRemove"
    />
  </div>
</template>

<style scoped>
.focus-group-members-panel {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  gap: var(--spacing-3);
}
.focus-group-members-toolbar {
  flex: none;
  margin-bottom: 0;
}
.focus-group-members-filter {
  min-width: var(--performance-button-min-width);
}
.focus-group-members-table {
  flex: 1 1 auto;
  min-height: 0;
  --ui-table-header-background: var(--color-bg-card);
  --ui-table-header-height: var(--performance-people-group-height);
}
.focus-group-members-table :deep(.ui-table__cell--head) {
  color: var(--ui-table-header-color);
  font-weight: var(--font-weight-medium);
}
.focus-group-members-row-action {
  padding: calc(var(--spacing-1) / 2) var(--spacing-1);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--performance-button-text-color);
  font: inherit;
  font-size: var(--font-size-md);
  line-height: var(--performance-button-line-height);
  cursor: pointer;
}
.focus-group-members-row-action:hover {
  background: var(--performance-button-text-neutral-hover-background);
}
.focus-group-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--spacing-2);
  padding: var(--spacing-5) 0;
}
.focus-group-empty__text {
  color: var(--ui-table-header-color);
  font-size: var(--font-size-md);
  line-height: var(--ui-table-line-height);
}
</style>
