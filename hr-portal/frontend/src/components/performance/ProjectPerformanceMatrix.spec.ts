import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { projectManagementApi, type MatrixPeopleSelection, type PeoplePageQuery, type ProjectMatrix } from '@/api/performance'

vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, projectManagementApi: { ...actual.projectManagementApi, matrix: vi.fn() } }
})

import ProjectPerformanceMatrix from './ProjectPerformanceMatrix.vue'
import matrixSource from './ProjectPerformanceMatrix.vue?raw'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import { projectManagementApi as mockedApi } from '@/api/performance'
import MatrixPeopleDialog from './MatrixPeopleDialog.vue'
import UiSurface from '../ui/UiSurface.vue'
import UiFullScreenModal from '../ui/UiFullScreenModal.vue'
import UiTable from '../ui/UiTable.vue'
import PerformanceManagementTable from './PerformanceManagementTable.vue'
import PerformanceListToolbar from './PerformanceListToolbar.vue'

const matrixOf = (overrides: Partial<ProjectMatrix> = {}): ProjectMatrix => ({
  source: 'template_final_result',
  dimension: 'rating',
  display_modes: ['name', 'count'],
  total: 3,
  completed_count: 2,
  pending_count: 1,
  ratings: [{ key: 'one', label: '1星', color: 'rgb(251, 191, 188)' }, { key: 'five', label: '5星', color: '#3370ff' }],
  pending_rows: [{ level: 'J3', total: 1, cells: { pending: { count: 1, people: [{ employee_no: 'E003', display_name: '员工三', employment_status: '离职' }] } } }],
  completed_rows: [{ level: 'J6', total: 2, cells: {
    one: { count: 1, people: [{ employee_no: 'E001', display_name: '员工一', employment_status: '在职' }] },
    five: { count: 1, people: [{ employee_no: 'E002', display_name: '员工二', employment_status: '在职' }] },
  } }],
  ...overrides,
})

describe('ProjectPerformanceMatrix', () => {
  it('renders one shared dimension selector and drills into the loaded dimension after a slow switch', async () => {
    const indicators = [{ key: 'rating:grade', label: '绩效评级' }, { key: 'rating:potential', label: '发展潜力' }]
    let resolve!: (value: ProjectMatrix) => void
    const provider = vi.fn((key?: string) => key
      ? new Promise<ProjectMatrix>(done => { resolve = done })
      : Promise.resolve(matrixOf({ indicators, indicatorKey: indicators[0].key })))
    const peopleProvider = vi.fn().mockResolvedValue({ items: [], total: 0 })
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7, provider, peopleProvider, stableLoading: true } })
    try {
      await flushPromises()
      const select = (label: string) => wrapper.findAllComponents({ name: 'PerformanceSearchSelect' }).find(control => control.props('ariaLabel') === label)!
      expect(wrapper.findAll('[aria-label="评估维度"]')).toHaveLength(1)
      expect(wrapper.get('.matrix-selects > .matrix-display-select').find('[aria-label="评估维度"]').exists()).toBe(true)
      expect(wrapper.get('.matrix-selects > .matrix-display-select').attributes('title')).toBe('评估维度：绩效评级')
      expect(select('评估维度').props('options')).toEqual(indicators.map(({ key, label }) => ({ value: key, label, selectedLabel: `评估维度：${label}` })))
      expect(select('评估维度').props('modelValue')).toBe('rating:grade')
      select('展示方式').vm.$emit('update:modelValue', 'count')
      await wrapper.vm.$nextTick()
      await wrapper.get('button[aria-label="查看J61星1人"]').trigger('click')
      await flushPromises()
      expect(peopleProvider.mock.calls[0][0]).toEqual({ level: 'J6', ratingKey: 'one', bu: null, indicatorKey: 'rating:grade' })
      select('评估维度').vm.$emit('update:modelValue', 'rating:potential')
      await wrapper.vm.$nextTick()
      expect(provider).toHaveBeenLastCalledWith('rating:potential')
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(true)
      expect(wrapper.findComponent(MatrixPeopleDialog).exists()).toBe(false)
      resolve(matrixOf({ indicators, indicatorKey: 'rating:potential', ratings: [{ key: 'high', label: '高', color: null }], completed_rows: [{ level: 'J6', total: 1, cells: { high: { count: 1, people: [{ employee_no: 'E002', display_name: '员工二', employment_status: '在职' }] } } }] }))
      await flushPromises()
      expect(select('评估维度').props('modelValue')).toBe('rating:potential')
      expect(wrapper.text()).toContain('评估维度：发展潜力')
      await wrapper.get('button[aria-label="查看J6高1人"]').trigger('click')
      await flushPromises()
      expect(peopleProvider.mock.calls[1][0]).toEqual({ level: 'J6', ratingKey: 'high', bu: null, indicatorKey: 'rating:potential' })
    } finally { wrapper.unmount() }
  })

  it('searches the authorized cell provider when BU filtering hides an incomplete people pool', async () => {
    const data = matrixOf()
    const cell = data.completed_rows[0].cells.one
    cell.count = 2
    cell.people[0].bu = 'BU 1'
    const match = {
      id: 4, employee_no: 'E004', display_name: '未预载员工', avatar_url: null, rating: null, rating_tone: null, completion: null,
      job_family: null, job_category: null, job_sequence: null, position_level: 'J6', hire_date: null, department: null, employee_type: null, employment_status: null,
    }
    const peopleProvider = vi.fn((_selection: MatrixPeopleSelection, { candidatesOnly }: PeoplePageQuery) => Promise.resolve({
      items: candidatesOnly ? [match] : [], total: candidatesOnly ? 1 : 0, page: 1, page_size: 50,
    }))
    const wrapper = mount(ProjectPerformanceMatrix, {
      props: { projectId: 7, provider: async () => data, peopleProvider },
    })
    try {
      await flushPromises()
      await wrapper.findAll('[role="tab"]').find(tab => tab.text().startsWith('BU 1'))!.trigger('click')
      wrapper.findAllComponents({ name: 'PerformanceSearchSelect' }).find(control => control.props('ariaLabel') === '展示方式')!.vm.$emit('update:modelValue', 'count')
      await wrapper.vm.$nextTick()
      await wrapper.get('button[aria-label="查看J61星1人"]').trigger('click')
      const dialog = wrapper.getComponent(MatrixPeopleDialog)
      expect(dialog.props('candidatePeople')).toBeUndefined()
      const toolbar = dialog.getComponent(PerformanceListToolbar)
      expect((await toolbar.props('memberSearch')!('E004')).map(person => person.display_name)).toEqual(['未预载员工'])
      expect(peopleProvider).toHaveBeenLastCalledWith({ level: 'J6', ratingKey: 'one', bu: 'BU 1' }, { keyword: 'E004', page: 1, pageSize: 50, candidatesOnly: true })
    } finally { wrapper.unmount() }
  })

  it('opens the sole dimension without fetching it again and clears selection across scopes', async () => {
    const indicator = { key: 'rating:grade', label: '绩效评级' }
    const provider = vi.fn().mockResolvedValue(matrixOf({ indicators: [indicator], indicatorKey: indicator.key }))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, scopeKey: 'team', provider, readonly: true }, global: { stubs: { Teleport: true } } })
    try {
      await flushPromises()
      const dimension = wrapper.get('.matrix-selects > .matrix-display-select')
      expect(dimension.get('.performance-select-shell__tag-content').text()).toBe('评估维度：绩效评级')
      expect(dimension.attributes('title')).toBe('评估维度：绩效评级')
      await dimension.get('.performance-select-shell__selector').trigger('click')
      const options = dimension.get('[role="listbox"]').findAll('[role="option"]')
      expect(options).toHaveLength(1)
      expect(options[0].text()).toBe('绩效评级')
      expect(options[0].attributes('aria-selected')).toBe('true')
      await options[0].trigger('click')
      expect(dimension.find('[role="listbox"]').exists()).toBe(false)
      expect(provider).toHaveBeenCalledTimes(1)
      const empty = vi.fn().mockResolvedValue(matrixOf({ indicators: [], indicatorKey: null }))
      await wrapper.setProps({ scopeKey: 'focus', provider: empty })
      await flushPromises()
      expect(empty).toHaveBeenCalledWith()
      expect(wrapper.find('[aria-label="评估维度"]').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('评估维度：')
    } finally { wrapper.unmount() }
  })

  it('allows choosing the sole explicit dimension from mixed defaults and recovering from a rejected switch', async () => {
    const indicators = [{ key: 'rating:potential', label: '发展潜力' }]
    const mixed = matrixOf({ indicators, indicatorKey: null, indicatorLabel: '各项目默认' })
    const provider = vi.fn().mockResolvedValueOnce(mixed).mockRejectedValueOnce(new Error('RATING_SCALE_CONFLICT')).mockResolvedValueOnce(mixed)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, provider, readonly: true } })
    try {
      await flushPromises()
      const selector = wrapper.findAllComponents({ name: 'PerformanceSearchSelect' }).find(control => control.props('ariaLabel') === '评估维度')!
      expect(selector.props('modelValue')).toBeNull()
      expect(selector.props('placeholder')).toBe('评估维度：各项目默认')
      selector.vm.$emit('update:modelValue', 'rating:potential')
      await flushPromises()
      expect(provider).toHaveBeenLastCalledWith('rating:potential')
      expect(wrapper.find('thead').exists()).toBe(false)
      await wrapper.findAll('button').find(button => button.text() === '恢复默认维度')!.trigger('click')
      await flushPromises()
      expect(provider).toHaveBeenLastCalledWith()
      expect(wrapper.text()).toContain('评估维度：各项目默认')
    } finally { wrapper.unmount() }
  })

  it('keeps a single matrix spinner and never paints the previous scope header', async () => {
    let resolveOld!: (value: ProjectMatrix) => void
    let resolveNew!: (value: ProjectMatrix) => void
    const provider = vi.fn(() => new Promise<ProjectMatrix>(done => { resolveOld = done }))
    const nextProvider = vi.fn(() => new Promise<ProjectMatrix>(done => { resolveNew = done }))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, provider, stableLoading: true } })
    try {
      await flushPromises()
      expect(wrapper.findAll('[role="progressbar"]')).toHaveLength(1)
      expect(wrapper.find('thead').exists()).toBe(false)
      await wrapper.setProps({ provider: nextProvider })
      resolveOld(matrixOf({ ratings: [{ key: 'old', label: '旧表头', color: '#3370ff' }] }))
      await flushPromises()
      expect(wrapper.findAll('[role="progressbar"]')).toHaveLength(1)
      expect(wrapper.text()).not.toContain('旧表头')
      resolveNew(matrixOf())
      await flushPromises()
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('1星')
      expect(wrapper.text()).toContain('员工一')
      expect(provider).toHaveBeenCalledOnce()
      expect(nextProvider).toHaveBeenCalledOnce()
    } finally { wrapper.unmount() }
  })

  it('uses current BU counts for name widths and clears those constraints in count mode', async () => {
    const data = matrixOf()
    data.ratings.unshift({ key: 'empty', label: '空评级', color: null })
    data.completed_rows[0].cells.one.people[0].bu = 'BU 1'
    data.completed_rows[0].cells.five.people[0].bu = 'BU 2'
    data.pending_rows[0].level = data.completed_rows[0].level
    const provider = vi.fn().mockResolvedValue(data)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7, provider } })
    const originalRect = HTMLElement.prototype.getBoundingClientRect
    const measureCompletedCell = vi.fn(() => new DOMRect())
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this instanceof HTMLTableCellElement && this.closest('.completed-table')) return measureCompletedCell()
      return originalRect.call(this)
    })
    try {
      await flushPromises()
      const select = wrapper.findAllComponents({ name: 'PerformanceSearchSelect' }).find(control => control.props('ariaLabel') === '展示方式')!
      const setMode = async (mode: 'count' | 'name') => {
        select.vm.$emit('update:modelValue', mode)
        await flushPromises()
      }
      const width = () => wrapper.get<HTMLElement>('.completed-table-wrap').element.style.getPropertyValue('--matrix-completed-name-width')
      const emptyColumns = () => ['header', 'body'].map(part => wrapper.get(`.completed-${part}-table`).findAll('.completed-rating-col').map(col => col.classes().includes('completed-rating-col--empty')))
      const assertLayout = (expectedWidth: string, empty: boolean[]) => {
        expect(width()).toBe(expectedWidth)
        expect(emptyColumns()).toEqual([empty, empty])
      }
      const minWidth = (empty: number, occupied: number) => `calc(var(--performance-matrix-level-column-width) + ${empty} * var(--performance-matrix-empty-rating-width) + ${occupied} * var(--performance-matrix-occupied-rating-min-width))`
      assertLayout(`max(100%, ${minWidth(1, 2)})`, [true, false, false])
      await wrapper.findAll('[role="tab"]').find(tab => tab.text().startsWith('BU 1'))!.trigger('click')
      await flushPromises()
      const buWidth = `max(100%, ${minWidth(2, 1)})`
      assertLayout(buWidth, [true, false, true])
      await setMode('count')
      assertLayout('', [false, false, false])
      await setMode('name')
      assertLayout(buWidth, [true, false, true])
      await setMode('count')
      assertLayout('', [false, false, false])
      await wrapper.findAll('[role="tab"]').find(tab => tab.text().startsWith('--'))!.trigger('click')
      const assertEmpty = () => {
        assertLayout('', [false, false, false])
        expect(wrapper.find('.pending-block').exists()).toBe(true)
        expect(wrapper.findAll('.completed-body-table tbody td')).toHaveLength(1)
        const empty = wrapper.get('.completed-body-table td.matrix-empty')
        expect(empty.attributes('colspan')).toBe('4')
        expect(empty.text()).toBe('暂无数据')
        expect(empty.get('img').attributes()).toMatchObject({ src: '/performance-no-submit.svg', alt: '' })
      }
      assertEmpty()
      await setMode('name')
      assertEmpty()
      await wrapper.findAll('[role="tab"]').find(tab => tab.text().startsWith('BU 1'))!.trigger('click')
      await flushPromises()
      assertLayout(buWidth, [true, false, true])
      expect(wrapper.find('.completed-body-table .matrix-empty').exists()).toBe(false)
      expect(wrapper.findAll('.completed-body-table .matrix-zero')).toHaveLength(2)
      expect(measureCompletedCell).not.toHaveBeenCalled()
      expect(provider).toHaveBeenCalledTimes(1)
    } finally {
      rect.mockRestore()
      wrapper.unmount()
    }
  })

  it('ignores stale people-provider replies and keeps query state after member selection', async () => {
    let resolve!: (value: any) => void
    const first = vi.fn(() => new Promise<any>(done => { resolve = done }))
    const member = { id: 1, employee_no: 'new', display_name: '新查询人员', can_view_detail: true }
    const second = vi.fn().mockResolvedValue({ items: [member], total: 1, page: 1, page_size: 50, allowed_column_keys: ['name'], sort_keys: ['name'] })
    const wrapper = mount(MatrixPeopleDialog, { props: { modelValue: true, projectId: 0, cycleName: '本期', description: '统计条件', provider: first } })
    try {
      await flushPromises()
      await wrapper.setProps({ provider: second })
      await flushPromises()
      resolve({ items: [{ ...member, display_name: '旧查询人员' }], total: 1 })
      await flushPromises()
      expect(wrapper.text()).toContain('新查询人员')
      expect(wrapper.text()).not.toContain('旧查询人员')
      expect((wrapper.getComponent(PerformanceManagementTable).props('columns') || []).map(column => column.key)).toEqual(['name'])
      await wrapper.get('tbody tr').trigger('click')
      expect(wrapper.emitted('select-member')?.[0]?.[0]).toMatchObject({ employee_no: 'new' })
      expect(wrapper.props('modelValue')).toBe(true)
    } finally { wrapper.unmount() }
  })
  it('searches all people in a local cell and selects an exact ID', async () => {
    const people = [...Array.from({ length: 55 }, (_, i) => ({ employee_no: `A${i}`, display_name: `阿${i}` })),
      { employee_no: 'E001', display_name: '同名' }, { employee_no: 'E0010', display_name: '同名' }]
      .map(person => ({ ...person, employment_status: null }))
    const wrapper = mount(MatrixPeopleDialog, { props: { modelValue: true, projectId: 0, cycleName: '本期', people } })
    try {
      await flushPromises()
      expect(wrapper.text()).not.toContain('同名')
      const toolbar = wrapper.getComponent(PerformanceListToolbar)
      expect((await toolbar.props('memberSearch')!('同名')).map(person => person.employee_no)).toEqual(['E001', 'E0010'])
      expect((await toolbar.props('memberSearch')!('e0010')).map(person => person.employee_no)).toEqual(['E0010'])
      toolbar.vm.$emit('update:employeeNo', 'E001')
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain('同名')
    } finally { wrapper.unmount() }
  })
  beforeEach(() => {
    vi.mocked(mockedApi.matrix).mockReset()
  })

  it('loads a cycle-scoped readonly provider without a project id', async () => {
    const provider = vi.fn().mockResolvedValue(matrixOf())
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, provider, readonly: true } })
    await flushPromises()
    expect(provider).toHaveBeenCalledOnce()
    expect(mockedApi.matrix).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('员工三')
    expect(wrapper.text()).toContain('员工一')
    expect(wrapper.text()).toContain('（1 人）')
    expect(wrapper.text()).toContain('（2 人）')
    wrapper.unmount()
  })

  it('loads the cycle provider with project zero, drills into real people and preserves detail permissions', async () => {
    const data = matrixOf()
    data.completed_rows[0].cells.one = { count: 2, people: [
      { employee_no: 'E1', display_name: '合法项目四人员', employment_status: 'ACTIVE', project_id: 4, root_review_id: 41, can_view_detail: true },
      { employee_no: 'E2', display_name: '无详情人员', employment_status: 'ACTIVE', project_id: 5, can_view_detail: false },
    ] }
    const provider = vi.fn().mockResolvedValue(data)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, scopeKey: 'hrbp:1', provider } })
    try {
      await flushPromises()
      expect(provider).toHaveBeenCalledOnce()
      expect(mockedApi.matrix).not.toHaveBeenCalled()
      wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
      await flushPromises()
      await wrapper.get('button[aria-label="查看J61星2人"]').trigger('click')
      const dialog = wrapper.getComponent(MatrixPeopleDialog)
      expect(dialog.text()).toContain('合法项目四人员')
      expect(dialog.text()).toContain('无详情人员')
      expect(dialog.findAll('tbody tr')).toHaveLength(2)
      await dialog.findAll('tbody tr')[1].trigger('click')
      expect(wrapper.emitted('open-member')).toBeUndefined()
      await dialog.findAll('tbody tr')[0].trigger('click')
      expect(wrapper.emitted('open-member')?.[0]?.[0]).toMatchObject({ project_id: 4, root_review_id: 41, can_view_detail: true })
    } finally { wrapper.unmount() }
  })

  it('uses the same permitted detail event for pending and completed people', async () => {
    const data = matrixOf()
    data.pending_rows[0].cells.pending.people = [
      { employee_no: 'P1', display_name: '待评人员', employment_status: '在职', project_id: 4, root_review_id: 41, can_view_detail: true },
      { employee_no: 'P2', display_name: '无权人员', employment_status: '在职', project_id: 5, can_view_detail: false },
    ]
    data.completed_rows[0].cells.one.people = [{ employee_no: 'C1', display_name: '已评人员', employment_status: '在职', project_id: 4, root_review_id: 42, can_view_detail: true }]
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, provider: async () => data } })
    try {
      await flushPromises()
      const pending = wrapper.findAll('.pending-block .person-name')
      await pending[1].trigger('click')
      expect(wrapper.emitted('open-member')).toBeUndefined()
      await pending[0].trigger('click')
      await wrapper.get('.completed-block .person-name').trigger('click')
      expect(wrapper.emitted('open-member')).toEqual([
        [{ project_id: 4, employee_no: 'P1', root_review_id: 41, can_view_detail: true }],
        [{ project_id: 4, employee_no: 'C1', root_review_id: 42, can_view_detail: true }],
      ])
    } finally { wrapper.unmount() }
  })

  it('discards a prior scope response and closes the prior drilldown', async () => {
    let resolve!: (value: ProjectMatrix) => void
    const first = vi.fn(() => new Promise<ProjectMatrix>(done => { resolve = done }))
    const second = vi.fn().mockResolvedValue(matrixOf({ total: 19 }))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, scopeKey: 'hrbp', provider: first } })
    try {
      await flushPromises()
      await wrapper.setProps({ scopeKey: 'project_admin', provider: second })
      await flushPromises()
      expect(wrapper.text()).toContain('(2/19)')
      resolve(matrixOf({ total: 99 }))
      await flushPromises()
      expect(wrapper.text()).toContain('(2/19)')
      expect(wrapper.text()).not.toContain('(2/99)')
    } finally { wrapper.unmount() }
  })

  it('keeps the entire matrix inside one shared white surface across loading and empty states', async () => {
    let resolve!: (value: ProjectMatrix) => void
    vi.mocked(mockedApi.matrix).mockReturnValue(new Promise(value => { resolve = value }))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await wrapper.vm.$nextTick()

    const surface = wrapper.getComponent(PerformanceSurfaceCard)
    expect(surface.element).toBe(wrapper.element)
    expect(wrapper.findAll('.surface-card')).toHaveLength(1)
    expect(surface.find('.matrix-state').exists()).toBe(true)
    expect(surface.find('.section-card-header').exists()).toBe(false)
    // 吸附式 tabs 下，矩阵工具条（全部/筛选）锁定在 Tab 区高度之下（content padding-top 20 已抵消），作为标题完整 stick 不半漏
    expect(matrixSource).toMatch(/\.matrix-toolbar\s*\{[^}]*position:\s*sticky;[^}]*top:\s*calc\(var\(--performance-tab-area-height\) - var\(--performance-review-surface-inset\)\)/)

    resolve(matrixOf({ total: 0, completed_count: 0, pending_count: 0, ratings: [], pending_rows: [], completed_rows: [] }))
    await flushPromises()
    expect(wrapper.find('.pending-block').exists()).toBe(false)
    const empty = wrapper.get('.completed-body-table td.matrix-empty')
    expect(empty.attributes('colspan')).toBe('1')
    expect(empty.text()).toBe('暂无数据')
    for (const selector of ['.matrix-toolbar', '.completed-heading', '.completed-table-wrap', '.matrix-empty']) {
      expect(surface.element.contains(wrapper.get(selector).element)).toBe(true)
    }
    expect(wrapper.findAll('.surface-card')).toHaveLength(1)
    wrapper.unmount()
  })

  it.each([true, false])('keeps the previous matrix height only for opted-in refreshes (%s)', async fillSurface => {
    const replies: Array<(value: ProjectMatrix) => void> = []
    const provider = vi.fn().mockResolvedValueOnce(matrixOf()).mockImplementation(() => new Promise<ProjectMatrix>(resolve => replies.push(resolve)))
    const content = document.createElement('div')
    content.className = 'management-content'
    vi.spyOn(content, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 60, 900, 600))
    const wrapper = mount(ProjectPerformanceMatrix, { attachTo: content, props: { projectId: 7, provider, stableLoading: true, fillSurface } })
    try {
      await flushPromises()
      const root = wrapper.get<HTMLElement>('.project-matrix').element
      vi.spyOn(root, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, -360, 900, 960))
      const assertPending = () => {
        expect(wrapper.findAll('[role="progressbar"]')).toHaveLength(1)
        expect(wrapper.find('thead').exists()).toBe(false)
        expect(wrapper.text()).not.toContain('员工一')
        expect(root.style.getPropertyValue('--performance-matrix-loading-height')).toBe(fillSurface ? '960px' : '')
        expect(root.style.getPropertyValue('--performance-matrix-loading-center')).toBe(fillSurface ? '690px' : '')
      }
      await wrapper.setProps({ filters: { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['one'] }] } })
      assertPending()
      await wrapper.setProps({ filters: { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['two'] }] } })
      replies[0](matrixOf())
      await flushPromises()
      assertPending()
      replies[1](matrixOf({ total: 0, completed_count: 0, pending_count: 0, completed_rows: [], pending_rows: [] }))
      await flushPromises()
      expect(wrapper.text()).toContain('暂无数据')
      expect(root.style.getPropertyValue('--performance-matrix-loading-height')).toBe('')
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('loads final-result groups and renders pending and completed sections', async () => {
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()

    expect(mockedApi.matrix).toHaveBeenCalledWith(7)
    expect(wrapper.text()).toContain('待完成评估')
    expect(wrapper.text()).toContain('（1 人）')
    expect(wrapper.text()).toContain('已完成评估')
    expect(wrapper.text()).toContain('（2 人）')
    expect(wrapper.text()).toContain('员工一')
    expect(wrapper.text()).toContain('员工三')
    expect(wrapper.findAll('.rating-chip').map(item => item.text())).toEqual(['1星', '5星'])
    expect(wrapper.find('.rating-chip').attributes('style')).toContain('--rating-bg: rgb(253, 226, 226)')
    expect(wrapper.findAll('.pending-table tbody .level-cell')).toHaveLength(1)
    expect(wrapper.findAll('.completed-table tbody .level-cell')).toHaveLength(1)
    expect(matrixSource).toMatch(/\.matrix-table tbody \.level-cell\s*\{[^}]*background:\s*var\(--ui-page-background\)/)
    expect(matrixSource).toMatch(/\.sticky-level\s*\{[^}]*background:\s*var\(--ui-page-background\)/)
  })

  it('renders names as plain spans in both groups without button chrome or changing display names', async () => {
    const data = matrixOf()
    data.pending_rows[0].cells.pending.people[0].display_name = 'alex.demo示例员工（已离职）'
    vi.mocked(mockedApi.matrix).mockResolvedValue(data)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()

    const names = wrapper.findAll('.matrix-user-block')
    expect(names.map(item => item.element.tagName)).toEqual(['SPAN', 'SPAN', 'SPAN'])
    expect(names.map(item => item.text())).toEqual(['alex.demo示例员工（已离职）', '员工一', '员工二'])
    expect(names[0].attributes('title')).toBe('alex.demo示例员工（已离职）')
    expect(wrapper.find('button.person-name').exists()).toBe(false)
    expect(wrapper.findAll('.pending-table .matrix-user-block')).toHaveLength(1)
    expect(wrapper.findAll('.completed-table .matrix-user-block')).toHaveLength(2)
    expect(matrixSource).toMatch(/\.people-cell :deep\(\.person-name\)[^{]*\{[^}]*color:\s*var\(--color-text-primary\)/)
    expect(matrixSource).toMatch(/\.people-cell :deep\(\.person-name:hover\)[^{]*\{[^}]*color:\s*var\(--performance-count-link-color\)/)
    wrapper.unmount()
  })

  it('filters BU tabs, counts, pending visibility and cycle drilldown together', async () => {
    const data = matrixOf()
    data.pending_rows[0].cells.pending.people[0].bu = '研发BU'
    data.completed_rows[0].cells.one.people[0].bu = '研发BU'
    data.completed_rows[0].cells.five.people[0].bu = '运营BU'
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 0, cycleId: 1, provider: vi.fn().mockResolvedValue(data) } })
    await flushPromises()
    expect(wrapper.findAll('[role="tab"]').map(tab => tab.text())).toEqual(['全部(2/3)', '研发BU(1/2)', '运营BU(1/1)'])
    await wrapper.findAll('[role="tab"]')[2].trigger('click')
    expect(wrapper.find('.pending-block').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('员工一')
    expect(wrapper.text()).toContain('员工二')
    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
    await flushPromises()
    expect(wrapper.get('.count-value').text()).toBe('100.0%1')
    await wrapper.get('.count-value').trigger('click')
    expect(wrapper.getComponent(MatrixPeopleDialog).props('people')?.map(person => person.employee_no)).toEqual(['E002'])
    await wrapper.findAll('[role="tab"]')[0].trigger('click')
    expect(wrapper.find('.matrix-people-dialog').exists()).toBe(false)
    expect(wrapper.find('.pending-block').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows a single BU as a title and keeps missing BU as its own group', async () => {
    const data = matrixOf()
    for (const row of [...data.pending_rows, ...data.completed_rows]) for (const cell of Object.values(row.cells)) for (const person of cell.people) person.bu = '唯一BU'
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7, provider: vi.fn().mockResolvedValue(data) } })
    await flushPromises()
    expect(wrapper.get('.matrix-bu-title').text()).toBe('唯一BU (2/3)')
    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    const next = structuredClone(data)
    next.completed_rows[0].cells.five.people[0].bu = null
    await wrapper.setProps({ scopeKey: 'new', provider: vi.fn().mockResolvedValue(next) })
    await flushPromises()
    expect(wrapper.findAll('[role="tab"]').map(tab => tab.text())).toEqual(['全部(2/3)', '唯一BU(1/2)', '--(1/1)'])
    expect(matrixSource).toContain('width: var(--performance-content-item-border-width); height: var(--performance-matrix-title-mark-height); background: var(--color-success)')
    expect(matrixSource).toContain('.pending-block .matrix-title::before { background: var(--color-warning); }')
    expect(matrixSource).not.toMatch(/\.is-detail-link\)[^{]*\{[^}]*color:/)
    wrapper.unmount()
  })

  it('passes the selected BU to project drilldown without fetching other BU members', async () => {
    const data = matrixOf()
    data.completed_rows[0].cells.one.people[0].bu = '研发BU'
    data.completed_rows[0].cells.five.people[0].bu = '运营BU'
    const members = vi.spyOn(mockedApi, 'members').mockResolvedValue({ items: [], total: 0 } as any)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7, provider: vi.fn().mockResolvedValue(data) } })
    try {
      await flushPromises()
      await wrapper.findAll('[role="tab"]').find(tab => tab.text().startsWith('运营BU'))!.trigger('click')
      wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
      await flushPromises()
      await wrapper.get('.count-value').trigger('click')
      await flushPromises()
      expect(members).toHaveBeenCalledWith(7, undefined, 1, 50, 'name', 'asc', 'J6', 'five', '运营BU')
    } finally { wrapper.unmount(); members.mockRestore() }
  })

  it('keeps expand and collapse controls as buttons while names remain spans', async () => {
    const data = matrixOf()
    const people = Array.from({ length: 8 }, (_, index) => ({ employee_no: `E${index}`, display_name: `示例员工${index}`, employment_status: '在职' }))
    data.completed_rows[0].cells.one = { count: people.length, people }
    vi.mocked(mockedApi.matrix).mockResolvedValue(data)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()

    const cell = wrapper.get('.completed-table .people-cell')
    await cell.get('button[aria-label="展开人员"]').trigger('click')
    expect(cell.classes()).toContain('expanded')
    expect(cell.findAll('span.matrix-user-block')).toHaveLength(8)
    await cell.get('button[aria-label="收起人员"]').trigger('click')
    expect(cell.classes()).not.toContain('expanded')
    wrapper.unmount()
  })

  it('switches completed cells from names to counts', async () => {
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()

    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.count-value').map(item => item.text())).toEqual(['50.0%1', '50.0%1'])
    expect(wrapper.findAll('.completed-table .person-name')).toHaveLength(0)
  })

  it('opens the people drilldown from a non-empty count cell', async () => {
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    const wrapper = mount(ProjectPerformanceMatrix, {
      props: { projectId: 7, cycleName: '2026年半年度绩效评估' },
      global: { stubs: { MatrixPeopleDialog: { props: ['modelValue', 'projectId', 'cycleName', 'level', 'ratingKey', 'ratingLabel'], template: '<div v-if="modelValue" class="matrix-people-dialog-stub">{{ cycleName }} {{ level }} {{ ratingLabel }}</div>' } } },
    })
    await flushPromises()

    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
    await wrapper.vm.$nextTick()
    await wrapper.get('button[aria-label="查看J61星1人"]').trigger('click')

    expect(wrapper.get('.matrix-people-dialog-stub').text()).toBe('2026年半年度绩效评估 J6 1星')
    expect(wrapper.find('button[aria-label*="0人"]').exists()).toBe(false)
  })

  it('opens the real count drilldown using the shared surface, toolbar and synchronized table', async () => {
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    const member = { employee_no: 'E001', display_name: '钻取员工', department_path: '集团/研发', can_view_detail: true, project_id: 7, root_review_id: 1 }
    const members = vi.spyOn(mockedApi, 'members').mockResolvedValue({ items: [member], total: 101 } as any)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7, cycleName: '2026年半年度绩效评估' } })
    try {
      await flushPromises()
      wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
      await wrapper.vm.$nextTick()
      await wrapper.get('button[aria-label="查看J61星1人"]').trigger('click')
      await flushPromises()
      expect(members).toHaveBeenCalledWith(7, undefined, 1, 50, 'name', 'asc', 'J6', 'one')
      const dialog = wrapper.getComponent(MatrixPeopleDialog)
      const surface = dialog.getComponent(UiSurface)
      expect(surface.props()).toMatchObject({ radius: 'all', minWidth: '0', shadow: true })
      expect(surface.findComponent(PerformanceListToolbar).props('searchFill')).toBe(true)
      expect(dialog.getComponent(UiFullScreenModal).props('contentScroll')).toBe('inner')
      expect(dialog.get('.matrix-people-subtitle').text()).toContain('职级：J6')
      const table = dialog.getComponent(PerformanceManagementTable)
      const uiTable = dialog.getComponent(UiTable)
      expect(table.props('scrollMode')).toBe('page')
      expect(uiTable.props('maxHeight')).toBeUndefined()
      expect(uiTable.props('stickyHeaderTop')).toBe(0)
      expect(uiTable.classes()).toContain('is-sticky-header')
      expect(uiTable.findAll('.ui-table__viewport')).toHaveLength(2)
      expect(uiTable.get('thead th.is-fixed-left').attributes('style')).toContain('left: 0px')
      await dialog.get('[aria-label="下一页"]').trigger('click')
      await flushPromises()
      expect(members).toHaveBeenLastCalledWith(7, undefined, 2, 50, 'name', 'asc', 'J6', 'one')
      const input = dialog.get('.search-input input')
      await input.trigger('focus')
      expect(input.attributes('aria-expanded')).toBe('false')
      const requests = members.mock.calls.length
      vi.useFakeTimers()
      try {
        await input.setValue('员工一')
        await vi.advanceTimersByTimeAsync(250)
        const options = new DOMWrapper(document.body).findAll('button[role="option"][data-option-value="E001"]')
        expect(options).toHaveLength(1)
        expect(members).toHaveBeenCalledTimes(requests)
        await options[0].trigger('click')
      } finally { vi.useRealTimers() }
      await flushPromises()
      expect(members).toHaveBeenLastCalledWith(7, undefined, 1, 50, 'name', 'asc', 'J6', 'one', undefined, undefined, 'E001')
      table.vm.$emit('sort-change', { key: 'position_level', order: 'desc' })
      await flushPromises()
      expect(members).toHaveBeenLastCalledWith(7, undefined, 1, 50, 'position_level', 'desc', 'J6', 'one', undefined, undefined, 'E001')
      table.vm.$emit('page-size-change', 20)
      await flushPromises()
      expect(members).toHaveBeenLastCalledWith(7, undefined, 1, 20, 'position_level', 'desc', 'J6', 'one', undefined, undefined, 'E001')
      const refresh = async () => { table.vm.$emit('page-size-change', 20); await flushPromises() }
      members.mockResolvedValueOnce({ items: [{ ...member, can_view_detail: false }], total: 1 } as any)
      await refresh()
      await uiTable.get('tbody tr').trigger('click')
      expect(wrapper.emitted('open-member')).toBeUndefined()
      members.mockResolvedValueOnce({ items: [member], total: 1 } as any)
      await refresh()
      await uiTable.get('tbody tr').trigger('click')
      expect(wrapper.emitted('open-member')?.at(-1)).toEqual([expect.objectContaining({ employee_no: 'E001', can_view_detail: true })])
      members.mockResolvedValueOnce({ items: [], total: 0 } as any)
      await refresh()
      expect(dialog.text()).toContain('暂无人员')
      members.mockRejectedValueOnce(new Error('network'))
      await refresh()
      expect(dialog.get('[role="alert"]').text()).toContain('人员列表加载失败，请稍后重试')
      members.mockResolvedValueOnce({ items: [member], total: 1 } as any)
      await dialog.get('[role="alert"] button').trigger('click')
      await flushPromises()
      expect(dialog.find('[role="alert"]').exists()).toBe(false)
      await dialog.get('.full-screen-modal-header-back').trigger('click')
      expect(dialog.emitted('update:modelValue')?.at(-1)).toEqual([false])
    } finally {
      wrapper.unmount()
      members.mockRestore()
    }
  })

  it('tiers count cells by percentage thresholds recovered from the Feishu capture', async () => {
    // 证据反推阈值：27.0% 是 level1、29.7% 是 level2（下限≈30%）、40.0% 是 level2、40.5%+ 是 level3
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf({
      total: 1,
      completed_count: 1,
      pending_count: 0,
      pending_rows: [],
      completed_rows: [
        { level: 'L29', total: 100, cells: { one: { count: 29, people: [{ employee_no: 'E1', display_name: '一', employment_status: '在职' }] } } }, // 29.0% 浅档
        { level: 'L40', total: 100, cells: { one: { count: 40, people: [{ employee_no: 'E2', display_name: '二', employment_status: '在职' }] } } }, // 40.0% 中档
        { level: 'L41', total: 100, cells: { one: { count: 41, people: [{ employee_no: 'E3', display_name: '三', employment_status: '在职' }] } } }, // 41.0% 深档
      ],
    }))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()
    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
    await wrapper.vm.$nextTick()

    const blocks = wrapper.findAll('.count-value')
    const elements = blocks.map(item => item.element as HTMLElement)
    expect(blocks[0].text()).toBe('29.0%29')
    expect(elements[0].style.getPropertyValue('--count-bg')).toBe('rgb(225, 234, 255)')
    expect(elements[0].style.getPropertyValue('--count-bg-hover')).toBe('rgb(186, 206, 253)')
    expect(blocks[1].text()).toBe('40.0%40')
    expect(elements[1].style.getPropertyValue('--count-bg')).toBe('rgb(186, 206, 253)')
    expect(blocks[2].text()).toBe('41.0%41')
    expect(elements[2].style.getPropertyValue('--count-bg')).toBe('rgb(130, 167, 252)')
    expect(elements[2].style.getPropertyValue('--count-fg')).toBe('rgb(255, 255, 255)')
    wrapper.unmount()
  })

  it('forwards a dialog row click as open-member when the row can view detail', async () => {
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    const DialogStub = { name: 'MatrixPeopleDialog', props: ['modelValue'], emits: ['select-member'], template: '<div v-if="modelValue" class="matrix-people-dialog-stub" />' }
    const wrapper = mount(ProjectPerformanceMatrix, {
      props: { projectId: 7 },
      global: { stubs: { MatrixPeopleDialog: DialogStub } },
    })
    await flushPromises()
    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 'count')
    await wrapper.vm.$nextTick()
    await wrapper.get('button[aria-label="查看J61星1人"]').trigger('click')
    const stub = wrapper.findComponent({ name: 'MatrixPeopleDialog' })
    expect(stub.exists()).toBe(true)
    const binding = { scope_key: 'rule', node_id: 'calibration', phase_id: 'phase-2', task_id: 41 }
    stub.vm.$emit('select-member', { employee_no: 'E001', project_id: 7, root_review_id: 1, can_view_detail: true, ...binding })
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('open-member')).toEqual([[{ project_id: 7, employee_no: 'E001', root_review_id: 1, can_view_detail: true, ...binding }]])
    wrapper.unmount()
  })

  it('emits open-member when a name-mode person with detail access is clicked', async () => {
    const data = matrixOf()
    data.completed_rows[0].cells.one.people = [{ employee_no: 'E001', display_name: '员工一', employment_status: '在职', can_view_detail: true, project_id: 7, root_review_id: 1 }]
    vi.mocked(mockedApi.matrix).mockResolvedValue(data)
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()
    await wrapper.get('.completed-table .person-name').trigger('click')
    expect(wrapper.emitted('open-member')).toEqual([[{ project_id: 7, employee_no: 'E001', root_review_id: 1, can_view_detail: true }]])
    wrapper.unmount()
  })

  it('shows retry state when the matrix request fails', async () => {
    vi.mocked(mockedApi.matrix).mockRejectedValueOnce(new Error('network'))
    const wrapper = mount(ProjectPerformanceMatrix, { props: { projectId: 7 } })
    await flushPromises()

    expect(wrapper.text()).toContain('矩阵分析加载失败')
    expect(wrapper.getComponent(PerformanceSurfaceCard).element).toBe(wrapper.element)
    expect(wrapper.get('.surface-card').element.contains(wrapper.get('.matrix-state-error').element)).toBe(true)
    vi.mocked(mockedApi.matrix).mockResolvedValue(matrixOf())
    await wrapper.get('.matrix-state-error button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('待完成评估')
  })
})
