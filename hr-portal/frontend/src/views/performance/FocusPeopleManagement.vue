<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { performanceFocusGroupApi, type PerformanceFocusGroup } from '@/api/performance'
import { type PerformanceTableColumn } from '@/components/performance/performanceTableColumns'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import PerformanceContentSurface from '@/components/performance/PerformanceContentSurface.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceCreateButton from '@/components/performance/PerformanceCreateButton.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'
import PerformanceSearchInput from '@/components/performance/PerformanceSearchInput.vue'
import MetricTemplateEmptyIllustration from '@/components/performance/MetricTemplateEmptyIllustration.vue'
import FocusGroupPeopleDialog from '@/components/performance/focus-group/FocusGroupPeopleDialog.vue'
import type { PerformanceFocusGroupChangePerson } from '@/api/performance'

const route = useRoute()
const router = useRouter()

function cycleId() {
  const value = Number(route.params.cycleId)
  return Number.isInteger(value) && value > 0 ? value : null
}

const activeTab = ref<'semester' | 'project'>(route.query.tab === 'project' ? 'project' : 'semester')
const tabs = [
  { key: 'semester', label: '周期级人员组' },
  { key: 'project', label: '关联评估项目的人员组' },
]
const keyword = ref('')
const rows = ref<PerformanceFocusGroup[]>([])
const loading = ref(false)
const error = ref('')
const canCreate = ref(false)
const priorityLoading = ref(true)
const deleteOpen = ref(false)
const deleteTarget = ref<PerformanceFocusGroup | null>(null)
const deleting = ref(false)
const countOpen = ref(false)
const countTitle = ref('')
const countSubtitle = ref('')
const countRows = ref<PerformanceFocusGroupChangePerson[]>([])
const countTotal = ref(0)
const countLoading = ref(false)
const countError = ref('')
const countGroup = ref<PerformanceFocusGroup | null>(null)
let countVersion = 0

async function loadCountPeople() {
  const id = cycleId()
  const group = countGroup.value
  if (!id || !group) return null
  const result = await performanceFocusGroupApi.members(id, group.id)
  return {
    total: result.people.length,
    items: result.people.map(person => ({
      employee_no: person.value,
      display_name: person.display_name || person.value,
      avatar_url: person.avatar_url,
      avatar_fallback_text: person.avatar_fallback_text,
      direct_supervisor_name: person.direct_supervisor_name,
      organization_ref: person.organization_ref,
      department: person.department,
      department_2: person.department_2,
      job_family: person.job_family,
      job_category: person.job_category,
      job_sequence: person.job_sequence,
    })),
  }
}

async function openCount(row: PerformanceFocusGroup) {
  const id = cycleId()
  if (!id) return
  const version = ++countVersion
  countGroup.value = row
  countOpen.value = true
  countTitle.value = '人员列表'
  countSubtitle.value = row.name
  countRows.value = []
  countTotal.value = 0
  countLoading.value = true
  countError.value = ''
  try {
    const result = await loadCountPeople()
    if (version !== countVersion || !result) return
    countRows.value = result.items
    countTotal.value = result.total
  } catch (e: any) {
    if (version === countVersion) countError.value = e?.response?.data?.detail || '人员加载失败，请稍后重试'
  } finally {
    if (version === countVersion) countLoading.value = false
  }
}

function updateCountOpen(value: boolean) {
  countOpen.value = value
  if (!value) countVersion += 1
}

const columns = computed<PerformanceTableColumn[]>(() => [
  { key: 'name', label: '人员组名称', width: 240, fixed: 'left' },
  ...(activeTab.value === 'semester'
    ? [{ key: 'people_count', label: '人数', width: 120 }]
    : [
        { key: 'project', label: '关联评估项目', width: 180 },
        { key: 'people_count', label: '人数', width: 120 },
      ]),
  { key: 'scope_mode', label: '人员范围设置方式', width: 240 },
  { key: 'created_by', label: '创建人', width: 200 },
  { key: 'created_at', label: '创建时间', width: 200 },
  { key: 'updated_by', label: '更新人', width: 200 },
  { key: 'updated_at', label: '更新时间', width: 200 },
  { key: 'action', label: '操作', width: 160, fixed: 'right' },
])

function formatDateTime(value: string) {
  if (!value) return '--'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '--'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const scopeModeLabels: Record<string, string> = {
  manual: '手动圈选',
  department: '按部门选择',
  rule: '按规则匹配',
}

async function load() {
  const id = cycleId()
  if (!id) { error.value = '缺少绩效周期'; return }
  loading.value = true
  error.value = ''
  try {
    const result = await performanceFocusGroupApi.list(id, {
      tab: activeTab.value,
      keyword: keyword.value.trim() || undefined,
    })
    rows.value = result.items
  } catch (e: any) {
    rows.value = []
    error.value = e?.response?.data?.detail || '人员组加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function search() {
  void load()
}

function clearSearch() {
  keyword.value = ''
  void load()
}

function openCreate() {
  const id = cycleId()
  if (!id) { ElMessage.warning('缺少绩效周期'); return }
  void router.push({ name: 'PerformanceCycleFocusPeopleCreate', params: { cycleId: id }, query: { tab: activeTab.value } })
}

function openDetail(row: PerformanceFocusGroup) {
  const id = cycleId()
  if (!id) { ElMessage.warning('缺少绩效周期'); return }
  // 飞书两层链路：列表「编辑」先进详情管理页（基本信息 + 人员列表 + 变更记录），头部「编辑」才进表单
  const name = activeTab.value === 'project' ? 'PerformanceActivityFocusPeopleDetail' : 'PerformanceCycleFocusPeopleManagementDetail'
  void router.push({ name, params: { cycleId: id, groupId: row.id }, query: { tab: activeTab.value } })
}

function openDelete(row: PerformanceFocusGroup) {
  deleteTarget.value = row
  deleteOpen.value = true
}

async function confirmDelete() {
  const id = cycleId()
  const target = deleteTarget.value
  if (!id || !target || deleting.value) return
  deleting.value = true
  try {
    await performanceFocusGroupApi.remove(id, target.id)
    deleteOpen.value = false
    deleteTarget.value = null
    await load()
    ElMessage.success('人员组已删除')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败，请稍后重试')
  } finally {
    deleting.value = false
  }
}

function goBack() {
  void router.push({ name: 'PerformanceCycles' })
}

watch(activeTab, () => {
  keyword.value = ''
  void load()
})

watch(() => route.query.tab, value => {
  if (value === 'project' || value === 'semester') activeTab.value = value
})

onMounted(async () => {
  void load()
  const id = cycleId()
  if (id) {
    try {
      canCreate.value = await performanceFocusGroupApi.priorityCheck(id)
    } catch {
      canCreate.value = false
    } finally {
      priorityLoading.value = false
    }
  } else {
    priorityLoading.value = false
  }
})
</script>

<template>
  <UiFullScreenModal title="人员组管理" :show-footer="false" @back="goBack">
    <div class="focus-people-page">
      <PerformanceContentSurface class="focus-people-surface">
        <PerformanceLineTabs v-model="activeTab" :tabs="tabs" fill>
          <div class="focus-people-toolbar">
            <PerformanceCreateButton :disabled="!canCreate" label="新建" @click="openCreate" />
            <div class="focus-people-tools">
              <PerformanceSearchInput
                v-model="keyword"
                placeholder="搜索"
                aria-label="搜索人员组"
                width="var(--search-input-width-wide)"
                @search="search"
                @clear="clearSearch"
              />
              <button class="filter-button" type="button" aria-label="筛选人员组" @click="search">筛选</button>
            </div>
          </div>
          <PerformanceManagementTable
            :rows="rows"
            :columns="columns"
            :loading="loading"
            loading-text="正在加载人员组…"
            :empty-text="error || '暂无内容'"
            table-aria-label="人员组表格"
            pagination-aria-label="人员组分页"
            scroll-mode="page"
            row-key="id"
            :show-pagination="false"
            class="focus-people-table"
          >
            <template #cell="{ row, column }">
              <template v-if="column.key === 'action'">
                <button class="row-action" type="button" :disabled="loading || !canCreate" @click="openDetail(row as PerformanceFocusGroup)">编辑</button>
                <button class="row-action" type="button" :disabled="loading || !canCreate" @click="openDelete(row as PerformanceFocusGroup)">删除</button>
              </template>
              <button
                v-else-if="column.key === 'people_count'"
                class="focus-people-count"
                type="button"
                :disabled="loading || !(row as PerformanceFocusGroup).employee_nos.length"
                @click="openCount(row as PerformanceFocusGroup)"
              >{{ (row as PerformanceFocusGroup).employee_nos.length }}</button>
              <span v-else-if="column.key === 'project'">{{ (row as PerformanceFocusGroup).activity_names?.length ? (row as PerformanceFocusGroup).activity_names.join('、') : ((row as PerformanceFocusGroup).project_ref || '--') }}</span>
              <span v-else-if="column.key === 'scope_mode'">{{ scopeModeLabels[(row as PerformanceFocusGroup).scope_mode] || (row as PerformanceFocusGroup).scope_mode || '--' }}</span>
              <span v-else-if="column.key === 'created_at' || column.key === 'updated_at'">{{ formatDateTime((row as PerformanceFocusGroup)[column.key]) }}</span>
              <span v-else>{{ (row as any)[column.key] || '--' }}</span>
            </template>
            <template #empty="{ loading: isLoading, text }">
              <div v-if="!isLoading" class="focus-people-empty">
                <MetricTemplateEmptyIllustration />
                <span class="focus-people-empty__text">{{ text }}</span>
              </div>
            </template>
          </PerformanceManagementTable>
        </PerformanceLineTabs>
      </PerformanceContentSurface>
      <FocusGroupPeopleDialog
        :model-value="countOpen"
        show-member-avatar
        :title="countTitle"
        :subtitle="countSubtitle"
        :rows="countRows"
        :total="countTotal"
        :loading="countLoading"
        :error="countError"
        @update:model-value="updateCountOpen"
      />
      <PerformanceConfirmDialog
        v-model="deleteOpen"
        message="确定删除该人员组吗？"
        :description="`删除后，人员组「${deleteTarget?.name || ''}」将不再可用，且不可恢复。`"
        confirm-text="删除"
        :loading="deleting"
        @confirm="confirmDelete"
      />
    </div>
  </UiFullScreenModal>
</template>

<style scoped>
.focus-people-count {
  padding: calc(var(--spacing-1) / 2) var(--spacing-1);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--performance-button-link-disabled-color);
  font: inherit;
  font-size: var(--font-size-md);
  line-height: var(--ui-table-line-height);
  cursor: pointer;
}
.focus-people-count:not(:disabled) {
  color: var(--color-primary-hover);
  cursor: pointer;
}
.focus-people-count:hover:not(:disabled) {
  background: var(--perf-n-200);
}
.focus-people-count:disabled {
  cursor: not-allowed;
}
.focus-people-page {
  width: 100%;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  padding: var(--spacing-4) var(--spacing-5) 0;
  box-sizing: border-box;
  overflow: auto;
  background: var(--ui-page-background);
}
.focus-people-surface {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 0 var(--spacing-5) var(--spacing-5);
  box-shadow: none;
  --performance-line-tabs-surface: var(--color-bg-card);
}
.focus-people-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--page-gap-toolbar-items);
  min-height: var(--performance-workbench-tab-height);
  margin-bottom: var(--spacing-2);
}
.focus-people-toolbar > *,
.focus-people-tools > * {
  flex-shrink: 0;
}
.focus-people-tools {
  display: flex;
  align-items: center;
  gap: var(--page-gap-toolbar-items);
}
.filter-button {
  width: var(--performance-button-min-width);
  height: var(--performance-button-height);
  border: var(--ui-control-border-width) solid var(--performance-control-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-card);
  color: var(--color-text-primary);
  font: 400 var(--font-size-md)/var(--performance-button-line-height) var(--font-sans);
  cursor: pointer;
}
.filter-button:hover {
  background: var(--ui-page-background);
}
.focus-people-table {
  --ui-table-header-background: var(--color-bg-card);
  --ui-table-header-height: var(--performance-people-group-height);
  --ui-table-empty-height: calc(100vh - var(--ui-dialog-fullscreen-header-height) - var(--spacing-4) - 2 * var(--performance-workbench-tab-height) - var(--spacing-2) - var(--ui-table-header-height));
}
.focus-people-table :deep(.ui-table__cell--head) {
  color: var(--color-text-tertiary);
  font-weight: 500;
}
.row-action {
  padding: calc(var(--spacing-1) / 2) var(--spacing-1);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-primary);
  font: inherit;
  font-size: var(--font-size-md);
  line-height: var(--ui-table-line-height);
  cursor: pointer;
}
.row-action:hover {
  background: var(--perf-n-200);
}
.focus-people-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--spacing-2);
  padding: var(--spacing-5) 0;
}
.focus-people-empty__text {
  color: var(--color-text-tertiary);
  font-size: var(--font-size-md);
  line-height: var(--ui-table-line-height);
}
</style>
