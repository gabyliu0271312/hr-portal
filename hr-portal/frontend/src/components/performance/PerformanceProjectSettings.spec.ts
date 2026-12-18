import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { performanceCycleApi, type PerformanceCycleProjectShell } from '@/api/performance'
import PerformanceProjectSettings from './PerformanceProjectSettings.vue'
import PerformanceFilterField from './PerformanceFilterField.vue'

function project(overrides: Partial<PerformanceCycleProjectShell>): PerformanceCycleProjectShell {
  return {
    id: 1,
    project_ref: 'P1',
    name: '项目一',
    description: null,
    administrators: [],
    status: 'DRAFT',
    evaluated_count: 0,
    configuration_completed: false,
    ...overrides,
  }
}

const stubs = {
  PerformancePermissionButton: { template: '<button><slot /></button>' },
  PerformanceListToolbar: {
    props: ['filterActive', 'filterCount'],
    emits: ['filter'],
    template: '<div><button class="filter-trigger" @click="$emit(\'filter\', $event.currentTarget)">筛选{{ filterActive ? ` (${filterCount})` : \'\' }}</button></div>',
  },
  PerformanceFilterPopover: {
    props: ['visible'],
    template: '<div v-if="visible" class="filter-popover"><slot /><slot name="footer" /></div>',
  },
  PerformanceFilterField: {
    props: ['field', 'modelValue'],
    emits: ['update:modelValue'],
    template: '<button class="field" :data-key="field.key" @click="$emit(\'update:modelValue\', field.key === \'status\' ? [\'enabled\'] : [\'E1\'])">{{ field.label }}</button>',
  },
  PerformanceFilterActions: {
    emits: ['confirm', 'cancel', 'clear'],
    template: '<div><button class="confirm" @click="$emit(\'confirm\')">confirm</button><button class="cancel" @click="$emit(\'cancel\')">cancel</button><button class="clear" @click="$emit(\'clear\')">clear</button></div>',
  },
  PerformanceManagementTable: {
    props: ['rows', 'total'],
    template: '<div><div class="table-rows">{{ rows.map(row => row.name).join(\',\') }}</div><span class="table-total">{{ total }}</span><slot v-for="row in rows" name="cell" :row="row" :column="{ key: \'administrators\' }" /></div>',
  },
}

const projects = [
  project({ id: 1, name: '销售项目', status: 'STARTED', administrators: ['张三'], administrator_employee_nos: ['E1'] }),
  project({ id: 2, name: '研发项目', status: 'DRAFT', configuration_completed: true, administrators: ['张三'], administrator_employee_nos: ['E2'] }),
  project({ id: 3, name: '财务项目', status: 'ARCHIVED', administrators: ['张三', '李四'], administrator_employee_nos: ['E1', 'E3'] }),
  project({ id: 4, name: '招聘项目', status: 'DRAFT', administrators: [] }),
]

function mountSettings() {
  return mount(PerformanceProjectSettings, {
    props: { projects, projectCount: projects.length, cycleId: 1 },
    global: { stubs },
  })
}

describe('PerformanceProjectSettings filter', () => {
  it('applies status filters only after confirm and counts active fields', async () => {
    const wrapper = mountSettings()
    expect(wrapper.get('.table-rows').text()).toBe('销售项目,研发项目,财务项目,招聘项目')

    await wrapper.get('.filter-trigger').trigger('click')
    await wrapper.get('.field[data-key="status"]').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目,研发项目,财务项目,招聘项目')

    await wrapper.get('.confirm').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目')
    expect(wrapper.get('.filter-trigger').text()).toContain('筛选 (1)')
    expect(wrapper.get('.table-total').text()).toBe('1')
  })

  it('clears only the draft and keeps applied filters until confirm', async () => {
    const wrapper = mountSettings()
    await wrapper.get('.filter-trigger').trigger('click')
    await wrapper.get('.field[data-key="status"]').trigger('click')
    await wrapper.get('.confirm').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目')

    await wrapper.get('.filter-trigger').trigger('click')
    await wrapper.get('.clear').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目')
    expect(wrapper.get('.filter-trigger').text()).toContain('筛选 (1)')

    await wrapper.get('.confirm').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目,研发项目,财务项目,招聘项目')
    expect(wrapper.get('.filter-trigger').text()).not.toContain('(')
  })

  it('keeps same-name managers distinct and reuses only their current-cycle avatar data', async () => {
    const avatar = { avatar_url: '/avatars/e1.png', avatar_fallback_text: '赵' }
    const lookup = vi.spyOn(performanceCycleApi, 'listPeoplePage').mockResolvedValue({
      items: [
        { employee_no: 'E1', display_name: '张三', ...avatar },
        { employee_no: 'E2', display_name: '张三', avatar_fallback_text: '李' },
      ], total: 2, offset: 0, limit: 20,
    } as Awaited<ReturnType<typeof performanceCycleApi.listPeoplePage>>)
    const wrapper = mountSettings()
    try {
      const managerField = () => wrapper.findAllComponents(PerformanceFilterField).map(item => item.props('field')).find(item => item.type === 'person')
      await wrapper.get('.filter-trigger').trigger('click')
      const field = managerField()
      expect(field?.type === 'person' && await field.loadOptions?.('张三')).toEqual([
        expect.objectContaining({ value: 'E1', selectedLabel: '张三（E1）', subLabel: 'E1', showAvatar: true, ...avatar }),
        expect.objectContaining({ value: 'E2', selectedLabel: '张三（E2）', subLabel: 'E2', showAvatar: true, avatar_fallback_text: '李' }),
      ])
      await wrapper.get('.field[data-key="manager"]').trigger('click')
      await wrapper.get('.confirm').trigger('click')
      await wrapper.get('.filter-trigger').trigger('click')
      expect(managerField()?.options).toEqual([expect.objectContaining({ value: 'E1', ...avatar })])
      await wrapper.setProps({ cycleId: 2 })
      await wrapper.get('.filter-trigger').trigger('click')
      expect(managerField()?.options).toEqual([])
      expect(lookup.mock.calls).toEqual([[1, { keyword: '张三', offset: 0, limit: 20 }]])
    } finally { lookup.mockRestore(); wrapper.unmount() }
  })

  it('renders administrator avatars on first paint without searching and drops them on cycle change', async () => {
    const lookup = vi.spyOn(performanceCycleApi, 'listPeoplePage')
    const wrapper = mount(PerformanceProjectSettings, {
      props: { cycleId: 1, projects: [project({ administrators: ['同名', '同名'], administrator_employee_nos: ['A', 'B'],
        administrator_avatars: { A: { avatar_url: '/a.png', avatar_fallback_text: '甲' }, B: { avatar_fallback_text: '乙' } }, unresolved_administrators: ['待确认人员'] })] }, global: { stubs },
    })
    try {
      expect(wrapper.get('[title="A"] img').attributes('src')).toBe('/a.png')
      expect(wrapper.get('[title="B"] .ui-person-avatar').text()).toBe('乙')
      expect(wrapper.findAll('.ui-person-avatar')).toHaveLength(2)
      await wrapper.get('[title="A"] img').trigger('error')
      expect(wrapper.get('[title="A"] .ui-person-avatar').text()).toBe('甲')
      await wrapper.setProps({ cycleId: 2, projects: [project({ administrators: ['同名'], administrator_employee_nos: ['A'] })] })
      expect(wrapper.find('[title="A"] .ui-person-avatar__icon').exists()).toBe(true)
      expect(lookup).not.toHaveBeenCalled()
    } finally { lookup.mockRestore(); wrapper.unmount() }
  })

  it('retains listed administrators even when the cycle member search excludes them', async () => {
    const lookup = vi.spyOn(performanceCycleApi, 'listPeoplePage').mockResolvedValue({ items: [], total: 0, offset: 0, limit: 20 })
    const wrapper = mountSettings()
    try {
      await wrapper.get('.filter-trigger').trigger('click')
      const field = wrapper.findAllComponents(PerformanceFilterField).map(item => item.props('field')).find(item => item.type === 'person')
      expect(field?.type === 'person' && await field.loadOptions?.('E1')).toEqual([expect.objectContaining({ value: 'E1', label: '张三' })])
    } finally { lookup.mockRestore(); wrapper.unmount() }
  })

  it('filters by administrator employee number', async () => {
    const wrapper = mountSettings()
    await wrapper.get('.filter-trigger').trigger('click')
    await wrapper.get('.field[data-key="manager"]').trigger('click')
    await wrapper.get('.confirm').trigger('click')
    expect(wrapper.get('.table-rows').text()).toBe('销售项目,财务项目')
  })
})
