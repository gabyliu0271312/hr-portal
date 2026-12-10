<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceFocusGroupApi, type PerformanceFocusGroupMember, type PerformanceFocusGroupMemberFilters, type PerformanceFocusGroupOptions } from '@/api/performance'
import type { PerformanceFocusGroupOverviewItem, PerformanceManagementScope } from '@/api/performance'
import PerformanceFilterDrawer, { type PerformanceFilterDrawerField, type PerformanceFilterDrawerValues } from '@/components/performance/PerformanceFilterDrawer.vue'
import type { PerformanceSearchSelectOption } from '@/components/performance/PerformanceSearchSelect.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import PerformancePromptNotice from '@/components/performance/PerformancePromptNotice.vue'
import PerformanceLineTabs, { type PerformanceLineTab } from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import type { PerformanceTableColumn } from '@/components/performance/performanceTableColumns'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformanceSearchInput from '@/components/performance/PerformanceSearchInput.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import MetricTemplateEmptyIllustration from '@/components/performance/MetricTemplateEmptyIllustration.vue'
import FocusGroupFrontMemberAddDialog from './FocusGroupFrontMemberAddDialog.vue'

const props = defineProps<{
  modelValue: boolean
  cycleId: number | null
  scope: PerformanceManagementScope
  initialGroups?: PerformanceFocusGroupOverviewItem[]
  /** 测试可关闭 Teleport（内容原地渲染便于查询）；生产默认 teleport 到 body */
  teleport?: boolean
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  unavailable: []
}>()

/* ---- 人员组 Tab（overview 一次全量，切换不发组列表请求） ---- */
const groups = ref<PerformanceFocusGroupOverviewItem[]>([])
const overviewError = ref('')
const activeGroupId = ref<number | null>(null)
const loaded = ref(false)
let disposed = false
let memberRequest = 0
let overviewRequest = 0
onBeforeUnmount(() => { disposed = true })

const activeGroup = computed(() => groups.value.find(group => group.id === activeGroupId.value) || null)
const isProject = computed(() => activeGroup.value?.tab === 'project')
const tabs = computed<PerformanceLineTab[]>(() => groups.value.map(group => ({ key: String(group.id), label: group.name })))

function receiveGroups(items: PerformanceFocusGroupOverviewItem[]) {
  groups.value = items
  activeGroupId.value = items[0].id
  loaded.value = true
  void loadMembers()
}

async function loadOverview() {
  const { cycleId, scope } = props
  if (!cycleId || loaded.value) return
  const request = ++overviewRequest
  const current = () => !disposed && props.modelValue && cycleId === props.cycleId && scope === props.scope && request === overviewRequest
  overviewError.value = ''
  try {
    const overview = await performanceFocusGroupApi.overview(cycleId, scope)
    if (!current()) return
    if (!overview.can_show || !overview.groups.length) {
      emit('update:modelValue', false)
      emit('unavailable')
      return
    }
    receiveGroups(overview.groups)
  } catch (e: any) {
    if (!current()) return
    if ([403, 404].includes(e?.response?.status)) {
      emit('update:modelValue', false)
      emit('unavailable')
    } else {
      overviewError.value = e?.response?.data?.detail || '人员组加载失败，请稍后重试'
    }
  }
}

/* ---- 成员表格（分页 + 搜索，切换 tab 重置 total） ---- */
const rows = ref<PerformanceFocusGroupMember[]>([])
const total = ref(0)
const loading = ref(false)
const memberError = ref('')
const page = ref(1)
const pageSize = ref(10)
const keyword = ref('')
const appliedKeyword = ref('')
const employeeNo = ref<string | null>(null)
const contextKey = computed(() => JSON.stringify([props.cycleId, props.scope, activeGroupId.value]))
const memberSearchKey = computed(() => JSON.stringify([contextKey.value, appliedKeyword.value, appliedFilters.value]))

/* ---- 成员筛选抽屉（REA 对齐飞书：直属上级/部门/序列/添加人/操作时间） ---- */
const filterOpen = ref(false)
const filterValues = ref<PerformanceFilterDrawerValues>({})
const appliedFilters = ref<PerformanceFocusGroupMemberFilters>({})
const filterOptions = ref<PerformanceFocusGroupOptions | null>(null)
const filterOptionsLoading = ref(false)
const filterOptionsError = ref<string | null>(null)

const filterFields = computed<PerformanceFilterDrawerField[]>(() => [
  { key: 'leaderIds', label: '直属上级', type: 'person', multiple: true, loadOptions: searchPeopleOptions },
  { key: 'departmentIds', label: '部门', type: 'tree', nodes: filterOptions.value?.organization_tree || [], placeholder: '请选择' },
  { key: 'categoryIds', label: '序列（筛选结果含子序列）', type: 'tree', nodes: filterOptions.value?.job_sequence_tree || [], placeholder: '请选择', selectedSurface: 'plain' },
  { key: 'operator_ids', label: '添加人', type: 'person', multiple: true, loadOptions: searchPeopleOptions },
  { key: 'operationTime', label: '操作时间', type: 'dateRange' },
])

async function searchPeopleOptions(keywordText: string): Promise<PerformanceSearchSelectOption[]> {
  const text = keywordText.trim()
  if (!props.cycleId || !text) return []
  const people = await performanceFocusGroupApi.searchPeople(props.cycleId, text)
  return people.map(person => {
    const department = (person.department || '').split('/').filter(Boolean).pop()
    return {
      value: person.value,
      label: person.label,
      ...(department ? { subLabel: department } : {}),
      searchText: [person.label, person.value, department].filter(Boolean).join(' '),
      showAvatar: true, avatar_url: person.avatar_url, avatar_fallback_text: person.avatar_fallback_text,
    }
  })
}

async function openFilter() {
  filterOpen.value = true
  if (!props.cycleId || filterOptions.value || filterOptionsLoading.value) return
  filterOptionsLoading.value = true
  filterOptionsError.value = null
  try {
    filterOptions.value = await performanceFocusGroupApi.options(props.cycleId)
  } catch {
    filterOptionsError.value = '筛选选项加载失败，请重试'
  } finally {
    filterOptionsLoading.value = false
  }
}

function retryFilterOptions() {
  filterOptions.value = null
  void openFilter()
}

function applyFilter(values: PerformanceFilterDrawerValues) {
  const filters: PerformanceFocusGroupMemberFilters = {}
  if (values.leaderIds?.length) filters.leaderIds = [...values.leaderIds]
  if (values.departmentIds?.length) filters.departmentIds = [...values.departmentIds]
  if (values.categoryIds?.length) filters.categoryIds = [...values.categoryIds]
  if (values.operator_ids?.length) filters.operator_ids = [...values.operator_ids]
  const range = values.operationTime || []
  if (range.length === 2 && range[0] && range[1]) {
    filters.start_time = new Date(`${range[0]}T00:00:00`).getTime()
    filters.end_time = new Date(`${range[1]}T23:59:59.999`).getTime()
  }
  appliedFilters.value = filters
  filterValues.value = Object.fromEntries(Object.entries(values).map(([key, value]) => [key, [...value]]))
  page.value = 1
  void loadMembers()
}

function resetFilters() {
  filterOpen.value = false
  filterValues.value = {}
  appliedFilters.value = {}
}

const columns = computed<PerformanceTableColumn[]>(() => [
  { key: 'display_name', label: '姓名', width: 195, fixed: 'left' },
  { key: 'direct_supervisor_name', label: '直属上级', width: 195 },
  { key: 'department', label: '一级部门', width: 240 },
  { key: 'department_5', label: '末级部门', width: 240 },
  { key: 'job_sequence', label: '序列', width: 240 },
  { key: 'added_by', label: '添加人', width: 195 },
  { key: 'added_at', label: '添加时间', width: 195 },
  { key: 'action', label: '操作', width: 102, fixed: 'right' },
])

const maintainable = computed(() => activeGroup.value?.scope_setting_mode === 1)
const searchParams = computed(() => ({
  keyword: appliedKeyword.value || undefined,
  ...(Object.keys(appliedFilters.value).length ? { filters: appliedFilters.value } : {}),
}))

async function searchMembers(query: string) {
  if (!props.cycleId || activeGroupId.value == null) return []
  const result = await performanceFocusGroupApi.members(props.cycleId, activeGroupId.value, {
    ...searchParams.value, current: 1, size: 50, person_keyword: query,
  }, props.scope)
  return result.people.map(person => ({ ...person, employee_no: person.value, display_name: person.display_name || person.label }))
}

async function loadMembers() {
  if (!props.cycleId || activeGroupId.value == null) return
  const request = ++memberRequest
  const current = () => !disposed && request === memberRequest
  loading.value = true
  memberError.value = ''
  try {
    const result = await performanceFocusGroupApi.members(props.cycleId, activeGroupId.value, {
      current: page.value,
      size: pageSize.value,
      ...searchParams.value,
      ...(employeeNo.value ? { employee_no: employeeNo.value } : {}),
    }, props.scope)
    if (!current()) return
    rows.value = result.people
    total.value = result.total ?? result.people.length
  } catch (e: any) {
    if (!current()) return
    if (props.initialGroups?.length && [403, 404].includes(e?.response?.status)) {
      emit('update:modelValue', false)
      emit('unavailable')
      return
    }
    rows.value = []
    total.value = 0
    memberError.value = e?.response?.data?.detail || '成员加载失败，请稍后重试'
  } finally {
    if (current()) loading.value = false
  }
}

function selectGroup(groupId: string) {
  if (Number(groupId) === activeGroupId.value) return
  activeGroupId.value = Number(groupId)
  page.value = 1
  keyword.value = ''
  appliedKeyword.value = ''
  employeeNo.value = null
  resetFilters()
  rows.value = []
  total.value = 0
  void loadMembers()
}

watch(() => props.modelValue, visible => {
  if (!visible) { overviewRequest++; employeeNo.value = null; page.value = 1; return }
  if (loaded.value) void loadMembers()
  else if (props.initialGroups?.length) receiveGroups(props.initialGroups)
  else void loadOverview()
}, { immediate: true })

watch(() => JSON.stringify([props.cycleId, props.scope]), () => {
  memberRequest++
  overviewRequest++
  loading.value = false
  loaded.value = false
  groups.value = []
  activeGroupId.value = null
  filterOptions.value = null
  filterOptionsError.value = null
  resetFilters()
  page.value = 1
  keyword.value = ''
  appliedKeyword.value = ''
  employeeNo.value = null
  rows.value = []
  total.value = 0
  if (props.modelValue) void loadOverview()
})

function search() {
  appliedKeyword.value = keyword.value.trim()
  page.value = 1
  void loadMembers()
}
function clearSearch() { keyword.value = ''; search() }
function selectMember(value: string | null) {
  employeeNo.value = value
  page.value = 1
  void loadMembers()
}
function changePage(next: number) {
  page.value = next
  void loadMembers()
}
function changePageSize(next: number) {
  pageSize.value = next
  page.value = 1
  void loadMembers()
}

/* ---- 添加 / 移除 ---- */
const addOpen = ref(false)
const removeOpen = ref(false)
const removeTarget = ref<PerformanceFocusGroupMember | null>(null)
const removing = ref(false)

watch([() => props.cycleId, activeGroupId], () => {
  addOpen.value = false
  removeOpen.value = false
  removeTarget.value = null
})

async function confirmRemove() {
  const target = removeTarget.value
  const cycleId = props.cycleId
  const groupId = activeGroupId.value
  if (!cycleId || groupId == null || !target || removing.value || !maintainable.value) return
  const current = () => !disposed && props.modelValue && cycleId === props.cycleId && groupId === activeGroupId.value
  removing.value = true
  try {
    await performanceFocusGroupApi.removeMember(cycleId, groupId, target.value, props.scope)
    if (!current()) return
    removeOpen.value = false
    removeTarget.value = null
    await loadMembers()
    if (current()) ElMessage.success('移除成功')
  } catch (e: any) {
    if (current()) ElMessage.error(e?.response?.data?.detail || '移除失败，请稍后重试')
  } finally {
    removing.value = false
  }
}

function onAdded() {
  void loadMembers()
}

function formatDateTime(value: string | null | undefined) {
  if (!value) return '--'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '--'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
</script>

<template>
  <Teleport to="body" :disabled="!teleport">
    <div v-if="modelValue" class="front-fg-dialog-overlay" @mousedown.self="emit('update:modelValue', false)">
      <UiFullScreenModal :title="'人员组管理'" :show-footer="false" content-scroll="inner" class="front-fg-dialog" @back="emit('update:modelValue', false)">
        <div class="front-fg-dialog__body">
          <p v-if="overviewError" class="front-fg-dialog__error" role="alert">{{ overviewError }}</p>
          <PerformanceLoadingIndicator v-else-if="!loaded" class="front-fg-dialog__loading" label="正在加载人员组" />
          <template v-else-if="groups.length">
            <PerformanceLineTabs :model-value="String(activeGroupId ?? '')" :tabs="tabs" fill flush class="front-fg-dialog__tabs" @update:model-value="selectGroup">
              <UiSurface class="front-fg-dialog__surface" radius="all" min-width="0" padding="var(--ui-surface-padding-spacious)">
              <PerformancePromptNotice type="info" multiline class="front-fg-dialog__hint" :class="{ 'front-fg-dialog__hint--project': isProject }">
                <template v-if="isProject">
                  <p class="front-fg-dialog__hint-title">关联评估项目：{{ activeGroup?.activity_names?.join('、') || '--' }}</p>
                  <p class="front-fg-dialog__hint-desc">人员组仅可圈入关联评估项目的被评估人，你可对权限范围内的人员进行添加和移除。</p>
                </template>
                <p v-else>仅可查看你有权限的人员组成员。你可将权限范围内的人员添加/移出人员组。</p>
              </PerformancePromptNotice>

              <div class="front-fg-dialog__table-wrap">
                <PerformanceManagementTable
                  :rows="rows"
                  :columns="columns"
                  :loading="loading"
                  loading-text="正在加载成员…"
                  :empty-text="memberError || '暂无人员'"
                  table-aria-label="人员组成员表格"
                  pagination-aria-label="人员组成员分页"
                  scroll-mode="inner"
                  fit-available-height
                  row-key="value"
                  :page="page"
                  :page-size="pageSize"
                  :total="total"
                  :show-pagination="!loading && !memberError"
                  class="front-fg-dialog__table"
                  @page-change="changePage"
                  @page-size-change="changePageSize"
                >
                  <template #toolbar>
                    <PerformanceListToolbar keyword="" :employee-no="employeeNo" :member-search="searchMembers" :member-search-key="memberSearchKey" search-placeholder="搜索成员" search-aria-label="搜索成员" search-width="var(--search-input-width-wide)" @update:employee-no="selectMember" @filter="openFilter">
                      <template v-if="maintainable" #left>
                        <UiButton variant="primary" :disabled="!cycleId" @click="addOpen = true">添加</UiButton>
                      </template>
                      <template #actions><PerformanceSearchInput v-model="keyword" placeholder="按部门、上级等搜索" aria-label="按部门、上级等搜索" @search="search" @clear="clearSearch" /></template>
                    </PerformanceListToolbar>
                  </template>
                  <template #pagination-prefix><span class="front-fg-dialog__total">共 {{ total }} 条</span></template>
                  <template #cell="{ row, column }">
                    <template v-if="column.key === 'action'">
                      <UiButton v-if="maintainable" variant="link" :disabled="loading" @click="removeOpen = true; removeTarget = row as PerformanceFocusGroupMember">移除</UiButton>
                    </template>
                    <span v-else-if="column.key === 'added_at'">{{ formatDateTime((row as PerformanceFocusGroupMember).added_at) }}</span>
                    <span v-else-if="column.key === 'added_by'">{{ (row as PerformanceFocusGroupMember).added_by || '--' }}</span>
                    <span v-else>{{ (row as any)[column.key] || '--' }}</span>
                  </template>
                  <template #empty="{ loading: isLoading, text }">
                    <PerformanceLoadingIndicator v-if="isLoading" label="正在加载成员" />
                    <div v-else class="front-fg-dialog__empty">
                      <MetricTemplateEmptyIllustration />
                      <span class="front-fg-dialog__empty-text">{{ text }}</span>
                    </div>
                  </template>
                </PerformanceManagementTable>
              </div>
              </UiSurface>
            </PerformanceLineTabs>

            <FocusGroupFrontMemberAddDialog
              v-model="addOpen"
              :cycle-id="cycleId"
              :group-id="activeGroupId"
              :scope="scope"
              @added="onAdded"
            />

            <PerformanceFilterDrawer
              v-model="filterOpen"
              :fields="filterFields"
              :initial-values="filterValues"
              :error="filterOptionsError"
              :retrying="filterOptionsLoading"
              @apply="applyFilter"
              @retry="retryFilterOptions"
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
          </template>
          <div v-else-if="!overviewError && loaded" class="front-fg-dialog__empty">
            <MetricTemplateEmptyIllustration />
            <span class="front-fg-dialog__empty-text">暂无人员组</span>
          </div>
        </div>
      </UiFullScreenModal>
    </div>
  </Teleport>
</template>

<style scoped>
.front-fg-dialog-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--performance-confirm-z-index);
  background: var(--performance-dialog-overlay);
}
.front-fg-dialog {
  --ui-fullscreen-background: var(--ui-page-background);
  --ui-header-border-bottom: var(--ui-header-divider);
}
.front-fg-dialog__body {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  padding: var(--ui-page-tabs-top-gap) var(--ui-page-content-inset) var(--ui-page-content-inset);
  overflow: hidden;
}
.front-fg-dialog__loading { flex: 1; }
.front-fg-dialog__error { margin: 0; padding: var(--spacing-4) var(--ui-page-content-inset); color: var(--performance-field-error-color); font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
/* tab：14px/500 激活（前端 v2 端覆盖 PerformanceLineTabs 16px 默认） */
.front-fg-dialog__tabs {
  flex: 1 1 auto;
  min-height: 0;
  --performance-line-tabs-surface: transparent;
  --performance-line-tabs-text: var(--color-text-primary);
  --performance-table-tabs-gap: var(--ui-page-tabs-content-gap);
  --ui-tabs-holder-padding-top: 0;
  --ui-tabs-overflow-bottom-gap: 0;
  --ui-tabs-font-size: var(--ui-tabs-compact-font-size);
  --ui-tabs-line-height: var(--ui-tabs-compact-line-height);
  --ui-tabs-tab-padding: var(--ui-tabs-compact-padding);
  --ui-tabs-active-weight: var(--ui-tabs-compact-active-weight);
  --ui-tabs-ink-top: var(--ui-tabs-compact-ink-top);
  --ui-tabs-divider-top: var(--ui-tabs-compact-divider-top);
}
.front-fg-dialog__surface {
  display: flex;
  flex: 1 1 0;
  flex-direction: column;
  min-height: 0;
}
.front-fg-dialog__hint { --ui-notice-text-bottom-gap: 0; flex-shrink: 0; margin-bottom: var(--page-gap-toolbar-table); }
.front-fg-dialog__hint p { margin: 0; }
.front-fg-dialog__hint-title { font-weight: var(--ui-tabs-compact-active-weight); }
.front-fg-dialog__hint-desc { color: var(--color-text-secondary); font-size: var(--font-size-sm); line-height: var(--performance-select-option-description-line-height); }
.front-fg-dialog__table-wrap { display: flex; flex: 1 1 0; flex-direction: column; min-width: 0; min-height: 0; }
.front-fg-dialog__table {
  flex: 1 1 0;
  min-height: 0;
}
.front-fg-dialog__total { color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
.front-fg-dialog__empty { display: flex; flex: 1; flex-direction: column; align-items: center; justify-content: center; gap: var(--spacing-2); padding: var(--spacing-5) 0; }
.front-fg-dialog__empty-text { color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--ui-table-line-height); }
</style>
