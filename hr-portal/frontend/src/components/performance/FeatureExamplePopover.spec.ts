import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import FeatureExamplePopover from './FeatureExamplePopover.vue'

enableAutoUnmount(afterEach)
afterEach(() => { vi.useRealTimers() })

describe('FeatureExamplePopover', () => {
  it('鼠标移入后展示示例标题与图片，移出后关闭', async () => {
    vi.useFakeTimers()
    const wrapper = mount(FeatureExamplePopover, {
      attachTo: document.body,
      props: { image: '/assets/workplace/more-entrance-example.png' },
      global: { stubs: { Teleport: false } },
    })
    const trigger = wrapper.get('.feature-example-popover__trigger')
    expect(trigger.text()).toBe('查看功能示例')
    expect(trigger.attributes('style')).toContain('margin-left: var(--spacing-2)')

    await trigger.trigger('mouseenter')
    vi.advanceTimersByTime(124)
    await wrapper.vm.$nextTick()
    const content = document.body.querySelector<HTMLElement>('.feature-example-popover__content')
    expect(content).not.toBeNull()
    expect(content?.querySelector('.feature-example-popover__title')?.textContent).toBe('示例')
    expect(content?.querySelector('.feature-example-popover__image')?.getAttribute('src')).toBe('/assets/workplace/more-entrance-example.png')

    await trigger.trigger('mouseleave')
    vi.advanceTimersByTime(124)
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('.feature-example-popover__content')).toBeNull()
  })

  it('gap 传 0 时触发文本无左间距（公告功能场景）', () => {
    const wrapper = mount(FeatureExamplePopover, { props: { image: 'x.png', gap: 0 } })
    expect(wrapper.get('.feature-example-popover__trigger').attributes('style')).toContain('margin-left: 0')
  })
})
