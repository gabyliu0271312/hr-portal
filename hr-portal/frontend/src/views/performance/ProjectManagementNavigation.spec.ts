import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { performanceNavigationApi, projectManagementApi, resultViewApi } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import ProjectAuthorizationRecords from './ProjectAuthorizationRecords.vue'
import ProjectCalibrationAuthorization from './ProjectCalibrationAuthorization.vue'
import ProjectManagementReminder from './ProjectManagementReminder.vue'

vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, projectManagementApi: { ...actual.projectManagementApi, authorizationRecords: vi.fn(), calibrationAuthorization: vi.fn(), overview: vi.fn(), communicationNoticeTasks: vi.fn() } }
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(projectManagementApi.authorizationRecords).mockResolvedValue({ authorization_records: [], transfer_records: [] } as any)
  vi.mocked(projectManagementApi.calibrationAuthorization).mockResolvedValue({ cycle_id: 9, cycle_name: '测试周期', items: [] })
  vi.mocked(projectManagementApi.overview).mockResolvedValue({ completion_nodes: [] } as any)
})

const navigation = { cycles: [], active_cycle: { cycle_id: 9, cycle_name: '测试周期', cycle_start_at: '', cycle_end_at: '' }, can_manage: true, can_review: true, review_projects: [] }

async function setup(component: any, initial: string | boolean = true, stubReminder = true) {
  const navigationReady = initial !== false
  const entry = typeof initial === 'string' ? initial : '/?cycle_id=9&management_role=hrbp&project_id=29&node_key=self-review'
  const pinia = createPinia()
  setActivePinia(pinia)
  if (navigationReady) usePerformanceProjectContextStore().setNavigation(navigation)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component }, { path: '/performance/project-management', name: 'PerformanceProjectManagement', component: { template: '<div />' } },
    { path: '/performance/review/template-task', component: { template: '<div />' } },
  ] })
  await router.push(entry)
  await router.isReady()
  const wrapper = mount(component, { global: { plugins: [pinia, router], stubs: { UiPageHeader: true, PerformanceTaskHeader: true, PerformanceReminderPanel: stubReminder, PerformanceManagementTable: stubReminder, PerformanceSearchSelect: true, PerformanceTaskDelegationDialog: true, PerformanceConfirmDialog: true } } })
  await flushPromises()
  return { wrapper, router }
}

describe('management child page context', () => {
  it('ignores historical reminder metrics from the URL and refreshes on identity change', async () => {
    const overview = vi.mocked(projectManagementApi.overview)
    overview.mockResolvedValueOnce({ completion_nodes: [{ key: 'self-review', title: '自评', completed_count: 1, total_count: 3, completion_rate: 33.33 }] } as any)
    const { wrapper } = await setup(ProjectManagementReminder, '/?cycle_id=9&management_role=hrbp&project_id=29&node_key=self-review&reminder_title=other&reminder_description=0/601&completed=0&total=601&completion_rate=0')
    const description = () => wrapper.getComponent({ name: 'PerformanceReminderPanel' }).props('description')
    expect(overview).toHaveBeenCalledWith(9, { management_role: 'hrbp', project_id: 29 })
    expect(wrapper.getComponent({ name: 'PerformanceTaskHeader' }).props('title')).toBe('自评')
    expect(description()).toContain('1/3')
    employeeSwitchEpoch.value++
    await flushPromises()
    expect(overview).toHaveBeenCalledTimes(2)
    expect(description()).toBe('')
    wrapper.unmount()
  })
  it('refreshes the selected department rather than using the whole project totals', async () => {
    const department = vi.spyOn(projectManagementApi, 'departmentCompletion').mockResolvedValue({
      columns: [{ key: 'self-review', title: '自评' }],
      rows: [{ department: '总公司', metrics: {}, children: [{ id: '总公司/研发', department: '研发', metrics: { 'self-review': { completed_count: 1, total_count: 2, completion_rate: 50 } } }] }],
    })
    const { wrapper } = await setup(ProjectManagementReminder, '/?cycle_id=9&node_key=self-review&department=总公司/研发')
    expect(wrapper.getComponent({ name: 'PerformanceReminderPanel' }).props('description')).toContain('1/2')
    expect(projectManagementApi.overview).not.toHaveBeenCalled()
    wrapper.unmount()
    department.mockRestore()
  })
  it('opens only the notice-scoped communication tasks without exposing management actions', async () => {
    const notice = 'a'.repeat(64)
    vi.mocked(projectManagementApi.communicationNoticeTasks).mockResolvedValue({ total: 1, items: [
      { task_id: 17, project_id: 29, node_id: 'talk', node_name: '结果沟通', project_name: '测试项目', display_name: '测试成员', status: 'pending', due_at: null },
    ] })
    const entry = `/?cycle_id=9&source=communication-executor&notice=${notice}`
    const { wrapper, router } = await setup(ProjectManagementReminder, entry, false)
    expect(projectManagementApi.overview).not.toHaveBeenCalled()
    expect(projectManagementApi.communicationNoticeTasks).toHaveBeenCalledWith(notice, 9, '', 1, 50)
    expect(wrapper.text()).toContain('测试成员')
    expect(wrapper.findComponent({ name: 'PerformanceExportButton' }).exists()).toBe(false)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectable')).toBe(false)
    expect(wrapper.text()).not.toContain('授权他人处理')
    await wrapper.findAll('button').find(button => button.text() === '前往沟通')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/performance/review/template-task?task_id=17&project_id=29&node=talk')
    wrapper.unmount()
  })

  it('clears previously listed communication tasks if permission is lost on a later page', async () => {
    const requests = vi.mocked(projectManagementApi.communicationNoticeTasks)
    requests.mockResolvedValueOnce({ total: 51, items: [
      { task_id: 17, project_id: 29, node_id: 'talk', node_name: '结果沟通', project_name: '测试项目', display_name: '测试成员', status: 'pending', due_at: null },
    ] }).mockRejectedValueOnce({ response: { status: 404 } })
    const { wrapper } = await setup(ProjectManagementReminder, `/?cycle_id=9&source=communication-executor&notice=${'a'.repeat(64)}`, false)
    expect(wrapper.text()).toContain('测试成员')
    wrapper.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('page-change', 2)
    await flushPromises()
    expect(wrapper.text()).not.toContain('测试成员')
    expect(wrapper.get('[role="alert"]').text()).toBe('通知不存在或无权查看')
    wrapper.unmount()
  })

  it('does not fall back to the management queue when the notification is invalid', async () => {
    const { wrapper } = await setup(ProjectManagementReminder, '/?cycle_id=9&source=communication-executor')
    expect(wrapper.get('[role="alert"]').text()).toBe('通知不存在或无权查看')
    expect(projectManagementApi.overview).not.toHaveBeenCalled()
    expect(projectManagementApi.communicationNoticeTasks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('enables the member filter only in the cycle management reminder entry', async () => {
    const { wrapper, router } = await setup(ProjectManagementReminder)
    const getPanel = () => wrapper.getComponent({ name: 'PerformanceReminderPanel' })
    expect(getPanel().props('filterOptionsProvider')).toBeUndefined()
    await router.replace({ query: { cycle_id: '9', management_role: 'hrbp', node_key: 'self-review' } })
    await flushPromises()
    expect(getPanel().props('filterOptionsProvider')).toBeTypeOf('function')
    expect(getPanel().props('filterPresetProvider')).toBeDefined()
    const options = vi.spyOn(projectManagementApi, 'filterOptions').mockResolvedValue({ fields: [] })
    await getPanel().props('filterOptionsProvider')('supervisors', undefined, ['TOP'])
    expect(options).toHaveBeenCalledWith(9, undefined, false, 'supervisors', undefined, ['TOP'])
    options.mockRestore()
    const team = vi.spyOn(resultViewApi, 'overview').mockResolvedValue({ completion_nodes: [] } as any)
    await router.replace({ query: { cycle_id: '9', source: 'team-results', node_key: 'self-review', reminder_title: '自评', reminder_description: '未完成' } })
    await flushPromises()
    expect(team).toHaveBeenCalledWith('team', 9)
    team.mockRestore()
    expect(getPanel().props('filterOptionsProvider')).toBeUndefined()
    wrapper.unmount()
  })

  it.each([
    [ProjectAuthorizationRecords, 'UiPageHeader', 'from_authorization'],
    [ProjectCalibrationAuthorization, 'UiPageHeader', 'from_authorization'],
    [ProjectManagementReminder, 'PerformanceTaskHeader', 'from_reminder'],
  ] as const)('returns from a child page to the same management role and project', async (component, header, returnMarker) => {
    const { wrapper, router } = await setup(component)
    wrapper.getComponent({ name: header }).vm.$emit('back')
    await flushPromises()
    expect(router.currentRoute.value).toMatchObject({ name: 'PerformanceProjectManagement', query: { cycle_id: '9', management_role: 'hrbp', project_id: '29', [returnMarker]: '1' } })
    wrapper.unmount()
  })

  it.each([false, true])('keeps the calibration surface through navigation and the first list request (denied=%s)', async denied => {
    let finishNavigation!: (value: Awaited<ReturnType<typeof performanceNavigationApi.get>>) => void
    let finishList!: () => void
    const loadNavigation = vi.spyOn(performanceNavigationApi, 'get').mockImplementationOnce(() => new Promise(resolve => { finishNavigation = resolve }))
    vi.mocked(projectManagementApi.calibrationAuthorization).mockImplementationOnce(() => new Promise((resolve, reject) => {
      finishList = () => denied ? reject({ response: { status: 403 } }) : resolve({ cycle_id: 9, cycle_name: '测试周期', items: [] })
    }))
    const { wrapper } = await setup(ProjectCalibrationAuthorization, false)
    try {
      const surface = wrapper.get('.calibration-surface').element
      const expectPending = () => {
        expect(wrapper.get('.calibration-surface').element).toBe(surface)
        expect(wrapper.get('.calibration-surface [role="progressbar"]').attributes('aria-label')).toBe('正在加载校准授权')
        expect(wrapper.findComponent({ name: 'PerformanceSearchSelect' }).exists()).toBe(false)
        expect(wrapper.findComponent({ name: 'PerformanceManagementTable' }).exists()).toBe(false)
      }
      expect(wrapper.getComponent({ name: 'UiPageHeader' }).props('title')).toBe('校准任务授权')
      expect(loadNavigation).toHaveBeenCalledWith(9)
      expect(projectManagementApi.calibrationAuthorization).not.toHaveBeenCalled()
      expectPending()
      finishNavigation(navigation)
      await flushPromises()
      expect(projectManagementApi.calibrationAuthorization).toHaveBeenCalledWith(9)
      expectPending()
      finishList()
      await flushPromises()
      expect(wrapper.get('.calibration-surface').element).toBe(surface)
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
      const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
      expect(table.props('loading')).toBe(false)
      expect(table.props('emptyText')).toBe(denied ? '校准授权加载失败，请稍后重试' : '暂无校准授权记录')
      expect(table.props('showPagination')).toBe(!denied)
    } finally {
      wrapper.unmount()
      loadNavigation.mockRestore()
    }
  })

  it('does not report zero records while the first authorization request is pending', async () => {
    let finish!: (value: Awaited<ReturnType<typeof projectManagementApi.authorizationRecords>>) => void
    vi.mocked(projectManagementApi.authorizationRecords).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const { wrapper } = await setup(ProjectAuthorizationRecords)
    expect(wrapper.text()).not.toContain('0 个记录')
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('showPagination')).toBe(false)
    finish({ cycle_id: 9, authorization_records: [], transfer_records: [] })
    await flushPromises()
    expect(wrapper.text()).toContain('0 个记录')
    wrapper.unmount()
  })

  it('discards authorization records arriving after switching identities', async () => {
    let finish!: (value: Awaited<ReturnType<typeof projectManagementApi.authorizationRecords>>) => void
    vi.mocked(projectManagementApi.authorizationRecords).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const { wrapper } = await setup(ProjectAuthorizationRecords)
    employeeSwitchEpoch.value++
    await flushPromises()
    finish({ cycle_id: 9, authorization_records: [{ id: 'old', reviewees: ['旧身份'] } as any], transfer_records: [] })
    await flushPromises()
    expect(projectManagementApi.authorizationRecords).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('0 个记录')
    wrapper.unmount()
  })

  it('reloads records when changing roles in the same cycle', async () => {
    const { wrapper, router } = await setup(ProjectAuthorizationRecords)
    expect(projectManagementApi.authorizationRecords).toHaveBeenCalledTimes(1)
    await router.replace({ query: { ...router.currentRoute.value.query, management_role: 'project_admin' } })
    await flushPromises()
    expect(projectManagementApi.authorizationRecords).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('loads calibration authorizations for the new cycle when the route changes', async () => {
    const { wrapper, router } = await setup(ProjectCalibrationAuthorization, '/?cycle_id=9&management_role=hrbp')
    expect(projectManagementApi.calibrationAuthorization).toHaveBeenCalledWith(9)
    vi.mocked(projectManagementApi.calibrationAuthorization).mockResolvedValueOnce({ cycle_id: 10, cycle_name: '新周期', items: [] })
    await router.replace({ query: { ...router.currentRoute.value.query, cycle_id: '10' } })
    await flushPromises()
    expect(vi.mocked(projectManagementApi.calibrationAuthorization).mock.calls).toEqual([[9], [10]])
    wrapper.unmount()
  })
})
