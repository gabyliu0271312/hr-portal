import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceMultiSelect from './PerformanceMultiSelect.vue'
import PerformanceRoleMultiSelect from './PerformanceRoleMultiSelect.vue'
import PerformanceSelectShell from './PerformanceSelectShell.vue'

const options = ['1', '2', '3', '4', '5', '6', '7'].map(value => ({ value, label: `周${value}` }))
const stubs = { Teleport: true, ElPopover: { template: '<div><slot name="reference" /><slot /></div>' } }
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

function mockLayout(initialWidth = 160) {
  let width = initialWidth
  const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const size = this.classList.contains('performance-select-shell__content') ? width
      : this.classList.contains('performance-select-shell__measure-tag') ? 60
        : this.classList.contains('performance-select-shell__overflow-count') ? 28 : 6
    return { x: 0, y: 0, top: 0, left: 0, right: size, bottom: 28, width: size, height: 28, toJSON: () => ({}) }
  })
  return { spy, resize: (next: number) => { width = next } }
}
function create(values: string[], width = 160) {
  const layout = mockLayout(width)
  const wrapper = mount(PerformanceSearchSelect, {
    props: { modelValue: values, options, multiple: true, 'onUpdate:modelValue': value => { void wrapper.setProps({ modelValue: value }) } },
    global: { stubs },
  })
  return { wrapper, layout }
}
const visibleLabels = (wrapper: ReturnType<typeof mount>) => wrapper.findAll('.performance-select-shell__content > .performance-select-shell__tag > .performance-select-shell__tag-content').map(tag => tag.text())

describe('shared performance selectors', () => {
  it('repositions when async popup content grows and clamps its width without remeasuring tags', async () => {
    let height = 40
    let resized: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal('ResizeObserver', class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(element: Element) { if (element.classList.contains('performance-select-shell__popup')) resized = this.callback }
      disconnect = disconnect
    })
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const popup = this.classList.contains('performance-select-shell__popup')
      return { x: 10, y: popup ? 0 : 500, left: 10, right: 710, top: popup ? 0 : 500, bottom: popup ? height : 532, width: 700, height: popup ? height : 32, toJSON: () => ({}) }
    })
    vi.spyOn(window, 'innerWidth', 'get').mockReturnValue(390)
    vi.spyOn(window, 'innerHeight', 'get').mockReturnValue(600)
    const visualViewport = Object.assign(new EventTarget(), { width: 390, height: 600, offsetTop: 0, offsetLeft: 0 })
    const viewportDescriptor = Object.getOwnPropertyDescriptor(window, 'visualViewport')
    Object.defineProperty(window, 'visualViewport', { configurable: true, value: visualViewport })
    const wrapper = mount(PerformanceSelectShell, { props: { modelValue: [], popupWidth: 700 }, global: { stubs } })
    try {
      await wrapper.get('.performance-select-shell__selector').trigger('click')
      await flushPromises()
      const popup = () => wrapper.get('.performance-select-shell__popup')
      expect(popup().attributes('style')).toContain('width: 374px')
      expect(popup().attributes('style')).toContain('top: 536px')
      height = 166
      expect(resized).toBeTypeOf('function')
      expect(popup().element.getBoundingClientRect().height).toBe(166)
      resized?.([], {} as ResizeObserver)
      await flushPromises()
      expect(popup().attributes('style')).toContain('top: 330px')
      Object.assign(visualViewport, { width: 320, height: 320, offsetTop: 200 })
      height = 420
      visualViewport.dispatchEvent(new Event('resize'))
      await flushPromises()
      expect(popup().attributes('style')).toContain('width: 304px')
      expect(popup().attributes('style')).toContain('max-height: 288px')
      expect(popup().attributes('style')).toContain('top: 208px')
    } finally {
      wrapper.unmount()
      if (viewportDescriptor) Object.defineProperty(window, 'visualViewport', viewportDescriptor)
      else Reflect.deleteProperty(window, 'visualViewport')
    }
    expect(disconnect).toHaveBeenCalled()
  })
  it('separates selection from activity and navigates filtered enabled options with the keyboard', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: '1', selectionStyle: 'plain', options: [{ value: '1', label: '第一项' }, { value: '2', label: '禁用项', disabled: true }, { value: '3', label: '第三项' }] },
      global: { stubs }, attachTo: document.body,
    })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    await wrapper.findAll('[role="option"]')[2].trigger('mouseenter')
    expect(wrapper.findAll('[role="option"]')[0].classes()).toContain('is-selected')
    expect(wrapper.findAll('[role="option"]')[0].classes()).not.toContain('is-active')
    await wrapper.get('input').trigger('keydown', { key: 'ArrowUp' })
    expect(wrapper.findAll('[role="option"]')[0].classes()).toContain('is-active')
    await wrapper.get('input').trigger('keydown', { key: 'ArrowDown' })
    await wrapper.get('input').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['3'])
    expect(wrapper.get('input').attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(wrapper.get('input').element)
    wrapper.unmount()

    const search = mount(PerformanceSearchSelect, { props: { modelValue: [], multiple: true, options }, global: { stubs } })
    await search.get('input').setValue('周7')
    await search.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    await search.get('input').trigger('keydown', { key: 'ArrowDown' })
    await search.get('input').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(search.emitted('update:modelValue')?.at(-1)).toEqual([['7']])
    expect(search.get('input').element.value).toBe('')
    expect(search.get('input').attributes('aria-expanded')).toBe('true')
    expect(search.findAll('[role="option"]')).toHaveLength(options.length)
    search.unmount()
  })

  it('commits the focused option rather than the hovered option on Enter', async () => {
    const { wrapper } = create([])
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    const [first, second] = wrapper.findAll<HTMLButtonElement>('[role="option"]')
    await first.trigger('focus')
    await second.trigger('mouseenter')
    await first.trigger('keydown', { key: 'Enter' })
    expect(wrapper.props('modelValue')).toEqual(['1'])
    wrapper.unmount()
  })

  it('clears a remote multi-person query after picking but keeps the name for the next search', async () => {
    const wrapper = mount(PerformancePersonSelect, {
      props: {
        modelValue: [], multiple: true, options: [{ value: 'E1', label: '成员一' }, { value: 'E2', label: '成员二' }],
        'onUpdate:modelValue': value => { void wrapper.setProps({ modelValue: value }) },
      },
      global: { stubs }, attachTo: document.body,
    })
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    await input.setValue('E1')
    await wrapper.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(wrapper.props('modelValue')).toEqual(['E1'])
    expect(visibleLabels(wrapper)).toEqual(['成员一'])
    expect(input.element.value).toBe('')
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(input.element)
    expect(wrapper.emitted('search')).toEqual([['E1']])

    await wrapper.setProps({ options: [{ value: 'E2', label: '成员二' }] })
    await input.setValue('E2')
    await wrapper.get('[role="option"]').trigger('click')
    expect(wrapper.props('modelValue')).toEqual(['E1', 'E2'])
    expect(visibleLabels(wrapper)).toEqual(['成员一', '成员二'])
    expect(input.element.value).toBe('')
    expect(wrapper.emitted('search')).toEqual([['E1'], ['E2']])
    wrapper.unmount()
  })

  it('keeps the input focused immediately after mouse-selecting a single value', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: null, options: [{ value: '1', label: '第一项' }], 'onUpdate:modelValue': value => { void wrapper.setProps({ modelValue: value }) } },
      global: { stubs }, attachTo: document.body,
    })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    await wrapper.findAll('[role="option"]')[0].trigger('click')
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['1'])
    expect(document.activeElement).toBe(wrapper.get('input').element)
    expect(wrapper.find('.performance-select-shell').classes()).toContain('performance-select-shell--selection-focus')
    wrapper.unmount()
  })

  it('leaves editing after selecting a remote single person and re-enters on the next click', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: null, remoteSearch: true, searchPrefix: true, tagClosable: false, options: [{ value: '1', label: '姓名' }], 'onUpdate:modelValue': value => { void wrapper.setProps({ modelValue: value }) } },
      global: { stubs }, attachTo: document.body,
    })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    await wrapper.get('input').setValue('姓名')
    await flushPromises()
    await wrapper.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['1'])
    expect(document.activeElement).not.toBe(wrapper.get('input').element)
    expect(wrapper.get('input').element.value).toBe('')
    expect(wrapper.get('input').attributes('aria-expanded')).toBe('false')
    expect(visibleLabels(wrapper)).toEqual(['姓名'])
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(wrapper.get('input').element)
    expect(wrapper.get('input').element.selectionStart).toBe(0)
    expect(wrapper.get('input').attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })

  it('keeps a remote single-person tag during replacement and closes on selection', async () => {
    mockLayout(48)
    const wrapper = mount(PerformancePersonSelect, {
      props: { modelValue: '1', keepSelectedOnSearch: true, options: [{ value: '1', label: '同名', subLabel: 'E1', selectedLabel: 'E1 · 同名' }, { value: '2', label: '同名', subLabel: 'E2', selectedLabel: 'E2 · 同名' }], 'onUpdate:modelValue': value => { void wrapper.setProps({ modelValue: value }) } },
      global: { stubs }, attachTo: document.body,
    })
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    await input.trigger('focus')
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(wrapper.emitted('search')).toBeUndefined()
    await input.setValue('不存在')
    expect(wrapper.get('.performance-flat-option-list__empty').text()).toBe('没有找到相关结果')
    const chip = wrapper.get('.performance-select-shell__content > .performance-select-shell__tag')
    expect(chip.isVisible()).toBe(true)
    expect(chip.attributes('title')).toBe('E1 · 同名')
    expect(wrapper.find('.performance-select-shell__content .performance-select-shell__overflow-count').exists()).toBe(false)
    await input.setValue('E2')
    await wrapper.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toEqual([['2']])
    expect(input.element.value).toBe('')
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(visibleLabels(wrapper)).toEqual(['E2 · 同名'])
    wrapper.unmount()
  })

  it.each([false, true])('hides the placeholder during IME composition without searching (multiple: %s)', async multiple => {
    const wrapper = mount(PerformancePersonSelect, {
      props: { modelValue: multiple ? [] : null, options: [], multiple, placeholder: '搜索成员' },
      global: { stubs },
    })
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    const placeholder = () => wrapper.find('.performance-select-shell__placeholder')
    async function composition(type: string, data = '') {
      input.element.dispatchEvent(new CompositionEvent(type, { bubbles: true, data }))
      await wrapper.vm.$nextTick()
    }
    await input.trigger('focus')
    await composition('compositionstart')
    expect(placeholder().text()).toBe('搜索成员')
    if (multiple) {
      input.element.value = 'li'
      await input.trigger('input', { isComposing: true })
    } else {
      await composition('compositionupdate', 'li')
    }
    expect(placeholder().exists()).toBe(false)
    expect(input.attributes('placeholder')).toBeUndefined()
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(wrapper.emitted('search')).toBeUndefined()

    input.element.value = ''
    await composition('compositionend')
    expect(placeholder().text()).toBe('搜索成员')
    expect(input.attributes('placeholder')).toBe('搜索成员')
    expect(wrapper.emitted('search')).toBeUndefined()

    await composition('compositionstart')
    await composition('compositionupdate', 'li')
    input.element.value = '李'
    await composition('compositionend', '李')
    expect(placeholder().exists()).toBe(false)
    expect(input.attributes('aria-expanded')).toBe('true')
    expect(wrapper.emitted('search')).toEqual([['李']])
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not overlay the previously selected name on a new single-person composition', async () => {
    const wrapper = mount(PerformancePersonSelect, {
      props: { modelValue: 'E1', options: [{ value: 'E1', label: '张三' }] }, global: { stubs },
    })
    const input = wrapper.get<HTMLInputElement>('[role="combobox"]')
    const tag = wrapper.get<HTMLElement>('.performance-select-shell__content > .performance-select-shell__tag')
    expect(tag.element.style.display).not.toBe('none')
    input.element.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    input.element.dispatchEvent(new CompositionEvent('compositionupdate', { bubbles: true, data: 'li' }))
    await wrapper.vm.$nextTick()
    expect(tag.element.style.display).toBe('none')
    expect(wrapper.emitted('search')).toBeUndefined()
    input.element.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(tag.element.style.display).not.toBe('none')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('shows person display names, searches employee numbers and preserves names when remote options change', async () => {
    const wrapper = mount(PerformancePersonSelect, { props: {
      modelValue: ['900162'], multiple: true,
      options: [{ value: '900162', label: 'judy.zhu朱君兰（900162）', subLabel: '研发' }],
    }, global: { stubs } })
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['judy.zhu朱君兰'])
    await wrapper.get('input').setValue('900162')
    await flushPromises()
    expect(wrapper.get('[role="option"]').text()).toContain('judy.zhu朱君兰')
    expect(wrapper.get('[role="option"]').text()).not.toContain('900162')
    await wrapper.setProps({ options: [] })
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['judy.zhu朱君兰'])
    await wrapper.setProps({ options: [{ value: '900162', label: '旧标签', display_name: '更新姓名' }], disabled: true })
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['更新姓名'])
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps person identities distinct for duplicate names and submits employee numbers', async () => {
    const wrapper = mount(PerformancePersonSelect, { props: {
      modelValue: [], multiple: true, remoteSearch: false,
      options: [{ value: 'E1', label: '同名(E1)' }, { value: 'E2', label: '同名（E2）' }],
    }, global: { stubs } })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual(['同名', '同名'])
    await wrapper.findAll('[role="option"]')[1].trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([['E2']])
    await wrapper.setProps({ modelValue: ['unresolved'], options: [] })
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['人员信息不可用'])
    wrapper.unmount()
  })

  it('supports detailed single options and a shared footer without changing ordinary selectors', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: '1', selectionStyle: 'plain', optionLayout: 'detailed', ariaLabel: '目标周期', options: [{ value: '1', label: '全年', subLabel: '2026-01-01 - 2026-12-31' }] },
      slots: { footer: '<button>新建</button>' },
      global: { stubs },
    })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    expect(wrapper.get('[role="listbox"]').classes()).toContain('performance-flat-option-list--detailed')
    expect(wrapper.get('.performance-flat-option-list__sub').text()).toBe('2026-01-01 - 2026-12-31')
    expect(wrapper.get('.performance-flat-option-list__footer').text()).toBe('新建')
    await wrapper.get('[role="option"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['1'])
    expect(wrapper.get('[role="combobox"]').attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })
  it('locks referenced tags and clear while allowing other tags to be removed and the menu to open', async () => {
    const wrapper = mount(PerformanceSelectShell, {
      props: { modelValue: ['1', '2'], selectedItems: options.slice(0, 2), lockedValues: ['1'] },
      global: { stubs },
    })
    await flushPromises()
    expect(wrapper.get('button[aria-label="移除周1"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button[aria-label="清空已选"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[aria-label="移除周1"]').trigger('click')
    await wrapper.get('button[aria-label="清空已选"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    await wrapper.get('button[aria-label="移除周2"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([['1']])
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    expect(wrapper.get('[role="combobox"]').attributes('aria-expanded')).toBe('true')
    wrapper.unmount()
  })

  it('preserves selected order, reserves the count width and shows only overflow items in the popover', async () => {
    const { wrapper } = create(['5', '1', '3', '7'])
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周5', '周1'])
    expect(wrapper.get('.performance-select-shell__content .performance-select-shell__overflow-count').text()).toBe('+2')
    expect(wrapper.findAll('.performance-select-shell__overflow-items .performance-select-shell__tag-content').map(tag => tag.text())).toEqual(['周3', '周7'])
    await wrapper.get('.performance-select-shell__content button[aria-label="移除周5"]').trigger('click')
    await flushPromises()
    expect(wrapper.props('modelValue')).toEqual(['1', '3', '7'])
    expect(visibleLabels(wrapper)).toEqual(['周1', '周3'])
    expect(wrapper.get('.performance-select-shell__content .performance-select-shell__overflow-count').text()).toBe('+1')
    await wrapper.get('.performance-select-shell__overflow-items button[aria-label="移除周7"]').trigger('click')
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周1', '周3'])
    expect(wrapper.find('.performance-select-shell__content .performance-select-shell__overflow-count').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows all fitting tags without reserving an unnecessary count', async () => {
    const { wrapper } = create(['5', '1', '3'], 188)
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周5', '周1', '周3'])
    expect(wrapper.find('.performance-select-shell__content .performance-select-shell__overflow-count').exists()).toBe(false)
    wrapper.unmount()
  })

  it('does not recalculate labels just because the window resized', async () => {
    const { wrapper, layout } = create(['5', '1', '3', '7'])
    await flushPromises()
    layout.resize(500)
    window.dispatchEvent(new Event('resize'))
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周5', '周1'])
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周5', '周1', '周3', '周7'])
    wrapper.unmount()
  })

  it('uses right checkmarks for single and multiple choices, and appends reselected values', async () => {
    const { wrapper } = create(['5', '1'])
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    expect(wrapper.find('[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.get('[role="listbox"]').attributes('aria-multiselectable')).toBe('true')
    const checked = wrapper.findAll('[role="option"][aria-selected="true"]')
    expect(checked.map(option => option.get('.performance-button__content').element.lastElementChild?.querySelector('svg')?.getAttribute('data-icon'))).toEqual(['ListCheckBoldOutlined', 'ListCheckBoldOutlined'])
    expect(checked.every(option => option.get('svg[data-icon="ListCheckBoldOutlined"]').attributes('aria-hidden') === 'true')).toBe(true)
    expect(wrapper.findAll('.performance-flat-option-list__checkmark')).toHaveLength(2)
    await wrapper.findAll('[role="option"]')[4].trigger('click')
    await wrapper.findAll('[role="option"]')[4].trigger('click')
    expect(wrapper.props('modelValue')).toEqual(['1', '5'])
    await wrapper.setProps({ modelValue: '3', multiple: false, selectionStyle: 'plain' })
    expect(wrapper.findAll('.performance-flat-option-list__checkmark')).toHaveLength(1)
    await wrapper.findAll('[role="option"]')[0].trigger('click')
    expect(wrapper.props('modelValue')).toBe('1')
    expect(wrapper.get('[role="combobox"]').attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })

  it('supports only a counter in narrow fields, keeps old values readable and blocks disabled removal', async () => {
    const { wrapper } = create(['5', '1', '3'], 50)
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual([])
    expect(wrapper.get('.performance-select-shell__content .performance-select-shell__overflow-count').text()).toBe('+3')
    await wrapper.setProps({ modelValue: ['old'], options: [] })
    await flushPromises()
    expect(wrapper.get('.performance-select-shell__overflow-items .performance-select-shell__tag-content').text()).toBe('old')
    await wrapper.setProps({ disabled: true })
    await wrapper.get('.performance-select-shell__overflow-items button').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it.each([PerformanceMultiSelect, PerformanceRoleMultiSelect])('reuses the shared behavior in legacy multiselect wrappers', async component => {
    const wrapper = mount(component as typeof PerformanceMultiSelect, { props: { modelValue: [], options: [] }, global: { stubs } })
    expect(wrapper.findComponent(PerformanceSearchSelect).exists()).toBe(true)
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    expect(wrapper.get('.performance-flat-option-list__empty').text()).toBe('暂无可选项')
    wrapper.unmount()
  })

  it('remoteSearch: keeps the popup closed until a keyword is typed (REA active state has no panel)', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: [], options, multiple: true, remoteSearch: true },
      global: { stubs },
    })
    // active 态（点击选择器、无搜索词）：弹层不出现
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    expect(wrapper.find('.performance-select-shell__popup').exists()).toBe(false)
    // 输入搜索词后：弹层出现且渲染匹配的 options（remoteSearch 下也本地过滤）
    const input = wrapper.get('input.performance-select-shell__input')
    await input.setValue('周1')
    await flushPromises()
    expect(wrapper.find('.performance-select-shell__popup').exists()).toBe(true)
    expect(wrapper.findAll('.performance-flat-option-list__option').map(option => option.text())).toEqual(['周1'])
    // 清空关键词：弹层关闭
    await input.setValue('')
    await flushPromises()
    expect(wrapper.find('.performance-select-shell__popup').exists()).toBe(false)
    wrapper.unmount()
  })

  it('remoteSearch: emits search only when a keyword is present', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: [], options, multiple: true, remoteSearch: true },
      global: { stubs },
    })
    await wrapper.get('.performance-select-shell__selector').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('search')).toBeUndefined()
    const input = wrapper.get('input.performance-select-shell__input')
    await input.setValue('周2')
    await flushPromises()
    const searches = (wrapper.emitted('search') ?? []).flat()
    expect(searches).toContain('周2')
    wrapper.unmount()
  })

  it('keeps a local person pool closed on focus and exposes its active option to assistive technology', async () => {
    const wrapper = mount(PerformancePersonSelect, {
      props: { modelValue: null, options, remoteSearch: false, openOnSearch: true },
      global: { stubs }, attachTo: document.body,
    })
    try {
      const input = wrapper.get<HTMLInputElement>('input[role="combobox"]')
      input.element.focus()
      await input.setValue('  ')
      expect(input.attributes('aria-expanded')).toBe('false')
      expect(input.attributes('aria-controls')).toBeUndefined()
      expect(wrapper.emitted('search')).toBeUndefined()
      await input.setValue('周')
      expect(input.attributes('aria-autocomplete')).toBe('list')
      expect(input.attributes('aria-controls')).toBe(wrapper.get('[role="listbox"]').element.id)
      await input.trigger('keydown', { key: 'ArrowDown' })
      expect(input.attributes('aria-activedescendant')).toBe(wrapper.findAll('[role="option"]')[1].element.id)
      await input.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      expect(wrapper.emitted('update:modelValue')).toEqual([['2']])
      expect(document.activeElement).toBe(input.element)
      expect(input.attributes('aria-activedescendant')).toBeUndefined()
      expect(input.element.value).toBe('')
    } finally { wrapper.unmount() }
  })

  it('renders server-filtered matches without reapplying the query to their labels', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: null, options: [{ value: 'E1', label: '王一' }], optionsSource: 'remote', loading: true },
      global: { stubs },
    })
    try {
      const input = wrapper.get('input')
      await input.setValue('  旧部门  ')
      expect(wrapper.emitted('search')).toEqual([['旧部门']])
      expect(wrapper.find('[role="option"]').exists()).toBe(false)
      expect(wrapper.get('[role="status"]').text()).toBe('搜索中')
      await wrapper.setProps({ loading: false })
      expect(wrapper.get('[role="option"]').text()).toContain('王一')
      await input.trigger('keydown', { key: 'Escape' })
      expect(input.attributes('aria-expanded')).toBe('false')
    } finally { wrapper.unmount() }
  })

  it('highlights the matched search keyword when enabled', async () => {
    const wrapper = mount(PerformanceSearchSelect, {
      props: {
        modelValue: [], multiple: true, remoteSearch: true, highlightQuery: true,
        options: [{ value: '1', label: 'gaby.liu刘琦' }],
      },
      global: { stubs },
    })
    await wrapper.get('input').setValue('gaby')
    await flushPromises()
    expect(wrapper.get('.performance-flat-option-list__highlight').text()).toBe('gaby')
    wrapper.unmount()
  })

  it('keeps every tag visible in auto-height mode', async () => {
    mockLayout(50)
    const wrapper = mount(PerformanceSearchSelect, {
      props: { modelValue: ['1', '2', '3'], options, multiple: true, autoHeight: true },
      global: { stubs },
    })
    await flushPromises()
    expect(visibleLabels(wrapper)).toEqual(['周1', '周2', '周3'])
    expect(wrapper.find('.performance-select-shell__content .performance-select-shell__overflow-count').exists()).toBe(false)
    expect(wrapper.get('.performance-select-shell').classes()).toContain('performance-select-shell--auto-height')
    wrapper.unmount()
  })
})
