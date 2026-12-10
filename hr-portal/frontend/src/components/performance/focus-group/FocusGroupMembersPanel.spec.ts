import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FocusGroupMembersPanel from './FocusGroupMembersPanel.vue'
import { performanceFocusGroupApi, type PerformanceFocusGroupMember } from '@/api/performance'

vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

const managementTableStub = {
  props: ['rows', 'columns', 'loading', 'emptyText', 'selectable', 'scrollMode'],
  emits: [],
  template: `
    <div class="management-table-stub">
      <template v-for="row in rows" :key="row.value">
        <template v-for="column in columns" :key="column.key">
          <slot name="cell" :row="row" :column="column" :value="row[column.key]" />
        </template>
      </template>
      <span v-if="!loading && !rows.length">{{ emptyText }}</span>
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
  template: '<div v-if="modelValue" class="confirm-dialog-stub" :data-message="message"><slot name="check" /><button class="confirm-ok" @click="$emit(\'confirm\')">确认</button></div>',
}
const addDialogStub = {
  props: ['modelValue', 'cycleId', 'groupId'],
  emits: ['update:modelValue', 'added'],
  template: '<div v-if="modelValue" class="add-dialog-stub"><button class="add-ok" @click="$emit(\'added\'); $emit(\'update:modelValue\', false)">确定</button></div>',
}

function member(overrides: Partial<PerformanceFocusGroupMember> = {}): PerformanceFocusGroupMember {
  return {
    value: 'E001',
    label: '甲',
    sub_label: 'E001 · 部门A',
    department: '部门A',
    display_name: '甲',
    direct_supervisor_employee_no: null,
    direct_supervisor_name: null,
    department_2: '二级',
    leaf_department: '末级',
    job_family: '序列',
    job_category: '研发',
    job_sequence: '序列-研发',
    added_by: null,
    added_at: null,
    ...overrides,
  }
}

describe('FocusGroupMembersPanel', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('loads members, renders remove confirm with exact copy, removes on confirm', async () => {
    const membersSpy = vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 8, employee_nos: ['E001'], people: [member()] })
    const removeSpy = vi.spyOn(performanceFocusGroupApi, 'removeMember').mockResolvedValue(undefined)

    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '重点人员', maintainable: true, removable: true },
      global: {
        stubs: {
          PerformanceManagementTable: managementTableStub,
          PerformanceSearchInput: searchInputStub,
          PerformanceConfirmDialog: confirmDialogStub,
          FocusGroupMemberAddDialog: addDialogStub,
          UiButton: { props: ['variant'], emits: ['click'], template: '<button class="ui-button" :data-variant="variant" @click="$emit(\'click\', $event)"><slot /></button>' },
        },
      },
    })
    await flushPromises()

    expect(membersSpy).toHaveBeenCalledWith(1, 8)
    expect(wrapper.text()).toContain('甲')
    expect(wrapper.text()).toContain('末级')
    expect(wrapper.text()).toContain('序列-研发')
    const table = wrapper.getComponent(managementTableStub)
    expect(table.props('scrollMode')).toBe('page')
    expect(table.attributes('fit-available-height')).toBeUndefined()

    // 移除确认弹窗：用户指定文案「确定要将 {displayname} 从人员组移除嘛」
    await wrapper.find('.focus-group-members-row-action').trigger('click')
    const dialog = wrapper.find('.confirm-dialog-stub')
    expect(dialog.exists()).toBe(true)
    expect(dialog.attributes('data-message')).toBe('确定要将 甲 从人员组移除嘛')

    await dialog.find('.confirm-ok').trigger('click')
    await flushPromises()
    expect(removeSpy).toHaveBeenCalledWith(1, 8, 'E001')
  })

  it('opens the add dialog for manual groups and displays refreshed fields after adding', async () => {
    const membersSpy = vi.spyOn(performanceFocusGroupApi, 'members')
      .mockResolvedValueOnce({ group_id: 8, employee_nos: [], people: [] })
      .mockResolvedValueOnce({ group_id: 8, employee_nos: ['E001'], people: [member({ added_by: '测试管理员', added_at: '2026-12-08T04:30:00Z' })] })
    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '手动组', maintainable: true },
      global: { stubs: { PerformanceManagementTable: managementTableStub, PerformanceSearchInput: searchInputStub, PerformanceConfirmDialog: confirmDialogStub, FocusGroupMemberAddDialog: addDialogStub, UiButton: { template: '<button class="ui-button"><slot /></button>' } } },
    })
    await flushPromises()
    await wrapper.findAll('.ui-button').find(button => button.text() === '添加')!.trigger('click')
    await wrapper.get('.add-ok').trigger('click')
    await flushPromises()
    expect(membersSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('测试管理员')
    expect(wrapper.text()).toContain('2026-12-08')
  })

  it('allows remove but not add for semester rule groups', async () => {
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 8, employee_nos: ['E001'], people: [member()] })
    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '规则组', maintainable: false, removable: true },
      global: {
        stubs: {
          PerformanceManagementTable: managementTableStub,
          PerformanceSearchInput: searchInputStub,
          PerformanceConfirmDialog: confirmDialogStub,
          FocusGroupMemberAddDialog: addDialogStub,
          UiButton: { template: '<button class="ui-button"><slot /></button>' },
        },
      },
    })
    await flushPromises()
    expect(wrapper.find('.focus-group-members-row-action').exists()).toBe(true)
    expect(wrapper.find('.ui-button').text()).toBe('筛选')
  })

  it('selects by employee number but preserves mixed department search', async () => {
    const first = member({ display_name: '同名人员' })
    const second = member({ value: 'E0010', display_name: '同名人员', department: '部门B' })
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 8, employee_nos: ['E001', 'E0010'], people: [first, second] })
    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '重点人员' },
      global: { stubs: { teleport: true, PerformanceManagementTable: managementTableStub, PerformanceSearchInput: searchInputStub, PerformanceConfirmDialog: confirmDialogStub, FocusGroupMemberAddDialog: addDialogStub } },
    })
    await flushPromises()
    const table = wrapper.getComponent(managementTableStub)
    const search = wrapper.get('input[aria-label="搜索成员"]')
    await search.setValue('同名')
    const options = () => wrapper.findAll('[aria-label="搜索成员选项"] [role="option"]')
    await vi.waitFor(() => expect(options()).toHaveLength(2))
    await options().find(option => option.text().includes('部门B'))!.trigger('click')
    expect(table.props('rows')).toEqual([second])
    await wrapper.get('[aria-label="搜索成员清空已选"]').trigger('click')
    expect(table.props('rows')).toEqual([first, second])
    await wrapper.get('input[aria-label="按部门、上级等搜索"]').setValue('部门A')
    expect(table.props('rows')).toEqual([first])
    wrapper.unmount()
  })

  it('renders empty state 暂无人员', async () => {
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 8, employee_nos: [], people: [] })
    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '重点人员' },
      global: { stubs: { PerformanceManagementTable: managementTableStub, PerformanceSearchInput: searchInputStub, PerformanceConfirmDialog: confirmDialogStub, FocusGroupMemberAddDialog: addDialogStub, UiButton: { template: '<button class="ui-button"><slot /></button>' } } },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('暂无人员')
  })

  it('renders 添加时间 -- 和 添加人 -- for legacy members', async () => {
    vi.spyOn(performanceFocusGroupApi, 'members').mockResolvedValue({ group_id: 8, employee_nos: ['E001'], people: [member({ added_by: null, added_at: null })] })
    const wrapper = mount(FocusGroupMembersPanel, {
      props: { cycleId: 1, groupId: 8, groupName: '重点人员' },
      global: { stubs: { PerformanceManagementTable: managementTableStub, PerformanceSearchInput: searchInputStub, PerformanceConfirmDialog: confirmDialogStub, FocusGroupMemberAddDialog: addDialogStub, UiButton: { template: '<button class="ui-button"><slot /></button>' } } },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('--')
  })
})
