import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { describe, expect, it } from 'vitest'
import UiCheckbox from '../ui/UiCheckbox.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'

describe('PerformanceCheckbox', () => {
  it('toggles once from the label slot and renders the shared checkmark', async () => {
    const wrapper = mount(PerformanceCheckbox, {
      attachTo: document.body,
      props: { modelValue: false, label: '必填' },
      slots: { label: '<span class="custom-label">设置为必填字段</span>' },
    })
    try {
      expect(wrapper.getComponent(UiCheckbox).element).toBe(wrapper.element)
      expect(wrapper.get('input').attributes('aria-label')).toBe('必填')
      wrapper.get<HTMLElement>('.custom-label').element.click()
      await nextTick()
      expect(wrapper.emitted('update:modelValue')).toEqual([[true]])
      await wrapper.setProps({ modelValue: true })
      expect(wrapper.get('.ui-checkbox__box').classes()).toContain('ud__checkbox__wallpaper--checked')
      expect(wrapper.get('[data-icon="CheckboxChecked"]').attributes('viewBox')).toBe('0 0 12 12')
      expect(wrapper.get('label').text()).toBe('设置为必填字段')
    } finally { wrapper.unmount() }
  })

  it('passes native input attributes and the invalid state through the wrapper', async () => {
    const wrapper = mount(PerformanceCheckbox, {
      props: { modelValue: true, label: '必填', hideLabel: true, invalid: true },
      attrs: { class: 'extra-class', value: 'required', name: 'rule', 'aria-label': '更名', 'aria-describedby': 'rule-description' },
    })
    const input = wrapper.get('input')
    expect(input.attributes()).toMatchObject({ value: 'required', name: 'rule', 'aria-label': '更名', 'aria-describedby': 'rule-description', 'aria-invalid': 'true' })
    expect(wrapper.classes()).toContain('extra-class')
    expect(wrapper.find('.ui-checkbox__label').exists()).toBe(false)
    await wrapper.setProps({ invalid: false })
    expect(input.attributes('aria-invalid')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps normal checkbox visuals in readonly mode without allowing changes', async () => {
    const wrapper = mount(PerformanceCheckbox, { props: { modelValue: true, label: '预览标签', readonly: true } })
    expect(wrapper.get('input').element.disabled).toBe(true)
    expect(wrapper.get('input').attributes('aria-readonly')).toBe('true')
    expect(wrapper.classes()).toContain('performance-checkbox--readonly')
    expect(wrapper.classes()).not.toContain('performance-checkbox--disabled')
    expect(wrapper.find('[data-icon="CheckboxChecked"]').exists()).toBe(true)
    await wrapper.get('input').trigger('change')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    await wrapper.setProps({ disabled: true })
    expect(wrapper.get('input').attributes('aria-readonly')).toBeUndefined()
    expect(wrapper.classes()).toContain('performance-checkbox--disabled')
    expect(wrapper.classes()).not.toContain('performance-checkbox--readonly')
    await wrapper.get('input').trigger('change')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })
})

describe('UiCheckbox', () => {
  it('supports an icon-only input and keeps a controlled mixed state if the update is not accepted', async () => {
    const wrapper = mount(UiCheckbox, {
      attachTo: document.body,
      props: { modelValue: false, indeterminate: true },
      attrs: { 'aria-label': '全选', id: 'select-all' },
    })
    try {
      const input = wrapper.get('input')
      expect(input.attributes()).toMatchObject({ 'aria-label': '全选', 'aria-checked': 'mixed', id: 'select-all' })
      expect(wrapper.find('.ui-checkbox__label').exists()).toBe(false)
      expect(input.element.indeterminate).toBe(true)
      expect(wrapper.find('[data-icon="CheckboxIndeterminate"]').exists()).toBe(true)
      input.element.click()
      await nextTick()
      expect(wrapper.emitted('update:modelValue')).toEqual([[true]])
      expect(input.element.checked).toBe(false)
      expect(input.element.indeterminate).toBe(true)
      await wrapper.setProps({ modelValue: true })
      expect(wrapper.find('[data-icon="CheckboxChecked"]').exists()).toBe(false)
      await wrapper.setProps({ indeterminate: false })
      expect(input.element.indeterminate).toBe(false)
      expect(input.attributes('aria-checked')).toBeUndefined()
      expect(wrapper.find('[data-icon="CheckboxChecked"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })
})
