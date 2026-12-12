import { flushPromises, mount, enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { fetchPerformanceColumnPreference, projectManagementApi, type PerformanceColumnPreferenceScope, type PerformanceMemberFilterField as MemberFilterField, type ProjectMember, type ProjectMemberPage } from '@/api/performance'
import PerformanceMemberFilter from './PerformanceMemberFilter.vue'
import PerformanceMemberFilterValue from './PerformanceMemberFilterValue.vue'
import PerformanceMemberFilterField from './PerformanceMemberFilterField.vue'
import PerformanceMemberFilterPresets from './PerformanceMemberFilterPresets.vue'
import ProjectMemberListPanel from './ProjectMemberListPanel.vue'
import PerformanceWorkspaceFilter from './PerformanceWorkspaceFilter.vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformanceExportButton from './PerformanceExportButton.vue'
import PerformanceDateRangeField from './PerformanceDateRangeField.vue'
import dateRangeSource from './PerformanceDateRangeField.vue?raw'
import PerformanceOrganizationSelect from './PerformanceOrganizationSelect.vue'
import PerformanceSelectShell from './PerformanceSelectShell.vue'
import { ElDatePicker } from 'element-plus'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { getPerformanceFilterConditions, performanceFilterConditionsRevision } from '@/api/performanceFieldSettings'
import { providePerformanceFilterPreparation } from '@/composables/usePerformanceWorkspaceFilters'
import { createFieldSettingsPreview } from './performanceFieldSettings'

enableAutoUnmount(afterEach)
vi.mock('@/api/performanceFieldSettings', async () => ({ getPerformanceFilterConditions: vi.fn(), performanceFilterConditionsRevision: (await import('vue')).ref(0) }))
vi.mock('@/api/performance', async () => {
  const actual = await vi.importActual<typeof import('@/api/performance')>('@/api/performance')
  return { ...actual, fetchPerformanceColumnPreference: vi.fn(), projectManagementApi: { ...actual.projectManagementApi, cycleMemberFilterOptions: vi.fn(), cycleMemberFilterPresets: vi.fn(), saveCycleMemberFilterPreset: vi.fn(), deleteCycleMemberFilterPreset: vi.fn(), cycleMembers: vi.fn(), cycleExportMembers: vi.fn() } }
})
const field: MemberFilterField = { key: 'rating:configured', label: '当前周期绩效结果/动态评级', kind: 'select', operators: [{ value: 'in', label: '包含' }, { value: 'not_in', label: '不包含' }], options: [{ value: 'option-id', label: '3星', subLabel: '符合预期' }] }
const applied = { logic: 'and' as const, conditions: [{ key: field.key, op: 'in' as const, values: ['option-id'] }] }
const Popover = defineComponent({ props: ['visible'], template: '<div v-if="visible"><slot /></div>' })
function mountFilter(modelValue: import('@/api/performance').PerformanceMemberFilters = applied) {
  return mount(PerformanceMemberFilter, { props: { visible: true, anchor: document.body, cycleId: 1, modelValue, contextKey: 'role-a' }, global: { stubs: { PerformancePopover: Popover } } })
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields: [field] })
  vi.mocked(projectManagementApi.cycleMemberFilterPresets).mockResolvedValue({ items: [] })
  vi.mocked(projectManagementApi.cycleMembers).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
  vi.mocked(projectManagementApi.cycleExportMembers).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
  vi.mocked(getPerformanceFilterConditions).mockResolvedValue(createFieldSettingsPreview().default_filter_condition.filter_conditions)
})

describe('cycle member advanced filters', () => {
  it('shows one spinner until rows and authorized columns are ready, then keeps the header during refresh', async () => {
    const scope: PerformanceColumnPreferenceScope = { cycle_ref: 7, scene: 'management', role_key: 'project_admin' }
    const schema = { columns: [{ key: 'name', label: '姓名', sortable: true }, { key: 'department', label: '所属部门' }], allowed_column_keys: ['name', 'department'], default_column_keys: ['name', 'department'], locked_column_keys: ['name'], sort_keys: ['name'] }
    const member = { id: 1, root_review_id: 1, employee_no: 'E1', display_name: '首行员工' } as ProjectMember
    let resolveColumns!: (value: Awaited<ReturnType<typeof fetchPerformanceColumnPreference>>) => void
    vi.mocked(fetchPerformanceColumnPreference).mockImplementationOnce(() => new Promise(done => { resolveColumns = done }))
    vi.mocked(projectManagementApi.cycleMembers).mockResolvedValueOnce({ ...schema, items: [member], total: 1, page: 1, page_size: 50 })
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 7, preferenceScope: scope, stableLoading: true, fillSurface: true, showExport: false } })
    await flushPromises()
    expect(fetchPerformanceColumnPreference).toHaveBeenCalledWith(scope)
    expect(vi.mocked(fetchPerformanceColumnPreference).mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(projectManagementApi.cycleMembers).mock.invocationCallOrder[0])
    expect(wrapper.findAll('[role="progressbar"]')).toHaveLength(1)
    expect(wrapper.classes()).toContain('member-list-panel--fill-surface')
    expect(wrapper.find('thead').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('首行员工')
    resolveColumns({ ...schema, column_keys: ['name'] })
    await flushPromises()
    const heading = wrapper.get('thead').element
    expect(wrapper.findAll('thead th')).toHaveLength(2)
    expect(wrapper.text()).toContain('首行员工')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)

    let resolvePage!: (value: ProjectMemberPage) => void
    vi.mocked(projectManagementApi.cycleMembers).mockImplementationOnce(() => new Promise(done => { resolvePage = done }))
    await wrapper.get('thead button').trigger('click')
    expect(wrapper.get('thead').element).toBe(heading)
    expect(wrapper.findAll('tbody [role="progressbar"]')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('首行员工')
    resolvePage({ ...schema, items: [{ ...member, display_name: '刷新员工' }], total: 1, page: 1, page_size: 50 })
    await flushPromises()
    expect(wrapper.get('thead').element).toBe(heading)
    expect(wrapper.text()).toContain('刷新员工')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
  })

  it.each([true, false])('uses the parent surface layout only when opted in (%s)', async fillSurface => {
    const emptyPage = { items: [], total: 0, page: 1, page_size: 50 }
    let resolvePage!: (value: ProjectMemberPage) => void
    vi.mocked(projectManagementApi.cycleMembers).mockImplementation(() => new Promise(done => { resolvePage = done }))
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 7, stableLoading: true, fillSurface, showExport: false } })
    expect(wrapper.classes().includes('member-list-panel--fill-surface')).toBe(fillSurface)
    expect(wrapper.find('.member-entry-loading').exists()).toBe(true)
    expect(wrapper.find('thead').exists()).toBe(false)
    resolvePage(emptyPage)
    await flushPromises()
    expect(wrapper.find('.member-entry-loading').exists()).toBe(false)
    expect(wrapper.text()).toContain('暂无成员')
    expect(wrapper.classes().includes('member-list-panel--fill-surface')).toBe(fillSurface)
  })

  it.each([
    { variant: 'default', stableLoading: true, preserveFilterHeight: true, reserve: true },
    { variant: 'default', stableLoading: true, preserveFilterHeight: false, reserve: false },
    { variant: 'review', stableLoading: true, preserveFilterHeight: false, reserve: true },
    { variant: 'embedded', stableLoading: true, preserveFilterHeight: false, reserve: true },
    { variant: 'review', stableLoading: false, preserveFilterHeight: false, reserve: false },
    { variant: 'drilldown', stableLoading: true, preserveFilterHeight: false, reserve: false },
  ] as const)('reserves the filter height for $variant (stable=$stableLoading, opt-in=$preserveFilterHeight)', async ({ variant, stableLoading, preserveFilterHeight, reserve }) => {
    const member = { id: 1, root_review_id: 1, employee_no: 'E1', display_name: '筛选前成员' } as ProjectMember
    const filters = { logic: 'and' as const, conditions: [] }
    vi.mocked(projectManagementApi.cycleMembers).mockResolvedValueOnce({ items: [member], total: 1, page: 1, page_size: 50 })
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 7, filters, variant, preserveFilterHeight, stableLoading, showExport: false } })
    expect(wrapper.find('.member-entry-loading').exists()).toBe(stableLoading)
    expect(wrapper.find('.member-entry-loading--team').exists()).toBe(stableLoading && (variant === 'review' || variant === 'embedded'))
    expect(wrapper.find('.member-filter-refresh').exists()).toBe(false)
    await flushPromises()
    const heading = wrapper.get('thead').element
    vi.spyOn(wrapper.get('tbody').element, 'getBoundingClientRect').mockReturnValue({ height: 450, top: 0, bottom: 450 } as DOMRect)
    let resolvePage!: (value: ProjectMemberPage) => void
    vi.mocked(projectManagementApi.cycleMembers).mockImplementationOnce(() => new Promise(done => { resolvePage = done }))
    await wrapper.setProps({ filters: applied })
    expect(wrapper.get('thead').element).toBe(heading)
    expect(wrapper.find('.member-filter-refresh').exists()).toBe(reserve)
    expect((wrapper.get('.performance-management-table').element as HTMLElement).style.getPropertyValue('--performance-member-filter-body-height')).toBe(reserve ? '450px' : '')
    expect(wrapper.text()).not.toContain(member.display_name)
    expect(wrapper.findAll('tbody [role="progressbar"]')).toHaveLength(stableLoading ? 1 : 0)
    resolvePage({ items: [], total: 0, page: 1, page_size: 50 })
    await flushPromises()
    expect(wrapper.find('.member-filter-refresh').exists()).toBe(false)
    expect(wrapper.text()).toContain(variant === 'drilldown' ? '暂无人员' : '暂无成员')
  })

  it('keeps the spinner in the visible part of a team list until the latest filter settles', async () => {
    const viewport = document.createElement('div')
    viewport.style.overflowY = 'auto'
    vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 200, bottom: 450 } as DOMRect)
    const empty = { items: [], total: 0, page: 1, page_size: 50 }
    let finishOld!: (value: ProjectMemberPage) => void
    let denyLatest!: (cause: unknown) => void
    const provider = vi.fn().mockResolvedValueOnce(empty)
      .mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve }))
      .mockImplementationOnce(() => new Promise((_, reject) => { denyLatest = reject }))
    const wrapper = mount(ProjectMemberListPanel, { attachTo: viewport, props: { projectId: 0, cycleId: 7, filters: { logic: 'and', conditions: [] }, variant: 'review', stableLoading: true, provider, showExport: false } })
    await flushPromises()
    vi.spyOn(wrapper.get('tbody').element, 'getBoundingClientRect').mockReturnValue({ height: 900, top: -100, bottom: 800 } as DOMRect)
    await wrapper.setProps({ filters: applied })
    await wrapper.setProps({ filters: { logic: 'and', conditions: [] } })
    finishOld(empty)
    await flushPromises()
    const style = (wrapper.get('.member-filter-refresh').element as HTMLElement).style
    expect(style.getPropertyValue('--performance-member-filter-spinner-center')).toBe('425px')
    expect(style.getPropertyValue('--performance-member-filter-body-height')).toBe('900px')
    denyLatest({ response: { status: 403 } })
    await flushPromises()
    expect(wrapper.find('.member-filter-refresh').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('你没有当前成员范围的访问权限')
  })

  it.each([true, false])('keeps fallback columns hidden after a column-preference rejection and until retry succeeds (stableLoading=%s)', async stableLoading => {
    const scope: PerformanceColumnPreferenceScope = { cycle_ref: 7, scene: 'management' }
    const member = { id: 1, root_review_id: 1, employee_no: 'E1', display_name: '重试后显示的成员' } as ProjectMember
    vi.mocked(projectManagementApi.cycleMembers).mockResolvedValueOnce({ items: [member], total: 1, page: 1, page_size: 50 })
    let resolveColumns!: (value: Awaited<ReturnType<typeof fetchPerformanceColumnPreference>>) => void
    vi.mocked(fetchPerformanceColumnPreference).mockRejectedValueOnce({ response: { status: 403 } }).mockImplementationOnce(() => new Promise(done => { resolveColumns = done }))
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 7, preferenceScope: scope, stableLoading } })
    await flushPromises()
    const alert = wrapper.get('[role="alert"]')
    expect(alert.text()).toContain('列设置加载失败')
    expect(wrapper.find('thead').exists()).toBe(false)
    expect(wrapper.text()).not.toContain(member.display_name)
    expect(wrapper.getComponent(PerformanceExportButton).props('disabled')).toBe(true)
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    await alert.get('button').trigger('click')
    expect(wrapper.find('thead').exists()).toBe(false)
    expect(wrapper.getComponent(PerformanceExportButton).props('disabled')).toBe(true)
    expect(wrapper.findAll('[role="progressbar"]')).toHaveLength(1)
    resolveColumns({ column_keys: ['name'], columns: [{ key: 'name', label: '姓名' }], allowed_column_keys: ['name'], default_column_keys: ['name'], locked_column_keys: ['name'], sort_keys: [] })
    await flushPromises()
    expect(wrapper.get('thead').text()).toContain('姓名')
    expect(wrapper.get('thead').text()).not.toContain('职级')
    expect(wrapper.text()).toContain(member.display_name)
    expect(wrapper.getComponent(PerformanceExportButton).props('disabled')).toBe(false)
    expect(projectManagementApi.cycleMembers).toHaveBeenCalledTimes(1)
  })

  it('delays the quiet candidate spinner and keeps failure recovery visible', async () => {
    vi.useFakeTimers()
    try {
      const level = { ...field, key: 'position_level', label: '职级', options: [] }
      let fail!: (error: Error) => void
      const provider = vi.fn().mockImplementationOnce(() => new Promise((_resolve, reject) => { fail = reject }))
        .mockResolvedValue({ fields: [{ ...level, options: [{ value: 'P5', label: 'P5' }] }] })
      const value = mount(PerformanceMemberFilterValue, { props: { modelValue: [], field: level, cycleId: 1, optionsProvider: provider, quietLoading: true }, attachTo: document.body })
      value.getComponent(PerformanceSelectShell).vm.openMenu()
      await vi.advanceTimersByTimeAsync(149)
      const dropdown = () => document.querySelector('[role="listbox"][aria-label="职级选项"]')!
      expect(dropdown().textContent).toBe('')
      expect(dropdown().querySelector('[role="progressbar"]')).toBeNull()
      await vi.advanceTimersByTimeAsync(1)
      expect(dropdown().querySelector('[role="progressbar"]')?.getAttribute('aria-label')).toBe('正在加载选项')
      expect(dropdown().textContent).toBe('')
      fail(new Error('offline'))
      await flushPromises()
      expect(dropdown().querySelector('[role="alert"]')?.textContent).toContain('选项加载失败')
      dropdown().querySelector('button')!.click()
      await flushPromises()
      expect(provider).toHaveBeenCalledTimes(2)
      const options = value.emitted('options-loaded')?.[0]?.[0] as MemberFilterField['options']
      await value.setProps({ loadedOptions: options })
      expect(dropdown().textContent).toContain('P5')
      expect(dropdown().querySelector('[role="progressbar"]')).toBeNull()
      value.unmount()
    } finally { vi.useRealTimers() }
  })

  it('uses scoped field/person candidates and never mounts management presets or falls back on rejection', async () => {
    vi.useFakeTimers()
    try {
      const person = { ...field, key: 'name', kind: 'person' as const, label: '人员', options: [] }
      const optionsProvider = vi.fn().mockResolvedValue({ fields: [person] })
      const wrapper = mount(PerformanceMemberFilter, { props: { visible: true, anchor: document.body, cycleId: 7, modelValue: { logic: 'and', conditions: [{ key: 'name', op: 'in', values: [] }] }, contextKey: 'calibration-a', optionsProvider }, global: { stubs: { PerformancePopover: Popover } } })
      await flushPromises()
      expect(optionsProvider).toHaveBeenCalledWith()
      expect(wrapper.findComponent(PerformanceMemberFilterPresets).exists()).toBe(false)
      const value = wrapper.getComponent(PerformanceMemberFilterValue)
      expect(value.props('optionsProvider')).toBe(optionsProvider)
      optionsProvider.mockResolvedValueOnce({ fields: [{ ...person, options: [{ value: 'E1', label: '范围员工' }] }] })
      value.getComponent(PerformanceSearchSelect).vm.$emit('search', '范围')
      await vi.advanceTimersByTimeAsync(250); await flushPromises()
      expect(optionsProvider).toHaveBeenLastCalledWith('name', '范围')
      expect(value.getComponent(PerformanceSearchSelect).props('options')).toEqual([{ value: 'E1', label: '范围员工', showAvatar: true }])
      const denied = vi.fn().mockRejectedValue({ response: { status: 403 } })
      await wrapper.setProps({ contextKey: 'calibration-b', optionsProvider: denied }); await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('没有当前成员范围的筛选权限')
      expect(projectManagementApi.cycleMemberFilterOptions).not.toHaveBeenCalled()
      expect(projectManagementApi.cycleMemberFilterPresets).not.toHaveBeenCalled()
      wrapper.unmount()
    } finally { vi.useRealTimers() }
  })

  it('enables embedded provider filters and sends them to the provider instead of management APIs', async () => {
    const provider = vi.fn().mockResolvedValue({ items: [], total: 0 })
    const optionsProvider = vi.fn().mockResolvedValue({ fields: [field] })
    const searchPeople = vi.spyOn(projectManagementApi, 'searchCyclePeople')
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 1, cycleId: 7, variant: 'embedded', provider, filterOptionsProvider: optionsProvider, showExport: false }, global: { stubs: { PerformancePopover: Popover, PerformanceManagementTable: true } } })
    await flushPromises()
    const button = wrapper.findAll('button').find(button => button.text() === '筛选')!
    await button.trigger('click'); await flushPromises()
    const filter = wrapper.getComponent(PerformanceMemberFilter)
    expect(filter.props('visible')).toBe(true)
    expect(filter.props('cycleId')).toBe(7)
    await filter.findAll('button').find(button => button.text().includes('添加条件'))!.trigger('click'); await flushPromises()
    filter.getComponent(PerformanceMemberFilterField).vm.$emit('update:modelValue', field.key)
    await flushPromises()
    filter.getComponent(PerformanceMemberFilterValue).vm.$emit('update:modelValue', ['option-id'])
    await filter.get('form').trigger('submit'); await flushPromises()
    expect(provider).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, pageSize: 50, filters: applied }))
    expect(projectManagementApi.cycleMembers).not.toHaveBeenCalled()
    expect(projectManagementApi.cycleMemberFilterOptions).not.toHaveBeenCalled()
    expect(projectManagementApi.cycleMemberFilterPresets).not.toHaveBeenCalled()
    expect(searchPeople).not.toHaveBeenCalled()
  })
  it('does not let review context bypass a provider detail denial on real row clicks', async () => {
    const row = { id: 501, task_id: 101, root_review_id: 501, project_id: 1, employee_no: 'E1', display_name: '范围员工', can_view_detail: false }
    const provider = vi.fn().mockResolvedValue({ items: [row], total: 1 })
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 1, provider, reviewContext: { nodeId: 'calibration', phaseId: 'phase', state: 'all' }, showExport: false } })
    await flushPromises()
    await wrapper.get('.ui-table__row:not(.ui-table__row--state)').trigger('click')
    expect(wrapper.emitted('select-member')).toBeUndefined()
  })

  it('only exposes server-provided fields and cancels without applying drafts', async () => {
    const wrapper = mountFilter()
    await flushPromises()
    expect(wrapper.findComponent(PerformanceMemberFilterField).props('fields')).toEqual([field])
    expect(wrapper.text()).not.toContain('历史周期绩效结果')
    wrapper.findComponent(PerformanceMemberFilterValue).vm.$emit('update:modelValue', [])
    await wrapper.findAll('button').find(button => button.text() === '取消')!.trigger('click')
    expect(wrapper.emitted('apply')).toBeUndefined()
    expect(applied.conditions[0].values).toEqual(['option-id'])
  })
  it('clears a searched rating and applies its option ID with the original relation and operator', async () => {
    const wrapper = mountFilter({ logic: 'and', conditions: [{ key: field.key, op: 'in', values: [] }] })
    await flushPromises()
    wrapper.findAllComponents(PerformanceSearchSelect)[0].vm.$emit('update:modelValue', 'or')
    wrapper.findAllComponents(PerformanceSearchSelect)[1].vm.$emit('update:modelValue', 'not_in')
    await flushPromises()
    const value = wrapper.getComponent(PerformanceMemberFilterValue)
    const input = value.get<HTMLInputElement>('[role="combobox"]')
    value.getComponent(PerformanceSelectShell).vm.openMenu()
    await input.setValue('符合')
    const option = document.querySelector<HTMLButtonElement>(`[aria-label="${field.label}选项"] button[role="option"]`)!
    expect(option.textContent).toContain('3星')
    option.click()
    await flushPromises()
    expect(input.element.value).toBe('')
    expect(input.attributes('aria-expanded')).toBe('true')
    expect(projectManagementApi.cycleMemberFilterOptions).toHaveBeenCalledTimes(1)
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([{ logic: 'or', conditions: [{ key: field.key, op: 'not_in', values: ['option-id'] }] }])
  })
  it('clears only selected values, keeps relation, fields and operators, and applies no filters', async () => {
    const wrapper = mountFilter({ logic: 'or', conditions: [{ key: field.key, op: 'not_in', values: ['option-id'] }] })
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '清除已选内容')!.trigger('click')
    expect(wrapper.getComponent(PerformanceMemberFilterField).props('modelValue')).toBe(field.key)
    const relationAndOperator = wrapper.findAllComponents(PerformanceSearchSelect).filter(item => !item.props('multiple'))
    expect(relationAndOperator.map(item => item.props('modelValue'))).toEqual(['or', 'not_in'])
    expect(wrapper.getComponent(PerformanceMemberFilterValue).props('modelValue')).toEqual([])
    expect(wrapper.emitted('apply')).toBeUndefined()
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([{ logic: 'or', conditions: [] }])
  })
  it('can clear a partial date even though it is not an applied condition', async () => {
    const dateField: MemberFilterField = { ...field, key: 'hire_date', label: '入职日期', kind: 'date' }
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields: [dateField] })
    const wrapper = mountFilter({ logic: 'and', conditions: [{ key: 'hire_date', op: 'in', values: ['2026-01-01'] }] })
    await flushPromises()
    const clear = wrapper.findAll('button').find(button => button.text() === '清除已选内容')!
    expect(clear.attributes('disabled')).toBeUndefined()
    await clear.trigger('click')
    expect(wrapper.getComponent(PerformanceDateRangeField).props('modelValue')).toEqual([])
  })
  it.each([['direct_supervisor', '直属上级'], ['supervisors', '上级'], ['hrbp', 'HRBP'], ['name', '人员']])('rehydrates saved %s without interaction and caches confirmed names on reopen', async (key, label) => {
    const person: MemberFilterField = { ...field, key, label, kind: 'person', resolve_selected: true, options: [] }
    const response = (options: MemberFilterField['options']) => ({ fields: [{ ...person, options }] })
    let resolve!: (value: ReturnType<typeof response>) => void
    const api = vi.mocked(projectManagementApi.cycleMemberFilterOptions)
    api.mockResolvedValueOnce(response([])).mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const saved = { logic: 'and' as const, conditions: [{ key, op: 'in' as const, values: ['E10', 'E99'] }] }
    const wrapper = mountFilter(saved)
    await flushPromises()
    expect(api).toHaveBeenCalledWith(1, key, undefined, ['E10', 'E99'])
    const value = () => wrapper.findAllComponents(PerformanceMemberFilterValue).find(item => item.props('field').key === key)!
    expect(value().text()).toContain('正在获取姓名')
    expect(value().text()).not.toMatch(/人员信息不可用|E10|E99/)
    expect(value().getComponent(PerformanceSearchSelect).props('options')).toEqual([])
    expect(value().find('.ui-person-avatar').exists()).toBe(false)
    resolve(response([{ value: 'E10', label: '周期快照姓名', avatar_url: '/avatar/e10', avatar_fallback_text: '陈' }, { value: 'E99', label: '人员信息不可用', avatar_url: '/avatar/unavailable' }]))
    await flushPromises()
    expect(value().text()).toContain('周期快照姓名')
    const tags = () => value().get('.performance-select-shell__content')
    expect(tags().findAll('.ui-person-avatar img').map(img => img.attributes('src'))).toEqual(['/avatar/e10'])
    expect(value().text()).toContain('人员信息不可用')
    expect(value().text()).not.toMatch(/E10|E99/)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([saved])
    await wrapper.setProps({ visible: false })
    api.mockResolvedValueOnce(response([]))
    await wrapper.setProps({ visible: true })
    expect(value().text()).toContain('周期快照姓名')
    expect(api).toHaveBeenLastCalledWith(1, key, undefined, ['E99'])
    await flushPromises()
    expect(tags().findAll('.ui-person-avatar')).toHaveLength(1)
    const image = tags().get('.ui-person-avatar img')
    expect(image.attributes('src')).toBe('/avatar/e10')
    await image.trigger('error')
    expect(tags().get('.ui-person-avatar').text()).toBe('陈')
  })

  it('uses employee-specific candidate avatars for same-name people and keeps the selected avatar on the tag', async () => {
    vi.useFakeTimers()
    try {
      const person = { ...field, key: 'name', label: '人员', kind: 'person' as const, resolve_selected: true, options: [] }
      const options = [{ value: 'E1', label: '同名', avatar_url: '/avatar/e1' }, { value: 'E2', label: '同名', avatar_url: '/avatar/e2' }, { value: 'E3', label: '同名' }]
      const provider = vi.fn().mockResolvedValue({ fields: [{ ...person, options }] })
      const wrapper = mount(PerformanceMemberFilterValue, { attachTo: document.body, props: { cycleId: 1, field: person, modelValue: [], optionsProvider: provider } })
      wrapper.getComponent(PerformanceSelectShell).vm.openMenu()
      await wrapper.get('input[role="combobox"]').setValue('同名')
      await vi.advanceTimersByTimeAsync(250); await flushPromises()
      const candidates = document.querySelectorAll<HTMLElement>('[aria-label="人员选项"] [role="option"]')
      expect(Array.from(candidates, row => row.querySelector('img')?.getAttribute('src'))).toEqual(['/avatar/e1', '/avatar/e2', undefined])
      expect(candidates[2].querySelector('.ui-person-avatar__icon')).not.toBeNull()
      candidates[1].click()
      expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([['E2']])
      await wrapper.setProps({ modelValue: ['E2'] })
      expect(wrapper.get('.ui-person-avatar img').attributes('src')).toBe('/avatar/e2')
      expect(provider.mock.calls).toEqual([['name', '同名']])
    } finally { vi.useRealTimers() }
  })

  it('retries failed name lookups without treating unknown IDs as unavailable', async () => {
    const person: MemberFilterField = { ...field, key: 'name', label: '人员', kind: 'person', resolve_selected: true, options: [] }
    const provider = vi.fn().mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce({ fields: [{ ...person, options: [{ value: 'E10', label: '重试后姓名' }] }] })
    const wrapper = mount(PerformanceMemberFilterValue, { props: {
      modelValue: ['E10'], field: person, cycleId: 1, optionsProvider: provider,
      loadedOptions: [{ value: 'E10', label: '人员信息不可用' }],
    } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('已选人员姓名加载失败')
    expect(wrapper.text()).not.toMatch(/人员信息不可用|E10/)
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(provider.mock.calls).toEqual([['name', undefined, ['E10']], ['name', undefined, ['E10']]])
    expect(wrapper.text()).toContain('重试后姓名')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })
  it('rehydrates a loaded preset and drops cached names when the scope changes', async () => {
    const person: MemberFilterField = { ...field, key: 'name', label: '人员', kind: 'person', resolve_selected: true, options: [] }
    const saved = { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E10'] }] }
    const api = vi.mocked(projectManagementApi.cycleMemberFilterOptions)
    api.mockResolvedValue({ fields: [person] })
    vi.mocked(projectManagementApi.cycleMemberFilterPresets).mockResolvedValue({ items: [{ id: 1, name: '人员预设', filters: saved }] })
    const wrapper = mountFilter({ logic: 'and', conditions: [] })
    await flushPromises()
    const selectPreset = async () => {
      await wrapper.findAll('button').find(button => button.text().includes('已存条件'))!.trigger('click')
      await wrapper.findAll('button').find(button => button.text() === '人员预设')!.trigger('click')
    }
    api.mockResolvedValueOnce({ fields: [{ ...person, options: [{ value: 'E10', label: '原范围姓名', avatar_url: '/avatar/old-scope' }] }] })
    await selectPreset()
    await flushPromises()
    expect(wrapper.text()).toContain('原范围姓名')
    expect(wrapper.get('.ui-person-avatar img').attributes('src')).toBe('/avatar/old-scope')
    await wrapper.setProps({ contextKey: 'another-role' })
    await flushPromises()
    await selectPreset()
    await flushPromises()
    expect(api.mock.calls.filter(([, key]) => key === 'name')).toEqual([[1, 'name', undefined, ['E10']], [1, 'name', undefined, ['E10']]])
    expect(wrapper.text()).not.toContain('原范围姓名')
    expect(wrapper.find('.ui-person-avatar').exists()).toBe(false)
    expect(wrapper.text()).toContain('人员信息不可用')
  })
  it('shows department names before the organization tree has loaded', () => {
    const department: MemberFilterField = { ...field, key: 'department', label: '所属部门', kind: 'organization', value_format: 'department_path', options: [] }
    const wrapper = mount(PerformanceMemberFilterValue, { props: { field: department, cycleId: 1, modelValue: ['org:集团/研发/平台'] } })
    expect(wrapper.text()).toContain('平台')
    expect(wrapper.text()).not.toContain('org:')
  })
  it('renders exact department candidates as a tree and asks to reselect unresolved legacy names', async () => {
    const department: MemberFilterField = { ...field, key: 'department', label: '所属部门', kind: 'organization', value_format: 'department_path', options: [
      { value: 'org:集团', label: '集团', children: [{ value: 'org:集团/平台', label: '平台', children: [] }] },
    ] }
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields: [department] })
    const wrapper = mountFilter({ logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['平台'] }] })
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role="alert"]').text()).toContain('重新选择所属部门')
    const tree = wrapper.getComponent(PerformanceOrganizationSelect)
    expect(tree.props('nodes')[0].children[0]).toMatchObject({ value: 'org:集团/平台', label: '平台' })
    tree.vm.$emit('update:modelValue', ['org:集团/平台'])
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([{ logic: 'and', conditions: [{ key: 'department', op: 'in', values: ['org:集团/平台'] }] }])
  })
  it('keeps the form editable on a field-definition failure, retries in the picker and does not apply unverified conditions', async () => {
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockRejectedValueOnce(new Error('offline'))
    const wrapper = mountFilter()
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('apply')).toBeUndefined()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.findAll('button').find(button => button.text().includes('添加条件'))!.trigger('click')
    await flushPromises()
    const picker = document.body.querySelector<HTMLElement>('[aria-label="条件2字段选项"]')!
    expect(picker.querySelector('[role="alert"]')?.textContent).toContain('筛选字段加载失败')
    picker.querySelector<HTMLButtonElement>('button')!.click()
    await flushPromises()
    expect(picker.querySelector('[role="alert"]')).toBeNull()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  })
  it('omits incomplete date ranges without blocking confirmation, matching captured behavior', async () => {
    const dateField: MemberFilterField = { ...field, key: 'hire_date', label: '入职日期', kind: 'date' }
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields: [dateField] })
    const wrapper = mountFilter({ logic: 'and', conditions: [{ key: 'hire_date', op: 'in', values: ['2026-01-01'] }] })
    await flushPromises()
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([{ logic: 'and', conditions: [] }])
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })
  it('ignores a candidate response from the previous identity context', async () => {
    let resolve!: (value: { fields: MemberFilterField[] }) => void
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = mountFilter()
    await wrapper.setProps({ contextKey: 'role-b' })
    await flushPromises()
    resolve({ fields: [{ ...field, key: 'private-old-context', label: '旧范围字段' }] })
    await flushPromises()
    expect(wrapper.findComponent(PerformanceMemberFilterField).props('fields')).toEqual([field])
  })
  it('opens on the first click, blocks submission until fields load, and does not wait for default settings', async () => {
    const level = { ...field, key: 'position_level', label: '职级' }
    const department = { ...field, key: 'department', label: '直属部门' }
    const rules = createFieldSettingsPreview().default_filter_condition.filter_conditions
    const settings = ['level', 'directLeader'].map(key => ({ ...rules.find(rule => rule.filter_key === key)!, default: true }))
    let resolveFields!: (value: { fields: MemberFilterField[] }) => void
    let resolveSettings!: (value: typeof rules) => void
    const provider = vi.fn(() => new Promise<{ fields: MemberFilterField[] }>(done => { resolveFields = done }))
    vi.mocked(getPerformanceFilterConditions).mockReturnValueOnce(new Promise(done => { resolveSettings = done }))
    const wrapper = mount(defineComponent({
      components: { PerformanceWorkspaceFilter },
      setup() { providePerformanceFilterPreparation(() => 'review-scope', () => provider); return { provider } },
      template: '<PerformanceWorkspaceFilter :cycle-id="1" :options-provider="provider" />',
    }), { attachTo: document.body })
    const button = wrapper.get('.filter-button')
    expect(button.text()).toBe('筛选')
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    const dialog = document.body.querySelector<HTMLElement>('[aria-label="成员筛选"]')!
    expect(dialog.style.display).not.toBe('none')
    expect(dialog.querySelector('[role="status"]')?.textContent).toContain('正在加载可用字段')
    expect(dialog.querySelector('button[type="submit"]:disabled')).not.toBeNull()
    dialog.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }))
    expect(wrapper.getComponent(PerformanceMemberFilter).emitted('apply')).toBeUndefined()
    resolveFields({ fields: [level, department] }); await flushPromises()
    expect(dialog.querySelector('button[type="submit"]:enabled')).not.toBeNull()
    const fieldKeys = () => wrapper.findAllComponents(PerformanceMemberFilterField).map(row => row.props('modelValue'))
    expect(fieldKeys()).toEqual(['department', 'position_level'])
    resolveSettings(settings); await flushPromises()
    expect(fieldKeys()).toEqual(['position_level'])
    wrapper.getComponent(PerformanceMemberFilterField).vm.open(); await flushPromises()
    const picker = document.body.querySelector('[aria-label="条件1字段选项"]')!
    expect(picker.textContent).not.toContain('正在加载可用字段')
    expect(picker.querySelector('[role="option"]')?.textContent).toContain('职级')
    expect(provider).toHaveBeenCalledTimes(1)
  })

  it('keeps a draft edited with authorized fallback defaults when optional settings settle', async () => {
    const fields = [{ ...field, key: 'position_level', label: '职级' }]
    let resolveSettings!: (value: []) => void
    vi.mocked(getPerformanceFilterConditions).mockReturnValueOnce(new Promise(done => { resolveSettings = done }))
    const provider = vi.fn().mockResolvedValue({ fields })
    const wrapper = mount(defineComponent({
      components: { PerformanceWorkspaceFilter },
      setup() { providePerformanceFilterPreparation(() => 'review-scope', () => provider); return { provider } },
      template: '<PerformanceWorkspaceFilter :cycle-id="1" :options-provider="provider" />',
    }), { attachTo: document.body })
    await flushPromises()
    await wrapper.get('.filter-button').trigger('click')
    const dialog = document.body.querySelector<HTMLElement>('[aria-label="成员筛选"]')!
    wrapper.getComponent(PerformanceMemberFilterValue).vm.$emit('update:modelValue', ['option-id'])
    resolveSettings([]); await flushPromises()
    dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!.click()
    expect(wrapper.getComponent(PerformanceMemberFilter).emitted('apply')).toEqual([[{ logic: 'and', conditions: [{ key: 'position_level', op: 'in', values: ['option-id'] }] }]])
  })

  it('retries only fields inside the open dialog, rejects stale responses and keeps permission denials local', async () => {
    vi.mocked(getPerformanceFilterConditions).mockRejectedValueOnce(new Error('settings offline'))
    let resolveOld!: (value: { fields: MemberFilterField[] }) => void
    const provider = vi.fn()
      .mockReturnValueOnce(new Promise(done => { resolveOld = done }))
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce({ fields: [{ ...field, key: 'position_level', label: '职级' }] })
      .mockRejectedValueOnce({ response: { status: 403 } })
    const wrapper = mount(defineComponent({
      components: { PerformanceWorkspaceFilter }, props: { scope: { type: String, required: true } },
      setup(props) { providePerformanceFilterPreparation(() => props.scope || null, () => provider); return { provider } },
      template: '<PerformanceWorkspaceFilter :cycle-id="1" :context-key="scope" :options-provider="provider" />',
    }), { props: { scope: 'old' }, attachTo: document.body })
    const button = wrapper.get('.filter-button')
    const openFilter = () => button.trigger('click')
    const dialog = () => document.body.querySelector<HTMLElement>('[aria-label="成员筛选"]')!
    await openFilter()
    await wrapper.setProps({ scope: 'new' }); await flushPromises()
    expect(dialog().style.display).toBe('none')
    resolveOld({ fields: [field] }); await flushPromises()
    expect(button.text()).toBe('筛选')
    await openFilter()
    expect(dialog().querySelector('[role="alert"]')?.textContent).toContain('筛选字段加载失败')
    expect(dialog().querySelector('button[type="submit"]:disabled')).not.toBeNull()
    dialog().querySelector<HTMLButtonElement>('[aria-label="重试加载筛选字段"]')!.click(); await flushPromises()
    expect(dialog().style.display).not.toBe('none')
    expect(dialog().querySelector('button[type="submit"]:enabled')).not.toBeNull()
    expect(wrapper.findAllComponents(PerformanceMemberFilterField).map(row => row.props('modelValue'))).toEqual(['position_level'])
    expect(getPerformanceFilterConditions).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ scope: 'denied' }); await flushPromises()
    expect(button.attributes('disabled')).toBeUndefined()
    await openFilter()
    expect(dialog().querySelector('[role="alert"]')?.textContent).toContain('没有当前成员范围的筛选权限')
    expect(dialog().querySelector('button[type="submit"]:disabled')).not.toBeNull()
    expect(dialog().querySelector('[aria-label="重试加载筛选字段"]')).toBeNull()
    expect(wrapper.findAllComponents(PerformanceMemberFilterField)).toHaveLength(0)
    await wrapper.setProps({ scope: '' }); await openFilter()
    expect(dialog().querySelector('[role="status"]')?.textContent).toContain('当前范围暂无可用筛选')
    expect(provider).toHaveBeenCalledTimes(4)
  })

  it('prepares fields before opening the real popover and loads presets independently', async () => {
    vi.mocked(projectManagementApi.cycleMemberFilterPresets).mockResolvedValue({ items: [{ id: 1, name: '已准备方案', filters: applied }] })
    const wrapper = mount(PerformanceMemberFilter, { attachTo: document.body, props: { visible: false, anchor: null, cycleId: 1, modelValue: applied, contextKey: 'role-a' } })
    await flushPromises()
    const dialog = document.body.querySelector<HTMLElement>('[aria-label="成员筛选"]')!
    expect(dialog.style.display).toBe('none')
    expect(projectManagementApi.cycleMemberFilterOptions).toHaveBeenCalledTimes(1)
    expect(getPerformanceFilterConditions).toHaveBeenCalledTimes(1)
    expect(projectManagementApi.cycleMemberFilterPresets).not.toHaveBeenCalled()
    await wrapper.setProps({ visible: true, anchor: document.body })
    expect(dialog.style.display).not.toBe('none')
    expect(dialog.querySelector('button[type="submit"]:enabled')).not.toBeNull()
    await flushPromises()
    expect(dialog.textContent).toContain('已存条件 (1)')
    expect(dialog.querySelector('[role="status"]')).toBeNull()
    expect(wrapper.getComponent(PerformanceMemberFilterField).props('modelValue')).toBe(field.key)
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(projectManagementApi.cycleMemberFilterOptions).toHaveBeenCalledTimes(1)
    expect(getPerformanceFilterConditions).toHaveBeenCalledTimes(1)
    expect(projectManagementApi.cycleMemberFilterPresets).toHaveBeenCalledTimes(1)
  })
  it.each(['members', 'workspace'])('opens the %s filter and edits fields while settings and candidates are pending', async entry => {
    const level = { ...field, key: 'position_level', label: '职级', options: [] }
    const department = { ...field, key: 'department', label: '所属部门', kind: 'organization' as const, options: [] }
    const name = { ...field, key: 'name', label: '人员', kind: 'person' as const, options: [] }
    let reject!: (error: Error) => void
    const pending = new Promise<{ fields: MemberFilterField[] }>((_, fail) => { reject = fail })
    const provider = vi.fn((key?: string) => key ? pending : Promise.resolve({ fields: [level, department, name] }))
    vi.mocked(getPerformanceFilterConditions).mockReturnValueOnce(new Promise(() => {}))
    const wrapper = entry === 'members'
      ? mount(ProjectMemberListPanel, { attachTo: document.body, props: { projectId: 7, cycleId: 1, filterOptionsProvider: provider }, global: { stubs: { PerformanceManagementTable: true } } })
      : mount(PerformanceWorkspaceFilter, { attachTo: document.body, props: { cycleId: 1, optionsProvider: provider } })
    await flushPromises()
    expect(provider.mock.calls).toEqual([[]])
    await wrapper.get('.filter-button').trigger('click')
    const dialog = document.querySelector<HTMLElement>('[aria-label="成员筛选"]')!
    expect(dialog.style.display).not.toBe('none')
    expect(dialog.querySelector('button[type="submit"]:enabled')).not.toBeNull()
    expect(provider.mock.calls).toEqual([[]])
    const filter = wrapper.getComponent(PerformanceMemberFilter)
    const levelInput = dialog.querySelector<HTMLInputElement>('input[aria-label="职级"]')!
    levelInput.click()
    await flushPromises()
    expect(provider.mock.calls).toEqual([[], ['position_level', undefined]])
    reject(new Error('offline'))
    await flushPromises()
    expect(document.querySelector('[aria-label="职级选项"] [role="alert"]')?.textContent).toContain('选项加载失败')
    expect(dialog.querySelector('button[type="submit"]:enabled')).not.toBeNull()
    ;[...dialog.querySelectorAll('button')].find(button => button.textContent?.includes('添加条件'))!.click()
    await flushPromises()
    const row = filter.findAllComponents(PerformanceMemberFilterField).at(-1)!
    row.vm.$emit('update:modelValue', 'name')
    await flushPromises()
    expect(row.props('modelValue')).toBe('name')
  })

  it.each([
    ['current_employment_status', '当前雇佣状态', '在职', '离职'],
    ['calibration_result_changed', '校准环节是否有结果变更', '是', '否'],
  ])('clears the query and preserves cancellable single selection for %s', async (key, label, first, second) => {
    const wrapper = mount(PerformanceMemberFilterValue, { attachTo: document.body, props: {
      cycleId: 1, modelValue: [first], field: {
        ...field, key, label, operators: [{ value: 'eq', label: '等于' }, { value: 'ne', label: '不等于' }],
        options: [{ value: first, label: first }, { value: second, label: second }],
      },
    } })
    wrapper.getComponent(PerformanceSelectShell).vm.openMenu()
    await flushPromises()
    const list = document.querySelector(`[role="listbox"][aria-label="${label}选项"]`)
    expect(list?.getAttribute('aria-multiselectable')).toBe('false')
    expect(document.querySelector(`[role="dialog"][aria-label="${label}选项"] input[type="checkbox"]`)).toBeNull()
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    await input.setValue(second)
    list!.querySelector<HTMLButtonElement>('[role="option"]')!.click()
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toEqual([[[second]]])
    expect(input.element.value).toBe('')
    await wrapper.setProps({ modelValue: [second] })
    list!.querySelector<HTMLButtonElement>('[role="option"][aria-selected="true"]')!.click()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([[]])
    wrapper.unmount()
  })

  it('caches loaded candidates per scope and reuses them when reopened', async () => {
    const level = { ...field, key: 'position_level', label: '职级', options: [] }
    const provider = vi.fn((key?: string) => Promise.resolve({ fields: [key ? { ...level, options: [{ value: 'P5', label: 'P5' }] } : level] }))
    const wrapper = mount(PerformanceWorkspaceFilter, { attachTo: document.body, props: { cycleId: 1, contextKey: 'scope-a', optionsProvider: provider } })
    await flushPromises()
    for (let i = 0; i < 2; i++) {
      await wrapper.get('.filter-button').trigger('click')
      const select = wrapper.getComponent(PerformanceMemberFilterValue).getComponent(PerformanceSelectShell)
      select.vm.openMenu(); await flushPromises()
      expect(document.querySelector('[role="listbox"][aria-label="职级选项"] [role="option"]')?.textContent?.trim()).toBe('P5')
      wrapper.getComponent(PerformanceMemberFilter).vm.$emit('close'); await flushPromises()
    }
    expect(provider.mock.calls).toEqual([[], ['position_level', undefined]])
    await wrapper.setProps({ contextKey: 'scope-b' }); await flushPromises()
    await wrapper.get('.filter-button').trigger('click')
    wrapper.getComponent(PerformanceMemberFilterValue).getComponent(PerformanceSelectShell).vm.openMenu()
    await flushPromises()
    expect(provider.mock.calls).toEqual([[], ['position_level', undefined], [], ['position_level', undefined]])
  })

  it('uses newly saved defaults on reopen without loading the default settings at click time', async () => {
    const person = { ...field, key: 'name', label: '人员', kind: 'person' as const, options: [] }
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields: [person] })
    const wrapper = mountFilter({ logic: 'and', conditions: [] })
    await flushPromises()
    expect(wrapper.getComponent(PerformanceMemberFilterField).props('modelValue')).toBe('name')
    await wrapper.setProps({ visible: false })
    const defaults = createFieldSettingsPreview().default_filter_condition.filter_conditions
    vi.mocked(getPerformanceFilterConditions).mockResolvedValue(defaults.map(item => ({ ...item, default: false })))
    performanceFilterConditionsRevision.value++
    await flushPromises()
    expect(getPerformanceFilterConditions).toHaveBeenCalledTimes(2)
    await wrapper.setProps({ visible: true })
    expect(getPerformanceFilterConditions).toHaveBeenCalledTimes(2)
    expect(wrapper.findComponent(PerformanceMemberFilterField).exists()).toBe(false)
  })
  it('adds an empty row and automatically opens its field picker', async () => {
    const wrapper = mountFilter()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('添加条件'))!.trigger('click')
    await flushPromises()
    const controls = wrapper.findAllComponents(PerformanceMemberFilterField)
    expect(controls).toHaveLength(2)
    expect(controls[1].props('modelValue')).toBe('')
    expect(controls[1].findComponent(PerformanceSelectShell).vm.isOpen).toBe(true)
    expect(wrapper.findAll('button[aria-label^="删除条件"]')).toHaveLength(2)
  })
  it('orders fields and builds default rows from saved filter settings', async () => {
    const make = (key: string, label: string, kind: MemberFilterField['kind']): MemberFilterField => ({ key, label, kind, operators: [{ value: 'in', label: '包含' }, { value: 'not_in', label: '不包含' }], options: [] })
    const fields = [
      make('name', '人员', 'person'),
      make('position_level', '职级', 'select'),
      make('department', '所属部门', 'organization'),
      make('direct_supervisor', '直属上级', 'person'),
      make('job_sequence', '序列（筛选结果不含子序列）', 'sequence'),
      make('job_sequence_descendants', '序列（筛选结果含子序列）', 'sequence'),
      make('department_path', '部门（含子部门）', 'organization'),
      make('hrbp', 'HRBP', 'person'),
      make('hire_date', '入职日期', 'date'),
      make('employee_type', '人员类型', 'select'),
      make('project_name', '项目名称', 'select'),
    ]
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields })
    const wrapper = mountFilter({ logic: 'and', conditions: [] })
    await flushPromises()
    await flushPromises()
    const controls = wrapper.findAllComponents(PerformanceMemberFilterField)
    expect(controls.map(control => control.props('modelValue'))).toEqual([
      'direct_supervisor', 'department_path', 'department', 'position_level', 'job_sequence_descendants', 'name',
    ])
    expect(controls[0].props('fields').map((item: MemberFilterField) => item.key)).toEqual([
      'direct_supervisor', 'hrbp', 'department_path', 'department', 'position_level',
      'job_sequence_descendants', 'job_sequence', 'name', 'hire_date', 'employee_type', 'project_name',
    ])
  })

  it('merges saved filter conditions into default rows on reopen', async () => {
    const make = (key: string, label: string, kind: MemberFilterField['kind']): MemberFilterField => ({ key, label, kind, operators: [{ value: 'in', label: '包含' }, { value: 'not_in', label: '不包含' }], options: [] })
    const fields = [
      make('direct_supervisor', '直属上级', 'person'),
      make('position_level', '职级', 'select'),
      make('name', '人员', 'person'),
    ]
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields })
    const saved = { logic: 'and' as const, conditions: [{ key: 'direct_supervisor', op: 'in' as const, values: ['E1'] }] }
    const wrapper = mountFilter(saved)
    await flushPromises()
    await flushPromises()
    const controls = wrapper.findAllComponents(PerformanceMemberFilterField)
    expect(controls.map(control => control.props('modelValue'))).toEqual([
      'direct_supervisor', 'position_level', 'name',
    ])
    const values = wrapper.findAllComponents(PerformanceMemberFilterValue)
    expect(values[0].props('modelValue')).toEqual(['E1'])
    expect(values.slice(1).every(value => value.props('modelValue').length === 0)).toBe(true)
  })

  it('shows no default rows when the saved settings clear all defaults', async () => {
    const fields: MemberFilterField[] = [{ ...field, key: 'direct_supervisor', label: '直属上级', kind: 'person' }]
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields })
    vi.mocked(getPerformanceFilterConditions).mockResolvedValue(createFieldSettingsPreview().default_filter_condition.filter_conditions.map(condition => ({ ...condition, default: false })))
    const wrapper = mountFilter({ logic: 'and', conditions: [] })
    await flushPromises()
    await flushPromises()
    expect(wrapper.findAllComponents(PerformanceMemberFilterField)).toHaveLength(0)
    expect(wrapper.text()).toContain('添加条件')
  })

  it('closes outside without applying but keeps teleported child layers open', async () => {
    const anchor = document.createElement('button')
    document.body.append(anchor)
    const wrapper = mount(PerformanceMemberFilter, { attachTo: document.body, props: { visible: true, anchor, cycleId: 1, modelValue: applied, contextKey: 'role-a' }, global: { stubs: { PerformancePopover: Popover } } })
    await flushPromises()
    const child = document.createElement('div')
    child.setAttribute('data-member-filter-layer', '')
    document.body.append(child)
    child.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    expect(wrapper.emitted('close')).toBeUndefined()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.emitted('apply')).toBeUndefined()
    child.remove(); anchor.remove()
  })
  it('keeps stable sequence node IDs when switching include-descendant semantics', async () => {
    const fields: MemberFilterField[] = [
      { ...field, key: 'job_sequence_descendants', label: '序列（筛选结果含子序列）', kind: 'sequence' },
      { ...field, key: 'job_sequence', label: '序列（筛选结果不含子序列）', kind: 'sequence' },
    ]
    vi.mocked(projectManagementApi.cycleMemberFilterOptions).mockResolvedValue({ fields })
    const wrapper = mountFilter({ logic: 'and', conditions: [{ key: fields[0].key, op: 'in', values: ['node-id'] }] })
    await flushPromises()
    wrapper.findComponent(PerformanceMemberFilterField).vm.$emit('update:modelValue', fields[1].key)
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('apply')?.[0]).toEqual([{ logic: 'and', conditions: [{ key: 'job_sequence', op: 'in', values: ['node-id'] }] }])
    expect(wrapper.findComponent(PerformanceOrganizationSelect).vm.$attrs['selection-indicator']).toBe('checkmark')
  })
  it('renders current/history and configured stages as cascading fields', async () => {
    const fields: MemberFilterField[] = [
      { ...field, label: '动态评级', group: ['当前周期绩效结果'] },
      { ...field, key: 'history_rating:2:configured', label: '年度综合评级', group: ['历史周期绩效结果', '上年度'] },
      { ...field, key: 'stage:abc', label: '配置自评', group: ['环节状态'] },
    ]
    const wrapper = mount(PerformanceMemberFilterField, { props: { modelValue: fields[0].key, fields, ariaLabel: '字段' } })
    wrapper.vm.open()
    await flushPromises()
    const shell = wrapper.findComponent(PerformanceSelectShell)
    expect(shell.props('selectedItems')).toEqual([{ value: field.key, label: '当前周期绩效结果/动态评级' }])
    const groups = document.querySelectorAll('.member-filter-field__option')
    const history = [...groups].find(button => button.textContent?.includes('历史周期绩效结果')) as HTMLElement
    history.click(); await flushPromises()
    const cycle = [...document.querySelectorAll('.member-filter-field__option')].find(button => button.textContent?.includes('上年度')) as HTMLElement
    cycle.click(); await flushPromises()
    const rating = [...document.querySelectorAll('.member-filter-field__option')].find(button => button.textContent?.includes('年度综合评级')) as HTMLElement
    rating.click(); await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['history_rating:2:configured'])
  })
  it('keeps the historical results entry visible when no authorized historical field is returned', async () => {
    const wrapper = mount(PerformanceMemberFilterField, { props: { modelValue: field.key, fields: [field], ariaLabel: '字段' } })
    wrapper.vm.open(); await flushPromises()
    const history = [...document.querySelectorAll<HTMLButtonElement>('.member-filter-field__option')].find(button => button.textContent?.includes('历史周期绩效结果'))!
    history.click(); await flushPromises()
    expect(document.querySelector('.member-filter-field__empty')?.textContent).toBe('暂无可用周期')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })
  it('renders every configured rating option in server order and uses a solid SVG tick', async () => {
    const options = ['1星', '2星', '3星-', '3星', '3星+', '4星', '5星'].map((label, index) => ({ label, value: `option-${index}` }))
    const wrapper = mount(PerformanceMemberFilterValue, { props: { field: { ...field, options }, modelValue: ['option-3'], cycleId: 1 } })
    wrapper.findComponent(PerformanceSelectShell).vm.openMenu(); await flushPromises()
    const dialog = document.querySelector(`[role="dialog"][aria-label="${field.label}选项"]`)!
    const candidates = [...dialog.querySelectorAll<HTMLButtonElement>('[role="option"]')]
    expect(candidates.map(button => button.textContent?.trim())).toEqual(options.map(option => option.label))
    expect(candidates[3].querySelector('svg.performance-flat-option-list__checkmark')?.getAttribute('width')).toBe('12')
    expect(candidates[3].textContent).not.toContain('✓')
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    await input.setValue('4星')
    const all = dialog.querySelector<HTMLInputElement>('input[type="checkbox"][aria-label="全选 (7)"]')!
    expect(all.indeterminate).toBe(true)
    all.click()
    await flushPromises()
    expect(input.element.value).toBe('')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([options.map(option => option.value)])
  })
  it('uses the same solid tick for department and sequence tree candidates, not boxed checkboxes', async () => {
    for (const kind of ['organization', 'sequence'] as const) {
      const wrapper = mount(PerformanceMemberFilterValue, { props: { field: { ...field, kind, options: [{ value: 'node', label: '节点' }] }, modelValue: ['node'], cycleId: 1 } })
      wrapper.findComponent(PerformanceSelectShell).vm.openMenu(); await flushPromises()
      const tree = document.querySelector('.performance-organization-tree-nodes')!
      expect(tree.querySelector('input[type="checkbox"]')).toBeNull()
      expect(tree.querySelector('svg[data-icon="ListCheckBoldOutlined"]')?.getAttribute('width')).toBe('12')
      wrapper.unmount()
    }
  })
  it('places the teleported date panel above the parent filter rather than sharing its layer', () => {
    expect(dateRangeSource).toMatch(/z-index:\s*calc\(var\(--performance-popover-z-index\)\s*\+\s*1\)\s*!important/)
    expect(dateRangeSource).toContain('data-member-filter-layer')
  })
  it('uses one dual-month range picker and clears invalid or pending ranges', async () => {
    const wrapper = mount(PerformanceDateRangeField, { props: { modelValue: ['2026-01-01', '2026-02-01'] } })
    const picker = wrapper.findComponent(ElDatePicker)
    expect(picker.props('type')).toBe('daterange')
    expect(picker.props('unlinkPanels')).toBe(false)
    ;(picker.vm.$attrs.onCalendarChange as (value: unknown[]) => void)([new Date('2026-03-01'), null])
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([[]])
    picker.vm.$emit('update:modelValue', ['2026-02-30', '2026-03-01'])
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([[]])
    picker.vm.$emit('update:modelValue', ['2026-03-01', '2026-02-01'])
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([[]])
  })
  it('applies the same filters to list and export and clears them on identity changes', async () => {
    const wrapper = mount(ProjectMemberListPanel, { props: { projectId: 0, cycleId: 1, showExport: true }, global: { stubs: { PerformanceMemberFilter: true, PerformanceManagementTable: true } } })
    await flushPromises()
    expect(wrapper.getComponent(PerformanceMemberFilter).props('visible')).toBe(false)
    await wrapper.get('.filter-button').trigger('click')
    wrapper.getComponent(PerformanceMemberFilter).vm.$emit('apply', applied)
    await flushPromises()
    expect(projectManagementApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined, applied)
    expect(wrapper.text()).toContain('筛选 (1)')
    await wrapper.findComponent(PerformanceExportButton).props('loadRows')()
    expect(projectManagementApi.cycleExportMembers).toHaveBeenLastCalledWith(1, undefined, undefined, undefined, applied)
    employeeSwitchEpoch.value++
    await flushPromises()
    expect(projectManagementApi.cycleMembers).toHaveBeenLastCalledWith(1, undefined, 1, 50, undefined, undefined)
    expect(wrapper.text()).not.toContain('筛选 (1)')
  })
})

describe('saved member filters', () => {
  const preset = { id: 7, name: '我的条件', filters: applied }
  function mountPresets() {
    return mount(PerformanceMemberFilterPresets, { props: { cycleId: 1, contextKey: 'role-a', visible: true, filters: applied }, global: { stubs: { PerformancePopover: Popover } } })
  }
  it('reuses the actual save and regular dropdown SVG icons instead of text characters', async () => {
    const wrapper = mountPresets()
    await flushPromises()
    const buttons = wrapper.findAll('button')
    expect(buttons.find(button => button.text().includes('保存条件'))!.find('svg[data-icon="FilelinkSaveOutlined"]').attributes('width')).toBe('12')
    expect(buttons.find(button => button.text().includes('已存条件'))!.find('svg[data-icon="DownOutlined"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('＋')
    expect(wrapper.text()).not.toContain('⌄')
    expect(wrapper.find('button button').exists()).toBe(false)
  })
  it('saves validated names and the actual filter IDs, and surfaces duplicate errors', async () => {
    vi.mocked(projectManagementApi.saveCycleMemberFilterPreset).mockRejectedValueOnce({ response: { status: 409 } }).mockResolvedValueOnce(preset)
    const wrapper = mountPresets()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('保存条件'))!.trigger('click')
    const save = () => wrapper.findAll('button').find(button => button.text() === '保存')!
    await save().trigger('click')
    expect(wrapper.find('[role="alert"]').text()).toContain('必填')
    expect(projectManagementApi.saveCycleMemberFilterPreset).not.toHaveBeenCalled()
    await wrapper.find('input').setValue(preset.name)
    await save().trigger('click'); await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('名称已存在')
    await save().trigger('click'); await flushPromises()
    expect(projectManagementApi.saveCycleMemberFilterPreset).toHaveBeenLastCalledWith(1, preset.name, applied)
    expect(wrapper.text()).toContain('已存条件 (1)')
  })
  it('restores a saved filter without applying and requires confirmation to delete it', async () => {
    vi.mocked(projectManagementApi.cycleMemberFilterPresets).mockResolvedValue({ items: [preset] })
    vi.mocked(projectManagementApi.deleteCycleMemberFilterPreset).mockResolvedValue()
    const wrapper = mountPresets()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('已存条件'))!.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === preset.name)!.trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual([applied])
    await wrapper.findAll('button').find(button => button.text().includes('已存条件'))!.trigger('click')
    await wrapper.find(`[aria-label="删除已存条件${preset.name}"]`).trigger('click')
    expect(projectManagementApi.deleteCycleMemberFilterPreset).not.toHaveBeenCalled()
    expect(wrapper.find('[role="alertdialog"]').text()).toContain('确认删除')
    await wrapper.findAll('button').find(button => button.text() === '保留')!.trigger('click')
    expect(projectManagementApi.deleteCycleMemberFilterPreset).not.toHaveBeenCalled()
    await wrapper.find(`[aria-label="删除已存条件${preset.name}"]`).trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '删除')!.trigger('click')
    await flushPromises()
    expect(projectManagementApi.deleteCycleMemberFilterPreset).toHaveBeenCalledWith(1, 7)
    expect(wrapper.text()).toContain('已存条件 (0)')
  })
  it('does not let a save response from the previous identity populate the new scope', async () => {
    let resolve!: (value: typeof preset) => void
    vi.mocked(projectManagementApi.saveCycleMemberFilterPreset).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = mountPresets()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('保存条件'))!.trigger('click')
    await wrapper.find('input').setValue(preset.name)
    await wrapper.findAll('button').find(button => button.text() === '保存')!.trigger('click')
    await wrapper.setProps({ contextKey: 'role-b' }); await flushPromises()
    resolve(preset); await flushPromises()
    expect(wrapper.text()).toContain('已存条件 (0)')
  })
})
