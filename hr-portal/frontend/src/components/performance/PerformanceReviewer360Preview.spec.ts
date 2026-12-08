import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { performanceReview360InviteApi, type PerformanceReferenceTab } from '@/api/performance'
import PerformanceEvaluateRatioPopover from '@/components/performance/PerformanceEvaluateRatioPopover.vue'
import PerformanceReviewer360Preview from '@/components/performance/PerformanceReviewer360Preview.vue'
import PerformanceReferenceContent from '@/components/performance/PerformanceReferenceContent.vue'
import PerformanceTemplateRenderer from '@/components/performance/PerformanceTemplateRenderer.vue'
import PerformanceManageReviewersDialog from '@/components/performance/PerformanceManageReviewersDialog.vue'

const zeroRatio = { completion: '0/0', evaluated: [], pending: [], dimission_count: 0, invite_stage: 'not_started' } as const

const runtimeReviewers: NonNullable<PerformanceReferenceTab['reviewers']> = ['甲', '乙'].map((name, index) => ({
  task_id: index + 1,
  reviewer: { employee_no: `E00${index + 1}`, display_name: `评估人${name}` },
  form_schema: [{ id: 'feedback', name: '360°反馈', fields: [{ id: 'feedback-item', type: 'rich_text', label: '反馈内容', previewValue: '不得进入运行态的示例' }, { id: 'missing', type: 'rich_text', label: '未填字段', previewValue: '不得进入运行态的示例' }] }],
  answers: { 'feedback-item': `反馈${name}` },
}))

const contents = [
  {
    content_id: 'feedback', type: 'custom', name: '360°反馈', description: '反馈描述',
    items: [{ id: 'feedback-item', kind: 'fill', label: '360°反馈内容', questionType: 'text' }],
  },
  {
    content_id: 'comment', type: 'custom', name: '留言', description: '',
    items: [{ id: 'comment-item', kind: 'fill', label: '留言内容', questionType: 'text' }],
  },
] as any
const readonlySections = {
  feedback: [{ id: 'feedback', name: '360°反馈', description: '反馈描述', fields: [{ id: 'feedback-item', type: 'rich_text', label: '360°反馈内容', required: false, readonly: true, previewValue: '这里展示用户填写的内容' }] }],
  comment: [{ id: 'comment', name: '留言', description: '', fields: [{ id: 'comment-item', type: 'rich_text', label: '留言内容', required: false, readonly: true, previewValue: '这里展示用户填写的内容' }] }],
} as any

const mounted: Array<ReturnType<typeof mount>> = []
function mountPreview(props: Record<string, unknown> = {}) {
  const host = document.createElement('div')
  document.body.append(host)
  const wrapper = mount(PerformanceReviewer360Preview, { attachTo: host, props: { contents, readonlySections, ...props } })
  mounted.push(wrapper)
  return wrapper
}
afterEach(() => {
  mounted.splice(0).forEach(wrapper => wrapper.unmount())
  document.body.innerHTML = ''
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('PerformanceReviewer360Preview', () => {
  it('keeps the confirmed empty roster and adds the shared warning at the 360° deadline without reopening', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-02T15:58:59Z'))
    const wrapper = mountPreview({ reviewers: [], expectedCount: 0, evaluateRatio: zeroRatio, deadlineAt: '2026-12-02T15:59:00Z' })
    expect(wrapper.get('.r360-info').text()).toBe('已评估0/0')
    expect(wrapper.get('.r360-empty-roster').text()).toBe('暂未提交')
    expect(wrapper.get('.r360-empty-roster img').attributes('src')).toBe('/performance-no-submit.svg')
    expect(wrapper.find('.r360-head, .r360-tools, .r360-deadline').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.get('.r360-deadline').text()).toBe('该环节已于 2026-12-02 23:59（GMT+8） 截止；如有疑问，请联系你的 HRBP。')
    expect(wrapper.get('.r360-deadline').element.nextElementSibling).toBe(wrapper.get('.r360-info').element)
    expect(wrapper.get('.r360-empty-roster').text()).toBe('暂未提交')
    await wrapper.setProps({ deadlineAt: 'invalid' })
    expect(wrapper.find('.r360-deadline').exists()).toBe(false)
  })

  it.each([
    { expectedCount: 0 },
    { expectedCount: 1, evaluateRatio: { ...zeroRatio, completion: '0/1', pending: [{ name: '待评估人', dimission: false }] } },
    { expectedCount: 0, evaluateRatio: zeroRatio, visibility: 'hidden', detailMode: 'hidden', managerRosterTaskId: 77 },
  ])('does not classify unavailable, pending, or hidden feedback as an empty roster: %j', props => {
    const wrapper = mountPreview({ ...props, reviewers: [], deadlineAt: '2020-01-01T12:00:00Z' })
    expect(wrapper.get('.performance-reference-empty').text()).toBe('暂无可查看内容')
    expect(wrapper.find('.r360-empty-roster, .r360-deadline, .manage-reviewers-button').exists()).toBe(false)
    expect(wrapper.find('.r360-tools').exists()).toBe(true)
  })

  it('only opens the existing read-only roster on click with the authorized task and clears it when authorization goes away', async () => {
    const load = vi.spyOn(performanceReview360InviteApi, 'managerPreview').mockRejectedValue({ response: { status: 403 } })
    const wrapper = mountPreview({ reviewers: [], expectedCount: 0, evaluateRatio: zeroRatio, deadlineAt: '2020-01-01T12:00:00Z', managerRosterTaskId: 77 })
    expect(load).not.toHaveBeenCalled()
    await wrapper.get('.manage-reviewers-button').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(PerformanceManageReviewersDialog).props('taskId')).toBe(77)
    expect(load.mock.calls).toEqual([[77]])
    expect(document.body.textContent).toContain('当前名单不可查看')
    await wrapper.setProps({ managerRosterTaskId: undefined })
    expect(wrapper.findComponent(PerformanceManageReviewersDialog).exists()).toBe(false)
    expect(wrapper.find('.manage-reviewers-button').exists()).toBe(false)
  })
  it('keeps anonymous entries independent without real task IDs or identity popovers', async () => {
    const reviewers = runtimeReviewers.map(({ task_id, reviewer, ...entry }, index) => ({ ...entry, display_key: `anonymous-${index}`, reviewer: { display_name: '匿名评估人', avatar_url: 'https://example.test/private.png', avatar_fallback_text: '赵' } }))
    const wrapper = mountPreview({ reviewers, visibility: 'anonymous', detailMode: 'voluntary_only' })
    expect(wrapper.text()).toContain('当前仅展示自愿评价内容')
    expect(wrapper.findComponent(PerformanceEvaluateRatioPopover).exists()).toBe(false)
    expect(wrapper.text()).not.toMatch(/评估人甲|评估人乙|E001|E002/)
    const cards = wrapper.findAll('.r360-runtime-card')
    expect(cards[0].get('.member-avatar').text()).toBe('')
    expect(cards[0].find('.member-avatar img').exists()).toBe(false)
    expect(wrapper.findAll('.r360-head__filter').map(item => item.text())).toEqual(['评估维度'])
    await cards[0].get('.r360-card__toggle').trigger('click')
    expect(cards[0].get('.r360-runtime-card__details').isVisible()).toBe(false)
    expect(cards[1].get('.r360-runtime-card__details').isVisible()).toBe(true)
    await wrapper.get('.r360-tools__btn--view').trigger('click')
    await wrapper.findAll('.r360-view-menu__item')[1].trigger('click')
    await wrapper.findAll('.r360-table__expand-btn')[1].trigger('click')
    expect(wrapper.find('.r360-table__person .member-avatar img').exists()).toBe(false)
    expect(wrapper.get('.r360-table__person .member-avatar').text()).toBe('')
    expect(wrapper.findAll('.r360-table__details')[1].text()).toContain('反馈乙')
  })

  it('distinguishes an anonymity threshold restriction from an ordinary empty result', () => {
    const wrapper = mountPreview({ reviewers: [], visibility: 'hidden', detailMode: 'hidden' })
    expect(wrapper.text()).toContain('已提交评价人数未达到匿名下限')
    expect(wrapper.findComponent(PerformanceEvaluateRatioPopover).exists()).toBe(false)
  })
  it('keeps sources as tags and filters only visible details without changing progress', async () => {
    const reviewers = runtimeReviewers.map((entry, index) => ({ ...entry, reviewer: { ...entry.reviewer, relationship: index ? '相同上级同事' : '直属上级', department: index ? '产品组' : '研发末级组', job_sequence: index ? '产品-产品设计' : '技术-研发', avatar_fallback_text: '花', source_label: index ? '自己邀请' : '自愿评估' } }))
    const wrapper = mountPreview({ reviewers, expectedCount: 2 })
    expect(wrapper.findAll('.r360-card__desc').map(item => item.text())).toEqual(['直属上级 | 研发末级组 | 技术-研发', '相同上级同事 | 产品组 | 产品-产品设计'])
    expect(wrapper.get('.r360-runtime-card .member-avatar').text()).toBe('花')
    expect(wrapper.findAll('.r360-source-tag').map(item => item.text())).toEqual(['自愿评估', '自己邀请'])
    expect(wrapper.get('.r360-source-tag').classes()).toContain('ui-tag--yellow')
    expect(wrapper.get('.r360-runtime-card__details').element.parentElement).toBe(wrapper.get('.r360-runtime-card').element)

    const filters = wrapper.findAll('.r360-head__filter')
    expect(filters.map(item => item.text())).toEqual(['评估维度', '员工关系', '序列', '所属部门'])
    await filters[2].trigger('click')
    await wrapper.findAll('.r360-head__option').find(option => option.text() === '技术-研发')!.trigger('click')
    expect(wrapper.findAll('.r360-runtime-card')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('反馈乙')
    expect(wrapper.get('.r360-info').text()).toContain('已评估2/2')
    expect(wrapper.findAll('.r360-info__relation-trigger').map(item => item.text())).toEqual(['1', '1'])
    await wrapper.findAll('.r360-info__relation-trigger')[1].trigger('mouseenter')
    expect(document.body.querySelector('.r360-relation-tooltip')?.textContent).toContain('评估人乙')
    await filters[3].trigger('click')
    await wrapper.findAll('.r360-head__option').find(option => option.text() === '产品组')!.trigger('click')
    expect(wrapper.findAll('.r360-runtime-card')).toHaveLength(0)
    await filters[2].trigger('click')
    await wrapper.get('.r360-head__option').trigger('click')
    expect(wrapper.get('.r360-runtime-card').text()).toContain('反馈乙')

    await wrapper.get('.r360-tools__btn--view').trigger('click')
    await wrapper.findAll('.r360-view-menu__item')[1].trigger('click')
    expect(wrapper.get('.r360-table__sub').text()).toBe('相同上级同事 | 产品组 | 产品-产品设计')
    expect(wrapper.get('.r360-table__person .r360-source-tag').text()).toBe('自己邀请')
  })

  it('isolates runtime reviewer answers, strips preview values and keeps each renderer readonly', async () => {
    const wrapper = mountPreview({ reviewers: runtimeReviewers, expectedCount: 3 })
    expect(wrapper.get('.r360-info').text()).toBe('已评估2/3')
    const cards = wrapper.findAll('.r360-runtime-card')
    expect(cards).toHaveLength(2)
    cards.forEach((card, index) => {
      const renderer = card.getComponent(PerformanceTemplateRenderer)
      expect(card.text()).toContain(runtimeReviewers[index].reviewer.display_name)
      expect(card.text()).toContain(runtimeReviewers[index].answers['feedback-item'])
      expect(card.text()).not.toContain(runtimeReviewers[1 - index].answers['feedback-item'])
      expect(renderer.props('mode')).toBe('readonly')
      expect(renderer.props('answers')).toEqual(runtimeReviewers[index].answers)
      expect(renderer.props('sections')[0].fields.every(field => field.previewValue === undefined)).toBe(true)
    })
    expect(wrapper.text()).not.toMatch(/不得进入运行态的示例|直属上级|系统默认邀请/)
    expect(wrapper.find('.r360-card__desc').exists()).toBe(false)
    expect(wrapper.find('[contenteditable="true"], input, textarea').exists()).toBe(false)
    expect(runtimeReviewers[0].form_schema[0].fields[0].previewValue).toBe('不得进入运行态的示例')
    await cards[0].get('.r360-card__toggle').trigger('click')
    expect(cards[0].get('.r360-runtime-card__details').isVisible()).toBe(false)
    expect(cards[1].get('.r360-runtime-card__details').isVisible()).toBe(true)
    await wrapper.get('.r360-tools__btn--collapse').trigger('click')
    expect(cards.every(card => card.get('.r360-runtime-card__details').isVisible())).toBe(true)
    await wrapper.get('.r360-tools__btn--collapse').trigger('click')
    expect(cards.every(card => !card.get('.r360-runtime-card__details').isVisible())).toBe(true)
  })

  it('switches runtime reviewers between detail and table views without sharing their answers', async () => {
    const wrapper = mountPreview({ reviewers: runtimeReviewers, expectedCount: 2 })
    await wrapper.get('.r360-tools__btn--view').trigger('click')
    await wrapper.findAll('.r360-view-menu__item')[1].trigger('click')
    expect(wrapper.findAll('.r360-table__row').map(row => row.text())).toEqual(['评估人甲', '评估人乙'])
    const details = wrapper.findAll('.r360-table__details')
    expect(details.every(detail => !detail.isVisible())).toBe(true)
    expect(wrapper.findAllComponents(PerformanceTemplateRenderer)).toHaveLength(0)
    await wrapper.findAll('.r360-table__expand-btn')[1].trigger('click')
    expect(wrapper.findAllComponents(PerformanceTemplateRenderer)).toHaveLength(1)
    expect(details[0].isVisible()).toBe(false)
    expect(details[1].isVisible()).toBe(true)
    expect(details[1].text()).toContain('反馈乙')
    expect(details[1].text()).not.toContain('反馈甲')
    expect(wrapper.findAllComponents(PerformanceTemplateRenderer).every(renderer => renderer.props('mode') === 'readonly')).toBe(true)
    expect(wrapper.text()).not.toContain('不得进入运行态的示例')
    await wrapper.get('.r360-tools__btn--view').trigger('click')
    await wrapper.findAll('.r360-view-menu__item')[0].trigger('click')
    expect(wrapper.findAll('.r360-runtime-card')).toHaveLength(2)
    expect(wrapper.find('.r360-table').exists()).toBe(false)
    expect(wrapper.get('.r360-runtime-card__details').isVisible()).toBe(true)
  })

  it('shows loaded static prompts without roster, completion or reviewer controls', async () => {
    const reference: PerformanceReferenceTab = {
      key: 'feedback', kind: 'reviewer_360', node_id: 'feedback', node_name: '360°反馈', employee_no: 'E001',
      status: 'completed', content_loaded: true, answers: {}, reviewers: [], expected_count: 0, can_remind: false,
      form_schema: [{ id: 'notice', name: '', fields: [], elements: [
        { kind: 'prompt', id: 'notice', prompt: { title: '', content: '公开提示', color: '', scope: 'all' } },
      ] }],
    }
    const wrapper = mount(PerformanceReferenceContent, { props: { reference } })
    mounted.push(wrapper)
    expect(wrapper.text()).toContain('公开提示')
    expect(wrapper.text()).not.toContain('暂无可查看内容')
    expect(wrapper.findComponent(PerformanceReviewer360Preview).exists()).toBe(false)
    await wrapper.setProps({ reference: { ...reference, content_loaded: false } })
    expect(wrapper.text()).not.toContain('公开提示')
  })

  it.each(['pending', 'completed'] as const)('uses the runtime branch for a %s reference and never invents an empty reviewer', async status => {
    const reference: PerformanceReferenceTab = { key: 'feedback', kind: 'reviewer_360', node_id: 'feedback', node_name: '360°反馈', employee_no: 'E001', status, form_schema: [], answers: {}, can_remind: false, reviewers: runtimeReviewers.slice(0, 1), expected_count: 3 }
    const wrapper = mount(PerformanceReferenceContent, { props: { reference } })
    mounted.push(wrapper)
    expect(wrapper.text()).toContain('已评估1/3')
    expect(wrapper.text()).toContain('反馈甲')
    expect(wrapper.text()).not.toContain('暂未提交')
    await wrapper.setProps({ reference: { ...reference, reviewers: [], expected_count: undefined } })
    expect(wrapper.text()).toContain('暂无可查看内容')
    expect(wrapper.text()).not.toContain('评估人甲')
    expect(wrapper.text()).not.toMatch(/直属上级|系统默认邀请|1\/1/)
    expect(wrapper.findComponent(PerformanceTemplateRenderer).exists()).toBe(false)
    expect(wrapper.find('.r360-card').exists()).toBe(false)
    expect(wrapper.find('.r360-runtime-card').exists()).toBe(false)
  })

  it.each([
    { canRemind: true, locked: false, stage: 'in_progress', visible: true },
    { canRemind: false, locked: false, stage: 'in_progress', visible: false },
    { canRemind: true, locked: true, stage: 'in_progress', visible: false },
    { canRemind: true, locked: false, stage: 'ended', visible: false },
  ] as const)('reuses the list popover and reminder permission: %j', async ({ canRemind, locked, stage, visible }) => {
    const ratio = { completion: '2/3', evaluated: runtimeReviewers.map(entry => ({ name: entry.reviewer.display_name, dimission: false })), pending: [{ name: '未评估人丙', dimission: true }], dimission_count: 1, invite_stage: stage }
    const reference: PerformanceReferenceTab = { key: 'feedback', kind: 'reviewer_360', node_id: 'feedback', node_name: '360°反馈', employee_no: 'E001', status: 'pending', form_schema: [], answers: {}, can_remind: canRemind, final_result_locked: locked, reviewers: runtimeReviewers, expected_count: 3, evaluate_ratio: ratio }
    const host = document.createElement('div')
    document.body.append(host)
    const wrapper = mount(PerformanceReferenceContent, { attachTo: host, props: { reference } })
    mounted.push(wrapper)
    expect(wrapper.getComponent(PerformanceEvaluateRatioPopover).props('ratio')).toEqual(ratio)
    expect(wrapper.get('.r360-info').text()).toBe('已评估2/3')
    expect(wrapper.find('.performance-remind-button').exists()).toBe(false)
    await wrapper.get('.evaluate-ratio-anchor').trigger('mouseenter')
    const popover = document.body.querySelector('.evaluate-ratio-popover')!
    expect(popover.textContent).toContain('邀请和评估情况')
    expect(popover.textContent).toContain('已评估：2')
    expect(popover.textContent).toContain('未评估：1')
    expect(popover.textContent).toContain('未评估人丙（已离职）')
    const reminder = popover.querySelector<HTMLButtonElement>('.evaluate-ratio-group-head .performance-remind-button--text')
    expect(Boolean(reminder)).toBe(visible)
    if (reminder) {
      expect(reminder.querySelector('svg')).not.toBeNull()
      expect(reminder.textContent).toBe('催办')
      await wrapper.get('.evaluate-ratio-anchor').trigger('mouseleave')
      popover.dispatchEvent(new MouseEvent('mouseenter'))
      reminder.click()
      expect(wrapper.emitted('remind')).toEqual([[reference]])
    }
    expect(document.body.querySelector('.r360-evaluated-tooltip')).toBeNull()
  })

  it('renders the REA shell and real readonly source roots', () => {
    const wrapper = mountPreview()
    expect(wrapper.text()).toContain('已评估')
    expect(wrapper.text()).toContain('评估维度')
    expect(wrapper.findAll('.r360-form__item')).toHaveLength(2)
    expect(wrapper.findAll('.r360-form__root-title').map(item => item.text())).toEqual(['360°反馈', '留言'])
    expect(wrapper.findAll('.template-field-label').map(item => item.text())).toEqual(['360°反馈内容', '留言内容'])
    expect(wrapper.findAll('.readonly-answer')).toHaveLength(2)
    expect(wrapper.find('[contenteditable="true"]').exists()).toBe(false)
  })

  it('keeps the three detail controls on one expanded state', async () => {
    const wrapper = mountPreview()
    const top = wrapper.get('.r360-tools__btn--collapse')
    const triangle = wrapper.get('.r360-card__toggle')
    const body = wrapper.get('.r360-card__body')
    expect(top.text()).toContain('收起详情')
    expect(top.attributes('aria-expanded')).toBe('true')
    expect(triangle.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('.r360-form').isVisible()).toBe(true)

    await triangle.trigger('click')
    expect(top.text()).toContain('展开详情')
    expect(top.attributes('aria-expanded')).toBe('false')
    expect(triangle.attributes('aria-expanded')).toBe('false')
    expect(triangle.get('path').attributes('d')).toContain('M18.627 11.22')
    expect(wrapper.get('.r360-form').isVisible()).toBe(false)

    await body.trigger('click')
    expect(top.text()).toContain('收起详情')
    expect(triangle.get('path').attributes('d')).toContain('M11.22 18.46')
    expect(wrapper.get('.r360-form').isVisible()).toBe(true)

    await top.trigger('click')
    expect(top.text()).toContain('展开详情')
    expect(top.get('path').attributes('d')).toContain('M17.468 11')
    await body.trigger('keydown', { key: 'Enter' })
    expect(top.text()).toContain('收起详情')
  })

  it('renders the avatar and description without an extra relation title', () => {
    const wrapper = mountPreview({ relationLabel: '直属上级' })
    expect(wrapper.find('.r360-card__title').exists()).toBe(false)
    expect(wrapper.find('.r360-card__first .r360-avatar').exists()).toBe(true)
    expect(wrapper.get('.r360-card__desc').text()).toBe('直属上级 | 所属部门 | 系统默认邀请')
    expect(wrapper.findAll('.r360-form__root-title').map(item => item.text())).toContain('360°反馈')
  })

  it('uses neutral filter defaults and opens only one checked all-menu', async () => {
    const wrapper = mountPreview()
    const filters = wrapper.findAll('.r360-head__filter')
    expect(filters).toHaveLength(4)
    expect(filters.map(filter => filter.classes('is-open'))).toEqual([false, false, false, false])
    expect(filters.every(filter => filter.attributes('aria-expanded') === 'false')).toBe(true)

    await filters[0].trigger('click')
    expect(filters[0].classes()).toContain('is-open')
    expect(filters[0].attributes('aria-expanded')).toBe('true')
    expect(wrapper.findAll('.r360-head__menu')).toHaveLength(1)
    expect(wrapper.get('.r360-head__option').text()).toContain('全部')
    expect(wrapper.get('.r360-head__option').attributes('aria-selected')).toBe('true')

    await filters[1].trigger('click')
    expect(filters[0].attributes('aria-expanded')).toBe('false')
    expect(filters[1].attributes('aria-expanded')).toBe('true')
    expect(wrapper.findAll('.r360-head__menu')).toHaveLength(1)
    await wrapper.get('.r360-head__option').trigger('click')
    expect(filters[1].attributes('aria-expanded')).toBe('false')
    expect(wrapper.find('.r360-head__menu').exists()).toBe(false)
  })

  it('matches the REA table view icon, geometry contract and shared expansion state', async () => {
    const reviewers = [{ name: '评估人', sub: '直属上级  |  所属部门  |  系统默认邀请' }]
    const wrapper = mountPreview({ tableRows: reviewers })
    const viewButton = wrapper.get('.r360-tools__btn--view')
    await viewButton.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    const menuItems = wrapper.findAll('[role="menuitemradio"]')
    expect(menuItems).toHaveLength(2)
    expect(menuItems.map(item => item.attributes('aria-checked'))).toEqual(['true', 'false'])
    expect(document.activeElement).toBe(menuItems[0].element)
    await menuItems[0].trigger('keydown', { key: 'ArrowDown' })
    expect(document.activeElement).toBe(menuItems[1].element)
    expect(menuItems.map(item => item.attributes('aria-checked'))).toEqual(['true', 'false'])
    await menuItems[1].trigger('keydown', { key: 'Escape' })
    expect(document.activeElement).toBe(viewButton.element)
    await viewButton.trigger('click')
    const openedItems = wrapper.findAll('[role="menuitemradio"]')
    expect(openedItems[0].findAll('svg')).toHaveLength(2)
    expect(openedItems[0].get('svg[data-icon="ListCheckBoldOutlined"]').attributes('aria-hidden')).toBe('true')
    expect(openedItems[1].findAll('svg')).toHaveLength(1)
    expect(openedItems[1].get('path').attributes('d')).toContain('Zm-2 4v-4H4v4h3.5')
    await openedItems[1].trigger('click')
    expect(document.activeElement).toBe(viewButton.element)

    expect(viewButton.text()).toContain('表格视图')
    expect(viewButton.get('path').attributes('d')).toContain('Zm-2 4v-4H4v4h3.5')
    expect(wrapper.get('.r360-tools__btn--collapse').text()).toContain('展开详情')
    expect(wrapper.get('.r360-table__expand-btn').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('.r360-table__expand-btn path').attributes('d')).toContain('M18.627 11.22')
    expect(wrapper.get('.r360-table__expanded-row').classes()).not.toContain('is-expanded')
    expect(wrapper.get('.r360-table__details').isVisible()).toBe(false)

    await wrapper.get('.r360-table__expand-btn').trigger('click')
    expect(wrapper.get('.r360-tools__btn--collapse').text()).toContain('收起详情')
    expect(wrapper.get('.r360-table__expand-btn').attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('.r360-table__expand-btn path').attributes('d')).toContain('M11.22 18.46')
    expect(wrapper.get('.r360-table__expanded-row').classes()).toContain('is-expanded')
    expect(wrapper.get('.r360-table__details').isVisible()).toBe(true)
    expect(wrapper.findAll('.r360-table__details .r360-form__root-title').map(item => item.text())).toEqual(['360°反馈', '留言'])
    expect(wrapper.findAll('.r360-table__details .readonly-answer')).toHaveLength(2)

    await wrapper.get('.r360-tools__btn--collapse').trigger('click')
    expect(wrapper.get('.r360-table__details').isVisible()).toBe(false)
    await wrapper.get('.r360-table__cell').trigger('click')
    expect(wrapper.get('.r360-table__details').isVisible()).toBe(true)
    await wrapper.get('.r360-table__row').trigger('keydown', { key: 'Enter' })
    expect(wrapper.get('.r360-table__details').isVisible()).toBe(false)
  })

  it('renders exact statistics order and separate hover popovers', async () => {
    const reviewers = [{ name: '评估人甲', sub: '直属上级 | 所属部门 | 系统默认邀请' }]
    const wrapper = mountPreview({ evaluatedCount: 1, expectedCount: 3, relationTotal: 1, tableRows: reviewers })
    expect(wrapper.get('.r360-info').text()).toBe('已评估1/3：直属上级1')
    const numbers = wrapper.findAll('.r360-info__num')
    expect(numbers.map(item => item.text())).toEqual(['1/3', '1'])

    await numbers[0].trigger('mouseenter')
    expect(document.body.querySelector('.r360-evaluated-tooltip')?.textContent).toContain('已评估: 1')
    expect(document.body.querySelector('.r360-evaluated-tooltip .r360-avatar')).not.toBeNull()
    expect(document.body.querySelector('.r360-relation-tooltip')).toBeNull()
    await numbers[0].trigger('mouseleave')

    await numbers[1].trigger('mouseenter')
    expect(document.body.querySelector('.r360-relation-tooltip')).not.toBeNull()
    expect(document.body.querySelector('.r360-relation-tooltip .r360-avatar')).not.toBeNull()
    expect(document.body.querySelector('.r360-evaluated-tooltip')).toBeNull()
  })
})
