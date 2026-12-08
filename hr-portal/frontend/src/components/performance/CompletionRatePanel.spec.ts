import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CompletionRatePanel from './CompletionRatePanel.vue'
import panelSource from './CompletionRatePanel.vue?raw'
import sectionCardHeaderSource from './PerformanceSectionCardHeader.vue?raw'
import filterButtonSource from './PerformanceFilterButton.vue?raw'
import completionCardSource from './CompletionNodeCard.vue?raw'
import gridCardSource from './PerformanceGridCard.vue?raw'

const nodes = [
  { key: 'work-summary', title: '填写工作总结', progress: '98.28%', canRemind: true, deadline: '2026-07-10 23:59（GMT+8）（已截止）' },
  { key: 'view-result', title: '查看绩效结果', progress: '60.00%', completionStatus: '3/5', openedProgress: '60.00%', openedCompletionStatus: '3/5', reconsideredProgress: '33.33%', reconsideredCompletionStatus: '1/3', reconsideredDeadline: '2026-08-20 23:59（GMT+8）（已截止）', canOpenResult: true, openableCount: 4, deadline: null },
  { key: 'result-reconsideration', title: '结果复议处理', progress: '0.00%', deadline: '2026-08-28 23:59（GMT+8）（已截止）' },
]

function mountPanel() {
  return mount(CompletionRatePanel, { props: { nodes } })
}

describe('CompletionRatePanel', () => {
  it('restores department expansion and sorting while refreshing without hiding the table', async () => {
    let resolve!: (data: any) => void
    const data = { columns: [{ key: 'work-summary', title: '工作总结' }], rows: [{ id: '部门', department: '部门', metrics: {}, children: [{ id: '部门/小组', department: '小组', metrics: {} }] }] }
    const wrapper = mount(CompletionRatePanel, { props: { nodes, cycleId: 1, viewMode: 'by-org', departmentProvider: vi.fn(() => new Promise<import('@/api/performance').ProjectManagementDepartmentCompletion>(done => { resolve = done })), initialState: { department: data, expanded: ['部门'], sortKey: 'department', sortOrder: 'asc', resultView: 'reconsidered' } } })
    await flushPromises()
    expect(wrapper.find('.department-table').exists()).toBe(true)
    expect(wrapper.find('.department-state').exists()).toBe(false)
    expect(wrapper.text()).toContain('小组')
    expect(wrapper.vm.returnState()).toMatchObject({ expanded: ['部门'], sortKey: 'department', sortOrder: 'asc', resultView: 'reconsidered' })
    resolve(data)
    await flushPromises()
    expect(wrapper.text()).toContain('小组')
    wrapper.unmount()
  })

  it('renders the captured header bar title, segmented tools and filter button', () => {
    const wrapper = mountPanel()
    expect(wrapper.text()).toContain('完成率')
    expect(wrapper.find('.header-bar').exists()).toBe(true)
    expect(wrapper.findAll('.segmented-control')).toHaveLength(2)
    const labels = wrapper.findAll('.segment').map(item => item.text())
    expect(labels).toEqual(['全部', '按部门', '已开通', '已复议'])
    expect(wrapper.find('.filter-button').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('.segment')[3].attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('.segment')[3].attributes('title')).toBeUndefined()
  })

  it('switches result completion statistics and deadline without mutating ordinary nodes', async () => {
    const wrapper = mountPanel()
    const ordinaryCardText = wrapper.findAll('.completion-node-card')[2].text()
    await wrapper.get('input[type="radio"][value="reconsidered"]').setValue(true)
    expect(wrapper.findAll('.completion-node-card')[0].find('.card-progress').text()).toBe('98.28%')
    expect(wrapper.findAll('.completion-node-card')[1].find('.card-progress').text()).toBe('33.33%')
    expect(wrapper.findAll('.completion-node-card')[1].text()).toContain('完成情况：1/3')
    expect(wrapper.findAll('.completion-node-card')[1].text()).toContain('截止时间：2026-08-20 23:59（GMT+8）（已截止）')
    expect(wrapper.findAll('.completion-node-card')[2].text()).toBe(ordinaryCardText)
    await wrapper.get('input[type="radio"][value="opened"]').setValue(true)
    expect(wrapper.findAll('.completion-node-card')[1].find('.card-progress').text()).toBe('60.00%')
    expect(wrapper.findAll('.completion-node-card')[1].text()).toContain('完成情况：3/5')
    expect(wrapper.findAll('.completion-node-card')[1].text()).toContain('截止时间：--')
    expect(wrapper.findAll('.completion-node-card')[2].text()).toBe(ordinaryCardText)
    wrapper.unmount()
  })

  it.each([undefined, null])('does not reuse the opening deadline when reconsideration deadline is %s', async reconsideredDeadline => {
    const deadline = '2099-08-28 23:59（GMT+8）'
    const node = { ...nodes[1], deadline, reconsideredDeadline, reconsideredProgress: '0.00%', reconsideredCompletionStatus: '0/0' }
    const wrapper = mount(CompletionRatePanel, { props: { nodes: [node] } })
    expect(wrapper.get('.time-text').text()).toBe(`截止时间：${deadline}`)
    await wrapper.get('input[type="radio"][value="reconsidered"]').setValue(true)
    expect(wrapper.get('.card-progress').text()).toBe('0.00%')
    expect(wrapper.get('.status-text').text()).toBe('完成情况：0/0')
    expect(wrapper.get('.time-text').text()).toBe('截止时间：--')
    await wrapper.get('input[type="radio"][value="opened"]').setValue(true)
    expect(wrapper.get('.time-text').text()).toBe(`截止时间：${deadline}`)
    expect(node.deadline).toBe(deadline)
    wrapper.unmount()
  })

  it('renders node cards with progress and deadline, and -- for missing deadline', () => {
    const wrapper = mountPanel()
    const cards = wrapper.findAll('.completion-node-card')
    expect(cards).toHaveLength(3)
    expect(cards[0].find('.card-progress').text()).toBe('98.28%')
    expect(cards[0].text()).toContain('完成情况：--')
    expect(cards[0].text()).toContain('截止时间：2026-07-10 23:59（GMT+8）（已截止）')
    expect(cards[1].text()).toContain('截止时间：--')
  })

  it('shows 去催办 on eligible cards and 去开通 only when server capability and count allow it', () => {
    const wrapper = mountPanel()
    const buttons = wrapper.findAll('.text-button')
    expect(buttons).toHaveLength(2)
    expect(buttons.map(item => item.text())).toEqual(['去催办', '去开通'])
    expect(buttons[0].attributes('aria-label')).toBe('去催办')
    expect(buttons[1].attributes('aria-label')).toBe('去开通')
    expect(wrapper.find('[data-icon="BellOutlined"]').exists()).toBe(false)
    expect(wrapper.find('[data-icon="PaReleaseResultOutlined"]').exists()).toBe(false)
  })

  it.each([
    { canOpenResult: false, openableCount: 2, visible: false },
    { canOpenResult: true, openableCount: 0, visible: false },
    { canOpenResult: undefined, openableCount: 2, visible: false },
    { canOpenResult: true, openableCount: undefined, visible: false },
    { canOpenResult: true, openableCount: 2, visible: true },
  ])('uses server opening capability and count: $canOpenResult/$openableCount', ({ visible, ...capability }) => {
    const wrapper = mount(CompletionRatePanel, { props: { nodes: [{ ...nodes[1], ...capability }] } })
    expect(wrapper.findAll('.node-action')).toHaveLength(visible ? 1 : 0)
    wrapper.unmount()
  })

  it('emits a business action instead of handling reminder and enablement internally', async () => {
    const wrapper = mountPanel()
    const buttons = wrapper.findAll('.text-button')

    await buttons[0].trigger('click')
    await buttons[1].trigger('click')

    expect(wrapper.emitted('action')).toEqual([
      [expect.objectContaining({ action: 'remind', nodeKey: 'work-summary', title: '填写工作总结' })],
      [expect.objectContaining({ action: 'enable-result', nodeKey: 'view-result' })],
    ])
  })

  it('renders 未开始 with the captured muted typography and hides actions', () => {
    const wrapper = mount(CompletionRatePanel, {
      props: {
        nodes: [{ key: 'future', title: '未来环节', progress: '未开始', completionStatus: '0/406', deadline: '2099-01-01 23:59（GMT+8）', status: 'not_started' }],
      },
    })

    expect(wrapper.find('.card-progress').text()).toBe('未开始')
    expect(wrapper.find('.card-progress').classes()).toContain('no-start')
    expect(wrapper.findAll('.text-button')).toHaveLength(0)
    expect(completionCardSource).toMatch(/\.card-progress\.no-start\s*\{[^}]*font-size:\s*var\(--font-size-xl\);[^}]*font-weight:\s*var\(--font-weight-semibold\);[^}]*color:\s*var\(--color-text-placeholder\)/s)
  })

  it('keeps all node cards and actions inside the responsive scroll region', () => {
    const wrapper = mountPanel()
    const grid = wrapper.get('.node-grid-scroll > .node-grid')
    expect(grid.findAll('.completion-node-card')).toHaveLength(nodes.length)
    expect(grid.findAll('.card-bottom > .node-action').map(button => button.text())).toEqual(['去催办', '去开通'])
    expect(panelSource).toMatch(/\.node-grid-scroll\s*\{[^}]*overflow-x:\s*auto/)
    expect(panelSource).toMatch(/grid-template-columns:\s*repeat\(auto-fill,[^;]*var\(--performance-completion-card-min-width\)/)
    expect(panelSource).toMatch(/\.node-grid\s*\.node-action\s*\{[^}]*flex:\s*none/)
  })

  it('uses the captured geometry and typography for the header and node cards', () => {
    expect(sectionCardHeaderSource).toMatch(/\.header-bar\s*\{[^}]*width:\s*2px;[^}]*height:\s*16px;[^}]*background:\s*#3370ff/s)
    expect(filterButtonSource).toMatch(/\.filter-button:hover\s*\{[^}]*background:\s*var\(--performance-button-secondary-hover-background\);/s)
    expect(filterButtonSource).toMatch(/\.filter-button:active\s*\{[^}]*background:\s*var\(--color-surface-disabled\);/s)
    expect(completionCardSource).toMatch(/font-family:\s*'DIN Alternate'/)
    expect(completionCardSource).toMatch(/font-size:\s*var\(--performance-completion-progress-font-size\);[^}]*color:\s*var\(--color-primary\)/s)
    expect(gridCardSource).toMatch(/border:\s*1px solid #dee0e3;[^}]*border-radius:\s*8px/s)
    expect(panelSource).toMatch(/\.node-grid\s*\{[^}]*gap:\s*var\(--spacing-4\)/)
  })
})


describe('department completion interactions', () => {
  it('keeps the completion controls while waiting for the department table', async () => {
    let resolve!: (value: import('@/api/performance').ProjectManagementDepartmentCompletion) => void
    const provider = vi.fn(() => new Promise<import('@/api/performance').ProjectManagementDepartmentCompletion>(done => { resolve = done }))
    const wrapper = mount(CompletionRatePanel, { props: { nodes, cycleId: 3, viewMode: 'by-org', departmentProvider: provider } })
    try {
      expect(wrapper.find('.toolbar').exists()).toBe(true)
      expect(wrapper.get('.department-view [role="progressbar"]').attributes('aria-label')).toBe('正在加载组织完成率')
      expect(wrapper.find('thead').exists()).toBe(false)
      resolve({ columns: [{ key: 'self-review', title: '自评' }], rows: [{ id: 'dept', department: '部门A', metrics: {} }] })
      await flushPromises()
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
      expect(wrapper.get('thead').text()).toContain('自评')
      expect(wrapper.get('tbody').text()).toContain('部门A')
    } finally { wrapper.unmount() }
  })
  it('loads scoped rows, expands children and sorts the departments', async () => {
    const provider = vi.fn().mockResolvedValue({ columns: [{ key: 'self-review', title: '自评' }], rows: [
      { id: '公司/部门A', department: '部门A', metrics: { 'self-review': { completion_rate: 50, completed_count: 1, total_count: 2 } }, children: [{ id: '公司/部门A/子部门C', department: '子部门C', metrics: { 'self-review': { completion_rate: 0, completed_count: 0, total_count: 1 } } }] },
      { id: '公司/部门B', department: '部门B', metrics: { 'self-review': { completion_rate: 100, completed_count: 1, total_count: 1 } } },
    ] })
    const wrapper = mount(CompletionRatePanel, { props: { nodes: [], cycleId: 3, departmentProvider: provider, viewMode: 'by-person' } })
    await wrapper.get('input[type="radio"][value="by-org"]').setValue(true)
    expect(wrapper.emitted('update:viewMode')).toEqual([['by-org']])
    await wrapper.setProps({ viewMode: 'by-org' })
    await flushPromises()
    expect(provider).toHaveBeenCalledWith(3)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    await wrapper.get('[aria-label="展开部门A"]').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.text()).toContain('子部门C')
    await wrapper.findAll('.performance-sort-header')[1].trigger('click')
    expect(wrapper.find('tbody tr').text()).toContain('部门B')
    wrapper.unmount()
  })

  it('emits the clicked department cell rate with its own metrics and path', async () => {
    const provider = vi.fn().mockResolvedValue({ columns: [{ key: 'self-review', title: '自评' }], rows: [
      { id: '公司/部门A', department: '部门A', metrics: { 'self-review': { completion_rate: 50, completed_count: 1, total_count: 2 } } },
    ] })
    const wrapper = mount(CompletionRatePanel, { props: { nodes: [], cycleId: 3, departmentProvider: provider, viewMode: 'by-org' } })
    await flushPromises()
    await wrapper.get('.rate-link').trigger('click')
    expect(wrapper.emitted('action')).toEqual([[expect.objectContaining({
      action: 'remind', nodeKey: 'self-review', title: '自评', departmentPath: '公司/部门A',
      description: '完成率：50.00%　|　完成情况：1/2',
    })]])
    wrapper.unmount()
  })

  it('does not show reminder actions when eligibility is false', () => {
    const wrapper = mount(CompletionRatePanel, { props: { nodes: [{ key: 'summary', title: '总结', progress: '100%', deadline: null, status: 'completed', canRemind: false }] } })
    expect(wrapper.findAll('.node-action')).toHaveLength(0)
    wrapper.unmount()
  })
})
