import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PerformanceHrbpPermissionTable from './PerformanceHrbpPermissionTable.vue'
import PerformancePermissionButton from './PerformancePermissionButton.vue'

const rows = [{ id: 1, hrbp: 'HRBP 示例', scope: '示例部门', invisiblePeople: '示例人员' }]
const permissionButtonStub = {
  inheritAttrs: false,
  props: { danger: Boolean, variant: String },
  emits: ['click'],
  template: '<button v-bind="$attrs" @click="$emit(\'click\')"><slot /></button>',
}

describe('PerformanceHrbpPermissionTable', () => {
  it('renders the captured columns and emits static list actions', async () => {
    const wrapper = mount(PerformanceHrbpPermissionTable, {
      props: { rows, total: 1 },
      global: { stubs: { PerformancePermissionButton: permissionButtonStub } },
    })

    expect(wrapper.findAll('th').map(column => column.text())).toEqual(['', 'HRBP', '本周期负责范围', '不可见人员', '操作'])
    await wrapper.get('input[aria-label="选择HRBP 示例"]').setValue(true)
    expect(wrapper.emitted('selection-change')).toEqual([[rows]])
    expect(wrapper.get('input[aria-label="全选"]').element).toHaveProperty('checked', true)
    await wrapper.get('.permission-create-button').trigger('click')

    const buttons = wrapper.findAllComponents(PerformancePermissionButton)
    expect(buttons).toHaveLength(2)
    expect(wrapper.findAll('.row-action')).toHaveLength(2)
    expect((buttons[0] as any).props('danger')).toBe(false)
    expect((buttons[1] as any).props('danger')).toBe(false)
    expect(wrapper.emitted('create')).toHaveLength(1)
  })

  it('clears the current page selection when changing pages', async () => {
    const wrapper = mount(PerformanceHrbpPermissionTable, {
      props: { rows, total: 2, page: 1, pageSize: 1 },
      global: { stubs: { PerformancePermissionButton: permissionButtonStub } },
    })
    await wrapper.get('input[aria-label="全选"]').setValue(true)
    await wrapper.setProps({ page: 2, rows: [{ id: 2, hrbp: '另一位 HRBP', scope: '示例部门', invisiblePeople: '' }] })
    expect(wrapper.emitted('selection-change')).toEqual([[rows], [[]]])
    expect(wrapper.get('input[aria-label="全选"]').element).toHaveProperty('indeterminate', false)
    await wrapper.setProps({ page: 1, rows })
    expect(wrapper.get('input[aria-label="选择HRBP 示例"]').element).toHaveProperty('checked', false)
    wrapper.unmount()
  })
})
