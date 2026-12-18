import { readFileSync } from 'node:fs'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
enableAutoUnmount(afterEach)
import { defineComponent, reactive } from 'vue'
import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios'
import { ElMessage } from 'element-plus'
import { api } from '@/api/client'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { performanceApi, performanceFilterPresetApi, performanceFocusGroupApi, performanceNavigationApi, projectManagementApi, fetchPerformanceColumnPreference, savePerformanceColumnPreference, type PerformanceFocusGroupOverview, type PerformanceMemberFilters, type PerformanceNavigationContext, type ProjectManagementOverview, type ProjectMember, type ProjectMemberPage } from '@/api/performance'
import { getPerformanceFilterConditions } from '@/api/performanceFieldSettings'
import { clearEmployeeSwitch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'

const { routeQuery } = vi.hoisted(() => ({ routeQuery: {} as Record<string, string> }))
const push = vi.fn()
const replace = vi.fn()
const route = reactive({ query: routeQuery })
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ push, replace }),
}))

vi.mock('@/api/performanceFieldSettings', async () => ({ getPerformanceFilterConditions: vi.fn().mockResolvedValue([]), performanceFilterConditionsRevision: (await import('vue')).ref(0) }))

vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, fetchPerformanceColumnPreference: vi.fn().mockResolvedValue({ column_keys: null }), savePerformanceColumnPreference: vi.fn().mockImplementation(async (_scope, column_keys) => ({ column_keys })), projectManagementApi: { ...actual.projectManagementApi, filterOptions: vi.fn().mockResolvedValue({ fields: [] }), warmMemberFilterCandidates: vi.fn(), overview: vi.fn(), timeline: vi.fn(), managementMatrix: vi.fn(), members: vi.fn(), exportMembers: vi.fn(), matrix: vi.fn(), memberDetail: vi.fn(), memberReminderTasks: vi.fn().mockResolvedValue({ items: [], total: 0, can_remind: false }), memberRemindBatch: vi.fn(), cycleMembers: vi.fn(), cycleExportMembers: vi.fn(), cycleMemberFilterOptions: vi.fn().mockResolvedValue({ fields: [] }), cycleMemberFilterPresets: vi.fn().mockResolvedValue({ items: [] }) } }
})

import ProjectManagement from './ProjectManagement.vue'
import ProjectMemberListPanel from '@/components/performance/ProjectMemberListPanel.vue'
import PerformanceMemberFilter from '@/components/performance/PerformanceMemberFilter.vue'
import PerformanceReviewEvaluationDrawer from '@/components/performance/PerformanceReviewEvaluationDrawer.vue'
import sidebarSource from '@/components/performance/PerformanceReviewCategorySidebar.vue?raw'
import lineTabsSource from '@/components/performance/PerformanceLineTabs.vue?raw'
import memberListPanelSource from '@/components/performance/ProjectMemberListPanel.vue?raw'
import layoutSource from '@/layouts/PerformanceLayout.vue?raw'
import { projectManagementApi as mockedApi } from '@/api/performance'

const overviewOf = (overrides: Partial<ProjectManagementOverview> = {}): ProjectManagementOverview => ({
  cycles: [
    { cycle_id: 1, cycle_name: '2026上半年', cycle_start_at: '2026-01-01', cycle_end_at: '2026-06-30' },
    { cycle_id: 2, cycle_name: '2026下半年', cycle_start_at: '2026-07-01', cycle_end_at: '2026-12-31' },
  ],
  active_cycle: { cycle_id: 1, cycle_name: '2026上半年', cycle_start_at: '2026-01-01', cycle_end_at: '2026-06-30' },
  projects: [
    { project_id: 3, project_name: '产品中心项目', project_ref: 'project:a', status: 'STARTED' },
    { project_id: 4, project_name: '研发中心项目', project_ref: 'project:b', status: 'STARTED' },
  ],
  hrbp_scope: [],
  category: { key: 'admin', label: '项目管理员' },
  ...overrides,
})

const navigationOf = (cycleId = 1, overrides: Partial<PerformanceNavigationContext> = {}): PerformanceNavigationContext => ({
  cycles: overviewOf().cycles,
  active_cycle: overviewOf().active_cycle,
  can_review: true,
  can_manage: true,
  review_projects: [],
  ...overrides,
  ...(cycleId === 2 ? { active_cycle: overviewOf().cycles[1] } : {}),
})

let pinia: Pinia

const ElTableStub = defineComponent({
  props: { data: { type: Array, default: () => [] } },
  provide() {
    return { tableRows: this.data }
  },
  template: '<table><thead><tr><slot /></tr></thead><tbody><tr><td><slot name="empty" /></td></tr></tbody></table>',
})

const ElTableColumnStub = defineComponent({
  inject: ['tableRows'],
  template: '<td><slot name="header" /><template v-for="row in tableRows"><slot :row="row" /></template></td>',
})

function blockUnexpectedRequests() {
  const previous = api.defaults.adapter
  const requests: string[] = []
  api.defaults.adapter = async config => { requests.push(`${config.method} ${config.url}`); throw new Error('Unexpected request') }
  onTestFinished(() => { api.defaults.adapter = previous; expect(requests).toEqual([]) })
}

function mountView() {
  return mount(ProjectManagement, {
    attachTo: document.body,
    global: {
      plugins: [pinia],
      stubs: {
        'el-icon': { template: '<span><slot /></span>' },
        ElSkeleton: true,
        ElTable: ElTableStub,
        ElTableColumn: ElTableColumnStub,
      },
    },
  })
}

const noFocusGroups: PerformanceFocusGroupOverview = { can_show: false, groups: [] }
const manageableFocusGroups: PerformanceFocusGroupOverview = {
  can_show: true,
  groups: [{ id: 1, name: '可维护的手动组', tab: 'semester', count: 0, scope_setting_mode: 1, activity_names: [] }],
}

beforeEach(() => {
  route.query = routeQuery
  vi.spyOn(performanceFocusGroupApi, 'overview').mockReset().mockResolvedValue(noFocusGroups)
  push.mockReset()
  replace.mockReset()
})

describe('ProjectManagement', () => {
  beforeEach(() => {
    Object.keys(routeQuery).forEach(key => delete routeQuery[key])
    route.query = routeQuery
    pinia = createPinia()
    setActivePinia(pinia)
    localStorage.clear()
    const context = usePerformanceProjectContextStore()
    context.setNavigation(navigationOf(1))
    vi.spyOn(performanceApi, 'getAccessContext').mockResolvedValue({ subject_type: 'PORTAL_USER', subject_id: 1, display_name: '测试用户', account_type: null, portal_entry_permissions: ['performance.app'], permission_codes: [] })
    vi.spyOn(performanceNavigationApi, 'get').mockImplementation(async cycleId => navigationOf(cycleId || 1))
    vi.mocked(mockedApi.overview).mockReset()
    vi.mocked(mockedApi.warmMemberFilterCandidates).mockReset().mockResolvedValue({ fields: [] })
    vi.mocked(mockedApi.timeline).mockReset().mockResolvedValue([])
    vi.mocked(mockedApi.managementMatrix).mockReset().mockResolvedValue({ source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 0, completed_count: 0, pending_count: 0, ratings: [], completed_rows: [], pending_rows: [] })
    vi.mocked(mockedApi.members).mockReset()
    vi.mocked(mockedApi.exportMembers).mockReset()
    vi.mocked(mockedApi.matrix).mockReset()
    vi.mocked(mockedApi.memberDetail).mockReset()
    vi.mocked(mockedApi.cycleMembers).mockReset()
    vi.mocked(mockedApi.cycleExportMembers).mockReset()
    vi.mocked(mockedApi.cycleMembers).mockImplementation(async () => ({ items: [], total: 406, page: 1, page_size: 50, rating_columns: [] }))
    vi.mocked(mockedApi.cycleExportMembers).mockImplementation(async () => ({ items: [], total: 406, page: 1, page_size: 406, rating_columns: [] }))
    vi.mocked(mockedApi.members).mockResolvedValue({ items: [], total: 406, page: 1, page_size: 50 })
    vi.mocked(mockedApi.matrix).mockResolvedValue({
      source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 406, completed_count: 403, pending_count: 3,
      ratings: [{ key: 'one', label: '1星', color: '#f54a45' }], pending_rows: [], completed_rows: [],
    })
    push.mockReset()
    replace.mockReset()
    replace.mockImplementation(async target => {
      if (typeof target !== 'object' || !target.query) return
      route.query = reactive(Object.fromEntries(Object.entries(target.query).filter(([, value]) => value != null)) as Record<string, string>)
    })
  })

  it('renders dynamic stage codes as shared Chinese statuses and exports the same labels', async () => {
    const codes = ['pending', 'completed', 'overdue', 'rejected', null, 'unknown']
    const labels = ['待完成', '已完成', '已逾期', '已拒绝', '--', '--']
    const keys = codes.map((_, index) => `stage:node-${index}`)
    const schema = {
      columns: [{ key: 'name', label: '姓名', locked: true }, ...keys.map((key, index) => ({ key, label: `环节${index}状态` }))],
      allowed_column_keys: ['name', ...keys], default_column_keys: ['name', ...keys], locked_column_keys: ['name'], sort_keys: ['name'],
    }
    const member = { id: 1, employee_no: 'E1', display_name: '测试员工', column_values: Object.fromEntries(keys.map((key, index) => [key, index === 1 ? { status: codes[index] } : codes[index]])) } as any
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 3, provider: vi.fn().mockResolvedValue({ ...schema, items: [member], total: 1 }) }, global: { plugins: [pinia] } })
    await flushPromises()
    expect(wrapper.findAll('.performance-task-status').map(item => item.text())).toEqual(labels.slice(0, 4))
    for (const code of codes.filter(Boolean)) expect(wrapper.text()).not.toContain(code)
    const loadRows = wrapper.getComponent({ name: 'PerformanceExportButton' }).props('loadRows') as () => Promise<string[][]>
    expect((await loadRows())[1]).toEqual(['测试员工', ...labels])
    wrapper.unmount()
  })

  it('saves ordered columns, preserves failed drafts and restores scoped preferences on reopen', async () => {
    const schema = {
      columns: [{ key: 'name', label: '姓名', locked: true }, { key: 'department', label: '部门' }, { key: 'stage:feedback', label: '360状态' }],
      allowed_column_keys: ['name', 'department', 'stage:feedback'], default_column_keys: ['name', 'department'], locked_column_keys: ['name'], sort_keys: ['name'],
    }
    vi.mocked(fetchPerformanceColumnPreference).mockResolvedValueOnce({ ...schema, column_keys: ['name', 'stage:feedback', 'department'] })
    vi.mocked(savePerformanceColumnPreference).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ ...schema, column_keys: ['name', 'department'] })
    const props = { projectId: 3, preferenceScope: { cycle_ref: 1, scene: 'management' as const, project_id: 3 }, provider: vi.fn().mockResolvedValue({ ...schema, items: [], total: 0 }) }
    const wrapper = mount(ProjectMemberListPanel, { props, global: { plugins: [pinia] } })
    await flushPromises()
    const headers = () => wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('columns').map((column: { key: string }) => column.key)
    expect(headers()).toEqual(['name', 'stage:feedback', 'department'])
    await wrapper.get('.performance-table-summary__columns').trigger('click')
    wrapper.getComponent({ name: 'ProjectMemberColumnDrawer' }).vm.$emit('confirm', ['name', 'department'])
    await flushPromises()
    expect(headers()).toEqual(['name', 'stage:feedback', 'department'])
    expect(wrapper.getComponent({ name: 'ProjectMemberColumnDrawer' }).props('modelValue')).toBe(true)
    expect(wrapper.getComponent({ name: 'ProjectMemberColumnDrawer' }).props('errorMessage')).toContain('保存失败')
    wrapper.getComponent({ name: 'ProjectMemberColumnDrawer' }).vm.$emit('confirm', ['name', 'department'])
    await flushPromises()
    expect(headers()).toEqual(['name', 'department'])
    expect(wrapper.getComponent({ name: 'ProjectMemberColumnDrawer' }).props('modelValue')).toBe(false)
    expect(savePerformanceColumnPreference).toHaveBeenLastCalledWith(props.preferenceScope, ['name', 'department'])
    wrapper.unmount()
    vi.mocked(fetchPerformanceColumnPreference).mockResolvedValueOnce({ ...schema, column_keys: ['name', 'department'] })
    const reopened = mount(ProjectMemberListPanel, { props, global: { plugins: [pinia] } })
    await flushPromises()
    expect(reopened.getComponent({ name: 'PerformanceManagementTable' }).props('columns').map((column: { key: string }) => column.key)).toEqual(['name', 'department'])
    reopened.unmount()
  })

  it('keeps member 360 reminders separate from the result-opening overlay and scopes detail reminders', async () => {
    blockUnexpectedRequests()
    Object.assign(routeQuery, { rootReviewId: '5', member_project_id: '3', employee_no: 'E001' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mount(ProjectManagement, { global: { plugins: [pinia], stubs: { PerformanceReviewCategorySidebar: true, PerformanceReviewEvaluationDrawer: { props: ['modelValue', 'taskId', 'detailLoader', 'employeeNo', 'nodeName', 'person', 'activeTab', 'readonly', 'member', 'projectId'], template: '<div />' }, ProjectMemberListPanel: true, CompletionRatePanel: true } } })
    await flushPromises()
    wrapper.getComponent(ProjectMemberListPanel).vm.$emit('remind-evaluate', { member: { project_id: 3, employee_no: 'E001' }, pendingCount: 1 })
    await vi.dynamicImportSettled()
    await flushPromises()
    const dialog = wrapper.findComponent({ name: 'PerformanceMemberReminderDialog' })
    expect(dialog.exists()).toBe(true)
    expect(dialog.props()).toMatchObject({ modelValue: true, context: { projectId: 3, employeeNo: 'E001', targetKind: 'reviewer_360' } })
    expect(wrapper.getComponent({ name: 'PerformanceTaskOverlay' }).props('modelValue')).toBe(false)
    wrapper.getComponent(PerformanceReviewEvaluationDrawer).vm.$emit('remind', { node_id: 'summary', task_id: 77, employee_no: 'E001' })
    await flushPromises()
    expect(dialog.props('context')).toMatchObject({ nodeId: 'summary', targetTaskId: 77, targetKind: undefined })
    wrapper.getComponent(PerformanceReviewEvaluationDrawer).vm.$emit('remind', { kind: 'reviewer_360', node_id: 'feedback', task_id: null, employee_no: 'E001' })
    await flushPromises()
    expect(dialog.props('context')).toMatchObject({ nodeId: 'feedback', targetTaskId: undefined, targetKind: 'reviewer_360' })
    wrapper.unmount()
  })

  it('closes the 360 hover on remind and shows a green message after confirming in project management', async () => {
    blockUnexpectedRequests()
    onTestFinished(() => ElMessage.closeAll('success'))
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const member: ProjectMember = {
      id: 1, project_id: 3, employee_no: 'E1', display_name: '被评估人', can_remind: true, completion: '0/1',
      evaluate_ratio: { completion: '0/1', evaluated: [], pending: [{ name: '评估人', dimission: false }], dimission_count: 0, invite_stage: 'in_progress' },
      avatar_url: null, rating: null, rating_tone: null, job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null,
    }
    vi.mocked(mockedApi.cycleMembers).mockResolvedValue({ items: [member], total: 1, page: 1, page_size: 50 })
    vi.mocked(mockedApi.memberReminderTasks).mockResolvedValueOnce({ can_remind: true, total: 1, items: [{ task_id: 71, project_id: 3, employee_no: 'E1', display_name: '被评估人', node_id: 'feedback', node_name: '360°反馈', task_kind: 'evaluation', status: 'pending', due_at: null, selectable: true, can_authorize: false }] })
    let finishSend!: (result: Awaited<ReturnType<typeof mockedApi.memberRemindBatch>>) => void
    const send = vi.mocked(mockedApi.memberRemindBatch).mockClear().mockImplementationOnce(() => new Promise(resolve => { finishSend = resolve }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.evaluate-ratio-anchor').trigger('mouseenter')
    document.querySelector<HTMLButtonElement>('.evaluate-ratio-popover [aria-label="催办 1 名未评估人"]')!.click()
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(document.querySelector('.evaluate-ratio-popover')).toBeNull()
    const confirm = document.querySelector('[role="alertdialog"]')!
    expect(confirm.textContent).toContain('确定催办吗？')
    expect(send).not.toHaveBeenCalled()
    confirm.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(send).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledWith(3, 'E1', expect.objectContaining({ target_kind: 'reviewer_360', task_ids: [71] }))
    expect(wrapper.getComponent({ name: 'PerformanceMemberReminderDialog' }).props('modelValue')).toBe(false)
    expect(document.querySelector('[role="alertdialog"]')).toBeNull()
    expect(document.querySelector('.el-message--success')).toBeNull()
    finishSend({ accepted_task_ids: [71], skipped_task_ids: [], delivery_status: 'success' })
    await flushPromises()
    expect(document.querySelector('.el-message--success')?.textContent?.trim()).toBe('催办成功')
  })

  it.each([false, true])('keeps member selection delegation buttons visible with capability=%s', async allowed => {
    const { default: MemberList } = await import('@/components/performance/ProjectMemberListPanel.vue')
    vi.mocked(mockedApi.members).mockResolvedValue({ items: [{ id: 1, root_review_id: 1, project_id: 3, employee_no: 'E1', display_name: '被评估人', avatar_url: null, rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null, can_authorize: allowed, task_id: 11, task_map: [{ task_id: 11, stage_key: 'manager', stage_label: '上级评估', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize: allowed }] }], total: 1, page: 1, page_size: 50 })
    const wrapper = mount(MemberList, { props: { projectId: 3 } })
    await flushPromises()
    await wrapper.get('tbody input[type="checkbox"]').setValue(true)
    const authorize = wrapper.get('[aria-label="授权他人处理"]')
    const transfer = wrapper.get('[aria-label="转交他人处理"]')
    expect((authorize.element as HTMLButtonElement).disabled).toBe(!allowed)
    expect((transfer.element as HTMLButtonElement).disabled).toBe(!allowed)
    await authorize.trigger('click'); await transfer.trigger('click')
    expect(Boolean(wrapper.emitted('authorize-selected'))).toBe(allowed)
    expect(Boolean(wrapper.emitted('transfer-selected'))).toBe(allowed)
    wrapper.unmount()
  })

  it.each(['授权他人处理', '转交他人处理'])('allows typing in %s while recipient candidates load', async action => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const task = { task_id: 11, stage_key: 'manager', stage_label: '上级评估', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize: true }
    const member = { id: 1, root_review_id: 1, project_id: 3, employee_no: 'E1', display_name: '被评估人', avatar_url: null, rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null, can_authorize: true, task_id: 11, task_map: [task] }
    vi.mocked(mockedApi.cycleMembers).mockResolvedValue({ items: [member], total: 1, page: 1, page_size: 50, rating_columns: [] })
    let resolveCandidates!: (people: Awaited<ReturnType<typeof projectManagementApi.delegationCandidates>>) => void
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockImplementation(() => new Promise(resolve => { resolveCandidates = resolve }))
    const wrapper = mountView()
    try {
      await flushPromises()
      await wrapper.get('tbody input[type="checkbox"]').setValue(true)
      await wrapper.get(`[aria-label="${action}"]`).trigger('click')
      await vi.dynamicImportSettled()
      await flushPromises()
      expect(candidates).toHaveBeenCalledWith(3, 11)
      const input = document.querySelector<HTMLInputElement>('.delegation-dialog [role="combobox"][aria-label="选择授权接收人"]')!
      const confirm = [...document.querySelectorAll<HTMLButtonElement>('.delegation-dialog button')].find(button => button.textContent?.trim() === '确定')!
      expect(input.disabled).toBe(false)
      document.querySelector<HTMLInputElement>('.delegation-stages input[type="checkbox"]')!.click()
      input.focus()
      await flushPromises()
      expect(document.querySelector('[aria-label="选择授权接收人选项"][role="listbox"]')).toBeNull()
      input.value = 'R1'
      input.dispatchEvent(new Event('input', { bubbles: true }))
      await flushPromises()
      const listbox = document.querySelector('[aria-label="选择授权接收人选项"][role="listbox"]')
      expect(listbox?.getAttribute('aria-busy')).toBe('true')
      expect(listbox?.nextElementSibling?.textContent).toContain('搜索中')
      expect(confirm.disabled).toBe(true)
      resolveCandidates([{ employee_no: 'R1', display_name: '张三' }, { employee_no: 'R2', display_name: '李四' }])
      await flushPromises()
      expect(input.value).toBe('R1')
      const options = [...document.querySelectorAll<HTMLButtonElement>('[aria-label="选择授权接收人选项"][role="listbox"] [role="option"]')]
      expect(options.map(option => option.textContent?.trim())).toEqual(['张三'])
      expect(confirm.disabled).toBe(true)
      options[0].click()
      await flushPromises()
      expect(confirm.disabled).toBe(false)
    } finally { wrapper.unmount(); candidates.mockRestore() }
  })

  it.each([false, true])('restores the real readonly member drawer with server actions=%s', async allowed => {
    Object.assign(routeQuery, { rootReviewId: '5', member_project_id: '3', employee_no: 'E001' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.memberDetail).mockResolvedValue({ task_id: null, task_kind: 'evaluation', entry_mode: 'template_task', node_name: '评估', person: { employee_no: 'E001', display_name: '成员' }, editable: false, submit_allowed: false, form_schema: [], answers: {}, member_actions: { can_remove: allowed, task_map: [] } } as any)
    const remove = vi.spyOn(projectManagementApi, 'removeMember').mockResolvedValue({ code: 0, data: {}, msg: 'ok' })
    const wrapper = mount(ProjectManagement, { global: { plugins: [pinia], stubs: { PerformanceReviewCategorySidebar: true, ProjectMemberListPanel: true, CompletionRatePanel: true } } })
    try {
      await flushPromises()
      expect(wrapper.getComponent(PerformanceReviewEvaluationDrawer).props('readonly')).toBe(true)
      expect(Boolean(document.body.querySelector('[aria-label="更多成员操作"]'))).toBe(allowed)
      expect(mockedApi.memberDetail).toHaveBeenCalledWith(3, 'E001', 5, '')
      if (allowed) {
        ;(document.body.querySelector('[aria-label="更多成员操作"]') as HTMLButtonElement).click()
        await flushPromises()
        const deletion = [...document.body.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find(item => item.textContent === '删除')!
        deletion.click()
        await flushPromises()
        const confirm = [...document.body.querySelectorAll<HTMLButtonElement>('.performance-confirm-dialog__footer button')].find(button => button.textContent?.trim() === '删除')!
        expect(confirm).toBeTruthy()
        confirm.click()
        await flushPromises()
        expect(remove).toHaveBeenCalledWith(3, 'E001', 5)
      } else expect(remove).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); remove.mockRestore() }
  })

  it('reloads member permissions after closing and restoring the same detail link', async () => {
    Object.assign(routeQuery, { rootReviewId: '5', member_project_id: '3', employee_no: 'E001' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const detail = { task_id: null, task_kind: 'evaluation', entry_mode: 'template_task', node_name: '评估', person: { employee_no: 'E001', display_name: '成员' }, editable: false, submit_allowed: false, form_schema: [], answers: {}, member_actions: { can_remove: true, task_map: [] } }
    vi.mocked(mockedApi.memberDetail).mockResolvedValue(detail as any)
    const wrapper = mount(ProjectManagement, { global: { plugins: [pinia], stubs: { PerformanceReviewCategorySidebar: true, ProjectMemberListPanel: true, CompletionRatePanel: true } } })
    try {
      await flushPromises()
      const link = { ...route.query }
      expect(document.body.querySelector('[aria-label="更多成员操作"]')).not.toBeNull()
      wrapper.getComponent(PerformanceReviewEvaluationDrawer).vm.$emit('close')
      await flushPromises()
      vi.mocked(mockedApi.memberDetail).mockResolvedValue({ ...detail, member_actions: { can_remove: false, task_map: [] } } as any)
      route.query = reactive(link)
      await flushPromises()
      expect(mockedApi.memberDetail).toHaveBeenCalledTimes(2)
      expect(document.body.querySelector('[aria-label="更多成员操作"]')).toBeNull()
    } finally { wrapper.unmount() }
  })

  it('keeps selected member payloads across server pages and clears them for another cycle', async () => {
    const { default: MemberList } = await import('@/components/performance/ProjectMemberListPanel.vue')
    const member = (id: number) => ({ id, root_review_id: id, project_id: 3, employee_no: `E${id}`, display_name: `员工${id}`, can_authorize: true, task_id: id, avatar_url: null, rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null })
    vi.mocked(mockedApi.members).mockImplementation(async (_project, _keyword, page = 1) => ({ items: [member(page)], total: 101, page, page_size: 50 }))
    const wrapper = mount(MemberList, { props: { projectId: 3, cycleId: 1 } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('update:selectedKeys', ['1'])
    await flushPromises()
    table.vm.$emit('page-change', 2)
    await flushPromises()
    table.vm.$emit('update:selectedKeys', ['1', '2'])
    await flushPromises()
    await wrapper.get('[aria-label="授权他人处理"]').trigger('click')
    expect(wrapper.emitted('authorize-selected')?.[0]?.[0]).toEqual([member(1), member(2)])
    await wrapper.setProps({ cycleId: 2 })
    await flushPromises()
    expect(table.props('selectedKeys')).toEqual([])
    wrapper.unmount()
  })

  it.each(['success', 'failure', 'navigation-failure', 'cycle-change'] as const)('keeps member deletion consistent on %s', async scenario => {
    const { ElMessage } = await import('element-plus')
    const success = vi.spyOn(ElMessage, 'success').mockImplementation(() => ({ close: () => {} } as any))
    const failure = vi.spyOn(ElMessage, 'error').mockImplementation(() => ({ close: () => {} } as any))
    const warning = vi.spyOn(ElMessage, 'warning').mockImplementation(() => ({ close: () => {} } as any))
    let resolve!: () => void
    let reject!: (reason: unknown) => void
    const pending = new Promise<void>((done, fail) => { resolve = done; reject = fail })
    const remove = vi.spyOn(projectManagementApi, 'removeMember').mockReturnValue(pending as any)
    routeQuery.rootReviewId = '5'; routeQuery.member_project_id = '3'; routeQuery.employee_no = 'E1'
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mount(ProjectManagement, { global: { plugins: [pinia], stubs: {
      PerformanceReviewEvaluationDrawer: true, ProjectMemberListPanel: true, CompletionRatePanel: true,
    } } })
    try {
      await flushPromises()
      const drawer = wrapper.getComponent({ name: 'PerformanceReviewEvaluationDrawer' })
      const payload = { project_id: 3, employee_no: 'E1', root_review_id: 5 }
      const calls = vi.mocked(mockedApi.overview).mock.calls.length
      drawer.vm.$emit('delete', payload)
      drawer.vm.$emit('delete', payload)
      await flushPromises()
      expect(remove).toHaveBeenCalledOnce()
      expect(remove).toHaveBeenCalledWith(3, 'E1', 5)
      if (scenario === 'cycle-change') usePerformanceProjectContextStore().setNavigation(navigationOf(2))
      if (scenario === 'navigation-failure') replace.mockRejectedValueOnce(new Error('navigation'))
      if (scenario === 'failure') reject({ response: { data: { detail: { message: '无权删除' } } } })
      else resolve()
      await flushPromises()
      if (scenario === 'failure') {
        expect(failure).toHaveBeenCalledWith('无权删除')
        expect(success).not.toHaveBeenCalled()
        expect(drawer.props('modelValue')).toBe(true)
        expect(vi.mocked(mockedApi.overview).mock.calls.length).toBe(calls)
      } else {
        expect(success).toHaveBeenCalledWith('操作成功')
        expect(failure).not.toHaveBeenCalled()
        if (scenario === 'cycle-change') expect(vi.mocked(mockedApi.overview).mock.calls.length).toBe(calls)
        else {
          expect(wrapper.findComponent({ name: 'PerformanceReviewEvaluationDrawer' }).exists()).toBe(false)
          expect(vi.mocked(mockedApi.overview).mock.calls.length).toBe(calls + 1)
          if (scenario === 'navigation-failure') expect(warning).toHaveBeenCalled()
          else expect(replace).toHaveBeenLastCalledWith({ query: expect.not.objectContaining({ employee_no: 'E1' }) })
        }
      }
    } finally { wrapper.unmount(); remove.mockRestore(); success.mockRestore(); failure.mockRestore(); warning.mockRestore() }
  })

  it('opens the reminder route with all eligible tasks selected and a viewport bottom action bar', async () => {
    const { default: Reminder } = await import('./ProjectManagementReminder.vue')
    routeQuery.cycle_id = '1'
    routeQuery.node_key = 'manager-review'
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const tasks = Array.from({ length: 151 }, (_, index) => ({ task_id: index + 1, project_id: 3, project_name: '测试项目', can_authorize: false, employee_no: `E${index}`, display_name: `测试成员${index}`, status: 'pending', selectable: index !== 0, due_at: null, job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null }))
    const people = vi.spyOn(projectManagementApi, 'reminderPeople').mockImplementation(async (_cycle, _node, _keyword, page = 1, pageSize = 50) => ({ items: tasks.slice((page - 1) * pageSize, page * pageSize), total: tasks.length, can_remind: true, selectable_count: 150, page, page_size: pageSize }))
    const wrapper = mount(Reminder, { attachTo: document.body })
    try {
      await flushPromises()
      const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
      expect(table.props('selectedKeys')).toHaveLength(49)
      expect(table.props('selectionCount')).toBe(150)
      expect(people).toHaveBeenCalledTimes(1)
      expect(wrapper.findAll('tbody input[type="checkbox"]')[0].attributes('disabled')).toBeDefined()
      const bar = document.body.querySelector('.selection-bar--viewport')!
      expect(bar.parentElement).toBe(document.body)
      expect(bar.textContent).toContain('催办')
      expect(bar.textContent).toContain('已选择 150 条')
      expect(wrapper.find('.selection-bar').exists()).toBe(false)
      ;(bar.querySelector('.selection-bar__clear') as HTMLButtonElement).click()
      await flushPromises()
      await wrapper.findAll('tbody input[type="checkbox"]')[1].setValue(true)
      await flushPromises()
      expect(table.props('selectedKeys')).toEqual(['2'])
      expect(document.body.querySelector('.selection-bar--viewport')?.textContent).toContain('已选择 1 条')
    } finally {
      wrapper.unmount()
      people.mockRestore()
    }
  })

  it('keeps the collapsed submenu above sticky tabs but below the app header', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.sidebar-collapse').trigger('click')
    await wrapper.get('.category-toggle').trigger('mouseenter')

    expect(wrapper.get('.sidebar-flyout').findAll('.flyout-node').map(node => node.text())).toEqual(['周期概览', '产品中心项目', '研发中心项目'])
    expect(wrapper.get('.review-sidebar').classes()).toContain('is-collapsed')
    const sidebarZ = Number(sidebarSource.match(/\.review-sidebar\s*\{[^}]*z-index:\s*(\d+)/)?.[1])
    const tabsZ = Number(lineTabsSource.match(/\.line-tabs\.sticky \.line-tabs-holder\s*\{[^}]*z-index:\s*(\d+)/)?.[1])
    const headerToken = layoutSource.match(/\.performance-header\s*\{[^}]*z-index:\s*var\((--[\w-]+)\)\s*;/)?.[1]
    expect(headerToken, 'the app header must reference a z-index token').toBeDefined()
    const tokensSource = readFileSync('src/styles/tokens.css', 'utf8')
    const headerValue = tokensSource.match(new RegExp(`^\\s*${headerToken}:\\s*(\\d+)\\s*;`, 'm'))?.[1]
    expect(headerValue, `${headerToken} must declare a numeric z-index`).toBeDefined()
    expect(sidebarZ).toBeGreaterThan(tabsZ)
    expect(sidebarZ).toBeLessThan(Number(headerValue))
    wrapper.unmount()
  })

  it('normalizes the default role before rendering shared content and exposes unique dual-role nodes', async () => {
    const loaded = overviewOf({ active_role: 'hrbp', categories: [
      { key: 'hrbp', label: 'HRBP', projects: overviewOf().projects },
      { key: 'project_admin', label: '项目管理员', projects: overviewOf().projects },
    ] })
    vi.mocked(mockedApi.overview).mockResolvedValue(loaded)
    const wrapper = mountView()
    await flushPromises()
    expect(route.query.management_role).toBe('hrbp')
    const sidebar = wrapper.getComponent({ name: 'PerformanceReviewCategorySidebar' })
    const categories = sidebar.props('categories')
    expect(categories.map((category: any) => category.key)).toEqual(['hrbp', 'project_admin'])
    const ids = categories.flatMap((category: any) => category.nodes.map((node: any) => node.node_id))
    expect(new Set(ids).size).toBe(6)
    expect(wrapper.findComponent({ name: 'PerformanceManagementMemberScope' }).exists()).toBe(true)
    const count = vi.mocked(mockedApi.overview).mock.calls.length
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    expect(route.query.tab).toBe('members')
    expect(mockedApi.overview).toHaveBeenCalledTimes(count)
    const panel = wrapper.getComponent(ProjectMemberListPanel)
    expect(panel.props()).toMatchObject({ cycleId: 1, projectId: 0 })
    const scope = wrapper.getComponent({ name: 'PerformanceManagementMemberScope' })
    const memberCalls = vi.mocked(mockedApi.cycleMembers).mock.calls.length
    await scope.get('button').trigger('click')
    await flushPromises()
    const current = document.body.querySelector<HTMLInputElement>('input[aria-label="当前我负责的人员"]')!
    current.checked = true; current.dispatchEvent(new Event('change', { bubbles: true }))
    await flushPromises()
    expect(scope.text()).toContain('成员范围：全部')
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    expect(scope.text()).toContain('成员范围：全部')
    expect(mockedApi.cycleMembers).toHaveBeenCalledTimes(memberCalls)
    expect(mockedApi.overview).toHaveBeenCalledTimes(count)
  })

  it.each(['reminder', 'evaluation-transfer', 'calibration-auth'])('restores the %s return and reuses the scoped overview cache', async entry => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'overview' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [{ key: 'work-summary', title: '填写工作总结', status: 'active', can_remind: true, completion_rate: 25, completed_count: 1, total_count: 4, deadline_at: null }] }))
    const first = mountView()
    await flushPromises()
    ;(first.get('.management-content').element as HTMLElement).scrollTop = 180
    if (entry === 'reminder') first.getComponent({ name: 'CompletionRatePanel' }).vm.$emit('action', { action: 'remind', nodeKey: 'work-summary', title: '填写工作总结' })
    else first.getComponent({ name: 'AuthorizationManagementPanel' }).vm.$emit('view', { key: entry })
    await flushPromises()
    const calls = vi.mocked(mockedApi.overview).mock.calls.length
    first.unmount()
    Object.assign(routeQuery, entry === 'reminder' ? { from_reminder: '1' } : { from_authorization: '1' })
    const returned = mountView()
    await flushPromises()
    expect(returned.text()).toContain('25.00%')
    expect(returned.find('.performance-loading').exists()).toBe(false)
    expect((returned.get('.management-content').element as HTMLElement).scrollTop).toBe(180)
    expect(mockedApi.overview).toHaveBeenCalledTimes(calls)
  })

  it('clears restored overview after a forbidden background refresh', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', from_reminder: '1' })
    usePerformanceProjectContextStore().saveManagementReturn(1, 'project_admin', undefined, {
      overview: overviewOf({ completion_nodes: [{ key: 'work-summary', title: '旧范围内容', status: 'active', completion_rate: 25, completed_count: 1, total_count: 4, deadline_at: null }] }),
      viewMode: 'by-person', scrollTop: 0, timeline: [], completion: { department: null, expanded: [], sortKey: '', sortOrder: '', resultView: 'opened' },
    })
    let reject!: (error: unknown) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise((_done, fail) => { reject = fail }))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('旧范围内容')
    reject({ response: { status: 403 } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('旧范围内容')
    expect(wrapper.text()).toContain('无权访问当前管理范围')
  })

  it('keeps restored content on a network failure and retries without blanking the overview', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', from_reminder: '1' })
    usePerformanceProjectContextStore().saveManagementReturn(1, 'project_admin', undefined, {
      overview: overviewOf({ completion_nodes: [{ key: 'work-summary', title: '保留的总览', status: 'active', completion_rate: 25, completed_count: 1, total_count: 4, deadline_at: null }] }),
      viewMode: 'by-person', scrollTop: 0, timeline: [], completion: { department: null, expanded: [], sortKey: '', sortOrder: '', resultView: 'opened' },
    })
    vi.mocked(mockedApi.overview).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('保留的总览')
    expect(wrapper.get('[role="alert"]').text()).toContain('总览刷新失败')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
  })

  it('loads the return page shell before statistics when no valid return snapshot exists', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', from_reminder: '1' })
    let resolveShell!: (value: ProjectManagementOverview) => void
    let resolve!: (value: ProjectManagementOverview) => void
    const loadResource = vi.spyOn(usePerformanceProjectContextStore(), 'loadResource')
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(done => { resolveShell = done })).mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const wrapper = mountView()
    await flushPromises()
    expect(vi.mocked(mockedApi.overview).mock.calls.map(call => call[2])).toEqual([false])
    expect(wrapper.get('.performance-loading--page').attributes('aria-label')).toBe('正在加载项目管理')
    expect(wrapper.get('.management-content').isVisible()).toBe(false)
    resolveShell(overviewOf({ completion_nodes: [] }))
    await flushPromises()
    expect(vi.mocked(mockedApi.overview).mock.calls.map(call => call[2])).toEqual([false, true])
    expect(loadResource.mock.calls.map(([key, _loader, ttl]) => [JSON.parse(key), ttl])).toEqual([
      [['management-overview', 1, { management_role: 'project_admin' }, false], 15_000],
      [['management-overview', 1, { management_role: 'project_admin' }, true], 15_000],
    ])
    expect(wrapper.findAll('.line-tab')).toHaveLength(4)
    expect(wrapper.find('.performance-loading--page').exists()).toBe(false)
    expect(wrapper.get('.surface-card [role="progressbar"][aria-label="正在加载总览统计"]').isVisible()).toBe(true)
    expect(wrapper.text()).not.toContain('正在加载总览统计')
    resolve(overviewOf())
    await flushPromises()
    expect(wrapper.find('.performance-loading').exists()).toBe(false)
  })

  it('mounts members after the lightweight read and loads statistics only when opening overview', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    let resolveOverview!: (value: ProjectManagementOverview) => void
    let resolveMembers!: (value: ProjectMemberPage) => void
    let resolveStatistics!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(resolve => { resolveOverview = resolve }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveStatistics = resolve }))
    vi.mocked(mockedApi.cycleMembers).mockImplementationOnce(() => new Promise(resolve => { resolveMembers = resolve }))
    const wrapper = mountView()
    await flushPromises()
    const surface = wrapper.get('.management-members-surface').element
    expect(wrapper.get('.management-members-surface [role="progressbar"]').attributes('aria-label')).toBe('正在加载项目管理')
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(false)
    expect(mockedApi.cycleMembers).not.toHaveBeenCalled()

    resolveOverview(overviewOf({ completion_nodes: [] }))
    await flushPromises()
    expect(mockedApi.overview).toHaveBeenLastCalledWith(1, { management_role: 'project_admin' }, false)
    expect(wrapper.getComponent(ProjectMemberListPanel).props('fillSurface')).toBe(true)
    expect(wrapper.get('.management-members-surface').element).toBe(surface)
    expect(wrapper.get('.management-members-surface [role="progressbar"]').attributes('aria-label')).toBe('正在加载成员列表')
    expect(wrapper.find('.management-members-surface thead').exists()).toBe(false)
    expect(mockedApi.cycleMembers).toHaveBeenCalledTimes(1)
    expect(mockedApi.memberDetail).not.toHaveBeenCalled()

    resolveMembers({ items: [], total: 0, page: 1, page_size: 50 })
    await flushPromises()
    expect(wrapper.get('.management-members-surface').element).toBe(surface)
    expect(wrapper.get('.management-members-surface').text()).toContain('暂无成员')
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    expect(mockedApi.overview).toHaveBeenLastCalledWith(1, { management_role: 'project_admin' }, true)
    expect(wrapper.get('.surface-card [role="progressbar"][aria-label="正在加载总览统计"]').isVisible()).toBe(true)
    expect(wrapper.getComponent({ name: 'CompletionRatePanel' }).props('loading')).toBe(true)
    expect(wrapper.text()).toContain('授权管理')
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(false)
    resolveStatistics(overviewOf({ completion_nodes: [] }))
    await flushPromises()
    expect(wrapper.getComponent({ name: 'CompletionRatePanel' }).props('loading')).toBe(false)
    expect(mockedApi.cycleMembers).toHaveBeenCalledTimes(1)
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
  })

  it('shows statistics failures with retry while keeping tabs available', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValueOnce(overviewOf({ completion_nodes: [] }))
      .mockRejectedValueOnce({ response: { status: 403 } })
      .mockResolvedValueOnce(overviewOf({ completion_nodes: [] }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('无权访问当前管理范围')
    expect(wrapper.findAll('.line-tab')).toHaveLength(4)
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(false)
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(true)
    expect(mockedApi.overview).toHaveBeenCalledTimes(3)
    expect(mockedApi.cycleMembers).toHaveBeenCalledTimes(1)
  })

  it('reuses pending statistics when reopening the same scope without applying them on members', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    let resolveOld!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockResolvedValueOnce(overviewOf({ completion_nodes: [] }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
      .mockResolvedValueOnce(overviewOf({ completion_nodes: [] }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    resolveOld(overviewOf({ projects: [{ project_id: 9, project_name: '过期统计项目', project_ref: 'old', status: 'STARTED' }] }))
    await flushPromises()
    expect(wrapper.text()).not.toContain('过期统计项目')
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(true)
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(true)
  })

  it('loads full statistics if overview is selected before the lightweight response returns', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    let resolveLight!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(resolve => { resolveLight = resolve }))
      .mockResolvedValueOnce(overviewOf({ completion_nodes: [] }))
    const wrapper = mountView()
    await flushPromises()
    route.query = reactive({ ...route.query, tab: 'overview' })
    await flushPromises()
    resolveLight(overviewOf({ completion_nodes: [] }))
    await flushPromises()
    expect(vi.mocked(mockedApi.overview).mock.calls.map(call => call[2])).toEqual([false, true])
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(false)
    expect(mockedApi.cycleMembers).not.toHaveBeenCalled()
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(true)
  })

  it('keeps member refreshes lightweight after adding a reviewee', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [] }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.reviewee-add-trigger').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    wrapper.getComponent({ name: 'RevieweeAddDialog' }).vm.$emit('added')
    await flushPromises()
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
    expect(vi.mocked(mockedApi.overview).mock.calls.every(call => call[2] === false)).toBe(true)
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(true)
  })

  it('keeps the matrix surface mounted while overview and matrix data load', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'matrix' })
    let resolveOverview!: (value: ProjectManagementOverview) => void
    let resolveMatrix!: (value: Awaited<ReturnType<typeof mockedApi.managementMatrix>>) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(resolve => { resolveOverview = resolve }))
    vi.mocked(mockedApi.managementMatrix).mockImplementationOnce(() => new Promise(resolve => { resolveMatrix = resolve }))
    const wrapper = mountView()
    await flushPromises()
    const surface = () => wrapper.get('.management-matrix-surface')
    const element = surface().element
    expect(surface().get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载项目管理')
    expect(mockedApi.managementMatrix).not.toHaveBeenCalled()

    resolveOverview(overviewOf({ completion_nodes: [] }))
    await flushPromises()
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(mockedApi.overview).toHaveBeenCalledWith(1, { management_role: 'project_admin' }, false)
    expect(mockedApi.managementMatrix).toHaveBeenCalledTimes(1)
    expect(mockedApi.cycleMembers).not.toHaveBeenCalled()
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(false)
    expect(surface().element).toBe(element)
    expect(surface().findAll('[role="progressbar"]')).toHaveLength(1)
    expect(surface().get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载矩阵分析')
    expect(surface().find('thead').exists()).toBe(false)

    resolveMatrix({ source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 0, completed_count: 0, pending_count: 0, ratings: [], completed_rows: [], pending_rows: [] })
    await flushPromises()
    expect(surface().element).toBe(element)
    expect(surface().text()).toContain('暂无数据')
  })

  it('loads the project timeline in parallel and keeps member entry available when statistics fail', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'hrbp', project_id: '4', tab: 'overview' })
    let rejectStatistics!: (error: unknown) => void
    vi.mocked(mockedApi.overview).mockResolvedValueOnce(overviewOf({ active_role: 'hrbp', categories: [{ key: 'hrbp', label: 'HRBP', projects: overviewOf().projects }], completion_nodes: [] }))
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectStatistics = reject }))
    vi.mocked(mockedApi.timeline).mockResolvedValue([{ node_id: 'appeal', node_name: '结果复议处理', node_type: 'result_reconsideration', node_order: 8, start_at: null, end_at: null, status: 'in_progress' }])
    const wrapper = mountView()
    await flushPromises()
    expect(vi.mocked(mockedApi.overview).mock.calls.map(call => call[2])).toEqual([false, true])
    expect(mockedApi.timeline).toHaveBeenCalledWith(1, 4, 'hrbp')
    expect(wrapper.text()).toContain('结果复议处理')
    rejectStatistics(new Error('offline'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('项目管理加载失败')
    expect(wrapper.text()).toContain('结果复议处理')
    expect(wrapper.findAll('.line-tab')).toHaveLength(4)
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(ProjectMemberListPanel).exists()).toBe(true)
  })

  it('warms candidates after the first member page, shares pending work, and resets with the scope', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    let resolveMembers!: (page: Awaited<ReturnType<typeof mockedApi.cycleMembers>>) => void
    let resolveCandidates!: (result: Awaited<ReturnType<typeof mockedApi.warmMemberFilterCandidates>>) => void
    vi.mocked(mockedApi.cycleMembers).mockImplementationOnce(() => new Promise(resolve => { resolveMembers = resolve }))
    const warm = vi.mocked(mockedApi.warmMemberFilterCandidates)
    warm.mockImplementationOnce(() => new Promise(resolve => { resolveCandidates = resolve }))
    const options = vi.spyOn(mockedApi, 'filterOptions').mockResolvedValue({ fields: [] })
    const wrapper = mountView()
    const provider = () => wrapper.getComponent(ProjectMemberListPanel).props('filterOptionsProvider')!
    try {
      await flushPromises()
      expect(warm).not.toHaveBeenCalled()
      resolveMembers({ items: [], total: 0, page: 1, page_size: 50 })
      await flushPromises()
      expect(warm).toHaveBeenCalledTimes(1)
      expect(warm).toHaveBeenLastCalledWith(1, { management_role: 'project_admin' })
      const first = provider()('position_level')
      const second = provider()('department')
      const field = { key: 'position_level', kind: 'select' as const, label: '岗级', options: [{ value: 'P5', label: 'P5' }], operators: [] }
      resolveCandidates({ fields: [field] })
      expect(await first).toEqual({ fields: [field] })
      expect(await second).toEqual({ fields: [] })
      expect(await provider()('position_level')).toEqual({ fields: [field] })
      expect(warm).toHaveBeenCalledTimes(1)
      await provider()('name', '测试')
      expect(options).toHaveBeenLastCalledWith(1, { management_role: 'project_admin' }, false, 'name', '测试', undefined, true)
      route.query.project_id = '4'
      await vi.waitFor(() => expect(warm).toHaveBeenLastCalledWith(1, { management_role: 'project_admin', project_id: 4 }))
      expect(await provider()('position_level')).toEqual({ fields: [] })
      clearEmployeeSwitch()
      await flushPromises()
      warm.mockResolvedValue({ fields: [field] })
      expect(await provider()('position_level')).toEqual({ fields: [field] })
      expect(warm).toHaveBeenCalledTimes(3)
    } finally { options.mockRestore() }
  })

  it('combines the cycle overview member picker with advanced filters', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const people = vi.spyOn(mockedApi, 'searchCyclePeople').mockResolvedValue([
      { value: 'E001', label: '测试成员', sub_label: '研发部' },
    ])
    const filterOptions = vi.spyOn(mockedApi, 'filterOptions').mockResolvedValue({ fields: [] })
    const presets = vi.spyOn(performanceFilterPresetApi, 'list').mockResolvedValue({ items: [] })
    const filters = { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['org:集团/研发部'] }] }
    const wrapper = mountView()
    try {
      await flushPromises()
      const panel = wrapper.getComponent(ProjectMemberListPanel)
      const input = panel.get('input[role="combobox"][aria-label="搜索成员"]')
      expect(input.attributes('aria-expanded')).toBe('false')
      await input.setValue('E001')
      await vi.waitFor(() => expect(people).toHaveBeenCalledWith(1, 'E001', 'project_admin'))
      await flushPromises()
      const option = document.querySelector<HTMLButtonElement>('[role="listbox"][aria-label="搜索成员选项"] [role="option"]')!
      expect(option.textContent).toContain('测试成员')
      option.click()
      await flushPromises()
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, undefined, 'E001', 'project_admin')

      await panel.get('.filter-button').trigger('click')
      await flushPromises()
      const filter = panel.getComponent({ name: 'PerformanceMemberFilter' })
      expect(filter.props('visible')).toBe(true)
      expect(filterOptions).toHaveBeenCalled()
      filter.vm.$emit('apply', filters)
      await flushPromises()
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, filters, 'E001', 'project_admin')
      expect(panel.get('.search-input--fill').text()).toContain('测试成员')

      await panel.get('button[aria-label="搜索成员清空已选"]').trigger('click')
      await flushPromises()
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, filters, undefined, 'project_admin')
    } finally {
      people.mockRestore()
      filterOptions.mockRestore()
      presets.mockRestore()
    }
  })

  it('carries applied filters across all three analysis tabs in both directions and resets on scope change', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const options = vi.spyOn(mockedApi, 'filterOptions').mockResolvedValue({ fields: [] })
    const presets = vi.spyOn(performanceFilterPresetApi, 'list').mockResolvedValue({ items: [] })
    const statistics = vi.spyOn(mockedApi, 'levelStatistics').mockResolvedValue({ source: 'api', dimension: 'department', rowLabel: '部门', showSummary: true, totalParticipants: 0, ratings: [], distribution: {}, departments: [] })
    const scope = { management_role: 'project_admin' }
    const department = { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['org:集团/研发部'] }] }
    const updated = { ...department, conditions: [...department.conditions, { key: 'is_manager', op: 'eq', values: ['true'] }] }
    const wrapper = mountView()
    const switchTo = async (index: number) => {
      await wrapper.findAll('.line-tab')[index].trigger('click')
      await vi.waitFor(() => expect(wrapper.get('.filter-button').isVisible()).toBe(true), { timeout: 5000 })
    }
    const apply = async (filters: typeof department) => {
      await wrapper.get('.filter-button').trigger('click')
      const popover = wrapper.getComponent({ name: 'PerformanceMemberFilter' })
      expect(popover.props('visible')).toBe(true)
      popover.vm.$emit('apply', filters)
      popover.vm.$emit('close')
      await flushPromises()
    }
    try {
      await vi.waitFor(() => expect(wrapper.get('.filter-button').isVisible()).toBe(true))
      await apply(department)
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, department, undefined, 'project_admin')
      await switchTo(2)
      expect(mockedApi.managementMatrix).toHaveBeenLastCalledWith(1, scope, department)
      expect(wrapper.get('.filter-button').text()).toContain('筛选 (1)')
      await switchTo(3)
      expect(statistics).toHaveBeenLastCalledWith(1, 'department', scope, undefined, department)
      expect(wrapper.get('.filter-button').text()).toContain('筛选 (1)')
      await apply(updated)
      expect(statistics).toHaveBeenLastCalledWith(1, 'department', scope, undefined, updated)
      await switchTo(1)
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, updated, undefined, 'project_admin')
      expect(wrapper.get('.filter-button').text()).toContain('筛选 (2)')
      route.query.project_id = '4'
      await vi.waitFor(() => expect(wrapper.getComponent(ProjectMemberListPanel).props('projectId')).toBe(4))
      expect(wrapper.getComponent(ProjectMemberListPanel).props('filters')).toEqual({ logic: 'and', conditions: [] })
    } finally {
      options.mockRestore()
      presets.mockRestore()
      statistics.mockRestore()
    }
  })

  it('shares mixed filters, candidates and presets across management analysis tabs while isolating overview', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const configuredKeys = ['leaders', 'hrbp', 'realTimeDimissionStatus', 'employeeType', 'followGroup', 'stageReviewDataChangedGroup']
    const fieldKeys = ['supervisors', 'hrbp', 'current_employment_status', 'employee_type', 'people_group', 'calibration_result_changed']
    vi.mocked(getPerformanceFilterConditions).mockResolvedValueOnce([...configuredKeys, 'directLeader'].map(filter_key => ({ filter_key, label: filter_key, default: true, disable_set_default: false })))
    const fields = [...fieldKeys, 'department'].reverse().map(key => ({ key, label: key, kind: 'select' as const, operators: [{ value: 'in' as const, label: '包含' }], options: [] }))
    const options = vi.spyOn(mockedApi, 'filterOptions').mockImplementation(async (_cycleId, _scope, overview, key) => ({ fields: fields.filter(field => (!overview || field.key === 'hrbp') && (!key || field.key === key)) }))
    const statistics = vi.spyOn(mockedApi, 'levelStatistics').mockResolvedValue({ source: 'api', dimension: 'department', rowLabel: '部门', showSummary: true, totalParticipants: 0, ratings: [], distribution: {}, departments: [] })
    const scope = { management_role: 'project_admin' }
    const presetScope = { ...scope, cycle_id: 1, source: 'management', overview: false, member_list: true }
    const mixed: PerformanceMemberFilters = { logic: 'or', conditions: [{ key: 'department', op: 'in', values: ['org:集团/研发部'] }, { key: 'hrbp', op: 'in', values: ['E3'] }] }
    const matrixFilters: PerformanceMemberFilters = { logic: 'and', conditions: [...mixed.conditions, { key: 'people_group', op: 'in', values: ['9'] }] }
    const reportFilters: PerformanceMemberFilters = { ...mixed, conditions: [...mixed.conditions, { key: 'employee_type', op: 'in', values: ['正式'] }] }
    const overviewFilters: PerformanceMemberFilters = { logic: 'and', conditions: [{ key: 'hrbp', op: 'in', values: ['E4'] }] }
    const empty: PerformanceMemberFilters = { logic: 'and', conditions: [] }
    const presets = vi.spyOn(performanceFilterPresetApi, 'list').mockImplementation(async ({ overview }) => ({ items: overview ? [] : [{ id: 3, name: '混合条件', filters: mixed }] }))
    const wrapper = mountView()
    const popover = () => wrapper.getComponent(PerformanceMemberFilter)
    const member = () => wrapper.getComponent(ProjectMemberListPanel)
    async function switchTo(index: number) {
      await wrapper.findAll('.line-tab')[index].trigger('click')
      await vi.waitFor(() => expect(wrapper.get('.filter-button').isVisible()).toBe(true))
    }
    async function openFilter() {
      await wrapper.get('.filter-button').trigger('click')
      await flushPromises()
      expect(popover().props('visible')).toBe(true)
    }
    async function apply(filters: PerformanceMemberFilters) {
      popover().vm.$emit('apply', filters)
      popover().vm.$emit('close')
      await flushPromises()
    }
    try {
      await flushPromises()
      expect(options.mock.calls).toEqual([[1, scope, false, undefined, undefined, undefined, true]])
      await openFilter()
      expect(popover().findAllComponents({ name: 'PerformanceMemberFilterField' }).map(field => field.props('modelValue'))).toEqual(fieldKeys)
      const analysisOptions = popover().props('optionsProvider')!
      const analysisPresets = popover().props('presetProvider')
      const expectSharedFilter = (filters: PerformanceMemberFilters) => {
        expect(popover().props('modelValue')).toEqual(filters)
        expect(popover().props('optionsProvider')).toBe(analysisOptions)
        expect(popover().props('presetProvider')).toBe(analysisPresets)
        expect(popover().getComponent({ name: 'PerformanceMemberFilterPresets' }).text()).toContain('已存条件 (1)')
        expect(presets).toHaveBeenLastCalledWith(presetScope)
      }
      expectSharedFilter(empty)
      await apply(mixed)
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, mixed, undefined, 'project_admin')

      await switchTo(2)
      expect(mockedApi.managementMatrix).toHaveBeenLastCalledWith(1, scope, mixed)
      await openFilter()
      expectSharedFilter(mixed)
      await apply(matrixFilters)
      expect(mockedApi.managementMatrix).toHaveBeenLastCalledWith(1, scope, matrixFilters)

      await switchTo(3)
      expect(statistics).toHaveBeenLastCalledWith(1, 'department', scope, undefined, matrixFilters)
      await openFilter()
      expectSharedFilter(matrixFilters)
      await popover().props('optionsProvider')?.('hrbp', undefined, ['E3'])
      expect(options).toHaveBeenLastCalledWith(1, scope, false, 'hrbp', undefined, ['E3'], true)
      await apply(reportFilters)
      expect(statistics).toHaveBeenLastCalledWith(1, 'department', scope, undefined, reportFilters)
      await switchTo(2)
      expect(mockedApi.managementMatrix).toHaveBeenLastCalledWith(1, scope, reportFilters)

      await switchTo(0)
      await openFilter()
      expect(popover().props('modelValue')).toEqual(empty)
      expect(popover().props('optionsProvider')).not.toBe(analysisOptions)
      expect(popover().props('presetProvider')).not.toBe(analysisPresets)
      expect(popover().getComponent({ name: 'PerformanceMemberFilterPresets' }).text()).toContain('已存条件 (0)')
      expect(presets).toHaveBeenLastCalledWith({ ...scope, cycle_id: 1, source: 'management', overview: true })
      await popover().props('optionsProvider')?.('hrbp', undefined, ['E4'])
      expect(options).toHaveBeenLastCalledWith(1, scope, true, 'hrbp', undefined, ['E4'])
      await apply(overviewFilters)
      expect(mockedApi.overview).toHaveBeenLastCalledWith(1, scope, true, overviewFilters)
      await switchTo(1)
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, reportFilters, undefined, 'project_admin')
      expect(options.mock.calls.filter(([, , overview, key]) => !overview && !key)).toHaveLength(1)
      expect(mockedApi.warmMemberFilterCandidates).toHaveBeenCalledOnce()
      await openFilter()
      expectSharedFilter(reportFilters)
      await apply(empty)
      await switchTo(0)
      expect(popover().props('modelValue')).toEqual(overviewFilters)
      await switchTo(1)
      expect(member().props('filters')).toEqual(empty)
      await openFilter()
      await apply(mixed)

      route.query.project_id = '4'
      await vi.waitFor(() => expect(member().props('projectId')).toBe(4))
      expect(member().props('filters')).toEqual(empty)
      await openFilter()
      await apply(mixed)
      expect(member().props('filters')).toEqual(mixed)
      clearEmployeeSwitch()
      await flushPromises()
      expect(member().props('filters')).toEqual(empty)
    } finally {
      options.mockRestore()
      presets.mockRestore()
      statistics.mockRestore()
    }
  })

  it('shares project tabs, uses project members and real timeline, and preserves role on action navigation', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'hrbp', project_id: '4', tab: 'members' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ active_role: 'hrbp', categories: [{ key: 'hrbp', label: 'HRBP', projects: overviewOf().projects }] }))
    vi.mocked(mockedApi.timeline).mockResolvedValue([{ node_id: 'appeal', node_name: '结果复议处理', node_type: 'result_reconsideration', node_order: 8, start_at: '2026-08-01T01:00:00Z', end_at: '2026-08-31T15:59:00Z', status: 'in_progress' }])
    const wrapper = mountView()
    await flushPromises()
    // cycleId 仍传递以承载项目内筛选候选与已存条件；成员数据走项目接口。
    const panel = wrapper.getComponent(ProjectMemberListPanel)
    expect(panel.props()).toMatchObject({ projectId: 4, cycleId: 1 })
    const input = panel.get('input[role="combobox"][aria-label="搜索成员"]')
    expect(mockedApi.members).toHaveBeenCalled()
    await input.setValue('E002')
    await vi.waitFor(() => expect(mockedApi.members).toHaveBeenLastCalledWith(4, 'E002', 1, 50, undefined, undefined, undefined, undefined, undefined, undefined, undefined, 'hrbp'))
    expect(mockedApi.cycleMembers).not.toHaveBeenCalled()
    expect(mockedApi.overview).toHaveBeenCalledWith(1, { management_role: 'hrbp', project_id: 4 }, false)
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await wrapper.vm.$nextTick()
    await flushPromises()
    expect(mockedApi.timeline).toHaveBeenCalledWith(1, 4, 'hrbp')
    expect(wrapper.getComponent({ name: 'PerformanceWorkbenchTimeline' }).props('nodes')[0]).toMatchObject({ node_name: '结果复议处理', current: true })
    wrapper.getComponent({ name: 'AuthorizationManagementPanel' }).vm.$emit('view', { key: 'evaluation-transfer' })
    await flushPromises()
    expect(push).toHaveBeenCalledWith({ name: 'PerformanceAuthorizationRecords', query: { cycle_id: '1', management_role: 'hrbp', project_id: '4' } })
    await wrapper.findAll('.line-tab')[2].trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(mockedApi.managementMatrix).toHaveBeenCalledWith(1, { management_role: 'hrbp', project_id: 4 })
    expect(mockedApi.matrix).not.toHaveBeenCalled()
  })

  it('reloads on role navigation, clears details and prevents the old scope from restoring content', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'hrbp' })
    const categories = [{ key: 'hrbp' as const, label: 'HRBP', projects: overviewOf().projects }, { key: 'project_admin' as const, label: '项目管理员', projects: overviewOf().projects }]
    let resolveOld!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockResolvedValueOnce(overviewOf({ active_role: 'hrbp', categories }))
      .mockResolvedValueOnce(overviewOf({ active_role: 'hrbp', categories }))
      .mockImplementationOnce(() => new Promise(done => { resolveOld = done }))
      .mockResolvedValueOnce(overviewOf({ active_role: 'project_admin', categories, completion_nodes: [] }))
    const wrapper = mountView()
    await flushPromises()
    const sidebar = wrapper.getComponent({ name: 'PerformanceReviewCategorySidebar' })
    const nodes = sidebar.props('categories')
    sidebar.vm.$emit('select-node', nodes[0].nodes[1])
    await flushPromises()
    expect(route.query.project_id).toBe('3')
    sidebar.vm.$emit('select-node', nodes[1].nodes[0])
    await flushPromises()
    expect(route.query.management_role).toBe('project_admin')
    expect(wrapper.findComponent({ name: 'PerformanceManagementMemberScope' }).exists()).toBe(false)
    resolveOld(overviewOf({ active_role: 'hrbp', categories, projects: [{ project_id: 3, project_name: '旧范围不得回填', project_ref: 'p:3', status: 'STARTED' }] }))
    await flushPromises()
    expect(wrapper.text()).not.toContain('旧范围不得回填')
    expect(wrapper.get('.page-title-text').text()).toBe('周期概览')
  })

  it('renders the admin category with cycle overview first and involved projects', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()

    expect(mockedApi.overview).toHaveBeenNthCalledWith(1, 1, {}, false)
    expect(mockedApi.overview).toHaveBeenNthCalledWith(2, 1, { management_role: 'project_admin' }, true)
    const labels = wrapper.findAll('.review-node').map(item => item.text())
    expect(labels).toEqual(['周期概览', '产品中心项目', '研发中心项目'])
    const categoryToggle = wrapper.find('.category-toggle')
    expect(categoryToggle.text()).toContain('项目管理员')
    expect(wrapper.find('.review-node em').exists()).toBe(false)
  })

  it('shows empty state when no involved cycle exists', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ cycles: [], active_cycle: null, projects: [] }))
    usePerformanceProjectContextStore().setNavigation(navigationOf(0, { cycles: [], active_cycle: null }))
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('暂无可管理的周期')
    expect(wrapper.text()).toContain('当前没有你作为项目管理员参与的已启动项目')
  })

  it('shows error state with retry and keeps selection on failure', async () => {
    vi.mocked(mockedApi.overview).mockRejectedValueOnce(new Error('network'))
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('项目管理加载失败')
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    await wrapper.find('.error-state button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('周期概览')
  })

  it('clears the selected project and reloads projects when switching cycle via the top filter', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', project_id: '3' })
    vi.mocked(mockedApi.overview).mockImplementation(async cycleId => cycleId === 2 ? overviewOf({
      active_cycle: overviewOf().cycles[1],
      projects: [{ project_id: 5, project_name: '运营中心项目', project_ref: 'project:c', status: 'STARTED' }],
    }) : overviewOf())
    const wrapper = mountView()
    await flushPromises()

    const sidebar = wrapper.findComponent({ name: 'PerformanceReviewCategorySidebar' })
    expect(sidebar.props('cycles')).toEqual(overviewOf().cycles)
    expect(sidebar.props('activeCycleId')).toBe(1)
    expect(sidebar.props('showNodeStatus')).toBe(false)
    expect(route.query.project_id).toBe('3')
    const trigger = wrapper.get('.cycle-picker')
    await trigger.trigger('click')
    await vi.waitFor(() => expect(trigger.attributes('aria-expanded')).toBe('true'))
    const options = document.querySelectorAll<HTMLElement>('.reference-cycle-popper [role="menuitem"]')
    expect(options[1].textContent).toContain('起止时间：2026-07-01 - 2026-12-31')
    options[1].click()
    await flushPromises()

    expect(route.query).toMatchObject({ cycle_id: '2', management_role: 'project_admin' })
    expect(route.query).not.toHaveProperty('project_id')
    expect(mockedApi.overview).toHaveBeenLastCalledWith(2, { management_role: 'project_admin' }, true)
    const labels = wrapper.findAll('.review-node').map(item => item.text())
    expect(labels).toEqual(['周期概览', '运营中心项目'])
  })

  it('uses the shared active cycle and redirects when management access is absent', async () => {
    const context = usePerformanceProjectContextStore()
    context.setNavigation(navigationOf(1, { can_manage: false }))
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()

    expect(replace).toHaveBeenCalledWith('/performance/workbench')
    expect(mockedApi.overview).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('switches the shared cycle through the project-management selector', async () => {
    const context = usePerformanceProjectContextStore()
    vi.mocked(mockedApi.overview).mockResolvedValueOnce(overviewOf()).mockResolvedValue(overviewOf({
      active_cycle: overviewOf().cycles[1],
      projects: [{ project_id: 5, project_name: '运营中心项目', project_ref: 'project:c', status: 'STARTED' }],
    }))
    const wrapper = mountView()
    await flushPromises()
    wrapper.findComponent({ name: 'PerformanceReviewCategorySidebar' }).vm.$emit('select-cycle', '2')
    await flushPromises()

    expect(context.activeCycleId).toBe(2)
    expect(performanceNavigationApi.get).toHaveBeenCalledWith(2)
    expect(mockedApi.overview).toHaveBeenLastCalledWith(2, { management_role: 'project_admin' }, true)
  })

  it('renders only categories with nodes in the shared management sidebar', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ category: { key: 'admin', label: '项目管理员' }, projects: [] }))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.category-toggle')).toHaveLength(1)
  })

  it('renders the cycle overview title above the line tabs with 总览 active', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.find('.page-title-text').text()).toBe('周期概览')
    expect(wrapper.find('.page-title-text').element.previousElementSibling).toBeNull()

    const tabs = wrapper.findAll('.line-tab')
    expect(tabs.map(item => item.text())).toEqual(['总览', '成员列表', '矩阵分析', '统计报表'])
    expect(tabs[0].classes()).toContain('active')
    expect(wrapper.find('.line-tabs').classes()).toContain('sticky')

    const lineTabs = wrapper.findAllComponents({ name: 'PerformanceLineTabs' })
    expect(lineTabs).toHaveLength(1)

    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'AuthorizationManagementPanel' }).exists()).toBe(true)
    expect(wrapper.text()).toContain('完成率')
    expect(wrapper.text()).toContain('授权管理')
    expect(wrapper.text()).not.toContain('人员组管理')
    expect(wrapper.findAll('.grid-card')).toHaveLength(2)
    expect(wrapper.findAll('.completion-node-card')).toHaveLength(0)

    await tabs[1].trigger('click')
    expect(wrapper.findComponent({ name: 'ProjectMemberListPanel' }).exists()).toBe(true)
    expect(wrapper.text()).toContain('406个结果')
    expect(wrapper.findComponent({ name: 'CompletionRatePanel' }).exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'AuthorizationManagementPanel' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('人员组管理')
    expect(lineTabs[0].emitted('update:modelValue')).toEqual([['members']])
  })

  it('anchors the member table header below the sticky tabs per captured Feishu params', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ProjectMemberListPanel' }).exists()).toBe(true)
    // Tab 恢复 sticky（采集：ud__tabs pt-6 sticky z-30），表头/遮罩相对 Tab 区底减 8px 锁定（采集：header top 76px、mask top 56px）
    expect(wrapper.find('.line-tabs').classes()).toContain('sticky')
    expect(memberListPanelSource).toMatch(/--performance-table-sticky-top:\s*calc\(var\(--performance-tab-area-height\) - var\(--performance-button-height-small\)\)/)
    const table = wrapper.findComponent({ name: 'UiTable' })
    expect(table.props('stickyHeaderTop')).toBe('var(--performance-table-sticky-top, 0px)')
    expect(wrapper.find('.ui-table__header').exists()).toBe(true)
    expect(memberListPanelSource).toMatch(/\.card-sticky-mask\s*\{[^}]*top:\s*calc\(var\(--performance-table-sticky-top, 0\) - var\(--spacing-5\)\)/)
  })

  it('renders real completion data and hides reminder actions for a not-started node', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({
      completion_nodes: [
        { key: 'work-summary', title: '填写工作总结', status: 'not_started', completed_count: 0, total_count: 406, completion_rate: null, deadline_at: '2099-07-10T15:59:00Z' },
        { key: 'self-review', title: '自评', status: 'active', can_remind: true, completed_count: 101, total_count: 406, completion_rate: 24.88, deadline_at: '2099-07-20T15:59:00Z' },
      ],
    }))
    const wrapper = mountView()
    await flushPromises()

    const cards = wrapper.findAll('.completion-node-card')
    expect(cards[0].find('.card-progress').text()).toBe('未开始')
    expect(cards[0].text()).toContain('完成情况：0/406')
    expect(cards[0].find('.text-button').exists()).toBe(false)
    expect(cards[1].find('.card-progress').text()).toBe('24.88%')
    expect(cards[1].text()).toContain('完成情况：101/406')
    expect(cards[1].text()).toContain('截止时间：2099-07-20 23:59（GMT+8）')
    expect(cards[1].find('.text-button').text()).toBe('去催办')
  })

  it.each([
    { deadline: '2099-08-20T15:59:00Z', expected: '2099-08-20 23:59（GMT+8）' },
    { deadline: '2000-08-20T15:59:00Z', expected: '2000-08-20 23:59（GMT+8）（已截止）' },
  ])('uses opened results as the reconsideration denominator and switches deadline $deadline', async ({ deadline, expected }) => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [
      { key: 'view-result', title: '查看绩效结果', status: 'active', completed_count: 3, total_count: 5, completion_rate: 60, reconsidered_count: 1, can_open_result: false, openable_count: 2, deadline_at: null, reconsideration_deadline_at: deadline },
      { key: 'result-reconsideration', title: '结果复议处理', status: 'active', completed_count: 0, total_count: 1, completion_rate: 0, can_remind: true, deadline_at: '2099-08-28T15:59:00Z' },
    ] }))
    const wrapper = mountView()
    await flushPromises()
    const cards = wrapper.findAll('.completion-node-card')
    const ordinaryCard = cards[1].text()
    expect(cards[0].find('.card-progress').text()).toBe('60.00%')
    expect(cards[0].text()).toContain('完成情况：3/5')
    expect(cards[0].text()).toContain('截止时间：--')
    expect(cards[0].find('.node-action').exists()).toBe(false)
    expect(cards[1].text()).toContain('截止时间：2099-08-28 23:59（GMT+8）')
    await cards[0].get('input[type="radio"][value="reconsidered"]').setValue(true)
    expect(cards[0].find('.card-progress').text()).toBe('33.33%')
    expect(cards[0].text()).toContain('完成情况：1/3')
    expect(cards[0].text()).toContain(`截止时间：${expected}`)
    expect(cards[1].text()).toBe(ordinaryCard)
    await cards[0].get('input[type="radio"][value="opened"]').setValue(true)
    expect(cards[0].find('.card-progress').text()).toBe('60.00%')
    expect(cards[0].text()).toContain('完成情况：3/5')
    expect(cards[0].text()).toContain('截止时间：--')
    expect(cards[1].text()).toBe(ordinaryCard)
    await cards[1].get('.node-action').trigger('click')
    expect(push).toHaveBeenCalledWith(expect.objectContaining({ name: 'PerformanceProjectReminder', query: expect.objectContaining({ node_key: 'result-reconsideration' }) }))
    wrapper.unmount()
  })

  it.each([
    { completed: 0, total: 0 },
    { completed: 0, total: 5 },
    { completed: 3, total: 5 },
  ])('defaults missing reconsideration count and deadline with opened=$completed, total=$total', async ({ completed, total }) => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [
      { key: 'view-result', title: '查看绩效结果', status: 'active', completed_count: completed, total_count: total, completion_rate: total ? completed / total * 100 : 0, deadline_at: null },
    ] }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.completion-node-card input[type="radio"][value="reconsidered"]').setValue(true)
    expect(wrapper.get('.completion-node-card .card-progress').text()).toBe('0.00%')
    expect(wrapper.get('.completion-node-card').text()).toContain(`完成情况：0/${completed}`)
    expect(wrapper.get('.completion-node-card').text()).toContain('截止时间：--')
    expect(wrapper.find('.completion-node-card .node-action').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([
    { can_open_result: false, openable_count: 2, visible: false },
    { can_open_result: true, openable_count: 0, visible: false },
    { can_open_result: true, openable_count: 2, visible: true },
  ])('passes backend opening eligibility to result actions: $can_open_result/$openable_count', async ({ visible, ...capability }) => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [
      { key: 'view-result', title: '查看绩效结果', status: 'active', completed_count: 0, total_count: 2, completion_rate: 0, deadline_at: null, ...capability },
    ] }))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.completion-node-card .node-action').exists()).toBe(visible)
    wrapper.unmount()
  })

  it.each([false, true])('revalidates result opening on re-entry without showing a stale action (reminder return: %s)', async fromReminder => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'overview' })
    const resultNode = { key: 'view-result', title: '查看绩效结果', status: 'active' as const, completed_count: 1, total_count: 2, completion_rate: 50, deadline_at: null, can_open_result: true, openable_count: 1 }
    const enabled = overviewOf({ completion_nodes: [resultNode] })
    vi.mocked(mockedApi.overview).mockResolvedValue(enabled)
    const first = mountView()
    await flushPromises()
    expect(first.text()).toContain('去开通')
    first.unmount()
    if (fromReminder) {
      routeQuery.from_reminder = '1'
      usePerformanceProjectContextStore().saveManagementReturn(1, 'project_admin', undefined, {
        overview: enabled, viewMode: 'by-person', scrollTop: 0, timeline: [], completion: { department: null, expanded: [], sortKey: '', sortOrder: '', resultView: 'opened' },
      })
    }
    let finish!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockImplementation(async (_cycle, _scope, statistics) => statistics
      ? new Promise(done => { finish = done }) : enabled)
    const returned = mountView()
    await flushPromises()
    expect(finish).toBeTypeOf('function')
    expect(returned.text()).not.toContain('去开通')
    finish(overviewOf({ completion_nodes: [{ ...resultNode, can_open_result: false, openable_count: 0 }] }))
    await flushPromises()
    expect(returned.text()).not.toContain('去开通')
    expect(returned.text()).toContain('50.00%')
  })

  it.each([false, true])('does not reuse an overview response from before a tab switch (late response: %s)', async late => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'overview', from_reminder: '1' })
    const resultNode = { key: 'view-result', title: '查看绩效结果', status: 'active' as const, completed_count: 1, total_count: 2, completion_rate: 50, deadline_at: null, can_open_result: true, openable_count: 1 }
    const enabled = overviewOf({ completion_nodes: [resultNode] })
    usePerformanceProjectContextStore().saveManagementReturn(1, 'project_admin', undefined, {
      overview: enabled, viewMode: 'by-person', scrollTop: 0, timeline: [], completion: { department: null, expanded: [], sortKey: '', sortOrder: '', resultView: 'opened' },
    })
    let finishOld!: (value: ProjectManagementOverview) => void
    let finishFresh!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(done => { finishOld = done }))
      .mockImplementationOnce(() => new Promise(done => { finishFresh = done }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    if (!late) { finishOld(enabled); await flushPromises() }
    await wrapper.findAll('.line-tab')[0].trigger('click')
    await flushPromises()
    expect(finishFresh).toBeTypeOf('function')
    expect(wrapper.text()).not.toContain('去开通')
    finishFresh(overviewOf({ completion_nodes: [{ ...resultNode, can_open_result: false, openable_count: 0 }] }))
    if (late) finishOld(enabled)
    await flushPromises()
    expect(wrapper.text()).not.toContain('去开通')
    expect(wrapper.text()).toContain('50.00%')
  })

  it('rechecks a result opening action from an older request after the page remounts', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'overview' })
    const resultNode = { key: 'view-result', title: '查看绩效结果', status: 'active' as const, completed_count: 1, total_count: 2, completion_rate: 50, deadline_at: null, can_open_result: true, openable_count: 1 }
    let finishOld!: (value: ProjectManagementOverview) => void
    let finishFresh!: (value: ProjectManagementOverview) => void
    const statistics = vi.fn()
      .mockImplementationOnce(() => new Promise(done => { finishOld = done }))
      .mockImplementationOnce(() => new Promise(done => { finishFresh = done }))
    vi.mocked(mockedApi.overview).mockImplementation(async (_cycle, _scope, includesStatistics) => includesStatistics ? statistics() : overviewOf())
    const first = mountView()
    await flushPromises()
    expect(finishOld).toBeTypeOf('function')
    first.unmount()
    const returned = mountView()
    await flushPromises()
    expect(returned.text()).not.toContain('去开通')
    finishOld(overviewOf({ completion_nodes: [resultNode] }))
    await flushPromises()
    expect(finishFresh).toBeTypeOf('function')
    expect(returned.text()).not.toContain('去开通')
    finishFresh(overviewOf({ completion_nodes: [{ ...resultNode, can_open_result: false, openable_count: 0 }] }))
    await flushPromises()
    expect(returned.text()).not.toContain('去开通')
    expect(returned.text()).toContain('50.00%')
  })

  it('suppresses a stale opening action without interrupting the pending project timeline', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', project_id: '3', tab: 'overview' })
    const timeline = [{ node_id: 'appeal', node_name: '结果复议处理', node_type: 'result_reconsideration', node_order: 8, start_at: null, end_at: null, status: 'in_progress' as const }]
    let finishTimeline!: (nodes: typeof timeline) => void
    vi.mocked(mockedApi.timeline).mockImplementation(() => new Promise(done => { finishTimeline = done }))
    const resultNode = { key: 'view-result', title: '查看绩效结果', status: 'active' as const, completed_count: 0, total_count: 1, completion_rate: 0, deadline_at: null, can_open_result: true, openable_count: 1 }
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [resultNode] }))
    const person = { employee_no: 'E001', display_name: '开通成员', project_id: 3, project_name: '项目' }
    vi.spyOn(projectManagementApi, 'openingPeople')
      .mockResolvedValueOnce({ manual_opening_enabled: true, items: [{ ...person, can_open: true, unavailable_reason: null }], total: 1, page: 1, page_size: 50 })
      .mockResolvedValueOnce({ manual_opening_enabled: false, items: [{ ...person, can_open: false, unavailable_reason: 'RESULT_NOT_READY' }], total: 1, page: 1, page_size: 50 })
    const opening = vi.spyOn(projectManagementApi, 'openResults').mockResolvedValue({ manual_opening_enabled: false, accepted_employee_nos: [], skipped_employee_nos: ['E001'], skipped_reasons: { E001: 'RESULT_NOT_READY' }, notification_status: 'pending_integration' })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.completion-node-card .node-action').trigger('click')
    await flushPromises()
    let finish!: (value: ProjectManagementOverview) => void
    vi.mocked(mockedApi.overview).mockImplementationOnce(() => new Promise(done => { finish = done }))
    await wrapper.getComponent({ name: 'PerformanceReminderPanel' }).get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening).toHaveBeenCalledWith(1, ['E001'])
    expect(finish).toBeTypeOf('function')
    wrapper.getComponent({ name: 'PerformanceTaskOverlay' }).vm.$emit('close')
    await flushPromises()
    expect(wrapper.text()).not.toContain('去开通')
    finish(overviewOf({ completion_nodes: [{ ...resultNode, can_open_result: false, openable_count: 0 }] }))
    finishTimeline(timeline)
    await flushPromises()
    expect(wrapper.text()).not.toContain('去开通')
    expect(wrapper.get('.management-timeline').text()).toContain('结果复议处理')
    expect(mockedApi.timeline).toHaveBeenCalledTimes(1)
  })

  it('keeps the opening list mounted after confirmation without refreshing the overview', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf({ completion_nodes: [
      { key: 'view-result', title: '查看绩效结果', status: 'active', completed_count: 0, total_count: 1, completion_rate: 0, deadline_at: null, can_open_result: true, openable_count: 1 },
    ] }))
    const people = vi.spyOn(projectManagementApi, 'openingPeople').mockResolvedValue({ items: [
      { employee_no: 'E001', display_name: '开通成员', project_id: 3, project_name: '项目', can_open: true, unavailable_reason: null },
    ], total: 1, page: 1, page_size: 50 })
    const opening = vi.spyOn(projectManagementApi, 'openResults').mockResolvedValue({ accepted_employee_nos: ['E001'], skipped_employee_nos: [], skipped_reasons: {}, notification_status: 'pending_integration' })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.completion-node-card .node-action').trigger('click')
    await flushPromises()
    const panel = wrapper.getComponent({ name: 'PerformanceReminderPanel' })
    expect(panel.props('mode')).toBe('open-result')
    expect(panel.props('context')).toMatchObject({ cycleId: 1, projectId: 0 })
    const loads = people.mock.calls.length
    await panel.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening).toHaveBeenCalledWith(1, ['E001'])
    expect(wrapper.getComponent({ name: 'PerformanceTaskOverlay' }).props('modelValue')).toBe(true)
    expect(panel.text()).toContain('开通成员')
    expect(panel.find('.selection-bar').exists()).toBe(false)
    expect(people).toHaveBeenCalledTimes(loads)
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    people.mockRestore()
    opening.mockRestore()
  })

  it('navigates to the scoped reminder route with the clicked department cell data', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const dept = vi.spyOn(projectManagementApi, 'departmentCompletion').mockResolvedValue({ columns: [{ key: 'manager-review', title: '上级评估' }], rows: [{ id: '公司/研发', department: '研发', metrics: { 'manager-review': { completion_rate: 60, completed_count: 3, total_count: 5 } } }] })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('input[type="radio"][value="by-org"]').setValue(true)
    await flushPromises()
    await wrapper.get('.rate-link').trigger('click')
    expect(push).toHaveBeenCalledWith(expect.objectContaining({
      name: 'PerformanceProjectReminder',
      query: expect.objectContaining({ node_key: 'manager-review', department: '公司/研发', view: 'by-org' }),
    }))
    const query = push.mock.calls.at(-1)?.[0].query
    for (const key of ['reminder_description', 'completion_rate', 'completed', 'total']) expect(query).not.toHaveProperty(key)
    wrapper.unmount()
    dept.mockRestore()
  })

  it('keeps the legacy CSV export for non-opted-in member panels', async () => {
    const all = Array.from({ length: 151 }, (_, index) => ({
      id: index + 1, employee_no: `E${index}`, display_name: `员工${index}`, avatar_url: null,
      rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null,
      job_sequence: null, position_level: null, hire_date: null, department: null,
      employee_type: null, employment_status: null,
    }))
    vi.mocked(mockedApi.cycleMembers).mockImplementation(async (_id, _keyword, page = 1, size = 50) => ({ items: all.slice((page - 1) * size, page * size), total: all.length, page, page_size: size }))
    vi.mocked(mockedApi.cycleExportMembers).mockResolvedValue({ items: all, total: all.length, page: 1, page_size: all.length })
    const panel = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 1, managementRole: 'project_admin' }, global: { plugins: [pinia] } })
    await flushPromises()
    expect(panel.findComponent({ name: 'PerformanceMemberExportMenu' }).exists()).toBe(false)
    panel.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('page-change', 2)
    await flushPromises()
    panel.getComponent({ name: 'ProjectMemberColumnDrawer' }).vm.$emit('confirm', ['name'])
    await flushPromises()
    const button = panel.getComponent({ name: 'PerformanceExportButton' })
    const loadRows = button.props('loadRows') as () => Promise<string[][]>
    expect(await loadRows()).toEqual([['姓名'], ...all.map(member => [member.display_name])])
    expect(mockedApi.cycleExportMembers).toHaveBeenLastCalledWith(1, undefined, undefined, undefined, undefined, undefined, 'project_admin')
    button.vm.$emit('error', new Error('network'))
    await flushPromises()
    expect(panel.text()).toContain('导出失败，请稍后重试')
    expect(button.props('disabled')).toBe(false)
    button.vm.$emit('success')
    await flushPromises()
    expect(panel.text()).toContain('导出成功')
    panel.unmount()
  })

  it('opens the workbook menu by hover, focus and click and downloads each kind with the current criteria', async () => {
    routeQuery.tab = 'members'
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const blob = new Blob(['xlsx'])
    const response = { data: blob, headers: new AxiosHeaders({ 'content-disposition': "attachment; filename*=UTF-8''%E7%BB%93%E6%9E%9C.xlsx" }) } as AxiosResponse<Blob>
    const fallback = { ...response, headers: new AxiosHeaders() }
    const post = vi.spyOn(api, 'post').mockResolvedValueOnce(response).mockResolvedValue(fallback)
    const createObjectURL = vi.fn(() => 'blob:member-workbook')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', class extends URL { static createObjectURL = createObjectURL; static revokeObjectURL = revokeObjectURL })
    const filenames: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { filenames.push(this.download) })
    const wrapper = mountView()
    try {
      await flushPromises()
      const panel = wrapper.getComponent(ProjectMemberListPanel)
      const filters: PerformanceMemberFilters = { logic: 'or', conditions: [{ key: 'department', op: 'in', values: ['研发'] }] }
      panel.vm.$emit('update:filters', filters)
      panel.getComponent({ name: 'PerformanceListToolbar' }).vm.$emit('update:employee-no', 'E001')
      const table = panel.getComponent({ name: 'PerformanceManagementTable' })
      table.vm.$emit('sort-change', { key: 'name', order: 'desc' })
      table.vm.$emit('page-change', 2)
      panel.getComponent({ name: 'ProjectMemberColumnDrawer' }).vm.$emit('confirm', ['department', 'completion', 'name'])
      await flushPromises()
      expect(panel.findComponent({ name: 'PerformanceExportButton' }).exists()).toBe(false)
      const trigger = panel.get<HTMLButtonElement>('button[aria-label="导出"]')
      const options = () => Array.from(document.querySelectorAll<HTMLButtonElement>('.member-export-popover [role="menuitem"]'))
      await panel.get('.member-export-trigger').trigger('mouseenter')
      expect(options().map(option => option.textContent)).toEqual(['导出成员列表', '导出绩效评估详情', '导出绩效结果变更详情'])
      await trigger.trigger('keydown', { key: 'Escape' })
      expect(options()).toHaveLength(0)
      trigger.element.focus()
      await flushPromises()
      expect(trigger.attributes('aria-expanded')).toBe('true')
      await trigger.trigger('keydown', { key: 'ArrowDown' })
      expect(document.activeElement).toBe(options()[0])
      options()[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }))
      expect(document.activeElement).toBe(options()[2])
      options()[2].dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await flushPromises()
      expect(document.activeElement).toBe(trigger.element)
      expect(trigger.attributes('aria-expanded')).toBe('false')
      for (const [index, kind] of ['members', 'assessment', 'changes'].entries()) {
        await trigger.trigger('click')
        options()[index].click()
        await flushPromises()
        const payload = post.mock.calls[index][1]
        expect(JSON.parse(JSON.stringify(payload))).toEqual({
          kind, employee_no: 'E001', sort_by: 'name', sort_order: 'desc', filters: JSON.stringify(filters),
          ...(kind === 'members' ? { column_keys: ['name', 'department', 'completion'] } : {}),
        })
        expect(post.mock.calls[index][0]).toBe('/performance/project-management/cycles/1/members/workbook')
        expect(post.mock.calls[index][2]).toMatchObject({ params: { management_role: 'project_admin' }, responseType: 'blob', suppressErrorToast: true })
      }
      expect(filenames).toEqual(['结果.xlsx', '绩效评估详情_1.xlsx', '绩效结果变更详情_1.xlsx'])
      expect(createObjectURL).toHaveBeenCalledWith(blob)
      expect(revokeObjectURL).toHaveBeenCalledTimes(3)
      expect(panel.text()).not.toContain('导出成功')
      expect(mockedApi.cycleExportMembers).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); click.mockRestore(); post.mockRestore(); vi.unstubAllGlobals() }
  })

  it('shows a forbidden workbook error, blocks repeat requests while busy and discards a workbook from an old project', async () => {
    const response = { data: new Blob(['xlsx']), headers: new AxiosHeaders() } as AxiosResponse<Blob>
    let resolveDownload!: (result: AxiosResponse<Blob>) => void
    const post = vi.spyOn(api, 'post')
      .mockRejectedValueOnce(new AxiosError('Forbidden', undefined, undefined, undefined, { ...response, status: 403 }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveDownload = resolve }))
    const createObjectURL = vi.fn()
    vi.stubGlobal('URL', class extends URL { static createObjectURL = createObjectURL })
    const panel = mount(ProjectMemberListPanel, { attachTo: document.body, props: { projectId: 3, cycleId: 1, managementRole: 'hrbp', workbookExport: true }, global: { plugins: [pinia] } })
    const trigger = () => panel.get<HTMLButtonElement>('button[aria-label="导出"]')
    async function choose() {
      await trigger().trigger('click')
      document.querySelector<HTMLButtonElement>('.member-export-popover [role="menuitem"]')!.click()
      await flushPromises()
    }
    try {
      expect(trigger().element.disabled).toBe(true)
      await flushPromises()
      await choose()
      expect(panel.get('.member-export-error').text()).toBe('无权限导出该工作簿')
      expect(trigger().element.disabled).toBe(false)
      await choose()
      expect(panel.find('.member-export-error').exists()).toBe(false)
      expect(trigger().element.disabled).toBe(true)
      expect(trigger().attributes('aria-busy')).toBe('true')
      await trigger().trigger('click')
      expect(post).toHaveBeenCalledTimes(2)
      expect(post.mock.calls[1][1]).toMatchObject({ kind: 'members', project_id: 3 })
      expect(post.mock.calls[1][2]?.params).toEqual({ management_role: 'hrbp' })
      const signal = post.mock.calls[1][2]?.signal
      await panel.setProps({ projectId: 4 })
      expect(signal?.aborted).toBe(true)
      resolveDownload(response)
      await flushPromises()
      expect(createObjectURL).not.toHaveBeenCalled()
      expect(trigger().element.disabled).toBe(false)
    } finally { panel.unmount(); post.mockRestore(); vi.unstubAllGlobals() }
  })

  it('opens reconsideration edits in the full task workspace with management return context', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.members).mockResolvedValue({ items: [], total: 0 } as any)
    const wrapper = mount(ProjectManagement, { global: { plugins: [pinia], stubs: {
      PerformanceReviewCategorySidebar: true, ProjectMemberListPanel: true, CompletionRatePanel: true,
      PerformanceReviewEvaluationDrawer: { name: 'PerformanceReviewEvaluationDrawer', props: ['modelValue', 'detailLoader'], template: '<div />' },
      SelfSummaryTask: { name: 'SelfSummaryTask', props: { embedded: Boolean, taskKind: String, taskId: [String, Number], employeeNo: String, projectId: Number, cycleId: Number, draftChoice: String }, template: '<div class="embedded-reconsideration" />' },
    } } })
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    wrapper.getComponent({ name: 'ProjectMemberListPanel' }).vm.$emit('select-member', { project_id: 3, employee_no: 'E1', root_review_id: 10, display_name: '员工', can_view_detail: true })
    await flushPromises()
    const drawer = wrapper.getComponent({ name: 'PerformanceReviewEvaluationDrawer' })
    drawer.vm.$emit('edit', { task_id: 901, employee_no: 'E1', node_id: 'appeal', node_name: '自定义申诉处理', task_kind: 'result_reconsideration', draft_choice: 'use' })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SelfSummaryTask' }).exists()).toBe(false)
    expect(push).toHaveBeenCalledWith({ path: '/performance/review/template-task', query: {
      task_id: '901', project_id: '3', node: 'appeal', employee_no: 'E1', draft_choice: 'use',
      return_entry: 'management', return_root_review_id: '10', cycle_id: '1', management_role: 'project_admin',
    } })
    expect(drawer.props('modelValue')).toBe(false)
    wrapper.unmount()
  })

  it('opens scoped management details through the shared drawer with dynamic final ratings', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const member = { id: 71, root_review_id: 71, project_id: 3, employee_no: 'E1', display_name: '管理可见员工', can_view_detail: true, avatar_url: null, rating: null, rating_tone: null, completion: '0/0', job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: null, employee_type: null, employment_status: null, ratings: { 'rating:grade': { label: '3星+' }, 'rating:value': { label: 'A' } } }
    vi.mocked(mockedApi.cycleMembers).mockResolvedValue({ items: [member], total: 1, page: 1, page_size: 50, rating_columns: [{ key: 'rating:grade', label: '年度绩效' }, { key: 'rating:value', label: '价值贡献' }] })
    const tabs = [
      { key: 'management-comm', kind: 'node' as const, node_id: 'comm', node_name: '绩效沟通', status: 'completed' as const, employee_no: 'E1', can_remind: false, form_schema: [{ id: 'advice', name: '发展建议', fields: [{ id: 'text', type: 'rich_text' as const, label: '发展建议' }] }], answers: { text: '沟通已提交内容' } },
      { key: 'management-final', kind: 'node' as const, node_id: 'final', node_name: '上级评估', status: 'completed' as const, employee_no: 'E1', can_remind: false, form_schema: [{ id: 'review', name: '绩效内容', fields: [{ id: 'text', type: 'rich_text' as const, label: '评估' }] }], answers: { text: '上级已提交内容' } },
    ]
    vi.mocked(mockedApi.memberDetail).mockResolvedValue({ task_id: 41, task_kind: 'result_communication', entry_mode: 'template_task', node_name: '绩效沟通', editable: false, submit_allowed: false, opened_at: '2026-02-06T03:30:00Z', opened_by: '实际开通人', opening_method: 'manual', person: { employee_no: 'E1', display_name: '管理可见员工' }, form_schema: [], answers: {}, management_tabs: tabs, default_active_tab: 'management-comm' })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    const panel = wrapper.getComponent({ name: 'ProjectMemberListPanel' })
    expect(panel.findAll('.ui-table__sort-label').slice(0, 5).map(item => item.text())).toEqual(['姓名', '年度绩效', '价值贡献', '岗级', '360° 评估率'])
    expect(panel.findAll('.performance-rating-tag').map(item => item.text())).toEqual(['3星+', 'A'])
    panel.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('row-click', member)
    await flushPromises()
    expect(mockedApi.memberDetail).toHaveBeenCalledWith(3, 'E1', 71, '')
    expect(document.body.textContent).toContain('沟通已提交内容')
    expect(document.body.querySelector('.performance-review-evaluation-drawer__opening')?.textContent).toBe('本次绩效结果已由 实际开通人 在 2026-02-06 11:30（GMT+8） 开通。')
    expect(document.body.querySelector('.performance-drawer__mask')).toBeNull()
    expect(document.body.querySelector('.performance-review-completion-notice__edit')).toBeNull()
    const drawerTabs = Array.from(document.body.querySelectorAll('.performance-drawer .line-tab'))
    ;(drawerTabs[1] as HTMLButtonElement).click()
    await flushPromises()
    expect(document.body.textContent).toContain('上级已提交内容')
    expect(replace).toHaveBeenLastCalledWith({ query: expect.objectContaining({ rootReviewId: '71', member_project_id: '3', activeTab: 'management-final' }) })
    Object.assign(routeQuery, { cycle_id: '1', rootReviewId: '71', member_project_id: '3', employee_no: 'E1', activeTab: 'management-final' })
    ;(document.body.querySelector('.performance-drawer__outside') as HTMLElement).click()
    await flushPromises()
    expect(replace).toHaveBeenLastCalledWith({ query: { cycle_id: '1', management_role: 'project_admin', tab: 'members' } })
    wrapper.unmount()
    route.query = reactive(routeQuery)
    const reopened = mountView()
    await flushPromises()
    expect(mockedApi.memberDetail).toHaveBeenLastCalledWith(3, 'E1', 71, 'management-final')
    expect(document.body.textContent).toContain('上级已提交内容')
    expect(document.body.querySelector('.performance-drawer__panel')).not.toBeNull()
    reopened.unmount()
  })

  it('keeps the main matrix tab active when the matrix opens a member drawer', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.memberDetail).mockResolvedValue({ task_id: 41, task_kind: 'result_communication', entry_mode: 'template_task', node_name: '绩效沟通', editable: false, submit_allowed: false, person: { employee_no: 'E1', display_name: '管理可见员工' }, form_schema: [], answers: {}, reference_tabs: [], management_tabs: [] })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[2].trigger('click')
    await flushPromises()
    const matrix = wrapper.getComponent({ name: 'ProjectPerformanceMatrix' })
    matrix.vm.$emit('open-member', { project_id: 3, employee_no: 'E1', root_review_id: 71, can_view_detail: true })
    await flushPromises()
    expect(mockedApi.memberDetail).toHaveBeenCalledWith(3, 'E1', 71, '')
    expect(replace).toHaveBeenLastCalledWith({ query: expect.objectContaining({ rootReviewId: '71', member_project_id: '3' }) })
    expect(document.body.querySelector('.performance-drawer__panel')).not.toBeNull()
    expect(mockedApi.memberDetail).toHaveBeenCalledTimes(1)
    ;(document.body.querySelector('.performance-drawer__outside') as HTMLElement).click()
    await flushPromises()
    matrix.vm.$emit('open-member', { project_id: 3, employee_no: 'E1', root_review_id: 71, can_view_detail: true })
    await flushPromises()
    expect(mockedApi.memberDetail).toHaveBeenCalledTimes(2)
    matrix.vm.$emit('open-member', { project_id: 3, employee_no: 'E1', root_review_id: 72, can_view_detail: true })
    await flushPromises()
    expect(mockedApi.memberDetail).toHaveBeenCalledTimes(3)
    expect(mockedApi.memberDetail).toHaveBeenLastCalledWith(3, 'E1', 72, '')
    const activeTab = wrapper.findAll('.line-tab').find(tab => tab.classes().includes('active'))
    expect(activeTab?.text()).toBe('矩阵分析')
    expect(wrapper.findComponent({ name: 'ProjectPerformanceMatrix' }).exists()).toBe(true)
    wrapper.unmount()
  })

  it('restores the main tab to 成员列表 for a shared deep link without an origin tab', async () => {
    Object.assign(routeQuery, { cycle_id: '1', rootReviewId: '71', member_project_id: '3', employee_no: 'E1' })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.memberDetail).mockResolvedValue({ task_id: 41, task_kind: 'result_communication', entry_mode: 'template_task', node_name: '绩效沟通', editable: false, submit_allowed: false, person: { employee_no: 'E1', display_name: '管理可见员工' }, form_schema: [], answers: {}, reference_tabs: [], management_tabs: [] })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.line-tab').find(tab => tab.classes().includes('active'))?.text()).toBe('成员列表')
    expect(mockedApi.memberDetail).toHaveBeenCalledWith(3, 'E1', 71, '')
    wrapper.unmount()
  })

  it('does not open member details without the server-provided capability', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    wrapper.getComponent({ name: 'ProjectMemberListPanel' }).vm.$emit('select-member', { employee_no: 'E1', task_id: 999 })
    await flushPromises()
    expect(mockedApi.memberDetail).not.toHaveBeenCalled()
    expect(document.body.querySelector('.performance-drawer__panel')).toBeNull()
    wrapper.unmount()
  })

  it('uses the scoped cycle API for an HRBP notice even with a project selected', async () => {
    const notice = 'a'.repeat(64)
    Object.assign(routeQuery, { cycle_id: '1', tab: 'members', management_role: 'hrbp', project_id: '3', notice })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    expect(mockedApi.cycleMembers).toHaveBeenCalledWith(1, undefined, 1, 50, undefined, undefined, undefined, undefined, 'hrbp', notice)
    const panel = wrapper.getComponent(ProjectMemberListPanel)
    expect(panel.findComponent({ name: 'PerformanceMemberExportMenu' }).exists()).toBe(false)
    await panel.findAll('button').find(button => button.text() === '清除通知筛选')!.trigger('click')
    expect(replace).toHaveBeenLastCalledWith({ query: { cycle_id: '1', tab: 'members', management_role: 'hrbp', project_id: '3' } })
    wrapper.unmount()
  })

  it('keeps member headers when the member list is empty', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.cycleMembers).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()

    expect(wrapper.findAll('.ui-table__sort-label').map(item => item.text())).toEqual(['姓名', '绩效评级', '360° 评估率', '岗级', '直属上级', '序列', '入职日期', '所属部门'])
    expect(wrapper.text()).toContain('暂无成员')
    expect(wrapper.findAll('.member-name')).toHaveLength(0)
  })

  it('uses the original member drawer for report drilldown without reloading report providers', async () => {
    const statistics = vi.spyOn(projectManagementApi, 'levelStatistics').mockResolvedValue({ source: 'api', dimension: 'department', rowLabel: '部门', showSummary: true, totalParticipants: 0, ratings: [], distribution: {}, departments: [] })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.memberDetail).mockResolvedValue({ task_id: 41, task_kind: 'evaluation', entry_mode: 'template_task', node_name: '终评', editable: false, submit_allowed: false, person: { employee_no: 'E1', display_name: '报表人员' }, form_schema: [], answers: {}, reference_tabs: [] })
    const wrapper = mountView()
    try {
      await flushPromises(); await wrapper.findAll('.line-tab')[3].trigger('click'); await vi.dynamicImportSettled(); await flushPromises()
      const report = wrapper.getComponent({ name: 'ProjectStatisticsReportPanel' })
      const provider = report.props('provider')
      report.vm.$emit('open-member', { project_id: 3, employee_no: 'E1', root_review_id: 71, can_view_detail: true })
      await flushPromises()
      expect(mockedApi.memberDetail).toHaveBeenCalledWith(3, 'E1', 71, '')
      expect(wrapper.getComponent({ name: 'ProjectStatisticsReportPanel' }).props('provider')).toBe(provider)
      expect(wrapper.getComponent({ name: 'PerformanceReviewEvaluationDrawer' }).props('modelValue')).toBe(true)
    } finally { wrapper.unmount(); statistics.mockRestore() }
  })

  it('inherits analysis filters in matrix and report drilldown and shares columns within the same scope', async () => {
    Object.assign(routeQuery, { cycle_id: '1', management_role: 'project_admin', tab: 'members' })
    const filters: PerformanceMemberFilters = { logic: 'or', conditions: [{ key: 'department', op: 'in', values: ['org:平台部'] }, { key: 'hrbp', op: 'in', values: ['E3'] }] }
    const query = { keyword: undefined, page: 1, pageSize: 50, sortBy: 'name', sortOrder: 'asc' }
    const scope = { management_role: 'project_admin' }
    const member: ProjectMember = { id: 41, employee_no: 'E1', display_name: '实际明细', project_id: 3, root_review_id: 71, avatar_url: null, rating: null, rating_tone: null, completion: null, job_family: null, job_category: null, job_sequence: null, position_level: null, hire_date: null, department: '平台部', employee_type: null, employment_status: '在职', ratings: { 'rating:final': { label: 'B' }, 'rating:values': { label: 'M' } }, column_values: { department: '平台部' } }
    const columns = [{ key: 'name', label: '姓名' }, { key: 'rating:final', label: '价值贡献' }, { key: 'rating:values', label: '价值观' }, { key: 'department', label: '所属部门' }]
    const page: ProjectMemberPage = { items: [member], total: 1, page: 1, page_size: 50, columns, allowed_column_keys: columns.map(column => column.key), default_column_keys: ['name', 'rating:final', 'rating:values'], locked_column_keys: ['name'], sort_keys: ['name'] }
    let resolveMatrixPeople!: (value: ProjectMemberPage) => void
    let rejectReportPeople!: (reason: Error) => void
    const matrixPeople = vi.spyOn(projectManagementApi, 'managementMatrixPeople').mockResolvedValue(page).mockImplementationOnce(() => new Promise(resolve => { resolveMatrixPeople = resolve }))
    const reportPeople = vi.spyOn(projectManagementApi, 'reportPeople').mockResolvedValue(page).mockImplementationOnce(() => new Promise((_, reject) => { rejectReportPeople = reject }))
    const statistics = vi.spyOn(projectManagementApi, 'levelStatistics').mockResolvedValue({ source: 'api', dimension: 'department', rowLabel: '部门', showSummary: true, totalParticipants: 1, ratings: [{ key: 'B', label: 'B', color: null }], distribution: { B: 1 }, departments: [] })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.managementMatrix).mockResolvedValue({ source: 'template_final_result', dimension: 'rating', display_modes: ['name', 'count'], total: 1, completed_count: 1, pending_count: 0, ratings: [{ key: 'B', label: 'B', color: null }], pending_rows: [], completed_rows: [{ level: 'P5', total: 1, cells: { B: { count: 1, people: [{ employee_no: 'E1', display_name: '格内简表', employment_status: '在职' }] } } }] })
    const wrapper = mountView()
    try {
      await flushPromises()
      wrapper.getComponent(ProjectMemberListPanel).vm.$emit('update:filters', filters)
      await wrapper.findAll('.line-tab')[2].trigger('click')
      await vi.dynamicImportSettled()
      await flushPromises()
      const matrix = wrapper.getComponent({ name: 'ProjectPerformanceMatrix' })
      matrix.findAllComponents({ name: 'PerformanceSearchSelect' }).find(select => select.element.closest('.matrix-display-select'))!.vm.$emit('update:modelValue', 'count')
      await matrix.vm.$nextTick()
      await matrix.get('button[aria-label="查看P5B1人"]').trigger('click')
      await flushPromises()
      const selection = { level: 'P5', ratingKey: 'B', bu: null }
      expect(matrixPeople).toHaveBeenCalledWith(1, selection, query, scope, filters)
      expect(mockedApi.members).not.toHaveBeenCalled()
      const dialog = matrix.getComponent({ name: 'MatrixPeopleDialog' })
      expect(dialog.text()).toContain('人员列表')
      expect(dialog.get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载人员列表')
      expect(dialog.find('thead').exists()).toBe(false)
      expect(dialog.find('input[aria-label="搜索成员"]').exists()).toBe(false)
      resolveMatrixPeople(page)
      await flushPromises()
      expect(dialog.find('[role="progressbar"]').exists()).toBe(false)
      expect(dialog.findAll('thead th').map(cell => cell.text())).toEqual(['姓名', '价值贡献', '价值观'])
      expect(dialog.find('.filter-button').exists()).toBe(false)
      const search = dialog.get('input[aria-label="搜索成员"]')
      await search.trigger('focus')
      expect(search.attributes('aria-expanded')).toBe('false')
      await search.setValue('格内')
      const candidate = () => document.querySelector<HTMLButtonElement>('[aria-label="搜索成员选项"] [role="option"]')
      await vi.waitFor(() => expect(candidate()?.textContent).toContain('格内简表'))
      expect(matrixPeople).toHaveBeenCalledTimes(1)
      candidate()!.click()
      await flushPromises()
      expect(matrixPeople).toHaveBeenLastCalledWith(1, selection, { ...query, employeeNo: 'E1' }, scope, filters)
      expect(dialog.findAll('tbody td').map(cell => cell.text())).toEqual(['实际明细', 'B', 'M'])
      await dialog.get('.performance-table-summary__columns').trigger('click')
      dialog.getComponent({ name: 'ProjectMemberColumnDrawer' }).vm.$emit('confirm', [...page.default_column_keys!, 'department'])
      await dialog.vm.$nextTick()
      await dialog.get('.full-screen-modal-header-back').trigger('click')
      await wrapper.findAll('.line-tab')[3].trigger('click')
      await vi.dynamicImportSettled()
      await flushPromises()
      const report = wrapper.getComponent({ name: 'ProjectStatisticsReportPanel' })
      report.getComponent({ name: 'ProjectReportDistribution' }).vm.$emit('people', { dimension: 'department', rowLabel: '汇总', ratingKey: 'B', ratingLabel: 'B', count: 1 })
      await flushPromises()
      expect(reportPeople).toHaveBeenCalledOnce()
      expect(reportPeople).toHaveBeenCalledWith(1, expect.objectContaining({ type: 'statistics', dimension: 'department', ratingKey: 'B' }), query, scope, filters)
      const reportDialog = report.getComponent({ name: 'MatrixPeopleDialog' })
      expect(reportDialog.text()).toContain('人员列表')
      expect(reportDialog.get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载人员列表')
      expect(reportDialog.find('thead').exists()).toBe(false)
      rejectReportPeople(new Error('list unavailable'))
      await flushPromises()
      expect(reportDialog.find('[role="progressbar"]').exists()).toBe(false)
      expect(reportDialog.find('thead').exists()).toBe(false)
      await reportDialog.get('[role="alert"] button').trigger('click')
      await flushPromises()
      expect(reportPeople).toHaveBeenCalledTimes(2)
      expect(reportDialog.find('input[aria-label="搜索成员"]').exists()).toBe(true)
      expect(reportDialog.findAll('thead th').map(cell => cell.text())).toEqual(['姓名', '价值贡献', '价值观', '所属部门'])
      expect(reportDialog.find('.filter-button').exists()).toBe(false)
      expect(reportDialog.findAll('tbody td').map(cell => cell.text())).toEqual(['实际明细', 'B', 'M', '平台部'])
      await reportDialog.get('input[aria-label="搜索成员"]').setValue('E1')
      const reportSelection = expect.objectContaining({ type: 'statistics', dimension: 'department', ratingKey: 'B' })
      await vi.waitFor(() => expect(reportPeople).toHaveBeenLastCalledWith(1, reportSelection, { keyword: 'E1', page: 1, pageSize: 50, candidatesOnly: true }, scope, filters))
      await vi.waitFor(() => expect(candidate()?.textContent).toContain('实际明细'))
      candidate()!.click()
      await vi.waitFor(() => expect(reportPeople).toHaveBeenLastCalledWith(1, reportSelection, { ...query, employeeNo: 'E1' }, scope, filters))
      await report.get('.full-screen-modal-header-back').trigger('click')
      await wrapper.findAll('.review-node')[1].trigger('click')
      await flushPromises()
      await wrapper.findAll('.line-tab')[3].trigger('click')
      await flushPromises()
      expect(wrapper.getComponent({ name: 'ProjectStatisticsReportPanel' }).props('peopleColumnKeys')).toBeNull()
    } finally { wrapper.unmount(); statistics.mockRestore(); matrixPeople.mockRestore(); reportPeople.mockRestore() }
  })

  it('opens the statistics report with the current cycle and the statistics API', async () => {
    const statistics = vi.spyOn(projectManagementApi, 'levelStatistics').mockResolvedValue({ source: 'api', dimension: 'department', rowLabel: '部门', showSummary: true, totalParticipants: 0, ratings: [], distribution: {}, departments: [] })
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.line-tab')[3].trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    const report = wrapper.findComponent({ name: 'ProjectStatisticsReportPanel' })
    expect(report.props('cycleId')).toBe(1)
    expect(report.props('cycleName')).toBe('2026上半年')
    expect(report.props('preserveFilterHeight')).toBe(true)
    expect(wrapper.text()).not.toContain('模拟数据')
    expect(wrapper.findAll('[data-report-section]')).toHaveLength(9)
    expect(statistics).toHaveBeenCalledWith(1, 'department', { management_role: 'project_admin' }, undefined)
    expect(mockedApi.members).not.toHaveBeenCalled()
    expect(mockedApi.overview).toHaveBeenCalledTimes(2)
    await wrapper.findAll('.line-tab')[2].trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ProjectPerformanceMatrix' }).exists()).toBe(true)
    expect(mockedApi.managementMatrix).toHaveBeenCalledWith(1, { management_role: 'project_admin' })
    expect(wrapper.text()).not.toContain('待完成评估')
    expect(wrapper.text()).toContain('已完成评估')
    wrapper.unmount()
    statistics.mockRestore()
  })

  it('hides zero-person rows in all five statistics detail sections, including nested departments and teams', async () => {
    const statistics = vi.spyOn(projectManagementApi, 'levelStatistics').mockImplementation(async (_cycleId, dimension = 'department') => ({
      source: 'api', dimension, rowLabel: '分类', showSummary: true, totalParticipants: 3,
      ratings: [{ key: 'B', label: 'B', color: null }], distribution: { B: 1 }, departments: [
        { id: `${dimension}:empty`, name: '零人分类', counts: { B: 0 } },
        { id: `${dimension}:missing`, name: '--', counts: { B: 1 }, children: [
          { id: `${dimension}:child`, name: '有结果下级', counts: { B: 1 } },
          { id: `${dimension}:empty-child`, name: '零人数下级', counts: { B: 0 } },
        ] },
      ],
    }))
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    try {
      await flushPromises()
      await wrapper.findAll('.line-tab')[3].trigger('click')
      await vi.dynamicImportSettled()
      await flushPromises()
      for (const dimension of ['sequence', 'level', 'tenure', 'department', 'team']) {
        await wrapper.get(`[data-key="${dimension}"]`).trigger('click')
        await flushPromises()
        const section = wrapper.get(`[data-report-section="${dimension}"]`)
        const names = () => section.findAll('.matrix-department-name').map(cell => cell.text())
        expect(names()).toEqual(['汇总', '--'])
        if (dimension === 'department' || dimension === 'team') {
          await section.get('[aria-label="展开--"]').trigger('click')
          expect(names()).toEqual(['汇总', '--', '有结果下级'])
        }
      }
    } finally { wrapper.unmount(); statistics.mockRestore() }
  })

  it('selects a project menu item and marks it active', async () => {
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    const wrapper = mountView()
    await flushPromises()

    const projectNode = wrapper.findAll('.review-node')[1]
    await projectNode.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.review-node')[1].classes()).toContain('active')
    expect(wrapper.text()).toContain('产品中心项目')
    expect(wrapper.text()).not.toContain('后续迭代中开发')
    expect(mockedApi.overview).toHaveBeenLastCalledWith(1, { management_role: 'project_admin', project_id: 3 }, true)
  })
})


it('routes authorization views to distinct full-screen pages for the selected cycle', async () => {
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
  const wrapper = mountView()
  await flushPromises()
  const buttons = wrapper.findAll('.auth-card .text-button')
  await buttons[0].trigger('click')
  await flushPromises()
  expect(push).toHaveBeenCalledWith({ name: 'PerformanceAuthorizationRecords', query: { cycle_id: '1', management_role: 'project_admin' } })
  await buttons[1].trigger('click')
  await flushPromises()
  expect(push).toHaveBeenCalledWith({ name: 'PerformanceCalibrationAuthorization', query: { cycle_id: '1', management_role: 'project_admin' } })
  wrapper.unmount()
})

it('shows an empty but manageable group in 其他 and opens its scoped dialog without navigating', async () => {
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  route.query = { cycle_id: '1', management_role: 'project_admin', project_id: '3' }
  vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
  vi.mocked(performanceFocusGroupApi.overview).mockResolvedValue(manageableFocusGroups)
  const members = vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 1, employee_nos: [], people: [], total: 0 })
  const wrapper = mountView()
  await flushPromises()
  const panels = wrapper.findAllComponents({ name: 'AuthorizationManagementPanel' })
  expect(panels).toHaveLength(2)
  expect(panels[1].props('title')).toBe('其他')
  expect(performanceFocusGroupApi.overview).toHaveBeenCalledWith(1, { management_role: 'project_admin', project_id: 3 })
  const other = panels[1].get('.auth-card')
  expect(other.text()).toContain('人员组管理')
  await other.get('.text-button').trigger('click')
  await vi.dynamicImportSettled()
  await flushPromises()
  expect(members).toHaveBeenCalledWith(1, 1, expect.any(Object), { management_role: 'project_admin', project_id: 3 })
  expect(push).not.toHaveBeenCalled()
  wrapper.unmount()
  members.mockRestore()
})

it('keeps 其他 hidden after a role switch even when the previous role returns eligible groups', async () => {
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  route.query = { cycle_id: '1', management_role: 'project_admin', project_id: '3' }
  vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
  let resolvePrevious!: (data: PerformanceFocusGroupOverview) => void
  const groups = vi.mocked(performanceFocusGroupApi.overview).mockResolvedValue({ can_show: true, groups: [] })
  groups.mockImplementationOnce(() => new Promise(resolve => { resolvePrevious = resolve }))
  const wrapper = mountView()
  await flushPromises()
  expect(groups).toHaveBeenCalledWith(1, { management_role: 'project_admin', project_id: 3 })
  route.query = { cycle_id: '1', management_role: 'hrbp' }
  await flushPromises()
  expect(groups).toHaveBeenLastCalledWith(1, { management_role: 'hrbp' })
  resolvePrevious(manageableFocusGroups)
  await flushPromises()
  expect(wrapper.findAllComponents({ name: 'AuthorizationManagementPanel' })).toHaveLength(1)
  expect(wrapper.text()).not.toContain('人员组管理')
})


describe('authorization workspaces', () => {
  it.each([
    ['authorize-selected', 21, 'authorization'],
    ['transfer-selected', 'transfer-batch', 'transfer'],
  ] as const)('keeps the members page after %s and highlights the record only on click', async (action, recordId, tab) => {
    const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
    pinia = createPinia(); setActivePinia(pinia)
    usePerformanceProjectContextStore().setNavigation(navigationOf(1))
    route.query = { cycle_id: '1', management_role: 'project_admin', tab: 'members' }
    vi.mocked(mockedApi.overview).mockResolvedValue(overviewOf())
    vi.mocked(mockedApi.cycleMembers).mockResolvedValue({ items: [], total: 100, page: 2, page_size: 50, rating_columns: [] })
    const wrapper = mountView()
    try {
      await flushPromises()
      push.mockClear()
      const panel = wrapper.getComponent(ProjectMemberListPanel)
      panel.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('page-change', 2)
      await flushPromises()
      const openDelegation = async () => {
        panel.vm.$emit(action, [{ project_id: 3, employee_no: 'E1', display_name: '员工', task_id: 11, task_map: [] }])
        await vi.dynamicImportSettled()
        await flushPromises()
        return wrapper.getComponent(Dialog)
      }
      const skipped = await openDelegation()
      skipped.vm.$emit('completed', 0, '', undefined, 2)
      await flushPromises()
      expect(push).not.toHaveBeenCalled()
      expect(document.querySelector('.performance-submit-toast__action')).toBeNull()

      const dialog = await openDelegation()
      vi.mocked(mockedApi.cycleMembers).mockClear()
      dialog.vm.$emit('completed', 2, '', recordId, 0)
      await flushPromises()
      expect(wrapper.findComponent(Dialog).exists()).toBe(false)
      expect(wrapper.getComponent(ProjectMemberListPanel).element).toBe(panel.element)
      expect(mockedApi.cycleMembers).toHaveBeenCalledTimes(1)
      expect(mockedApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 2, 50, undefined, undefined, undefined, undefined, 'project_admin')
      expect(push).not.toHaveBeenCalled()
      const toast = document.querySelector('.performance-submit-toast')!
      expect(toast.textContent).toContain('操作成功')
      const button = toast.querySelector<HTMLButtonElement>('button')!
      expect(button.textContent).toBe('查看记录')
      button.click()
      button.click()
      expect(push).toHaveBeenCalledTimes(1)
      expect(push).toHaveBeenCalledWith({ name: 'PerformanceAuthorizationRecords', query: { cycle_id: '1', management_role: 'project_admin', highlight_id: String(recordId), highlight_tab: tab } })

      const partial = await openDelegation()
      partial.vm.$emit('completed', 1, '', recordId, 1)
      await flushPromises()
      expect(document.body.textContent).toContain('已处理 1 个任务，跳过 1 个无原处理人任务')
      const staleButton = Array.from(document.querySelectorAll<HTMLButtonElement>('.performance-submit-toast__action')).at(-1)!
      expect(staleButton.textContent).toBe('查看记录')
      route.query.management_role = 'hrbp'
      staleButton.click()
      expect(push).toHaveBeenCalledTimes(1)
      await flushPromises()
    } finally { wrapper.unmount() }
  })

  it('shows the shared table empty state on both authorization record tabs after loading', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    routeQuery.cycle_id = '1'
    const emptyRecords = { cycle_id: 1, authorization_records: [], transfer_records: [] }
    let finishLoading = () => {}
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockReturnValue(new Promise(resolve => { finishLoading = () => resolve(emptyRecords) }))
    const wrapper = mount(Records)
    const illustration = 'tbody svg.metric-template-empty-illustration'
    try {
      await wrapper.vm.$nextTick()
      const loadingState = wrapper.get('tbody [role="status"], tbody [role="progressbar"]')
      expect(loadingState.attributes('aria-label') ?? loadingState.text()).toContain('正在加载记录')
      expect(wrapper.find(illustration).exists()).toBe(false)
      finishLoading()
      await flushPromises()
      for (const label of ['授权记录', '转交记录']) {
        const tab = wrapper.findAll('[role="tab"]').find(item => item.text() === label)!
        await tab.trigger('click')
        expect(tab.attributes('aria-selected')).toBe('true')
        expect(wrapper.get(illustration).isVisible()).toBe(true)
        expect(wrapper.get('tbody').text()).toBe('暂无记录')
      }
    } finally {
      wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
    }
  })

  it('locates the authorization ID on its page and scrolls the actual highlighted table row', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    routeQuery.cycle_id = '1'; routeQuery.highlight_id = '21'; routeQuery.highlight_tab = 'transfer'
    const rows = Array.from({ length: 12 }, (_, index) => ({ id: String(100 + index), authorization_id: index === 11 ? 21 : 30 + index, initiator: '发起人', authorized_person: `接收人${index}`, status: '已转交', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '2026-11-01T00:00:00Z', can_revoke: false }))
    rows[0].id = '21'
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: [], transfer_records: rows })
    const scroll = vi.fn()
    const previous = HTMLElement.prototype.scrollIntoView
    HTMLElement.prototype.scrollIntoView = scroll
    const wrapper = mount(Records, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('.ui-table__row.is-highlighted').text()).toContain('接收人11')
    expect(wrapper.text()).not.toContain('接收人0')
    expect(scroll).toHaveBeenCalledWith({ block: 'nearest' })
    wrapper.unmount(); records.mockRestore(); HTMLElement.prototype.scrollIntoView = previous
    delete routeQuery.cycle_id; delete routeQuery.highlight_id; delete routeQuery.highlight_tab
  })

  it.each(['authorization', 'transfer'])('changes page size and resets pagination in the %s tab', async tab => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { default: Table } = await import('@/components/performance/PerformanceManagementTable.vue')
    const { default: Pagination } = await import('@/components/ui/UiPagination.vue')
    routeQuery.cycle_id = '1'
    const rows = Array.from({ length: 45 }, (_, index) => ({ id: String(index + 1), initiator: '发起人', authorized_person: `接收人${index}`, status: '已授权', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '', can_revoke: false }))
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: rows, transfer_records: rows })
    const wrapper = mount(Records)
    try {
      await flushPromises()
      if (tab === 'transfer') await wrapper.findAll('[role="tab"]')[1].trigger('click')
      const table = wrapper.getComponent(Table)
      expect(table.props('scrollMode')).toBe('inner')
      expect(table.props('fitAvailableHeight')).toBe(true)
      expect(wrapper.findAll('tbody tr')).toHaveLength(10)
      expect(wrapper.find('tbody svg.metric-template-empty-illustration').exists()).toBe(false)
      wrapper.getComponent(Pagination).vm.$emit('page-change', 4)
      await flushPromises()
      wrapper.getComponent(Pagination).vm.$emit('page-size-change', 20)
      await flushPromises()
      expect(table.props('pageSize')).toBe(20)
      expect(table.props('page')).toBe(1)
      expect(wrapper.findAll('tbody tr')).toHaveLength(20)
      wrapper.getComponent(Pagination).vm.$emit('page-change', 3)
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(5)
      expect(wrapper.text()).toContain('接收人44')
      await wrapper.findAll('[role="tab"]')[tab === 'transfer' ? 0 : 1].trigger('click')
      expect(table.props('page')).toBe(1)
      expect(table.props('pageSize')).toBe(20)
    } finally {
      wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
    }
  })

  it('keeps the highlighted authorization visible after page-size changes', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { default: Table } = await import('@/components/performance/PerformanceManagementTable.vue')
    const { default: Pagination } = await import('@/components/ui/UiPagination.vue')
    routeQuery.cycle_id = '1'; routeQuery.highlight_id = '99'; routeQuery.highlight_tab = 'authorization'
    const rows = Array.from({ length: 45 }, (_, index) => ({ id: `audit-${index}`, authorization_id: index === 34 ? 99 : index + 100, initiator: '发起人', authorized_person: `接收人${index}`, status: '已授权', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '', can_revoke: false }))
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: rows, transfer_records: [] })
    const wrapper = mount(Records)
    try {
      await flushPromises()
      expect(wrapper.getComponent(Table).props('page')).toBe(4)
      wrapper.getComponent(Pagination).vm.$emit('page-size-change', 20)
      await flushPromises()
      expect(wrapper.getComponent(Table).props('page')).toBe(2)
      expect(wrapper.get('.is-highlighted').text()).toContain('接收人34')
      wrapper.getComponent(Pagination).vm.$emit('page-size-change', 100)
      await flushPromises()
      expect(wrapper.getComponent(Table).props('page')).toBe(1)
      expect(wrapper.findAll('tbody tr')).toHaveLength(45)
      expect(wrapper.get('.is-highlighted').text()).toContain('接收人34')
    } finally {
      wrapper.unmount(); records.mockRestore()
      delete routeQuery.cycle_id; delete routeQuery.highlight_id; delete routeQuery.highlight_tab
    }
  })

  it('splits delegation candidate requests into at most 200 distinct task IDs', async () => {
    const { api } = await import('@/api/client')
    const post = vi.spyOn(api, 'post').mockImplementation(async (_url, body: any) => ({ data: body.task_ids.map((task_id: number) => ({ project_id: 3, task_id, candidates: [] })) }))
    const result = await projectManagementApi.delegationCandidatesBatch(3, [...Array.from({ length: 201 }, (_, index) => index + 1), 1])
    expect(post).toHaveBeenCalledTimes(2)
    expect(post.mock.calls[0][1]).toEqual({ project_id: 3, task_ids: Array.from({ length: 200 }, (_, index) => index + 1) })
    expect(post.mock.calls[1][1]).toEqual({ project_id: 3, task_ids: [201] })
    expect(result).toHaveLength(201)
    post.mockClear()
    expect(await projectManagementApi.delegationCandidatesBatch(3, [])).toEqual([])
    expect(post).not.toHaveBeenCalled()
    post.mockRestore()
  })

  it('reads scoped authorization rows and revokes through the real API contract', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    routeQuery.cycle_id = '1'
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: [{ id: '1', project_id: 3, task_id: 11, authorization_id: 21, initiator: '发起人', authorized_person: '被授权人', status: '已授权', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '2026-11-01T00:00:00Z', can_revoke: true }], transfer_records: [] })
    const revoking = vi.spyOn(projectManagementApi, 'revokeTaskAuthorization').mockResolvedValue(undefined)
    const wrapper = mount(Records)
    await flushPromises()
    expect(records).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('被授权人')
    await wrapper.get('.text-action').trigger('click'); await flushPromises()
    expect(document.querySelector('.performance-confirm-dialog')).not.toBeNull()
    expect(revoking).not.toHaveBeenCalled()
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click(); await flushPromises()
    expect(revoking).toHaveBeenCalledWith(3, 11, 21)
    expect(wrapper.text()).toContain('已保存和提交内容保留')
    wrapper.unmount(); records.mockRestore(); revoking.mockRestore(); delete routeQuery.cycle_id
  })

  it('shows one batch row per tab and opens reviewee details on hover or focus', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    routeQuery.cycle_id = '1'; routeQuery.highlight_id = 'authorization-batch'; routeQuery.highlight_tab = 'authorization'
    const batch = { id: 'authorization-batch', batch_id: 'authorization-batch', initiator: '发起人', authorized_person: '接收人', status: '已授权', stages: ['上级评估'], reviewees: ['员工一', '员工二'], submitted_at: '', can_revoke: true }
    const transfer = { ...batch, id: 'transfer-batch', batch_id: 'transfer-batch', status: '已转交', reviewees: ['员工三', '员工四', '员工五'], can_revoke: false }
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: [batch], transfer_records: [transfer] })
    const wrapper = mount(Records, { attachTo: document.body })
    const tooltip = () => document.querySelector<HTMLElement>('.authorization-reviewees-tooltip')
    try {
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody tr.is-highlighted').text()).toContain('员工一')
      const count = wrapper.get('button[aria-label="查看其余 1 位被评估人"]')
      expect(count.text().replace(/\s/g, '')).toBe('+1')
      expect(wrapper.text()).not.toContain('员工二')
      await count.trigger('mouseenter')
      expect(tooltip()?.getAttribute('role')).toBe('tooltip')
      expect(count.attributes('aria-describedby')).toBe(tooltip()?.id)
      expect(Array.from(tooltip()!.querySelectorAll('li'), item => item.textContent)).toEqual(batch.reviewees)
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); await flushPromises()
      expect(tooltip()).toBeNull()
      await count.trigger('focus')
      expect(tooltip()?.textContent).toContain('员工二')
      await count.trigger('blur')
      expect(tooltip()).toBeNull()
      await wrapper.findAll('[role="tab"]')[1].trigger('click')
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      const transferCount = wrapper.get('button[aria-label="查看其余 2 位被评估人"]')
      expect(transferCount.text().replace(/\s/g, '')).toBe('+2')
      await transferCount.trigger('mouseenter')
      expect(Array.from(tooltip()!.querySelectorAll('li'), item => item.textContent)).toEqual(transfer.reviewees)
      expect(records).toHaveBeenCalledTimes(1)
      expect(wrapper.find('.text-action').exists()).toBe(false)
    } finally {
      wrapper.unmount(); records.mockRestore()
      delete routeQuery.cycle_id; delete routeQuery.highlight_id; delete routeQuery.highlight_tab
    }
  })

  it('revokes a batch with one DELETE and refreshes the same row without an action', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { api } = await import('@/api/client')
    routeQuery.cycle_id = '1'
    const batch = { id: 'authorization-batch', batch_id: 'authorization-batch', initiator: '发起人', authorized_person: '被授权人', status: '已授权', stages: ['上级评估'], reviewees: ['员工一', '员工二'], submitted_at: '', can_revoke: true }
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords')
      .mockResolvedValueOnce({ cycle_id: 1, authorization_records: [batch], transfer_records: [] })
      .mockResolvedValueOnce({ cycle_id: 1, authorization_records: [{ ...batch, status: '已撤销', can_revoke: false }], transfer_records: [] })
    const deleting = vi.spyOn(api, 'delete').mockResolvedValue({ data: { id: batch.id, status: 'REVOKED' } })
    const wrapper = mount(Records, { attachTo: document.body })
    try {
      await flushPromises()
      await wrapper.get('.text-action').trigger('click'); await flushPromises()
      const dialog = document.querySelector('[role="alertdialog"]')!
      expect(dialog.querySelector('.performance-confirm-dialog__title')?.textContent?.trim()).toBe('确定撤销授权吗?')
      expect(dialog.textContent).toContain('整批撤销，涉及 2 位被评估人')
      expect(dialog.textContent).toContain('原评估人（如有）仍需完成此项评估任务')
      expect(dialog.textContent).toContain('已保存和提交内容保留')
      expect(dialog.classList.contains('performance-confirm-dialog--primary')).toBe(false)
      const keep = dialog.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--cancel')!
      expect(keep.textContent).toBe('保留')
      keep.click(); await flushPromises()
      expect(document.querySelector('[role="alertdialog"]')).toBeNull()
      expect(deleting).not.toHaveBeenCalled()
      await wrapper.get('.text-action').trigger('click'); await flushPromises()
      const revoke = document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!
      expect(revoke.textContent).toBe('撤销')
      revoke.click()
      await flushPromises()
      expect(deleting).toHaveBeenCalledTimes(1)
      expect(deleting).toHaveBeenCalledWith('/performance/project-management/authorization-records/authorization-batch', { params: { cycle_id: 1 } })
      expect(records).toHaveBeenCalledTimes(2)
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody tr').text()).toContain('已撤销')
      expect(wrapper.get('button[aria-label="查看其余 1 位被评估人"]').text().replace(/\s/g, '')).toBe('+1')
      expect(wrapper.find('.text-action').exists()).toBe(false)
    } finally { wrapper.unmount(); records.mockRestore(); deleting.mockRestore(); delete routeQuery.cycle_id }
  })

  it('filters authorization records and reflects the active field count', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { default: PersonFilter } = await import('@/components/performance/PerformancePersonFilterSelect.vue')
    const { default: FilterActions } = await import('@/components/performance/PerformanceFilterActions.vue')
    const { default: SearchSelect } = await import('@/components/performance/PerformanceSearchSelect.vue')
    routeQuery.cycle_id = '1'
    const rows = [{ id: '1', initiator: '发起人', authorized_person: '被授权人', status: '已授权', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '', can_revoke: false }]
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: rows, transfer_records: [] })
    const wrapper = mount(Records, { attachTo: document.body })
    try {
      await flushPromises()
      expect(records).toHaveBeenCalledWith(1)
      records.mockResolvedValueOnce({ cycle_id: 1, authorization_records: [], transfer_records: [] })
      await wrapper.findAll('button').find(button => button.text().includes('筛选'))!.trigger('click')
      await flushPromises()
      wrapper.findAllComponents(PersonFilter)[0].vm.$emit('update:modelValue', [{ value: 'E1', label: '员工一', subLabel: '研发部' }])
      await flushPromises()
      wrapper.getComponent(FilterActions).vm.$emit('confirm')
      await flushPromises()
      expect(records).toHaveBeenLastCalledWith(1, { from_ids: ['E1'] })
      expect(wrapper.find('tbody svg.metric-template-empty-illustration').exists()).toBe(true)
      expect(wrapper.get('tbody').text()).toBe('暂无记录')
      expect(wrapper.findAll('button').find(button => button.text().includes('筛选'))!.text()).toContain('筛选 (1)')
      await wrapper.findAll('button').find(button => button.text().includes('筛选'))!.trigger('click')
      await flushPromises()
      wrapper.getComponent(FilterActions).vm.$emit('clear')
      await flushPromises()
      expect(records).toHaveBeenLastCalledWith(1)
      expect(wrapper.findAll('button').find(button => button.text().includes('筛选'))!.text()).not.toContain('筛选 (1)')
      wrapper.findAllComponents(SearchSelect).at(-1)!.vm.$emit('update:modelValue', 'revoked')
      await flushPromises()
      wrapper.getComponent(FilterActions).vm.$emit('confirm')
      await flushPromises()
      expect(records).toHaveBeenLastCalledWith(1, { status: 'revoked' })
      await wrapper.findAll('[role="tab"]')[1].trigger('click')
      await flushPromises()
      expect(records).toHaveBeenLastCalledWith(1)
    } finally {
      wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
    }
  })

  it('uses the transfer-specific recipient label in the filter popover', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { default: FilterActions } = await import('@/components/performance/PerformanceFilterActions.vue')
    const { default: FormItem } = await import('@/components/performance/PerformanceFormItem.vue')
    routeQuery.cycle_id = '1'
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: [], transfer_records: [] })
    const wrapper = mount(Records, { attachTo: document.body })
    const labels = () => wrapper.findAllComponents(FormItem).map(item => item.props('label'))
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text().includes('筛选'))!.trigger('click')
      await flushPromises()
      expect(labels()).toEqual(['发起人', '被授权人', '被评估人', '状态'])
      wrapper.getComponent(FilterActions).vm.$emit('cancel')
      await flushPromises()
      await wrapper.findAll('[role="tab"]')[1].trigger('click')
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text().includes('筛选'))!.trigger('click')
      await flushPromises()
      expect(labels()).toEqual(['发起人', '被转交人', '被评估人', '状态'])
    } finally {
      wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
    }
  })

  it('uses transfer column labels and pins initiator and action columns in both tabs', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    const { default: Table } = await import('@/components/performance/PerformanceManagementTable.vue')
    routeQuery.cycle_id = '1'
    const rows = [{ id: '1', initiator: '发起人', authorized_person: '接收人', status: '已授权', stages: ['上级评估'], reviewees: ['员工一'], submitted_at: '', can_revoke: false }]
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockResolvedValue({ cycle_id: 1, authorization_records: rows, transfer_records: rows })
    const wrapper = mount(Records)
    const table = wrapper.getComponent(Table)
    const readColumns = () => table.props('columns') as Array<{ key: string; label: string; fixed?: string }>
    try {
      await flushPromises()
      expect(readColumns().find(column => column.key === 'initiator')?.fixed).toBe('left')
      expect(readColumns().find(column => column.key === 'action')?.fixed).toBe('right')
      expect(readColumns().find(column => column.key === 'authorized_person')?.label).toBe('被授权人')
      expect(readColumns().find(column => column.key === 'stages')?.label).toBe('授权环节')
      expect(readColumns().find(column => column.key === 'submitted_at')?.label).toBe('授权提交时间')
      expect(table.get('thead th:first-child').classes()).toContain('is-fixed-left')
      expect(table.get('thead th:last-child').classes()).toContain('is-fixed-right')
      await wrapper.findAll('[role="tab"]')[1].trigger('click')
      await flushPromises()
      expect(readColumns().find(column => column.key === 'authorized_person')?.label).toBe('被转交人')
      expect(readColumns().find(column => column.key === 'stages')?.label).toBe('转交环节')
      expect(readColumns().find(column => column.key === 'submitted_at')?.label).toBe('转交提交时间')
      expect(readColumns().find(column => column.key === 'initiator')?.fixed).toBe('left')
      expect(readColumns().find(column => column.key === 'action')?.fixed).toBe('right')
      expect(table.get('thead th:first-child').classes()).toContain('is-fixed-left')
      expect(table.get('thead th:last-child').classes()).toContain('is-fixed-right')
    } finally {
      wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
    }
  })

  it('shows authorization read failure rather than stale or fabricated rows', async () => {
    const { default: Records } = await import('./ProjectAuthorizationRecords.vue')
    routeQuery.cycle_id = '1'
    const records = vi.spyOn(projectManagementApi, 'authorizationRecords').mockRejectedValue(new Error('denied'))
    const wrapper = mount(Records)
    await flushPromises()
    expect(wrapper.get('tbody [role="alert"]').text()).toBe('授权记录加载失败，请稍后重试')
    expect(wrapper.find('tbody svg.metric-template-empty-illustration').exists()).toBe(false)
    expect(wrapper.findAll('.text-action')).toHaveLength(0)
    wrapper.unmount(); records.mockRestore(); delete routeQuery.cycle_id
  })
})


it('filters calibration authorizations by employee number without conflating duplicate names', async () => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const row = { id: 'first', project_id: 3, task_ids: [], authorizations: [], calibrator: '同名校准人', calibrator_employee_no: 'E001', status: '待校准', scope: '仅甲范围', authorized_count: 0, unauthorized_count: 0, allow_authorize: false, can_authorize: false, can_revoke: false, distribution_rule: null, authorized_by: null, authorized_at: null }
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '2026上半年', items: [row, { ...row, id: 'second', calibrator_employee_no: 'E002', scope: '仅乙范围' }] })
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } })
  try {
    await flushPromises()
    const input = wrapper.get('input[aria-label="搜索成员"]')
    await input.trigger('focus')
    expect(input.attributes('aria-expanded')).toBe('false')
    await input.setValue('同名')
    const candidates = () => [...document.querySelectorAll<HTMLButtonElement>('[aria-label="搜索成员选项"] [role="option"]')]
    await vi.waitFor(() => expect(candidates()).toHaveLength(2))
    candidates().find(candidate => candidate.textContent?.includes('E002'))!.click()
    await flushPromises()
    expect(wrapper.find('tbody').text()).toContain('仅乙范围')
    expect(wrapper.find('tbody').text()).not.toContain('仅甲范围')
    await wrapper.get('[aria-label="搜索成员清空已选"]').trigger('click')
    expect(wrapper.find('tbody').text()).toContain('仅甲范围')
    expect(loaded).toHaveBeenCalledTimes(1)
  } finally { wrapper.unmount(); loaded.mockRestore(); delete routeQuery.cycle_id }
})

it('keeps calibration rows readable while both unauthorized operations stay disabled', async () => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '2026上半年', items: [{ id: 'cal:1', project_id: 3, task_ids: [11], authorizations: [{ id: 21, task_id: 11, recipient: '接收人' }], calibrator: '校准人', status: '待校准', scope: '全部下级', authorized_count: 1, unauthorized_count: 0, allow_authorize: true, can_authorize: false, can_revoke: false, distribution_rule: null, authorized_by: '原授权人', authorized_at: null }] })
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([])
  const revoking = vi.spyOn(projectManagementApi, 'revokeTaskAuthorization').mockResolvedValue(undefined)
  const wrapper = mount(Calibration, { global: { plugins: [pinia] } })
  await flushPromises()
  expect(loaded).toHaveBeenCalledWith(1)
  expect(wrapper.text()).toContain('校准人')
  const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
  expect(table.get('thead th:first-child').classes()).toContain('is-fixed-left')
  expect(table.get('tbody td:first-child').classes()).toContain('is-fixed-left')
  expect(table.get('thead th:last-child').classes()).toContain('is-fixed-right')
  expect(table.get('tbody td:last-child').classes()).toContain('is-fixed-right')
  expect(table.get('thead th:last-child').attributes('style')).toContain('right: 0px')
  expect(table.get('tbody td:last-child').attributes('style')).toContain('right: 0px')
  const actions = wrapper.findAll('.actions button')
  expect(actions.map(action => action.text())).toEqual(['协助授权', '撤销授权'])
  expect(actions.every(action => (action.element as HTMLButtonElement).disabled)).toBe(true)
  for (const action of actions) await action.trigger('click')
  expect(wrapper.getComponent(Dialog).props('modelValue')).toBe(false)
  expect(candidates).not.toHaveBeenCalled()
  expect(revoking).not.toHaveBeenCalled()
  wrapper.unmount(); loaded.mockRestore(); candidates.mockRestore(); revoking.mockRestore(); delete routeQuery.cycle_id
})

it('opens shared calibration people lists and renders source rules with disabled reasons', async () => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  const { default: People } = await import('@/components/performance/focus-group/FocusGroupPeopleDialog.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const item = { id: 'cal:1', project_id: 3, source: 'BACKEND' as const, task_ids: [11, 12], task_people: [{ task_id: 11, employee_no: 'E1', display_name: '员工甲', department: '研发' }, { task_id: 12, employee_no: 'E2', display_name: '员工乙', department: '产品' }], unauthorized_task_ids: [12], authorizations: [], calibrator: '校准人', status: '待校准', scope: '全部下级', authorized_count: 2, unauthorized_count: 1, allow_authorize: false, can_authorize: false, can_revoke: false, distribution_rule: '后台配置规则', distribution_info: { force_distribution_enabled: true, mode: 'UNIFIED', rules: [], lines: [], groups: [{ title: '强制分布', lines: ['绩效评级：优秀 的人员 ≤ 25%'] }] }, authorized_by: '授权人甲', authorized_at: '2026-11-19T09:18:00Z' }
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '测试周期', items: [item] })
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } })
  await flushPromises()
  expect(wrapper.text()).toContain('分布规则')
  expect(wrapper.text()).toContain('发起授权时间')
  expect(wrapper.findAll('.count-link').map(button => button.text())).toEqual(['2', '1'])
  await wrapper.findAll('.count-link')[0].trigger('click')
  expect(wrapper.getComponent(People).props('title')).toBe('可校准人员')
  expect(wrapper.getComponent(People).props('rows').map((person: { employee_no: string }) => person.employee_no)).toEqual(['E1', 'E2'])
  expect((wrapper.getComponent(People).props('columns') || []).map((column: { label: string }) => column.label)).toEqual(['被评估人', '一级部门', '末级部门', '直属上级', '序列'])
  wrapper.getComponent(People).vm.$emit('update:modelValue', false)
  const reasons = wrapper.findAllComponents({ name: 'PerformanceInfoPopover' }).map(component => component.props('content'))
  expect(reasons).toContain('此任务不允许授权他人校准')
  expect(reasons).toContain('请联系管理员在「项目设置」中移除此用户的校准权限')
  await wrapper.findAll('.count-link')[1].trigger('click')
  expect(wrapper.getComponent(People).props('title')).toBe('未授权人员')
  expect(wrapper.getComponent(People).props('rows').map((person: { employee_no: string }) => person.employee_no)).toEqual(['E2'])
  wrapper.getComponent(People).vm.$emit('update:modelValue', false)
  expect(wrapper.findAll('.actions button').every(button => (button.element as HTMLButtonElement).disabled)).toBe(true)
  loaded.mockResolvedValue({ cycle_id: 2, cycle_name: '测试周期', items: [{ ...item, unauthorized_count: 0, unauthorized_task_ids: [], distribution_info: { ...item.distribution_info, force_distribution_enabled: false } }] })
  route.query.cycle_id = '2'; await flushPromises()
  expect(loaded).toHaveBeenLastCalledWith(2)
  expect(wrapper.text()).not.toContain('分布规则')
  expect(wrapper.findAll('.count-link')[1].text()).toBe('0')
  await wrapper.findAll('.count-link')[1].trigger('click')
  expect(wrapper.getComponent(People).props('title')).toBe('未授权人员')
  expect(wrapper.getComponent(People).props('rows')).toEqual([])
  wrapper.unmount(); loaded.mockRestore(); delete routeQuery.cycle_id
})

it.each([true, false])('reuses the full delegation dialog from the unauthorized people toolbar with permission=%s', async canAuthorize => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  const { default: People } = await import('@/components/performance/focus-group/FocusGroupPeopleDialog.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1)); routeQuery.cycle_id = '1'
  const item = { id: 'delegated-a', project_id: 3, task_ids: [11, 12], source_rule_id: 'a', source_authorization_ids: { '11': 21, '12': 22 }, unauthorized_task_ids: [12], task_people: [{ task_id: 11, employee_no: 'E1', display_name: '甲' }, { task_id: 12, employee_no: 'E2', display_name: '乙' }], people_groups: [{ id: 'M1', parent_id: null, label: '上级', employee_nos: ['E1', 'E2'] }], authorizations: [], calibrator: '校准人', status: '待校准', scope: '项目全员', authorized_count: 2, unauthorized_count: 1, allow_authorize: true, can_authorize: canAuthorize, can_revoke: false, distribution_rule: null, authorized_by: null, authorized_at: null }
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '周期', items: [item] })
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([])
  const writing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ task_id: 12, id: 99 })
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } }); await flushPromises()
  await wrapper.findAll('.count-link')[0].trigger('click')
  expect(wrapper.getComponent(People).props('groups')).toEqual(item.people_groups)
  expect(document.querySelector('.people-authorize')).toBeNull()
  wrapper.getComponent(People).vm.$emit('update:modelValue', false); await wrapper.vm.$nextTick()
  await wrapper.findAll('.count-link')[1].trigger('click')
  expect(wrapper.getComponent(People).props('rows').map((row: { employee_no: string }) => row.employee_no)).toEqual(['E2'])
  const button = document.querySelector<HTMLButtonElement>('.people-authorize')!
  expect(button.disabled).toBe(!canAuthorize)
  button.click(); await flushPromises()
  expect(wrapper.getComponent(Dialog).props('modelValue')).toBe(canAuthorize)
  if (canAuthorize) {
    expect(wrapper.getComponent(Dialog).props('tasks')).toEqual(item.task_people.map(person => ({ ...person, project_id: 3, source_rule_id: 'a', source_authorization_id: person.task_id === 11 ? 21 : 22 })))
    wrapper.getComponent(Dialog).vm.$emit('update:modelValue', false); await wrapper.vm.$nextTick()
    loaded.mockResolvedValue({ cycle_id: 1, cycle_name: '周期', items: [{ ...item, unauthorized_task_ids: [], unauthorized_count: 0 }] })
    wrapper.getComponent(Dialog).vm.$emit('completed', 1); await flushPromises()
    expect(wrapper.getComponent(People).props('rows')).toEqual([])
  } else expect(candidates).not.toHaveBeenCalled()
  expect(writing).not.toHaveBeenCalled()
  wrapper.unmount(); loaded.mockRestore(); candidates.mockRestore(); writing.mockRestore(); delete routeQuery.cycle_id
})

it('keeps the same calibrator separate by source rule and delegates only the clicked row', async () => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  const { default: People } = await import('@/components/performance/focus-group/FocusGroupPeopleDialog.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const base = { project_id: 3, source: 'BACKEND' as const, authorizations: [], calibrator: '同一校准人', status: '待校准', unauthorized_count: 1, allow_authorize: true, can_authorize: true, can_revoke: false, distribution_rule: null, authorized_by: null, authorized_at: null }
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '周期', items: [
    { ...base, id: 'rule-a', source_rule_id: 'a', task_ids: [11, 12], task_people: [{ task_id: 11, employee_no: 'E1', display_name: '员工甲' }, { task_id: 12, employee_no: 'E2', display_name: '员工乙' }], scope: '项目全员', authorized_count: 2 },
    { ...base, id: 'rule-b', source_rule_id: 'b', task_ids: [11], task_people: [{ task_id: 11, employee_no: 'E1', display_name: '员工甲' }], scope: '直属下级', authorized_count: 1 },
  ] })
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([])
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } })
  await flushPromises()
  expect(wrapper.findAll('.actions')).toHaveLength(2)
  await wrapper.findAll('.count-link')[2].trigger('click')
  expect(wrapper.getComponent(People).props('rows')).toEqual([{ task_id: 11, employee_no: 'E1', display_name: '员工甲' }])
  wrapper.getComponent(People).vm.$emit('update:modelValue', false)
  await wrapper.findAll('.actions')[1].findAll('button')[0].trigger('click'); await flushPromises()
  expect(wrapper.getComponent(Dialog).props('tasks')).toEqual([{ project_id: 3, task_id: 11, employee_no: 'E1', display_name: '员工甲', source_rule_id: 'b' }])
  wrapper.unmount(); loaded.mockRestore(); candidates.mockRestore(); delete routeQuery.cycle_id
})

it('excludes the calibration recipient and preserves parent authorization when submitting all people', async () => {
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  const { default: Select } = await import('@/components/performance/PerformanceSearchSelect.vue')
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([11, 12, 13].map(task_id => ({ project_id: 3, task_id, candidates: task_id === 13 ? [] : [{ employee_no: 'R', display_name: '接收人' }] })))
  const submit = vi.spyOn(projectManagementApi, 'authorizeTask').mockImplementation(async (_project, task_id) => ({ task_id, id: 50, notification_status: 'preview_only' }))
  const wrapper = mount(Dialog, { attachTo: document.body, props: { modelValue: true, action: 'AUTHORIZE', calibration: true, hasDistributionRules: false, tasks: [{ task_id: 11, project_id: 3, employee_no: 'E1', source_rule_id: 'a', source_authorization_id: 21 }, { task_id: 12, project_id: 3, employee_no: 'E2', source_rule_id: 'a', source_authorization_id: 22 }, { task_id: 13, project_id: 3, employee_no: 'R', source_authorization_id: 23 }] } })
  await flushPromises()
  wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R')
  await wrapper.vm.$nextTick()
  const all = document.querySelector<HTMLInputElement>('input[name^="authorization-scope-"][value="ALL"]')!
  all.click(); await wrapper.vm.$nextTick()
  expect(document.querySelector('.scope-count')?.textContent).toContain('总人数：2 人')
  expect(document.body.textContent).not.toContain('强制 / 建议分布规则')
  ;([...document.querySelectorAll<HTMLButtonElement>('.delegation-dialog button')].find(button => button.textContent?.trim() === '确定')!).click()
  await flushPromises()
  expect(submit).toHaveBeenCalledTimes(2)
  const trace = submit.mock.calls[0][6]
  expect(trace?.['X-Operation-ID']).toMatch(/^[0-9a-f-]{36}$/)
  expect(submit).toHaveBeenCalledWith(3, 11, 'AUTHORIZE', 'R', '', expect.objectContaining({ source_rule_id: 'a', source_authorization_id: 21, scope_mode: 'ALL', allow_reauthorize: false }), expect.objectContaining({ 'X-Operation-Index': '1', 'X-Operation-Size': '2', 'X-Request-Attempt': 'first' }))
  expect(submit).toHaveBeenCalledWith(3, 12, 'AUTHORIZE', 'R', '', expect.objectContaining({ source_authorization_id: 22 }), { ...trace, 'X-Operation-Index': '2' })
  expect(wrapper.emitted('completed')?.[0][0]).toBe(2)
  wrapper.unmount(); candidates.mockRestore(); submit.mockRestore()
})

it.each([false, true, null, undefined])('renders real authorization subtrees and revokes only the selected branch with notify=%s', async notifyOriginal => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const base = { project_id: 3, task_ids: [11], calibrator: '同名校准人', status: '已校准', scope: '任务内全部人员', authorized_count: 1, unauthorized_count: 0, allow_authorize: false, can_authorize: false, can_revoke: true, distribution_rule: null, authorized_by: '管理者', authorized_at: null }
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '测试周期', items: [
    { ...base, id: 'child', parent_id: 'root-a', source: 'DELEGATION', notify_original: notifyOriginal, authorizations: [{ id: 21, task_id: 11, recipient: 'R1' }, ...(notifyOriginal === true ? [{ id: 23, task_id: 12, recipient: 'R1' }] : [])] },
    { ...base, id: 'root-b', source: 'BACKEND', authorizations: [] },
    { ...base, id: 'grandchild', parent_id: 'child', source: 'DELEGATION', authorizations: [{ id: 22, task_id: 11, recipient: 'R2' }] },
    { ...base, id: 'root-a', source: 'BACKEND', authorizations: [] },
  ] })
  const revoking = vi.spyOn(projectManagementApi, 'revokeTaskAuthorization').mockResolvedValue(undefined)
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } })
  await flushPromises()
  expect(wrapper.find('.info-banner .prompt-notice__icon svg').exists()).toBe(true)
  const persons = () => wrapper.findAll('.authorization-person')
  expect(persons().map(person => person.attributes('style'))).toEqual([0, 0, 1, 2].map(depth => `padding-left: calc(${depth} * var(--performance-authorization-tree-indent));`))
  await wrapper.findAll('.authorization-expand')[1].trigger('click')
  expect(persons()).toHaveLength(3)
  await wrapper.findAll('.authorization-expand')[1].trigger('click')
  expect(persons()).toHaveLength(4)
  await wrapper.findAll('.actions')[2].findAll('button')[1].trigger('click')
  expect(document.querySelector('.performance-confirm-dialog__title')?.textContent).toContain('确定撤销授权吗?')
  expect(document.querySelectorAll('.performance-confirm-dialog__details li')).toHaveLength(typeof notifyOriginal === 'boolean' ? 2 : 1)
  expect(document.querySelector('.performance-confirm-dialog__details')?.textContent).toContain('子任务将会回收')
  if (notifyOriginal === true) expect(document.querySelector('.performance-confirm-dialog__details')?.textContent).toContain('仅在校准阶段开始后，由他人代为撤销时，才会通知这项任务的直接父校准人。')
  else if (notifyOriginal === false) expect(document.querySelector('.performance-confirm-dialog__details')?.textContent).toContain('本次撤销不会通知这项任务的直接父校准人')
  else expect(document.querySelector('.performance-confirm-dialog__details')?.textContent).not.toContain('直接父校准人')
  document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
  await flushPromises()
  if (notifyOriginal === true) {
    expect(revoking).toHaveBeenCalledTimes(2)
    const headers = revoking.mock.calls[0][3]
    expect(headers).toMatchObject({ 'X-Operation-ID': expect.any(String), 'X-Operation-Index': '1', 'X-Operation-Size': '2' })
    expect(revoking).toHaveBeenNthCalledWith(2, 3, 12, 23, { ...headers, 'X-Operation-Index': '2' })
  } else {
    expect(revoking).toHaveBeenCalledTimes(1)
    expect(revoking).toHaveBeenCalledWith(3, 11, 21)
  }
  wrapper.unmount(); loaded.mockRestore(); revoking.mockRestore(); delete routeQuery.cycle_id
})

it('nests department and people pickers beneath their scope options using the shared shell', async () => {
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  const { default: Select } = await import('@/components/performance/PerformanceSearchSelect.vue')
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([11, 12].map(task_id => ({ project_id: 3, task_id, candidates: [{ employee_no: 'R', display_name: '接收人' }] })))
  const wrapper = mount(Dialog, { attachTo: document.body, props: { modelValue: true, action: 'AUTHORIZE', calibration: true, readOnly: true, tasks: [{ task_id: 11, project_id: 3, employee_no: 'E1', department_path: '研发/产品' }, { task_id: 12, project_id: 3, employee_no: 'E2', department_path: '研发/工程' }] } })
  await flushPromises()
  wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R')
  await flushPromises()
  expect(document.querySelector('.scope-count')?.parentElement?.className).toBe('performance-form-item__label')
  expect(document.querySelectorAll('.stage-notice')).toHaveLength(1)
  document.querySelector<HTMLInputElement>('input[value="DEPARTMENT"]')!.click()
  await flushPromises()
  expect(document.querySelector('.scope-picker')?.parentElement?.parentElement?.textContent).toContain('指定部门')
  document.querySelector<HTMLInputElement>('[aria-label="指定部门"]')!.click()
  await flushPromises()
  expect(document.querySelector('.organization-tree__description')?.textContent).toBe('筛选所选部门及其下级部门内的员工')
  expect(document.querySelectorAll('[role="treeitem"]')).toHaveLength(1)
  document.querySelector<HTMLButtonElement>('[aria-label="展开研发"]')!.click()
  await flushPromises()
  expect(document.querySelectorAll('[role="treeitem"]')).toHaveLength(3)
  document.querySelector<HTMLInputElement>('.organization-tree__scroll input[type="checkbox"]')!.click()
  await flushPromises()
  expect(document.querySelector('.scope-count')?.textContent).toContain('总人数：2 人')
  document.querySelector<HTMLInputElement>('input[value="PEOPLE"]')!.click()
  await flushPromises()
  expect(document.querySelector('.scope-picker .performance-select-shell')).not.toBeNull()
  expect(document.querySelector('.scope-picker')?.parentElement?.parentElement?.textContent).toContain('指定人员')
  wrapper.unmount(); candidates.mockRestore()
})

it.each(['complete', 'identity-switch', 'project-switch'])('submits calibration authorization with real task references: %s', async (scenario) => {
  const { default: Calibration } = await import('./ProjectCalibrationAuthorization.vue')
  const { default: Dialog } = await import('@/components/performance/PerformanceTaskDelegationDialog.vue')
  pinia = createPinia(); setActivePinia(pinia)
  usePerformanceProjectContextStore().setNavigation(navigationOf(1))
  routeQuery.cycle_id = '1'
  const loaded = vi.spyOn(projectManagementApi, 'calibrationAuthorization').mockResolvedValue({ cycle_id: 1, cycle_name: '2026上半年', items: [{ id: 'cal:1', project_id: 3, task_ids: [11, 12], authorizations: [], calibrator: '校准人', status: '待校准', scope: '全部下级', authorized_count: 2, unauthorized_count: 2, allow_authorize: true, can_authorize: true, can_revoke: false, distribution_rule: null, authorized_by: null, authorized_at: null }] })
  let resolveCandidates!: (groups: Awaited<ReturnType<typeof projectManagementApi.delegationCandidatesBatch>>) => void
  const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockImplementation(() => new Promise(resolve => { resolveCandidates = resolve }))
  let finishWrite!: (result: Awaited<ReturnType<typeof projectManagementApi.authorizeTask>>) => void
  const writing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ task_id: 12, id: 52 }).mockImplementationOnce(() => new Promise(resolve => { finishWrite = resolve }))
  let finishRefresh!: (result: Awaited<ReturnType<typeof projectManagementApi.calibrationAuthorization>>) => void
  const wrapper = mount(Calibration, { attachTo: document.body, global: { plugins: [pinia] } })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('校准人')
    const action = wrapper.findAll('.actions button').find(button => button.text() === '协助授权')!
    await action.trigger('click'); await flushPromises()
    expect(wrapper.getComponent(Dialog).props('tasks')).toEqual([{ project_id: 3, task_id: 11 }, { project_id: 3, task_id: 12 }])
    expect(candidates).toHaveBeenCalledWith(3, [11, 12])
    expect(document.querySelector<HTMLInputElement>('input[name^="authorization-distribution"][value="NONE"]')?.disabled).toBe(false)
    const input = document.querySelector<HTMLInputElement>('.delegation-dialog [role="combobox"][aria-label="选择授权接收人"]')!
    const confirm = [...document.querySelectorAll<HTMLButtonElement>('.delegation-dialog button')].find(button => button.textContent?.trim() === '确定')!
    expect(input.disabled).toBe(false)
    input.focus()
    input.value = '张'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    const list = () => document.querySelector('[aria-label="选择授权接收人选项"][role="listbox"]')
    expect(list()?.getAttribute('aria-busy')).toBe('true')
    expect(list()?.nextElementSibling?.textContent).toContain('搜索中')
    expect(confirm.disabled).toBe(true)
    resolveCandidates([11, 12].map(task_id => ({ project_id: 3, task_id, candidates: [{ employee_no: 'R1', display_name: '张三' }, { employee_no: 'R2', display_name: '李四' }] })))
    await flushPromises()
    expect(input.value).toBe('张')
    expect(Array.from(list()!.querySelectorAll('[role="option"]'), option => option.textContent?.trim())).toEqual(['张三'])
    expect(confirm.disabled).toBe(true)
    ;(list()!.querySelector('[role="option"]') as HTMLElement).click()
    document.querySelector<HTMLInputElement>('input[value="ALL"]')!.click()
    await flushPromises()
    expect(confirm.disabled).toBe(false)
    loaded.mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve }))
    confirm.click(); confirm.click(); await flushPromises()
    const dialog = wrapper.getComponent(Dialog)
    expect(dialog.props('modelValue')).toBe(false)
    expect(dialog.emitted('completed')).toBeUndefined()
    expect(writing).toHaveBeenCalledTimes(1)
    expect(loaded).toHaveBeenCalledTimes(1)
    expect(action.attributes('disabled')).toBeDefined()
    const first = writing.mock.calls[0][6]
    expect(first).toMatchObject({ 'X-Operation-ID': expect.any(String), 'X-Operation-Index': '1', 'X-Operation-Size': '2', 'X-Request-Attempt': 'first' })
    if (scenario !== 'complete') {
      if (scenario === 'identity-switch') clearEmployeeSwitch()
      else route.query.project_id = '4'
      await flushPromises()
      expect(wrapper.getComponent(Dialog).vm).not.toBe(dialog.vm)
      finishWrite({ task_id: 11, id: 51 }); await flushPromises()
      expect(writing).toHaveBeenCalledTimes(1)
      expect(dialog.emitted('completed')).toBeUndefined()
      return
    }
    finishWrite({ task_id: 11, id: 51 }); await flushPromises()
    expect(writing).toHaveBeenCalledTimes(2)
    expect(writing.mock.calls[1][6]).toEqual({ ...first, 'X-Operation-Index': '2' })
    expect(loaded).toHaveBeenCalledTimes(2)
    expect(wrapper.get('tbody').text()).toContain('校准人')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    expect(wrapper.find('.notice').exists()).toBe(false)
    finishRefresh({ cycle_id: 1, cycle_name: '周期', items: [] }); await flushPromises()
    expect(wrapper.text()).toContain('暂无校准授权记录')
    expect(wrapper.find('.notice').exists()).toBe(false)
  } finally { wrapper.unmount(); loaded.mockRestore(); candidates.mockRestore(); writing.mockRestore(); delete routeQuery.cycle_id; delete routeQuery.project_id }
})
