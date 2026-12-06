import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import PerformanceRatingControl from './PerformanceRatingControl.vue'

const options = [{ id: 's', label: '卓越', color: '#3370ff' }, { id: 'a', label: '符合预期', color: '#34c724' }]
afterEach(() => { document.body.querySelectorAll('.performance-rating-popover').forEach(node => node.remove()) })

describe('PerformanceRatingControl', () => {
  it('renders and updates label-style ratings', async () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options, displayMode: '标签样式', interactive: true } })
    expect(wrapper.findAll('.performance-rating-control__option').map(item => item.text())).toEqual(['卓越', '符合预期'])
    expect(wrapper.findAll('.performance-rating-control__connector')).toHaveLength(1)
    await wrapper.findAll('.performance-rating-control__option')[1].get('input[type="radio"]').setValue(true)
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['a'])
  })

  it('moves keyboard focus through readonly rating details without selecting a value', async () => {
    const wrapper = mount(PerformanceRatingControl, { attachTo: document.body, props: { options, modelValue: 's', previewHover: true } })
    const [first, second] = wrapper.findAll<HTMLElement>('button[role="radio"]')
    expect([first.element.tabIndex, second.element.tabIndex]).toEqual([0, -1])
    first.element.focus()
    await first.trigger('keydown', { key: 'ArrowRight' })
    expect(document.activeElement).toBe(second.element)
    expect([first.element.tabIndex, second.element.tabIndex]).toEqual([-1, 0])
    expect(second.attributes('aria-checked')).toBe('false')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('renders and updates dropdown-style ratings', async () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options, displayMode: '下拉样式', interactive: true } })
    expect(wrapper.find('.performance-rating-control__labels').exists()).toBe(false)
    wrapper.getComponent({ name: 'PerformanceSearchSelect' }).vm.$emit('update:modelValue', 's')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['s'])
  })

  it.each(['标签样式', '下拉样式'] as const)('derives unknown from the shared configuration in %s without mutating options', async displayMode => {
    const source = [...options, { id: '__unknown__', label: '旧值' }]
    const wrapper = mount(PerformanceRatingControl, { props: { options: source, displayMode, interactive: true, allowUnknown: true }, global: { stubs: { Teleport: true } } })
    if (displayMode === '下拉样式') await wrapper.get('.performance-select-shell__selector').trigger('click')
    const selector = displayMode === '标签样式' ? '.rating-option' : '[role="option"]'
    expect(wrapper.findAll(selector).map(option => option.text())).toEqual(['卓越', '符合预期', '不了解'])
    if (displayMode === '标签样式') await wrapper.findAll(selector)[2].get('input[type="radio"]').setValue(true)
    else await wrapper.findAll(selector)[2].trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['__unknown__'])
    expect(source[2].label).toBe('旧值')
    await wrapper.setProps({ allowUnknown: false, options })
    if (displayMode === '下拉样式') await wrapper.get('.performance-select-shell__selector').trigger('click')
    expect(wrapper.findAll(selector).map(option => option.text())).toEqual(['卓越', '符合预期'])
    wrapper.unmount()
  })

  it('shows the code, name and description on readonly preview hover without changing the answer', async () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options: [{ id: 'one', code: '1星', label: '1星', name: '不合格', description: '交付结果低于预期', color: 'rgb(251, 191, 188)' }], previewHover: true }, attachTo: document.body })
    const option = wrapper.get('.rating-option')
    expect(option.text()).toBe('1星')
    expect(option.attributes('disabled')).toBeUndefined()
    await option.trigger('mouseenter')
    const popup = document.body.querySelector('.performance-rating-popover') as HTMLElement
    expect(popup?.textContent).toContain('1星')
    expect(popup?.textContent).toContain('不合格')
    expect(popup?.textContent).toContain('交付结果低于预期')
    expect(popup.querySelector('.performance-popover__arrow svg')?.getAttribute('viewBox')).toBe('0 0 16 8')
    expect((popup.querySelector('.performance-rating-control__code') as HTMLElement).style.backgroundColor).toBe('rgb(253, 226, 226)')
    await option.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    await option.trigger('mouseleave')
    expect(document.body.querySelector('.performance-rating-popover')).toBeNull()
    wrapper.unmount()
  })

  it('keeps code, hover details, configured selected fill and selection interactive together', async () => {
    const configured = { id: 'one', code: '1星', label: '未达标', name: '不合格', description: '结果低于标准', color: 'rgb(251, 191, 188)' }
    const wrapper = mount(PerformanceRatingControl, { props: { options: [configured, { id: 'five', code: '5星', label: '卓越', name: '卓越', description: '结果突出', color: 'rgb(183, 237, 177)' }], modelValue: 'one', interactive: true }, attachTo: document.body })
    const selected = wrapper.findAll('.rating-option')[0]
    expect(selected.text()).toBe('1星')
    expect(selected.get<HTMLInputElement>('input[type="radio"]').element.checked).toBe(true)
    expect(selected.attributes('style')).toContain('background: rgb(253, 226, 226)')
    await selected.trigger('mouseenter')
    const popup = document.body.querySelector('.performance-rating-popover') as HTMLElement
    expect(popup.textContent).toContain('1星')
    expect(popup.textContent).toContain('不合格')
    expect(popup.textContent).toContain('结果低于标准')
    expect((popup.querySelector('.performance-rating-control__code') as HTMLElement).style.backgroundColor).toBe('rgb(253, 226, 226)')
    await wrapper.findAll('.rating-option')[1].get('input[type="radio"]').setValue(true)
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['five'])
    expect(wrapper.emitted('update:modelValue')?.at(-1)).not.toContain('1星')
    wrapper.unmount()
  })

  it('shows the selected dropdown code/details but keeps its options selectable', async () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options: [{ id: 'one', code: 'A', label: '优秀', name: '卓越', description: '达到目标', color: 'rgb(183, 237, 177)' }], displayMode: '下拉样式', modelValue: 'one', interactive: true }, attachTo: document.body })
    const selected = wrapper.get('.performance-rating-control__shared-select')
    expect(selected.text()).toContain('A')
    expect(selected.attributes('style')).toContain('background: rgb(217, 245, 214)')
    await selected.trigger('mouseenter')
    expect(document.body.querySelector('.performance-rating-popover')?.textContent).toContain('达到目标')
    await selected.get('.performance-select-shell__selector').trigger('click')
    ;(document.body.querySelector('.performance-select-shell__popup [role="option"]') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['one'])
    expect(document.body.querySelector('.performance-rating-popover')).toBeNull()
    wrapper.unmount()
  })

  it('keeps the readonly dropdown preview non-editable while showing maintained grade details', async () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options: [{ id: 'one', code: '1星', label: '不合格', name: '不合格', description: '交付结果低于预期', color: 'rgb(251, 191, 188)' }], displayMode: '下拉样式', modelValue: 'one', previewHover: true }, attachTo: document.body })
    const preview = wrapper.get('.rating-select-preview')
    expect(preview.text()).toContain('1星')
    await preview.trigger('mouseenter')
    expect(document.body.querySelector('.performance-rating-popover')?.textContent).toContain('交付结果低于预期')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('renders a readonly dropdown preview', () => {
    const wrapper = mount(PerformanceRatingControl, { props: { options, displayMode: '下拉样式', modelValue: 'a' } })
    expect(wrapper.find('select').exists()).toBe(false)
    expect(wrapper.get('.rating-select-preview').text()).toContain('符合预期')
  })
})
