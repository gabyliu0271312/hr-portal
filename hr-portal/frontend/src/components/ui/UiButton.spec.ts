import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import UiButton from './UiButton.vue'
import buttonSource from './UiButton.vue?raw'

describe('UiButton', () => {
  it('maps variants to shared state classes and disables loading actions', () => {
    const wrapper = mount(UiButton, {
      props: { variant: 'primary', loading: true },
      slots: { default: '保存' },
    })

    expect(wrapper.get('button').classes()).toContain('performance-button--primary')
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button').attributes('aria-busy')).toBe('true')
    expect(wrapper.text()).toContain('保存')
  })

  it.each([{ disabled: true }, { loading: true }])('keeps shared link actions natively disabled for %j', async state => {
    const wrapper = mount(UiButton, { props: { variant: 'link', ...state }, slots: { default: '编辑' } })
    expect(wrapper.get('button').classes()).toContain('performance-button--link')
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('click')).toBeUndefined()
    wrapper.unmount()
  })

  it.each(['text', 'link'] as const)('uses the shared disabled token for %s actions', async variant => {
    const wrapper = mount(UiButton, { props: { variant, disabled: true }, slots: { default: '删除' } })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('click')).toBeUndefined()
    expect(buttonSource).toContain('.performance-button--text:disabled, .performance-button--link:disabled { color: var(--performance-button-link-disabled-color); opacity: 1; }')
    wrapper.unmount()
  })

  it('replaces the notice action icon with the loading spinner while keeping the label', async () => {
    const wrapper = mount(UiButton, {
      props: { variant: 'notice-action' },
      slots: { icon: '<svg />', default: '编辑' },
    })

    expect(wrapper.find('.performance-button__icon svg').exists()).toBe(true)
    await wrapper.setProps({ loading: true })
    expect(wrapper.find('svg').exists()).toBe(false)
    expect(wrapper.find('.performance-button__icon .performance-button__spinner').exists()).toBe(true)
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button').attributes('aria-busy')).toBe('true')
    expect(wrapper.text()).toBe('编辑')
  })

  it('emits the native click event for enabled actions', async () => {
    const wrapper = mount(UiButton, { slots: { default: '取消' } })

    await wrapper.get('button').trigger('click')

    expect(wrapper.emitted('click')).toHaveLength(1)
  })
})
