import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { useUserStore } from '@/stores/user'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { ElTableColumn } from 'element-plus'
import CycleManagement from './CycleManagement.vue'
import PerformancePeopleListPanel from '@/components/performance/PerformancePeopleListPanel.vue'
import PerformanceSelectShell from '@/components/performance/PerformanceSelectShell.vue'
import PerformanceDateTimeField from '@/components/performance/PerformanceDateTimeField.vue'
import PerformanceDepartmentListPanel from '@/components/performance/PerformanceDepartmentListPanel.vue'
import PerformanceManagementTable from '@/components/performance/PerformanceManagementTable.vue'
import PerformanceSearchInput from '@/components/performance/PerformanceSearchInput.vue'
import PerformanceCycle360Settings from '@/components/performance/PerformanceCycle360Settings.vue'
import PerformanceComparisonRuleSettings from '@/components/performance/PerformanceComparisonRuleSettings.vue'
import PerformanceComparisonRuleDrawer from '@/components/performance/PerformanceComparisonRuleDrawer.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import type { PerformanceComparisonRule } from '@/api/performance'
import managementTableSource from '@/components/performance/PerformanceManagementTable.vue?raw'
import peopleDepartmentTabsSource from '@/components/performance/PerformancePeopleDepartmentTabs.vue?raw'

const mocks = vi.hoisted(() => ({
  getAccessContext: vi.fn(),
  list: vi.fn(),
  get: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  listPeople: vi.fn(),
  listPeoplePage: vi.fn(),
  listDepartmentsPage: vi.fn(),
  refreshPeople: vi.fn(),
  updatePerson: vi.fn(),
  remove: vi.fn(),
  projectRemove: vi.fn(),
  projectGet: vi.fn(),
  projectStart: vi.fn(),
  projectWorkflow: vi.fn(),
  projectCreate: vi.fn(),
  projectCopy: vi.fn(),
  listEvaluatorOptions: vi.fn(),
  templateList: vi.fn(),
  templateWorkflow: vi.fn(),
  otherSettingsGet: vi.fn(),
  comparisonOptions: vi.fn(),
  stageOptions: vi.fn(),
  aggregateDimensions: vi.fn(),
  saveAggregateDimension: vi.fn(),
}))

vi.mock('@/api/performance', () => ({
  performanceApi: { getAccessContext: mocks.getAccessContext },
  performanceOtherSettingsApi: { cycleOverdue: mocks.otherSettingsGet },
  performanceCycleApi: {
    templateOptions: mocks.templateList,
    templateWorkflow: mocks.templateWorkflow,
    list: mocks.list,
    get: mocks.get,
    create: mocks.create,
    update: mocks.update,
    comparisonOptions: mocks.comparisonOptions,
    stageOptions: mocks.stageOptions,
    aggregateDimensions: mocks.aggregateDimensions,
    saveAggregateDimension: mocks.saveAggregateDimension,
    listPeople: mocks.listPeople,
    listPeoplePage: mocks.listPeoplePage,
    listDepartmentsPage: mocks.listDepartmentsPage,
    refreshPeople: mocks.refreshPeople,
    updatePerson: mocks.updatePerson,
    remove: mocks.remove,
  },
  performanceProjectApi: {
    get: mocks.projectGet,
    start: mocks.projectStart,
    getTemplateWorkflow: mocks.projectWorkflow,
    create: mocks.projectCreate,
    copy: mocks.projectCopy,
    remove: mocks.projectRemove,
    listEvaluatorOptions: mocks.listEvaluatorOptions,
  },
}))

const cycle = {
  id: 1,
  semester_diff_rules: [],
  comparison_rules_revision: 0,
  comparison_rules_editable: true,
  cycle_ref: 'cycle:1',
  name: '2026 年度考核',
  language: 'zh-CN',
  period_year: 2026,
  period_type: 'YEAR',
  start_at: '2026-01-01T01:00:00.000Z',
  end_at: '2026-12-31T15:59:00.000Z',
  lock_rule: 'IMMEDIATE',
  lock_at: null,
  pre_lock_sync_mode: 'MANUAL',
  leaver_enabled: false,
  leaver_start_date: null,
  leaver_end_date: null,
  leaver_participation_mode: 'CREATE_TASK',
  overdue_submission_enabled: true,
  overdue_submission_scope: 'EVALUATION',
  status: 'LOCKED',
  people_count: 2,
  department_count: 1,
  project_count: 0,
  projects: [],
}

const project = {
  id: 11,
  project_ref: 'project:11',
  name: 'dee',
  description: '111',
  administrators: [] as string[],
  status: 'DRAFT',
  evaluated_count: 3,
}

async function mountView(path = '/performance/settings/cycles', attachTo?: HTMLElement) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/performance/settings/cycles', name: 'PerformanceCycles', component: CycleManagement },
      { path: '/performance/settings/cycles/new', name: 'PerformanceCycleCreate', component: CycleManagement },
      { path: '/performance/settings/cycles/:id/edit', name: 'PerformanceCycleEdit', component: CycleManagement },
      { path: '/performance/settings/cycles/:cycleId/projects/:id/edit', name: 'PerformanceProjectEdit', component: { template: '<div>项目配置</div>' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const pinia = createPinia()
  setActivePinia(pinia)
  const wrapper = mount({ template: '<router-view />' }, {
    attachTo,
    global: {
      plugins: [router, pinia],
      stubs: {
        PermissionButton: { template: '<button><slot /></button>' },
      },
    },
  })
  await flushPromises()
  const view = wrapper.getComponent(CycleManagement)
  view.unmount = () => wrapper.unmount()
  return view
}

async function selectEnabledTemplate(wrapper: ReturnType<typeof mountView> extends Promise<infer T> ? T : never) {
  await wrapper.get('.evaluation-template-field .performance-select-shell__selector').trigger('click')
  await flushPromises()
  ;(Array.from(document.body.querySelectorAll<HTMLButtonElement>('[aria-label="绩效模板选项"] [role="option"]')).at(-1)!).click()
  await flushPromises()
  expect(wrapper.getComponent(PerformanceSelectShell).props('modelValue')).toEqual(['101'])
}

describe('周期人员和部门快照表格', () => {
  it('将浏览器求解列宽传给EP，包含操作列，缩放和空态不重启EP的fit分配', async () => {
    const callbacks = new Map<Element, ResizeObserverCallback>()
    const Observer = globalThis.ResizeObserver
    vi.stubGlobal('ResizeObserver', class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(element: Element) { callbacks.set(element, this.callback) }
      unobserve() {}
      disconnect() {}
    })
    const wrapper = mount(PerformanceManagementTable, {
      props: { rows: [], loading: true, loadingText: '加载中', emptyText: '暂无', tableAriaLabel: '表格', paginationAriaLabel: '分页', browserColumnMinWidths: [280, 280, 160, 280] },
      slots: { default: '<template #default="{ columnWidths }"><el-table-column v-for="(width, index) in columnWidths" :key="index" :width="width" :fixed="index === 3 ? \'right\' : false" /></template>' },
      global: { components: { ElTableColumn } },
    })
    try {
      await flushPromises()
      const table = wrapper.getComponent({ name: 'ElTable' })
      expect(table.props('fit')).toBe(false)
      expect(wrapper.findAllComponents({ name: 'ElTableColumn' }).map(column => column.props('width'))).toEqual([280, 280, 160, 280])
      let measured = [504, 504, 288, 504]
      wrapper.findAll('.column-width-probe td').forEach((cell, index) => {
        vi.spyOn(cell.element, 'getBoundingClientRect').mockImplementation(() => ({ width: measured[index] } as DOMRect))
      })
      const resize = async () => {
        callbacks.get(wrapper.element)!([], {} as ResizeObserver)
        await flushPromises()
      }
      await resize()
      expect(wrapper.findAllComponents({ name: 'ElTableColumn' }).map(column => column.props('width'))).toEqual(measured)
      await wrapper.setProps({ loading: false, rows: [{ name: '部门' }] })
      expect(wrapper.findAllComponents({ name: 'ElTableColumn' }).map(column => column.props('width'))).toEqual(measured)
      measured = [280, 280, 160, 280]
      await resize()
      expect(wrapper.findAllComponents({ name: 'ElTableColumn' }).map(column => column.props('width'))).toEqual(measured)
      measured = [504.4, 504.4, 287.8, 503.4]
      await resize()
      expect(wrapper.findAllComponents({ name: 'ElTableColumn' }).map(column => column.props('width'))).toEqual([504, 505, 288, 503])
      await wrapper.setProps({ browserColumnMinWidths: undefined })
      expect(table.props('fit')).toBe(true)
      expect(wrapper.find('.column-width-probe').exists()).toBe(false)
    } finally {
      wrapper.unmount()
      vi.stubGlobal('ResizeObserver', Observer)
    }
  })

  it('仅溢出文本悬停300ms后展示共享提示，允许移入浮层并在滚动、换数据及卸载时清理', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceManagementTable, {
      attachTo: document.body,
      props: { rows: [{ name: '完整的长部门名称' }], loading: false, loadingText: '加载中', emptyText: '暂无', tableAriaLabel: '表格', paginationAriaLabel: '分页', viewportSurface: true },
      slots: { default: '<el-table-column prop="name" label="名称" /><el-table-column label="操作" width="280" fixed="right">操作</el-table-column>' },
      global: { components: { ElTableColumn } },
    })
    try {
      await flushPromises()
      const cell = wrapper.get('tbody td:not(.el-table-fixed-column--right)')
      const content = cell.get('.cell').element
      let width = 100
      Object.defineProperties(content, {
        clientWidth: { get: () => 100 }, scrollWidth: { get: () => width },
        clientHeight: { get: () => 22 }, scrollHeight: { get: () => 22 },
      })
      await cell.trigger('mouseover')
      await vi.advanceTimersByTimeAsync(300)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      width = 200
      await cell.trigger('mouseover')
      await vi.advanceTimersByTimeAsync(299)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      await vi.advanceTimersByTimeAsync(1)
      expect(document.querySelector('.performance-cell-tooltip')?.textContent).toContain('完整的长部门名称')
      await cell.trigger('mouseout')
      document.querySelector('.performance-cell-tooltip')!.dispatchEvent(new MouseEvent('mouseenter'))
      await vi.advanceTimersByTimeAsync(100)
      expect(document.querySelector('.performance-cell-tooltip')).not.toBeNull()
      document.querySelector('.performance-cell-tooltip')!.dispatchEvent(new MouseEvent('mouseleave'))
      await vi.advanceTimersByTimeAsync(100)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      await cell.trigger('mouseover')
      await cell.trigger('mouseout')
      await vi.advanceTimersByTimeAsync(300)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      await cell.trigger('mouseover')
      window.dispatchEvent(new Event('scroll'))
      await vi.advanceTimersByTimeAsync(300)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      await cell.trigger('mouseover')
      await vi.advanceTimersByTimeAsync(300)
      await wrapper.setProps({ rows: [{ name: '替换数据' }] })
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      await wrapper.get('tbody td').trigger('mouseover')
    } finally {
      wrapper.unmount()
      await vi.advanceTimersByTimeAsync(500)
      expect(document.querySelector('.performance-cell-tooltip')).toBeNull()
      vi.useRealTimers()
    }
  })

  it('按父容器剩余空间调整表格上限，窗口变化后重新计算且不影响默认分支', async () => {
    const callbacks = new Map<Element, ResizeObserverCallback>()
    const Observer = globalThis.ResizeObserver
    vi.stubGlobal('ResizeObserver', class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(element: Element) { callbacks.set(element, this.callback) }
      unobserve() {}
      disconnect() {}
    })
    const wrapper = mount(PerformanceManagementTable, {
      props: { rows: [], loading: false, loadingText: '加载中', emptyText: '暂无人员', tableAriaLabel: '表格', paginationAriaLabel: '分页', viewportSurface: true },
      slots: { toolbar: '<div>搜索</div>', default: '<el-table-column label="姓名" />' },
      global: { components: { ElTableColumn } },
    })
    try {
      const root = wrapper.element as HTMLElement
      const parent = document.createElement('div')
      parent.append(root)
      let height = 400
      Object.defineProperty(parent, 'clientHeight', { get: () => height })
      Object.defineProperty(wrapper.get('.table-toolbar').element, 'offsetHeight', { value: 32 })
      Object.defineProperty(wrapper.get('.table-pagination').element, 'offsetHeight', { value: 28 })
      await flushPromises()
      const resize = async () => {
        callbacks.get(root)!([], {} as ResizeObserver)
        await flushPromises()
      }
      await resize()
      const table = wrapper.getComponent({ name: 'ElTable' })
      expect(table.props('maxHeight')).toBe(340)
      height = 240
      await resize()
      expect(table.props('maxHeight')).toBe(180)
      height = 1000
      await resize()
      expect(table.props('maxHeight')).toBe(600)
      await wrapper.setProps({ viewportFill: true })
      expect(wrapper.classes()).toContain('table-surface-fill')
      height = 240
      await resize()
      expect(table.props('maxHeight')).toBe(600)
      await wrapper.setProps({ viewportFill: false })
      expect(wrapper.classes()).not.toContain('table-surface-fill')
      expect(table.props('maxHeight')).toBe(180)
      await wrapper.setProps({ viewportSurface: false })
      expect(wrapper.classes()).not.toContain('table-surface')
      expect(table.props('maxHeight')).toBe(600)
    } finally {
      wrapper.unmount()
      vi.stubGlobal('ResizeObserver', Observer)
    }
  })

  it('统一白卡留白、分页固定底距并仅开放内部横向滚动条', () => {
    expect(managementTableSource).toMatch(/\.table-surface\s*\{[^}]*padding: var\(--performance-table-viewport-padding\)[^}]*overflow: hidden/s)
    expect(managementTableSource).toMatch(/\.table-surface \.table-pagination\s*\{[^}]*flex-shrink: 0[^}]*margin: var\(--performance-table-pagination-gap\) 0 0/s)
    expect(managementTableSource).toContain('.table-surface :deep(.el-scrollbar__bar.is-vertical) { display: none; }')
    expect(managementTableSource).toContain('.table-surface :deep(.el-scrollbar__bar.is-horizontal) { height: var(--performance-table-scrollbar-size); }')
    expect(managementTableSource).toContain('.table-surface .table-scroll { min-width: 0; min-height: 0; overflow: hidden; }')
    expect(managementTableSource).toContain('overflow: hidden !important;')
    expect(managementTableSource).toContain('text-overflow: ellipsis !important;')
    expect(managementTableSource).toContain('scrollbar-width: none; overscroll-behavior: contain;')
    expect(peopleDepartmentTabsSource).toContain('sticky flush fill')
    expect(peopleDepartmentTabsSource).toContain('padding: var(--performance-table-page-top-gap) var(--performance-table-page-inset) var(--performance-table-page-bottom-gap)')
  })

  it('白卡填满剩余高度，分页保留自然位置且小屏仅纵向滚动白卡', () => {
    expect(managementTableSource).toMatch(/\.table-surface-fill\s*\{[^}]*flex: 1 1 0[^}]*overflow-x: hidden[^}]*overflow-y: auto/s)
    expect(managementTableSource).toContain('.table-surface-fill .table-scroll { flex: 0 0 auto; }')
    expect(managementTableSource).toContain('.table-surface-fill .table-pagination {')
    expect(managementTableSource).toContain('margin: var(--performance-table-fill-pagination-gap) 0;')
    expect(peopleDepartmentTabsSource).toContain('--performance-table-tabs-gap: 0px;')
  })

  it.each([
    { component: PerformancePeopleListPanel, api: mocks.listPeoplePage, row: { employee_no: 'E001', display_name: '快照人员', organization_ref: '集团/研发/平台组' }, text: '快照人员', columns: 12 },
    { component: PerformanceDepartmentListPanel, api: mocks.listDepartmentsPage, row: { department_name: '平台组', parent_department: '研发', people_count: 1 }, text: '平台组', columns: 4 },
  ])('使用真实表格展示 $text，并固定右侧操作列', async ({ component, api, row, text, columns }) => {
    api.mockReset().mockResolvedValue({ items: [row], total: 21 })
    const wrapper = mount(component as typeof PerformancePeopleListPanel, {
      props: { cycleId: 1 },
      attachTo: 'employee_no' in row ? document.body : undefined,
    })
    onTestFinished(() => wrapper.unmount())
    await flushPromises()

    const table = wrapper.findComponent({ name: 'ElTable' })
    const uiTable = wrapper.findComponent({ name: 'UiTable' })
    const renderedTable = table.exists() ? table : uiTable
    expect(renderedTable.exists()).toBe(true)
    if (table.exists()) {
      expect(table.props('maxHeight')).toBe(600)
      expect(table.props('data')).toEqual([row])
      expect(table.attributes('style')).toContain('width: 100%')
      expect(table.props('scrollbarTabindex')).toBe(0)
      expect(table.props('fit')).toBe(false)
    } else {
      expect(uiTable.props('rows')).toEqual([row])
      expect(uiTable.props('columns')).toEqual(expect.arrayContaining([expect.objectContaining({ label: '操作', fixed: 'right', width: 280 })]))
    }
    expect(wrapper.find('.feishu-table').exists()).toBe(false)
    expect(wrapper.find('.table-surface, .department-surface').exists()).toBe(true)
    expect(wrapper.text()).toContain(text)
    if ('employee_no' in row) expect(wrapper.text()).toContain('平台组')
    const tableColumns = wrapper.findAllComponents({ name: 'ElTableColumn' })
    if (table.exists()) {
      expect(tableColumns).toHaveLength(columns)
      expect(tableColumns.at(-1)?.props()).toMatchObject({ label: '操作', fixed: 'right', width: 280, minWidth: '280' })
    } else {
      expect(wrapper.text()).toContain('操作')
    }

    if (table.exists()) wrapper.getComponent(PerformanceManagementTable).vm.$emit('page-change', 2)
    else await wrapper.get('[aria-label="周期部门分页"] [aria-label="下一页"]').trigger('click')
    await flushPromises()
    if ('employee_no' in row) {
      expect(api).toHaveBeenLastCalledWith(1, { offset: 10, limit: 10 })
      const search = wrapper.get('input[aria-label="搜索姓名或工号"]')
      const body = new DOMWrapper(document.body)
      const listbox = '[role="listbox"][aria-label="搜索姓名或工号选项"]'
      const callsBeforeFocus = api.mock.calls.length
      await search.trigger('focus')
      expect(body.find(listbox).exists()).toBe(false)
      expect(api).toHaveBeenCalledTimes(callsBeforeFocus)
      await search.setValue('E001')
      const option = await vi.waitFor(() => body.get(`${listbox} [role="option"]`))
      expect(option.text()).toContain('快照人员')
      expect(api).toHaveBeenLastCalledWith(1, { keyword: 'E001', offset: 0, limit: 50 })
      await option.trigger('click')
      expect(api).toHaveBeenLastCalledWith(1, { employee_no: 'E001', offset: 0, limit: 10 })
      await wrapper.get('[aria-label="搜索姓名或工号清空已选"]').trigger('click')
      expect(api).toHaveBeenLastCalledWith(1, { offset: 0, limit: 10 })
    } else {
      expect(api).toHaveBeenLastCalledWith(1, { keyword: undefined, offset: 10, limit: 10 })
      wrapper.getComponent(PerformanceSearchInput).vm.$emit('update:modelValue', text)
      wrapper.getComponent(PerformanceSearchInput).vm.$emit('search')
      await flushPromises()
      expect(api).toHaveBeenLastCalledWith(1, { keyword: text, offset: 0, limit: 10 })
    }
  })
})

describe('CycleManagement', () => {
  beforeEach(() => {
    Object.values(mocks).forEach(mock => mock.mockReset())
    mocks.getAccessContext.mockResolvedValue({ permission_codes: ['performance.cycles.manage'] })
    mocks.list.mockResolvedValue({ items: [cycle], total: 1, page: 1, page_size: 20 })
    mocks.get.mockResolvedValue(cycle)
    mocks.listPeople.mockResolvedValue([])
    mocks.templateWorkflow.mockResolvedValue({ nodes: [{ node_type: 'evaluation', executor_role_code: 'assessment.reviewer_360', executor_types: ['REVIEWER_360'] }] })
    mocks.templateList.mockResolvedValue([{ template_id: 101, name: '已启用模板', description: '模板说明', status: 'active' }])
    mocks.otherSettingsGet.mockResolvedValue(true)
    mocks.comparisonOptions.mockResolvedValue({ templates: [{ template_id: 101, name: '年度模板', stages: [{ node_id: 'self', name: '员工自评' }, { node_id: 'manager', name: '上级评价' }] }], items: [{ content_id: 'content', item_id: 'rating', label: '绩效等级', option_ids: ['a', 'b'] }], warnings: [] })
    mocks.stageOptions.mockResolvedValue({ stages: [], nodes: [] })
    mocks.listEvaluatorOptions.mockResolvedValue({ organization_tree: [{ value: '集团/研发', label: '研发', level: 2, children: [] }], people: [{ value: 'E001', label: '员工（E001）' }], employee_types: [] })
  })

  const stageNodes = [101, 102].map(template_id => ({ template_id, node_id: `manager-${template_id}`, node_type: 'evaluation', name: '原上级评估', template_name: `模板${template_id}`, executor_label: '实线上级', compatibility_key: 'line-manager' }))
  const stageGroups = [{ id: 'manager-stage', name: '自动上级评估', members: stageNodes.map(({ template_id, node_id }) => ({ template_id, node_id })) }]

  it('shows the stage help only after multiple templates are selected in the create form', async () => {
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockResolvedValue({ stages: stageGroups, nodes: stageNodes })
    const wrapper = await mountView('/performance/settings/cycles/new', document.body)
    const select = wrapper.getComponent(PerformanceSelectShell)
    expect(wrapper.find('.stage-editor__help-link').exists()).toBe(false)
    select.vm.$emit('update:modelValue', ['101'])
    await flushPromises()
    expect(wrapper.find('.stage-editor__help-link').exists()).toBe(false)
    select.vm.$emit('update:modelValue', ['101', '102'])
    await flushPromises()
    expect(wrapper.get('.stage-editor__help-link').text()).toBe('查看周期环节在绩效评估的使用场景')
    wrapper.unmount()
  })

  it('loads stage options with retry and keeps the saved name and draft through a failed save', async () => {
    const saved = [{ ...stageGroups[0], name: '已保存的环节名' }]
    const source = { ...cycle, template_ids: [101, 102], semester_stages: saved, semester_stages_revision: 3, semester_stages_editable: true }
    mocks.get.mockResolvedValue(source)
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ stages: stageGroups, nodes: stageNodes })
    mocks.update.mockRejectedValueOnce({ response: { data: { detail: { message: '周期环节版本已变更' } } } }).mockResolvedValue(source)
    const wrapper = await mountView('/performance/settings/cycles/1/edit', document.body)
    const editor = wrapper.get('[aria-label="周期环节配置"]')
    expect(editor.text()).toContain('周期环节加载失败')
    expect(wrapper.get('.cycle-save-button').attributes('disabled')).toBeDefined()
    await editor.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(mocks.stageOptions).toHaveBeenLastCalledWith({ template_ids: [101, 102], cycle_id: 1 })
    const name = editor.get<HTMLInputElement>('.stage-card__name')
    expect(name.element.value).toBe('已保存的环节名')
    await name.setValue('新环节名称')
    const trigger = editor.get('.stage-editor__help-link')
    await trigger.trigger('click')
    await flushPromises()
    const help = document.body.querySelector<HTMLElement>('.cycle-stage-help-dialog')!
    expect(help.querySelector('h2')?.textContent).toBe(trigger.text())
    expect([...help.querySelectorAll('h3')].map(heading => heading.textContent)).toEqual(['周期环节配置前后对比', '其他受影响页面'])
    const figures = [...help.querySelectorAll('svg[role="img"]')]
    expect(figures.map(figure => figure.getAttribute('viewBox'))).toEqual([
      '0 0 460 308', '0 0 460 308', '0 0 460 309', '0 0 460 309', '0 0 460 309', '0 0 460 309',
    ])
    const [workbenchBefore, workbenchAfter, reviewBefore, reviewAfter, overviewBefore, overviewAfter] = figures
    expect([workbenchBefore, workbenchAfter].map(figure => figure.querySelectorAll('.stage-figure__task').length)).toEqual([2, 1])
    for (const figure of [workbenchBefore, workbenchAfter]) {
      expect(figure.textContent).toContain('待完成 1')
      expect(figure.textContent).toContain('已完成 3')
    }
    expect([reviewBefore, reviewAfter].map(figure => figure.querySelectorAll('.stage-figure__review-stage').length)).toEqual([2, 1])
    const reviewContent = (figure: Element) => figure.querySelector('.stage-figure__review-content')?.innerHTML.replace(/url\(#[^)]+\)/g, 'skeleton')
    expect(reviewContent(reviewBefore)).toBe(reviewContent(reviewAfter))
    const overviewRates = (figure: Element) => [...figure.querySelectorAll('.stage-figure__overview-cell')].map(cell => cell.querySelector('.stage-figure__rate')?.textContent ?? null)
    expect(overviewRates(overviewBefore)).toEqual([null, null, null, '23.2%', '32.2%', null, null, null, null])
    expect(overviewRates(overviewAfter)).toEqual([null, null, null, null, '23.2%', null, null, null, null])
    expect(help.textContent).toContain('有权处理的项目')
    expect(help.textContent).toContain('周期概览仅作示意，本期未接入')
    const close = help.querySelector<HTMLButtonElement>('.stage-help__close')!
    expect(close.textContent?.trim()).toBe('关闭')
    close.click()
    await flushPromises()
    expect(document.body.querySelector('.cycle-stage-help-dialog')).toBeNull()
    expect(document.activeElement).toBe(trigger.element)
    expect(name.element.value).toBe('新环节名称')
    await trigger.trigger('click')
    await flushPromises()
    document.body.querySelector('.cycle-stage-help-dialog')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.body.querySelector('.cycle-stage-help-dialog')).toBeNull()
    expect(document.activeElement).toBe(trigger.element)
    expect(mocks.update).not.toHaveBeenCalled()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenLastCalledWith(1, expect.objectContaining({ semester_stages_revision: 3, semester_stages: [{ ...saved[0], name: '新环节名称' }] }))
    expect(wrapper.get('.form-footer').text()).toContain('周期环节版本已变更')
    expect(name.element.value).toBe('新环节名称')
    wrapper.unmount()
  })

  it('uses the shared stage icon, toggle and keyboard sortable handle on multi-template cards', async () => {
    const summary = { ...stageNodes[0]!, node_id: 'summary', node_type: 'work_summary', name: '填写总结', executor_label: '被评估人', compatibility_key: 'summary' }
    const groups = [...stageGroups, { id: 'summary-stage', name: summary.name, members: [{ template_id: summary.template_id, node_id: summary.node_id }] }]
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], semester_stages: groups, semester_stages_revision: 1, semester_stages_editable: true })
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockResolvedValue({ stages: groups, nodes: [...stageNodes, summary] })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit', document.body)
    const card = wrapper.get('[data-stage-id="summary-stage"]')
    expect(card.getComponent({ name: 'PerformanceWorkflowStageIcon' }).props('type')).toBe('work_summary')
    expect(card.get('.stage-card__meta').text()).toBe('工作总结环节执行人：被评估人')
    expect(card.get('.stage-card__divider').attributes('aria-hidden')).toBe('true')
    expect(card.get('.stage-card__sources tbody').text()).toContain('填写总结')
    const toggle = card.get('[data-stage-toggle]')
    expect(card.getComponent({ name: 'PerformanceExpandButton' }).props('variant')).toBe('neutral')
    await card.get('.stage-card__heading strong').trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    await toggle.trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(card.get('.stage-card__details').isVisible()).toBe(false)
    const handle = () => wrapper.get('[data-stage-id="summary-stage"] [data-drag-handle]')
    expect(card.findComponent({ name: 'PerformanceHorizontalDragHandle' }).exists()).toBe(true)
    await handle().trigger('keydown', { key: ' ' })
    await handle().trigger('keydown', { key: 'ArrowUp' })
    await handle().trigger('keydown', { key: 'Enter' })
    expect(wrapper.findAll('[data-stage-id]').map(item => item.attributes('data-stage-id'))).toEqual(['summary-stage', 'manager-stage'])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ semester_stages: [groups[1], groups[0]], semester_stages_revision: 1 }))
    wrapper.unmount()
  })

  it('opens the stage adjustment menu on hover and keeps the unavailable transfer with an explanation', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], semester_stages: stageGroups, semester_stages_revision: 1, semester_stages_editable: true })
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockResolvedValue({ stages: stageGroups, nodes: stageNodes })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit', document.body)
    try {
      const card = wrapper.get('[data-stage-id="manager-stage"]')
      const buttons = card.findAll<HTMLButtonElement>('.stage-adjust-trigger')
      expect(card.findAll('thead th').map(header => header.text())).toEqual(['环节名称', '所属模板', '操作'])
      expect((card.findAll('col')[2]!.element as HTMLElement).style.width).toBe('80px')
      await buttons[0]!.trigger('mouseenter')
      const menu = () => document.body.querySelector('[role="group"][aria-label="调整环节"]')
      await vi.waitFor(() => expect(menu()).not.toBeNull())
      const options = [...menu()!.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')]
      expect(options.map(item => item.textContent?.trim())).toEqual(['转移至', '设为新环节'])
      expect(options[0]!.getAttribute('aria-disabled')).toBe('true')
      options[0]!.dispatchEvent(new MouseEvent('mouseenter'))
      await vi.waitFor(() => expect(document.body.textContent).toContain('暂无同类型的环节'))
      expect(document.body.querySelector('[aria-label="转移至"][role="menu"]')).toBeNull()
      options[1]!.click()
      await flushPromises()
      expect(wrapper.findAll('[data-stage-id]').length).toBe(2)
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({
        semester_stages: [expect.objectContaining({ members: [stageGroups[0]!.members[1]] }), expect.objectContaining({ members: [stageGroups[0]!.members[0]] })],
        semester_stages_revision: 1,
      }))
    } finally { wrapper.unmount() }
  })

  it('uses a separate keyboard-accessible submenu and keeps the existing compatibility rules', async () => {
    const other = { ...stageNodes[1]!, node_id: 'manager-102-next' }
    const destination = { id: 'target-stage', name: '兼容环节', members: [{ template_id: other.template_id, node_id: other.node_id }] }
    const groups = [...stageGroups, destination]
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], semester_stages: groups, semester_stages_revision: 1, semester_stages_editable: true })
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockResolvedValue({ stages: groups, nodes: [...stageNodes, other] })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit', document.body)
    try {
      const action = wrapper.get('[data-stage-id="manager-stage"] .stage-adjust-trigger')
      await action.trigger('keydown', { key: 'ArrowDown' })
      const main = () => document.body.querySelector('[role="group"][aria-label="调整环节"]')
      const transfer = () => main()?.querySelector<HTMLButtonElement>('[role="menuitem"][aria-haspopup="menu"]')
      await vi.waitFor(() => expect(transfer()).toBeDefined())
      expect(main()!.textContent).not.toContain('兼容环节')
      await vi.waitFor(() => expect(document.activeElement).toBe(transfer()))
      transfer()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
      const item = () => document.body.querySelector<HTMLButtonElement>('[role="group"][aria-label="转移至"] [role="menuitem"]')
      await vi.waitFor(() => expect(item()?.textContent).toBe('兼容环节'))
      await vi.waitFor(() => expect(document.activeElement).toBe(item()))
      item()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await vi.waitFor(() => expect(transfer()?.getAttribute('aria-expanded')).toBe('false'))
      expect(document.activeElement).toBe(transfer())
      transfer()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
      await vi.waitFor(() => expect(item()?.textContent).toBe('兼容环节'))
      item()!.click()
      await flushPromises()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({
        semester_stages: [expect.objectContaining({ members: [stageGroups[0]!.members[1]] }), expect.objectContaining({ members: [...destination.members, stageGroups[0]!.members[0]] })],
      }))
    } finally { wrapper.unmount() }
  })

  it.each([true, false])('protects existing stage mappings during template edits (editable %s)', async editable => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], semester_stages: stageGroups, semester_stages_revision: 1, semester_stages_editable: editable })
    mocks.templateList.mockResolvedValue(stageNodes.map(node => ({ template_id: node.template_id, name: node.template_name, status: 'active' })))
    mocks.stageOptions.mockResolvedValue({ stages: stageGroups, nodes: stageNodes })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const editor = wrapper.get('[aria-label="周期环节配置"]')
    const shell = wrapper.getComponent(PerformanceSelectShell)
    expect(editor.find('.stage-card__name').exists()).toBe(editable)
    if (!editable) {
      expect(editor.find('[data-drag-handle]').exists()).toBe(false)
      expect(editor.text()).toContain('评估型环节')
      await editor.get('[data-stage-toggle]').trigger('click')
      expect(editor.get('[data-stage-toggle]').attributes('aria-expanded')).toBe('false')
    }
    shell.vm.$emit('update:modelValue', ['101'])
    await flushPromises()
    expect(shell.props('modelValue')).toEqual(['101', '102'])
    if (editable) {
      const dialog = [...document.querySelectorAll<HTMLElement>('[role="alertdialog"]')].find(element => element.textContent?.includes('周期环节'))!
      dialog.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--cancel')!.click()
      await flushPromises()
      expect(shell.props('modelValue')).toEqual(['101', '102'])
    }
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledOnce()
    expect(mocks.update.mock.calls[0]![1]).not.toHaveProperty('semester_stages')
    wrapper.unmount()
  })

  it('按实际项目和模板节点显示启动说明，取消零命令，受理后只显示启动中并禁用编辑', async () => {
    const ready = { ...project, configuration_completed: true, template_id: 101, flow_settings: { node_settings: {}, node_times: { custom: { start_at: '2020-01-01T00:00:00Z', end_at: '2099-01-01T00:00:00Z' } } } }
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [ready] }], total: 1, page: 1, page_size: 20 })
    mocks.projectGet.mockResolvedValue(ready)
    mocks.projectWorkflow.mockResolvedValue({ nodes: [{ node_id: 'custom', node_type: 'evaluation', name: '项目真实环节', order: 1 }] })
    mocks.projectStart.mockResolvedValue({ ...ready, status: 'STARTING' })
    const wrapper = await mountView()
    await wrapper.get('[aria-label="启动dee"]').trigger('click')
    await flushPromises()
    const dialog = () => document.querySelector('.performance-confirm-dialog--project-start')!
    expect(dialog().textContent).toContain('「项目真实环节」的启动时间早于当前时间')
    ;(dialog().querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click()
    await flushPromises()
    expect(mocks.projectStart).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="启动dee"]').trigger('click')
    await flushPromises()
    ;(dialog().querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(mocks.projectStart).toHaveBeenCalledTimes(1)
    expect(mocks.projectStart).toHaveBeenCalledWith(11)
    expect(wrapper.get('.project-status').text()).toBe('启动中')
    expect(wrapper.find('[aria-label="启动dee"]').exists()).toBe(false)
    expect((wrapper.get('[aria-label="编辑dee"]').element as HTMLButtonElement).disabled).toBe(true)
    const actions = wrapper.getComponent({ name: 'PerformanceProjectActions' })
    expect(actions.findAllComponents({ name: 'ElDropdownItem' }).filter(item => ['copy', 'remove'].includes(item.props('command'))).every(item => item.props('disabled'))).toBe(true)
    actions.getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'remove')
    actions.getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'copy')
    await flushPromises()
    expect(mocks.projectRemove).not.toHaveBeenCalled()
    expect(wrapper.getComponent({ name: 'PerformanceProjectCopyDialog' }).props('modelValue')).toBe(false)
    expect(wrapper.text()).not.toContain('项目已启动')
    expect(wrapper.text()).not.toContain('项目启动失败')
    wrapper.unmount()
  })

  it('按北京时间显示起止日期和真实创建时间，缺失创建时间不伪造', async () => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, start_at: '2025-12-31T16:00:00Z', created_at: '2026-11-18T09:56:09Z' }], total: 1, page: 1, page_size: 20 })
    const wrapper = await mountView()
    expect(wrapper.getComponent({ name: 'PerformanceInfoPopover' }).props('content')).toBe('如所在项目已启动，周期将按截止时间降序展示在绩效评估页面')
    expect(wrapper.get('.metrics').text()).toContain('2026-01-01 - 2026-12-31')
    expect(wrapper.get('.metrics').text()).toContain('周期创建时间2026-11-18 17:56')
    expect(wrapper.get('.metrics').text()).not.toContain('09:00')
    wrapper.unmount()
    mocks.list.mockResolvedValue({ items: [cycle], total: 1, page: 1, page_size: 20 })
    const empty = await mountView()
    expect(empty.get('.metrics').text()).toContain('周期创建时间--')
    empty.unmount()
  })

  it('项目管理员逐人渲染共享身份组件并保留搜索过滤', async () => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [{ ...project, administrators: ['管理员甲', '管理员乙'], administrator_employee_nos: ['E1', 'E2'], unresolved_administrators: ['旧姓名'] }] }], total: 1, page: 1, page_size: 20 })
    const wrapper = await mountView()
    expect(wrapper.findAll('.project-administrators .member-name').map(item => item.text())).toEqual(['管理员甲', '管理员乙'])
    expect(wrapper.get('.project-administrators').text()).toContain('旧姓名（待确认，未授权）')
    const search = wrapper.get('.project-tools input')
    await search.setValue('不存在的项目')
    await flushPromises()
    expect(wrapper.find('.project-administrators').exists()).toBe(false)
    wrapper.unmount()
  })

  it('周期更多菜单保留删除禁用和键盘关闭行为', async () => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [{ ...project, status: 'STARTED' }] }], total: 1, page: 1, page_size: 20 })
    const wrapper = await mountView()
    await wrapper.get('.cycle-more').trigger('click')
    await flushPromises()
    const menu = document.body.querySelector<HTMLElement>('[aria-label="周期操作"]')!
    const remove = menu.querySelector<HTMLElement>('[aria-disabled="true"]')!
    expect(remove.textContent).toContain('删除')
    const reasonAnchor = menu.querySelector<HTMLElement>('[data-disabled-reason] .performance-info-popover__anchor')!
    reasonAnchor.dispatchEvent(new MouseEvent('mouseenter'))
    await new Promise(resolve => setTimeout(resolve, 150))
    await flushPromises()
    const tooltip = document.getElementById(reasonAnchor.getAttribute('aria-describedby')!)!
    expect(tooltip.textContent).toContain('周期中已有启动的项目，不支持删除')
    expect(tooltip.dataset.placement).toBe('right')
    remove.click()
    await flushPromises()
    expect(wrapper.findComponent(PerformanceConfirmDialog).props('modelValue')).toBe(false)
    expect(mocks.remove).not.toHaveBeenCalled()
    menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.body.querySelector('[aria-label="周期操作"]')).toBeNull()
    wrapper.unmount()
  })

  it.each([
    { completed: true, blocked: '', label: '待启动', disabled: false },
    { completed: false, blocked: '', label: '待完成配置', disabled: true },
    { completed: undefined, blocked: '', label: '待完成配置', disabled: true },
    { completed: true, blocked: '自评环节截止时间早于当前时间，无法启动', label: '待启动', disabled: true },
  ])('renders list project configuration $completed and blocking "$blocked"', async ({ completed, blocked, label, disabled }) => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [{ ...project, configuration_completed: completed, start_blocked_reason: blocked }] }], total: 1, page: 1, page_size: 20 })
    const wrapper = await mountView()
    expect(wrapper.get('.project-status').text()).toBe(label)
    expect((wrapper.get('[aria-label="启动dee"]').element as HTMLButtonElement).disabled).toBe(disabled)
    expect(mocks.get).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('reopens multiple cycle templates and saves the complete selection', async () => {
    const second = { template_id: 102, name: '第二模板', description: '第二描述', status: 'active' }
    mocks.templateList.mockResolvedValue([{ template_id: 101, name: '已启用模板', description: '模板说明', status: 'active' }, second])
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102] })
    mocks.update.mockResolvedValue({ ...cycle, template_ids: [101, 102] })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    expect(wrapper.findAll('.evaluation-template-field .performance-select-shell__tag-content').map(item => item.text())).toEqual(['已启用模板', '第二模板'])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ template_ids: [101, 102] }))
  })

  it('keeps used templates disabled through deselect, tags, clear and setter while permitting additions', async () => {
    mocks.templateList.mockResolvedValue([101, 102, 103].map(template_id => ({ template_id, name: `模板${template_id}`, description: `说明${template_id}`, status: 'active' })))
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], used_template_ids: [101] })
    mocks.update.mockResolvedValue({ ...cycle, template_ids: [101, 103] })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    expect(mocks.templateList).toHaveBeenCalledWith(1)
    const shell = wrapper.getComponent(PerformanceSelectShell)
    expect(shell.props('lockedValues')).toEqual(['101'])
    expect(wrapper.get('[aria-label="移除模板101"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="清空绩效模板"]').attributes('disabled')).toBeDefined()
    shell.vm.$emit('update:modelValue', [])
    await flushPromises()
    expect(shell.props('modelValue')).toEqual(['101', '102'])
    await wrapper.get('.evaluation-template-field .performance-select-shell__selector').trigger('click')
    const list = document.body.querySelector('[role="listbox"][aria-label="绩效模板选项"]')!
    const locked = list.querySelector<HTMLButtonElement>('[role="option"]')!
    expect(locked.disabled).toBe(true)
    expect(locked.title).toBe('模板已被项目使用，不能从周期中移除')
    const input = wrapper.get<HTMLInputElement>('[role="combobox"][aria-label="绩效模板"]')
    await input.setValue('说明103')
    const matches = list.querySelectorAll<HTMLButtonElement>('[role="option"]')
    expect(matches).toHaveLength(1)
    expect(matches[0].textContent).toContain('模板103')
    matches[0].click()
    await flushPromises()
    expect(input.element.value).toBe('')
    expect(input.attributes('aria-expanded')).toBe('true')
    expect(shell.props('modelValue')).toEqual(['101', '102', '103'])
    expect(mocks.templateWorkflow).toHaveBeenCalledWith(103, 1)
    await wrapper.get('[aria-label="移除模板102"]').trigger('click')
    expect(shell.props('modelValue')).toEqual(['101', '103'])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ template_ids: [101, 103] }))
    wrapper.unmount()
  })

  it('locks leaver range from original GET even when start time is delayed in the draft', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101], leaver_enabled: true, leaver_start_date: '2026-01-01', leaver_end_date: '2026-12-31', leaver_range_editable: false })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    for (const selector of ['#leaver-enabled', '#leaver-start', '#leaver-end']) expect(wrapper.get(selector).attributes('disabled')).toBeDefined()
    const start = wrapper.findAllComponents(PerformanceDateTimeField).find(field => field.props('inputId') === 'cycle-start')!
    start.vm.$emit('update:modelValue', '2090-01-01T00:00')
    await flushPromises()
    expect(wrapper.get('#leaver-enabled').attributes('disabled')).toBeDefined()
    const state = (wrapper.vm as any).$?.setupState
    state.form.leaver_start_date = '2026-02-01'
    state.form.end_at = '2091-01-01T00:00'
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('不能修改离职人员参评范围')
  })

  it('allows overdue settings after a project has started and submits only the policy fields', async () => {
    const startedCycle = { ...cycle, status: 'LOCKED', projects: [{ ...project, status: 'STARTED' }] }
    mocks.list.mockResolvedValue({ items: [startedCycle], total: 1, page: 1, page_size: 20 })
    mocks.update.mockResolvedValue({ ...startedCycle, overdue_submission_enabled: false, overdue_submission_scope: 'ALL' })
    const wrapper = await mountView()
    await wrapper.get('[aria-label="设置周期"]').trigger('click')
    const item = [...document.body.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find(button => button.textContent?.includes('逾期任务提交机会设置'))
    expect(item).toBeDefined()
    item!.click()
    await flushPromises()
    expect(document.body.querySelector('.cycle-overdue-submission-dialog')).not.toBeNull()
    const checkbox = document.body.querySelector<HTMLInputElement>('.cycle-overdue-submission-dialog input[type="checkbox"]')!
    checkbox.click()
    await flushPromises()
    const all = document.body.querySelector<HTMLInputElement>('.cycle-overdue-submission-dialog input[type="radio"][value="ALL"]')!
    all.click()
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.cycle-overdue-submission-actions button.performance-button--primary')!.click()
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, { overdue_submission_enabled: false, overdue_submission_scope: 'ALL' })
  })

  it('saves an aggregate dimension after a project has started, retains failed drafts and reloads the real result', async () => {
    const startedCycle = { ...cycle, projects: [{ ...project, status: 'STARTED' }] }
    mocks.list.mockResolvedValue({ items: [startedCycle], total: 1, page: 1, page_size: 20 })
    const options = { job_family: [{ value: '工程', label: '工程' }], department: [], position_level: [] }
    let settings = ['job_family', 'department', 'hire_date', 'position_level'].map(kind => ({ kind, enabled: false, revision: 0, languages: ['zh-CN'], cards: [] }))
    mocks.aggregateDimensions.mockImplementation(async () => ({ settings, options }))
    mocks.saveAggregateDimension.mockRejectedValueOnce({ response: { status: 422, data: { detail: { message: '映射不可用，请重试' } } } })
    mocks.saveAggregateDimension.mockImplementation(async (_cycleId, draft) => {
      const saved = { ...draft, revision: draft.revision + 1 }
      settings = settings.map(setting => setting.kind === saved.kind ? saved : setting)
      return saved
    })
    const wrapper = await mountView()
    async function openList() {
      await wrapper.get('[aria-label="设置周期"]').trigger('click')
      ;[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.includes('自定义聚合维度'))!.click()
      await flushPromises()
    }
    const findButton = (selector: string, text: string) => [...document.querySelectorAll<HTMLButtonElement>(`${selector} button`)].find(item => item.textContent?.trim() === text)!
    const editor = '.aggregate-dimension-editor'
    await openList()
    expect(mocks.aggregateDimensions).toHaveBeenCalledWith(1)
    const fullscreen = document.querySelector('.aggregate-dimension-list.full-screen-modal[aria-modal="true"]')!
    expect(fullscreen.querySelector('.full-screen-modal-header-title')?.textContent).toBe('自定义聚合维度')
    expect(fullscreen.querySelector('.full-screen-modal-header-subtitle')?.textContent).toContain('可对已有维度进行编辑')
    expect(fullscreen.querySelectorAll('tbody tr')).toHaveLength(4)
    fullscreen.querySelector<HTMLButtonElement>('tbody tr button')!.click()
    await flushPromises()
    expect(fullscreen.hasAttribute('inert')).toBe(true)
    expect(document.querySelector(`${editor} h2`)?.textContent).toBe('编辑-序列')
    document.querySelector<HTMLButtonElement>(`${editor} [role="switch"]`)!.click()
    await flushPromises()
    const field = (label: string) => document.querySelector<HTMLInputElement>(`${editor} input[aria-label="${label}"]`)!
    const fieldError = (label: string) => field(label).closest('.performance-form-item')?.querySelector('.performance-form-item__error')
    expect(document.querySelector(`${editor} [role="alert"]`)).toBeNull()
    document.querySelector<HTMLButtonElement>(`${editor} button[aria-label="添加多语言"]`)!.click()
    await flushPromises()
    expect(document.querySelector(`${editor} [role="tab"][aria-selected="true"]`)?.textContent?.trim()).toBe('English')
    findButton(editor, '确定').click()
    await flushPromises()
    expect(mocks.saveAggregateDimension).not.toHaveBeenCalled()
    expect(document.querySelector(`${editor} [role="tab"][aria-selected="true"]`)?.textContent?.trim()).toBe('中文')
    expect(document.querySelector(`${editor} .aggregate-editor-error`)).toBeNull()
    for (const [label, message] of [['名称', '此项为必填'], ['聚合维度值名称', '此项为必填'], ['序列', '请选择序列']]) {
      expect(fieldError(label)?.textContent).toBe(message)
      expect(field(label).getAttribute('aria-invalid')).toBe('true')
      const described = label === '序列' ? field(label).closest('[role="group"]') : field(label)
      expect(described?.getAttribute('aria-describedby')).toBe(fieldError(label)?.id)
    }
    for (const [label, value] of [['名称', '技术族'], ['聚合维度值名称', '开发']]) {
      field(label).value = value
      field(label).dispatchEvent(new Event('input', { bubbles: true }))
      await flushPromises()
      expect(fieldError(label)).toBeNull()
      expect(field(label).hasAttribute('aria-describedby')).toBe(false)
    }
    const trigger = document.querySelector<HTMLElement>(`${editor} .performance-select-shell__selector`)!
    trigger.click()
    await flushPromises()
    ;[...document.querySelectorAll<HTMLElement>('[role="option"]')].find(option => option.textContent?.trim() === '工程')!.click()
    await flushPromises()
    expect(fieldError('序列')).toBeNull()
    findButton(editor, '确定').click()
    await flushPromises()
    expect(document.querySelector(`${editor} [role="alert"]`)?.textContent).toContain('映射不可用，请重试')
    expect(document.querySelector<HTMLInputElement>(`${editor} input[aria-label="名称"]`)?.value).toBe('技术族')
    findButton(editor, '确定').click()
    await flushPromises()
    expect(mocks.saveAggregateDimension).toHaveBeenLastCalledWith(1, expect.objectContaining({ kind: 'job_family', revision: 0, enabled: true, cards: [expect.objectContaining({ names: { 'zh-CN': '技术族' }, rows: [{ names: { 'zh-CN': '开发' }, values: ['工程'] }] })] }))
    expect(document.querySelector(editor)).toBeNull()
    expect(document.querySelector('.aggregate-dimension-list tbody tr')?.textContent).toContain('已启用')
    findButton('.aggregate-dimension-list', '返回').click()
    await flushPromises()
    await openList()
    expect(mocks.aggregateDimensions).toHaveBeenCalledTimes(2)
    document.querySelector<HTMLButtonElement>('.aggregate-dimension-list tbody tr button')!.click()
    await flushPromises()
    expect(document.querySelector<HTMLInputElement>(`${editor} input[aria-label="名称"]`)?.value).toBe('技术族')
    expect(mocks.update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each([['department', '部门'], ['position_level', '岗级']])('shows the required %s selector error at the field', async (kind, label) => {
    const options = { job_family: [], department: [], position_level: [] }
    const cards = [{ id: 'dimension', names: { 'zh-CN': '名称' }, rows: [{ names: { 'zh-CN': '映射' }, values: [] }] }]
    mocks.aggregateDimensions.mockResolvedValue({ settings: [{ kind, enabled: true, languages: ['zh-CN'], cards, revision: 1 }], options })
    const wrapper = await mountView()
    await wrapper.get('[aria-label="设置周期"]').trigger('click')
    ;[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.includes('自定义聚合维度'))!.click()
    await flushPromises()
    const row = [...document.querySelectorAll<HTMLTableRowElement>('.aggregate-dimension-list tbody tr')].find(item => item.cells[0].textContent?.trim() === label)!
    row.querySelector('button')!.click()
    await flushPromises()
    const editor = document.querySelector('.aggregate-dimension-editor')!
    ;[...editor.querySelectorAll('button')].find(button => button.textContent?.trim() === '确定')!.click()
    await flushPromises()
    const field = editor.querySelector(`[role="combobox"][aria-label="${label}"]`)!
    const message = field.closest('.performance-form-item')?.querySelector('.performance-form-item__error')
    expect(message?.textContent).toBe(`请选择${label}`)
    expect(field.getAttribute('aria-invalid')).toBe('true')
    expect(field.closest('[role="group"]')?.getAttribute('aria-describedby')).toBe(message?.id)
    expect(editor.querySelector('.aggregate-editor-error')).toBeNull()
    expect(mocks.saveAggregateDimension).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('seeds six editable tenure rows, deletes whole cards from outside and discards the draft on cancel', async () => {
    mocks.aggregateDimensions.mockResolvedValue({ settings: [{ kind: 'hire_date', enabled: false, languages: ['zh-CN'], cards: [], revision: 0 }], options: { job_family: [], department: [], position_level: [] } })
    const wrapper = await mountView()
    await wrapper.get('[aria-label="设置周期"]').trigger('click')
    ;[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.includes('自定义聚合维度'))!.click()
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.aggregate-dimension-list tbody tr button')!.click()
    await flushPromises()
    const editor = document.querySelector('.aggregate-dimension-editor')!
    editor.querySelector<HTMLButtonElement>('[role="switch"]')!.click()
    await flushPromises()
    expect(editor.querySelectorAll('.aggregate-tenure-range:not(.is-disabled)')).toHaveLength(6)
    expect(editor.querySelector<HTMLInputElement>('input[aria-label="名称"]')?.value).toBe('司龄')
    expect(editor.querySelector<HTMLInputElement>('input[aria-label="入职时长下限"]')?.disabled).toBe(false)
    expect(editor.querySelector<HTMLButtonElement>('button[aria-label="添加"]')?.disabled).toBe(false)
    expect(editor.querySelector('.aggregate-card-delete')).toBeNull()
    editor.querySelector<HTMLButtonElement>('button[aria-label="删除第 2 个映射"]')!.click()
    await flushPromises()
    expect(editor.querySelectorAll('.aggregate-tenure-range')).toHaveLength(5)
    editor.querySelector<HTMLButtonElement>('button[aria-label="添加"]')!.click()
    await flushPromises()
    expect(editor.querySelectorAll('.aggregate-tenure-range')).toHaveLength(6)
    editor.querySelector<HTMLButtonElement>('button[aria-label="添加聚合维度"]')!.click()
    await flushPromises()
    const rows = editor.querySelectorAll('.aggregate-card-row')
    expect(rows).toHaveLength(2)
    for (const row of rows) {
      const card = row.querySelector('.aggregate-card')!
      const deleteButton = row.querySelector<HTMLButtonElement>('.aggregate-card-delete')!
      expect(card.nextElementSibling).toBe(deleteButton)
      expect(deleteButton.disabled).toBe(false)
    }
    rows[0].querySelector<HTMLButtonElement>('.aggregate-card-delete')!.click()
    await flushPromises()
    expect(editor.querySelectorAll('.aggregate-card')).toHaveLength(1)
    expect(editor.querySelector('.aggregate-card-delete')).toBeNull()
    expect(editor.querySelector<HTMLInputElement>('input[aria-label="名称"]')?.value).toBe('')
    const languages = editor.querySelector('.aggregate-language-bar')!
    expect(languages.textContent).toContain('中文')
    languages.querySelector<HTMLButtonElement>('button[aria-label="添加多语言"]')!.click()
    await flushPromises()
    expect(languages.textContent).toContain('English')
    expect(languages.textContent).not.toContain('更多')
    ;[...editor.querySelectorAll('button')].find(item => item.textContent?.trim() === '取消')!.click()
    await flushPromises()
    expect(document.querySelector('.aggregate-dimension-editor')).toBeNull()
    expect(mocks.saveAggregateDimension).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('steps tenure amounts, switches units and saves both comparison operators for reopening', async () => {
    const options = { job_family: [], department: [], position_level: [] }
    const initialRow = { names: { 'zh-CN': '一档' }, lower: { amount: 0, unit: 'month' }, upper: { amount: 3, unit: 'month' } }
    const settings = [{ kind: 'hire_date', enabled: true, languages: ['zh-CN'], cards: [{ id: 'tenure-default', names: { 'zh-CN': '司龄' }, rows: [initialRow] }], revision: 1 }]
    mocks.aggregateDimensions.mockResolvedValue({ settings, options })
    mocks.saveAggregateDimension.mockImplementation(async (_cycleId, draft) => ({ ...draft, revision: 2 }))
    const wrapper = await mountView()
    await wrapper.get('[aria-label="设置周期"]').trigger('click')
    ;[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.includes('自定义聚合维度'))!.click()
    await flushPromises()
    const edit = () => document.querySelector<HTMLButtonElement>('.aggregate-dimension-list tbody tr button')!.click()
    edit()
    await flushPromises()
    const range = () => document.querySelector('.aggregate-tenure-range')!
    const input = (label: string) => range().querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!
    const select = async (label: string, choice: string) => {
      const trigger = input(label)
      expect(trigger.readOnly).toBe(true)
      trigger.closest<HTMLElement>('.performance-select-shell__selector')!.click()
      await flushPromises()
      const menu = document.querySelector(`[role="listbox"][aria-label="${label}选项"]`)!
      ;[...menu.querySelectorAll<HTMLElement>('[role="option"]')].find(option => option.textContent?.trim() === choice)!.click()
      await flushPromises()
    }
    expect(input('入职时长下限比较符').closest('.performance-select-shell__selector')?.textContent).toBe('≤')
    expect(input('入职时长上限比较符').closest('.performance-select-shell__selector')?.textContent).toBe('<')
    expect(range().querySelector<HTMLButtonElement>('button[aria-label="入职时长下限减少"]')?.disabled).toBe(true)
    const confirm = () => [...document.querySelectorAll<HTMLButtonElement>('.aggregate-dimension-editor button')].find(button => button.textContent?.trim() === '确定')!.click()
    input('入职时长下限').value = ''
    input('入职时长下限').dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    confirm()
    await flushPromises()
    const rangeError = range().closest('.performance-form-item')?.querySelector('.performance-form-item__error')
    expect(rangeError?.textContent).toBe('请填写完整的入职时间区间')
    expect(input('入职时长下限').getAttribute('aria-invalid')).toBe('true')
    expect(range().closest('[role="group"]')?.getAttribute('aria-describedby')).toBe(rangeError?.id)
    expect(input('入职时长上限').hasAttribute('aria-invalid')).toBe(false)
    expect(input('入职时长下限比较符').hasAttribute('aria-invalid')).toBe(false)
    expect(mocks.saveAggregateDimension).not.toHaveBeenCalled()
    range().querySelector<HTMLButtonElement>('button[aria-label="入职时长下限增加"]')!.click()
    await flushPromises()
    expect(range().closest('.performance-form-item')?.querySelector('.performance-form-item__error')).toBeNull()
    range().querySelector<HTMLButtonElement>('button[aria-label="入职时长上限减少"]')!.click()
    await flushPromises()
    expect(input('入职时长下限').value).toBe('1')
    expect(input('入职时长上限').value).toBe('2')
    await select('入职时长上限单位', '至今')
    expect(input('无入职时长上限').disabled).toBe(true)
    expect(input('入职时长上限比较符').disabled).toBe(true)
    await select('入职时长上限单位', '年')
    await select('入职时长下限比较符', '<')
    await select('入职时长上限比较符', '≤')
    confirm()
    await flushPromises()
    expect(mocks.saveAggregateDimension).toHaveBeenCalledTimes(1)
    expect(mocks.saveAggregateDimension.mock.calls[0][1].cards[0].rows[0]).toEqual({ ...initialRow, lower: { amount: 1, unit: 'month' }, upper: { amount: 1, unit: 'year' }, lower_inclusive: false, upper_inclusive: true })
    edit()
    await flushPromises()
    expect(input('入职时长下限比较符').closest('.performance-select-shell__selector')?.textContent).toBe('<')
    expect(input('入职时长上限比较符').closest('.performance-select-shell__selector')?.textContent).toBe('≤')
    wrapper.unmount()
  })

  it('selects the source cycle, stages a copy and writes only the edited final form to the target cycle', async () => {
    const target = { ...cycle, id: 2, cycle_ref: 'cycle:2', name: '目标周期' }
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [project] }, target], total: 2, page: 1, page_size: 100 })
    const evaluator_rules = { groups: [{ conditions: [{ field: 'employee', operator: 'include', values: ['E1'] }] }] }
    mocks.projectGet.mockResolvedValue({ ...project, administrators: ['员工'], administrator_employee_nos: ['E001'], unresolved_administrators: ['员工'], data_managers: ['HRBP'], scope_limited: false, evaluator_rules })
    mocks.projectCopy.mockRejectedValueOnce({ response: { data: { detail: '目标周期不允许此模板' } } }).mockResolvedValueOnce({ ...project, id: 22 })
    const wrapper = await mountView()
    wrapper.getComponent({ name: 'PerformanceProjectSettings' }).vm.$emit('copy', project)
    await flushPromises()
    expect(mocks.list).toHaveBeenCalledWith('', 1, 100)
    expect(document.body.querySelector('.project-copy-dialog')?.textContent).toContain(cycle.name)
    expect(mocks.projectCopy).not.toHaveBeenCalled()
    ;(document.body.querySelector('.project-copy-dialog .performance-select-shell__selector') as HTMLElement).click()
    await flushPromises()
    const option = [...document.body.querySelectorAll<HTMLButtonElement>('[role="option"]')].find(node => node.textContent?.includes('目标周期'))!
    option.click()
    await flushPromises()
    ;(document.body.querySelector('.project-copy-dialog .performance-button--primary') as HTMLButtonElement).click()
    await flushPromises()
    expect(mocks.projectGet).toHaveBeenCalledWith(project.id)
    expect(mocks.projectCopy).not.toHaveBeenCalled()
    const name = document.body.querySelector<HTMLInputElement>('#project-name')!
    expect(name.value).toBe('dee 副本')
    name.value = '修改后的副本'
    name.dispatchEvent(new Event('input', { bubbles: true }))
    ;(document.body.querySelector('input[aria-label="项目管理员"]') as HTMLElement).click()
    await flushPromises()
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(2)
    const submit = document.body.querySelector<HTMLButtonElement>('.project-dialog-footer .performance-button--primary')!
    submit.click()
    await flushPromises()
    expect(mocks.projectCopy).toHaveBeenCalledWith(11, expect.objectContaining({ target_cycle_id: 2, name: '修改后的副本', description: '111', administrator_employee_nos: ['E001'] }))
    expect(mocks.projectCopy.mock.calls[0][1]).not.toHaveProperty('administrators')
    expect(mocks.projectCopy.mock.calls[0][1]).not.toHaveProperty('unresolved_administrators')
    expect(document.body.querySelector('.project-dialog-error')?.textContent).toContain('目标周期不允许此模板')
    expect(name.value).toBe('修改后的副本')
    submit.click()
    await flushPromises()
    expect(mocks.projectCopy).toHaveBeenCalledTimes(2)
    expect(mocks.projectCopy.mock.calls[1][1]).not.toHaveProperty('evaluator_rules')
    const context = usePerformanceProjectContextStore()
    expect(context.takeProjectCopyAudience(2, 22)).toEqual(evaluator_rules)
    expect(context.takeProjectCopyAudience(2, 22)).toBeNull()
    wrapper.unmount()
  })

  it('cancels either copy step without creating a project', async () => {
    mocks.projectGet.mockResolvedValue(project)
    const wrapper = await mountView()
    const open = async () => {
      wrapper.getComponent({ name: 'PerformanceProjectSettings' }).vm.$emit('copy', project)
      await flushPromises()
    }
    await open()
    ;(document.body.querySelector('.project-copy-dialog .performance-button--secondary') as HTMLButtonElement).click()
    await flushPromises()
    expect(mocks.projectGet).not.toHaveBeenCalled()
    await open()
    ;(document.body.querySelector('.project-copy-dialog .performance-button--primary') as HTMLButtonElement).click()
    await flushPromises()
    ;(document.body.querySelector('.project-dialog-footer .performance-button--secondary') as HTMLButtonElement).click()
    await flushPromises()
    expect(document.body.querySelector('#project-name')).toBeNull()
    expect(mocks.projectCopy).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('creates a project with a snapshot employee number and no display-name grant', async () => {
    mocks.projectCreate.mockResolvedValue(project)
    const wrapper = await mountView()
    await wrapper.get('.project-create').trigger('click')
    await flushPromises()
    await new DOMWrapper(document.body.querySelector<HTMLInputElement>('#project-name')!).setValue('新项目')
    const picker = new DOMWrapper(document.body.querySelector<HTMLInputElement>('input[aria-label="项目管理员"]')!)
    await picker.trigger('click')
    await flushPromises()
    await picker.setValue('E001')
    document.body.querySelector<HTMLButtonElement>('[role="option"][data-option-value="E001"]')!.click()
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.project-dialog-footer .performance-button--primary')!.click()
    await flushPromises()
    expect(mocks.projectCreate).toHaveBeenCalledWith(1, expect.objectContaining({ administrator_employee_nos: ['E001'] }))
    expect(mocks.projectCreate.mock.calls[0][1]).not.toHaveProperty('administrators')
    expect(mocks.projectCreate.mock.calls[0][1]).not.toHaveProperty('unresolved_administrators')
    wrapper.unmount()
  })

  it('loads project department choices only when the value selector opens', async () => {
    const wrapper = await mountView()
    await wrapper.get('.project-create').trigger('click')
    await flushPromises()
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    const scope = document.body.querySelector('[aria-label="限定考核范围"]') as HTMLButtonElement
    scope.click()
    await flushPromises()
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    const field = document.body.querySelector('input[aria-label="范围字段"]') as HTMLInputElement
    expect(field.readOnly).toBe(true)
    ;(field.closest('.performance-select-shell__selector') as HTMLElement).click()
    await flushPromises()
    const department = [...document.body.querySelectorAll<HTMLButtonElement>('.performance-flat-option-list__option')].find(option => option.textContent === '部门')
    expect(department).toBeDefined()
    department!.click()
    await flushPromises()
    expect(mocks.listEvaluatorOptions).not.toHaveBeenCalled()
    expect(document.body.querySelector('.performance-audience-rule-editor__condition .performance-select-shell__tag')?.textContent).toBe('部门')
    ;(document.body.querySelector('.performance-organization-tree-select__trigger') as HTMLElement).click()
    await flushPromises()
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledTimes(1)
    expect(mocks.listEvaluatorOptions).toHaveBeenCalledWith(1)
  })

  it('confirms project deletion through the shared dialog and refreshes the cycle', async () => {
    const cycleWithProjects = { ...cycle, projects: [project] }
    mocks.list.mockResolvedValue({ items: [cycleWithProjects], total: 1, page: 1, page_size: 20 })
    mocks.get.mockResolvedValue(cycleWithProjects)
    mocks.projectRemove.mockResolvedValue(undefined)
    const wrapper = await mountView()

    const moreButton = wrapper.findAll('button').find(button => button.attributes('aria-label') === '更多项目操作')
    expect(moreButton!.find('[data-icon="MoreOutlined"]').exists()).toBe(true)
    await moreButton!.trigger('mouseenter')
    await new Promise(resolve => setTimeout(resolve, 300))
    await flushPromises()
    expect(moreButton!.attributes('aria-expanded')).toBe('true')
    await document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    const removeItems = [...document.body.querySelectorAll('.el-dropdown-menu__item')].filter(item => item.textContent === '删除')
    expect(removeItems.length).toBeGreaterThanOrEqual(1)
    removeItems[removeItems.length - 1].dispatchEvent(new Event('click', { bubbles: true }))
    await wrapper.vm.$nextTick()
    await flushPromises()

    const dialog = document.body.querySelector('.performance-confirm-dialog')
    expect(dialog).not.toBeNull()
    expect(dialog!.textContent).toContain('确定要删除“dee”吗？')
    expect(dialog!.textContent).toContain('删除后将无法恢复')
    const danger = [...dialog!.querySelectorAll('button')].find(button => button.textContent === '删除')!
    expect(danger).toBeDefined()
    danger.click()
    await flushPromises()

    expect(mocks.projectRemove).toHaveBeenCalledWith(11)
    expect(mocks.get).toHaveBeenCalled()
  })

  it('项目操作只认绩效授权，不依赖 Portal 菜单，也不接受 Portal 补授', async () => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [project] }], total: 1, page: 1, page_size: 20 })
    const admin = await mountView()
    expect(admin.find('[aria-label="新建项目"]').exists()).toBe(true)
    expect(admin.find('[aria-label="编辑dee"]').exists()).toBe(true)
    expect(admin.find('[aria-label="启动dee"]').exists()).toBe(true)
    expect(admin.find('[aria-label="更多项目操作"]').exists()).toBe(true)
    admin.unmount()

    mocks.getAccessContext.mockResolvedValue({ permission_codes: [], role_grants: [{ scope_type: 'PROJECT', scope_ref: project.project_ref }] })
    const denied = await mountView()
    useUserStore().menus = [{ code: 'performance.admin', can_create: true, can_update: true, can_delete: true } as any]
    await denied.vm.$nextTick()
    expect(denied.find('[aria-label="新建项目"]').exists()).toBe(false)
    expect(denied.find('.project-actions').exists()).toBe(false)
    denied.unmount()
  })

  it('项目管理员悬浮菜单不显示复制，未授权项目隐藏操作入口', async () => {
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [project] }], total: 1, page: 1, page_size: 20 })
    mocks.getAccessContext.mockResolvedValue({ permission_codes: ['performance.projects.manage'], role_grants: [{ scope_type: 'PROJECT', scope_ref: project.project_ref }] })
    const wrapper = await mountView()
    expect(mocks.templateList).not.toHaveBeenCalled()
    expect(mocks.otherSettingsGet).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="更多项目操作"]').trigger('mouseenter')
    await new Promise(resolve => setTimeout(resolve, 300))
    await flushPromises()
    expect(wrapper.get('[aria-label="更多项目操作"]').attributes('aria-expanded')).toBe('true')
    const menu = document.getElementById(wrapper.get('[aria-label="更多项目操作"]').attributes('aria-controls')!)!
    const visibleItems = [...menu.querySelectorAll('.el-dropdown-menu__item')].map(item => item.textContent)
    expect(visibleItems).toContain('删除')
    expect(visibleItems).not.toContain('复制')
    wrapper.unmount()
    mocks.getAccessContext.mockResolvedValue({ permission_codes: ['performance.projects.manage'], role_grants: [] })
    const unauthorized = await mountView()
    expect(unauthorized.find('[aria-label="更多项目操作"]').exists()).toBe(false)
    expect(unauthorized.find('[aria-label="编辑dee"]').exists()).toBe(false)
    unauthorized.unmount()
  })

  it('keeps project remove behind the confirm dialog until confirmed', async () => {
    const cycleWithProjects = { ...cycle, projects: [project] }
    mocks.list.mockResolvedValue({ items: [cycleWithProjects], total: 1, page: 1, page_size: 20 })
    mocks.get.mockResolvedValue(cycleWithProjects)
    const wrapper = await mountView()

    const moreButton = wrapper.findAll('button').find(button => button.attributes('aria-label') === '更多项目操作')
    await moreButton!.trigger('click')
    const removeItems = [...document.body.querySelectorAll('.el-dropdown-menu__item')].filter(item => item.textContent === '删除')
    removeItems[0].dispatchEvent(new Event('click', { bubbles: true }))
    await flushPromises()

    const dialog = document.body.querySelector('.performance-confirm-dialog')
    expect(dialog).not.toBeNull()
    const keep = [...dialog!.querySelectorAll('button')].find(button => button.textContent === '保留')!
    keep.click()
    await flushPromises()
    expect(mocks.projectRemove).not.toHaveBeenCalled()
    expect(document.body.querySelector('.performance-confirm-dialog')).toBeNull()
  })

  it('requires typing 确认删除 before removing a started project', async () => {
    const started = { ...project, status: 'STARTED' as const }
    mocks.list.mockResolvedValue({ items: [{ ...cycle, projects: [started] }], total: 1, page: 1, page_size: 20 })
    mocks.get.mockResolvedValue({ ...cycle, projects: [started] })
    mocks.projectRemove.mockResolvedValue(undefined)
    const wrapper = await mountView()

    const moreButton = wrapper.findAll('button').find(button => button.attributes('aria-label') === '更多项目操作')
    await moreButton!.trigger('click')
    const removeItems = [...document.body.querySelectorAll('.el-dropdown-menu__item')].filter(item => item.textContent === '删除')
    expect(removeItems.length).toBeGreaterThanOrEqual(1)
    removeItems[removeItems.length - 1].dispatchEvent(new Event('click', { bubbles: true }))
    await flushPromises()

    const dialogs = [...document.body.querySelectorAll('.performance-confirm-dialog')]
    const dialog = dialogs[dialogs.length - 1]!
    expect(dialog.textContent).toContain('项目已启动，删除后，项目中的评估数据将全部被删除且不可恢复')
    const danger = [...dialog.querySelectorAll('button')].find(button => button.textContent === '删除')! as HTMLButtonElement
    expect(danger.disabled).toBe(true)

    const input = dialog.querySelector('.performance-confirm-dialog__confirm-input') as HTMLInputElement
    input.value = '确认删'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(danger.disabled).toBe(true)

    input.value = '确认删除'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(danger.disabled).toBe(false)
    danger.click()
    await flushPromises()
    expect(mocks.projectRemove).toHaveBeenCalledWith(11)
  })

  it('keeps the desktop cycle workspace proportions and renders the detail structure', async () => {
    const wrapper = await mountView()

    expect(wrapper.find('.cycle-workspace').exists()).toBe(true)
    expect(wrapper.find('.cycle-list-panel').exists()).toBe(true)
    expect(wrapper.find('.cycle-detail-panel').exists()).toBe(true)
    expect(wrapper.find('.detail-content').exists()).toBe(true)
    expect(wrapper.find('.project-heading').text()).toContain('项目设置')
    expect(wrapper.find('.project-tools .primary-button').text()).toContain('新建')
    expect(wrapper.findAll('.project-table-wrap')).toHaveLength(1)
    expect(wrapper.find('.project-settings .project-table-wrap').exists()).toBe(true)
    expect(wrapper.find('.project-settings .is-fixed-right').exists()).toBe(true)
    expect(wrapper.find('.list-page-title').text()).toBe('周期与项目')
  })

  it('hides cycle management actions without cycle permission', async () => {
    mocks.getAccessContext.mockResolvedValueOnce({ permission_codes: ['performance.projects.manage'] })
    const wrapper = await mountView()
    expect(wrapper.findAll('[aria-label="新建周期"]')).toHaveLength(0)
    expect(wrapper.findAll('.people-card')).toHaveLength(0)
  })

  it('shows the unsaved leave dialog when returning from a changed cycle form', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-name').setValue('未保存周期')
    await wrapper.get('.full-screen-modal-header-back').trigger('click')
    await flushPromises()

    const dialog = document.body.querySelector('.performance-confirm-dialog')
    expect(dialog?.textContent).toContain('离开后，已填写的信息将会丢失。确定离开此页面吗？')
    expect(Array.from(dialog?.querySelectorAll('button') || []).map(button => button.textContent)).toEqual(['取消', '确定'])

    ;[...dialog!.querySelectorAll('button')].find(button => button.textContent === '取消')!.click()
    await flushPromises()
    expect(wrapper.find('.cycle-modal').exists()).toBe(true)

    ;[...dialog!.querySelectorAll('button')].find(button => button.textContent === '确定')!.click()
    await flushPromises()
    expect(wrapper.find('.cycle-modal').exists()).toBe(false)
  })
  it('keeps the language checkboxes disabled and Chinese selected by default', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    const options = wrapper.findAll('.language-options label')
    expect(options.map(option => option.text())).toEqual(['中文', '英文'])
    const checkboxes = wrapper.findAll<HTMLInputElement>('.language-options input[type="checkbox"]')
    expect(checkboxes.map(option => [option.element.checked, option.element.disabled])).toEqual([[true, true], [false, true]])
  })

  it('only shows scheduled lock details inside the gray settings area', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    expect(wrapper.find('.lock-rule-options').findAll('label').map(option => option.text())).toEqual([
      '新建周期时，立即锁定',
      '新建周期并到达指定时间后，再锁定',
    ])
    expect(wrapper.find('.lock-settings-card').exists()).toBe(false)
    expect(wrapper.find('.sync-card').exists()).toBe(false)

    await wrapper.find('input[type="radio"][value="SCHEDULED"]').setValue(true)

    expect(wrapper.find('.lock-settings-card').exists()).toBe(true)
    expect(wrapper.find('.lock-settings-card').text()).toContain('锁定时间')
    expect(wrapper.find('.lock-settings-card').text()).toContain('锁定时间前，已启动项目的「被评估人名单」是否跟随人员和部门信息变化')
    expect(wrapper.find('.lock-settings-card .sync-field').exists()).toBe(true)
  })

  it('keeps a separate adjustment deadline draft and opens the shared date-time panel', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('input[value="SCHEDULED"]').setValue(true)
    const group = wrapper.get('[aria-label="被评估人名单自动调整方式"]')
    expect(group.classes()).toContain('performance-radio-group--vertical')
    expect(group.findAll('label').map(option => option.text())).toEqual(['不自动变化，由项目管理员手动调整', '指定时间前，系统每天定时自动调整'])
    expect(wrapper.find('#adjust-until').exists()).toBe(false)
    await wrapper.get('input[value="AUTO_DAILY"]').setValue(true)
    await wrapper.get('#adjust-until').setValue('2099-11-21T12:30')
    await wrapper.get('#adjust-until').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"][aria-label="自动调整截止时间选择器"]')?.textContent).toContain('取消确定')
    const cancel = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.performance-datetime-panel button')).find(button => button.textContent === '取消')!
    cancel.click()
    await flushPromises()
    await wrapper.get('input[value="MANUAL"]').setValue(true)
    expect(wrapper.find('#adjust-until').exists()).toBe(false)
    await wrapper.get('input[value="AUTO_DAILY"]').setValue(true)
    expect((wrapper.get('#adjust-until').element as HTMLInputElement).value).toBe('2099-11-21 12:30')
    wrapper.unmount()
  })

  it('validates the independent deadline and submits it in UTC only for automatic mode', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(new Date('2026-11-21T00:00:00Z').getTime())
    try {
      const wrapper = await mountView('/performance/settings/cycles/new')
      await wrapper.get('#cycle-name').setValue('锁定规则验收')
      const state = (wrapper.vm as any).$?.setupState
      Object.assign(state.form, { period_year: 2026, period_type: 'CUSTOM', period_subtype: 'CUSTOM', start_at: '2026-01-01T00:00', end_at: '2026-12-31T23:59', evaluation_templates: ['101'] })
      await wrapper.get('input[value="SCHEDULED"]').setValue(true)
      await wrapper.get('#lock-at').setValue('2026-11-22T18:00')
      await wrapper.get('input[value="AUTO_DAILY"]').setValue(true)
      await wrapper.get('form').trigger('submit')
      expect(wrapper.get('#adjust-until-error').text()).toBe('截止时间为必填')
      expect(mocks.create).not.toHaveBeenCalled()
      await wrapper.get('#adjust-until').setValue('2026-11-23T12:00')
      await wrapper.get('form').trigger('submit')
      expect(wrapper.get('#adjust-until-error').text()).toBe('截止时间不能晚于锁定时间')
      expect(mocks.create).not.toHaveBeenCalled()
      await wrapper.get('#adjust-until').setValue('2026-11-21T08:00')
      await wrapper.get('form').trigger('submit')
      expect(wrapper.get('#adjust-until-error').text()).toBe('截止时间必须晚于当前时间')
      await wrapper.get('#adjust-until').setValue('2026-11-22T18:00')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ pre_lock_sync_mode: 'AUTO_DAILY', pre_lock_adjust_until: '2026-11-22T10:00:00.000Z', lock_at: '2026-11-22T10:00:00.000Z' }))
      wrapper.unmount()
    } finally { now.mockRestore() }
  })

  it.each(['MANUAL', 'IMMEDIATE'])('omits a hidden deadline from %s creation while keeping the local draft', async mode => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    const state = (wrapper.vm as any).$?.setupState
    Object.assign(state.form, { name: '隐藏截止验收', period_year: 2026, period_type: 'CUSTOM', period_subtype: 'CUSTOM', start_at: '2026-01-01T00:00', end_at: '2099-12-31T23:59', evaluation_templates: ['101'] })
    await wrapper.get('input[value="SCHEDULED"]').setValue(true)
    await wrapper.get('#lock-at').setValue('2099-11-22T18:00')
    await wrapper.get('input[value="AUTO_DAILY"]').setValue(true)
    await wrapper.get('#adjust-until').setValue('2099-11-21T12:30')
    await wrapper.get(`input[value="${mode}"]`).setValue(true)
    expect(wrapper.find('#adjust-until').exists()).toBe(false)
    expect(state.form.pre_lock_adjust_until).toBe('2099-11-21T12:30')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ pre_lock_sync_mode: 'MANUAL', pre_lock_adjust_until: null, lock_rule: mode === 'IMMEDIATE' ? 'IMMEDIATE' : 'SCHEDULED' }))
    wrapper.unmount()
  })

  it('revalidates a deadline against the current clock at save even if the input has not changed', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(new Date('2026-11-21T00:00:00Z').getTime())
    try {
      const wrapper = await mountView('/performance/settings/cycles/new')
      Object.assign((wrapper.vm as any).$?.setupState.form, { name: '跨时刻验收', period_year: 2026, period_type: 'CUSTOM', period_subtype: 'CUSTOM', start_at: '2026-01-01T00:00', end_at: '2026-12-31T23:59', evaluation_templates: ['101'] })
      await wrapper.get('input[value="SCHEDULED"]').setValue(true)
      await wrapper.get('#lock-at').setValue('2026-11-22T18:00')
      await wrapper.get('input[value="AUTO_DAILY"]').setValue(true)
      await wrapper.get('#adjust-until').setValue('2026-11-21T08:01')
      expect(wrapper.find('#adjust-until-error').exists()).toBe(false)
      now.mockReturnValue(new Date('2026-11-21T00:02:00Z').getTime())
      await wrapper.get('form').trigger('submit')
      expect(mocks.create).not.toHaveBeenCalled()
      expect(wrapper.get('#adjust-until-error').text()).toBe('截止时间必须晚于当前时间')
      wrapper.unmount()
    } finally { now.mockRestore() }
  })

  it('reopens the adjustment deadline read-only and omits every immutable lock field from PATCH', async () => {
    mocks.get.mockResolvedValue({ ...cycle, lock_rule: 'SCHEDULED', lock_at: '2026-11-22T10:00:00Z', pre_lock_sync_mode: 'AUTO_DAILY', pre_lock_adjust_until: '2026-11-21T04:30:00Z', template_ids: [101] })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    expect((wrapper.get('#adjust-until').element as HTMLInputElement).value).toBe('2026-11-21 12:30')
    expect((wrapper.get('#adjust-until').element as HTMLInputElement).disabled).toBe(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const payload = mocks.update.mock.calls.at(-1)![1]
    for (const key of ['lock_rule', 'lock_at', 'pre_lock_sync_mode', 'pre_lock_adjust_until']) expect(payload).not.toHaveProperty(key)
    wrapper.unmount()
  })

  it('does not show the six-hour rule when reopening a historical scheduled cycle', async () => {
    const scheduled = { ...cycle, lock_rule: 'SCHEDULED', lock_at: '2026-11-03T10:00:00.000Z', template_ids: [101], status: 'DRAFT' }
    mocks.get.mockResolvedValue(scheduled)
    mocks.update.mockResolvedValue(scheduled)
    const now = vi.spyOn(Date, 'now').mockReturnValue(new Date('2026-11-04T07:44:00.000Z').getTime())
    try {
      const wrapper = await mountView('/performance/settings/cycles/1/edit')
      expect(wrapper.find('#lock-at-rule-error').exists()).toBe(false)
      expect((wrapper.get('#lock-at').element as HTMLInputElement).disabled).toBe(true)
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ name: cycle.name }))
    } finally {
      now.mockRestore()
    }
  })

  it('still shows the six-hour rule for a new scheduled cycle', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(new Date('2026-11-03T03:00:00.000Z').getTime())
    try {
      const wrapper = await mountView('/performance/settings/cycles/new')
      await wrapper.find('input[type="radio"][value="SCHEDULED"]').setValue(true)
      await wrapper.get('#lock-at').setValue('2026-11-03T16:59')
      expect(wrapper.get('#lock-at-rule-error').text()).toContain('至少 6 小时')
      await wrapper.get('#lock-at').setValue('2026-11-03T17:00')
      expect(wrapper.find('#lock-at-rule-error').exists()).toBe(false)
    } finally {
      now.mockRestore()
    }
  })

  it('opens the comparison rule drawer from the evaluation result validation rule card', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    expect(wrapper.get('.evaluation-result-rules__title').text()).toBe('评估结果校验提示规则')
    expect(wrapper.get('.evaluation-result-rule-card__title').text()).toBe('不同评估环节的评估结果差异提示')
    const addButton = wrapper.get('.evaluation-result-rule-add')
    expect(addButton.text()).toBe('添加需对比的环节')
    expect(addButton.attributes('aria-label')).toBe('添加需对比的环节')
    expect((addButton.element as HTMLButtonElement).disabled).toBe(true)
    wrapper.getComponent(PerformanceSelectShell).vm.$emit('update:modelValue', ['101'])
    await flushPromises()
    expect((wrapper.get('.evaluation-result-rule-add').element as HTMLButtonElement).disabled).toBe(false)

    await wrapper.get('.evaluation-result-rule-add').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('.performance-drawer__panel')?.textContent).toContain('添加需对比的环节')
  })

  it('round-trips canonical comparison rules and CAS revision through the existing cycle save', async () => {
    const rule: PerformanceComparisonRule = { id: 'r1', template_id: 101, first_node_id: 'self', second_node_id: 'manager', indicator_diff_rules: [{ content_id: 'content', item_id: 'rating', operator: 'gte', threshold: 2 }], show_notice_in_review: true, fill_in_diff_reason: true, diff_reason_required: false, send_notification: false }
    const saved = { ...cycle, template_ids: [101], semester_diff_rules: [rule], comparison_rules_revision: 4 }
    mocks.get.mockResolvedValue(saved)
    mocks.update.mockResolvedValue(saved)
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const settings = wrapper.getComponent(PerformanceComparisonRuleSettings)
    expect(settings.props('modelValue')).toEqual([rule])
    const changed = { ...rule, send_notification: true }
    settings.vm.$emit('update:modelValue', [changed])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ semester_diff_rules: [changed], comparison_rules_revision: 4 }))
    wrapper.unmount()
  })

  it('locks comparison editing by server capability regardless of cycle dates but deletes immediately with CAS', async () => {
    const rule: PerformanceComparisonRule = { id: 'r1', template_id: 101, first_node_id: 'self', second_node_id: 'manager', indicator_diff_rules: [{ content_id: 'content', item_id: 'rating', operator: 'eq', threshold: 1 }], show_notice_in_review: true, fill_in_diff_reason: false, diff_reason_required: true, send_notification: false }
    const saved = { ...cycle, template_ids: [101], semester_diff_rules: [rule], comparison_rules_revision: 4, comparison_rules_editable: false, comparison_rules_editable_reason: '该周期已有项目启动' }
    mocks.get.mockResolvedValue(saved)
    mocks.update.mockResolvedValue({ ...saved, semester_diff_rules: [], comparison_rules_revision: 5 })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const settings = wrapper.getComponent(PerformanceComparisonRuleSettings)
    expect(settings.props('editable')).toBe(false)
    await wrapper.get('#cycle-name').setValue('保留未保存名称')
    settings.vm.$emit('remove')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, { semester_diff_rules: [], comparison_rules_revision: 4 })
    expect(settings.props('modelValue')).toEqual([])
    expect((wrapper.get('#cycle-name').element as HTMLInputElement).value).toBe('保留未保存名称')
    expect((wrapper.vm as any).$?.setupState.isDirty).toBe(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenLastCalledWith(1, expect.objectContaining({ name: '保留未保存名称', semester_diff_rules: [], comparison_rules_revision: 5 }))
    wrapper.unmount()
  })

  it('removes only the selected saved group and preserves other unsaved group edits', async () => {
    const first: PerformanceComparisonRule = { id: 'r1', template_id: 101, first_node_id: 'self', second_node_id: 'manager', indicator_diff_rules: [{ content_id: 'content', item_id: 'rating', operator: 'eq', threshold: 1 }], show_notice_in_review: true, fill_in_diff_reason: false, diff_reason_required: true, send_notification: false }
    const second = { ...first, id: 'r2', send_notification: true }
    const saved = { ...cycle, template_ids: [101], semester_diff_rules: [first, second], comparison_rules_revision: 4 }
    mocks.get.mockResolvedValue(saved)
    mocks.update.mockResolvedValue({ ...saved, semester_diff_rules: [second], comparison_rules_revision: 5 })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const settings = wrapper.getComponent(PerformanceComparisonRuleSettings)
    const changed = { ...second, send_notification: false }
    const added = { ...first, id: undefined, second_node_id: 'peer' }
    settings.vm.$emit('update:modelValue', [first, changed, added])
    await flushPromises()
    settings.vm.$emit('remove', 0)
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, { semester_diff_rules: [second], comparison_rules_revision: 4 })
    expect(settings.props('modelValue')).toEqual([changed, added])
    expect((wrapper.vm as any).$?.setupState.isDirty).toBe(true)
    settings.vm.$emit('remove', 1)
    await flushPromises()
    expect(settings.props('modelValue')).toEqual([changed])
    expect(mocks.update).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('retains the rule on deletion conflict and keeps new-cycle deletion local without creating a cycle', async () => {
    const rule: PerformanceComparisonRule = { id: 'r1', template_id: 101, first_node_id: 'self', second_node_id: 'manager', indicator_diff_rules: [{ content_id: 'content', item_id: 'rating', operator: 'eq', threshold: 1 }], show_notice_in_review: true, fill_in_diff_reason: false, diff_reason_required: true, send_notification: false }
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101], semester_diff_rules: [rule], comparison_rules_revision: 4 })
    mocks.update.mockRejectedValue({ response: { data: { detail: { code: 'COMPARISON_RULES_VERSION_CONFLICT', message: '规则已更新，请重新打开周期' } } } })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const settings = wrapper.getComponent(PerformanceComparisonRuleSettings)
    settings.vm.$emit('remove')
    await flushPromises()
    expect(settings.props('modelValue')).toEqual([rule])
    expect(settings.props('deleteError')).toBe('规则已更新，请重新打开周期')
    wrapper.unmount()
    mocks.update.mockClear()
    const create = await mountView('/performance/settings/cycles/new')
    const draft = create.getComponent(PerformanceComparisonRuleSettings)
    draft.vm.$emit('update:modelValue', [rule])
    await flushPromises()
    draft.vm.$emit('remove')
    await flushPromises()
    expect(draft.props('modelValue')).toEqual([])
    expect(mocks.create).not.toHaveBeenCalled()
    expect(mocks.update).not.toHaveBeenCalled()
    create.unmount()
  })

  it('shows field-level required errors and blocks an empty save', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    await wrapper.get('form').trigger('submit')

    expect(mocks.create).not.toHaveBeenCalled()
    const name = wrapper.get<HTMLInputElement>('#cycle-name')
    expect(name.element.validity.valueMissing).toBe(true)
    expect(name.element.maxLength).toBe(128)
    expect(name.attributes('aria-invalid')).toBe('true')
    expect(name.attributes('aria-describedby')).toBe('cycle-name-error')
    expect(wrapper.get('.ui-field-state--border-only').element.contains(name.element)).toBe(true)
    expect(wrapper.get('.ui-field-state--border-only').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#cycle-name-error').text()).toBe('周期名称为必填')
    expect(wrapper.get('#cycle-year-error').text()).toBe('年份为必填')
    expect(wrapper.get('#cycle-type-error').text()).toBe('周期类型为必填')
    expect(wrapper.get('#cycle-start-error').text()).toBe('开始时间为必填')
    expect(wrapper.get('#cycle-end-error').text()).toBe('截止时间为必填')
  })
  it('removes the duplicate empty-state create button', async () => {
    const wrapper = await mountView()

    expect(wrapper.findAll('[aria-label="新建周期"]')).toHaveLength(1)
    expect(wrapper.findAll('button').filter(button => button.text() === '新建周期')).toHaveLength(0)
  })

  it('renders the form validation relationships and the paged year panel', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    expect(wrapper.get('#cycle-year').text()).toContain('请选择年份')
    expect(wrapper.get('#cycle-year').text()).not.toContain('2026')
    await wrapper.get('#cycle-year').trigger('click')
    expect(wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button')).toHaveLength(20)
    await wrapper.get('#cycle-start').setValue('2026-01-01T10:00')
    await wrapper.get('#cycle-end').setValue('2026-01-01T09:00')
    expect(wrapper.get('#cycle-start').attributes('aria-describedby')).toBe('cycle-date-error')
    expect(wrapper.get('#cycle-end').attributes('aria-invalid')).toBe('true')
  })


  it('closes year and period pickers when clicking outside', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    await wrapper.get('#cycle-year').trigger('click')
    expect(wrapper.find('[aria-label="年份选择器"]').exists()).toBe(true)
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[aria-label="年份选择器"]').exists()).toBe(false)

    await wrapper.get('#cycle-type').trigger('click')
    expect(wrapper.find('[aria-label="周期类型选择器"]').exists()).toBe(true)
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[aria-label="周期类型选择器"]').exists()).toBe(false)
  })

  it('keeps picker open when clicking inside it', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"] .period-group-label').trigger('pointerdown')
    expect(wrapper.find('[aria-label="周期类型选择器"]').exists()).toBe(true)
  })

  it('keeps the cycle name and period controls aligned to the SnapSpec geometry', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')

    expect(wrapper.get('.cycle-info-period-row').classes()).toContain('cycle-info-period-row')
    expect(wrapper.get('#cycle-name').element.closest('.feishu-input-wrap')).not.toBeNull()
    expect(wrapper.get('#cycle-year').classes()).toContain('selector-control')
    expect(wrapper.get('#cycle-type').classes()).toContain('selector-control')
  })

  it('renders grouped period options and derives subtype dates', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-year').trigger('click')
    await wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button').find(item => item.text() === '2026')!.trigger('click')
    await wrapper.get('#cycle-type').trigger('click')
    expect(wrapper.findAll('.period-group-label').map(item => item.text())).toEqual(['年/半年度', '季度', '双月', '月度', '非标准周期'])
    expect(wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]')).toHaveLength(26)

    const quarterTwo = wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '第 2 季度')
    await quarterTwo!.trigger('click')
    expect((wrapper.get('#cycle-type').element as HTMLButtonElement).textContent).toContain('第 2 季度')
    expect((wrapper.get('#cycle-start').element as HTMLInputElement).value).toBe('2026-04-01 00:00')
    expect((wrapper.get('#cycle-end').element as HTMLInputElement).value).toBe('2026-06-30 23:59')
  })

  it('keeps the delete dialog keyboard-trapped and restores focus on close', async () => {
    const wrapper = await mountView()
    const deleteButton = wrapper.findAll('button').find(button => button.text() === '删除')
    await deleteButton!.trigger('click')
    await flushPromises()
    const dialog = document.body.querySelector('.performance-confirm-dialog')!
    expect(dialog.getAttribute('role')).toBe('alertdialog')
    expect(dialog.querySelector('.performance-confirm-dialog__title-content')?.textContent).toBe('确定要删除周期吗？')
    expect(dialog.querySelector('.performance-confirm-dialog__body')?.textContent).toBe('删除后，周期内的所有项目将同步删除，请谨慎操作。')
    expect(dialog.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect([...dialog.querySelectorAll('button')].map(button => button.textContent)).toEqual(['保留', '删除'])
    expect(mocks.remove).not.toHaveBeenCalled()
    ;(dialog.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click()
    await flushPromises()
    expect(document.body.querySelector('.performance-confirm-dialog')).toBeNull()
    expect(mocks.remove).not.toHaveBeenCalled()
  })

  it('only removes the selected cycle after confirmation', async () => {
    mocks.remove.mockResolvedValue(undefined)
    const wrapper = await mountView()
    await wrapper.findAll('button').find(button => button.text() === '删除')!.trigger('click')
    expect(mocks.remove).not.toHaveBeenCalled()
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(mocks.remove).toHaveBeenCalledOnce()
    expect(mocks.remove).toHaveBeenCalledWith(cycle.id)
    expect(document.body.querySelector('.performance-confirm-dialog')).toBeNull()
  })

  it('keeps the dialog open and reports a failed deletion', async () => {
    mocks.remove.mockRejectedValue({ response: { data: { detail: '删除失败' } } })
    const wrapper = await mountView()
    await wrapper.findAll('button').find(button => button.text() === '删除')!.trigger('click')
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(document.body.querySelector('.performance-confirm-dialog')).not.toBeNull()
    expect(wrapper.find('[role="alert"]').text()).toContain('删除失败')
  })
  it('keeps the desktop cycle workspace proportions and full detail surface', async () => {
    const wrapper = await mountView()
    wrapper.get('.cycle-list-panel')
    wrapper.get('.cycle-detail-panel')
    expect(wrapper.get('.detail-content').text()).toContain('基本信息')
    expect(wrapper.get('.project-tools .primary-button').text()).toContain('新建')
    wrapper.get('.project-table-wrap')
    wrapper.get('.project-table-wrap table')
    wrapper.get('.project-table-wrap .is-fixed-right')
  })

  it('includes the 360 delete policy in cycle create and edit payloads', async () => {
    mocks.create.mockResolvedValueOnce(cycle)
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-year').trigger('click')
    await wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button').find(item => item.text() === '2026')!.trigger('click')
    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '自定义')!.trigger('click')
    await wrapper.get('#cycle-name').setValue('可撤销周期')
    await wrapper.get('#cycle-start').setValue('2026-01-01T09:00')
    await wrapper.get('#cycle-end').setValue('2026-12-31T18:00')
    await selectEnabledTemplate(wrapper)
    await wrapper.get('.cycle-360-delete input[type="checkbox"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists() ? wrapper.get('[role="alert"]').text() : '').toBe('')
    expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ allow_delete_360: true }))
  })

  it('reads the 360 delete policy as disabled when legacy cycle data omits it', async () => {
    mocks.get.mockResolvedValueOnce({ ...cycle, template_ids: [101], allow_delete_360: undefined })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    await flushPromises()
    expect((wrapper.get('.cycle-360-delete input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
  })

  it('keeps the 360 delete policy disabled by default', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(false)
    await selectEnabledTemplate(wrapper)
    expect((wrapper.get('.cycle-360-delete input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
  })

  it('shows any selected evaluation 360 template and preserves settings when the last one is removed', async () => {
    mocks.templateList.mockResolvedValue([101, 102].map(template_id => ({ template_id, name: `模板${template_id}`, status: 'active' })))
    mocks.templateWorkflow.mockImplementation(async (id: number) => ({ nodes: [{ node_type: id === 101 ? 'reviewer_360_invite' : 'evaluation', node_role_code: 'assessment.reviewer_360', executor_types: [] }] }))
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101, 102], anonymous_360_config: { enable: true, anonymous_object: 'all', anonymous_low_limit: 5, reviewer_tag_visibility_mode: 'notVisible' }, invitation_out_of_range_tips_config: { enable: true, range_count: 9, tips: { 'zh-CN': ' 中文说明 ', 'en-US': 'draft' } } })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    const shell = wrapper.getComponent(PerformanceSelectShell)
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(true)
    expect(wrapper.get('.cycle-360-anonymous > p').text()).toContain('仅可见匿名结果')
    shell.vm.$emit('update:modelValue', ['101'])
    await flushPromises()
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ anonymous_360_config: { enable: true, anonymous_object: 'all', anonymous_low_limit: 5, reviewer_tag_visibility_mode: 'notVisible' }, invitation_out_of_range_tips_config: { enable: true, range_count: 9, tips: { 'zh-CN': '中文说明', 'en-US': 'draft' } } }))
    expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('languages')
    wrapper.unmount()
  })

  it('validates anonymous scope, preserves the last positive lower limit and trims the Chinese tip', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101] })
    mocks.update.mockResolvedValue(cycle)
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    await wrapper.get('.cycle-360-anonymous input[type="checkbox"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请选择 360° 评估内容的匿名范围')
    await wrapper.get('input[value="reviewee"]').setValue(true)
    await wrapper.get('[aria-label="启用匿名下限"]').trigger('click')
    const settings = wrapper.getComponent(PerformanceCycle360Settings)
    expect(settings.props('anonymous').anonymous_low_limit).toBe(3)
    settings.props('anonymous').anonymous_low_limit = 7
    await flushPromises()
    await wrapper.get('[aria-label="启用匿名下限"]').trigger('click')
    expect(settings.props('anonymous').anonymous_low_limit).toBe(0)
    await wrapper.get('[aria-label="启用匿名下限"]').trigger('click')
    expect(settings.props('anonymous').anonymous_low_limit).toBe(7)
    await wrapper.get('.cycle-360-invitation input[type="checkbox"]').setValue(true)
    await wrapper.get('textarea').setValue('   ')
    await wrapper.get('form').trigger('submit')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('中文提示内容须为 1–5000 字')
    await wrapper.get('textarea').setValue(' 合理安排评估时间 ')
    settings.props('invitation').range_count = 100
    expect(settings.vm.validate()).toBe('邀请提示数量须为 0–99 的整数')
    settings.props('invitation').range_count = 0
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ anonymous_360_config: expect.objectContaining({ enable: true, anonymous_object: 'reviewee', anonymous_low_limit: 7 }), invitation_out_of_range_tips_config: { enable: true, range_count: 0, tips: { 'zh-CN': '合理安排评估时间', 'en-US': '' } } }))
    wrapper.unmount()
  })

  it('opens and dismisses both 360 examples without submitting the cycle form', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101] })
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    try {
      expect(wrapper.findAll('.cycle-360-anonymous > p')).toHaveLength(1)
      expect(wrapper.get('.cycle-360-delete').text()).toContain('确认环节指定的上级')
      await wrapper.get('[aria-label="查看匿名评估示例"]').trigger('click')
      const dialog = () => Array.from(document.body.querySelectorAll('[role="dialog"]')).find(node => node.querySelector('.cycle-360-example-image'))
      expect(dialog()?.textContent).toContain('功能示例：360º 匿名评估')
      expect(dialog()?.querySelector('img')?.getAttribute('src')).toContain('360-anonymous-example.svg')
      dialog()?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await flushPromises()
      expect(dialog()).toBeUndefined()
      await wrapper.get('[aria-label="查看邀请提示示例"]').trigger('click')
      expect(dialog()?.textContent).toContain('“提示说明”将显示在图中蓝色提示区域')
      expect(dialog()?.querySelector('img')?.getAttribute('src')).toContain('360-invitation-example.svg')
      Array.from(dialog()!.querySelectorAll('button')).find(button => button.textContent === '知道了')!.click()
      await flushPromises()
      expect(dialog()).toBeUndefined()
      expect(mocks.update).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
    }
  })

  it('opens the three independent 360 tips without changing the selected option', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101] })
    const wrapper = await mountView('/performance/settings/cycles/1/edit', document.body)
    try {
      await wrapper.get('.cycle-360-anonymous input[type="checkbox"]').setValue(true)
      const settings = wrapper.getComponent(PerformanceCycle360Settings)
      const optionRows = settings.get('[aria-label="是否显示匿名评估人的描述信息"]').findAll('.performance-radio-entry')
      expect(optionRows.map(row => row.findAll('.performance-info-popover__anchor').length)).toEqual([1, 1])
      const tooltip = () => document.body.querySelector('.performance-info-popover[role="tooltip"]')
      const limit = settings.get('[aria-label="匿名下限说明"]')
      await limit.trigger('mouseenter')
      await vi.waitFor(() => expect(tooltip()?.textContent).toContain('例如匿名下限为 3 时'))
      await limit.trigger('mouseleave')
      for (const [title, image] of [
        ['显示匿名 360 评估人的描述信息（示例）', '360-description-shown.svg'],
        ['隐藏匿名 360 评估人的描述信息（示例）', '360-description-hidden.svg'],
      ]) {
        const anchor = settings.get(`[aria-label="${title}"]`)
        await anchor.trigger('focusin')
        await vi.waitFor(() => expect(tooltip()?.querySelector('img')?.getAttribute('src')).toContain(image))
        expect(tooltip()?.textContent).toContain(title)
        await anchor.trigger('click')
        expect(settings.props('anonymous').reviewer_tag_visibility_mode).toBe('visibleOverLowLimit')
        await anchor.trigger('focusout')
        expect(tooltip()).toBeNull()
      }
      await settings.get('input[value="notVisible"]').setValue(true)
      expect(settings.props('anonymous').reviewer_tag_visibility_mode).toBe('notVisible')
    } finally {
      wrapper.unmount()
    }
  })

  it('blocks saving on workflow failure and retries without discarding the stored configuration', async () => {
    mocks.get.mockResolvedValue({ ...cycle, template_ids: [101] })
    mocks.templateWorkflow.mockRejectedValueOnce(new Error('offline'))
    const wrapper = await mountView('/performance/settings/cycles/1/edit')
    expect(wrapper.get('.cycle-save-button').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(mocks.update).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('所选模板的评估流程加载失败')
    await wrapper.get('#evaluation-settings button.outline-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.cycle-save-button').attributes('disabled')).toBeUndefined()
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(true)
    wrapper.unmount()
  })

  it('ignores stale template workflows and recognizes legacy executor types only for evaluation nodes', async () => {
    let resolveFirst!: (value: unknown) => void
    mocks.templateWorkflow.mockImplementation((id: number) => id === 101 ? new Promise(resolve => { resolveFirst = resolve }) : Promise.resolve({ nodes: [{ node_type: 'evaluation', executor_types: ['REVIEWER_360'] }] }))
    mocks.templateList.mockResolvedValue([101, 102].map(template_id => ({ template_id, name: `模板${template_id}`, status: 'active' })))
    const wrapper = await mountView('/performance/settings/cycles/new')
    const shell = wrapper.getComponent(PerformanceSelectShell)
    shell.vm.$emit('update:modelValue', ['101'])
    await flushPromises()
    expect(wrapper.get('.cycle-save-button').attributes('disabled')).toBeDefined()
    shell.vm.$emit('update:modelValue', ['102'])
    await flushPromises()
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(true)
    resolveFirst({ nodes: [] })
    await flushPromises()
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(true)
    shell.vm.$emit('update:modelValue', [])
    await flushPromises()
    expect(wrapper.findComponent(PerformanceCycle360Settings).exists()).toBe(false)
    wrapper.unmount()
  })

  it('opens the leaver calendar, shows both help triggers and preserves the create payload', async () => {
    mocks.create.mockResolvedValueOnce(cycle)
    const wrapper = await mountView('/performance/settings/cycles/new', document.body)
    await wrapper.get('#cycle-year').trigger('click')
    await wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button').find(item => item.text() === '2026')!.trigger('click')
    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '自定义')!.trigger('click')
    await wrapper.get('#cycle-name').setValue('  新周期  ')
    await wrapper.get('#cycle-start').setValue('2026-01-01T09:00')
    await wrapper.get('#cycle-end').setValue('2026-12-31T18:00')
    await selectEnabledTemplate(wrapper)
    const leavers = wrapper.get('#leaver-settings')
    expect(leavers.find('#leaver-start').exists()).toBe(false)
    await leavers.get('#leaver-enabled').trigger('click')
    expect(leavers.text()).toContain('在本周期锁定的人员和部门信息中')
    expect(leavers.text()).toContain('本周期备份的人员数据中')
    await leavers.get('.performance-date-range-picker__control').trigger('click')
    expect(document.querySelectorAll('[aria-label="离职日期范围日期面板"] .performance-date-range-picker__month')).toHaveLength(2)
    await leavers.get('#leaver-start').trigger('keydown', { key: 'Escape' })
    expect(document.querySelector('[aria-label="离职日期范围日期面板"]')).toBeNull()
    await wrapper.get('form').trigger('submit')
    expect(mocks.create).not.toHaveBeenCalled()
    expect(leavers.get('#leaver-start-error').text()).toContain('为必填')
    expect(leavers.get('#leaver-end-error').text()).toContain('为必填')
    await leavers.get('#leaver-start').setValue('2026/01/01')
    await leavers.get('#leaver-end').setValue('2026/12/31')
    const modes = leavers.get('.performance-radio-group--vertical')
    const helpIcons = modes.findAll('.performance-info-popover__anchor')
    expect(helpIcons).toHaveLength(2)
    vi.useFakeTimers()
    try {
      for (const [index, text] of ['按所在项目流程生成评估任务', '可配置以离职原因或自定义离职人群'].entries()) {
        const icon = helpIcons[index]
        await icon.trigger('mouseenter')
        await vi.advanceTimersByTimeAsync(150)
        const tooltip = document.getElementById(icon.attributes('aria-describedby') || '')
        expect(tooltip?.textContent).toContain(text)
        expect(tooltip?.style.width).toBe(index === 0 ? 'var(--performance-cycle-leaver-popover-width)' : 'var(--performance-popover-width)')
        const chart = tooltip?.querySelector('img')
        if (index === 1) {
          expect(tooltip?.querySelector('.performance-info-popover__image-caption')?.textContent).toContain('报表示例如图：')
          expect(tooltip?.style.getPropertyValue('--performance-popover-padding-x')).toBe('')
          expect(chart?.getAttribute('src')).toContain('cycle-leaver-report-example.png')
          expect(chart?.alt).toContain('人数占比')
        } else {
          expect(chart).toBeNull()
        }
        await icon.trigger('mouseleave')
      }
    } finally {
      vi.useRealTimers()
    }
    expect((modes.get('input[value="CREATE_TASK"]').element as HTMLInputElement).checked).toBe(true)
    await modes.get('input[value="REPORT_ONLY"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mocks.create).toHaveBeenCalledOnce()
    expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({
      name: '新周期',
      leaver_enabled: true,
      leaver_start_date: '2026-01-01',
      leaver_end_date: '2026-12-31',
      leaver_participation_mode: 'REPORT_ONLY',
    }))
    expect(wrapper.findAll('[role="status"]').some(item => item.text().includes('周期已保存'))).toBe(true)
    wrapper.unmount()
  })
  it('prevents submission when the leaver date range is invalid', async () => {
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '自定义')!.trigger('click')
    await wrapper.get('#cycle-name').setValue('新周期')
    await wrapper.get('#cycle-start').setValue('2026-01-01T09:00')
    await wrapper.get('#cycle-end').setValue('2026-12-31T18:00')
    await wrapper.get('#leaver-enabled').trigger('click')
    await wrapper.get('#leaver-start').setValue('2026/02/01')
    await wrapper.get('#leaver-end').setValue('2026/01/01')
    await wrapper.get('form').trigger('submit')

    expect(mocks.create).not.toHaveBeenCalled()
    expect(wrapper.get('#leaver-date-error').text()).toContain('日期范围不合法')
    expect((wrapper.get('#leaver-start').element as HTMLInputElement).value).toBe('2026/02/01')

    await wrapper.get('#leaver-end').setValue('2026/02/30')
    await wrapper.get('form').trigger('submit')
    expect(mocks.create).not.toHaveBeenCalled()
    expect(wrapper.get('#leaver-end-error').text()).toContain('格式不正确')
    expect(wrapper.find('#leaver-date-error').exists()).toBe(false)
  })

  it('converts Beijing local times before creating a cycle', async () => {
    mocks.create.mockResolvedValueOnce(cycle)
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-year').trigger('click')
    await wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button').find(item => item.text() === '2026')!.trigger('click')
    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '自定义')!.trigger('click')
    await wrapper.get('#cycle-name').setValue('新周期')
    await wrapper.get('#cycle-start').setValue('2026-01-01T09:00')
    await wrapper.get('#cycle-end').setValue('2026-12-31T18:00')
    await selectEnabledTemplate(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({
      start_at: '2026-01-01T01:00:00.000Z',
      end_at: '2026-12-31T10:00:00.000Z',
    }))
  })

  it('keeps form input after a save failure', async () => {
    mocks.create.mockRejectedValueOnce({ response: { data: { detail: '保存失败' } } })
    const wrapper = await mountView('/performance/settings/cycles/new')
    await wrapper.get('#cycle-year').trigger('click')
    await wrapper.get('[aria-label="年份选择器"]').findAll('.year-options button').find(item => item.text() === '2026')!.trigger('click')
    await wrapper.get('#cycle-type').trigger('click')
    await wrapper.get('[aria-label="周期类型选择器"]').findAll('[role="option"]').find(item => item.text() === '自定义')!.trigger('click')
    await wrapper.get('#cycle-name').setValue('保留的周期')
    await wrapper.get('#cycle-start').setValue('2026-01-01T09:00')
    await wrapper.get('#cycle-end').setValue('2026-12-31T18:00')
    await selectEnabledTemplate(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect((wrapper.get('#cycle-name').element as HTMLInputElement).value).toBe('保留的周期')
    expect(wrapper.get('[role="alert"]').text()).toContain('保存失败')
    expect(wrapper.get('button.primary-button').text()).toBe('保存')
  })
  it('shows a retryable error when loading fails', async () => {
    mocks.list.mockRejectedValue({ response: { data: { detail: '加载失败' } } })
    const wrapper = await mountView()
    expect(wrapper.get('[role="alert"]').text()).toContain('加载失败')
    expect(wrapper.get('[role="alert"] button').text()).toBe('重试')
  })
})

