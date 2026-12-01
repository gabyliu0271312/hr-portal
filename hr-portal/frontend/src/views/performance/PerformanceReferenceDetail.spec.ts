// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { getPerformanceReferenceDetail, type PerformanceReferenceDetail } from '@/api/performanceReferenceDetail'
import PerformanceReferenceDetailPage from './PerformanceReferenceDetail.vue'

vi.mock('@/api/performanceReferenceDetail', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/performanceReferenceDetail')>(),
  getPerformanceReferenceDetail: vi.fn(),
}))
enableAutoUnmount(afterEach)
beforeEach(() => vi.mocked(getPerformanceReferenceDetail).mockReset())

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
  expect(wrapper.get('[aria-selected="true"]').text()).toBe('更多参考')
  expect(wrapper.text()).toContain('阶段绩效信息')
  const record = wrapper.get('.history-record')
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

it('clears the previously loaded contents when the next read is denied', async () => {
  vi.mocked(getPerformanceReferenceDetail).mockResolvedValueOnce(data(historyKey)).mockRejectedValueOnce({ response: { status: 404 } })
  const { router, wrapper } = await open()
  await router.replace({ query: { task_id: '10', opening_id: '88', tab: historyKey } })
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe('该绩效详情不可查看')
  expect(wrapper.text()).not.toContain('历史评估周期')
  expect(wrapper.text()).not.toContain('重试')
})
