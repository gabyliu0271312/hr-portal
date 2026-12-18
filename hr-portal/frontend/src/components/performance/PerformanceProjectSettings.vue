<script setup lang="ts">
import { computed, ref, shallowReactive, watch } from 'vue'
import { performanceCycleApi, type PerformanceCycleProjectShell } from '@/api/performance'
import { personAvatarProps } from '@/components/ui/personAvatar'
import type { PerformanceTableColumn } from './performanceTableColumns'
import { usePerformanceFilterDraft } from '@/composables/usePerformanceFilterDraft'
import PerformancePermissionButton from './PerformancePermissionButton.vue'
import PerformanceListToolbar from './PerformanceListToolbar.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformanceProjectActions from './PerformanceProjectActions.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceFilterPopover from './PerformanceFilterPopover.vue'
import PerformanceFilterField from './PerformanceFilterField.vue'
import PerformanceFilterActions from './PerformanceFilterActions.vue'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import type { PerformanceFilterField as PerformanceFilterFieldDescriptor } from './performanceFilterTypes'
import { PERFORMANCE_PROJECT_STATUS_META, PERFORMANCE_PROJECT_STATUS_OPTIONS, ambiguousAdministratorNames, filterPerformanceProjects, performanceProjectStatusKey, unresolvedProjectAdministrators } from './performanceProjectFilter'

const props = withDefaults(defineProps<{
  projects?: PerformanceCycleProjectShell[]
  projectCount?: number
  canCreate?: boolean
  managedProjectRefs?: string[]
  cycleId?: number
}>(), {
  projects: () => [],
  projectCount: 0,
  canCreate: false,
  managedProjectRefs: () => [],
  cycleId: undefined,
})

const emit = defineEmits<{
  create: []
  edit: [project: PerformanceCycleProjectShell]
  start: [project: PerformanceCycleProjectShell]
  copy: [project: PerformanceCycleProjectShell]
  remove: [project: PerformanceCycleProjectShell]
}>()

type ProjectFilterValues = Record<string, string[]>
const filterDraft = usePerformanceFilterDraft<ProjectFilterValues>(() => ({ status: [], manager: [] }))
const { applied: appliedFilters, draft: draftFilters, activeCount: filterCount, open: openFilterDraft, confirm: confirmFilterDraft, cancel: cancelFilterDraft, clear: clearFilterDraft, reset: resetFilterDraft } = filterDraft

const keyword = ref('')
const filterOpen = ref(false)
const filterAnchor = ref<HTMLElement | null>(null)
const rows = computed(() => props.projects)
const filteredRows = computed(() => filterPerformanceProjects(rows.value, {
  keyword: keyword.value,
  statuses: appliedFilters.value.status,
  managers: appliedFilters.value.manager,
}))
const filterActive = computed(() => Boolean(keyword.value.trim()) || filterCount.value > 0)
const total = computed(() => filterActive.value ? filteredRows.value.length : (props.projectCount || filteredRows.value.length))
const columns: PerformanceTableColumn[] = [
  { key: 'name', label: '项目名称', width: 250 },
  { key: 'description', label: '描述', width: 251 },
  { key: 'administrators', label: '项目管理员', width: 120 },
  { key: 'status', label: '状态', width: 110 },
  { key: 'evaluated_count', label: '评估人数', width: 148 },
  { key: 'action', label: '操作', width: 180, fixed: 'right' },
]
const knownManagerOptions = shallowReactive(new Map<string, PerformanceSearchSelectOption>())
const filterFields = computed<PerformanceFilterFieldDescriptor[]>(() => [
  { key: 'status', label: '状态', type: 'select', multiple: true, autoHeight: true, placeholder: '请选择', options: PERFORMANCE_PROJECT_STATUS_OPTIONS },
  { key: 'manager', label: '项目管理员', type: 'person', multiple: false, placeholder: '请搜索', emptyText: '周期人员中暂无匹配人员', loadingText: '搜索中', loadOptions: loadManagerOptions, options: draftFilters.value.manager.flatMap(no => knownManagerOptions.get(no) ?? []) },
])

function canManage(project: PerformanceCycleProjectShell) {
  return props.canCreate || props.managedProjectRefs.includes(project.project_ref)
}
function projectRow(row: unknown) {
  return row as PerformanceCycleProjectShell
}
function projectStatus(project: PerformanceCycleProjectShell) {
  return PERFORMANCE_PROJECT_STATUS_META[performanceProjectStatusKey(project)]
}
async function loadManagerOptions(keyword: string): Promise<PerformanceSearchSelectOption[]> {
  const cycleId = props.cycleId
  if (!cycleId) return []
  const page = await performanceCycleApi.listPeoplePage(cycleId, { keyword, offset: 0, limit: 20 })
  if (cycleId !== props.cycleId) return []
  const seen = new Set<string>()
  const options: PerformanceSearchSelectOption[] = []
  for (const person of page.items) {
    const no = person.employee_no
    if (!no || seen.has(no)) continue
    seen.add(no)
    const name = person.display_name?.trim() || '人员信息不可用'
    options.push({
      value: no,
      label: name,
      subLabel: [no, person.department || person.organization_ref].filter(Boolean).join(' · '),
      showAvatar: true,
      avatar_url: person.avatar_url,
      avatar_fallback_text: person.avatar_fallback_text,
      searchText: `${name} ${person.employee_no} ${person.department || ''}`,
    })
  }
  const query = keyword.trim().toLowerCase()
  for (const project of props.projects) {
    for (const [index, no] of (project.administrator_employee_nos || []).entries()) {
      const name = project.administrators[index]
      if (!name || seen.has(no) || !`${name} ${no}`.toLowerCase().includes(query)) continue
      seen.add(no)
      options.push({ value: no, label: name, subLabel: no, showAvatar: true, ...project.administrator_avatars?.[no] })
    }
  }
  const ambiguous = ambiguousAdministratorNames([
    ...knownManagerOptions.values(), ...options,
    ...props.projects.flatMap(project => (project.administrator_employee_nos ?? []).map((value, i) => ({ value, label: project.administrators[i] }))),
  ])
  for (const option of options) {
    option.selectedLabel = ambiguous.has(option.label) ? `${option.label}（${option.value}）` : option.label
    knownManagerOptions.set(option.value, option)
  }
  return options
}
function toggleFilter(anchor?: HTMLElement) {
  if (filterOpen.value) { cancelFilter(); return }
  if (anchor instanceof HTMLElement) filterAnchor.value = anchor
  openFilterDraft()
  filterOpen.value = true
}
function confirmFilter() {
  confirmFilterDraft()
  filterOpen.value = false
}
function cancelFilter() {
  cancelFilterDraft()
  filterOpen.value = false
}
function clearFilter() {
  clearFilterDraft()
}
watch(() => props.cycleId, () => {
  knownManagerOptions.clear()
  resetFilterDraft()
  filterOpen.value = false
  filterAnchor.value = null
})
</script>

<template>
  <section class="project-settings" aria-labelledby="project-settings-title">
    <div class="project-heading">
      <h3 id="project-settings-title">项目设置</h3>
    </div>
    <PerformanceListToolbar class="project-tools" :keyword="keyword" search-width="var(--performance-project-search-width)" search-placeholder="通过项目名称搜索" :filter-active="filterCount > 0" :filter-count="filterCount" @update:keyword="keyword = $event" @filter="toggleFilter">
      <template #left>
        <PerformancePermissionButton op="C" :allowed="canCreate" variant="primary" class="project-create primary-button" aria-label="新建项目" @click="emit('create')">
          <span aria-hidden="true">＋</span> 新建
        </PerformancePermissionButton>
      </template>
    </PerformanceListToolbar>
    <PerformanceFilterPopover :visible="filterOpen" :anchor="filterAnchor" aria-label="项目筛选" @close="cancelFilter">
      <PerformanceFilterField v-for="field in filterFields" :key="field.key" v-model="draftFilters[field.key]" :field="field" />
      <template #footer>
        <PerformanceFilterActions @confirm="confirmFilter" @cancel="cancelFilter" @clear="clearFilter" />
      </template>
    </PerformanceFilterPopover>
    <div class="project-table-wrap">
      <PerformanceManagementTable
        :rows="filteredRows"
        :columns="columns"
        :loading="false"
        loading-text="正在加载项目..."
        empty-text="暂无项目"
        table-aria-label="项目设置表格"
        pagination-aria-label="项目分页"
        :total="total"
      >
        <template #cell="{ row, column, value }">
          <span v-if="column.key === 'description'">{{ value || '--' }}</span>
          <div v-else-if="column.key === 'administrators'" class="project-administrators-cell">
            <div v-if="projectRow(row).administrator_employee_nos?.length || unresolvedProjectAdministrators(projectRow(row)).length" class="project-administrators">
              <PerformanceMemberIdentity v-for="(no, index) in projectRow(row).administrator_employee_nos" :key="no" v-bind="personAvatarProps(projectRow(row).administrator_avatars?.[no])" :display-name="projectRow(row).administrators[index] || '人员信息不可用'" :title="no" size="sm" tag />
              <span v-for="(name, index) in unresolvedProjectAdministrators(projectRow(row))" :key="`legacy-${index}`">{{ name }}（待确认，未授权）</span>
            </div>
            <span v-else>--</span>
          </div>
          <span v-else-if="column.key === 'status'" class="project-status" :style="{ '--project-status-color': projectStatus(projectRow(row)).color }"><i />{{ projectStatus(projectRow(row)).label }}</span>
          <PerformanceProjectActions
            v-else-if="column.key === 'action'"
            :can-manage="canManage(projectRow(row))"
            :can-copy="canCreate"
            :started="projectRow(row).status === 'STARTED'"
            :project-name="projectRow(row).name"
            :status="projectRow(row).status"
            :configuration-completed="Boolean(projectRow(row).configuration_completed)"
            :start-blocked-reason="projectRow(row).start_blocked_reason || ''"
            @edit="emit('edit', projectRow(row))"
            @start="emit('start', projectRow(row))"
            @copy="emit('copy', projectRow(row))"
            @remove="emit('remove', projectRow(row))"
          />
          <span v-else>{{ value }}</span>
        </template>
      </PerformanceManagementTable>
    </div>
  </section>
</template>

<style scoped>
.project-settings { min-width: 0; }
.project-heading h3 { margin: 0 0 var(--spacing-4); color: var(--color-text-primary); font-size: var(--ui-page-title-size); font-weight: var(--font-weight-semibold); line-height: var(--ui-page-title-line-height); }
.project-tools { margin-bottom: var(--spacing-4); }
.project-tools :deep(.list-toolbar) { margin-bottom: 0; }
.project-administrators-cell { padding-block: var(--spacing-3); }
.project-administrators { display: flex; flex-direction: column; align-items: flex-start; gap: var(--performance-project-administrator-gap); }
.project-administrators :deep(.member-identity) { max-width: 100%; min-height: var(--performance-icon-button-size); color: var(--color-text-primary); }
.project-administrators :deep(.member-name) { max-width: var(--performance-project-administrator-name-width); color: inherit; }
.project-create { width: var(--performance-button-min-width); }
.project-table-wrap { min-width: 0; }
.project-table-wrap :deep(.el-table td.el-table__cell) { padding-left: 0; padding-right: 0; }
.project-status { display: inline-flex; align-items: center; gap: var(--spacing-2); white-space: nowrap; }
.project-status i { width: var(--performance-project-status-dot-size); height: var(--performance-project-status-dot-size); border-radius: 50%; background: var(--project-status-color); }
</style>
