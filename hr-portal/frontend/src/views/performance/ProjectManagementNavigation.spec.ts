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

async function setup(component: any, entry = '/?cycle_id=9&management_role=hrbp&project_id=29&node_key=self-review') {
  const pinia = createPinia()
  setActivePinia(pinia)
  const context = usePerformanceProjectContextStore()
  context.setNavigation({ cycles: [], active_cycle: { cycle_id: 9, cycle_name: '测试周期', cycle_start_at: '', cycle_end_at: '' }, can_manage: true, can_review: true, review_projects: [] })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component }, { path: '/performance/project-management', name: 'PerformanceProjectManagement', component: { template: '<div />' } }] })
  await router.push(entry)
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
    [ProjectAuthorizationRecords, 'UiPageHeader'],
    [ProjectCalibrationAuthorization, 'UiPageHeader'],
    [ProjectManagementReminder, 'PerformanceTaskHeader'],
  ])('returns from a child page to the same management role and project', async (component, header) => {
    const { wrapper, router } = await setup(component)
    wrapper.getComponent({ name: header }).vm.$emit('back')
    await flushPromises()
    expect(router.currentRoute.value).toMatchObject({ name: 'PerformanceProjectManagement', query: { cycle_id: '9', management_role: 'hrbp', project_id: '29' } })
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
