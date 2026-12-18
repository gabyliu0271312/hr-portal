// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { performanceReviewApi, type PerformanceReferenceTab } from '@/api/performance'
import { getPerformanceReferenceCycles, getPerformanceReferenceDetail, type PerformanceReferenceDetail } from '@/api/performanceReferenceDetail'
import PerformanceChangeHistory from '@/components/performance/PerformanceChangeHistory.vue'
import PerformanceReferenceCyclePicker from '@/components/performance/PerformanceReferenceCyclePicker.vue'
import { clearEmployeeSwitch, employeeSwitchEpoch, setEmployeeSwitch } from '@/stores/identitySwitch'
import { performanceEntry, performanceTokenKey } from '@/utils/performanceFeishu'
import { receiveSettingsSession } from '@/utils/performanceSettingsNavigation'
import PerformanceReferenceDetailPage from './PerformanceReferenceDetail.vue'

vi.mock('@/api/performanceReferenceDetail', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/performanceReferenceDetail')>(),
  getPerformanceReferenceDetail: vi.fn(),
  getPerformanceReferenceCycles: vi.fn(),
}))
enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.mocked(getPerformanceReferenceDetail).mockReset()
  vi.mocked(getPerformanceReferenceCycles).mockReset()
})

const historyKey = 'reference-more_reference'
const tabs = [{ key: 'stage-a', label: '上级评估' }, { key: 'stage-b', label: '上级评估' }, { key: historyKey, label: '更多参考' }]
function data(active_tab: string): PerformanceReferenceDetail {
  return {
    person: { display_name: '成员', profile_fields: [], avatar_fallback_text: '花' }, cycle_name: '历史评估周期', tabs, active_tab,
    section: active_tab === historyKey ? { kind: 'more_reference', title: '阶段绩效信息', records: [{
      opening_id: '7', cycle_name: '更早周期', start_at: '2024-01-01', end_at: '2024-06-30', ratings: [{ name: '评级', value: '良好' }],
    }] } : { kind: 'stage', tab: { key: active_tab, node_name: '上级评估', node_id: active_tab, status: 'completed',
      employee_no: '', form_schema: [], answers: {}, can_remind: false } },
  }
}

afterEach(() => vi.restoreAllMocks())

async function openQuery(query: Record<string, string>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/performance/review/reference-detail', name: 'PerformanceReferenceDetail', component: PerformanceReferenceDetailPage,
  }, { path: performanceEntry, component: { template: '<div />' } }] })
  await router.push({ name: 'PerformanceReferenceDetail', query })
  const wrapper = mount(PerformanceReferenceDetailPage, { global: { plugins: [router] } })
  await flushPromises()
  return { router, wrapper }
}

function open(tab = historyKey, openingId = '21', source: Record<string, string> = { task_id: '10' }) {
  return openQuery({ ...source, opening_id: openingId, tab })
}

it.each([
  ['not_started', '未开始', '/performance-not-started.svg'],
  ['pending', '暂未提交', '/performance-no-submit.svg'],
  ['completed', '现有只读答案', null],
] as const)('reuses the original Read stage for %s without loading history or displaying draft answers', async (status, text, image) => {
  const stage: PerformanceReferenceTab = {
    key: 'management-manager', kind: 'node', node_id: 'manager', node_name: '上级评估',
    status, employee_no: 'E1', can_remind: true, can_fill: true, task_id: 81, task_kind: 'evaluation',
    form_schema: image ? [] : [{ id: 'review', name: '评估', fields: [{ id: 'comment', type: 'rich_text', label: '评语' }] }],
    answers: image ? {} : { comment: '现有只读答案' },
  }
  const request = vi.spyOn(performanceReviewApi, 'templateTask').mockResolvedValue({
    task_id: 81, task_kind: 'evaluation', node_id: 'manager', node_name: '上级评估', entry_mode: 'template_task',
    person: { employee_no: 'E1', display_name: '被评估人' }, editable: true, submit_allowed: true,
    form_schema: [], answers: {}, draft_answers: { comment: '未提交草稿' }, management_tabs: [stage], default_active_tab: stage.key,
  })
  const { wrapper } = await openQuery({ read_task_id: '81' })
  expect(request).toHaveBeenCalledTimes(1)
  expect(request).toHaveBeenCalledWith('81', undefined, { view: 'drawer' })
  expect(getPerformanceReferenceDetail).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('被评估人')
  expect(wrapper.text()).toContain(text)
  if (image) expect(wrapper.find(`img[src="${image}"]`).exists()).toBe(true)
  else expect(wrapper.get('.performance-template-renderer--readonly').text()).toContain(text)
  expect(wrapper.text()).not.toMatch(/未提交草稿|填写评估|去完成|催办/)
  expect(wrapper.find('[contenteditable="true"]').exists()).toBe(false)
})

it('keeps the calibration member’s own Read task as the configured reference source', async () => {
  vi.spyOn(performanceReviewApi, 'templateTask').mockResolvedValue({
    task_id: 81, node_id: 'cal', task_kind: 'calibration', node_name: '校准', phase_id: 'p2', entry_mode: 'template_task',
    person: { employee_no: 'E1', display_name: '被校准人' }, editable: true, submit_allowed: true, form_schema: [], answers: {},
    calibration_result: { node_id: 'final', node_name: '终评', content_page_name: '填写评估', submitted: false, status: 'not_started', can_remind: true },
    reference_tabs: [{ key: historyKey, kind: 'more_reference', node_id: '', node_name: '更多参考', employee_no: 'E1',
      status: 'completed', task_id: 81, form_schema: [], answers: {}, can_remind: false }],
  })
  const summary = vi.spyOn(performanceReviewApi, 'performanceReference').mockResolvedValue({ records: [], ongoing_records: [
    { key: 'cycle:3', cycle_name: '本次周期', start_at: '2026-01-01', end_at: '2026-12-31', status_label: '进行中', read_task_id: '81' },
  ] })
  const { wrapper } = await openQuery({ read_task_id: '81' })
  expect(wrapper.get('.performance-stage-empty').text()).toBe('未开始')
  expect(summary).not.toHaveBeenCalled()
  await wrapper.findAll('[role="tab"]')[1].trigger('click')
  await flushPromises()
  expect(summary).toHaveBeenCalledWith(81)
  expect(wrapper.get('.history-record__body').text()).toBe('绩效：--')
  expect(wrapper.get('.history-record__detail').attributes('href')).toContain('read_task_id=81')
})

it('does not bypass the task Read denial or accept mixed read and published targets', async () => {
  const request = vi.spyOn(performanceReviewApi, 'templateTask').mockRejectedValue({ response: { status: 404 } })
  const { wrapper, router } = await openQuery({ read_task_id: '81' })
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  await router.replace({ query: { read_task_id: '81', task_id: '10', opening_id: '21' } })
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(request).toHaveBeenCalledTimes(1)
  expect(getPerformanceReferenceDetail).not.toHaveBeenCalled()
})

it.each(['stage-a', historyKey])('reserves the history detail frame while its first request is pending (%s)', async key => {
  let finish!: (detail: PerformanceReferenceDetail) => void
  vi.mocked(getPerformanceReferenceDetail).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { wrapper } = await open(key)
  const frame = wrapper.get('.reference-detail__frame')
  const body = frame.get('.reference-detail__body')
  expect(body.get('.reference-detail__surface > [role="progressbar"]').attributes('aria-label')).toBe('正在加载绩效详情')
  expect(frame.get('.reference-detail__headline').attributes('aria-hidden')).toBe('true')
  expect(wrapper.find('.reference-cycle-trigger').exists()).toBe(false)
  expect(wrapper.find('[role="tab"]').exists()).toBe(false)

  finish(data(key))
  await flushPromises()
  expect(wrapper.get('.reference-detail__body').element).toBe(body.element)
  expect(wrapper.get('.reference-detail__headline').attributes('aria-hidden')).toBeUndefined()
  expect(wrapper.get('.reference-cycle-heading').text()).toBe('历史评估周期')
  expect(body.find('[role="progressbar"]').exists()).toBe(false)
})

it('opens the linked history tab on refresh and keeps historical record links independent of the source page', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data(historyKey))
  const { wrapper } = await open()
  expect(getPerformanceReferenceDetail).toHaveBeenCalledWith('10', '21', historyKey)
  const frame = wrapper.get('.reference-detail__frame')
  const headline = frame.get('.reference-detail__headline')
  expect(headline.get('.performance-review-person-header__avatar').text()).toBe('花')
  expect(headline.get('[aria-selected="true"]').text()).toBe('更多参考')
  expect(headline.find('.history-record').exists()).toBe(false)
  expect(wrapper.get('.reference-cycle-heading').element.nextElementSibling).toBe(frame.element)
  expect(headline.find('[aria-label="人员详情工具"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('阶段绩效信息')
  const record = frame.get('.reference-detail__body > .reference-detail__surface').get('.history-record')
  expect(record.get('header time').text()).toBe('2024-06-30')
  expect(record.get('dd .performance-rating-tag--compact').text()).toBe('良好')
  const target = record.get('a[target="_blank"]')
  expect(target.attributes('href')).toContain('task_id=10&opening_id=7')
  expect(target.attributes('rel')).toBe('noopener')
  expect(wrapper.find('table').exists()).toBe(false)
})

it('opens an isolated detail tab and hands off the active session without putting credentials in the link', async () => {
  sessionStorage.setItem(performanceTokenKey, 'employee-session')
  try {
    vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data(historyKey))
    const launch = vi.spyOn(window, 'open').mockImplementation(() => null)
    const { wrapper } = await open()
    const link = wrapper.get('.history-record__detail')
    const fallback = new URL(link.attributes('href')!, location.origin)
    expect(fallback.pathname).toBe(performanceEntry)
    expect(fallback.searchParams.get('redirect')).toBe('/performance/review/reference-detail?task_id=10&opening_id=7')
    await link.trigger('click')
    expect(launch).toHaveBeenCalledWith(expect.any(String), '_blank', 'noopener')
    const target = new URL(String(launch.mock.calls[0]![0]), location.origin)
    expect(target.pathname + target.search).toBe(fallback.searchParams.get('redirect'))
    expect(target.href).not.toContain('employee-session')
    expect(await receiveSettingsSession(target.hash)).toEqual({ app: 'performance', token: 'employee-session' })
  } finally { sessionStorage.removeItem(performanceTokenKey) }
})

it('keeps switched identity in the same tab rather than opening the operator session', async () => {
  setEmployeeSwitch({ session_id: 's', session_token: 'switch', expires_at: '', effective_identity: { employee_no: 'E', display_name: '测试' }, mode: 'TARGET_POLICY' })
  try {
    vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data(historyKey))
    const launch = vi.spyOn(window, 'open').mockImplementation(() => null)
    const { wrapper, router } = await open()
    expect(wrapper.find('a[target="_blank"]').exists()).toBe(false)
    await wrapper.get('.history-record__detail').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ task_id: '10', opening_id: '7' })
    expect(launch).not.toHaveBeenCalled()
  } finally { clearEmployeeSwitch() }
})

it('shows only the selected published final stage’s calibration history', async () => {
  const history = [{ id: 2, display_name: '校准人', submitted_at: '2026-11-17T00:00:00Z', node_name: '校准', adjustments: [] }]
  vi.mocked(getPerformanceReferenceDetail).mockImplementation(async (_task, _opening, tab) => {
    const response = data(tab || 'stage-a')
    if (response.section.kind === 'stage' && tab === 'stage-a') response.section.tab.result_history = history
    return response
  })
  const { wrapper } = await open('stage-a')
  expect(wrapper.getComponent(PerformanceChangeHistory).props('history')).toEqual(history)
  await wrapper.findAll('[role="tab"]')[1].trigger('click')
  await flushPromises()
  expect(wrapper.findComponent(PerformanceChangeHistory).exists()).toBe(false)
})

it('selects same-name stages by key and updates the address', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockImplementation(async (_task, _opening, tab) => data(tab || 'stage-a'))
  const { router, wrapper } = await open('stage-a')
  await wrapper.findAll('[role="tab"]')[1].trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.tab).toBe('stage-b')
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith('10', '21', 'stage-b')
  expect(wrapper.findAll('[role="tab"]')[1].attributes('aria-selected')).toBe('true')
})

it('loads only the source task’s authorized cycles and switches to the selected cycle’s default tab', async () => {
  const cycles = [
    { opening_id: 21, cycle_name: '历史评估周期', start_at: '2025-01-01', end_at: '2025-06-30' },
    { opening_id: '9007199254740993', cycle_name: '更早周期', start_at: '2024-01-01', end_at: '2024-06-30' },
  ]
  vi.mocked(getPerformanceReferenceCycles).mockResolvedValue(cycles)
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValueOnce(data(historyKey)).mockResolvedValueOnce({ ...data('stage-b'), cycle_name: '更早周期' })
  const { router, wrapper } = await open()
  expect(getPerformanceReferenceCycles).not.toHaveBeenCalled()
  const picker = wrapper.getComponent(PerformanceReferenceCyclePicker)
  picker.vm.$emit('open')
  await flushPromises()
  expect(getPerformanceReferenceCycles).toHaveBeenCalledWith('10')
  expect(picker.props('cycles')).toEqual(cycles)
  picker.vm.$emit('update:modelValue', '88')
  await flushPromises()
  expect(getPerformanceReferenceDetail).toHaveBeenCalledTimes(1)
  picker.vm.$emit('update:modelValue', cycles[1].opening_id as string)
  await flushPromises()
  expect(router.currentRoute.value.query).toEqual({ task_id: '10', opening_id: '9007199254740993' })
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith('10', '9007199254740993', undefined)
  expect(wrapper.get('.reference-cycle-heading').text()).toBe('更早周期')
  expect(wrapper.findAll('[role="tab"]')[1].attributes('aria-selected')).toBe('true')
})

it('discards a cycle response that arrives after the effective identity changes', async () => {
  let finish: (value: Awaited<ReturnType<typeof getPerformanceReferenceCycles>>) => void = () => {}
  vi.mocked(getPerformanceReferenceCycles).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data('stage-a'))
  const { wrapper } = await open('stage-a')
  wrapper.getComponent(PerformanceReferenceCyclePicker).vm.$emit('open')
  ++employeeSwitchEpoch.value
  finish([{ opening_id: 21, cycle_name: '旧身份周期', start_at: '', end_at: '' }])
  await flushPromises()
  expect(wrapper.getComponent(PerformanceReferenceCyclePicker).props('cycles')).toEqual([])
})

it('removes the detail and selector if the source no longer authorizes the cycle list', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data(historyKey))
  vi.mocked(getPerformanceReferenceCycles).mockRejectedValue({ response: { status: 404 } })
  const { wrapper } = await open()
  wrapper.getComponent(PerformanceReferenceCyclePicker).vm.$emit('open')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(wrapper.find('.reference-detail__headline').exists()).toBe(false)
  expect(wrapper.find('.reference-cycle-trigger').exists()).toBe(false)
})

it('keeps the management source on history links, stage and cycle changes, then clears a denied role', async () => {
  const source = { project_id: '3', member_id: '9007199254740993', management_role: 'hrbp' }
  const query = { source_project_id: source.project_id, source_member_id: source.member_id, source_management_role: source.management_role }
  vi.mocked(getPerformanceReferenceDetail).mockImplementation(async (_source, _opening, tab) => data(tab || 'stage-a'))
  vi.mocked(getPerformanceReferenceCycles).mockResolvedValue([{ opening_id: '7', cycle_name: '更早周期', start_at: '2024-01-01', end_at: '2024-06-30' }])
  const { wrapper, router } = await open(historyKey, '21', query)
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith(source, '21', historyKey)
  expect(wrapper.get('a[target="_blank"]').attributes('href')).toContain('source_project_id=3&source_member_id=9007199254740993&source_management_role=hrbp&opening_id=7')
  await wrapper.findAll('[role="tab"]')[1].trigger('click')
  await flushPromises()
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith(source, '21', 'stage-b')
  const picker = wrapper.getComponent(PerformanceReferenceCyclePicker)
  picker.vm.$emit('open')
  await flushPromises()
  expect(getPerformanceReferenceCycles).toHaveBeenCalledWith(source)
  picker.vm.$emit('update:modelValue', '7')
  await flushPromises()
  expect(router.currentRoute.value.query).toEqual({ ...query, opening_id: '7' })
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith(source, '7', undefined)
  vi.mocked(getPerformanceReferenceDetail).mockRejectedValueOnce({ response: { status: 404 } })
  await router.replace({ query: { ...router.currentRoute.value.query, source_management_role: 'project_admin' } })
  await flushPromises()
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith({ ...source, management_role: 'project_admin' }, '7', undefined)
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(wrapper.find('.reference-detail__headline').exists()).toBe(false)
})

it('keeps team scope on ongoing and published links and rejects mixed sources', async () => {
  const source = { project_id: '3', member_id: '7', team_cycle_id: '8' }
  const query = { source_project_id: '3', source_member_id: '7', team_cycle_id: '8' }
  const detail = data(historyKey)
  if (detail.section.kind !== 'more_reference') throw new Error('缺少绩效参考')
  detail.section.ongoing_records = [{ key: 'cycle:8', cycle_name: '本次', start_at: '2026-01-01', end_at: '2026-12-31', status_label: '进行中' }]
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValueOnce(detail).mockResolvedValueOnce(data('stage-a'))
  const { wrapper, router } = await open(historyKey, '21', query)
  const links = wrapper.findAll('.history-record__detail')
  expect(links[0].attributes('href')).toContain('team_cycle_id=8&ongoing=1')
  expect(links[1].attributes('href')).toContain('team_cycle_id=8&opening_id=7')
  await router.push({ query: { ...query, ongoing: '1' } })
  await flushPromises()
  expect(getPerformanceReferenceDetail).toHaveBeenLastCalledWith(source, 'ongoing', undefined)
  await router.push({ query: { ...query, ongoing: '1', source_management_role: 'hrbp' } })
  await flushPromises()
  expect(wrapper.text()).toContain('不可查看')
  expect(getPerformanceReferenceDetail).toHaveBeenCalledTimes(2)
})

it('rejects mixed task and management sources without an API call', async () => {
  const { wrapper } = await open(historyKey, '21', { task_id: '10', source_project_id: '3', source_member_id: '4', source_management_role: 'hrbp' })
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(getPerformanceReferenceDetail).not.toHaveBeenCalled()
})

it('clears the previously loaded contents when the next read is denied', async () => {
  let deny!: (error: unknown) => void
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValueOnce(data(historyKey)).mockReturnValueOnce(new Promise((_, reject) => { deny = reject }))
  const { router, wrapper } = await open()
  await router.replace({ query: { task_id: '10', opening_id: '88', tab: historyKey } })
  expect(wrapper.find('.reference-detail__body [role="progressbar"]').exists()).toBe(true)
  expect(wrapper.text()).not.toContain('历史评估周期')
  deny({ response: { status: 404 } })
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(wrapper.find('.reference-detail__frame').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('历史评估周期')
  expect(wrapper.text()).not.toContain('重试')
})
