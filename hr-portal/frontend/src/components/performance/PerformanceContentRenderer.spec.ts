import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PerformanceContentRenderer from './PerformanceContentRenderer.vue'
import contentRendererSource from './PerformanceContentRenderer.vue?raw'
import PerformanceRichTextToolbar from './PerformanceRichTextToolbar.vue'
import PerformanceTemplateFieldRenderer from './PerformanceTemplateFieldRenderer.vue'
import PerformancePromptDisplay from './PerformancePromptDisplay.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import { readFileSync } from 'node:fs'
import richTextFieldSource from './PerformanceAssessmentRichTextField.vue?raw'
import templateFieldSource from './PerformanceTemplateFieldRenderer.vue?raw'

const content = {
  type: 'work_summary' as const,
  name: '工作总结',
  description: '本周产出',
  items: [{ id: 'item-1', label: '本周工作', richText: '<p>完成项目</p>' }],
}

describe('performance content shared primitives', () => {
  it.each(['#3B82F6', '#3370ff'])('uses the fixed notice icon color and background for inherited prompt %s', color => {
    const fixed = mount(PerformancePromptNotice, { props: { type: 'info' }, slots: { default: '绩效校准人修改评估内容后会产生修改记录' } })
    const inherited = mount(PerformancePromptDisplay, { props: { value: { title: '', content: '终评提示', color, scope: 'all', showIcon: true } } })
    expect(inherited.get('.performance-prompt-display__icon').attributes('style')).toBe(fixed.get('.prompt-notice__icon').attributes('style'))
    expect(inherited.attributes('style')).toBe(fixed.attributes('style'))
    expect(inherited.attributes('style')).toContain('background-color: var(--performance-prompt-info-background)')
    expect(inherited.get('.performance-prompt-display__icon').attributes('style')).toContain('color: var(--performance-prompt-info-icon)')
    fixed.unmount()
    inherited.unmount()
  })
  it('keeps the hidden presentation tokens shared with unavailable prompt previews', () => {
    const tokenSource = readFileSync('src/styles/tokens.css', 'utf8')
    const promptSource = readFileSync('src/components/performance/PerformancePromptDisplay.vue', 'utf8')
    expect(contentRendererSource).toContain('opacity:var(--performance-content-hidden-opacity)')
    expect(promptSource).toContain('opacity: var(--performance-content-hidden-opacity)')
    expect(tokenSource).toContain('--performance-content-hidden-opacity: 0.5')
    expect(tokenSource).toContain('--performance-content-hidden-text: var(--color-text-placeholder)')
  })

  it('stops item selection from bubbling into the content root', async () => {
    const host = document.createElement('div')
    host.addEventListener('click', () => { throw new Error('item click escaped the selection frame') })
    const wrapper = mount(PerformanceContentRenderer, { attachTo: host, props: { content, interactive: true } })
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.emitted('select-item')).toEqual([['item-1']])
    wrapper.unmount()
    host.remove()
  })

  it('renders configured content with the shared readonly toolbar', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content } })
    const toolbar = wrapper.getComponent(PerformanceRichTextToolbar)
    expect(toolbar.props('readonly')).toBe(true)
    expect(toolbar.findAll('button')).toHaveLength(0)
    expect(wrapper.get('.performance-assessment-rich-text-field__label').text()).toContain('本周工作')
    expect(wrapper.get('.content-renderer-editor__body').html()).toContain('<p>完成项目</p>')
  })

  it.each(['fill', 'hidden'] as const)('uses a readonly surface for %s without replacing the rich-text preview', async mode => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content, interactive: true, itemSettings: { 'item-1': { mode, required: true, readonlySurface: true } },
    } })
    const item = wrapper.get('[data-content-item-id="item-1"]')
    expect(item.classes()).toContain('content-renderer-item--readonly-surface')
    expect(item.find('.performance-rich-text-box').exists()).toBe(true)
    expect(item.find('.performance-rich-toolbar').exists()).toBe(true)
    expect(item.get('.content-renderer-editor__body').html()).toContain('<p>完成项目</p>')
    expect(item.find('.content-renderer-view-preview').exists()).toBe(false)
    await item.trigger('click')
    expect(wrapper.emitted('select-item')).toEqual([['item-1']])
    await wrapper.setProps({ itemSettings: { 'item-1': { mode, required: true, readonlySurface: false } } })
    expect(item.classes()).not.toContain('content-renderer-item--readonly-surface')
    await wrapper.setProps({ itemSettings: { 'item-1': { mode: 'view', required: true, readonlySurface: true } } })
    expect(item.find('.performance-rich-text-box').exists()).toBe(false)
    expect(item.find('.performance-rich-toolbar').exists()).toBe(false)
    expect(item.find('.content-renderer-view-preview').exists()).toBe(true)
    expect(contentRendererSource).toContain('.content-renderer-item--readonly-surface :deep(.performance-rich-text-box),.content-renderer-item--readonly-surface :deep(.tag-rich-text-input),.content-renderer-item--readonly-surface :deep(.tag-options){background:var(--performance-review-readonly-surface)}')
    const surfaceTag = mount(PerformanceContentRenderer, { props: { content: { type: 'custom', items: [{ id: 'tag', label: '标签题', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] }] } as any, itemSettings: { tag: { mode: 'fill', required: true, readonlySurface: true } } } })
    expect(surfaceTag.get('[data-content-item-id="tag"]').classes()).toContain('content-renderer-item--readonly-surface')
    expect(contentRendererSource).toContain(':deep(.tag-rich-text-input)')
    expect(contentRendererSource).toContain(':deep(.tag-options)')
    surfaceTag.unmount()
    wrapper.unmount()
  })

  it('uses the configured item hint when its rich-text content is empty', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: { ...content, items: [{ id: 'item-1', label: '本周工作', hint: '请说明本周工作成果', richText: '' }] } } })
    expect(wrapper.get('.content-renderer-editor__body').text()).toBe('请说明本周工作成果')
  })

  it('preserves line breaks in the configured item hint', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: { ...content, items: [{ id: 'item-1', label: '本周工作', hint: '第一行提示\n第二行提示', richText: '' }] } } })
    expect(wrapper.get('.content-renderer-editor__body').text()).toBe('第一行提示\n第二行提示')
    expect(contentRendererSource).toContain('white-space:pre-wrap')
  })

  it('keeps the item selection frame in the same layout box as its hover frame', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content, interactive: true, selectedItemId: 'item-1' } })
    const item = wrapper.get('[data-content-item-id="item-1"]')
    expect(item.classes()).toContain('content-renderer-item--selected')
    expect(item.classes()).toContain('content-renderer-item--interactive')
  })
  it('uses each rating item’s own levels rather than the block’s first rating levels', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: {
      type: 'rating', options: [{ id: 'first-level', code: '1星', label: '不合格' }], items: [
        { id: 'first', kind: 'rating', label: '第一题', options: [{ id: 'first-level', code: '1星', label: '不合格' }] },
        { id: 'second', kind: 'rating', label: '第二题', options: [{ id: 'second-level', code: '5星', label: '卓越' }] },
      ],
    } as any } })
    expect(wrapper.findAll('[data-content-item-id="first"] .rating-option').map(option => option.text())).toEqual(['1星'])
    expect(wrapper.findAll('[data-content-item-id="second"] .rating-option').map(option => option.text())).toEqual(['5星'])
  })

  it('fills legacy item grade descriptions from the block options without changing local labels', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: {
      type: 'rating',
      options: [{ id: 'a', code: '1星', label: '不合格', name: '不合格', description: '交付结果低于预期', color: 'rgb(251, 191, 188)' }],
      items: [{ id: 'item-1', kind: 'rating', label: '评级题', options: [{ id: 'a', label: '本地不合格' }] }],
    } as any } })
    const option = wrapper.get('.rating-option')
    expect(option.text()).toBe('1星')
    expect(option.attributes('style')).toContain('rgb(251, 191, 188)')
    expect(wrapper.getComponent({ name: 'PerformanceRatingControl' }).props('options')).toEqual([
      { id: 'a', label: '本地不合格', code: '1星', name: '不合格', description: '交付结果低于预期', color: 'rgb(251, 191, 188)' },
    ])
  })

  it('renders mixed rating, fill, and prompt items in source order', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: {
      type: 'rating', options: [{ id: 'a', label: '符合预期' }], items: [
        { id: 'rating', label: '评级题' },
        { id: 'fill', kind: 'fill', label: '补充说明', questionType: 'text', hint: '请输入补充说明' },
        { id: 'prompt', kind: 'prompt', label: '不应重复的题头', prompt: { title: '提示标题', content: '提示内容', color: '#3370ff', scope: 'all' } },
      ],
    } as any } })
    expect(wrapper.findAll('[data-content-item-id]').map(item => item.attributes('data-content-item-id'))).toEqual(['rating', 'fill', 'prompt'])
    expect(wrapper.findAll('.content-renderer-rating')).toHaveLength(1)
    expect(wrapper.find('.content-renderer-item--name-hidden').exists()).toBe(false)
    expect(wrapper.get('.performance-prompt-display__title').text()).toBe('提示标题')
    expect(wrapper.get('.performance-prompt-display__content').text()).toBe('提示内容')
    expect(wrapper.find('.content-renderer-prompt .performance-assessment-rich-text-field').exists()).toBe(false)
    expect(wrapper.findAll('[data-content-item-id]').every(item => item.classes().includes('content-renderer-item--configured'))).toBe(true)
  })

  it('renders a top-level prompt without exposing item settings', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: {
      type: 'prompt', prompt: { title: '环节提示', content: '请关注重点', color: '#ff0000', scope: 'cycle' }, items: [],
    } as any } })
    expect(wrapper.get('.performance-prompt-display__title').text()).toBe('环节提示')
    expect(wrapper.get('.performance-prompt-display__content').text()).toBe('请关注重点')
    expect(wrapper.find('[data-content-item-id]').exists()).toBe(false)
  })


  it('uses item required settings for text items regardless of content type', async () => {
    const custom = { type: 'custom' as const, name: '文本型填写题', description: '', items: [{ id: 'text-item', label: '填写题名称', richText: '' }] }
    const wrapper = mount(PerformanceContentRenderer, { props: { content: custom, interactive: true, itemSettings: { 'text-item': { mode: 'fill', required: true } } } })
    expect(wrapper.get('.performance-assessment-rich-text-field__label i').text()).toBe('*')
    await wrapper.setProps({ itemSettings: { 'text-item': { mode: 'fill', required: false } } })
    expect(wrapper.find('.performance-assessment-rich-text-field__label i').exists()).toBe(false)
  })

  it.each([
    { type: 'custom' as const, itemType: 'text' as const, contentType: 'tag' as const, hidden: true },
    { type: 'custom' as const, itemType: undefined, contentType: undefined, hidden: true },
    { type: 'custom' as const, itemType: undefined, contentType: 'text' as const, hidden: true },
    { type: 'custom' as const, itemType: 'tag' as const, contentType: 'text' as const, hidden: false },
    { type: 'custom' as const, itemType: undefined, contentType: 'tag' as const, hidden: false },
    { type: 'work_summary' as const, itemType: 'text' as const, contentType: undefined, hidden: false },
  ])('limits name hiding to custom text items: %o', async ({ type, itemType, contentType, hidden }) => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type, questionType: contentType, items: [{ id: 'item', label: '题目名称', questionType: itemType }] },
      itemSettings: { item: { mode: 'fill', required: true, hideName: true } },
    } })
    expect(wrapper.get('[data-content-item-id="item"]').classes().includes('content-renderer-item--name-hidden')).toBe(hidden)
    expect(contentRendererSource).toContain('.content-renderer-item--name-hidden :deep(.performance-assessment-rich-text-field__label){display:none}')
    const isTag = type === 'custom' && (itemType || contentType) === 'tag'
    expect(wrapper.find('.performance-rich-text-box').exists()).toBe(!isTag)
    expect(wrapper.find('.tag-followup').exists()).toBe(isTag)
    expect(wrapper.find(isTag ? '.template-field-label' : '.performance-assessment-rich-text-field__label').exists()).toBe(!isTag)
    await wrapper.setProps({ itemSettings: { item: { mode: 'fill', required: true, hideName: false } } })
    expect(wrapper.get('[data-content-item-id="item"]').classes()).not.toContain('content-renderer-item--name-hidden')
    expect(wrapper.get(isTag ? '.template-field-label' : '.performance-assessment-rich-text-field__label').text()).toBe('题目名称*')
  })

  it('previews custom tags with local item options and item-first default-all settings', async () => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: {
      type: 'custom', questionType: 'text', defaultAll: true,
      options: [{ id: 'global', label: '块级标签' }],
      items: [{ id: 'tag', label: '标签题', questionType: 'tag', defaultAll: true, options: [{ id: 'local', label: '本地标签', placeholder: '本地提示' }] }],
    } } })
    expect(wrapper.findAll('.tag-options .performance-checkbox__label').map(item => item.text())).toEqual(['本地标签'])
    expect(wrapper.getComponent(PerformanceTemplateFieldRenderer).props('field').placeholder).toBeUndefined()
    expect(wrapper.get('.tag-options input').attributes('disabled')).toBeDefined()
    expect((wrapper.get('.tag-options input').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('.tag-preview__selected-tag').text()).toBe('本地标签')
    expect(wrapper.get('.tag-rich-input').attributes('data-placeholder')).toBe('本地提示')
    expect(wrapper.find('[contenteditable="true"]').exists()).toBe(false)
    await wrapper.setProps({ content: { type: 'custom', questionType: 'tag', defaultAll: true, options: [{ id: 'fallback', label: '块级兼容' }], items: [{ id: 'tag', label: '标签题', defaultAll: false }] } })
    expect(wrapper.get('.tag-options').text()).toBe('块级兼容')
    expect((wrapper.get('.tag-options input').element as HTMLInputElement).checked).toBe(false)
    await wrapper.setProps({ content: { type: 'custom', questionType: 'tag', defaultAll: true, options: [{ id: 'fallback', label: '块级兼容' }], items: [{ id: 'tag', label: '标签题', options: [] }] } })
    expect(wrapper.get('.empty-options').text()).toBe('暂无可用标签选项')
    await wrapper.setProps({ content: { type: 'custom', questionType: 'tag', defaultAll: true, items: [{ id: 'tag', label: '标签题', hint: '只展示为题目描述', options: [{ id: 'a', label: '选项A', placeholder: '' }, { id: 'b', label: '选项B' }] }] } })
    expect(wrapper.get('.template-field-description').text()).toBe('只展示为题目描述')
    expect(wrapper.findAll('.tag-rich-input').map(node => node.attributes('data-placeholder'))).toEqual(['请输入补充说明', '请输入补充说明'])
    wrapper.unmount()
  })

  it('keeps tag configuration previews in the shared field structure without creating answers', async () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'custom', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', defaultAll: true, options: [{ id: 'a', label: '选项A', placeholder: '补充提示' }] }] },
      interactive: true, itemSettings: { tag: { mode: 'fill', required: true } },
    } })
    const renderer = wrapper.getComponent(PerformanceTemplateFieldRenderer)
    expect(renderer.props('mode')).toBe('edit')
    expect(renderer.props('editable')).toBe(false)
    expect(renderer.props('previewOnly')).toBe(true)
    expect(wrapper.get('.tag-options .performance-checkbox').classes()).toContain('performance-checkbox--readonly')
    expect(wrapper.get('.tag-options .performance-checkbox').classes()).not.toContain('performance-checkbox--disabled')
    expect(wrapper.get('.template-field-label strong').text()).toBe('标签题')
    expect(wrapper.get('.template-field-description.tag-preview__description').text()).toBe('题目描述')
    expect(wrapper.find('.tag-followup > .tag-options.tag-checks + .tag-rich-text-input').exists()).toBe(true)
    expect(wrapper.get('.tag-rich-input').attributes('contenteditable')).toBe('false')
    expect(wrapper.get('.tag-rich-input').attributes('data-placeholder')).toBe('补充提示')
    await wrapper.get('.tag-options input').trigger('change')
    expect(renderer.emitted('update:value')).toBeUndefined()
    expect(wrapper.emitted('update-answer')).toBeUndefined()
    expect(contentRendererSource).toContain('.content-renderer-item--readonly-surface :deep(.tag-options)')
    wrapper.unmount()
  })

  it('keeps ordinary noneditable tag fields disabled while explicitly configured previews stay normal', async () => {
    const props = { mode: 'edit' as const, editable: false, field: { id: 'tag', type: 'tag_with_followup' as const, label: '标签题', options: [{ id: 'a', label: '标签A' }] }, label: '标签题', value: { tags: [], notes: {} } }
    const wrapper = mount(PerformanceTemplateFieldRenderer, { props })
    expect(wrapper.get('.performance-checkbox').classes()).toContain('performance-checkbox--disabled')
    await wrapper.setProps({ previewOnly: true })
    expect(wrapper.get('.performance-checkbox').classes()).toContain('performance-checkbox--readonly')
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    await wrapper.get('input').trigger('change')
    expect(wrapper.emitted('update:value')).toBeUndefined()
    await wrapper.setProps({ editable: true })
    expect(wrapper.get('.performance-checkbox').classes()).not.toContain('performance-checkbox--readonly')
    expect(wrapper.get('input').attributes('disabled')).toBeUndefined()
    await wrapper.get('input').setValue(true)
    expect(wrapper.emitted('update:value')?.at(-1)).toEqual([{ tags: ['a'], notes: {} }])
    wrapper.unmount()
  })

  it('retains selectable hidden tag management and uses readonly fields only for view previews', async () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'custom', defaultAll: true, items: [{ id: 'tag', label: '隐藏题', hint: '说明', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] }] },
      interactive: true, itemSettings: { tag: { mode: 'hidden', required: true } }, readonlyEmptyAnswerText: '这里展示用户填写内容',
    } })
    const item = wrapper.get('[data-content-item-id="tag"]')
    expect(item.classes()).toContain('content-renderer-item--hidden')
    expect(item.attributes('aria-disabled')).toBe('true')
    expect(wrapper.find('.content-renderer-hidden-icon svg').exists()).toBe(true)
    expect(wrapper.find('.tag-followup').exists()).toBe(true)
    expect(wrapper.find('.template-field-label em').exists()).toBe(false)
    await item.trigger('click')
    expect(wrapper.emitted('select-item')).toEqual([['tag']])
    await wrapper.setProps({ itemSettings: { tag: { mode: 'view', required: true } } })
    expect(wrapper.getComponent(PerformanceTemplateFieldRenderer).props('mode')).toBe('readonly')
    expect(wrapper.find('.content-renderer-hidden-icon').exists()).toBe(false)
    expect(wrapper.find('.readonly-tag-panel').exists()).toBe(true)
    expect(wrapper.find('.tag-rich-text-input.is-display-only').exists()).toBe(true)
    expect(wrapper.find('.tag-preview__selected-group').exists()).toBe(true)
    expect(wrapper.get('.tag-preview__selected-group .rich-answer').text()).toBe('这里展示用户填写内容')
    expect(wrapper.find('.template-field-description').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps result-view content structure under the shared unavailable overlay', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'custom', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] }] },
      itemSettings: { tag: { mode: 'view', required: false, allowView: false } },
      readonlyEmptyAnswerText: '这里展示用户填写内容',
    } })
    const item = wrapper.get('[data-content-item-id="tag"]')
    expect(item.classes()).toContain('content-renderer-item--unavailable')
    expect(item.classes()).not.toContain('content-renderer-item--hidden')
    expect(item.attributes('aria-disabled')).toBeUndefined()
    expect(wrapper.getComponent(PerformanceTemplateFieldRenderer).props('mode')).toBe('readonly')
    expect(wrapper.find('.readonly-tag-panel').exists()).toBe(true)
    expect(wrapper.find('.performance-unavailable-overlay').exists()).toBe(true)
    wrapper.unmount()
  })

  it('uses one configurable preview phrase for rich text and tag view items', async () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'custom', items: [
        { id: 'text', label: '文本题', questionType: 'text', hint: '不应展示的描述' },
        { id: 'tag', label: '标签题', questionType: 'tag', hint: '不应展示的标签描述', options: [{ id: 'a', label: '标签A' }, { id: 'b', label: '标签B' }] },
      ] },
      itemSettings: { text: { mode: 'view', required: true }, tag: { mode: 'view', required: true } },
      readonlyEmptyAnswerText: '自定义预览文案',
    } })
    expect(wrapper.get('[data-content-item-id="text"] .rich-answer').text()).toBe('自定义预览文案')
    expect(wrapper.find('[data-content-item-id="text"] [role="toolbar"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-content-item-id="tag"] .tag-preview__selected-group')).toHaveLength(2)
    expect(wrapper.findAll('[data-content-item-id="tag"] .rich-answer').map(answer => answer.text())).toEqual(['自定义预览文案', '自定义预览文案'])
    expect(wrapper.find('[data-content-item-id="tag"] .performance-rich-toolbar, [data-content-item-id="tag"] button, [data-content-item-id="tag"] input').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('不应展示的标签描述')
    await wrapper.setProps({ readonlyEmptyAnswerText: '更新后的预览' })
    expect(wrapper.findAll('.rich-answer').map(answer => answer.text())).toEqual(['更新后的预览', '更新后的预览', '更新后的预览'])
  })

  it('uses the same grade code preview in view mode', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'rating', items: [{ id: 'rating', label: '年度评级' }], options: [{ id: 'a', code: '1星', label: '不合格', name: '不合格', description: '未达标', color: 'rgb(251, 191, 188)' }] },
      itemSettings: { rating: { mode: 'view', required: false } },
    } })
    expect(wrapper.get('.content-renderer-rating__result-title').text()).toBe('年度评级')
    expect(wrapper.get('.content-renderer-rating__result-code').text()).toBe('1星')
    expect(wrapper.get('.content-renderer-rating__result-name').text()).toBe('不合格')
    const code = wrapper.get('.content-renderer-rating__result-code')
    expect(code.attributes('style')).toContain('background-color: rgb(253, 226, 226)')
    expect(code.attributes('style')).toContain('color: rgb(98, 28, 24)')
    expect(wrapper.find('.content-renderer-rating__header').exists()).toBe(false)
    expect(wrapper.find('.performance-rating-control').exists()).toBe(false)
  })

  it('uses the shared readonly presentation for rating view previews', () => {
    const wrapper = mount(PerformanceContentRenderer, { props: {
      content: { type: 'rating', items: [{ id: 'rating', label: '年度评级', hint: '不显示的描述' }], options: [{ id: 'level-a', code: 'A', label: '优秀', color: '#3370ff' }] },
      itemSettings: { rating: { mode: 'view', required: false } },
    } })
    const result = wrapper.get('.content-renderer-rating__result')
    expect(result.classes()).toContain('content-renderer-rating__result')
    expect(result.find('.content-renderer-rating__result-title').text()).toBe('年度评级')
    expect(result.find('.content-renderer-rating__result-code').text()).toBe('A')
    expect(result.find('.content-renderer-rating__result-name').text()).toBe('优秀')
    expect(result.findAll(':scope > *')).toHaveLength(3)
    expect(wrapper.findAll('.rating-option')).toHaveLength(0)
    expect(wrapper.find('.performance-rating-control').exists()).toBe(false)
    /* REA 结果态是 44×24 胶囊（radius 9999）：底色按档位色推导，前景色由容器 --rating-foreground 下发 */
    expect(result.find('.content-renderer-rating__result-code').attributes('style')).toContain('background-color: rgb(51, 112, 255)')
    expect(wrapper.get('.content-renderer-rating__result').attributes('style')).toContain('rgb(20, 45, 102)')
  })

  it('adds a single unknown preview option without changing source levels', async () => {
    const levels = [{ id: 'a', label: 'A' }, { id: '__unknown__', label: '旧不了解' }]
    const wrapper = mount(PerformanceContentRenderer, { props: { content: { type: 'rating', items: [{ id: 'rating', label: '评级' }], options: levels, settings: { allowUnknown: true } } } })
    expect(wrapper.findAll('.performance-rating-control__option').map(option => option.text())).toEqual(['A', '不了解'])
    expect(levels[1].label).toBe('旧不了解')
    await wrapper.setProps({ content: { type: 'rating', items: [{ id: 'rating', label: '评级' }], options: levels.slice(0, 1), settings: { allowUnknown: false } } })
    expect(wrapper.findAll('.performance-rating-control__option').map(option => option.text())).toEqual(['A'])
    wrapper.unmount()
  })

  it.each([
    { type: 'work_summary', questionType: 'text' },
    { type: 'rating', questionType: undefined },
    { type: 'custom', questionType: 'text' },
    { type: 'custom', questionType: 'tag' },
  ] as const)('uses the single global item title class for $type / $questionType', ({ type, questionType }) => {
    const wrapper = mount(PerformanceContentRenderer, { props: { content: { type, items: [{ id: 'title', label: '统一题目标题', questionType }], options: [] } } })
    const title = wrapper.get('[data-content-item-id="title"] .performance-item-title')
    expect(title.text()).toContain('统一题目标题')
    expect(wrapper.findAll('.performance-item-title')).toHaveLength(1)
    expect(title.attributes('style')).toBeUndefined()
    wrapper.unmount()
  })

  it('defines item title typography once globally and removes per-renderer copies', () => {
    const globalStylesSource = readFileSync('src/styles/global.css', 'utf8')
    const tokensSource = readFileSync('src/styles/tokens.css', 'utf8')
    expect(globalStylesSource.match(/\.performance-item-title\s*\{/g)).toHaveLength(1)
    const style = globalStylesSource.match(/\.performance-item-title\s*\{([^}]+)\}/)![1]
    for (const property of ['color', 'font-family', 'font-size', 'font-weight', 'line-height']) {
      expect(style).toContain(`${property}: var(--performance-item-title-${property})`)
    }
    expect(tokensSource).toContain('--performance-item-title-color: var(--color-text-primary)')
    expect(tokensSource).toContain('--performance-item-title-font-size: var(--font-size-md)')
    expect(tokensSource).toContain('--performance-item-title-font-family: var(--font-sans)')
    expect(contentRendererSource).not.toContain('.content-renderer-rating__header>strong{')
    expect(richTextFieldSource).not.toMatch(/font-size:|font-weight:/)
    expect(templateFieldSource.match(/\.template-field-label\{([^}]+)\}/)![1]).not.toMatch(/font-size:|font-weight:|line-height:|color:/)
    expect(contentRendererSource).toContain('.performance-assessment-rich-text-field__label){margin-bottom:var(--performance-content-label-gap)}')
    expect(tokensSource).toContain('--performance-content-label-gap: 3px;')
  })

  it('renders rating levels from the selected rule snapshot', () => {
    const rating = { type: 'rating' as const, name: '评分评级', description: '', items: [{ id: 'annual', label: '年度综合评级' }], options: [{ id: 's', label: '卓越' }, { id: 'a', label: '符合预期' }] }
    const wrapper = mount(PerformanceContentRenderer, { props: { content: rating } })
    expect(wrapper.findAll('.content-renderer-rating')).toHaveLength(1)
    expect(wrapper.findAll('.content-renderer-rating__levels .performance-rating-control__option').map(item => item.text())).toEqual(['卓越', '符合预期'])
    expect(wrapper.text()).not.toContain('1星')
  })

  it('renders dropdown mode from the same rating snapshot', () => {
    const rating = { type: 'rating' as const, name: '评分评级', description: '', ratingDisplayMode: '下拉样式' as const, items: [{ id: 'annual', label: '年度综合评级' }], options: [{ id: 's', label: '卓越' }, { id: 'a', label: '符合预期' }] }
    const wrapper = mount(PerformanceContentRenderer, { props: { content: rating } })
    expect(wrapper.get('.performance-rating-control').classes()).toContain('is-dropdown')
    expect(wrapper.get('.rating-select-preview').text()).toContain('请选择等级')
    expect(wrapper.find('.performance-rating-control__labels').exists()).toBe(false)
  })

  it('keeps the six commands and icon contract in editable mode', () => {
    const wrapper = mount(PerformanceRichTextToolbar, { props: { active: { bold: true } } })
    expect(wrapper.findAll('button')).toHaveLength(6)
    expect(wrapper.findAll('button').map((button) => button.attributes('data-icon'))).toEqual([
      'BoldOutlined', 'ItalicOutlined', 'UnderlineOutlined', 'OrderListOutlined', 'DisorderListOutlined', 'GlobalLinkOutlined',
    ])
    expect(wrapper.find('button[data-icon="BoldOutlined"]').classes()).toContain('active')
  })
})
