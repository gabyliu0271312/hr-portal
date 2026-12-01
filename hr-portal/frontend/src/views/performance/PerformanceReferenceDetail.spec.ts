// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { getPerformanceReferenceCycles, getPerformanceReferenceDetail, type PerformanceReferenceDetail } from '@/api/performanceReferenceDetail'
import PerformanceReferenceCyclePicker from '@/components/performance/PerformanceReferenceCyclePicker.vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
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
    person: { display_name: '成员', profile_fields: [] }, cycle_name: '历史评估周期', tabs, active_tab,
    section: active_tab === historyKey ? { kind: 'more_reference', title: '阶段绩效信息', records: [{
      opening_id: '7', cycle_name: '更早周期', start_at: '2024-01-01', end_at: '2024-06-30', ratings: [{ name: '评级', value: '良好' }],
    }] } : { kind: 'stage', tab: { key: active_tab, node_name: '上级评估', node_id: active_tab, status: 'completed',
      employee_no: '', form_schema: [], answers: {}, can_remind: false } },
  }
}

async function open(tab = historyKey, openingId = '21') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/performance/review/reference-detail', name: 'PerformanceReferenceDetail', component: PerformanceReferenceDetailPage,
  }] })
  await router.push({ name: 'PerformanceReferenceDetail', query: { task_id: '10', opening_id: openingId, tab } })
  const wrapper = mount(PerformanceReferenceDetailPage, { global: { plugins: [router] } })
  await flushPromises()
  return { router, wrapper }
}

it('opens the linked history tab on refresh and keeps historical record links independent of the source page', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValue(data(historyKey))
  const { wrapper } = await open()
  expect(getPerformanceReferenceDetail).toHaveBeenCalledWith('10', '21', historyKey)
  const frame = wrapper.get('.reference-detail__frame')
  const headline = frame.get('.reference-detail__headline')
  expect(headline.get('.performance-review-person-header__avatar').text()).toBe('成')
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

it('clears the previously loaded contents when the next read is denied', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValueOnce(data(historyKey)).mockRejectedValueOnce({ response: { status: 404 } })
  const { router, wrapper } = await open()
  await router.replace({ query: { task_id: '10', opening_id: '88', tab: historyKey } })
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(wrapper.text()).not.toContain('历史评估周期')
  expect(wrapper.text()).not.toContain('重试')
})
