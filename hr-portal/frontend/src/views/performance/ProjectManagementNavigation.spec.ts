import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { projectManagementApi } from '@/api/performance'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import ProjectAuthorizationRecords from './ProjectAuthorizationRecords.vue'
import ProjectCalibrationAuthorization from './ProjectCalibrationAuthorization.vue'
import ProjectManagementReminder from './ProjectManagementReminder.vue'

vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, projectManagementApi: { ...actual.projectManagementApi, authorizationRecords: vi.fn(), calibrationAuthorization: vi.fn(), overview: vi.fn() } }
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(projectManagementApi.authorizationRecords).mockResolvedValue({ authorization_records: [], transfer_records: [] } as any)
  vi.mocked(projectManagementApi.calibrationAuthorization).mockResolvedValue({ cycle_id: 9, cycle_name: '测试周期', items: [] })
  vi.mocked(projectManagementApi.overview).mockResolvedValue({ completion_nodes: [] } as any)
})

async function setup(component: any) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const context = usePerformanceProjectContextStore()
  context.setNavigation({ cycles: [], active_cycle: { cycle_id: 9, cycle_name: '测试周期', cycle_start_at: '', cycle_end_at: '' }, can_manage: true, can_review: true, review_projects: [] })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component }, { path: '/performance/project-management', name: 'PerformanceProjectManagement', component: { template: '<div />' } }] })
  await router.push('/?cycle_id=9&management_role=hrbp&project_id=29&node_key=self-review')
  await router.isReady()
  const wrapper = mount(component, { global: { plugins: [pinia, router], stubs: { UiPageHeader: true, PerformanceTaskHeader: true, PerformanceReminderPanel: true, PerformanceManagementTable: true, PerformanceSearchSelect: true, PerformanceTaskDelegationDialog: true, PerformanceConfirmDialog: true } } })
  await flushPromises()
  return { wrapper, router }
}

describe('management child page context', () => {
  it('uses the overview entry metadata without repeating the overview request', async () => {
    const { wrapper, router } = await setup(ProjectManagementReminder)
    vi.mocked(projectManagementApi.overview).mockClear()
    await router.replace({ query: { ...router.currentRoute.value.query, node_key: 'work-summary', reminder_title: '填写工作总结', reminder_description: '完成率：0.00%　|　完成情况：0/601　|　截止时间：--' } })
    await flushPromises()
    expect(projectManagementApi.overview).not.toHaveBeenCalled()
    expect(wrapper.getComponent({ name: 'PerformanceTaskHeader' }).props('title')).toBe('填写工作总结')
    expect(wrapper.getComponent({ name: 'PerformanceReminderPanel' }).props('description')).toContain('0/601')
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
    await router.replace({ query: { cycle_id: '9', source: 'team-results', node_key: 'self-review', reminder_title: '自评', reminder_description: '未完成' } })
    await flushPromises()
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

  it('keeps the calibration header usable while the first list is loading', async () => {
    let finish!: (value: Awaited<ReturnType<typeof projectManagementApi.calibrationAuthorization>>) => void
    vi.mocked(projectManagementApi.calibrationAuthorization).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const { wrapper } = await setup(ProjectCalibrationAuthorization)
    expect(wrapper.getComponent({ name: 'UiPageHeader' }).props('title')).toBe('校准任务授权')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载校准授权')
    expect(wrapper.findComponent({ name: 'PerformanceManagementTable' }).exists()).toBe(false)
    finish({ cycle_id: 9, cycle_name: '测试周期', items: [] })
    await flushPromises()
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('loading')).toBe(false)
    wrapper.unmount()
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

  it('reloads records when changing roles in the same cycle', async () => {
    const { wrapper, router } = await setup(ProjectAuthorizationRecords)
    expect(projectManagementApi.authorizationRecords).toHaveBeenCalledTimes(1)
    await router.replace({ query: { ...router.currentRoute.value.query, management_role: 'project_admin' } })
    await flushPromises()
    expect(projectManagementApi.authorizationRecords).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('clears the previous project when the calibration cycle changes', async () => {
    const { wrapper, router } = await setup(ProjectCalibrationAuthorization)
    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', '10')
    await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ cycle_id: '10', management_role: 'hrbp' })
    expect(router.currentRoute.value.query.project_id).toBeUndefined()
    expect(projectManagementApi.calibrationAuthorization).toHaveBeenLastCalledWith(10)
    wrapper.unmount()
  })
})
