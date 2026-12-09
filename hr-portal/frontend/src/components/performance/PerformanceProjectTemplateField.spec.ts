import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import PerformanceProjectTemplateField from './PerformanceProjectTemplateField.vue'
import PerformanceTemplatePickerDialog from './PerformanceTemplatePickerDialog.vue'
import PerformanceTemplatePreviewButton from './PerformanceTemplatePreviewButton.vue'
import { performanceTemplateApi } from '@/api/performance'
import fieldSource from './PerformanceProjectTemplateField.vue?raw'
import { readFileSync } from 'node:fs'

vi.mock('@/api/performance', () => ({
  performanceTemplateApi: { getWorkflow: vi.fn().mockResolvedValue({ nodes: [], content_library: [] }) },
}))

const templates = [
  { template_id: 11, name: '半年度绩效评估', description: '半年度评估-360自愿评估', status: 'active' as const },
  { template_id: 12, name: '全年度绩效评估', description: '全年度评估-360自愿评估', status: 'active' as const },
]
function field(extra = {}) {
  return mount(PerformanceProjectTemplateField, { props: { modelValue: null, templates, ...extra }, global: { stubs: { teleport: true } } })
}
function action(wrapper: ReturnType<typeof field>, text: string) { return wrapper.findAll('button').find(item => item.text() === text)! }

describe('project template selection', () => {
  it('uses the captured 36px SVG before the selected template only', async () => {
    const wrapper = field()
    expect(wrapper.find('.selected-template').exists()).toBe(false)
    await wrapper.setProps({ modelValue: 11 })
    expect(wrapper.find('.selected-template').exists()).toBe(true)
    const iconStyle = fieldSource.match(/\.selected-template::before\s*\{([^}]+)\}/)?.[1]
    expect(iconStyle).toContain('width: var(--performance-template-icon-size)')
    expect(iconStyle).toContain('height: var(--performance-template-icon-size)')
    expect(iconStyle).toContain('margin-right: var(--performance-template-icon-gap)')
    const tokenSource = readFileSync('src/styles/tokens.css', 'utf8')
    expect(tokenSource).toContain('--performance-template-icon-size: 36px;')
    expect(tokenSource).toContain('--performance-template-icon-gap: var(--spacing-3);')
    const image = tokenSource.match(/--performance-template-icon-image:\s*url\("data:image\/svg\+xml;base64,([^"\)]+)"\)/)?.[1]
    expect(image).toBeTruthy()
    const svg = Buffer.from(image!, 'base64').toString('utf8')
    expect(svg).toContain('viewBox="0 0 32 32"')
    expect(svg).toContain('M5.3335 3.33333C5.3335 2.59695')
    expect(svg).toContain('fill="#3370FF"')
    expect(svg).toContain('fill="#245BDB"')
    expect((svg.match(/<path /g) || []).length).toBe(5)
    wrapper.unmount()
  })

  it('opens the shared dialog from the centered text button and commits only on confirm', async () => {
    const wrapper = field()
    await action(wrapper, '选择绩效模板').trigger('click')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(action(wrapper, '确定').attributes('disabled')).toBeDefined()
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    await action(wrapper, '确定').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[12]])
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the saved template card and reopens the same picker with its current selection', async () => {
    const wrapper = field({ modelValue: 11 })
    const picker = (wrapper.getComponent(PerformanceTemplatePickerDialog).vm as any).$.uid
    expect(wrapper.get('.selected-template').text()).toContain(templates[0].description)
    expect(wrapper.get('.template-tag').text()).toBe('绩效评估')
    expect(wrapper.get('[aria-label="切换模板"]').text()).toBe('切换模板')
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    expect((wrapper.getComponent(PerformanceTemplatePickerDialog).vm as any).$.uid).toBe(picker)
    expect((wrapper.findAll('input[type="radio"]')[0].element as HTMLInputElement).checked).toBe(true)
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    await action(wrapper, '取消').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.get('.selected-template').text()).toContain(templates[0].name)
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    expect((wrapper.findAll('input[type="radio"]')[0].element as HTMLInputElement).checked).toBe(true)
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    await action(wrapper, '确定').trigger('click')
    await wrapper.setProps({ modelValue: 12 })
    expect(wrapper.get('.selected-template').text()).toContain(templates[1].name)
    wrapper.unmount()
  })

  it('uses one preview for a candidate and the selected card, disabling only the use action after selection', async () => {
    vi.mocked(performanceTemplateApi.getWorkflow).mockClear()
    const wrapper = field()
    await action(wrapper, '选择绩效模板').trigger('click')
    expect(wrapper.findAllComponents(PerformanceTemplatePreviewButton)).toHaveLength(2)
    await wrapper.findAll('button').filter(item => item.text() === '预览')[1].trigger('click')
    const preview = () => wrapper.get('.performance-template-preview-dialog')
    const title = () => preview().get('.full-screen-modal-header-title')
    const use = () => preview().get('button.template-preview-use')
    expect(title().text()).toBe(`预览${templates[1].name}`)
    expect(title().attributes('id')).toBe(preview().attributes('aria-labelledby'))
    expect(preview().get('.full-screen-modal-header-back').text()).toBe('返回')
    expect(preview().find('button[aria-label="关闭"]').exists()).toBe(false)
    expect(preview().find('[aria-label="模板预览"]').exists()).toBe(true)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(use().text()).toBe('使用模板')
    expect(use().attributes('disabled')).toBeUndefined()
    await use().trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[12]])
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)

    await wrapper.setProps({ modelValue: 12 })
    const cardPreview = wrapper.get('.selected-template button[aria-label="预览"]')
    expect(cardPreview.attributes('disabled')).toBeUndefined()
    await cardPreview.trigger('click')
    expect(title().text()).toBe(`预览${templates[1].name}`)
    expect(preview().find('[aria-label="模板预览"]').exists()).toBe(true)
    expect(use().attributes('disabled')).toBeDefined()
    await use().trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[12]])
    expect(vi.mocked(performanceTemplateApi.getWorkflow).mock.calls).toEqual([[12], [12]])
    wrapper.unmount()
  })

  it('returns to the picker without changing its draft or selecting the previewed template', async () => {
    const wrapper = field({ modelValue: 11 })
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    await wrapper.findAll('button').filter(item => item.text() === '预览')[1].trigger('click')
    expect(wrapper.get('.template-preview-use').attributes('disabled')).toBeDefined()
    await wrapper.get('.performance-template-preview-dialog .full-screen-modal-header-back').trigger('click')
    expect(wrapper.find('.performance-template-preview-dialog').exists()).toBe(false)
    expect((wrapper.findAll('input[type="radio"]')[1].element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it.each(['取消', '关闭'])('does not save a tentative selection when using %s', async label => {
    const wrapper = field({ modelValue: 11 })
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    await wrapper.findAll('input[type="radio"]')[1].setValue()
    if (label === '关闭') await wrapper.get('[aria-label="关闭"]').trigger('click')
    else await action(wrapper, label).trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('distinguishes empty, loading and failed states without global-library fallback', async () => {
    const wrapper = field({ templates: [] })
    await action(wrapper, '选择绩效模板').trigger('click')
    expect(wrapper.text()).toContain('当前周期尚未配置绩效模板')
    expect(action(wrapper, '确定').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ loading: true })
    expect(wrapper.text()).toContain('正在加载绩效模板')
    await wrapper.setProps({ loading: false, error: '加载失败' })
    expect(wrapper.find('[role="dialog"] [role="alert"]').text()).toContain('加载失败')
    await wrapper.find('[role="dialog"]').findAll('button').find(button => button.text() === '重试')!.trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the selected template preview available without allowing changes when locked', async () => {
    const wrapper = field({ modelValue: 11, disabled: true })
    const switchButton = wrapper.get('[aria-label="切换模板"]')
    expect(switchButton.attributes('disabled')).toBeDefined()
    await switchButton.trigger('click')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)

    const previewButton = wrapper.get('.selected-template button[aria-label="预览"]')
    expect(previewButton.attributes('disabled')).toBeUndefined()
    await previewButton.trigger('click')
    const preview = wrapper.get('.performance-template-preview-dialog')
    expect(preview.get('.full-screen-modal-header-title').text()).toBe(`预览${templates[0].name}`)
    expect(preview.get('.template-preview-use').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('prevents selecting an inactive candidate', async () => {
    const wrapper = field({ modelValue: 11, templates: [{ ...templates[0], status: 'inactive' }, templates[1]] })
    await wrapper.get('[aria-label="切换模板"]').trigger('click')
    expect(wrapper.findAll('input')[0].attributes('disabled')).toBeDefined()
    expect(action(wrapper, '确定').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
