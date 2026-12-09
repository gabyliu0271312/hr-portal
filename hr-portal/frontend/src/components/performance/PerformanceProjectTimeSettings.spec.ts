import { defineComponent, h, ref } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { PerformanceProjectFlowSettings, PerformanceWorkflowNode } from '@/api/performance'
import PerformanceProjectFlowSettingsComponent from './PerformanceProjectFlowSettings.vue'
import PerformanceProjectTimeSettings from './PerformanceProjectTimeSettings.vue'
import PerformanceDateTimeField from './PerformanceDateTimeField.vue'
import { createCalibrationPhaseId, initializeCalibrationNodes, ensureCalibrationPhaseIds, projectCalibrationRangeError, projectDeadlineError, projectFlowWithUtcTimes, projectNodeTimeError, projectStartLocked, projectTimeTimestamp, syncCalibrationPhaseTimes } from './performanceProjectCalibration'

const node = { node_id: 'calibration', node_type: 'calibration', name: '校准环节', order: 1 } as PerformanceWorkflowNode
const first = { start_at: '2026-10-01T09:00', end_at: '2026-10-05T18:00' }
const second = { start_at: '2026-10-06T09:00', end_at: '2026-10-10T18:00' }
function settings(): PerformanceProjectFlowSettings {
  return {
    node_settings: { calibration: { calibration: { force_distribution_enabled: false, phases: [
      { phase_id: 'first', rules: [] }, { phase_id: 'second', rules: [] },
    ] } } },
    node_times: { calibration: { start_at: first.start_at, end_at: second.end_at, phase_times: { first: { ...first }, second: { ...second } } } },
  }
}
function timeComponent(value = settings(), projectStatus = 'DRAFT') {
  return mount(PerformanceProjectTimeSettings, { props: { nodes: [node], projectStatus, nodeSettings: value.node_settings, modelValue: value.node_times } })
}

describe('elapsed node time controls', () => {
  afterEach(() => vi.useRealTimers())

  function freezeTime() {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-06T04:00:00Z'))
  }

  it.each([undefined, 'DRAFT', 'ARCHIVED'])('keeps elapsed starts editable for status %s without changing deadline badges', async projectStatus => {
    freezeTime()
    const nodes = [
      { ...node, node_id: 'evaluation', node_type: 'evaluation' },
      { ...node, node_id: 'result', node_type: 'result_view' },
      node,
    ] as PerformanceWorkflowNode[]
    const value = settings()
    value.node_times.evaluation = { start_at: '2026-11-05T09:00', end_at: '2026-11-06T11:59' }
    value.node_times.result = { start_at: '2026-11-05T09:00', end_at: '', appeal_deadline: '2026-11-06T11:59' }
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, projectStatus, nodeSettings: value.node_settings, modelValue: value.node_times } })
    expect(wrapper.findAll('input').every(field => !(field.element as HTMLInputElement).disabled)).toBe(true)
    expect(wrapper.findAll('.performance-date-time-field__trigger').every(field => !(field.element as HTMLButtonElement).disabled)).toBe(true)
    expect(wrapper.findAll('.time-node-deadline')).toHaveLength(3)
    await wrapper.get('#evaluation-start').setValue('2026-11-04 09:00')
    await wrapper.get('#result-start').setValue('2026-11-04 10:00')
    await wrapper.get('#calibration-first-start').setValue('2026-09-30 09:00')
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(emitted.evaluation.start_at).toBe('2026-11-04T09:00')
    expect(emitted.result.start_at).toBe('2026-11-04T10:00')
    expect(emitted.calibration.phase_times!.first.start_at).toBe('2026-09-30T09:00')
    await wrapper.get('.performance-date-time-field__trigger').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('[role=dialog]')).not.toBeNull()
    wrapper.unmount()
  })

  it('reacts to project status changes without altering the configured time', async () => {
    freezeTime()
    const wrapper = timeComponent()
    const starts = () => wrapper.findAllComponents(PerformanceDateTimeField).filter(field => field.props('timeRole') === 'start')
    expect(starts().every(field => !field.props('disabled'))).toBe(true)
    await wrapper.setProps({ projectStatus: 'STARTED' })
    expect(starts().every(field => field.props('disabled'))).toBe(true)
    await wrapper.setProps({ projectStatus: 'DRAFT' })
    expect(starts().every(field => !field.props('disabled'))).toBe(true)
    expect(wrapper.get('#calibration-first-start').element).toHaveProperty('value', '2026-10-01 09:00')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('disables elapsed starts in Beijing time, keeps future and empty starts editable, and refreshes at the boundary', async () => {
    freezeTime()
    const nodes = ['past', 'future', 'empty', 'invalid'].map((id, index) => ({ ...node, node_id: id, node_type: 'evaluation', order: index }))
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, projectStatus: 'STARTED', modelValue: {
      past: { start_at: '2026-11-06T11:59', end_at: '2026-11-07T18:00' },
      future: { start_at: '2026-11-06T12:01', end_at: '2026-11-07T18:00' },
      empty: { start_at: '', end_at: '' },
      invalid: { start_at: 'invalid', end_at: 'invalid' },
    } } })
    expect((wrapper.get('#past-start').element as HTMLInputElement).disabled).toBe(true)
    expect((wrapper.get('#future-start').element as HTMLInputElement).disabled).toBe(false)
    expect((wrapper.get('#empty-start').element as HTMLInputElement).disabled).toBe(false)
    expect((wrapper.get('#invalid-start').element as HTMLInputElement).disabled).toBe(false)
    await wrapper.findAll('.performance-date-time-field__trigger')[0].trigger('click')
    expect(wrapper.findComponent(PerformanceDateTimeField).find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('.time-node-deadline').exists()).toBe(false)
    const headings = wrapper.findAll('.time-node-heading')
    expect(headings[0].get('h2 + .ui-tag').text()).toBe('进行中')
    expect(headings[0].get('.ui-tag').classes()).toContain('ui-tag--blue')
    expect(headings[1].get('h2 + .ui-tag').text()).toBe('未开始')
    await vi.advanceTimersByTimeAsync(60_000)
    expect(headings[1].get('h2 + .ui-tag').text()).toBe('进行中')
    expect((wrapper.get('#future-start').element as HTMLInputElement).disabled).toBe(true)
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('marks expired nodes and allows extending the deadline to remove the badge without unlocking the start', async () => {
    freezeTime()
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [{ ...node, node_id: 'evaluation', node_type: 'evaluation' }], projectStatus: 'STARTED', modelValue: {
      evaluation: { start_at: '2026-11-05T09:00', end_at: '2026-11-06T11:59' },
    } } })
    expect(wrapper.get('.time-node-header .time-node-deadline').text()).toBe('已截止')
    expect((wrapper.get('#evaluation-end').element as HTMLInputElement).disabled).toBe(false)
    await wrapper.get('#evaluation-end').setValue('2026-11-07 18:00')
    expect(wrapper.find('.time-node-deadline').exists()).toBe(false)
    expect((wrapper.get('#evaluation-start').element as HTMLInputElement).disabled).toBe(true)
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(emitted.evaluation).toEqual({ start_at: '2026-11-05T09:00', end_at: '2026-11-07T18:00' })
    wrapper.unmount()
  })

  it('uses appeal and reconsideration deadlines and respects explicit timestamp offsets', () => {
    freezeTime()
    const nodes = ['result_view', 'result_reconsideration'].map((type, index) => ({ ...node, node_id: type, node_type: type, order: index }))
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, projectStatus: 'STARTED', modelValue: {
      result_view: { start_at: '2026-11-06T03:00:00Z', end_at: '', appeal_deadline: '2026-11-06T11:59:00+08:00' },
      result_reconsideration: { start_at: '', end_at: '2026-11-06T03:59:00Z' },
    } } })
    expect(wrapper.findAll('.time-node-deadline')).toHaveLength(2)
    expect((wrapper.get('#result_view-start').element as HTMLInputElement).disabled).toBe(true)
    expect((wrapper.get('#result_view-appeal-deadline').element as HTMLInputElement).disabled).toBe(false)
    expect((wrapper.get('#result_reconsideration-end').element as HTMLInputElement).disabled).toBe(false)
    wrapper.unmount()
  })

  it('locks calibration starts independently and marks the node only when its last phase has ended', async () => {
    freezeTime()
    const value = settings()
    value.node_times.calibration.phase_times = {
      first: { start_at: '2026-11-05T09:00', end_at: '2026-11-06T11:00' },
      second: { start_at: '2026-11-06T13:00', end_at: '2026-11-07T18:00' },
    }
    const wrapper = timeComponent(value, 'STARTED')
    const fields = wrapper.findAllComponents(PerformanceDateTimeField)
    expect(fields.map(field => field.props('disabled'))).toEqual([true, false, false, false])
    expect(wrapper.find('.time-node-deadline').exists()).toBe(false)
    vi.setSystemTime(new Date('2026-11-07T10:00:00Z'))
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.get('.time-node-deadline').text()).toBe('已截止')
    expect(fields.map(field => field.props('disabled'))).toEqual([true, false, true, false])
    wrapper.unmount()
  })
})

describe('result communication deadline advisory', () => {
  it('describes only the communication deadline, tracks the result start, and does not mark valid overlap as invalid', async () => {
    const nodes = [{ ...node, node_id: 'communication', node_type: 'result_communication' }, { ...node, node_id: 'result', node_type: 'result_view' }]
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, modelValue: {
      communication: { start_at: '2099-01-01T09:00', end_at: '2099-01-03T10:00' },
      result: { start_at: '2099-01-03T01:00Z', end_at: '', appeal_deadline: '2099-01-04T18:00' },
    } } })
    const input = wrapper.get('#communication-end')
    const warning = () => wrapper.find('#communication-deadline-warning')
    expect(warning().text()).toBe('此截止时间晚于查看绩效结果的开始时间，绩效结果可能在本环节截止前开通')
    expect(input.attributes('aria-describedby')).toBe('communication-deadline-warning')
    expect(input.attributes('aria-invalid')).not.toBe('true')
    expect(wrapper.findAll('.performance-form-item__warning')).toHaveLength(1)
    await wrapper.get('#result-start').setValue('2099-01-03 10:00')
    expect(warning().exists()).toBe(false)
    expect(input.attributes('aria-describedby')).toBeUndefined()
    await wrapper.get('#result-start').setValue('2099-01-03 09:59')
    expect(warning().exists()).toBe(true)
    await input.setValue('2098-12-31 09:00')
    expect(warning().exists()).toBe(false)
    expect(input.attributes('aria-describedby')).toBe('communication-deadline-error')
    wrapper.unmount()
  })
})

describe('deadline validation', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-06T04:00:00Z')) })
  afterEach(() => vi.useRealTimers())

  it.each(['evaluation', 'result_view', 'result_reconsideration', 'calibration'])('shows a shared field error directly below the %s deadline and clears it when corrected', async type => {
    const field = type === 'result_view' ? 'appeal_deadline' : 'end_at'
    const timing = { start_at: '2026-11-05T09:00', end_at: '', [field]: '2026-11-06T11:59' }
    const value: PerformanceProjectFlowSettings = type === 'calibration' ? { node_times: { target: { ...timing, phase_times: { first: { ...timing } } } }, node_settings: { target: { calibration: { phases: [{ phase_id: 'first', rules: [] }], force_distribution_enabled: false } } } } : { node_times: { target: timing }, node_settings: {} }
    const nodes = [{ ...node, node_id: 'target', node_type: type }] as PerformanceWorkflowNode[]
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, modelValue: value.node_times, nodeSettings: value.node_settings } })
    const end = wrapper.findAllComponents(PerformanceDateTimeField).find(item => item.props('timeRole') === 'end')!
    const errorId = end.props('describedBy')!
    expect(end.props('invalid')).toBe(true)
    expect(wrapper.get(`#${errorId}`).text()).toContain('不能早于当前时间')
    expect(end.get('input').attributes('aria-invalid')).toBe('true')
    expect(end.element.closest('.performance-form-item')?.querySelector('.performance-form-item__error')?.id).toBe(errorId)
    expect(projectNodeTimeError(nodes, value as PerformanceProjectFlowSettings)).toContain('不能早于当前时间')
    await end.get('input').setValue('2026-11-07 18:00')
    expect(end.props('invalid')).toBe(false)
    expect(wrapper.find(`#${errorId}`).exists()).toBe(false)
    wrapper.unmount()
  })

  it('revalidates the end when the start changes and at the current-time boundary', async () => {
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [{ ...node, node_id: 'evaluation', node_type: 'evaluation' }], modelValue: { evaluation: { start_at: '2026-11-05T09:00', end_at: '2026-11-06T12:00' } } } })
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.get('#evaluation-deadline-error').text()).toBe('截止时间不能早于当前时间')
    await wrapper.get('#evaluation-end').setValue('2026-11-07 18:00')
    await wrapper.get('#evaluation-start').setValue('2026-11-08 09:00')
    expect(wrapper.get('#evaluation-deadline-error').text()).toBe('截止时间必须晚于开始时间')
    await wrapper.get('#evaluation-start').setValue('2026-11-05 09:00')
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['STARTED', 'ARCHIVED'])('allows historical deadlines for existing nodes in %s but preserves ordering errors', async projectStatus => {
    const value = settings()
    const nodes = ['evaluation', 'result_view', 'result_reconsideration'].map((type, index) => ({ ...node, node_id: type, node_type: type, order: index + 1 })) as PerformanceWorkflowNode[]
    for (const target of nodes) value.node_times[target.node_id!] = { start_at: '2026-11-05T09:00', end_at: '2026-11-06T11:59', appeal_deadline: '2026-11-06T11:59' }
    value.node_times.result_reconsideration.end_at = '2026-11-06T11:59:30'
    nodes.push(node)
    const baseline = projectFlowWithUtcTimes(value)
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, projectStatus, baselineFlowSettings: baseline, modelValue: value.node_times, nodeSettings: value.node_settings } })
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    expect(wrapper.findAll('.time-node-deadline')).toHaveLength(4)
    expect(projectNodeTimeError(nodes, value, Date.now(), projectStatus, baseline)).toBe('')
    await wrapper.get('#evaluation-end').setValue('2026-11-04 09:00')
    expect(wrapper.get('#evaluation-deadline-error').text()).toBe('截止时间必须晚于开始时间')
    value.node_times.evaluation.end_at = '2026-11-04T09:00'
    expect(projectNodeTimeError(nodes, value, Date.now(), projectStatus, baseline)).toContain('必须晚于开始时间')
    wrapper.unmount()
  })

  it('validates only new calibration phases against now and refreshes the saved baseline', async () => {
    const value = settings()
    const baseline = JSON.parse(JSON.stringify(value))
    value.node_settings.calibration.calibration!.phases.push({ phase_id: 'new', rules: [] })
    value.node_times.calibration.phase_times!.new = { start_at: '2026-11-05T09:00', end_at: '2026-11-06T11:59' }
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [node], projectStatus: 'STARTED', baselineFlowSettings: baseline, modelValue: value.node_times, nodeSettings: value.node_settings } })
    expect(wrapper.findAll('[aria-invalid="true"]')).toHaveLength(1)
    expect(wrapper.get('#calibration-new-error').text()).toBe('截止时间不能早于当前时间')
    expect(projectNodeTimeError([node], value, Date.now(), 'STARTED', baseline)).toContain('第 3 阶段')
    await wrapper.get('#calibration-new-end').setValue('2026-11-07 18:00')
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    value.node_times.calibration.phase_times!.new.end_at = '2026-11-07T18:00'
    expect(projectNodeTimeError([node], value, Date.now(), 'STARTED', baseline)).toBe('')
    await wrapper.setProps({ baselineFlowSettings: JSON.parse(JSON.stringify(value)) })
    vi.setSystemTime(new Date('2026-11-08T04:00:00Z'))
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    expect(projectNodeTimeError([node], value, Date.now(), 'STARTED', value)).toBe('')
    wrapper.unmount()
  })

  it('uses Beijing timestamps, accepts now exactly and preserves strict start/end ordering', () => {
    expect(projectDeadlineError('2026-11-05T09:00', '2026-11-06T12:00')).toBe('')
    expect(projectDeadlineError('2026-11-05T09:00', '2026-11-06T03:59:00Z')).toBe('截止时间不能早于当前时间')
    expect(projectDeadlineError('2026-11-06T12:01', '2026-11-06T04:01:00Z')).toBe('截止时间必须晚于开始时间')
  })
})

describe('saved baseline and complete time rules', () => {
  const evaluation = { ...node, node_id: 'evaluation', node_type: 'evaluation' } as PerformanceWorkflowNode
  const view = { ...node, node_id: 'view', node_type: 'result_view' } as PerformanceWorkflowNode
  const processing = { ...node, node_id: 'processing', node_type: 'result_reconsideration' } as PerformanceWorkflowNode
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-06T04:00:00Z')) })
  afterEach(() => vi.useRealTimers())

  it('does not self-lock unsaved past starts, locks only after saved baseline advances, and uses raw UTC baseline', async () => {
    const value: PerformanceProjectFlowSettings = { node_settings: {}, node_times: { evaluation: { start_at: '2026-11-06T13:00', end_at: '2026-11-07T18:00' } } }
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [evaluation], projectStatus: 'STARTED', baselineFlowSettings: projectFlowWithUtcTimes(value), modelValue: value.node_times } })
    await wrapper.get('#evaluation-start').setValue('2026-11-06 11:00')
    expect(wrapper.get('#evaluation-start').element).toHaveProperty('disabled', false)
    expect(wrapper.get('.performance-date-time-field__trigger').element).toHaveProperty('disabled', false)
    await wrapper.get('#evaluation-start').setValue('2026-11-06 10:00')
    value.node_times.evaluation.start_at = '2026-11-06T10:00'
    await wrapper.setProps({ baselineFlowSettings: projectFlowWithUtcTimes(value) })
    expect(wrapper.get('#evaluation-start').element).toHaveProperty('disabled', true)
    expect(projectStartLocked('STARTED', '2026-11-07T09:00', Date.now(), { node_settings: {}, node_times: { evaluation: { start_at: '2026-11-06T03:00:00', end_at: '' } } }, 'evaluation')).toBe(true)
    expect(projectStartLocked('ARCHIVED', value.node_times.evaluation.start_at, Date.now(), projectFlowWithUtcTimes(value), 'evaluation')).toBe(false)
    wrapper.unmount()
  })

  it.each(['evaluation', 'result_view', 'calibration'])('requires now for unstarted saved %s deadlines even when the draft start becomes past', async type => {
    const target = { ...evaluation, node_type: type }
    const value: PerformanceProjectFlowSettings = { node_settings: type === 'calibration' ? { evaluation: { calibration: { force_distribution_enabled: false, phases: [{ phase_id: 'future', rules: [] }] } } } : {}, node_times: { evaluation: { start_at: '2026-11-06T13:00', end_at: '2026-11-07T18:00', appeal_deadline: '2026-11-07T18:00', ...(type === 'calibration' ? { phase_times: { future: { start_at: '2026-11-06T13:00', end_at: '2026-11-07T18:00' } } } : {}) } } }
    const baseline = projectFlowWithUtcTimes(value)
    const time = type === 'calibration' ? value.node_times.evaluation.phase_times!.future : value.node_times.evaluation
    time.start_at = '2026-11-06T10:00'
    time.end_at = '2026-11-06T11:00'
    value.node_times.evaluation.appeal_deadline = time.end_at
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [target], projectStatus: 'STARTED', nodeSettings: value.node_settings, baselineFlowSettings: baseline, modelValue: value.node_times } })
    expect(wrapper.text()).toContain('不能早于当前时间')
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[0].props('disabled')).toBe(false)
    expect(projectNodeTimeError([target], value, Date.now(), 'STARTED', baseline)).toContain('不能早于当前时间')
    wrapper.unmount()
  })

  it('keeps new calibration starts editable, requires their future ends, and locks saved starts at their own boundary', async () => {
    const value = settings()
    value.node_times.calibration.phase_times!.second = { start_at: '2026-11-06T12:01', end_at: '2026-11-07T18:00' }
    const baseline = projectFlowWithUtcTimes(value)
    value.node_settings.calibration.calibration!.phases.push({ phase_id: 'new', rules: [] })
    value.node_times.calibration.phase_times!.new = { start_at: '2026-11-06T10:00', end_at: '2026-11-06T11:00' }
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [node], nodeSettings: value.node_settings, modelValue: value.node_times, baselineFlowSettings: baseline, projectStatus: 'STARTED' } })
    expect(wrapper.get('#calibration-new-start').element).toHaveProperty('disabled', false)
    expect(wrapper.get('#calibration-new-error').text()).toContain('不能早于当前时间')
    expect(wrapper.get('#calibration-second-start').element).toHaveProperty('disabled', false)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(wrapper.get('#calibration-second-start').element).toHaveProperty('disabled', true)
    expect(wrapper.get('#calibration-new-start').element).toHaveProperty('disabled', false)
    wrapper.unmount()
  })

  it('rejects overlap on both phase ends, allows touching ranges and ignores order and other nodes', async () => {
    const value = settings()
    value.node_times.calibration.phase_times!.second.start_at = first.end_at
    expect(projectNodeTimeError([node], value, Date.now(), 'ARCHIVED')).toBe('')
    value.node_times.calibration.phase_times!.second.start_at = '2026-10-05T17:59'
    const wrapper = timeComponent(value, 'ARCHIVED')
    expect(wrapper.get('#calibration-first-error').text()).toBe('校准阶段起止时间不能重叠')
    expect(wrapper.get('#calibration-second-error').text()).toBe('校准阶段起止时间不能重叠')
    expect(projectCalibrationRangeError([node], value)).toContain('不能重叠')
    await wrapper.get('#calibration-second-start').setValue('2026-10-05 18:00')
    expect(wrapper.find('[aria-invalid="true"]').exists()).toBe(false)
    wrapper.unmount()
    value.node_times.calibration.phase_times!.second.start_at = first.end_at
    value.node_settings.calibration.calibration!.phases.reverse()
    value.node_settings.other = structuredClone(value.node_settings.calibration)
    value.node_times.other = structuredClone(value.node_times.calibration)
    value.node_times.evaluation = { ...first }
    expect(projectNodeTimeError([node, { ...node, node_id: 'other' }, evaluation], value, Date.now(), 'ARCHIVED')).toBe('')
  })

  it('skips blank phase dates before the time step but completion still requires them and checks filled invalid values', () => {
    const value = settings()
    value.node_times.calibration.phase_times!.second = { start_at: '', end_at: '' }
    expect(projectCalibrationRangeError([node], value)).toBe('')
    expect(projectNodeTimeError([node], value, Date.now(), 'ARCHIVED')).toContain('不能为空')
    value.node_times.calibration.phase_times!.second = { start_at: 'invalid', end_at: '' }
    expect(projectCalibrationRangeError([node], value)).toContain('格式不正确')
    value.node_times.calibration.phase_times!.second = { start_at: second.start_at, end_at: second.start_at }
    expect(projectCalibrationRangeError([node], value)).toContain('必须晚于开始时间')
  })

  it('validates processing after all appeal deadlines and not before every view start, without adding a processing start', async () => {
    const otherView = { ...view, node_id: 'other-view' }
    const value: PerformanceProjectFlowSettings = { node_settings: {}, node_times: {
      view: { start_at: '2026-11-06T12:00', end_at: '', appeal_deadline: '2026-11-06T13:00' },
      'other-view': { start_at: '2026-11-06T12:00', end_at: '', appeal_deadline: '2026-11-06T14:00' },
      processing: { start_at: '', end_at: '2026-11-06T14:00' },
    } }
    const nodes = [view, otherView, processing]
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes, modelValue: value.node_times, projectStatus: 'ARCHIVED' } })
    expect(wrapper.find('#processing-start').exists()).toBe(false)
    expect(wrapper.get('#processing-deadline-error').text()).toBe('处理复议截止时间必须晚于发起复议截止时间')
    expect(projectNodeTimeError(nodes, value, Date.now(), 'ARCHIVED')).toContain('必须晚于发起复议截止时间')
    await wrapper.get('#processing-end').setValue('2026-11-06 14:01')
    expect(wrapper.find('#processing-deadline-error').exists()).toBe(false)
    value.node_times.processing.end_at = '2026-11-06T14:01'
    value.node_times['other-view'].start_at = '2026-11-06T15:00'
    value.node_times['other-view'].appeal_deadline = ''
    await wrapper.setProps({ modelValue: structuredClone(value.node_times) })
    expect(wrapper.get('#processing-deadline-error').text()).toBe('处理复议截止时间不能早于结果查看开始时间')
    value.node_times['other-view'].start_at = '2026-11-06T14:01'
    await wrapper.setProps({ modelValue: structuredClone(value.node_times) })
    expect(wrapper.find('#processing-deadline-error').exists()).toBe(false)
    wrapper.unmount()
  })

  it('retains the no-start historical processing boundary when the saved node has no start', () => {
    const value: PerformanceProjectFlowSettings = { node_settings: {}, node_times: { processing: { start_at: '', end_at: '2026-11-06T11:00' } } }
    expect(projectNodeTimeError([processing], value, Date.now(), 'STARTED', projectFlowWithUtcTimes(value))).toBe('')
    expect(projectNodeTimeError([processing], value, Date.now(), 'STARTED', { node_settings: {}, node_times: {} })).toContain('不能早于当前时间')
  })

  it.each(['2026-02-30T09:00', '2026-13-01T09:00', '2026-11-06T25:00', '2026-11-06T09:61', '2026-11-06'])('rejects invalid calendar/time values %s', value => {
    expect(Number.isNaN(projectTimeTimestamp(value))).toBe(true)
    expect(projectDeadlineError('', value)).toContain('格式不正确')
  })

  it('compares mixed timezone phase ranges consistently and accepts an adjacent boundary', () => {
    const value = settings()
    value.node_times.calibration.phase_times!.first = { start_at: '2026-11-06T09:00', end_at: '2026-11-06T02:00:00Z' }
    value.node_times.calibration.phase_times!.second = { start_at: '2026-11-06T10:00+08:00', end_at: '2026-11-06T11:00' }
    expect(projectCalibrationRangeError([node], value)).toBe('')
    value.node_times.calibration.phase_times!.second.start_at = '2026-11-06T01:59:00Z'
    expect(projectCalibrationRangeError([node], value)).toContain('不能重叠')
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(value.node_times.calibration.start_at).toBe('2026-11-06T09:00')
    expect(value.node_times.calibration.end_at).toBe('2026-11-06T11:00')
  })

  it.each(['evaluation', 'result_view', 'result_reconsideration', 'calibration'])('locates required and malformed %s fields with shared error markup', async type => {
    const target = { ...evaluation, node_type: type }
    const value = { node_settings: type === 'calibration' ? { evaluation: { calibration: { force_distribution_enabled: false, phases: [{ phase_id: 'first', rules: [] }] } } } : {}, node_times: { evaluation: { start_at: '', end_at: '', appeal_deadline: '', ...(type === 'calibration' ? { phase_times: { first: { start_at: '', end_at: '' } } } : {}) } } } as PerformanceProjectFlowSettings
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [target], showValidation: true, nodeSettings: value.node_settings, modelValue: value.node_times } })
    const fields = wrapper.findAllComponents(PerformanceDateTimeField)
    expect(fields).toHaveLength(type === 'result_reconsideration' ? 1 : 2)
    for (const field of fields) {
      expect(field.props('invalid')).toBe(true)
      expect(wrapper.get(`#${field.props('describedBy')}`).text()).toContain('不能为空')
    }
    expect(projectNodeTimeError([target], value)).toContain('不能为空')
    const end = fields.at(-1)!
    await end.get('input').setValue('2026-02-30 09:00')
    expect(wrapper.get(`#${end.props('describedBy')}`).text()).toContain('格式不正确')
    wrapper.unmount()
  })

  it('preserves invalid manually typed start and end values in the draft and marks the exact fields', async () => {
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [evaluation], showValidation: true, modelValue: { evaluation: { start_at: '2026-11-07T09:00', end_at: '2026-11-08T18:00' } } } })
    await wrapper.get('#evaluation-start').setValue('2026-02-30 09:00')
    expect(wrapper.get('#evaluation-start-error').text()).toBe('开始时间格式不正确')
    await wrapper.get('#evaluation-end').setValue('not a date')
    expect(wrapper.get('#evaluation-deadline-error').text()).toBe('截止时间格式不正确')
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(emitted.evaluation).toEqual({ start_at: '2026-02-30T09:00', end_at: 'not a date' })
    await wrapper.get('#evaluation-start').setValue('')
    await wrapper.get('#evaluation-end').setValue('')
    expect(wrapper.get('#evaluation-start-error').text()).toBe('开始时间不能为空')
    expect(wrapper.get('#evaluation-deadline-error').text()).toBe('截止时间不能为空')
    wrapper.unmount()
  })
})

describe('calibration phase time linkage', () => {
  it('creates stable IDs without requiring crypto.randomUUID', () => {
    expect(createCalibrationPhaseId(() => 'native-id')).toBe('native-id')
    expect(createCalibrationPhaseId(null)).toMatch(/^phase-[a-z0-9]+-[a-z0-9]+$/)
  })

  it('initializes one phase for an unconfigured project without changing unrelated nodes', () => {
    const value: PerformanceProjectFlowSettings = { node_settings: {}, node_times: {} }
    initializeCalibrationNodes([node, { ...node, node_id: 'invite', node_type: 'reviewer_360_invite' }], value)
    expect(value.node_settings.calibration.calibration!.phases).toHaveLength(1)
    expect(value.node_times.calibration.phase_times).toEqual({ 'phase-1': { start_at: '', end_at: '' } })
    expect(value.node_settings.invite).toBeUndefined()
    const wrapper = timeComponent(value)
    expect(wrapper.findAllComponents(PerformanceDateTimeField)).toHaveLength(2)
    wrapper.unmount()
  })

  it('preserves explicitly empty calibration phases and rules during display initialization', () => {
    const value = settings()
    initializeCalibrationNodes([node], value)
    expect(value.node_settings.calibration.calibration!.phases.map(phase => phase.rules)).toEqual([[], []])
    value.node_settings.calibration.calibration!.phases = []
    initializeCalibrationNodes([node], value)
    expect(value.node_settings.calibration.calibration!.phases).toEqual([])
  })

  it('does not mark legacy display initialization as a user edit', async () => {
    const wrapper = timeComponent({ node_settings: settings().node_settings, node_times: { calibration: { ...first } } })
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('renders one date pair per phase, not per rule', () => {
    const value = settings()
    value.node_settings.calibration.calibration!.phases[0].rules = [{ subject_type: 'PERSON', operator: 'INCLUDE', scope: 'PROJECT_ALL', allow_authorize: false }]
    const wrapper = timeComponent(value)
    expect(wrapper.findAll('.calibration-time-phase h3').map(item => item.text())).toEqual(['第 1 阶段', '第 2 阶段'])
    expect(wrapper.findAllComponents(PerformanceDateTimeField)).toHaveLength(4)
    expect(wrapper.getComponent(PerformanceDateTimeField).props('modelValue')).toBe(first.start_at)
    wrapper.unmount()
  })

  it('emits phase dates and derives the enclosing node range', async () => {
    const value = settings()
    const wrapper = timeComponent(value)
    wrapper.findAllComponents(PerformanceDateTimeField)[3].vm.$emit('update:modelValue', '2026-10-12T18:00')
    await flushPromises()
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(emitted.calibration.phase_times!.second.end_at).toBe('2026-10-12T18:00')
    expect(emitted.calibration.start_at).toBe(first.start_at)
    expect(emitted.calibration.end_at).toBe('2026-10-12T18:00')
    expect(value.node_times.calibration.phase_times!.second.end_at).toBe(second.end_at)
    wrapper.unmount()
  })

  it('retains surviving dates after deleting the first phase and reopens correctly', async () => {
    const value = settings()
    const wrapper = timeComponent(value)
    const next = structuredClone(value)
    next.node_settings.calibration.calibration!.phases.splice(0, 1)
    await wrapper.setProps({ nodeSettings: next.node_settings })
    expect(wrapper.findAll('.calibration-time-phase')).toHaveLength(1)
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[0].props('modelValue')).toBe(second.start_at)
    const times = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(Object.keys(times.calibration.phase_times!)).toEqual(['second'])
    expect(times.calibration.start_at).toBe(second.start_at)
    const reopened = timeComponent({ node_settings: next.node_settings, node_times: JSON.parse(JSON.stringify(times)) })
    expect(reopened.findAllComponents(PerformanceDateTimeField)[1].props('modelValue')).toBe(second.end_at)
    wrapper.unmount()
    reopened.unmount()
  })

  it('adds an empty time pair without copying dates from another phase', async () => {
    const value = settings()
    const wrapper = timeComponent(value)
    const next = structuredClone(value.node_settings)
    next.calibration.calibration!.phases.push({ phase_id: 'third', rules: [] })
    await wrapper.setProps({ nodeSettings: next })
    expect(wrapper.findAllComponents(PerformanceDateTimeField)).toHaveLength(6)
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[4].props('modelValue')).toBe('')
    const times = wrapper.emitted('update:modelValue')!.at(-1)![0] as PerformanceProjectFlowSettings['node_times']
    expect(times.calibration.phase_times!.first).toEqual(first)
    expect(times.calibration.start_at).toBe('')
    wrapper.unmount()
  })

  it('migrates legacy dates only into the first phase and persists stable phase keys', () => {
    const value = settings()
    value.node_settings.calibration.calibration!.phases.forEach(phase => { delete phase.phase_id })
    value.node_times.calibration = { ...first }
    ensureCalibrationPhaseIds(value.node_settings)
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(value.node_times.calibration.phase_times).toEqual({ 'phase-1': first, 'phase-2': { start_at: '', end_at: '' } })
    value.node_settings.calibration.calibration!.phases.splice(0, 1)
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(Object.keys(value.node_times.calibration.phase_times!)).toEqual(['phase-2'])
  })

  it('links actual flow and time components through the same parent state', async () => {
    const state = ref(settings())
    const wrapper = mount(defineComponent({ setup: () => () => [
      h(PerformanceProjectFlowSettingsComponent, { nodes: [node], modelValue: state.value, 'onUpdate:modelValue': value => { state.value = value } }),
      h(PerformanceProjectTimeSettings, { nodes: [node], nodeSettings: state.value.node_settings, modelValue: state.value.node_times, 'onUpdate:modelValue': value => { state.value.node_times = value } }),
    ] }))
    await wrapper.get('.add-phase').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.calibration-time-phase')).toHaveLength(3)
    expect(wrapper.getComponent(PerformanceProjectFlowSettingsComponent).findComponent(PerformanceDateTimeField).exists()).toBe(false)
    const addedId = state.value.node_settings.calibration.calibration!.phases[2].phase_id!
    expect(state.value.node_times.calibration.phase_times![addedId]).toEqual({ start_at: '', end_at: '' })
    const dates = wrapper.getComponent(PerformanceProjectTimeSettings).findAllComponents(PerformanceDateTimeField)
    dates[4].vm.$emit('update:modelValue', '2026-10-11T09:00')
    dates[5].vm.$emit('update:modelValue', '2026-10-12T18:00')
    await flushPromises()
    const reopened = timeComponent(JSON.parse(JSON.stringify(state.value)))
    expect(reopened.findAllComponents(PerformanceDateTimeField)[4].props('modelValue')).toBe('2026-10-11T09:00')
    expect(reopened.findAllComponents(PerformanceDateTimeField)[5].props('modelValue')).toBe('2026-10-12T18:00')
    reopened.unmount()
    await wrapper.findAll('.phase-heading .performance-icon-button')[0].trigger('click')
    await flushPromises()
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(wrapper.findAll('.calibration-time-phase')).toHaveLength(2)
    expect(state.value.node_times.calibration.phase_times!.second).toEqual(second)
    expect(state.value.node_times.calibration.phase_times!.first).toBeUndefined()
    wrapper.unmount()
  })

  it('rejects incomplete or reversed phases and labels the offending phase', () => {
    const value = settings()
    expect(projectNodeTimeError([node], value, Date.parse('2026-09-01T00:00:00Z'))).toBe('')
    value.node_times.calibration.phase_times!.second.end_at = ''
    expect(projectNodeTimeError([node], value, Date.parse('2026-09-01T00:00:00Z'))).toContain('第 2 阶段')
    value.node_times.calibration.phase_times!.second.end_at = second.start_at
    expect(projectNodeTimeError([node], value, Date.parse('2026-09-01T00:00:00Z'))).toContain('截止时间必须晚于开始时间')
    const wrapper = timeComponent(value)
    expect(wrapper.get('#calibration-second-error').text()).toBe('截止时间必须晚于开始时间')
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[3].props('invalid')).toBe(true)
    wrapper.unmount()
  })

  it('compares timestamps instead of mixing local and UTC string order', () => {
    const value = settings()
    value.node_times.calibration.phase_times!.second = { start_at: '2026-10-06T09:00+08:00', end_at: '2026-10-06T02:00Z' }
    expect(projectNodeTimeError([node], value, Date.parse('2026-09-01T00:00:00Z'))).toBe('')
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(value.node_times.calibration.end_at).toBe('2026-10-06T02:00Z')
  })

  it('preserves phase dates when phases are reordered', () => {
    const value = settings()
    value.node_settings.calibration.calibration!.phases.reverse()
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    const wrapper = timeComponent(value)
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[0].props('modelValue')).toBe(second.start_at)
    expect(wrapper.findAllComponents(PerformanceDateTimeField)[2].props('modelValue')).toBe(first.start_at)
    wrapper.unmount()
  })

  it('drops orphan phase_times not backed by any calibration node', () => {
    const value = settings()
    value.node_times.orphan = { start_at: '2026-10-01T00:00', end_at: '2026-10-02T00:00', phase_times: { 'phase-1': { start_at: '2026-10-01T00:00', end_at: '2026-10-02T00:00' } } }
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(value.node_times.orphan.phase_times).toBeUndefined()
    expect(value.node_times.orphan).toEqual({ start_at: '2026-10-01T00:00', end_at: '2026-10-02T00:00' })
    // 校准节点删除后 phase_times 不再残留
    delete value.node_settings.calibration
    value.node_times.calibration = { start_at: '', end_at: '', phase_times: { 'phase-1': { start_at: '', end_at: '' } } }
    syncCalibrationPhaseTimes(value.node_settings, value.node_times)
    expect(value.node_times.calibration.phase_times).toBeUndefined()
  })

  it('retains loading, error, and empty states', async () => {
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes: [], loading: true } })
    expect(wrapper.text()).toContain('正在加载流程节点')
    await wrapper.setProps({ loading: false, error: '加载失败' })
    expect(wrapper.get('[role=alert]').text()).toBe('加载失败')
    await wrapper.setProps({ error: '' })
    expect(wrapper.text()).toContain('当前绩效模板暂无流程环节')
    wrapper.unmount()
  })

  it('preserves ordinary nodes and result-view date controls', () => {
    const nodes = ['evaluation', 'result_view', 'result_reconsideration'].map((type, index) => ({ ...node, node_id: type, node_type: type, order: index + 1 }))
    const wrapper = mount(PerformanceProjectTimeSettings, { props: { nodes } })
    expect(wrapper.findAllComponents(PerformanceDateTimeField)).toHaveLength(5)
    expect(wrapper.find('.calibration-time-phase').exists()).toBe(false)
    wrapper.unmount()
  })
})
