import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FrontFocusGroupManagementDialog from './FrontFocusGroupManagementDialog.vue'
import { performanceFocusGroupApi, type PerformanceFocusGroupMember, type PerformanceFocusGroupOverview } from '@/api/performance'

import PerformanceManagementTable from '../PerformanceManagementTable.vue'
import UiTable from '../../ui/UiTable.vue'
import PerformanceListToolbar from '../PerformanceListToolbar.vue'
import UiSurface from '../../ui/UiSurface.vue'
import UiPageHeader from '../../ui/UiPageHeader.vue'
import dialogSource from './FrontFocusGroupManagementDialog.vue?raw'

vi.mock('element-plus', async () => {
  const actual = await vi.importActual<typeof import('element-plus')>('element-plus')
  return { ...actual, ElMessage: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }
})

const lineTabsStub = {
  props: ['modelValue', 'tabs'],
  emits: ['update:modelValue'],
  template: `
    <div class="line-tabs-stub">
      <button v-for="tab in tabs" :key="tab.key" class="line-tab" :class="{ active: tab.key === modelValue }" @click="$emit('update:modelValue', tab.key)">{{ tab.label }}</button>
      <slot />
    </div>`,
}
const managementTableStub = {
  props: ['rows', 'columns', 'loading', 'emptyText', 'total', 'page', 'pageSize'],
  emits: ['page-change', 'page-size-change'],
  template: `
    <div class="management-table-stub">
      <slot name="toolbar" />
      <template v-for="row in rows" :key="row.value">
        <template v-for="column in columns" :key="column.key">
          <slot name="cell" :row="row" :column="column" :value="row[column.key]" />
        </template>
      </template>
      <span class="table-total">{{ total }}</span>
      <span v-if="!loading && !rows.length"><slot name="empty" :loading="loading" :text="emptyText" /></span>
      <button class="page-next" @click="$emit('page-change', page + 1)">下一页</button>
    </div>`,
}
const searchInputStub = {
  props: ['modelValue'],
  emits: ['update:modelValue', 'search', 'clear'],
  template: '<input class="search-input" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" @keyup.enter="$emit(\'search\')" />',
}
const confirmDialogStub = {
  props: ['modelValue', 'message', 'loading'],
  emits: ['update:modelValue', 'confirm'],
  template: '<div v-if="modelValue" class="confirm-dialog-stub" :data-message="message"><button class="confirm-ok" @click="$emit(\'confirm\')">确认</button></div>',
}
const addDialogStub = {
  props: ['modelValue', 'cycleId', 'groupId'],
  emits: ['update:modelValue', 'added'],
  template: '<div v-if="modelValue" class="add-dialog-stub"><button class="add-ok" @click="$emit(\'added\'); $emit(\'update:modelValue\', false)">确定</button></div>',
}

function member(overrides: Partial<PerformanceFocusGroupMember> = {}): PerformanceFocusGroupMember {
  return {
    value: 'E001', label: '甲', sub_label: 'E001 · 部门A', department: '部门A', display_name: '甲',
    direct_supervisor_employee_no: null, direct_supervisor_name: null, department_2: '二级', department_5: null, leaf_department: '下属部门B',
    job_family: '序列', job_category: '研发', job_sequence: '序列-研发', added_by: null, added_at: null, ...overrides,
  }
}

const scope = { management_role: 'hrbp', project_id: 9 } as const

const overview: PerformanceFocusGroupOverview = {
  can_show: true,
  groups: [
    { id: 1, name: '核心管理干部', tab: 'semester', count: 2, scope_setting_mode: 1, activity_names: [] },
    { id: 2, name: '12', tab: 'project', count: 1, scope_setting_mode: 1, activity_names: ['2026年半年度绩效评估'] },
  ],
}

const stubs = {
  PerformanceLineTabs: lineTabsStub,
  PerformanceManagementTable: managementTableStub,
  PerformanceSearchInput: searchInputStub,
  PerformanceConfirmDialog: confirmDialogStub,
  FocusGroupFrontMemberAddDialog: addDialogStub,
  MetricTemplateEmptyIllustration: { template: '<svg class="empty-illustration" />' },
  UiButton: { props: ['variant'], emits: ['click'], template: '<button class="ui-button" :data-variant="variant" @click="$emit(\'click\', $event)"><slot /></button>' },
}

describe('FrontFocusGroupManagementDialog', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('loads overview + members, renders group tabs, pagination total, and remove', async () => {
    const overviewSpy = vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    const membersSpy = vi.spyOn(performanceFocusGroupApi, 'members')
      .mockResolvedValueOnce({ group_id: 1, employee_nos: ['E001', 'E002'], people: [member()], total: 2 })
      .mockResolvedValueOnce({ group_id: 1, employee_nos: ['E002'], people: [member({ value: 'E002', display_name: '乙' })], total: 1 })
    const removeSpy = vi.spyOn(performanceFocusGroupApi, 'removeMember').mockResolvedValue(undefined)
    const replaceSpy = vi.spyOn(performanceFocusGroupApi, 'updateMembers')

    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      global: { stubs },
    })
    await flushPromises()

    expect(overviewSpy).toHaveBeenCalledWith(7, scope)
    // Tab = 人员组列表（组名）
    expect(wrapper.findAll('.line-tab').map(tab => tab.text())).toEqual(['核心管理干部', '12'])
    expect(membersSpy).toHaveBeenCalledWith(7, 1, { current: 1, size: 10, keyword: undefined }, scope)
    expect(wrapper.text()).toContain('甲')
    expect(wrapper.find('.table-total').text()).toBe('2')
    // 手动组（scope_setting_mode=1）：可添加可移除
    expect(wrapper.find('.ui-button[data-variant="primary"]').text()).toBe('添加')
    await wrapper.findAll('.ui-button').find(button => button.text() === '移除')!.trigger('click')
    await wrapper.get('.confirm-ok').trigger('click')
    await flushPromises()
    expect(removeSpy).toHaveBeenCalledWith(7, 1, 'E001', scope)
    expect(replaceSpy).not.toHaveBeenCalled()
    expect(membersSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.table-total').text()).toBe('1')
    expect(wrapper.text()).toContain('乙')
  })

  it('limits leader and operator searches to the selected group and management scope', async () => {
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 1, employee_nos: [], people: [], total: 0 })
    const search = vi.spyOn(performanceFocusGroupApi, 'searchFilterPeople').mockResolvedValue([{ value: 'A', label: '角色甲' }])
    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false, initialGroups: overview.groups }, global: { stubs },
    })
    await flushPromises()
    const fields = wrapper.getComponent({ name: 'PerformanceFilterDrawer' }).props('fields')
    for (const key of ['leaderIds', 'operator_ids']) {
      const result = await fields.find((field: { key: string }) => field.key === key).loadOptions(' 甲 ')
      expect(search).toHaveBeenLastCalledWith(7, 1, key, '甲', scope)
      expect(result[0].value).toBe('A')
    }
    wrapper.unmount()
  })

  it('uses groups already checked by the overview and loads scoped members immediately', async () => {
    const overviewSpy = vi.spyOn(performanceFocusGroupApi, 'overview')
    let resolveMembers!: (value: Awaited<ReturnType<typeof performanceFocusGroupApi.members>>) => void
    const members = vi.spyOn(performanceFocusGroupApi, 'members').mockImplementationOnce(() => new Promise(resolve => { resolveMembers = resolve }))
    const wrapper = mount(FrontFocusGroupManagementDialog, { props: { modelValue: true, cycleId: 7, scope, teleport: false, initialGroups: overview.groups }, global: { stubs: { ...stubs, PerformanceManagementTable: false } } })
    expect(overviewSpy).not.toHaveBeenCalled()
    expect(members).toHaveBeenCalledOnce()
    expect(members).toHaveBeenCalledWith(7, 1, { current: 1, size: 10, keyword: undefined }, scope)
    expect(wrapper.get('[role="progressbar"]').attributes('aria-label')).toBe('正在加载成员')
    resolveMembers({ group_id: 1, employee_nos: ['E001'], people: [member()], total: 1 })
    await flushPromises()
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('甲')
    wrapper.unmount()
  })

  it('switches tab → loads that group members with pagination params', async () => {
    vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    const membersSpy = vi.spyOn(performanceFocusGroupApi, 'members')
      .mockResolvedValueOnce({ group_id: 1, employee_nos: ['E001'], people: [member()], total: 1 })
      .mockResolvedValueOnce({ group_id: 2, employee_nos: ['E002'], people: [member({ value: 'E002', label: '乙', display_name: '乙' })], total: 1 })

    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      global: { stubs },
    })
    await flushPromises()
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()

    expect(membersSpy).toHaveBeenLastCalledWith(7, 2, { current: 1, size: 10, keyword: undefined }, scope)
    expect(wrapper.text()).toContain('乙')
  })

  it('renders project hint for a manageable project group', async () => {
    vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 1, employee_nos: [], people: [], total: 0 })

    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      global: { stubs },
    })
    await flushPromises()
    expect(wrapper.find('.front-fg-dialog__hint').text()).toContain('仅可查看你有权限的人员组成员')
    expect(wrapper.find('.front-fg-dialog__hint--project').exists()).toBe(false)
    await wrapper.findAll('.line-tab')[1].trigger('click')
    expect(wrapper.get('.front-fg-dialog__hint--project').text()).toContain('2026年半年度绩效评估')
  })

  it.each([false, true])('closes without requesting members after access is removed (forbidden=%s)', async forbidden => {
    const overviewSpy = vi.spyOn(performanceFocusGroupApi, 'overview')
    if (forbidden) overviewSpy.mockRejectedValue({ response: { status: 403 } })
    else overviewSpy.mockResolvedValue({ can_show: false, groups: [] })
    const members = vi.spyOn(performanceFocusGroupApi, 'members')
    const wrapper = mount(FrontFocusGroupManagementDialog, { props: { modelValue: true, cycleId: 7, scope, teleport: false }, global: { stubs } })
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    expect(wrapper.emitted('unavailable')).toHaveLength(1)
    expect(members).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('renders empty state 暂无人员 via empty illustration', async () => {
    vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 1, employee_nos: [], people: [], total: 0 })
    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      global: { stubs },
    })
    await flushPromises()
    expect(wrapper.find('.empty-illustration').exists()).toBe(true)
    expect(wrapper.text()).toContain('暂无人员')
  })

  it('uses the real shared inner table and toolbar, keeps fixed actions and paginates groups', async () => {
    vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    const members = vi.spyOn(performanceFocusGroupApi, 'members').mockImplementation(async (_cycle, groupId, params) => ({
      group_id: groupId, employee_nos: [], total: groupId === 2 ? 0 : 21,
      people: groupId === 2 ? [] : [member({ display_name: `第${params?.current || 1}页成员` })],
    }))
    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      global: { stubs: { PerformanceConfirmDialog: confirmDialogStub, FocusGroupFrontMemberAddDialog: addDialogStub } },
    })
    await flushPromises()
    const table = wrapper.getComponent(PerformanceManagementTable)
    const uiTable = wrapper.getComponent(UiTable)
    const surface = wrapper.getComponent(UiSurface)
    expect(wrapper.findComponent(UiPageHeader).exists()).toBe(true)
    expect(surface.props('radius')).toBe('all')
    expect(surface.props('padding')).toBe('var(--ui-surface-padding-spacious)')
    expect(surface.find('.front-fg-dialog__hint').exists()).toBe(true)
    expect(surface.findComponent(PerformanceManagementTable).exists()).toBe(true)
    expect(wrapper.get('.line-tabs-holder').element.closest('.ui-surface')).toBeNull()
    expect(dialogSource).not.toContain('--performance-line-tabs-surface: #fff')
    expect(dialogSource).toContain('--ui-header-border-bottom: var(--ui-header-divider)')
    expect(table.props('scrollMode')).toBe('inner')
    expect(table.props('fitAvailableHeight')).toBe(true)
    expect(table.props('viewportSurface')).toBe(false)
    expect(uiTable.find('.ui-table__header').exists()).toBe(true)
    expect(uiTable.find('.ui-table__body').exists()).toBe(true)
    expect(uiTable.find('thead th.is-fixed-right').attributes('style')).toContain('right: 0px')
    expect(uiTable.find('tbody td.is-fixed-right').attributes('style')).toContain('right: 0px')
    expect(uiTable.findAll('thead th')[3].text()).toBe('末级部门')
    expect(uiTable.findAll('tbody tr:first-child td')[3].text()).toBe('下属部门B')
    expect(wrapper.getComponent(PerformanceListToolbar).props('searchWidth')).toBe('var(--search-input-width-wide)')
    expect(wrapper.find('.table-toolbar .list-toolbar').exists()).toBe(true)
    await wrapper.get('[aria-label="下一页"]').trigger('click')
    await flushPromises()
    expect(members).toHaveBeenLastCalledWith(7, 1, { current: 2, size: 10, keyword: undefined }, scope)
    table.vm.$emit('page-size-change', 20)
    await flushPromises()
    expect(members).toHaveBeenLastCalledWith(7, 1, { current: 1, size: 20, keyword: undefined }, scope)
    await wrapper.findAll('.line-tab')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('共 0 条')
    expect(wrapper.text()).toContain('暂无人员')
    expect(table.props('page')).toBe(1)
    wrapper.unmount()
  })

  it('uses one search input for scoped keywords and resets pagination on search and clear', async () => {
    const members = vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({
      group_id: 1, employee_nos: ['E001'], total: 12, people: [member()],
    })
    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false, initialGroups: overview.groups },
      global: { stubs: { ...stubs, PerformanceSearchInput: false } },
    })
    await flushPromises()
    const toolbar = wrapper.get('.list-toolbar')
    expect(toolbar.findAll('input')).toHaveLength(1)
    const search = toolbar.get('input[aria-label="搜索成员"]')
    await wrapper.get('.page-next').trigger('click')
    expect(members).toHaveBeenLastCalledWith(7, 1, { current: 2, size: 10, keyword: undefined }, scope)
    for (const keyword of ['部门A', 'E001']) {
      await search.setValue(keyword)
      await search.trigger('keyup.enter')
      expect(members).toHaveBeenLastCalledWith(7, 1, { current: 1, size: 10, keyword }, scope)
    }
    await toolbar.get('button[aria-label="清除搜索"]').trigger('click')
    expect(members).toHaveBeenLastCalledWith(7, 1, { current: 1, size: 10, keyword: undefined }, scope)
    wrapper.unmount()
  })

  it('searches for a new member, appends only the selection, and refreshes the table', async () => {
    const result = { group_id: 1, employee_nos: ['E001', 'E002'], people: [member(), member({ value: 'E002', display_name: '乙' })], total: 2 }
    vi.spyOn(performanceFocusGroupApi, 'overview').mockResolvedValue(overview)
    const membersSpy = vi.spyOn(performanceFocusGroupApi, 'members')
      .mockResolvedValueOnce({ group_id: 1, employee_nos: ['E001'], people: [member()], total: 1 })
      .mockResolvedValueOnce(result)
    const search = vi.spyOn(performanceFocusGroupApi, 'searchMemberCandidates').mockResolvedValue([{ value: 'E002', label: '乙', sub_label: 'E002' }])
    const add = vi.spyOn(performanceFocusGroupApi, 'addMembers').mockResolvedValue({ ...result, added_count: 1 })
    const replace = vi.spyOn(performanceFocusGroupApi, 'updateMembers')
    const wrapper = mount(FrontFocusGroupManagementDialog, {
      props: { modelValue: true, cycleId: 7, scope, teleport: false },
      attachTo: document.body,
      global: { stubs: { PerformanceManagementTable: managementTableStub } },
    })
    await flushPromises()
    await wrapper.get('.list-toolbar').findAll('button').find(button => button.text() === '添加')!.trigger('click')
    const body = new DOMWrapper(document.body)
    const dialog = body.get('.performance-dialog[aria-modal="true"]')
    expect(dialog.text()).toContain('添加人员')
    const confirm = dialog.findAll('button').find(button => button.text() === '确定')!
    expect(confirm.attributes('disabled')).toBeDefined()
    expect(search).not.toHaveBeenCalled()
    expect(membersSpy).toHaveBeenCalledTimes(1)
    await dialog.get('.performance-select-shell__selector').trigger('click')
    await dialog.get('input[role="combobox"]').setValue('乙')
    await vi.waitFor(() => expect(search).toHaveBeenCalledWith(7, 1, '乙', scope))
    await flushPromises()
    const option = body.get('.performance-select-shell__popup [role="option"]')
    expect(option.text()).toContain('乙')
    await option.trigger('click')
    await confirm.trigger('click')
    await flushPromises()
    expect(add).toHaveBeenCalledTimes(1)
    expect(add).toHaveBeenCalledWith(7, 1, ['E002'], scope)
    expect(replace).not.toHaveBeenCalled()
    expect(membersSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.management-table-stub').text()).toContain('乙')
    expect(body.find('.performance-dialog[aria-modal="true"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
