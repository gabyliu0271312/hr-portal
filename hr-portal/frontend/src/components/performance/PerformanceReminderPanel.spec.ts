import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PerformanceReminderPanel from './PerformanceReminderPanel.vue'
import PerformanceTaskOverlay from './PerformanceTaskOverlay.vue'
import PerformanceExportButton from './PerformanceExportButton.vue'
import PerformanceColumnVisibilityDrawer from './PerformanceColumnVisibilityDrawer.vue'
import { reminderCellValue, type ReminderListResult } from './performanceReminder'
import type { ProjectManagementReminderPerson } from '@/api/performance'

vi.mock('@/api/client', () => ({ randomId: () => crypto.randomUUID(), getToken: () => null, api: { get: vi.fn().mockRejectedValue(new Error('Unexpected network request')), post: vi.fn().mockRejectedValue(new Error('Unexpected network request')) } }))
enableAutoUnmount(afterEach)
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.innerHTML = ''; document.body.style.overflow = '' })

const result = (): ReminderListResult => ({
  items: [{ task_id: 11, aggregate_task_id: 11, project_id: 3, employee_no: 'E001', display_name: '张三', job_family: '产品', job_category: '策划', job_sequence: '产品-策划', position_level: 'P6', hire_date: '2020-01-01', department: '产品中心', employee_type: '正式员工', employment_status: '在职', status: 'pending', due_at: '2026-09-30T00:00:00Z' }],
  selectableCount: 1,
  total: 1,
  columns: [
    { key: 'display_name', label: '被评估人', locked: true, visibleByDefault: true },
    { key: 'status', label: '状态', visibleByDefault: true },
  ],
  capabilities: { canRemind: true, canAuthorize: false, canTransfer: false, canExport: false },
})

const context = { projectId: 3, cycleId: 1, nodeId: 'evaluation-1', nodeType: 'evaluation', reviewType: 'leader_review', title: '上级评估', sectionTitle: '未完成的被评估人' }

describe('PerformanceReminderPanel', () => {
  it('keeps employee-scoped reminder APIs out of the batch workspace', async () => {
    const source = (await import('./PerformanceReminderPanel.vue?raw')).default
    expect(source).not.toContain("'member-remind'")
    expect(source).not.toContain('memberReminderTasks(')
    expect(source).not.toContain('memberRemindBatch(')
  })
  it('uses the shared toolbar, renders configured columns, and selects task rows', async () => {
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider } })
    await flushPromises()

    expect(wrapper.find('.performance-task-header').exists()).toBe(false)
    expect(wrapper.find('.card-sticky-mask').exists()).toBe(true)
    expect(wrapper.find('.performance-reminder-card__toolbar').exists()).toBe(true)
    expect(wrapper.find('.performance-reminder-card').attributes('style') || '').not.toContain('--performance-table-container-padding')
    const overlaySource = (await import('./PerformanceTaskOverlay.vue?raw')).default
    const reminderPageSource = (await import('../../views/performance/ProjectManagementReminder.vue?raw')).default
    expect(overlaySource).toMatch(/\.performance-task-overlay__body\s*\{[^}]*position:\s*relative;[^}]*z-index:\s*0;/)
    expect(reminderPageSource).toMatch(/\.project-reminder-page__body\s*\{[^}]*position:\s*relative;[^}]*z-index:\s*0;/)
    expect(wrapper.find('.performance-search-input input').attributes('placeholder')).toBe('搜索成员')
    expect(wrapper.findAll('.ui-table thead th').map(cell => cell.text().trim())).toEqual(['', '被评估人', '状态'])

    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    expect(wrapper.find('.selection-bar').text()).toContain('已选择 1 条')
    expect(wrapper.find('.selection-bar .performance-button--primary').attributes('disabled')).toBeUndefined()
    expect(provider).toHaveBeenCalledWith(expect.objectContaining({ context, page: 1, pageSize: 50 }))
  })

  it('blocks ineligible rows and confirms only eligible members before batch opening', async () => {
    const api = await import('@/api/performance')
    const people = vi.spyOn(api.projectManagementApi, 'openingPeople').mockResolvedValue({
      items: [
        { employee_no: 'E001', display_name: '张三', project_id: 3, project_name: '项目甲', can_open: true, unavailable_reason: null },
        { employee_no: 'E002', display_name: '李四', project_id: 3, project_name: '项目甲', can_open: false, unavailable_reason: 'MANUAL_OPENING_DISABLED' },
      ], total: 2, page: 1, page_size: 50,
    })
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockResolvedValue({ accepted_employee_nos: ['E001'], skipped_employee_nos: [], skipped_reasons: {}, notification_status: 'pending_integration' })
    const wrapper = mount(PerformanceReminderPanel, { attachTo: document.body, props: { context, mode: 'open-result' } })
    await flushPromises()
    const boxes = wrapper.findAll('tbody input[type="checkbox"]')
    expect(boxes[1].attributes('disabled')).toBeDefined()
    await wrapper.find('thead input[type="checkbox"]').setValue(true)
    expect(wrapper.text()).toContain('已选择 1 条')
    expect(wrapper.get('.selection-bar .performance-button--primary').text()).toBe('开通结果')
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    expect(opening).not.toHaveBeenCalled()
    expect(document.body.querySelector('.performance-confirm-dialog__title-content')?.textContent).toBe('确定开通所选成员的绩效结果吗？')
    expect(document.body.querySelector('.performance-confirm-dialog__body')?.textContent).toContain('有1名被评估人会立即收到结果开通的通知')
    expect(document.body.querySelector('[data-icon="InfoFilled"]')).not.toBeNull()
    expect(document.body.querySelector('.performance-confirm-dialog--primary')).not.toBeNull()
    ;(document.body.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click()
    await flushPromises()
    expect(opening).not.toHaveBeenCalled()
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
    expect((wrapper.find('tbody input[type="checkbox"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.text()).toContain('已选择 1 条')
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    ;(document.body.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(opening).toHaveBeenCalledWith(1, ['E001'])
    expect(wrapper.text()).toContain('实际开通 1 人，跳过 0 人')
    expect(people).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('results-opened')).toBeUndefined()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
    people.mockRestore()
    opening.mockRestore()
  })

  it('renders dynamic opening ratings and profile defaults, sorts and exports labels, and allows hidden columns', async () => {
    const api = await import('@/api/performance')
    vi.spyOn(api.projectManagementApi, 'openingPeople').mockResolvedValue({
      rating_columns: [{ key: 'rating:final', label: '综合绩效评级' }, { key: 'rating:values', label: '价值观评级' }],
      items: [
        { employee_no: 'E001', display_name: '张三', project_id: 3, project_name: '项目甲', can_open: true, unavailable_reason: null, ratings: { 'rating:final': { label: 'B', color: 'green', foreground: '#123456' } }, completion: '75%', direct_supervisor: '王主管', hrbp: '赵HR', job_sequence: '产品', hire_date: '2020-01-01', department: '产品中心', organization_path: '公司/产品中心', previous_position_level: 'P5', employee_type: '正式员工' },
        { employee_no: 'E002', display_name: '李四', project_id: 3, project_name: '项目乙', can_open: true, unavailable_reason: null, ratings: { 'rating:final': { label: 'A', color: 'blue' } }, completion: '100%' },
      ], total: 2, page: 1, page_size: 50,
    })
    const wrapper = mount(PerformanceReminderPanel, { attachTo: document.body, props: { context, mode: 'open-result' } })
    await flushPromises()
    const headers = () => wrapper.findAll('thead th').map(cell => cell.text().trim())
    expect(headers()).toEqual(['', '姓名', '综合绩效评级', '价值观评级', '360° 评估率', '直属上级', 'HRBP', '序列', '入职日期', '所属部门'])
    expect(wrapper.get('.performance-table-summary__columns').text()).toContain('4 列被隐藏')
    const firstCells = wrapper.findAll('tbody tr')[0].findAll('td')
    expect(firstCells[2].get('.performance-rating-tag').text()).toBe('B')
    expect(firstCells[2].get('.performance-rating-tag').attributes('style')).toContain('color: rgb(18, 52, 86)')
    expect(firstCells[3].text()).toBe('--')
    expect(firstCells[4].text()).toBe('75%')
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('sort-change', { key: 'rating:final', order: 'asc' })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')[0].text()).toContain('李四')
    const exported = await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(exported[0]).toEqual(headers().slice(1))
    expect(exported[1].slice(0, 4)).toEqual(['张三', 'B', '--', '75%'])
    expect(exported[1]).toContain('产品中心')
    await wrapper.get('.performance-table-summary__columns').trigger('click')
    await flushPromises()
    const drawer = wrapper.getComponent(PerformanceColumnVisibilityDrawer)
    expect(drawer.props('modelValue')).toBe(true)
    const option = Array.from(document.querySelectorAll('.column-option')).find(label => label.textContent?.trim() === '部门全路径')!
    const checkbox = option.querySelector<HTMLInputElement>('input')!
    expect(checkbox.checked).toBe(false)
    checkbox.click()
    document.querySelector<HTMLButtonElement>('.performance-drawer-footer__confirm')!.click()
    await flushPromises()
    expect(drawer.props('modelValue')).toBe(false)
    expect(headers()).toContain('部门全路径')
    expect(wrapper.text()).toContain('公司/产品中心')
    const withPath = await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(withPath[0].at(-1)).toBe('部门全路径')
    expect(withPath[1].at(-1)).toBe('公司/产品中心')
    await wrapper.get('.performance-table-summary__columns').trigger('click')
    await flushPromises()
    const ratingOption = Array.from(document.querySelectorAll('.column-option')).find(label => label.textContent?.trim() === '综合绩效评级')!
    ratingOption.querySelector<HTMLInputElement>('input')!.click()
    document.querySelector<HTMLButtonElement>('.performance-drawer-footer__confirm')!.click()
    await flushPromises()
    expect(headers()).not.toContain('综合绩效评级')
    expect((await wrapper.getComponent(PerformanceExportButton).props('loadRows')())[0]).not.toContain('综合绩效评级')
  })

  it('does not offer masked profile fields or their derived opening columns in the drawer', async () => {
    const api = await import('@/api/performance')
    vi.spyOn(api.projectManagementApi, 'openingPeople').mockResolvedValue({
      items: [{ employee_no: 'E001', display_name: '张三', project_id: 3, project_name: '项目甲', can_open: true, unavailable_reason: null, visible_profile_fields: ['hire_date'] }],
      total: 1, page: 1, page_size: 50,
    })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    expect(wrapper.findAll('thead th').map(cell => cell.text().trim())).toEqual(['', '姓名', '360° 评估率', 'HRBP', '入职日期'])
    const drawer = wrapper.getComponent(PerformanceColumnVisibilityDrawer)
    expect(drawer.props('columns').map((column: { key: string }) => column.key)).toEqual(['display_name', 'completion', 'hrbp', 'hire_date', 'project_name'])
    await wrapper.get('.performance-table-summary__columns').trigger('click')
    await flushPromises()
    expect(document.querySelector('.column-drawer__available')?.textContent).not.toMatch(/所属部门|部门全路径|上期岗级|人员类型|直属上级|序列/)
  })

  it('preserves opening selection and confirmation after a failed POST', async () => {
    const api = await import('@/api/performance')
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockRejectedValue(new Error('failed'))
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening).toHaveBeenCalledWith(1, ['E001'])
    expect(wrapper.text()).toContain('结果开通失败，请稍后重试')
    expect(wrapper.text()).toContain('已选择 1 条')
    expect(document.querySelector('[role="alertdialog"]')).not.toBeNull()
    expect(wrapper.emitted('results-opened')).toBeUndefined()
    expect(provider).toHaveBeenCalledTimes(1)
  })

  it('does not refresh or emit opened results when every member is skipped', async () => {
    const api = await import('@/api/performance')
    vi.spyOn(api.projectManagementApi, 'openResults').mockResolvedValue({ accepted_employee_nos: [], skipped_employee_nos: ['E001'], skipped_reasons: {}, notification_status: 'pending_integration' })
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(wrapper.emitted('results-opened')).toBeUndefined()
    expect(provider).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('实际开通 0 人，跳过 1 人')
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual(['11'])
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeUndefined()
  })

  it.each([
    { reason: 'ORG_MANUAL_OPENING_DISABLED', enabled: undefined },
    { reason: 'RESULT_NOT_READY', enabled: false },
  ])('explains an organization shutdown after a stale selection ($reason)', async ({ reason, enabled }) => {
    const api = await import('@/api/performance')
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockResolvedValue({
      accepted_employee_nos: [], skipped_employee_nos: ['E001'], skipped_reasons: { E001: reason }, notification_status: 'pending_integration', manual_opening_enabled: enabled,
    })
    const people = vi.spyOn(api.projectManagementApi, 'openingPeople')
    const person = { employee_no: 'E001', display_name: '张三', project_id: 3, project_name: '项目甲' }
    people.mockResolvedValueOnce({ items: [{ ...person, can_open: true, unavailable_reason: null }], total: 1, page: 1, page_size: 50 })
    people.mockResolvedValue({ items: [{ ...person, can_open: false, unavailable_reason: reason }], total: 1, page: 1, page_size: 50, manual_opening_enabled: enabled })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    await wrapper.get('tbody input[type="checkbox"]').setValue(true)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()

    expect(opening).toHaveBeenCalledWith(1, ['E001'])
    expect(people).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('本组织已不允许手动开通绩效结果')
    expect(wrapper.get('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(document.querySelector('[role="alertdialog"]')).toBeNull()
    expect(wrapper.emitted('results-opened')).toBeUndefined()
    expect(wrapper.emitted('opening-policy-disabled')).toHaveLength(1)
  })

  it('clears off-page opening selections when the next page independently reports shutdown', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const person = { employee_no: 'E001', display_name: '第一页成员', project_id: 3, project_name: '项目甲' }
    const people = vi.spyOn(projectManagementApi, 'openingPeople')
      .mockResolvedValueOnce({ manual_opening_enabled: true, items: [{ ...person, can_open: true, unavailable_reason: null }], total: 51, page: 1, page_size: 50 })
      .mockResolvedValueOnce({ manual_opening_enabled: false, items: [{ ...person, employee_no: 'E051', display_name: '第二页成员', can_open: false, unavailable_reason: 'RESULT_NOT_READY' }], total: 51, page: 2, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', selectAllAvailable: false } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    await wrapper.get('tbody input[type="checkbox"]').setValue(true)
    expect(table.props('selectedKeys')).toEqual(['E001'])
    table.vm.$emit('page-change', 2)
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, '', 2, 50)
    expect(wrapper.text()).toContain('第二页成员')
    expect(table.props('selectedKeys')).toEqual([])
    expect(table.props('selectionDisabled')).toBe(true)
    expect(wrapper.emitted('opening-policy-disabled')).toHaveLength(1)
  })

  it('does not reuse earlier eligible rows when shutdown is learned during auto-selection', async () => {
    const first = result()
    const provider = vi.fn()
      .mockResolvedValueOnce({ ...first, total: 101, manualOpeningEnabled: true })
      .mockResolvedValueOnce({ ...first, total: 101, items: [], manualOpeningEnabled: false })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    expect(provider).toHaveBeenCalledTimes(2)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(wrapper.get('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('本组织已不允许手动开通绩效结果')
  })

  it('keeps the list mounted, clears selection and prevents reopening accepted members without reloading', async () => {
    const api = await import('@/api/performance')
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockResolvedValue({ accepted_employee_nos: ['E001'], skipped_employee_nos: [], skipped_reasons: {}, notification_status: 'pending_integration' })
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(wrapper.emitted('results-opened')).toBeUndefined()
    expect(provider).toHaveBeenCalledTimes(1)
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('张三')
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('page-change', 1)
    await flushPromises()
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    table.vm.$emit('update:selectedKeys', ['11'])
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening).toHaveBeenCalledTimes(1)
    expect(document.body.style.overflow).toBe('')
  })

  it('lists all unopened members while automatically selecting only eligible members', async () => {
    const api = await import('@/api/performance')
    const people = vi.spyOn(api.projectManagementApi, 'openingPeople').mockResolvedValue({ items: [
      { employee_no: 'E001', display_name: '可开通成员', project_id: 3, project_name: '项目甲', can_open: true, unavailable_reason: null },
      { employee_no: 'E002', display_name: '未就绪成员', project_id: 3, project_name: '项目甲', can_open: false, unavailable_reason: 'RESULT_NOT_READY' },
      { employee_no: 'E003', display_name: '不合格成员', project_id: 3, project_name: '项目甲', can_open: false, unavailable_reason: 'EMPLOYEE_INACTIVE' },
    ], total: 3, page: 1, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.text()).toContain('未就绪成员')
    expect(wrapper.text()).toContain('不合格成员')
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual(['E001'])
    expect(wrapper.findAll('tbody input[type="checkbox"]').map(box => (box.element as HTMLInputElement).disabled)).toEqual([false, true, true])
    expect(people).toHaveBeenCalledTimes(1)
  })

  it('keeps all 101 eligible selections across pages and submits every cached employee rather than the visible page', async () => {
    const api = await import('@/api/performance')
    const all = Array.from({ length: 102 }, (_, index) => ({ ...result().items[0], task_id: index + 1, employee_no: `E${index + 1}`, display_name: `员工${index + 1}`, selectable: index !== 101 }))
    const provider = vi.fn().mockImplementation(async query => ({ ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: all.length, selectableCount: all.filter(item => item.selectable !== false).length }))
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockImplementation(async (_cycleId, employees) => ({ accepted_employee_nos: employees, skipped_employee_nos: [], skipped_reasons: {}, notification_status: 'pending_integration' }))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    expect(table.props('selectedKeys')).toHaveLength(101)
    table.vm.$emit('page-change', 3)
    await flushPromises()
    expect(table.props('selectedKeys')).toHaveLength(101)
    expect(wrapper.text()).toContain('员工101')
    expect(wrapper.findAll('tbody input[type="checkbox"]')[1].attributes('disabled')).toBeDefined()
    table.vm.$emit('page-size-change', 100)
    await flushPromises()
    expect(table.props('selectedKeys')).toHaveLength(101)
    const callsBeforeOpening = provider.mock.calls.length
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    expect(document.querySelector('.performance-confirm-dialog__body')?.textContent).toContain('有101名被评估人')
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening).toHaveBeenCalledWith(1, all.slice(0, 101).map(row => row.employee_no))
    expect(provider).toHaveBeenCalledTimes(callsBeforeOpening)
    expect(table.props('selectedKeys')).toEqual([])
    expect(wrapper.findAll('tbody tr')).toHaveLength(100)
    expect(wrapper.emitted('results-opened')).toBeUndefined()
  })

  it.each([false, true])('opens 501 cached employees in bounded batches and handles partial failure=%s without resending accepted employees', async partialFailure => {
    const api = await import('@/api/performance')
    const all = Array.from({ length: 501 }, (_, index) => ({ ...result().items[0], task_id: index + 1, employee_no: `E${index + 1}` }))
    const provider = vi.fn().mockImplementation(async query => ({ ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: all.length, selectableCount: all.filter(item => item.selectable !== false).length }))
    const response = (employees: string[]) => ({ accepted_employee_nos: employees, skipped_employee_nos: [], skipped_reasons: {}, notification_status: 'pending_integration' as const })
    const opening = vi.spyOn(api.projectManagementApi, 'openResults').mockImplementation(async (_cycleId, employees) => response(employees))
    if (partialFailure) opening.mockResolvedValueOnce(response(all.slice(0, 500).map(row => row.employee_no))).mockRejectedValueOnce(new Error('unconfirmed'))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    expect(table.props('selectedKeys')).toHaveLength(501)
    const callsBeforeOpening = provider.mock.calls.length
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(opening.mock.calls.map(call => call[1].length)).toEqual([500, 1])
    expect(opening.mock.calls[1][1]).toEqual(['E501'])
    expect(table.props('selectedKeys')).toEqual(partialFailure ? ['501'] : [])
    expect(wrapper.findAll('tbody tr')).toHaveLength(50)
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    if (partialFailure) {
      expect(wrapper.text()).toContain('实际开通 500 人')
      expect(wrapper.text()).toContain('其余结果开通失败')
      expect(document.querySelector('[role="alertdialog"]')).not.toBeNull()
      document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
      await flushPromises()
      expect(opening.mock.calls[2][1]).toEqual(['E501'])
      expect(opening.mock.calls.filter(call => call[1].includes('E1'))).toHaveLength(1)
      expect(table.props('selectedKeys')).toEqual([])
    }
    expect(provider).toHaveBeenCalledTimes(callsBeforeOpening)
    expect(wrapper.emitted('results-opened')).toBeUndefined()
  })

  it('keeps cross-page selections and does not submit when collecting a later page fails', async () => {
    const api = await import('@/api/performance')
    const opening = vi.spyOn(api.projectManagementApi, 'openResults')
    const provider = vi.fn().mockResolvedValueOnce({ ...result(), total: 101 }).mockRejectedValueOnce(new Error('failed page'))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result', provider } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('人员加载失败')
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(opening).not.toHaveBeenCalled()
  })

  it('shows the opening-specific empty state', async () => {
    const api = await import('@/api/performance')
    vi.spyOn(api.projectManagementApi, 'openingPeople').mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    expect(wrapper.text()).toContain('暂无未开通绩效结果的人员')
    expect(wrapper.text()).not.toContain('暂无未完成的被评估人')
  })

  it.each(['initial', 'page'] as const)('reads HTTP 403 for %s opening loads without offering retry', async phase => {
    const api = await import('@/api/performance')
    const people = vi.spyOn(api.projectManagementApi, 'openingPeople')
    const denied = { response: { status: 403, data: { detail: { code: 'CLIENT_REWRITTEN' } } } }
    if (phase === 'page') people.mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 50 })
    people.mockRejectedValue(denied)
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    if (phase === 'page') {
      wrapper.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('page-change', 2)
      await flushPromises()
    }
    expect(wrapper.get('[role="alert"]').text()).toBe('无开通绩效结果权限')
    expect(wrapper.find('.table-state--error button').exists()).toBe(false)
  })

  it('allows retry for non-403 opening load errors', async () => {
    const api = await import('@/api/performance')
    const people = vi.spyOn(api.projectManagementApi, 'openingPeople').mockRejectedValueOnce({ response: { status: 500, data: { detail: { code: 'PERMISSION_DENIED' } } } }).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'open-result' } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('人员加载失败')
    await wrapper.get('.table-state--error button').trigger('click')
    await flushPromises()
    expect(people).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('暂无未开通绩效结果的人员')
  })

  it('renders preview providers without selection or action controls', async () => {
    const provider = vi.fn().mockResolvedValue({
      ...result(),
      columns: [
        { key: 'display_name', label: '姓名', locked: true, visibleByDefault: true },
        { key: 'standard_position', label: '标准职位', visibleByDefault: true },
      ],
      items: [{ ...result().items[0], standard_position: '软件工程师', selectable: false }],
      capabilities: { canRemind: false, canAuthorize: false, canTransfer: false, canExport: false },
    })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'preview' } })
    await flushPromises()
    expect(wrapper.find('.selection-cell').exists()).toBe(false)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    expect(wrapper.find('.performance-export-button').exists()).toBe(true)
    expect(wrapper.get('.performance-export-button').attributes('disabled')).toBeDefined()
    expect(wrapper.find('.performance-reminder-panel__heading').exists()).toBe(false)
    expect(wrapper.get('.search-input').attributes('style')).toContain('var(--search-input-width)')
    expect(wrapper.findAll('thead th').map(cell => cell.text())).toEqual(['姓名', '标准职位'])
  })

  it('searches opening candidates outside the current page without granting eligibility', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const people = Array.from({ length: 54 }, (_, index) => ({ employee_no: `E${index}`, display_name: `员工${index}`, project_id: 3, project_name: '项目甲', can_open: index !== 53, unavailable_reason: index === 53 ? 'MANUAL_OPENING_DISABLED' : null }))
    const target = people.at(-1)!
    const openingPeople = vi.spyOn(projectManagementApi, 'openingPeople').mockImplementation(async (_cycle, keyword = '', page = 1, size = 50, employeeNo) => {
      const matched = people.filter(row => (!employeeNo || row.employee_no === employeeNo) && (!keyword || row.employee_no.includes(keyword) || row.display_name.includes(keyword)))
      return { items: matched.slice((page - 1) * size, page * size), total: matched.length, page, page_size: size }
    })
    const wrapper = mount(PerformanceReminderPanel, { attachTo: document.body, props: { context, mode: 'open-result' } })
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    expect(table.props('rows')).not.toContainEqual(expect.objectContaining({ employee_no: target.employee_no }))
    const input = wrapper.get('input[role="combobox"][aria-label="搜索成员"]')
    await input.trigger('focus')
    expect(document.body.querySelector('[role="listbox"][aria-label="搜索成员选项"]')).toBeNull()
    await input.setValue(target.employee_no)
    await vi.waitFor(() => expect(document.body.querySelector('[role="option"]')?.textContent).toContain(target.display_name))
    expect(openingPeople).toHaveBeenLastCalledWith(1, target.employee_no, 1, 50)
    expect(table.props('total')).toBe(54)
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(openingPeople).toHaveBeenLastCalledWith(1, '', 1, 50, target.employee_no)
    expect(table.props('total')).toBe(1)
    expect(table.props('selectedKeys')).toEqual([])
    expect(wrapper.get('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(openingPeople).toHaveBeenLastCalledWith(1, '', 1, 100, target.employee_no)
    await wrapper.get('[aria-label="搜索成员清空已选"]').trigger('click')
    await flushPromises()
    expect(table.props('total')).toBe(54)
    expect(table.props('selectedKeys')).toHaveLength(53)
  })

  it('searches and exports preview members by exact employee number', async () => {
    const provider = vi.fn().mockImplementation(async query => {
      const items = ['E1', 'E10'].map((employeeNo, index) => ({ ...result().items[0], employee_no: employeeNo, task_id: index + 1, display_name: '同名员工' }))
        .filter(item => !query.employeeNo || item.employee_no === query.employeeNo)
      return { ...result(), items, total: items.length, capabilities: { ...result().capabilities, canExport: true } }
    })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'preview' } })
    await flushPromises()
    const toolbar = wrapper.getComponent({ name: 'PerformanceListToolbar' })
    expect(await toolbar.props('memberSearch')('同名员工')).toHaveLength(2)
    expect(provider).toHaveBeenLastCalledWith(expect.objectContaining({ keyword: '同名员工', page: 1, pageSize: 50 }))
    toolbar.vm.$emit('update:employeeNo', 'E1')
    await flushPromises()
    const exported = await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(exported).toHaveLength(2)
    expect(provider).toHaveBeenLastCalledWith(expect.objectContaining({ keyword: '', employeeNo: 'E1', page: 1, pageSize: 100 }))
  })

  it('exports all matching pages and visible columns', async () => {
    const provider = vi.fn().mockImplementation(async query => {
      const all = Array.from({ length: 101 }, (_, index) => ({ ...result().items[0], task_id: index + 1, display_name: `员工${index + 1}` }))
      return { ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: all.length, selectableCount: all.filter(item => item.selectable !== false).length, capabilities: { ...result().capabilities, canExport: true } }
    })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'preview' } })
    await flushPromises()
    const drawer = wrapper.getComponent(PerformanceColumnVisibilityDrawer)
    drawer.vm.$emit('confirm', ['display_name'])
    await flushPromises()
    const loadRows = wrapper.getComponent(PerformanceExportButton).props('loadRows')
    const exported = await loadRows()
    expect(exported).toHaveLength(102)
    expect(exported[0]).toEqual(['被评估人'])
    expect(exported.at(-1)).toEqual(['员工101'])
    expect(provider).toHaveBeenLastCalledWith(expect.objectContaining({ keyword: '', page: 2, pageSize: 100 }))
    provider.mockResolvedValueOnce({ ...result(), items: Array.from({ length: 100 }, (_, index) => ({ ...result().items[0], task_id: index + 1 })), total: 101 }).mockRejectedValueOnce(new Error('failed page'))
    await expect(loadRows()).rejects.toThrow('failed page')
    wrapper.unmount()
  })

  it('keeps selection and reports failed reminder requests', async () => {
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider } })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    const api = await import('@/api/performance')
    vi.spyOn(api.projectManagementApi, 'remindTasks').mockRejectedValueOnce(new Error('failed'))

    await wrapper.find('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('.performance-confirm-dialog--submit .performance-confirm-dialog__title-content')?.textContent).toBe('确定催办吗？')
    ;(document.body.querySelector('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()

    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
    expect(wrapper.find('.performance-reminder-notice').exists()).toBe(false)
    expect(provider).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('已选择 1 条')
    wrapper.unmount()
    vi.restoreAllMocks()
  })
})

describe('PerformanceTaskOverlay', () => {
  it('renders a full-screen task shell and closes from the header back action', async () => {
    const wrapper = mount(PerformanceTaskOverlay, { props: { modelValue: true, title: '上级评估', description: '生成评估任务并纳入报表统计，共计 415 人' }, slots: { default: '<p>content</p>' } })
    expect(document.querySelector('.performance-task-header-description')?.textContent).toBe('生成评估任务并纳入报表统计，共计 415 人')
    expect(document.body.textContent).toContain('上级评估')
    expect(document.body.textContent).toContain('content')
    const backButton = document.querySelector('.full-screen-modal-header-back')
    expect(backButton).not.toBeNull()
    backButton?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount()
  })
})


describe('cycle reminder selection', () => {
  it('does not render the reminder action when the server denies it', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const people = vi.spyOn(projectManagementApi, 'reminderPeople').mockResolvedValue({
      items: result().items as ProjectManagementReminderPerson[], total: 1, can_remind: false,
      selectable_count: 1, page: 1, page_size: 50,
    })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'cycle-remind' } })
    try {
      await flushPromises()
      expect(wrapper.get('tbody tr').text()).toContain(result().items[0].display_name)
      expect(wrapper.find('.selection-bar .performance-button--primary').exists()).toBe(false)
    } finally { wrapper.unmount(); people.mockRestore() }
  })

  it('reuses the member filter and keeps the applied query for paging, export and batch confirmation', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const people = vi.spyOn(projectManagementApi, 'reminderPeople').mockResolvedValue({ items: result().items as ProjectManagementReminderPerson[], total: 1, can_remind: true, selectable_count: 1, page: 1, page_size: 50 })
    const sending = vi.spyOn(projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    const filterOptionsProvider = vi.fn().mockResolvedValue({ fields: [{ key: 'department', label: '所属部门', kind: 'organization', operators: [{ value: 'in', label: '包含' }], options: [{ value: '产品中心', label: '产品中心' }] }] })
    const filterPresetProvider = { list: vi.fn().mockResolvedValue({ items: [] }), save: vi.fn(), remove: vi.fn() }
    const wrapper = mount(PerformanceReminderPanel, { attachTo: document.body, props: { context: { ...context, departmentPath: '公司/事业部' }, mode: 'cycle-remind', filterOptionsProvider, filterPresetProvider } })
    await flushPromises()
    expect(filterOptionsProvider).toHaveBeenCalledTimes(1)
    expect(filterPresetProvider.list).not.toHaveBeenCalled()
    expect(document.body.querySelector<HTMLElement>('[aria-label="成员筛选"]')?.style.display).toBe('none')
    const search = wrapper.get('input[aria-label="搜索成员"]')
    await search.setValue('张三')
    await search.trigger('keyup.enter')
    await flushPromises()
    await wrapper.get('button.filter-button').trigger('click')
    await flushPromises()
    const filter = wrapper.getComponent({ name: 'PerformanceMemberFilter' })
    expect(document.body.querySelector('[aria-label="成员筛选"]')).not.toBeNull()
    expect(filterOptionsProvider).toHaveBeenCalledTimes(1)
    expect(filterPresetProvider.list).toHaveBeenCalledTimes(1)
    const conditions = { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['产品中心'] }] }
    const callsBefore = people.mock.calls.length
    filter.vm.$emit('close')
    await flushPromises()
    expect(people).toHaveBeenCalledTimes(callsBefore)
    await wrapper.get('button.filter-button').trigger('click')
    await flushPromises()
    const form = document.body.querySelector<HTMLFormElement>('.member-filter')!
    filter.getComponent({ name: 'PerformanceMemberFilterValue' }).vm.$emit('update:modelValue', ['产品中心'])
    await flushPromises()
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(wrapper.get('button.filter-button').attributes('aria-pressed')).toBe('true')
    expect(people).toHaveBeenLastCalledWith(1, 'evaluation-1', '张三', 1, 50, '公司/事业部', undefined, conditions)
    await search.setValue('未提交关键词')
    wrapper.getComponent({ name: 'PerformanceManagementTable' }).vm.$emit('page-change', 2)
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, 'evaluation-1', '张三', 2, 50, '公司/事业部', undefined, conditions)
    await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(people).toHaveBeenLastCalledWith(1, 'evaluation-1', '张三', 1, 100, '公司/事业部', undefined, conditions)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(sending).toHaveBeenCalledWith(1, 'evaluation-1', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [], keyword: '张三', filters: JSON.stringify(conditions) }, '公司/事业部', true, undefined, expect.any(String))
  })
  it('scopes candidate search, paging, export, delegation and batch reminders to the picked employee', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const conditions = { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['公司'] }] }
    const first = { ...result().items[0], selectable: true, can_authorize: true } as ProjectManagementReminderPerson
    const other = { ...first, task_id: 22, employee_no: 'E0010', department: '运营中心' }
    const people = vi.spyOn(projectManagementApi, 'reminderPeople').mockImplementation(async (_cycle, _node, _keyword, page = 1, pageSize = 50, _department, _kind, _filters, _silent, employeeNo) => {
      const items = [first, other].filter(row => !employeeNo || row.employee_no === employeeNo)
      return { items, total: items.length, can_remind: true, selectable_count: items.length, page, page_size: pageSize }
    })
    const sending = vi.spyOn(projectManagementApi, 'submitCycleReminder').mockRejectedValue(new Error('未确认受理'))
    const wrapper = mount(PerformanceReminderPanel, {
      attachTo: document.body,
      props: { context: { ...context, nodeId: 'manager-review', departmentPath: '公司/事业部' }, mode: 'cycle-remind', useMemberPicker: true, filterOptionsProvider: vi.fn().mockResolvedValue({ fields: [] }) },
      global: { stubs: { PerformanceTaskDelegationDialog: { name: 'PerformanceTaskDelegationDialog', props: ['modelValue', 'action', 'tasks'], template: '<div />' } } },
    })
    await flushPromises()
    wrapper.getComponent({ name: 'PerformanceMemberFilter' }).vm.$emit('apply', conditions)
    await flushPromises()
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('page-change', 2)
    await flushPromises()

    const input = wrapper.get('input[aria-label="搜索成员"]')
    await input.setValue('张三')
    await vi.waitFor(() => expect(document.body.querySelectorAll('[role="listbox"][aria-label="搜索成员选项"] [role="option"]')).toHaveLength(2))
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '张三', 1, 50, '公司/事业部', undefined, conditions, true)
    expect(table.props('page')).toBe(2)
    expect(table.props('selectedKeys')).toEqual(['11', '22'])

    const option = [...document.body.querySelectorAll<HTMLButtonElement>('[role="listbox"][aria-label="搜索成员选项"] [role="option"]')].find(item => item.textContent?.includes('产品中心'))!
    option.click()
    await flushPromises()
    const exactArgs = ['公司/事业部', undefined, conditions, false, 'E001']
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 1, 50, ...exactArgs)
    expect(table.props('page')).toBe(1)
    expect(table.props('selectedKeys')).toEqual(['11'])

    table.vm.$emit('page-change', 2)
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 2, 50, ...exactArgs)
    await wrapper.getComponent(PerformanceExportButton).props('loadRows')()
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 1, 100, ...exactArgs)
    await wrapper.get('.selection-bar .performance-button--outline-primary').trigger('click')
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 1, 100, ...exactArgs)
    const delegation = wrapper.getComponent({ name: 'PerformanceTaskDelegationDialog' })
    expect(delegation.props('tasks')).toEqual([expect.objectContaining({ task_id: 11, employee_no: 'E001' })])
    delegation.vm.$emit('update:modelValue', false)
    table.vm.$emit('select-all', true)
    await flushPromises()

    const remind = async () => {
      await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
      document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
      await flushPromises()
    }
    await remind()
    expect(sending).toHaveBeenLastCalledWith(1, 'manager-review', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [], employee_no: 'E001', keyword: undefined, filters: JSON.stringify(conditions) }, '公司/事业部', true, undefined, expect.any(String))
    await remind()
    expect(sending.mock.calls[1][6]).toBe(sending.mock.calls[0][6])

    const changedConditions = { logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['事业部'] }] }
    wrapper.getComponent({ name: 'PerformanceMemberFilter' }).vm.$emit('apply', changedConditions)
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 1, 50, '公司/事业部', undefined, changedConditions, false, 'E001')
    expect(wrapper.get('.performance-select-shell__content .performance-select-shell__tag-content').text()).toBe('张三')
    await remind()
    expect(sending.mock.calls[2][2]).toMatchObject({ employee_no: 'E001', filters: JSON.stringify(changedConditions) })
    expect(sending.mock.calls[2][6]).not.toBe(sending.mock.calls[1][6])

    await wrapper.get('[aria-label="搜索成员清空已选"]').trigger('click')
    await flushPromises()
    expect(people).toHaveBeenLastCalledWith(1, 'manager-review', '', 1, 50, '公司/事业部', undefined, changedConditions)
    expect(table.props('selectedKeys')).toEqual(['11', '22'])
    expect(wrapper.get('button.filter-button').attributes('aria-pressed')).toBe('true')
    await remind()
    expect(sending.mock.calls[3][2].employee_no).toBeUndefined()
    expect(sending.mock.calls[3][6]).not.toBe(sending.mock.calls[2][6])
  })

  it('discards a stale exact reminder response after the member selection is cleared', async () => {
    let resolveExact!: (value: ReminderListResult) => void
    const provider = vi.fn().mockResolvedValueOnce(result()).mockImplementationOnce(() => new Promise<ReminderListResult>(resolve => { resolveExact = resolve })).mockResolvedValueOnce(result())
    const teamContext = { ...context, departmentPath: '公司/事业部', resultKind: 'team' as const }
    const wrapper = mount(PerformanceReminderPanel, { props: { context: teamContext, provider, mode: 'cycle-remind', useMemberPicker: true } })
    await flushPromises()
    const toolbar = wrapper.getComponent({ name: 'PerformanceListToolbar' })
    toolbar.vm.$emit('update:employeeNo', 'E001')
    expect(provider).toHaveBeenLastCalledWith({ context: teamContext, keyword: '', employeeNo: 'E001', page: 1, pageSize: 50 })
    toolbar.vm.$emit('update:employeeNo', null)
    await flushPromises()
    resolveExact({ ...result(), items: [], total: 0, selectableCount: 0 })
    await flushPromises()
    expect(provider).toHaveBeenLastCalledWith({ context: teamContext, keyword: '', page: 1, pageSize: 50 })
    expect(wrapper.get('tbody tr').text()).toContain('张三')
    expect(wrapper.get('.selection-bar').text()).toContain('已选择 1 条')
  })

  it('selects all eligible rows across pages without a 500-row truncation', async () => {
    const all = Array.from({ length: 601 }, (_, index) => ({ ...result().items[0], task_id: index + 1, selectable: index !== 0 }))
    const provider = vi.fn().mockImplementation(async query => ({ ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: all.length, selectableCount: all.filter(item => item.selectable !== false).length }))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind', selectAllAvailable: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('已选择 600 条')
    expect(provider).toHaveBeenCalledTimes(1)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toHaveLength(49)
    expect(wrapper.find('tbody input[type="checkbox"]').attributes('disabled')).toBeDefined()
    await wrapper.get('.selection-bar__clear').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    wrapper.unmount()
  })

  it('defaults cycle-remind mode to all eligible selections without an explicit prop', async () => {
    const all = Array.from({ length: 151 }, (_, index) => ({ ...result().items[0], task_id: index + 1, selectable: index !== 0 }))
    const provider = vi.fn().mockImplementation(async query => ({ ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: all.length, selectableCount: all.filter(item => item.selectable !== false).length }))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind' } })
    await flushPromises()
    expect(wrapper.text()).toContain('已选择 150 条')
    expect(wrapper.get('.selection-bar .performance-button--primary').text()).toBe('催办')
    expect(wrapper.get('.selection-bar .performance-button--primary').find('svg').exists()).toBe(false)
    await wrapper.get('.selection-bar__clear').trigger('click')
    await flushPromises()
    expect(wrapper.find('.selection-bar').exists()).toBe(false)
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectedKeys')).toEqual([])
    await wrapper.findAll('tbody input[type="checkbox"]')[1].setValue(true)
    expect(wrapper.get('.selection-bar').text()).toContain('已选择 1 条')
    expect(wrapper.get('.selection-bar .performance-button--primary').text()).toBe('催办')
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('page-change', 2)
    await flushPromises()
    expect(table.props('selectedKeys')).toEqual(['2'])
    expect(wrapper.get('.selection-bar').text()).toContain('已选择 1 条')
    wrapper.unmount()
  })

  it('hides delegation buttons for self-review, 360 and calibration reminder nodes even when the provider allows them', async () => {
    const api = await import('@/api/performance')
    const people = vi.spyOn(api.projectManagementApi, 'reminderPeople').mockResolvedValue({ items: [result().items[0] as ProjectManagementReminderPerson], total: 1, can_remind: true, selectable_count: 1, page: 1, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, {
      props: { context: { ...context, nodeId: 'review-360', nodeType: 'evaluation', reviewType: '360_review', title: '360°反馈', sectionTitle: '未完成的被评估人' }, mode: 'cycle-remind', selectAllAvailable: true },
    })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    expect(wrapper.find('.selection-bar .performance-button--primary').text()).toBe('催办')
    expect(wrapper.findAll('.selection-bar button').filter(button => /授权他人处理|转交他人处理/.test(button.text()))).toHaveLength(0)
    wrapper.unmount(); people.mockRestore()
  })

  it('shows the existing read-only 360 evaluation popover only for rows with details', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const row = { ...result().items[0], task_id: 11, project_id: 3, project_name: '项目甲', selectable: true, can_authorize: false }
    const ratio = {
      completion: '1/3', evaluated: [{ name: '已评估人', dimission: false }],
      pending: [{ name: '未评估人甲', dimission: false }, { name: '未评估人乙', dimission: true }],
      dimission_count: 1, invite_stage: 'in_progress' as const,
    }
    const people = vi.spyOn(projectManagementApi, 'reminderPeople').mockResolvedValue({
      items: [{ ...row, completion: '1/3', evaluate_ratio: ratio }, { ...row, task_id: 12, completion: '2/3' }],
      total: 2, can_remind: true, selectable_count: 2, page: 1, page_size: 50,
    })
    const wrapper = mount(PerformanceReminderPanel, {
      attachTo: document.body, props: { context: { ...context, nodeId: 'review-360' }, mode: 'cycle-remind' },
    })
    await flushPromises()
    const cells = wrapper.findAll('tbody .completion-text')
    expect(cells.map(cell => cell.text())).toEqual(['1/3', '2/3'])
    expect(cells[1].find('.evaluate-ratio-anchor').exists()).toBe(false)
    await cells[0].get('.evaluate-ratio-anchor').trigger('mouseenter')
    await flushPromises()
    const popover = document.body.querySelector('.evaluate-ratio-popover')!
    expect(popover.textContent).toContain('邀请和评估情况')
    expect(Array.from(popover.querySelectorAll('.evaluate-ratio-group-label'), node => node.textContent)).toEqual(['已评估：1', '未评估：2'])
    expect(Array.from(popover.querySelectorAll('.member-name'), node => node.textContent?.trim())).toEqual(['已评估人', '未评估人甲', '未评估人乙（已离职）'])
    expect(popover.querySelector('button')).toBeNull()
    expect(wrapper.get('.selection-bar .performance-button--primary').text()).toBe('催办')
    expect(people).toHaveBeenCalledTimes(1)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(document.body.querySelector('.evaluate-ratio-popover')).toBeNull()
  })

  it.each([
    { ...context, nodeId: 'manager-review' },
    { ...context, nodeId: 'review-360', resultKind: 'team' as const },
  ])('keeps completion read-only text outside the project management 360 reminder entry: $nodeId $resultKind', async reminderContext => {
    const data = result()
    data.columns.push({ key: 'completion', label: '360° 评估率' })
    data.items[0] = { ...data.items[0], completion: '0/0', evaluate_ratio: { completion: '0/0', evaluated: [], pending: [], dimission_count: 0, invite_stage: 'not_started' } }
    const wrapper = mount(PerformanceReminderPanel, { props: { context: reminderContext, mode: 'cycle-remind', provider: async () => data } })
    await flushPromises()
    expect(wrapper.get('tbody .completion-text').text()).toBe('0/0')
    expect(wrapper.find('.evaluate-ratio-anchor').exists()).toBe(false)
  })

  it('uses each related person’s own avatar on cycle reminder rows, including image fallback', async () => {
    const data = result()
    const supervisor = { display_name: '直属上级', avatar_url: '/manager.png', avatar_fallback_text: '甲' }
    data.items[0] = { ...data.items[0], avatar_url: '/employee.png', direct_supervisor: supervisor.display_name, direct_supervisor_person: supervisor,
      reminder_targets: [supervisor], hrbp_people: [{ display_name: '人力伙伴', avatar_url: '/hrbp.png', avatar_fallback_text: '乙' }] }
    data.columns.push(...['reminder_target', 'direct_supervisor', 'hrbp'].map(key => ({ key, label: key })))
    const wrapper = mount(PerformanceReminderPanel, { props: { context: { ...context, nodeId: 'work-summary' }, mode: 'cycle-remind', provider: async () => data } })
    await flushPromises()
    const cells = wrapper.get('tbody tr').findAll('td').filter(cell => cell.find('img').exists())
    expect(cells.map(cell => cell.get('img').attributes('src'))).toEqual(['/employee.png', '/manager.png', '/manager.png', '/hrbp.png'])
    await cells[2].get('img').trigger('error')
    expect(cells[2].get('.ui-person-avatar').text()).toBe('甲')
    expect(cells[3].get('img').attributes('src')).toBe('/hrbp.png')
  })

  it('shows the people that fit and opens only the remaining people in both columns', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function (this: HTMLElement) {
      return this.classList.contains('compact-people') ? 140 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return new DOMRect(0, 0, this.classList.contains('compact-people__tag') ? 82 : 24, 24)
    })
    const data = result()
    const row = {
      ...data.items[0],
      reminder_targets: [{ display_name: '处理人甲' }, { display_name: '处理人乙' }],
      hrbp_people: [{ display_name: '人力伙伴甲' }, { display_name: '人力伙伴乙' }],
    }
    data.items = [row, { ...row, task_id: 12, hrbp: '不得回退的姓名', hrbp_people: [] }]
    data.columns.push({ key: 'reminder_target', label: '催办对象' }, { key: 'hrbp', label: 'HRBP' })
    const wrapper = mount(PerformanceReminderPanel, { attachTo: document.body, props: { context, mode: 'cycle-remind', provider: vi.fn().mockResolvedValue(data) } })
    await flushPromises()
    const cells = wrapper.get('tbody tr').findAll('.compact-people--tags')
    for (const [index, [visible, hidden]] of [['处理人甲', '处理人乙'], ['人力伙伴甲', '人力伙伴乙']].entries()) {
      expect(cells[index].get(':scope > .compact-people__tag .member-name').text()).toBe(visible)
      const overflow = cells[index].get(':scope > button')
      expect(overflow.text()).toBe('+1')
      await overflow.trigger(index === 0 ? 'mouseenter' : 'focus')
      await flushPromises()
      expect(document.body.querySelector('.performance-compact-people-popover .member-name')?.textContent).toBe(hidden)
      expect(document.body.querySelector('.performance-compact-people-popover')?.textContent).not.toContain(visible)
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
      await flushPromises()
      expect(document.body.querySelector('.performance-compact-people-popover')).toBeNull()
    }
    expect(reminderCellValue(row, 'reminder_target')).toBe('处理人甲、处理人乙')
    expect(reminderCellValue(data.items[1], 'hrbp')).toBe('--')
    expect(wrapper.text()).not.toContain('不得回退的姓名')
  })

  it('reuses the member-list delegation dialog with its complete task contract', async () => {
    const api = await import('@/api/performance')
    const taskMap = [
      { task_id: 11, stage_key: 'manager-review', stage_label: '上级评估', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize: true },
      { task_id: 12, stage_key: 'communicate', stage_label: '绩效沟通并开通结果', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize: true },
    ]
    const people = vi.spyOn(api.projectManagementApi, 'reminderPeople').mockResolvedValue({ items: [
      { ...result().items[0], can_authorize: true, task_map: taskMap } as ProjectManagementReminderPerson,
      { ...result().items[0], task_id: 12, can_authorize: true, task_map: taskMap } as ProjectManagementReminderPerson,
    ], total: 2, can_remind: true, selectable_count: 2, page: 1, page_size: 50 })
    const wrapper = mount(PerformanceReminderPanel, {
      props: { context: { ...context, nodeId: 'manager-review', nodeType: 'evaluation', reviewType: 'leader_review', title: '上级评估', sectionTitle: '未完成的被评估人' }, mode: 'cycle-remind', selectAllAvailable: true },
      global: {
        stubs: {
          PerformanceTaskDelegationDialog: {
            name: 'PerformanceTaskDelegationDialog',
            props: ['modelValue', 'action', 'tasks'],
            template: '<div class="delegation-dialog-stub" />',
          },
        },
      },
    })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    const delegationButtons = wrapper.findAll('.selection-bar .performance-button--outline-primary')
    expect(delegationButtons.map(button => button.text())).toEqual(['授权他人处理', '转交他人处理'])
    await delegationButtons[0].trigger('click')
    await flushPromises()
    const dialog = wrapper.getComponent({ name: 'PerformanceTaskDelegationDialog' })
    expect(dialog.props('action')).toBe('AUTHORIZE')
    expect(dialog.props('tasks')).toEqual([{
      task_id: 11,
      project_id: 3,
      employee_no: 'E001',
      display_name: '张三',
      can_authorize: true,
      task_map: taskMap,
    }])
    dialog.vm.$emit('update:modelValue', false)
    await delegationButtons[1].trigger('click')
    expect(dialog.props('modelValue')).toBe(true)
    expect(dialog.props('action')).toBe('TRANSFER')
    expect(dialog.props('tasks')).toHaveLength(1)
    wrapper.unmount(); people.mockRestore()
  })

  it('submits with a valid UUID without randomUUID and hides the bar after acceptance', async () => {
    vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
    const { ElMessage } = await import('element-plus')
    const success = vi.spyOn(ElMessage, 'success')
    const api = await import('@/api/performance')
    const sending = vi.spyOn(api.projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    let finishRefresh!: (value: ReminderListResult) => void
    const provider = vi.fn().mockResolvedValueOnce(result()).mockImplementationOnce(() => new Promise<ReminderListResult>(resolve => { finishRefresh = resolve }))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind', selectAllAvailable: true } })
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    const checkbox = document.body.querySelector('.performance-confirm-dialog--submit .ud__checkbox__input') as HTMLInputElement
    expect(checkbox.checked).toBe(true)
    ;(ElMessage.success as ReturnType<typeof vi.fn>).mockClear?.()
    ;(document.body.querySelector('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(sending).toHaveBeenCalledWith(1, 'evaluation-1', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [], keyword: undefined }, undefined, true, undefined, expect.stringMatching(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i))
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    expect(provider).toHaveBeenCalledTimes(2)
    expect(table.props('selectedKeys')).toEqual([])
    expect(table.props('loading')).toBe(false)
    expect(wrapper.get('tbody tr').text()).toContain(result().items[0].display_name)
    expect((wrapper.get('tbody input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
    expect(wrapper.find('.selection-bar').exists()).toBe(false)
    expect(wrapper.find('.selection-bar-spacer').exists()).toBe(false)
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
    expect(wrapper.find('.performance-reminder-notice').exists()).toBe(false)
    expect(success).toHaveBeenCalledWith('催办已受理')
    const refreshed = result()
    finishRefresh({ ...refreshed, items: [{ ...refreshed.items[0], display_name: '刷新后的成员' }] })
    await flushPromises()
    expect(wrapper.get('tbody tr').text()).toContain('刷新后的成员')
    expect(wrapper.find('.selection-bar').exists()).toBe(false)
    wrapper.unmount(); sending.mockRestore(); success.mockRestore()
  })

  it('preserves the last list when a background refresh after acceptance fails', async () => {
    const { projectManagementApi } = await import('@/api/performance')
    const provider = vi.spyOn(projectManagementApi, 'reminderPeople')
      .mockResolvedValueOnce({ items: result().items as ProjectManagementReminderPerson[], total: 1, page: 1, page_size: 50, can_remind: true, selectable_count: 1 })
      .mockRejectedValueOnce(new Error('temporary read failure'))
    vi.spyOn(projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, mode: 'cycle-remind' } })
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(provider).toHaveBeenLastCalledWith(1, 'evaluation-1', '', 1, 50, undefined, undefined, undefined, true)
    expect(wrapper.get('tbody tr').text()).toContain(result().items[0].display_name)
    expect(wrapper.find('.selection-bar').exists()).toBe(false)
    await wrapper.get('tbody input[type="checkbox"]').setValue(true)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    expect(document.body.querySelector('[role="alertdialog"]')).not.toBeNull()
  })

  it('keeps cross-page exclusions in one range request without downloading all pages', async () => {
    const api = await import('@/api/performance')
    const all = Array.from({ length: 601 }, (_, index) => ({ ...result().items[0], task_id: index + 1, selectable: index !== 0 }))
    const provider = vi.fn().mockImplementation(async query => ({ ...result(), items: all.slice((query.page - 1) * query.pageSize, query.page * query.pageSize), total: 601, selectableCount: 600 }))
    const sending = vi.spyOn(api.projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind' } })
    await flushPromises()
    await wrapper.findAll('tbody input[type="checkbox"]')[1].setValue(false)
    const table = wrapper.getComponent({ name: 'PerformanceManagementTable' })
    table.vm.$emit('page-change', 2)
    await flushPromises()
    await wrapper.findAll('tbody input[type="checkbox"]')[0].setValue(false)
    expect(table.props('selectionCount')).toBe(598)
    expect(provider).toHaveBeenCalledTimes(2)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(sending).toHaveBeenCalledWith(1, 'evaluation-1', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [2, 51], keyword: undefined }, undefined, true, undefined, expect.any(String))
    expect(table.props('selectionCount')).toBe(0)
    expect(wrapper.find('.selection-bar').exists()).toBe(false)
  })

  it('keeps the same request ID on acceptance failure and never shows success before acceptance', async () => {
    const api = await import('@/api/performance')
    const { ElMessage } = await import('element-plus')
    const success = vi.spyOn(ElMessage, 'success')
    const failure = vi.spyOn(ElMessage, 'error')
    const sending = vi.spyOn(api.projectManagementApi, 'submitCycleReminder').mockRejectedValue(new Error('not accepted'))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider: vi.fn().mockResolvedValue(result()), mode: 'cycle-remind' } })
    await flushPromises()
    for (let attempt = 0; attempt < 2; attempt++) {
      await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
      await flushPromises()
      document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
      await flushPromises()
    }
    expect(success).not.toHaveBeenCalled()
    expect(failure).toHaveBeenCalledWith('催办未确认受理，请稍后重试')
    expect(wrapper.get('.selection-bar').text()).toContain('已选择 1 条')
    expect(sending).toHaveBeenCalledTimes(2)
    expect(sending.mock.calls[0][6]).toBe(sending.mock.calls[1][6])
    expect(wrapper.getComponent({ name: 'PerformanceManagementTable' }).props('selectionCount')).toBe(1)
  })

  it('uses the live batch reminder checkbox value when it is unchecked', async () => {
    const api = await import('@/api/performance')
    const sending = vi.spyOn(api.projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind', selectAllAvailable: true } })
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    const dialog = document.body.querySelector('.performance-confirm-dialog--submit') as HTMLElement
    ;(dialog.querySelector('.ud__checkbox__input') as HTMLInputElement).click()
    ;(dialog.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(sending).toHaveBeenCalledWith(1, 'evaluation-1', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [], keyword: undefined }, undefined, false, undefined, expect.any(String))
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
    wrapper.unmount(); sending.mockRestore()
  })

  it('does not leave a result dialog or body lock after unmounting a pending reminder', async () => {
    const api = await import('@/api/performance')
    let resolve!: (value: Awaited<ReturnType<typeof api.projectManagementApi.remindTasks>>) => void
    vi.spyOn(api.projectManagementApi, 'remindTasks').mockReturnValue(new Promise(done => { resolve = done }))
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider: vi.fn().mockResolvedValue(result()) } })
    await flushPromises()
    await wrapper.find('tbody input[type="checkbox"]').setValue(true)
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger')!.click()
    await flushPromises()
    expect(document.body.style.overflow).toBe('hidden')
    wrapper.unmount()
    resolve({ accepted_task_ids: [11], skipped_task_ids: [], delivery_status: 'success' })
    await flushPromises()
    expect(document.body.style.overflow).toBe('')
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
  })

  it('renders the submit confirm dialog with an InfoFilled icon and passes the skip-recently-reminded checkbox to the API', async () => {
    const api = await import('@/api/performance')
    const sending = vi.spyOn(api.projectManagementApi, 'submitCycleReminder').mockResolvedValue({ code: 0, success: true, msg: '操作成功', data: { job_id: 1 } })
    const provider = vi.fn().mockResolvedValue(result())
    const wrapper = mount(PerformanceReminderPanel, { props: { context, provider, mode: 'cycle-remind', selectAllAvailable: true } })
    await flushPromises()
    await wrapper.get('.selection-bar .performance-button--primary').trigger('click')
    await flushPromises()
    const dialog = document.body.querySelector('.performance-confirm-dialog--submit') as HTMLElement
    expect(dialog).not.toBeNull()
    expect(dialog.querySelector('[data-icon="InfoFilled"]')).not.toBeNull()
    expect(dialog.textContent).toContain('确定催办吗？')
    expect(dialog.textContent).toContain('催办后，系统将向催办对象发送飞书通知。')
    expect(dialog.textContent).toContain('6 小时内已被催办过该环节的人员不再发送通知')
    const checkbox = dialog.querySelector('.ud__checkbox__input') as HTMLInputElement
    expect(checkbox.checked).toBe(true)
    checkbox.click()
    await flushPromises()
    ;(dialog.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    await flushPromises()
    expect(sending).toHaveBeenCalledWith(1, 'evaluation-1', { is_select_all: true, selected_task_ids: [], deselected_task_ids: [], keyword: undefined }, undefined, false, undefined, expect.any(String))
    wrapper.unmount(); sending.mockRestore()
  })
})


describe('shared task delegation dialog', () => {
  it('loads candidates and persists authorization to the selected task', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const api = await import('@/api/performance')
    const candidates = vi.spyOn(api.projectManagementApi, 'delegationCandidates').mockResolvedValue([{ employee_no: 'R1', display_name: '接收人一' }])
    const authorizing = vi.spyOn(api.projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 11, status: 'ACTIVE' })
    const wrapper = mount(Dialog, { props: { modelValue: false, action: 'AUTHORIZE', tasks: [{ task_id: 11, project_id: 3 }] }, global: { stubs: { teleport: true } } })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    expect(candidates).toHaveBeenCalledWith(3, 11)
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1')
    await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click')
    await flushPromises()
    expect(authorizing).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alertdialog"]').text()).toContain('确定授权吗?')
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click')
    await flushPromises()
    expect(authorizing).toHaveBeenCalledWith(3, 11, 'AUTHORIZE', 'R1', '', expect.objectContaining({ notify_original: true, idempotency_key: expect.any(String) }))
    expect(wrapper.emitted('completed')).toEqual([[1, '', 1, 0]])
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it.each(['AUTHORIZE', 'TRANSFER'] as const)('skips only the recipient’s own tasks for %s and requires eligibility on every other task', async action => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const people = ['E1', 'E2', 'R1'].map(employee_no => ({ employee_no, display_name: employee_no }))
    const tasks = [
      { task_id: 11, project_id: 3, employee_no: 'E1' },
      { task_id: 12, project_id: 3, employee_no: 'E2' },
    ]
    const firstTaskOnly = { employee_no: 'R2', display_name: '仅首个任务快照可选' }
    vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([
      { ...tasks[0], candidates: [people[1], people[2], firstTaskOnly] },
      { ...tasks[1], candidates: [people[0], people[2]] },
    ])
    vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue(people)
    const submit = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 12 })
    const open = (selected: typeof tasks) => mount(Dialog, { props: { modelValue: true, action, tasks: selected }, global: { stubs: { teleport: true } } })
    const wrapper = open(tasks)
    await flushPromises()
    const select = wrapper.getComponent(Select)
    expect(select.props('options')?.map(option => option.value).sort()).toEqual(['E1', 'E2', 'R1'])
    select.vm.$emit('update:modelValue', 'E1')
    await flushPromises()
    expect(wrapper.get('.reviewee-tags').text()).not.toContain('E1')
    expect(wrapper.get('.reviewee-tags').text()).toContain('E2')
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(submit.mock.calls.map(call => call.slice(0, 4))).toEqual([[3, 12, action, 'E1']])
    expect(wrapper.emitted('completed')?.[0][0]).toBe(1)
    wrapper.unmount()
    const reopened = open([tasks[1]])
    await flushPromises()
    expect(reopened.getComponent(Select).props('options')?.map(option => option.value)).toEqual(['E1', 'R1'])
    reopened.unmount()
  })

  it('does not treat a missing batch group as a self task or allow a self-only recipient', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const tasks = [11, 12].map(task_id => ({ project_id: 3, task_id, employee_no: 'E1' }))
    const person = { employee_no: 'E1', display_name: 'E1' }
    const batch = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch')
      .mockResolvedValueOnce(tasks.map(task => ({ ...task, candidates: [person] })))
      .mockResolvedValueOnce([{ ...tasks[1], candidates: [person] }])
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(wrapper.getComponent(Select).props('options')).toEqual([])
    await wrapper.setProps({ tasks: [tasks[0], { ...tasks[1], employee_no: 'E2' }] })
    await flushPromises()
    expect(batch).toHaveBeenCalledTimes(2)
    expect(wrapper.getComponent(Select).props('options')).toEqual([])
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
  })

  it('removes the new recipient from a calibration people selection and its saved scope', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Picker } = await import('./PerformancePersonSelect.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const tasks = ['E1', 'E2'].map((employee_no, i) => ({ project_id: 3, task_id: 11 + i, employee_no }))
    vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue(tasks.map(task => ({ ...task, candidates: ['E1', 'R'].filter(no => no !== task.employee_no).map(employee_no => ({ employee_no, display_name: employee_no })) })))
    const submit = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 51, task_id: 12 })
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', calibration: true, tasks }, global: { stubs: { teleport: true } } })
    await flushPromises()
    const select = wrapper.getComponent(Select)
    select.vm.$emit('update:modelValue', 'R')
    await wrapper.get('input[value="PEOPLE"]').setValue(true)
    wrapper.getComponent(Picker).vm.$emit('update:modelValue', ['E1', 'E2'])
    await flushPromises()
    expect(wrapper.get('.scope-count').text()).toContain('2 人')
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'E1'); await flushPromises()
    expect(wrapper.get('.scope-count').text()).toContain('1 人')
    const picker = wrapper.getComponent(Picker)
    expect(picker.props('options')?.map(item => item.value)).toEqual(['E2'])
    expect(picker.props('modelValue')).toEqual(['E2'])
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    expect(submit).toHaveBeenCalledTimes(1)
    expect(submit.mock.calls[0][1]).toBe(12)
    expect(submit.mock.calls[0][5]?.selected_employee_nos).toEqual(['E2'])
  })

  it('blocks resubmission after a partially completed transfer batch', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const api = await import('@/api/performance')
    const candidates = vi.spyOn(api.projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([
      { project_id: 3, task_id: 11, candidates: [{ employee_no: 'R1', display_name: '接收人一' }] },
      { project_id: 3, task_id: 12, candidates: [{ employee_no: 'R1', display_name: '接收人一' }] },
    ])
    const authorizing = vi.spyOn(api.projectManagementApi, 'authorizeTask').mockResolvedValueOnce({ id: 1, task_id: 11, status: 'ACTIVE' }).mockRejectedValueOnce(new Error('unconfirmed'))
    const wrapper = mount(Dialog, { props: { modelValue: false, action: 'TRANSFER', tasks: [{ task_id: 11, project_id: 3 }, { task_id: 12, project_id: 3 }] }, global: { stubs: { teleport: true } } })
    await wrapper.setProps({ modelValue: true }); await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1')
    await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('已处理 1 项')
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    expect(authorizing).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    await wrapper.setProps({ tasks: [{ task_id: 11, project_id: 3 }, { task_id: 12, project_id: 3 }] }); await flushPromises()
    expect(wrapper.text()).toContain('已处理 1 项')
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    expect(authorizing).toHaveBeenCalledTimes(2)
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it('groups stages across people, preserves project task identities and skips forbidden tasks', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Checkbox } = await import('./PerformanceCheckbox.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([{ employee_no: 'R1', display_name: '接收人' }])
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 11, status: 'ACTIVE' })
    const option = (task_id: number, stage_id = 'node-a', can_authorize = true) => ({ task_id, stage_id, stage_key: 'manager-review', stage_label: '上级评估', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize })
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks: [
      { task_id: 0, project_id: 3, employee_no: 'E1', display_name: '成员一', task_map: [option(11), option(12, 'node-b')] },
      { task_id: 0, project_id: 4, employee_no: 'E2', display_name: '成员二', task_map: [option(11), option(13, 'node-a', false)] },
    ] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(wrapper.findAll('.reviewee-tags .member-identity')).toHaveLength(2)
    expect(wrapper.findAll('.delegation-stages__roles button').map(button => button.text())).toEqual(['直属上级'])
    expect(wrapper.findAllComponents(Checkbox)).toHaveLength(2)
    wrapper.findAllComponents(Checkbox)[0].vm.$emit('update:modelValue', true)
    await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    expect(authorizing).not.toHaveBeenCalled()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(authorizing.mock.calls.map(call => call.slice(0, 2))).toEqual([[3, 11], [4, 11]])
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it('clears stage selection on role changes and does not write when confirmation is cancelled', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Checkbox } = await import('./PerformanceCheckbox.vue')
    const { default: Switch } = await import('../ui/UiSwitch.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([{ employee_no: 'R1', display_name: '接收人' }])
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 11, status: 'ACTIVE' })
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'TRANSFER', tasks: [{ task_id: 11, project_id: 3, task_map: [
      { task_id: 11, stage_id: 'node-a', stage_key: 'manager-review', stage_label: '上级评估', role_key: 'DIRECT_SUPERVISOR', role_label: '直属上级', handler_ref: 'M1', can_authorize: true },
      { task_id: 12, stage_id: 'node-b', stage_key: 'result-reconsideration', stage_label: '结果复议处理', role_key: 'HRBP', role_label: 'HRBP', handler_ref: 'H1', can_authorize: true },
    ] }] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    wrapper.getComponent(Checkbox).vm.$emit('update:modelValue', true); await flushPromises()
    await wrapper.findAll('.delegation-stages__roles button')[1].trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('HRBP执行的任务')
    expect(wrapper.getComponent(Checkbox).props('modelValue')).toBe(false)
    await wrapper.findAll('.delegation-stages__roles button')[0].trigger('click'); await flushPromises()
    expect(wrapper.getComponent(Checkbox).props('modelValue')).toBe(false)
    wrapper.getComponent(Checkbox).vm.$emit('update:modelValue', true); await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1')
    wrapper.getComponent(Switch).vm.$emit('update:modelValue', false); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    expect(wrapper.get('[role="alertdialog"]').text()).toContain('确定转交吗?')
    await wrapper.get('.performance-confirm-dialog__button--cancel').trigger('click'); await flushPromises()
    expect(authorizing).not.toHaveBeenCalled()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(authorizing).toHaveBeenCalledWith(3, 11, 'TRANSFER', 'R1', '', expect.objectContaining({ notify_original: false, idempotency_key: expect.any(String) }))
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it('defaults to the first actionable dynamic role and submits only a selected original handler', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Checkbox } = await import('./PerformanceCheckbox.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const person = { employee_no: 'R1', display_name: '接收人' }
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([person])
    const batch = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([11, 12].map(task_id => ({ project_id: 3, task_id, candidates: [person] })))
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 12, status: 'ACTIVE' })
    const task = (task_id: number, role_key = 'CUSTOM', can_authorize = true) => ({ task_id, stage_id: 'n1', stage_key: 'manager-review', stage_label: '上级评估', role_key, role_label: role_key === 'CUSTOM' ? '自定义角色' : '不可操作角色', handler_ref: `M${task_id}`, handler_name: `原执行人${task_id}`, can_authorize })
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks: [{ task_id: 0, project_id: 3, employee_no: 'E1', task_map: [task(10, 'BLOCKED', false), task(11), task(12)] }] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(wrapper.findAll('.delegation-stages__roles button').map(button => button.text())).toEqual(['不可操作角色', '自定义角色'])
    expect(wrapper.get('.delegation-stages__roles button[aria-pressed="true"]').text()).toBe('自定义角色')
    wrapper.getComponent(Checkbox).vm.$emit('update:modelValue', true); await flushPromises()
    expect(wrapper.text()).toContain('至少一人')
    expect(wrapper.text()).toContain('原执行人12')
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    wrapper.findAllComponents(Checkbox)[2].vm.$emit('update:modelValue', true); await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(authorizing.mock.calls.map(call => call.slice(0, 2))).toEqual([[3, 12]])
    wrapper.unmount(); candidates.mockRestore(); batch.mockRestore(); authorizing.mockRestore()
  })

  it('retains every overlapping role for the same task while deduplicating actual submissions', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Checkbox } = await import('./PerformanceCheckbox.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([{ employee_no: 'R1', display_name: '接收人' }])
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue({ id: 1, task_id: 11, status: 'ACTIVE' })
    const taskMap = ['DIRECT_SUPERVISOR', 'HRBP', 'SPECIFIED_PERSON'].map(role_key => ({ task_id: 11, stage_key: 'evaluation', stage_label: '上级评估', role_key, role_label: role_key, handler_ref: 'BOTH', can_authorize: true }))
    const target = { task_id: 11, project_id: 3, employee_no: 'E1', task_map: taskMap }
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks: [target, { ...target }] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(wrapper.findAll('.delegation-stages__roles button').map(button => button.text())).toEqual(['DIRECT_SUPERVISOR', 'HRBP', 'SPECIFIED_PERSON'])
    for (let index = 0; index < 3; index++) {
      await wrapper.findAll('.delegation-stages__roles button')[index].trigger('click'); await flushPromises()
      expect(wrapper.get('.delegation-stages__roles button[aria-pressed="true"]').text()).toBe(taskMap[index].role_key)
      expect(wrapper.findAllComponents(Checkbox)).toHaveLength(1)
      expect(wrapper.getComponent(Checkbox).props('modelValue')).toBe(false)
      wrapper.getComponent(Checkbox).vm.$emit('update:modelValue', true); await flushPromises()
    }
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(authorizing).toHaveBeenCalledTimes(1)
    expect(authorizing.mock.calls[0].slice(0, 2)).toEqual([3, 11])
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it.each([false, true])('requires a no-origin decision and submits authorize=%s without filtering negative appeal task IDs', async authorize => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { default: Checkbox } = await import('./PerformanceCheckbox.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates').mockResolvedValue([{ employee_no: 'R1', display_name: '接收人' }])
    const taskId = authorize ? -11 : 11
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValue(authorize ? { id: 1, task_id: taskId, status: 'ACTIVE' } : { task_id: taskId, skipped: true })
    const tasks = [{ task_id: 0, project_id: 3, employee_no: 'E1', display_name: '张三', task_map: [{ task_id: taskId, stage_key: 'evaluation', stage_label: '上级评估', role_key: 'CUSTOM', role_label: '项目角色', handler_ref: '', can_authorize: true }] }]
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks }, global: { stubs: { teleport: true } } })
    await flushPromises()
    wrapper.getComponent(Checkbox).vm.$emit('update:modelValue', true); await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    const confirmation = wrapper.get('[role="alertdialog"]')
    for (const text of ['1 名被评估人', '张三', '上级评估', '项目角色', '接收人']) expect(confirmation.text()).toContain(text)
    expect(confirmation.get('.performance-confirm-dialog__button--danger').attributes('disabled')).toBeDefined()
    const choice = authorize ? 'AUTHORIZE' : 'SKIP'
    await confirmation.get(`input[value="${choice}"]`).setValue(true); await flushPromises()
    expect(wrapper.getComponent({ name: 'PerformanceDelegationNoOriginChoice' }).props('modelValue')).toBe(choice)
    expect(wrapper.get('.performance-confirm-dialog__button--danger').attributes('disabled')).toBeUndefined()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    expect(authorizing).toHaveBeenCalledWith(3, taskId, 'AUTHORIZE', 'R1', '', expect.objectContaining({ no_origin_reviewer_authorize: authorize }))
    expect(wrapper.emitted('completed')?.[0]).toEqual([authorize ? 1 : 0, '', authorize ? 1 : undefined, authorize ? 0 : 1])
    expect(wrapper.text()).toContain(`跳过 ${authorize ? 0 : 1} 项`)
    await wrapper.setProps({ action: 'TRANSFER' }); await flushPromises()
    expect(wrapper.getComponent(Checkbox).props('disabled')).toBe(true)
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it('retains the unknown request body and key through close, reopen and changed task props without resending successes', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const person = { employee_no: 'R1', display_name: '接收人' }
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue([11, 12].map(task_id => ({ project_id: 3, task_id, candidates: [person] })))
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValueOnce({ id: 1, task_id: 11, status: 'ACTIVE', batch_id: 'transfer-batch' }).mockRejectedValueOnce(new Error('unknown')).mockResolvedValueOnce({ id: 2, task_id: 12, status: 'ACTIVE', batch_id: 'transfer-batch' })
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'TRANSFER', tasks: [{ task_id: 11, project_id: 3, employee_no: 'E1', display_name: '原被评估人' }, { task_id: 12, project_id: 3, employee_no: 'E1', display_name: '原被评估人' }] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R1'); await flushPromises()
    await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
    await wrapper.get('.performance-confirm-dialog__button--danger').trigger('click'); await flushPromises()
    const [firstCall, unknownCall] = authorizing.mock.calls
    expect(firstCall[5]?.batch_key).toEqual(expect.any(String))
    expect(unknownCall[5]?.batch_key).toBe(firstCall[5]?.batch_key)
    expect(unknownCall[5]?.idempotency_key).not.toBe(firstCall[5]?.idempotency_key)
    await wrapper.setProps({ modelValue: false }); await flushPromises()
    await wrapper.setProps({ tasks: [{ task_id: 12, project_id: 3, employee_no: 'E2', display_name: '新对象' }], modelValue: true }); await flushPromises()
    expect(authorizing).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.retry-details').text()).toContain('转交')
    expect(wrapper.get('.retry-details').text()).toContain('原被评估人')
    expect(wrapper.get('.retry-details').text()).toContain('接收人（R1）')
    expect(wrapper.get('.retry-details').text()).toContain('3:12')
    expect(wrapper.get('.retry-details').text()).not.toContain('新对象')
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    await wrapper.findAll('button').find(button => button.text() === '重试未确认项')!.trigger('click'); await flushPromises()
    expect(authorizing).toHaveBeenCalledTimes(3)
    expect(authorizing.mock.calls[2]).toEqual(unknownCall)
    expect(authorizing.mock.calls.filter(call => call[1] === 11)).toHaveLength(1)
    expect(wrapper.emitted('completed')?.[0]).toEqual([2, '', 'transfer-batch', 0])
    wrapper.unmount(); candidates.mockRestore(); authorizing.mockRestore()
  })

  it('restores a closed calibration form after a partial timeout and retries only the original unknown item', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { default: Select } = await import('./PerformanceSearchSelect.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const tasks = [11, 12].map(task_id => ({ project_id: 3, task_id, employee_no: `E${task_id}`, source_authorization_id: task_id + 10 }))
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidatesBatch').mockResolvedValue(tasks.map(task => ({ ...task, candidates: [{ employee_no: 'R', display_name: '接收人' }] })))
    let timeout!: (error: Error) => void
    const writing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValueOnce({ id: 51, task_id: 11 }).mockImplementationOnce(() => new Promise((_resolve, reject) => { timeout = reject })).mockResolvedValueOnce({ id: 52, task_id: 12 })
    const wrapper = mount(Dialog, { props: { modelValue: true, calibration: true, action: 'AUTHORIZE', tasks }, global: { stubs: { teleport: true } } })
    try {
      await wrapper.setProps({ 'onUpdate:modelValue': (modelValue: boolean) => { void wrapper.setProps({ modelValue }) } })
      await flushPromises()
      wrapper.getComponent(Select).vm.$emit('update:modelValue', 'R')
      await wrapper.get('input[value="ALL"]').setValue(true)
      await wrapper.get('.performance-dialog__footer .performance-button--primary').trigger('click'); await flushPromises()
      expect(wrapper.props('modelValue')).toBe(false)
      expect(writing).toHaveBeenCalledTimes(2)
      const [success, unknown] = writing.mock.calls
      expect(unknown[5]?.idempotency_key).toEqual(expect.any(String))
      expect(unknown[5]?.idempotency_key).not.toBe(success[5]?.idempotency_key)
      timeout(new Error('timeout')); await flushPromises()
      expect(wrapper.emitted('completed')).toBeUndefined()
      expect(wrapper.props('modelValue')).toBe(true)
      expect(wrapper.text()).toContain('其余结果未确认')
      expect(wrapper.get('.retry-details').text()).toContain('E12')
      expect(wrapper.get('.retry-details').text()).not.toContain('E11')
      await wrapper.setProps({ modelValue: false }); await wrapper.setProps({ modelValue: true })
      expect(writing).toHaveBeenCalledTimes(2)
      expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
      await wrapper.findAll('button').find(button => button.text() === '重试未确认项')!.trigger('click'); await flushPromises()
      expect(writing.mock.calls.slice(2)).toEqual([[...unknown.slice(0, 6), { ...unknown[6], 'X-Request-Attempt': 'retry' }]])
      expect(wrapper.props('modelValue')).toBe(false)
      expect(wrapper.emitted('completed')).toEqual([[2, '', 51, 0]])
    } finally { wrapper.unmount(); candidates.mockRestore(); writing.mockRestore() }
  })

  it('keeps an uncertain operation separate from the next confirmed batch', async () => {
    const { useTaskDelegationRequests } = await import('./useTaskDelegationRequests')
    const { projectManagementApi } = await import('@/api/performance')
    const completed = vi.fn()
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask')
      .mockImplementation(async (_projectId, taskId, _action, _recipient, _reason, options) => ({ id: taskId, task_id: taskId, status: 'ACTIVE', batch_id: options?.batch_key }))
      .mockRejectedValueOnce(new Error('unknown'))
    const requests = useTaskDelegationRequests(completed, vi.fn())
    const request = (task_id: number) => ({ project_id: 3, task_id, action: 'AUTHORIZE' as const, recipient: 'R1', options: { notify_original: false } })
    try {
      await requests.submit([request(11), request(12)])
      const first = authorizing.mock.calls[0]
      expect(requests.isUncertain([request(11), request(13)])).toBe(true)
      await requests.submit([request(11), request(13)])
      expect(authorizing).toHaveBeenCalledTimes(1)
      await requests.retry()
      expect(authorizing.mock.calls[1]).toEqual(first)
      expect(authorizing.mock.calls[2][5]?.batch_key).toBe(first[5]?.batch_key)
      expect(completed).toHaveBeenLastCalledWith(2, '', first[5]?.batch_key, 0)
      await requests.submit([request(11), request(13)])
      const secondKey = authorizing.mock.calls[3][5]?.batch_key
      expect(secondKey).not.toBe(first[5]?.batch_key)
      expect(authorizing.mock.calls[4][5]?.batch_key).toBe(secondKey)
      const calibration = useTaskDelegationRequests(vi.fn(), vi.fn(), false)
      await calibration.submit([request(14), request(15)])
      expect(authorizing.mock.calls.slice(-2).every(call => call[5]?.batch_key === undefined)).toBe(true)
    } finally { authorizing.mockRestore() }
  })

  it('does not confirm mismatched calibration receipts or replay an overlapping selection as a new operation', async () => {
    const { useTaskDelegationRequests } = await import('./useTaskDelegationRequests')
    const { projectManagementApi } = await import('@/api/performance')
    const completed = vi.fn(), failed = vi.fn()
    const runner = useTaskDelegationRequests(completed, failed, false)
    const request = (task_id: number) => ({ project_id: 3, task_id, action: 'AUTHORIZE' as const, recipient: 'R', options: { notify_original: true } })
    const writing = vi.spyOn(projectManagementApi, 'authorizeTask').mockResolvedValueOnce({ id: 51, task_id: 11 }).mockResolvedValueOnce({ id: 51, task_id: 11 }).mockResolvedValueOnce({ id: 53, task_id: 13 }).mockResolvedValueOnce({ id: 52, task_id: 12 })
    try {
      await runner.submit([request(11), request(11), request(12)])
      expect(completed).not.toHaveBeenCalled()
      expect(failed).toHaveBeenCalledOnce()
      await runner.submit([request(12), request(13)])
      expect(writing.mock.calls.map(call => call[1])).toEqual([11, 12])
      await runner.submit([request(13)])
      await runner.retry()
      const firstUnknown = writing.mock.calls[1]
      expect(writing.mock.calls[3]).toEqual([...firstUnknown.slice(0, 6), { ...firstUnknown[6], 'X-Request-Attempt': 'retry' }])
      expect(completed.mock.calls.map(call => call[0])).toEqual([1, 2])
    } finally { writing.mockRestore() }
  })

  it('uses a new key when the recipient or options change while preserving the original unknown retry', async () => {
    const { useTaskDelegationRequests } = await import('./useTaskDelegationRequests')
    const { projectManagementApi } = await import('@/api/performance')
    const authorizing = vi.spyOn(projectManagementApi, 'authorizeTask').mockRejectedValue(new Error('unknown'))
    const requests = useTaskDelegationRequests(vi.fn(), vi.fn())
    const request = { project_id: 3, task_id: 11, action: 'AUTHORIZE' as const, recipient: 'R1', options: { notify_original: true } }
    await requests.submit([request])
    const original = authorizing.mock.calls[0]
    await requests.submit([{ ...request, recipient: 'R2' }])
    await requests.submit([{ ...request, options: { notify_original: false } }])
    expect(new Set(authorizing.mock.calls.map(call => call[5]?.idempotency_key)).size).toBe(3)
    await requests.submit([request])
    expect(authorizing.mock.calls[3]).toEqual(original)
    authorizing.mockRestore()
  })

  it('does not fall back to a whole task when the supplied task map is empty', async () => {
    const { default: Dialog } = await import('./PerformanceTaskDelegationDialog.vue')
    const { projectManagementApi } = await import('@/api/performance')
    const candidates = vi.spyOn(projectManagementApi, 'delegationCandidates')
    const wrapper = mount(Dialog, { props: { modelValue: true, action: 'AUTHORIZE', tasks: [{ task_id: 11, project_id: 3, task_map: [] }] }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(candidates).not.toHaveBeenCalled()
    expect(wrapper.get('.performance-dialog__footer .performance-button--primary').attributes('disabled')).toBeDefined()
    wrapper.unmount(); candidates.mockRestore()
  })
})
