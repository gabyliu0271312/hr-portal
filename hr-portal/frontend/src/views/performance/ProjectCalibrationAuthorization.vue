<template>
  <div class="calibration-authorization">
    <UiPageHeader title="校准任务授权" @back="goBack" />
    <UiSurface class="calibration-surface" radius="all" padding="var(--spacing-6)" min-width="0">
      <PerformanceLoadingIndicator v-if="initialLoading" class="calibration-entry-loading" label="正在加载校准授权" />
      <PerformancePromptNotice v-else type="info" multiline class="info-banner">以下校准任务均在你的管理范围内，你可协助校准人再将相应任务授权他人校准。{{ stageWindow ? `本阶段起止时间：${stageWindow.start} – ${stageWindow.end}` : '校准任务阶段时间以当前周期流程配置为准。' }}</PerformancePromptNotice>
      <PerformanceListToolbar v-if="!initialLoading" keyword="" :employee-no="employeeNo" :member-search="searchCalibrators" :member-search-key="calibratorSearchKey" :member-search-disabled="loading || Boolean(error)" search-placeholder="搜索成员" search-aria-label="搜索成员" search-fill filter-disabled @update:employee-no="selectCalibrator" />
      <PerformanceManagementTable
        v-if="!initialLoading"
        :rows="pageRows"
        :columns="columns"
        :loading="loading"
        loading-text="正在加载校准授权…"
        :empty-text="error || '暂无校准授权记录'"
        table-aria-label="校准任务授权"
        pagination-aria-label="校准授权分页"
        :page="page"
        :page-size="50"
        :total="visibleRows.length"
        :show-pagination="!loading && !error"
        scroll-mode="inner"
        fit-available-height
        row-key="id"
        @page-change="page = $event"
      >
        <template #empty="{ loading: isLoading, text }">
          <PerformanceLoadingIndicator v-if="isLoading" label="正在加载校准授权" />
          <span v-else :role="error ? 'alert' : undefined">{{ text }}</span>
        </template>
        <template #cell="{ row, column }">
          <span v-if="column.key === 'calibrator'" class="authorization-person" :style="{ paddingLeft: `calc(${row.depth} * var(--performance-authorization-tree-indent))` }">
            <UiButton v-if="row.hasChildren" variant="link" class="authorization-expand" :aria-label="`${collapsed.has(row.id) ? '展开' : '收起'}${row.calibrator}的授权`" :aria-expanded="!collapsed.has(row.id)" @click="toggleAuthorization(row.id)"><svg :class="{ 'is-collapsed': collapsed.has(row.id) }" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor" /></svg></UiButton>
            <span v-else class="authorization-expand-placeholder" aria-hidden="true" />
            <PerformanceMemberIdentity :display-name="row.calibrator" :avatar-url="row.calibrator_avatar_url" :fallback-text="row.calibrator_avatar_fallback_text" size="sm" />
          </span>
          <span v-else-if="column.key === 'status'" class="status-cell" :class="{ 'is-pending': row.status !== '已校准' }"><i />{{ row.status }}</span>
          <template v-else-if="column.key === 'scope'">
            <PerformanceCalibrationRuleSummary v-for="(rule, index) in row.scope_rules || []" v-show="!simpleScope(row)" :key="index" :rule="rule" :people-options="scopePeople(row)" />
            <span v-if="simpleScope(row) || !row.scope_rules?.length">{{ row.scope }}</span>
          </template>
          <UiButton v-else-if="column.key === 'authorized_count'" variant="link" class="count-link" @click="openPeople(row, false)">{{ row.authorized_count }}</UiButton>
          <template v-else-if="column.key === 'unauthorized_count'"><UiButton v-if="row.unauthorized_count != null" variant="link" class="count-link" @click="openPeople(row, true)">{{ row.unauthorized_count }}</UiButton><span v-else>-</span></template>
          <span v-else-if="column.key === 'distribution_rule'" class="distribution-cell">{{ row.distribution_rule || '--' }}<PerformanceInfoPopover v-if="row.distribution_info?.groups?.length || row.distribution_info?.lines?.length" class="distribution-info" :content="row.distribution_info?.lines || []" :groups="row.distribution_info?.groups" width="auto" aria-label="查看分布规则" /></span>
          <span v-else-if="column.key === 'action'" class="actions">
            <PerformanceInfoPopover :content="authorizeReason(row)" variant="disabled-action" width="auto"><UiButton variant="link" class="action-link" :disabled="!row.can_authorize || !row.allow_authorize || !row.task_ids.length || loading || saving" @click="openAuthorization(row)">协助授权</UiButton></PerformanceInfoPopover>
            <PerformanceInfoPopover :content="revokeReason(row)" variant="disabled-action" :width="row.source === 'BACKEND' ? 206 : 'auto'"><UiButton variant="link" class="action-link" :disabled="row.source === 'BACKEND' || !row.can_revoke || !row.authorizations.length || loading || saving" @click="revoke(row)">撤销授权</UiButton></PerformanceInfoPopover>
          </span>
          <span v-else-if="column.key === 'authorized_at'">{{ formatDate(row.authorized_at) }}</span>
          <span v-else>{{ row[column.key] || '--' }}</span>
        </template>
      </PerformanceManagementTable>
      <p v-if="!initialLoading && notice" class="notice" role="status">{{ notice }}</p>
    </UiSurface>
    <FocusGroupPeopleDialog v-model="peopleOpen" use-member-picker :member-search-key="peopleScopeKey" :title="peopleUnauthorized ? '未授权人员' : '可校准人员'" :subtitle="peopleSubtitle" :columns="peopleColumns" :rows="peopleRows" :groups="peopleContext?.people_groups || []" :loading="loading" :error="error">
      <template v-if="peopleUnauthorized" #actions><UiButton variant="primary" class="people-authorize" :disabled="!peopleContext?.can_authorize || !peopleContext?.allow_authorize || !peopleContext?.task_ids.length || loading || saving" @click="peopleContext && openAuthorization(peopleContext)"><AddOutlinedIcon />协助授权</UiButton></template>
    </FocusGroupPeopleDialog>
    <PerformanceTaskDelegationDialog :key="calibratorSearchKey" ref="delegationDialog" v-model="dialogOpen" action="AUTHORIZE" calibration allow-recipient-search-while-loading :read-only="target?.status === '已校准'" :tasks="delegationTasks" :distribution-lines="distributionLines" :has-distribution-rules="target?.distribution_info?.force_distribution_enabled" @completed="load(true)" @refresh="load(true)" />
    <PerformanceConfirmDialog v-model="confirmOpen" message="确定撤销授权吗?" :details="revokeDetails" cancel-text="保留" confirm-text="撤销" :loading="saving" @confirm="confirmRevoke" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { projectManagementApi, type ProjectCalibrationAuthorization } from '@/api/performance'
import { randomId } from '@/api/client'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import UiButton from '@/components/ui/UiButton.vue'
import AddOutlinedIcon from '@/components/performance/AddOutlinedIcon.vue'
import UiPageHeader from '@/components/ui/UiPageHeader.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformancePromptNotice from '@/components/performance/PerformancePromptNotice.vue'
import PerformanceMemberIdentity from '@/components/performance/PerformanceMemberIdentity.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformanceLoadingIndicator from '@/components/performance/PerformanceLoadingIndicator.vue'
import PerformanceTaskDelegationDialog from '@/components/performance/PerformanceTaskDelegationDialog.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceInfoPopover from '@/components/performance/PerformanceInfoPopover.vue'
import PerformanceCalibrationRuleSummary from '@/components/performance/PerformanceCalibrationRuleSummary.vue'
import FocusGroupPeopleDialog from '@/components/performance/focus-group/FocusGroupPeopleDialog.vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'

const route = useRoute()
const router = useRouter()
const cycleStore = usePerformanceProjectContextStore()
const cycleId = ref(Number(route.query.cycle_id || cycleStore.activeCycleId || 0))
const employeeNo = ref<string | null>(null)
const calibratorSearchKey = computed(() => JSON.stringify([cycleId.value, route.query.management_role, route.query.project_id, employeeSwitchEpoch.value]))
const rows = ref<Array<ProjectCalibrationAuthorization & { allow: string }>>([])
const loading = ref(false)
const initialLoading = ref(true)
const error = ref('')
const notice = ref('')
const stageWindow = ref<{ start: string; end: string } | null>(null)
const page = ref(1)
const collapsed = ref(new Set<string>())
function searchCalibrators(keyword: string) {
  const query = keyword.toLowerCase()
  return rows.value.flatMap(row => {
    const employeeNo = row.calibrator_employee_no
    return employeeNo && [row.calibrator, employeeNo].some(value => value.toLowerCase().includes(query)) ? [{
      employee_no: employeeNo,
      display_name: row.calibrator,
      avatar_url: row.calibrator_avatar_url,
      avatar_fallback_text: row.calibrator_avatar_fallback_text,
    }] : []
  })
}
function selectCalibrator(value: string | null) {
  employeeNo.value = value
  page.value = 1
  collapsed.value = new Set()
}
const visibleRows = computed(() => {
  const matchingRows = employeeNo.value ? rows.value.filter(row => row.calibrator_employee_no === employeeNo.value) : rows.value
  const children = new Map<string | null, typeof rows.value>()
  const ids = new Set(matchingRows.map(row => row.id))
  for (const row of matchingRows) {
    const parent = row.parent_id && row.parent_id !== row.id && ids.has(row.parent_id) ? row.parent_id : null
    children.set(parent, [...(children.get(parent) || []), row])
  }
  const visible: Array<typeof rows.value[number] & { depth: number; hasChildren: boolean }> = []
  const visited = new Set<string>()
  const visit = (row: typeof rows.value[number], depth: number) => {
    if (visited.has(row.id)) return
    visited.add(row.id)
    visible.push({ ...row, depth, hasChildren: Boolean(children.get(row.id)?.length) })
    if (!collapsed.value.has(row.id)) for (const child of children.get(row.id) || []) visit(child, depth + 1)
  }
  for (const row of children.get(null) || []) visit(row, 0)
  return visible
})
const pageRows = computed(() => visibleRows.value.slice((page.value - 1) * 50, page.value * 50))
function toggleAuthorization(id: string) {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
  page.value = 1
}
let sequence = 0
const dialogOpen = ref(false)
const delegationDialog = ref<InstanceType<typeof PerformanceTaskDelegationDialog> | null>(null)
const revoking = ref(false), refreshing = ref(false)
const saving = computed(() => revoking.value || refreshing.value || delegationDialog.value?.saving === true)
const confirmOpen = ref(false)
const revokeTarget = ref<ProjectCalibrationAuthorization | null>(null)
const revokeDetails = computed(() => [
  '撤销后，被授权人的校准任务和由该任务授权产生的子任务将会回收。',
  ...(revokeTarget.value?.notify_original === true ? ['仅在校准阶段开始后，由他人代为撤销时，才会通知这项任务的直接父校准人。'] : revokeTarget.value?.notify_original === false ? ['授权时未开启通知，本次撤销不会通知这项任务的直接父校准人。'] : []),
])
const target = ref<ProjectCalibrationAuthorization | null>(null)
const peopleOpen = ref(false)
const peopleTarget = ref<ProjectCalibrationAuthorization | null>(null)
const peopleUnauthorized = ref(false)
const peopleScopeKey = computed(() => JSON.stringify([cycleId.value, peopleTarget.value?.id, peopleUnauthorized.value]))
const peopleContext = computed(() => rows.value.find(row => row.id === peopleTarget.value?.id) || null)
const peopleRows = computed(() => {
  const row = peopleContext.value
  const ids = new Set(row?.unauthorized_task_ids || [])
  return (row?.task_people || []).filter(person => !peopleUnauthorized.value || ids.has(person.task_id))
})
const peopleSubtitle = computed(() => peopleContext.value ? `校准范围：${peopleContext.value.scope}${peopleContext.value.end_at ? `　截止时间：${formatDate(peopleContext.value.end_at)}` : ''}` : '')
const peopleColumns = [
  { key: 'display_name', label: '被评估人', width: 284, fixed: true }, { key: 'department', label: '一级部门', width: 227 },
  { key: 'leaf_department', label: '末级部门', width: 227 }, { key: 'direct_supervisor_name', label: '直属上级', width: 227 }, { key: 'job_sequence', label: '序列', width: 227 },
]
function openPeople(row: ProjectCalibrationAuthorization, unauthorized: boolean) { peopleTarget.value = row; peopleUnauthorized.value = unauthorized; peopleOpen.value = true }
function simpleScope(row: ProjectCalibrationAuthorization) { return ['项目全员', '全部下级', '直属下级', '间接下级', '任务内全部人员', '被授权人的全部实线下级'].includes(row.scope) }
function scopePeople(row: ProjectCalibrationAuthorization) { return (row.task_people || []).map(person => ({ ...person, value: person.employee_no, label: person.display_name })) }
function authorizeReason(row: ProjectCalibrationAuthorization) { return !row.allow_authorize ? '此任务不允许授权他人校准' : !row.can_authorize ? '暂无校准任务授权权限' : '' }
function revokeReason(row: ProjectCalibrationAuthorization) { return row.source === 'BACKEND' ? '请联系管理员在「项目设置」中移除此用户的校准权限' : !row.can_revoke ? '暂无撤销授权权限' : '' }
const delegationTasks = computed(() => target.value ? target.value.task_ids.map(task_id => ({ task_id, project_id: target.value!.project_id, ...(target.value!.source_rule_id ? { source_rule_id: target.value!.source_rule_id } : {}), ...target.value!.task_people?.find(person => person.task_id === task_id), ...(target.value!.source_authorization_ids?.[String(task_id)] ? { source_authorization_id: target.value!.source_authorization_ids[String(task_id)] } : {}) })) : [])
const distributionLines = computed(() => target.value?.distribution_info?.lines ?? [])
const columns = computed(() => [
  { key: 'calibrator', label: '被授权人', width: 224, fixed: true }, { key: 'status', label: '校准状态', width: 144 },
  { key: 'scope', label: '校准范围', width: 180 }, { key: 'authorized_count', label: '可校准人数', width: 144 },
  { key: 'allow', label: '是否允许授权他人', width: 176 }, { key: 'unauthorized_count', label: '未授权人数', width: 144 },
  { key: 'distribution_rule', label: '分布规则', width: 168 }, { key: 'authorized_by', label: '授权人', width: 180 },
  { key: 'authorized_at', label: '发起授权时间', width: 200 }, { key: 'action', label: '操作', width: 180, fixed: 'right' as const },
].filter(column => column.key !== 'distribution_rule' || rows.value.some(row => row.distribution_info?.force_distribution_enabled)))
async function load(silent = false) {
  const current = ++sequence
  refreshing.value = silent
  loading.value = !silent
  error.value = ''
  if (!silent) { rows.value = []; page.value = 1; collapsed.value = new Set() }
  if (!cycleId.value) { initialLoading.value = false; loading.value = false; refreshing.value = false; error.value = '请返回项目管理选择绩效周期'; return }
  try {
    const result = await projectManagementApi.calibrationAuthorization(cycleId.value)
    if (current !== sequence) return
    stageWindow.value = result.start_at && result.end_at ? { start: formatDate(result.start_at), end: formatDate(result.end_at) } : null
    rows.value = result.items.map(item => ({ ...item, allow: item.allow_authorize ? '是' : '否' }))
    page.value = Math.min(page.value, Math.max(1, Math.ceil(visibleRows.value.length / 50)))
  } catch { if (current === sequence) { rows.value = []; error.value = '校准授权加载失败，请稍后重试' } } finally {
    if (current === sequence) { loading.value = false; refreshing.value = false; initialLoading.value = false }
  }
}
function openAuthorization(row: ProjectCalibrationAuthorization) { if (!row.can_authorize || !row.allow_authorize || !row.task_ids.length || loading.value || saving.value) return; target.value = row; dialogOpen.value = true }
function revoke(row: ProjectCalibrationAuthorization) { if (row.source === 'BACKEND' || !row.can_revoke || loading.value || saving.value || !row.authorizations.length) return; revokeTarget.value = row; confirmOpen.value = true }
async function confirmRevoke() {
  const row = revokeTarget.value
  if (!row || saving.value) return
  revoking.value = true
  confirmOpen.value = false
  const scope = calibratorSearchKey.value
  try {
    const operationId = row.authorizations.length > 1 ? randomId() : undefined
    for (const [index, record] of row.authorizations.entries()) {
      if (scope !== calibratorSearchKey.value || revokeTarget.value !== row) return
      if (operationId) await projectManagementApi.revokeTaskAuthorization(row.project_id, record.task_id, record.id, {
        'X-Operation-ID': operationId, 'X-Operation-Size': String(row.authorizations.length),
        'X-Operation-Index': String(index + 1), 'X-Request-Attempt': 'first',
      })
      else await projectManagementApi.revokeTaskAuthorization(row.project_id, record.task_id, record.id)
    }
    if (revokeTarget.value !== row) return
    await load()
    if (revokeTarget.value === row) notice.value = '授权已撤销，历史内容保留'
  } catch {
    if (revokeTarget.value === row) notice.value = '部分撤销结果未确认，请刷新后重试'
  } finally {
    if (revokeTarget.value === row) { revoking.value = false; revokeTarget.value = null }
  }
}
function formatDate(value: string | null) { return value ? new Date(value).toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 16) + '（GMT+8）' : '--' }
function goBack() { void router.push({ name: 'PerformanceProjectManagement', query: { cycle_id: String(cycleId.value), management_role: route.query.management_role, project_id: route.query.project_id, from_authorization: '1' } }) }
watch(() => [route.query.cycle_id, route.query.management_role, route.query.project_id, employeeSwitchEpoch.value], () => {
  cycleId.value = Number(route.query.cycle_id || cycleStore.activeCycleId || 0)
  selectCalibrator(null)
  peopleOpen.value = false
  peopleTarget.value = null
  dialogOpen.value = false
  confirmOpen.value = false
  target.value = null
  revokeTarget.value = null
  revoking.value = false
  stageWindow.value = null
  notice.value = ''
  void load()
})
onBeforeUnmount(() => { sequence++; revokeTarget.value = null })
onMounted(async () => {
  const current = sequence
  try {
    if (!cycleStore.navigationReady) await cycleStore.ensureNavigation(cycleId.value)
    if (current === sequence) await load()
  } catch {
    if (current === sequence) { error.value = '校准授权加载失败，请稍后重试'; initialLoading.value = false }
  }
})
</script>

<style scoped>
.calibration-authorization :deep(.performance-sort-header) { font-weight:var(--font-weight-normal); height:var(--input-line-height); }
.calibration-authorization :deep(thead .feishu-cell) { font-weight:var(--font-weight-normal); }

.calibration-authorization { font-family:var(--font-sans); position:relative; display:flex; width:100vw; height:100vh; min-width:0; min-height:0; flex-direction:column; overflow:hidden; background:var(--ui-page-background); color:var(--color-text-primary); }
.calibration-entry-loading { block-size: 100%; background: transparent; }
.calibration-surface { display:flex; flex:1; min-height:0; flex-direction:column; margin:calc(var(--layout-topbar-height) + var(--spacing-5)) var(--spacing-5) var(--spacing-6); }
.info-banner { flex-shrink:0; margin-bottom:var(--spacing-4); }
.authorization-person { display:flex; align-items:center; min-width:0; }
.authorization-expand, .authorization-expand-placeholder { display:inline-flex; align-items:center; justify-content:center; flex:0 0 var(--spacing-4); width:var(--spacing-4); height:var(--spacing-6); margin-right:var(--spacing-1); padding:0; border:0; background:transparent; color:var(--color-text-secondary); }
.authorization-expand { cursor:pointer; }
.authorization-expand svg { width:var(--spacing-2); height:var(--spacing-2); }
.authorization-expand svg.is-collapsed { transform:rotate(-90deg); }
.status-cell { display:inline-flex; align-items:center; gap:var(--spacing-2); }
.status-cell.is-pending i { background: var(--color-text-warning-strong); }
.status-cell i { width:var(--performance-authorization-status-dot-size); height:var(--performance-authorization-status-dot-size); border-radius:50%; background:var(--performance-calibration-authorization-status-authorized); }
.count-link, .action-link { font:inherit; --performance-button-text-color: var(--color-primary); }
.distribution-cell { display:inline-flex; align-items:center; gap:var(--spacing-1); }
.distribution-info { --performance-info-icon-size:var(--font-size-md); }
.distribution-info :deep(.performance-info-popover__anchor:hover) { color:var(--color-primary) !important; }
.people-authorize :deep(.performance-button__content) { gap: var(--spacing-1); }
.people-authorize svg { width: var(--font-size-md); height: var(--font-size-md); }
.notice { color:var(--color-text-tertiary); }
</style>

<style scoped>
.actions { display:inline-flex; gap:var(--spacing-3); }
textarea { width:100%; box-sizing:border-box; border:var(--ui-control-border-width) solid var(--performance-control-border); border-radius:var(--radius-md); padding:var(--spacing-2); font:inherit; }
</style>
