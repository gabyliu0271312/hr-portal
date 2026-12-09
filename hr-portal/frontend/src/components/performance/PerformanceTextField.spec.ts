import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PerformanceTextField from './PerformanceTextField.vue'

describe('PerformanceTextField', () => {
  it('fits the shared compact Feishu input to its container and emits edits', async () => {
    const wrapper = mount(PerformanceTextField, { props: { modelValue: '页面名称', variant: 'feishu-input', width: '272px', ariaLabel: '页面名称' } })
    expect(wrapper.get('.feishu-input-wrap').classes()).not.toContain('ui-field-state--border-only')
    expect(wrapper.get('input').attributes('aria-label')).toBe('页面名称')
    expect(wrapper.get<HTMLDivElement>('.performance-text-field').element.style.width).toBe('272px')
    await wrapper.get('input').setValue('修改后的页面')
    expect(wrapper.emitted('update:modelValue')).toEqual([['修改后的页面']])
  })
  it('puts the invalid and disabled states on the visible compact border', async () => {
    const wrapper = mount(PerformanceTextField, { props: { modelValue: '', variant: 'feishu-input', invalid: true } })
    const shell = wrapper.get('.feishu-input-wrap')
    expect(shell.classes()).toContain('ui-field-state')
    expect(shell.attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('input').attributes('aria-invalid')).toBe('true')
    await wrapper.setProps({ invalid: false, disabled: true })
    expect(shell.attributes('aria-invalid')).toBeUndefined()
    expect(shell.attributes('aria-disabled')).toBe('true')
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
  })

  it('keeps the suffix and counter visible when a tall textarea is disabled', async () => {
    const wrapper = mount(PerformanceTextField, {
      props: { modelValue: '角色描述', type: 'textarea', textareaSize: 'tall', maxlength: 2000, showCount: true, disabled: true },
      slots: { suffix: '中文' },
    })
    expect(wrapper.get('textarea').element.disabled).toBe(true)
    expect(wrapper.get('textarea').classes()).toContain('ui-field-state')
    expect(wrapper.get('.textarea-suffix').text()).toContain('中文')
    expect(wrapper.get('.textarea-suffix .ui-tag').text()).toBe('4/2000')
    await wrapper.setProps({ disabled: false })
    expect(wrapper.get('textarea').element.disabled).toBe(false)
    expect(wrapper.get('.textarea-suffix .count--editable').text()).toBe('4/2000')
  })

  it('grows a textarea to its content without a scrollbar', async () => {
    const wrapper = mount(PerformanceTextField, { props: { modelValue: '', type: 'textarea' } })
    const textarea = wrapper.get('textarea')
    Object.defineProperty(textarea.element, 'scrollHeight', { configurable: true, value: 126 })
    await textarea.setValue('第一行\n第二行\n第三行')

    expect(textarea.element.style.height).toBe('126px')
  })
})
