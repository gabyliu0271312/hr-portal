import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { PerformanceCycle, PerformanceProject, PerformanceWorkflowNode } from '@/api/performance'
import { projectStartDetails, usePerformanceProjectStart } from './usePerformanceProjectStart'

const mocks = vi.hoisted(() => ({ get: vi.fn(), workflow: vi.fn(), start: vi.fn(), cycle: vi.fn() }))
vi.mock('@/api/performance', () => ({
  performanceProjectApi: { get: mocks.get, getTemplateWorkflow: mocks.workflow, start: mocks.start },
  performanceCycleApi: { get: mocks.cycle },
}))

const project: PerformanceProject = {
  id: 11, project_ref: 'P11', cycle_ref: 'C1', name: '项目', description: null, administrators: [], evaluated_count: 0,
  status: 'DRAFT', configuration_completed: true, template_id: 101, start_at: null, end_at: null, evaluator_rules: { groups: [] },
  flow_settings: { node_settings: {}, node_times: { custom: { start_at: '2026-01-01T00:00:00Z', end_at: '2027-01-01T00:00:00Z' } } },
}
const node = { node_id: 'custom', node_type: 'evaluation', name: '定制评价名称', order: 1 } as PerformanceWorkflowNode
const initial: PerformanceCycle = {
  id: 1, cycle_ref: 'C1', name: '周期', language: 'zh-CN', period_year: 2026, period_type: 'YEAR', period_subtype: null,
  template_id: 101, start_at: '2026-01-01T00:00:00Z', end_at: '2027-01-01T00:00:00Z', lock_rule: 'IMMEDIATE', lock_at: null,
  pre_lock_sync_mode: 'MANUAL', leaver_enabled: false, leaver_start_date: null, leaver_end_date: null,
  leaver_participation_mode: 'CREATE_TASK', overdue_submission_enabled: true, overdue_submission_scope: 'EVALUATION',
  status: 'LOCKED', people_count: 1, department_count: 1, project_count: 1, projects: [project],
}
let wrappers: ReturnType<typeof mount>[] = []
function setup(cycle = initial, allowed = true) {
  const selected = ref<PerformanceCycle | null>(structuredClone(cycle))
  const cycles = ref([structuredClone(cycle)])
  const active = ref(true)
  let state!: ReturnType<typeof usePerformanceProjectStart>
  wrappers.push(mount(defineComponent({ setup() { state = usePerformanceProjectStart(selected, cycles, active, () => allowed); return () => null } })))
  return { state, selected, cycles, active }
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-11-29T00:00:00Z'))
  Object.values(mocks).forEach(mock => mock.mockReset())
  mocks.get.mockResolvedValue(structuredClone(project))
  mocks.workflow.mockResolvedValue({ nodes: [node] })
  mocks.start.mockResolvedValue({ ...project, status: 'STARTING' })
})
afterEach(() => { wrappers.forEach(wrapper => wrapper.unmount()); wrappers = []; vi.useRealTimers() })

describe('projectStartDetails', () => {
  it('uses actual ordered workflow names and skips system, future, invalid and manual-only nodes', () => {
    const actual = structuredClone(project)
    actual.flow_settings.node_times = {
      custom: { start_at: '2026-01-01T00:00:00Z', end_at: '' },
      earlier: { start_at: '2026-01-01T00:00:00Z', end_at: '' },
      future: { start_at: '2027-01-01T00:00:00Z', end_at: '' },
      view: { start_at: '2026-01-01T00:00:00Z', end_at: '' },
      system: { start_at: '2026-01-01T00:00:00Z', end_at: '' },
    }
    const nodes = [node, { ...node, node_id: 'earlier', order: 0, name: '前置定制环节' }, { ...node, node_id: 'future', name: '未来环节' }, { ...node, node_id: 'view', node_type: 'result_view', name: '手动开通' }, { ...node, node_id: 'system', node_type: 'project_start', name: '系统启动' }]
    expect(projectStartDetails(actual, nodes)[0]).toContain('通知。「前置定制环节，定制评价名称」的启动时间早于当前时间')
    expect(projectStartDetails(actual, nodes)[0]).not.toMatch(/未来环节|手动开通|系统启动/)
    expect(projectStartDetails(actual, [nodes[2]])[0]).not.toContain('立即开始')
  })
})

describe('usePerformanceProjectStart', () => {
  it('keeps draft audience and count out of the cycle list when opening and cancelling start', async () => {
    const { state, selected, cycles } = setup()
    mocks.get.mockResolvedValue({ ...project, evaluated_count: 1, evaluator_rules: { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['A'] }] }] } })
    await state.startProject(project)
    expect(state.open.value).toBe(true)
    expect(selected.value?.projects).toEqual(initial.projects)
    state.open.value = false
    await nextTick()
    expect(cycles.value[0].projects).toEqual(initial.projects)
    expect(selected.value?.projects).toEqual(initial.projects)
    expect(mocks.start).not.toHaveBeenCalled()
  })

  it('loads real preview, cancel sends no start command, and duplicate confirm submits once', async () => {
    const { state, selected } = setup()
    await state.startProject(project)
    expect(mocks.workflow).toHaveBeenCalledWith(1, 101)
    expect(state.details.value[0]).toContain('定制评价名称')
    state.open.value = false
    await nextTick()
    await state.confirmStart()
    expect(mocks.start).not.toHaveBeenCalled()
    await state.startProject(project)
    const command = deferred<PerformanceProject>()
    mocks.start.mockReturnValue(command.promise)
    const first = state.confirmStart()
    await state.confirmStart()
    expect(mocks.start).toHaveBeenCalledTimes(1)
    command.resolve({ ...project, status: 'STARTING' })
    await first
    expect(selected.value?.projects[0].status).toBe('STARTING')
    expect(state.open.value).toBe(false)
  })

  it('does not show incomplete preview or enable confirmation while loading or after preview errors', async () => {
    const { state } = setup()
    const loading = deferred<PerformanceProject>()
    mocks.get.mockReturnValue(loading.promise)
    const request = state.startProject(project)
    expect(state.previewLoading.value).toBe(true)
    expect(state.details.value).toEqual([])
    await state.confirmStart()
    expect(mocks.start).not.toHaveBeenCalled()
    loading.reject(new Error('network'))
    await request
    expect(state.previewError.value).toBe('项目启动信息加载失败')
    expect(state.details.value).toEqual([])
    await state.confirmStart()
    expect(mocks.start).not.toHaveBeenCalled()
  })

  it('transport rejection never marks STARTING or claims success and offers no retry flow', async () => {
    const { state, selected } = setup()
    await state.startProject(project)
    mocks.start.mockRejectedValue(new Error('transport'))
    await state.confirmStart()
    expect(selected.value?.projects[0].status).toBe('DRAFT')
    expect(state.open.value).toBe(false)
    expect(mocks.start).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(6000)
    expect(mocks.cycle).not.toHaveBeenCalled()
  })

  it('restores STARTING, polls until STARTED, then stops without issuing a command', async () => {
    const { selected } = setup({ ...initial, projects: [{ ...project, status: 'STARTING' }] })
    mocks.cycle.mockResolvedValue({ ...initial, projects: [{ ...project, status: 'STARTED' }] })
    await vi.advanceTimersByTimeAsync(2000)
    expect(selected.value?.projects[0].status).toBe('STARTED')
    await vi.advanceTimersByTimeAsync(10000)
    expect(mocks.cycle).toHaveBeenCalledTimes(1)
    expect(mocks.start).not.toHaveBeenCalled()
  })

  it('does not poll DRAFT, invalidates old cycle responses and stops when inactive or unmounted', async () => {
    const { selected, active } = setup()
    await vi.advanceTimersByTimeAsync(4000)
    expect(mocks.cycle).not.toHaveBeenCalled()
    selected.value = { ...initial, projects: [{ ...project, status: 'STARTING' }] }
    await nextTick()
    const response = deferred<PerformanceCycle>()
    mocks.cycle.mockReturnValue(response.promise)
    await vi.advanceTimersByTimeAsync(2000)
    selected.value = { ...initial, id: 2, projects: [] }
    await nextTick()
    response.resolve({ ...initial, projects: [{ ...project, status: 'STARTED' }] })
    await flushPromises()
    expect(selected.value?.id).toBe(2)
    selected.value = { ...initial, projects: [{ ...project, status: 'STARTING' }] }
    active.value = false
    await nextTick()
    await vi.advanceTimersByTimeAsync(6000)
    expect(mocks.cycle).toHaveBeenCalledTimes(1)
    active.value = true
    await nextTick()
    wrappers[0].unmount()
    await vi.advanceTimersByTimeAsync(6000)
    expect(mocks.cycle).toHaveBeenCalledTimes(1)
  })

  it('ignores a late preview after switching cycles', async () => {
    const { state, selected } = setup()
    const response = deferred<PerformanceProject>()
    mocks.get.mockReturnValue(response.promise)
    const request = state.startProject(project)
    selected.value = { ...initial, id: 2 }
    await nextTick()
    response.resolve(project)
    await request
    expect(state.open.value).toBe(false)
    expect(state.details.value).toEqual([])
    expect(mocks.workflow).not.toHaveBeenCalled()
  })

  it('blocks unauthorized, incomplete and already starting projects', async () => {
    const denied = setup(initial, false)
    await denied.state.startProject(project)
    const allowed = setup()
    await allowed.state.startProject({ ...project, status: 'STARTING' })
    await allowed.state.startProject({ ...project, configuration_completed: false })
    expect(mocks.get).not.toHaveBeenCalled()
    expect(mocks.start).not.toHaveBeenCalled()
  })
})
