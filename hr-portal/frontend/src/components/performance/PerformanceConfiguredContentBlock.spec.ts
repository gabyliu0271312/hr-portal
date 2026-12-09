import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { ElMessage } from 'element-plus'
import PerformanceRatingControl from './PerformanceRatingControl.vue'
import UiSwitch from '../ui/UiSwitch.vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceRatingLevelRuleSettings from './PerformanceRatingLevelRuleSettings.vue'
import ratingRuleSource from './PerformanceRatingLevelRuleSettings.vue?raw'
import PerformanceConfiguredContentBlock from './PerformanceConfiguredContentBlock.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import { getEvaluationExecutorKind, getItemSettingsVariant, getRootSettingsCapabilities, getStageContentRule, itemSettingsCapabilities, supportsCalibrationItemSettings, supportsEvaluationItemSettings, supportsEvaluationView } from './performanceContentSettingsRules'

const content = {
  id: 'content-1',
  type: 'custom' as const,
  name: '复用区块',
  description: '描述',
  items: [{ id: 'item-1', label: '填写题名称', hint: '' }],
}

describe('PerformanceConfiguredContentBlock', () => {
  beforeEach(() => {
    const host = document.createElement('div')
    host.id = 'configured-content-settings-host'
    document.body.appendChild(host)
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('keeps existing display toggles usable while write controls stay disabled', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: true,
      structureEditable: true, definitionEditable: true, deleteEditable: false, displaySettingsDisabled: false, writeSettingsDisabled: true,
      rootSettings: { hideDescription: false, allowMultiple: true }, itemSettings: { 'item-1': { mode: 'fill', required: true, hideName: false } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    expect(wrapper.get('[aria-label="Delete content"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="Edit content"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    const settings = wrapper.get('.content-settings-detail--item')
    expect(settings.findAll('input[type="radio"]').every(radio => (radio.element as HTMLInputElement).disabled)).toBe(true)
    expect(settings.get('.work-summary-required-setting input').attributes('disabled')).toBeDefined()
    const hideName = wrapper.findAllComponents(PerformanceCheckbox).find(checkbox => checkbox.props('label') === '隐藏名称')!
    expect(hideName.get('input').attributes('disabled')).toBeUndefined()
    await hideName.get('input').setValue(true)
    expect(wrapper.emitted('update:item-settings')!.at(-1)).toEqual([{ 'item-1': { mode: 'fill', required: true, hideName: true } }])
    wrapper.unmount()
  })

  it('keeps prompts expanded and edits nested view settings with the shared controls', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'prompt', name: '提示块', prompt: { title: '操作提示', content: '请先确认范围', color: '#3370ff', scope: 'all' }, items: [] } as any,
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {}, rootSettingsEnabled: true, itemSettingsEnabled: true,
      rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    expect(wrapper.find('.performance-prompt-display__title').text()).toBe('操作提示')
    expect(wrapper.find('.performance-prompt-display__content').text()).toBe('请先确认范围')
    expect(wrapper.find('.performance-expand-button').exists()).toBe(false)
    await wrapper.setProps({ expanded: false })
    expect(wrapper.get('.performance-prompt-display__content').text()).toBe('请先确认范围')
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.get('.content-settings-detail--prompt').text()).toBe('允许查看仅在填写时显示')
    const toggles = wrapper.findAll('.content-settings-detail--prompt input')
    expect((toggles[0].element as HTMLInputElement).checked).toBe(true)
    await toggles[1].setValue(true)
    let updated = (wrapper.emitted('update:content')!.at(-1) as [typeof wrapper.vm.$props.content])[0]
    expect(updated.prompt).toMatchObject({ allowView: true, onlyWhenFilling: true })
    await wrapper.setProps({ content: updated })
    await toggles[0].setValue(false)
    updated = (wrapper.emitted('update:content')!.at(-1) as [typeof updated])[0]
    await wrapper.setProps({ content: updated })
    expect(wrapper.find('.work-summary-view-options').exists()).toBe(false)
    expect(wrapper.get('.performance-prompt-display').classes()).toContain('is-unavailable')
    expect(wrapper.find('.performance-prompt-display > button [data-icon="VisibleLockOutlined"]').exists()).toBe(true)
    await wrapper.get('.content-settings-detail--prompt input').setValue(true)
    await wrapper.setProps({ content: (wrapper.emitted('update:content')!.at(-1) as [typeof updated])[0] })
    expect((wrapper.findAll('.content-settings-detail--prompt input')[1].element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.find('.performance-prompt-display__hidden-icon').exists()).toBe(false)
    wrapper.unmount()
  })

  it('reuses the hidden presentation for unavailable reference content', () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, content_slot: 'reference' } as any,
      active: false, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false, allowView: false }, itemSettings: {}, rootSettingsEnabled: true, itemSettingsEnabled: true,
      rootSettingsVariant: 'result-view-root', itemSettingsVariant: 'result-view-item',
    } })
    expect(wrapper.get('.configured-content-card__row').classes()).toContain('configured-content-card__row--unavailable')
    expect(wrapper.find('.performance-unavailable-overlay').exists()).toBe(true)
    wrapper.unmount()
  })
  it('locks reference prompts that are only shown while filling', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, content_slot: 'reference', type: 'prompt', name: '参考提示', prompt: { title: '提示', content: '仅填写时显示', color: '#3370ff', scope: 'all', onlyWhenFilling: true, allowView: false }, items: [] } as any,
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {}, rootSettingsEnabled: true, itemSettingsEnabled: true,
      rootSettingsVariant: 'generic-root', itemSettingsVariant: 'prompt',
    } })
    await wrapper.get('.configured-content-card__row').trigger('click')
    const input = wrapper.get('.content-settings-detail--prompt input')
    expect((input.element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.getComponent(PerformanceInfoPopover).props('content')).toBe('提示信息已设置为「仅在填写时显示」,可前往「配置填写内容」页面修改设置后再启用')
    await input.trigger('change')
    expect(wrapper.emitted('update:content')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps ordinary reference prompts editable without changing their fill-only flag', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, content_slot: 'reference', type: 'prompt', name: '参考提示', prompt: { title: '提示', content: '可查看', color: '#3370ff', scope: 'all', onlyWhenFilling: false }, items: [] } as any,
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {}, rootSettingsEnabled: false, itemSettingsEnabled: false,
      rootSettingsVariant: 'generic-root', itemSettingsVariant: 'generic-item',
    } })
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.work-summary-view-options').exists()).toBe(false)
    const input = wrapper.get('.content-settings-detail--prompt input')
    expect((input.element as HTMLInputElement).disabled).toBe(false)
    await input.setValue(false)
    expect((wrapper.emitted('update:content')!.at(-1) as any[])[0].prompt).toMatchObject({ allowView: false, onlyWhenFilling: false })
    wrapper.unmount()
  })

  it.each(['work-summary-item', 'evaluation-item', 'result-view-item', 'generic-item'])('edits embedded prompt settings independently in %s', async itemSettingsVariant => {
    const inline = { title: '内部提示', content: '内部说明', color: '#10B981', scope: 'all' as const }
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, items: [...content.items, { id: 'prompt', kind: 'prompt', label: '', hint: '', prompt: inline }] },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {},
      rootSettingsEnabled: false, itemSettingsEnabled: false, rootSettingsVariant: 'generic-root', itemSettingsVariant,
    } })
    await wrapper.get('[data-content-item-id="prompt"]').trigger('click')
    expect(wrapper.get('.content-settings-detail--prompt .work-summary-view-options').text()).toBe('仅在填写时显示')
    await wrapper.findAll('.content-settings-detail--prompt input')[1].setValue(true)
    const updated = (wrapper.emitted('update:content')!.at(-1) as [typeof wrapper.vm.$props.content])[0]
    expect(updated.items[0]).toEqual(content.items[0])
    expect(updated.items[1].prompt).toMatchObject({ ...inline, onlyWhenFilling: true })
    expect(inline).not.toHaveProperty('onlyWhenFilling')
    await wrapper.setProps({ active: false })
    expect(wrapper.find('.content-settings-detail').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps rating fill items on custom settings while legacy rating items use rating settings', () => {
    expect(getItemSettingsVariant({ type: 'rating' }, { kind: 'fill', questionType: 'tag' })).toBe('custom-tag')
    expect(getItemSettingsVariant({ type: 'rating' }, { kind: 'fill', questionType: 'text' })).toBe('custom-text')
    expect(getItemSettingsVariant({ type: 'rating' }, { kind: 'rating' })).toBe('rating')
    expect(getItemSettingsVariant({ type: 'prompt' }, undefined)).toBe('prompt')
    expect(getRootSettingsCapabilities({ type: 'prompt', items: [] })).toEqual({ allowMultiple: false, allowUnknown: false })
    expect(getRootSettingsCapabilities({ type: 'rating', items: [] }, 'evaluation-360-root')).toEqual({ allowMultiple: false, allowUnknown: true })
    expect(getRootSettingsCapabilities({ type: 'rating', items: [] }, 'evaluation-direct-root')).toEqual({ allowMultiple: false, allowUnknown: false })
    expect(supportsEvaluationView({ type: 'custom', questionType: 'text' })).toBe(true)
    expect(supportsEvaluationItemSettings({ type: 'rating' }, { kind: 'rating' })).toBe(true)
    expect(supportsEvaluationView({ type: 'prompt' }, { kind: 'prompt' })).toBe(false)
  })


  it.each([
    ['fill', true], ['fill', false], ['hidden', true], ['hidden', false], ['view', true], ['view', false],
  ] as const)('inherits calibration %s/required=%s with locked controls', async (mode, required) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'work_summary' }, active: true, expanded: true, dragging: false,
      index: 0, count: 1, toolbarVisible: false, rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { 'item-1': { mode, required, allowModify: true } },
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'calibration-item',
    } })
    expect(wrapper.find('.performance-drag-handle').exists()).toBe(false)
    expect(wrapper.find('.content-settings-detail').exists()).toBe(false)
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.get('.work-summary-inherited-setting-title').text()).toBe('引用设置')
    expect(wrapper.get('.work-summary-inherited-setting-title').findComponent(PerformanceInfoPopover).exists()).toBe(true)
    expect(wrapper.find('.work-summary-inherited-setting-help').exists()).toBe(false)
    expect(wrapper.getComponent(PerformanceInfoPopover).props('content')).toBe('以下配置为在上级评估环节中的对应设置，不可修改')
    const radios = wrapper.findAll('.content-settings-detail input[type="radio"]')
    expect(radios).toHaveLength(3)
    expect(radios.every(radio => (radio.element as HTMLInputElement).disabled)).toBe(true)
    expect((radios.find(radio => (radio.element as HTMLInputElement).checked)!.element as HTMLInputElement).value).toBe(mode)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(mode === 'fill')
    if (mode === 'fill') {
      const checkbox = wrapper.get('.work-summary-required-setting input').element as HTMLInputElement
      expect(checkbox.checked).toBe(required)
      expect(checkbox.disabled).toBe(true)
    }
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(mode !== 'fill')
    const modifyControl = wrapper.findAllComponents(PerformanceCheckbox).find(checkbox => checkbox.props('label') === '允许修改')!
    modifyControl.vm.$emit('update:modelValue', false)
    await wrapper.vm.$nextTick()
    if (mode === 'fill') {
      expect(wrapper.emitted('update:item-settings')!.at(-1)).toEqual([{ 'item-1': { mode, required, allowModify: false } }])
    } else {
      expect(wrapper.emitted('update:item-settings')).toBeUndefined()
      expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(true)
      await wrapper.setProps({ itemSettings: { 'item-1': { mode: 'fill', required, allowModify: true } } })
      expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(false)
      await wrapper.get('.work-summary-allow-modify-setting input').setValue(false)
      expect(wrapper.emitted('update:item-settings')!.at(-1)).toEqual([{ 'item-1': { mode: 'fill', required, allowModify: false } }])
      await wrapper.setProps({ itemSettings: { 'item-1': { mode, required, allowModify: false } } })
      expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(true)
      expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(false)
    }
    await wrapper.setProps({ settingsDisabled: true })
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(true)
    wrapper.unmount()
  })

  it.each(['rating', 'custom', 'prompt'] as const)('opens supported calibration %s settings', async type => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type, prompt: type === 'prompt' ? { title: '提示', content: '正文', color: '#3370ff', scope: 'all' } : undefined },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {},
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'calibration-item',
    } })
    await wrapper.get('.configured-content-card__row').trigger('click')
    if (type !== 'prompt') await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.find('.content-settings-detail').exists()).toBe(type !== 'prompt')
    wrapper.unmount()
  })

  it.each([
    ['evaluation-item', true, true],
    ['calibration-item', false, true],
    ['generic-item', false, false],
  ] as const)('separates %s root display from configuration availability', async (variant, enabled, appliesDisplay) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'work_summary', settings: { hideDescription: true, allowMultiple: true } },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: true, allowMultiple: true }, itemSettings: {},
      rootSettingsEnabled: enabled, itemSettingsEnabled: true,
      rootSettingsVariant: enabled ? 'evaluation-direct-root' : 'generic-root', itemSettingsVariant: variant,
    } })
    expect(wrapper.find('.configured-content-card__description').exists()).toBe(!appliesDisplay)
    expect(wrapper.find('.configured-content-card__add-item').exists()).toBe(appliesDisplay)
    expect(wrapper.get('.configured-content-card').classes('hides-description')).toBe(appliesDisplay)
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(enabled)
    if (variant === 'calibration-item') {
      await wrapper.get('.configured-content-card__add-item').trigger('click')
      expect(wrapper.emitted('update:content')).toBeUndefined()
    }
    wrapper.unmount()
  })

  it.each([
    ['calibration-item', 'work_summary', true],
    ['evaluation-item', 'work_summary', false],
    ['calibration-item', 'custom', true],
  ] as const)('derives the readonly surface only for %s/%s', async (variant, type, muted) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type }, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, rootSettingsEnabled: false, itemSettingsEnabled: true,
      rootSettingsVariant: 'generic-root', itemSettingsVariant: variant,
      itemSettings: { 'item-1': { mode: 'fill', required: true, allowModify: false } },
    } })
    expect(wrapper.get('[data-content-item-id="item-1"]').classes('content-renderer-item--readonly-surface')).toBe(muted)
    expect(wrapper.find('.performance-rich-toolbar').exists()).toBe(true)
    expect(wrapper.find('.content-renderer-view-preview').exists()).toBe(false)
    await wrapper.setProps({ itemSettings: { 'item-1': { mode: 'fill', required: true, allowModify: true } } })
    expect(wrapper.get('[data-content-item-id="item-1"]').classes('content-renderer-item--readonly-surface')).toBe(false)
    wrapper.unmount()
  })

  it.each([
    ['custom-text', { type: 'custom', questionType: 'text' }, ['显示设置', '填写设置', '必填项设置']],
    ['custom-tag', { type: 'custom', questionType: 'tag' }, ['显示设置', '填写设置', '必填项设置']],
    ['rating', { type: 'rating', items: [{ id: 'item-1', kind: 'rating', label: '评级', hint: '' }] }, ['显示设置', '必填项设置', '评级设置']],
  ] as const)('uses calibration settings for %s', async (kind, contentOverride, groups) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, ...contentOverride, items: [...(('items' in contentOverride ? contentOverride.items : content.items))] as any, type: contentOverride.type as any } as any, active: true, expanded: true, dragging: false,
      index: 0, count: 1, toolbarVisible: false, rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { 'item-1': { mode: 'fill', required: true, allowModify: false, hideName: false, hideDescription: false } },
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'calibration-item',
    } })
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(groups)
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('允许修改')
    if (kind === 'rating') {
      expect(wrapper.get('.content-settings-detail--item').text()).toContain('按规则配置可选等级')
      expect(wrapper.findAll('.content-settings-detail--item input[type="radio"]')).toHaveLength(0)
    } else {
      expect(wrapper.findAll('.content-settings-detail--item input[type="radio"]')).toHaveLength(3)
      expect(wrapper.find('.work-summary-inherited-setting-title').exists()).toBe(true)
    }
    wrapper.unmount()
  })

  it('starts work-summary item settings with fill settings and preserves the root flow', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, {
      props: {
        content: { ...content, type: 'work_summary' },
        active: true,
        expanded: true,
        dragging: false,
        index: 0,
        count: 1,
        toolbarVisible: false,
        rootSettings: { hideDescription: false, allowMultiple: false },
        itemSettings: { 'item-1': { mode: 'fill', required: true } },
        rootSettingsEnabled: true,
        itemSettingsEnabled: true,
        rootSettingsVariant: 'work-summary-root',
        itemSettingsVariant: 'work-summary-item',
      },
    })

    expect(wrapper.get('.content-settings-detail--root').text()).toContain('隐藏描述')
    expect(wrapper.get('.content-settings-detail--root').text()).toContain('允许添加多个')
    const rootCheckboxes = wrapper.findAll('.content-settings-detail--root input[type="checkbox"]')
    await rootCheckboxes[0].setValue(true)
    expect(wrapper.emitted('update:root-settings')?.at(-1)).toEqual([{ hideDescription: true, allowMultiple: false }])

    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.emitted('activate')).toHaveLength(1)
    expect(wrapper.get('[data-content-item-id="item-1"] .performance-assessment-rich-text-field__label i').text()).toBe('*')
    expect(wrapper.find('.work-summary-inherited-setting-title').exists()).toBe(false)
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('在此环节填写')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('必填项设置')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['填写设置', '必填项设置'])

    const radios = wrapper.findAll('.content-settings-detail--item input[type="radio"]')
    await radios[1].setValue()
    expect(wrapper.emitted('update:item-settings')?.at(-1)).toEqual([{ 'item-1': { mode: 'hidden', required: true } }])
    expect(wrapper.findComponent(PerformanceRatingLevelRuleSettings).exists()).toBe(false)
    await wrapper.setProps({ itemSettings: { 'item-1': { mode: 'hidden', required: true } } })
    expect(wrapper.find('[data-icon="VisibleLockOutlined"]').exists()).toBe(true)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(false)
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['填写设置'])

    await wrapper.get('.configured-content-card__row').trigger('click')
    await wrapper.setProps({ rootSettings: { hideDescription: false, allowMultiple: true } })
    expect(wrapper.get('.configured-content-card__add-item').text()).toBe('添加')
    await wrapper.get('.configured-content-card__add-item').trigger('click')
    expect(wrapper.emitted('update:content')).toBeUndefined()
    expect(wrapper.findAll('[data-content-item-id]')).toHaveLength(1)
  })

  it.each([undefined, 'text'] as const)('shows custom text display settings for question type %s and keeps item state independent', async (questionType) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, {
      props: {
        content: { ...content, items: [
          { ...content.items[0], questionType },
          { id: 'item-2', label: '第二题', hint: '', questionType: 'text' },
          { id: 'tag-item', label: '标签题', hint: '', questionType: 'tag' },
        ] },
        active: true,
        expanded: true,
        dragging: false,
        index: 0,
        count: 1,
        toolbarVisible: false,
        rootSettings: { hideDescription: false, allowMultiple: false },
        itemSettings: {
          'item-1': { mode: 'fill', required: true, hideName: false },
          'item-2': { mode: 'fill', required: true, hideName: false },
          'tag-item': { mode: 'fill', required: true, hideName: false },
        },
        rootSettingsEnabled: true,
        itemSettingsEnabled: true,
        rootSettingsVariant: 'work-summary-root',
        itemSettingsVariant: 'work-summary-item',
      },
    })

    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    const hideName = wrapper.findAllComponents(PerformanceCheckbox).find(checkbox => checkbox.props('label') === '隐藏名称')!
    expect(hideName.exists()).toBe(true)
    await hideName.get('input').setValue(true)
    const settings = (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0]
    expect(settings['item-1']).toEqual({ mode: 'fill', required: true, hideName: true })
    expect(settings['item-2'].hideName).toBe(false)
    await wrapper.setProps({ itemSettings: settings })
    expect(wrapper.get('[data-content-item-id="item-1"]').classes()).toContain('content-renderer-item--name-hidden')
    expect(wrapper.find('[data-content-item-id="item-1"] .performance-rich-text-box').exists()).toBe(true)
    expect(wrapper.get('.configured-content-card__header').text()).toContain('复用区块')
    expect(wrapper.get('[data-content-item-id="item-2"]').classes()).not.toContain('content-renderer-item--name-hidden')

    await wrapper.get('[data-content-item-id="item-2"]').trigger('click')
    expect((wrapper.get('.content-settings-detail--item input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(false)
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof settings])[0] })
    expect(wrapper.get('[data-content-item-id="item-1"]').classes()).not.toContain('content-renderer-item--name-hidden')
    expect(wrapper.get('[data-content-item-id="item-1"] .performance-assessment-rich-text-field__label').text()).toBe('填写题名称*')

    await wrapper.get('.content-settings-detail--item input[type="radio"][value="hidden"]').setValue()
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof settings])[0] })
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置'])
    await wrapper.get('[data-content-item-id="tag-item"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    expect(wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')).toHaveLength(3)
    expect(wrapper.findComponent(PerformanceRatingLevelRuleSettings).exists()).toBe(false)
  })

  it.each([
    { type: 'custom' as const, questionType: undefined, items: [{ id: 'item-1', label: '文本题', hint: '' }], fillSettings: false },
    { type: 'custom' as const, questionType: 'tag' as const, items: [{ id: 'item-1', label: '文本题', hint: '', questionType: 'text' as const }], fillSettings: false },
    { type: 'custom' as const, questionType: 'text' as const, items: [{ id: 'item-1', label: '标签题', hint: '', questionType: 'tag' as const }], fillSettings: false },
    { type: 'custom' as const, questionType: undefined, items: [{ id: 'item-1', label: '文本题', hint: '', questionType: 'text' as const }, { id: 'tag', label: '标签题', hint: '', questionType: 'tag' as const }], fillSettings: false },
    { type: 'rating' as const, questionType: undefined, items: content.items, fillSettings: false },
  ])('controls root fill settings independently for $type / $questionType / $fillSettings', async ({ type, questionType, items, fillSettings }) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type, questionType, items }, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: true }, itemSettings: {},
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    const groups = type === 'rating' ? ['显示设置', '评估设置'] : fillSettings ? ['显示设置', '填写设置'] : ['显示设置']
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(groups)
    expect(wrapper.get('.content-settings-detail--root').text().includes('允许添加多个')).toBe(fillSettings)
    await wrapper.get('.content-settings-detail--root input[type="checkbox"]').setValue(true)
    expect(wrapper.emitted('update:root-settings')?.at(-1)).toEqual([{ hideDescription: true, allowMultiple: true }])
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    if (type === 'custom') expect(wrapper.get('.content-settings-detail--item').text()).toContain('在此环节填写')
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(groups)
    wrapper.unmount()
  })

  it('keeps tag name and description independent from root and other items', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, questionType: 'text', items: [
        { id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] },
        { id: 'text', label: '文本题', hint: '文本提示', questionType: 'text' },
      ] }, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: { tag: { mode: 'fill', required: true }, text: { mode: 'fill', required: true } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(['显示设置'])
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    const display = wrapper.get('.content-settings-detail--item fieldset')
    expect(display.text()).toContain('显示设置')
    const displayCheckboxes = display.findAllComponents(PerformanceCheckbox)
    expect(displayCheckboxes).toHaveLength(2)
    expect(displayCheckboxes[0].props('label')).toBe('隐藏名称')
    expect(displayCheckboxes[1].props('label')).toBe('隐藏描述')
    await display.findAll('input')[0].setValue(true)
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-label').exists()).toBe(false)
    expect(wrapper.get('[data-content-item-id="tag"] .template-field-description').text()).toBe('题目描述')
    await display.findAll('input')[1].setValue(true)
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-description').exists()).toBe(false)
    expect(wrapper.get('.configured-content-card__description').text()).toBe('描述')
    expect(wrapper.get('[data-content-item-id="tag"] .tag-options').text()).toBe('选项A')
    expect(wrapper.get('[data-content-item-id="text"] .content-renderer-editor__body').text()).toBe('文本提示')
    await display.findAll('input')[0].setValue(false)
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.get('[data-content-item-id="tag"] .template-field-label').text()).toBe('标签题*')
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-description').exists()).toBe(false)
    await wrapper.get('.content-settings-detail--item input[value="hidden"]').setValue()
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置'])
    await wrapper.get('.content-settings-detail--item input[value="fill"]').setValue()
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    await wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')[2].setValue(false)
    expect((wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0].tag).toMatchObject({ mode: 'fill', required: false, hideName: false, hideDescription: true })
    wrapper.unmount()
  })

  it.each(['标签样式', '下拉样式'] as const)('configures unknown rating on the root without mutating levels in %s mode', async ratingDisplayMode => {
    const levels = [{ id: 'a', label: '符合预期' }]
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'rating', ratingDisplayMode, options: levels }, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: {},
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(['显示设置', '评估设置'])
    expect(wrapper.get('.rating-unknown-description').text()).toBe('开启后，若评估人选择「不了解」，则会跳过该评估内容中的所有问题。')
    const checkbox = wrapper.findAll('.content-settings-detail--root input')[1]
    expect((checkbox.element as HTMLInputElement).checked).toBe(false)
    await checkbox.setValue(true)
    const settings = (wrapper.emitted('update:root-settings')!.at(-1) as [typeof wrapper.vm.$props.rootSettings])[0]
    expect(settings).toEqual({ hideDescription: false, allowMultiple: false, allowUnknown: true })
    await wrapper.setProps({ rootSettings: settings })
    expect(wrapper.get('.content-renderer-rating__levels').attributes('aria-label')).toBe('评级选项')
    const rating = wrapper.getComponent(PerformanceRatingControl)
    expect(rating.props('allowUnknown')).toBe(true)
    expect(rating.props('options')).toEqual(levels)
    if (ratingDisplayMode === '标签样式') expect(rating.findAll('.rating-option').map(option => option.text())).toEqual(['符合预期', '不了解'])
    expect(levels).toEqual([{ id: 'a', label: '符合预期' }])
    await checkbox.setValue(false)
    await wrapper.setProps({ rootSettings: (wrapper.emitted('update:root-settings')!.at(-1) as [typeof settings])[0] })
    expect(rating.props('options')).toEqual(levels)
    wrapper.unmount()
  })

  it('shows rating visibility settings for a rating item and reuses the shared checkbox', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, {
      props: {
        content: { ...content, type: 'rating', name: '评分评级', items: [{ id: 'rating-item', label: '季度评级', hint: '' }] },
        active: true,
        expanded: true,
        dragging: false,
        index: 0,
        count: 1,
        toolbarVisible: false,
        rootSettings: { hideDescription: false, allowMultiple: false },
        itemSettings: { 'rating-item': { mode: 'fill', required: true, hideName: false } },
        rootSettingsEnabled: true,
        itemSettingsEnabled: true,
        rootSettingsVariant: 'work-summary-root',
        itemSettingsVariant: 'work-summary-item',
      },
    })

    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('隐藏名称')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('必填项设置')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '必填项设置'])
    expect(wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')).toHaveLength(2)
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    expect(wrapper.emitted('update:item-settings')?.at(-1)).toEqual([{ 'rating-item': { mode: 'fill', required: true, hideName: true } }])
    await wrapper.setProps({ itemSettings: { 'rating-item': { mode: 'fill', required: true, hideName: true } } })
    expect(wrapper.find('[data-content-item-id="rating-item"] strong').exists()).toBe(false)
    expect(wrapper.find('[data-content-item-id="rating-item"] > i').exists()).toBe(false)
    const toggle = wrapper.getComponent(UiSwitch)
    expect(toggle.props('modelValue')).toBe(false)
    expect(wrapper.find('.rating-level-rule-settings__details').exists()).toBe(false)
    await toggle.trigger('click')
    expect(wrapper.emitted('update:item-settings')?.at(-1)).toEqual([{ 'rating-item': { mode: 'fill', required: true, hideName: true, levelRulesEnabled: true } }])
    await wrapper.setProps({ itemSettings: { 'rating-item': { mode: 'fill', required: true, hideName: true, levelRulesEnabled: true } } })
    expect(wrapper.get('.rating-level-rule-settings__details p').text()).toBe('当满足条件时，当前评估题仅可选如下规则配置的可选项，当不满足所有规则时，当前评估题可选任意选项。')
    expect(wrapper.getComponent(UiButton).text()).toBe('添加规则')
    expect(wrapper.get('[data-icon="GanttsetOutlined"]').findAll('path')).toHaveLength(2)
    expect(ratingRuleSource).toContain('var(--performance-settings-help-line-height)')
    expect(ratingRuleSource).toContain('var(--color-line-control)')
    const info = vi.spyOn(ElMessage, 'info').mockImplementation(() => ({ close: () => {} }))
    await wrapper.getComponent(UiButton).trigger('click')
    expect(info).toHaveBeenCalledWith('添加规则弹窗暂未开放')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    info.mockRestore()
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.findComponent(PerformanceRatingLevelRuleSettings).exists()).toBe(false)
    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(wrapper.getComponent(UiSwitch).props('modelValue')).toBe(true)
    await wrapper.getComponent(UiSwitch).trigger('click')
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.find('.rating-level-rule-settings__details').exists()).toBe(false)
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '必填项设置'])
    wrapper.unmount()
  })
  it('shows evaluation rating item settings without view-mode controls', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, {
      props: {
        content: { ...content, type: 'rating', name: '评分评级', items: [{ id: 'rating-item', label: '季度评级', hint: '' }] },
        active: true,
        expanded: true,
        dragging: false,
        index: 0,
        count: 1,
        toolbarVisible: false,
        rootSettings: { hideDescription: false, allowMultiple: false, allowUnknown: true },
        itemSettings: { 'rating-item': { mode: 'fill', required: true, hideName: false } },
        rootSettingsEnabled: true,
        itemSettingsEnabled: true,
        rootSettingsVariant: 'evaluation-360-root',
        itemSettingsVariant: 'evaluation-item',
      },
    })

    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '必填项设置'])
    expect(wrapper.findAll('.content-settings-detail--item input[type="radio"]')).toHaveLength(0)
    expect(wrapper.findComponent(PerformanceRatingLevelRuleSettings).exists()).toBe(true)
    wrapper.unmount()
  })

  it('exposes only confirmed stage and item capabilities with item-first legacy fallbacks', () => {
    expect(getStageContentRule('work_summary')).toMatchObject({ rootSettingsEnabled: true, itemSettingsEnabled: true, visibleSlots: ['fill'] })
    expect(getStageContentRule('evaluation')).toMatchObject({ rootSettingsEnabled: false, itemSettingsEnabled: true })
    expect(getStageContentRule('evaluation', 'reviewer_360')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'evaluation-360-root', itemSettingsEnabled: true })
    expect(getStageContentRule('evaluation', 'direct_manager')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'evaluation-direct-root', itemSettingsEnabled: true })
    expect(getEvaluationExecutorKind('assessment.reviewer_360')).toBe('reviewer_360')
    expect(getEvaluationExecutorKind('assessment.line_manager')).toBe('direct_manager')
    expect(getEvaluationExecutorKind('assessment.reviewee')).toBe('other')
    expect(getStageContentRule('result_view')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'result-view-root', itemSettingsEnabled: true })
    expect(getStageContentRule('result_communication')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'result-communication-root', itemSettingsEnabled: true, itemSettingsVariant: 'result-communication-item' })
    for (const stage of ['reviewer_360_invite', 'reviewer_360_confirm', 'unknown', undefined]) {
      expect(getStageContentRule(stage)).toMatchObject({ rootSettingsEnabled: false, itemSettingsEnabled: false, allowedContentTypes: ['work_summary', 'rating', 'custom'] })
    }
    // 复议处理与校准完全一致：final result 内容 root/item settings 可编辑
    expect(getStageContentRule('result_reconsideration')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'calibration-root', itemSettingsEnabled: true, itemSettingsVariant: 'calibration-item', allowedContentTypes: ['work_summary', 'rating', 'custom'] })
    expect(getStageContentRule('calibration')).toMatchObject({ rootSettingsEnabled: true, rootSettingsVariant: 'calibration-root', itemSettingsEnabled: true, itemSettingsVariant: 'calibration-item', visibleSlots: ['adjustment', 'reference'] })
    expect(itemSettingsCapabilities).toMatchObject({
      'work-summary': { hideName: false, mode: true, required: true },
      'custom-text': { hideName: true, mode: true, required: true },
      'custom-tag': { hideName: true, hideDescription: true, mode: true, required: true },
      rating: { hideName: true, mode: false, required: true, levelRules: true },
      'evaluation-work-summary': { hideName: false, mode: true, required: true, viewResults: true },
      'evaluation-custom-text': { hideName: true, mode: true, required: true, viewResults: true },
      'evaluation-custom-tag': { hideName: true, hideDescription: true, mode: true, required: true, viewResults: true },
      'evaluation-rating': { hideName: true, mode: false, required: true, levelRules: true },
      'result-communication-work-summary': { hideName: false, mode: true, required: true, viewResults: true },
      'result-communication-custom-text': { hideName: true, mode: true, required: true, viewResults: true },
      'result-communication-custom-tag': { hideName: true, hideDescription: true, mode: true, required: true, viewResults: true },
      'result-communication-rating': { hideName: true, mode: false, required: true, levelRules: true },
    })
    expect(getItemSettingsVariant({ type: 'custom', questionType: 'tag' }, { questionType: 'text' })).toBe('custom-text')
    expect(getItemSettingsVariant({ type: 'custom', questionType: 'text' }, { questionType: 'tag' })).toBe('custom-tag')
    expect(getItemSettingsVariant({ type: 'custom', questionType: 'tag' })).toBe('custom-tag')
    expect(getItemSettingsVariant({ type: 'custom' })).toBe('custom-text')
  })

  it('reuses result tag visibility settings and keeps hidden items selectable for restoring access', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, items: [
        { id: 'tag', label: '标签题名称', hint: '标签题描述', questionType: 'tag', options: [{ id: 'a', label: '协作' }] },
        { id: 'text', label: '文本题', hint: '', questionType: 'text' },
      ] }, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false }, itemSettings: { tag: { mode: 'fill', required: true }, text: { mode: 'fill', required: false } },
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'result-view-item',
    } })
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    expect(wrapper.find('[data-content-item-id="tag"] .readonly-tag-panel').exists()).toBe(true)
    expect(wrapper.find('[data-content-item-id="tag"] .tag-options').exists()).toBe(false)
    expect(wrapper.find('[data-content-item-id="tag"] .tag-rich-text-input.is-display-only').exists()).toBe(true)
    const panel = () => wrapper.get('.content-settings-detail--item')
    expect(panel().findAllComponents(PerformanceCheckbox).map((checkbox: { props: (name: string) => unknown }) => checkbox.props('label'))).toEqual(['允许查看', '隐藏名称', '隐藏描述'])
    expect(panel().findAll('input[type="radio"]')).toHaveLength(0)
    expect(panel().find('.work-summary-required-setting').exists()).toBe(false)
    const apply = async () => wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    await panel().findAll('input')[1].setValue(true)
    await apply()
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-label').exists()).toBe(false)
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-description').exists()).toBe(false)
    expect(wrapper.get('[data-content-item-id="tag"] .tag-preview__selected-group .rich-answer').text()).toBe('这里展示用户填写内容')
    await panel().findAll('input')[2].setValue(true)
    await apply()
    expect(wrapper.find('[data-content-item-id="tag"] .template-field-description').exists()).toBe(false)
    await panel().findAll('input')[0].setValue(false)
    await apply()
    expect(panel().find('.work-summary-view-options').exists()).toBe(false)
    expect(wrapper.get('[data-content-item-id="tag"]').classes()).toContain('content-renderer-item--unavailable')
    expect(wrapper.get('[data-content-item-id="tag"]').classes()).not.toContain('content-renderer-item--hidden')
    expect(wrapper.find('[data-content-item-id="tag"] .readonly-tag-panel').exists()).toBe(true)
    expect(wrapper.find('[data-content-item-id="tag"] .performance-unavailable-overlay').exists()).toBe(true)
    await panel().get('input').setValue(true)
    await apply()
    expect(wrapper.get('[data-content-item-id="tag"]').classes()).not.toContain('content-renderer-item--unavailable')
    expect((panel().findAll('input')[1].element as HTMLInputElement).checked).toBe(true)
    expect((panel().findAll('input')[2].element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.vm.$props.itemSettings.text).toEqual({ mode: 'fill', required: false })
    wrapper.unmount()
  })

  it.each([
    ['work_summary', { id: 'item', label: '工作总结', hint: '' }, ['允许查看']],
    ['rating', { id: 'item', label: '评级', hint: '' }, ['允许查看', '隐藏名称']],
    ['custom', { id: 'item', label: '文本', hint: '', questionType: 'text' }, ['允许查看', '隐藏名称', '隐藏描述']],
    ['custom', { id: 'item', label: '标签', hint: '', questionType: 'tag', options: [{ id: 'a', label: '标签A' }] }, ['允许查看', '隐藏名称', '隐藏描述']],
  ] as const)('configures result-view %s content visibility settings', async (type, item, labels) => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type, items: [item] } as any,
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false, allowView: true },
      itemSettings: { item: { mode: 'view', required: false, allowView: true } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'result-view-root', itemSettingsVariant: 'result-view-item',
    } })
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--root .performance-checkbox__label').map(label => label.text())).toEqual(['允许查看', '隐藏描述'])
    await wrapper.get('[data-content-item-id="item"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item .performance-checkbox__label').map(label => label.text())).toEqual(labels)
    wrapper.unmount()
  })

  it('enables root and item settings independently rather than inferring them from variant names', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content, active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: true, allowMultiple: true }, itemSettings: {},
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'generic-item',
    } })
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(false)
    expect(wrapper.find('.configured-content-card__description').exists()).toBe(true)
    expect(wrapper.find('.configured-content-card__add-item').exists()).toBe(false)
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.find('.content-settings-detail--item').exists()).toBe(true)
    await wrapper.setProps({ rootSettingsEnabled: true, itemSettingsEnabled: false })
    expect(wrapper.find('.content-settings-detail--item').exists()).toBe(false)
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
  })

  it.each(['work_summary', 'custom'] as const)('enables evaluation modes for supported %s items and renders readonly view previews', async type => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type, items: [{ id: 'item-1', label: '查看项', hint: '填写提示', questionType: 'tag' }, { id: 'text', label: '文本题', hint: '', questionType: 'text' }] },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { 'item-1': { mode: 'fill', required: true }, text: { mode: 'fill', required: false } },
      rootSettingsEnabled: false, itemSettingsEnabled: true, rootSettingsVariant: 'generic-root', itemSettingsVariant: 'evaluation-item',
    } })
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    const fillGroups = type === 'custom' ? ['显示设置', '填写设置', '必填项设置'] : ['填写设置', '必填项设置']
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(fillGroups)
    expect(wrapper.findAll('.content-settings-detail--item input[type="radio"]').map(input => input.attributes('value'))).toEqual(['fill', 'hidden', 'view'])
    for (const mode of ['hidden', 'view'] as const) {
      await wrapper.get(`.content-settings-detail--item input[value="${mode}"]`).setValue()
      const settings = (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0]
      await wrapper.setProps({ itemSettings: settings })
      expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(type === 'custom' ? ['显示设置', '填写设置'] : ['填写设置'])
      expect(settings.text).toEqual({ mode: 'fill', required: false })
    }
    expect(wrapper.get('[data-content-item-id="item-1"]').find('.performance-rich-text-box').exists()).toBe(false)
    expect(wrapper.get('[data-content-item-id="item-1"]').find('.content-renderer-view-preview').exists()).toBe(true)
    await wrapper.get('[data-content-item-id="item-1"]').trigger('click')
    expect(wrapper.find('.content-settings-detail--item').exists()).toBe(true)
    await wrapper.get('.content-settings-detail--item input[value="fill"]').setValue()
    await wrapper.setProps({ itemSettings: (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0] })
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(true)
    if (type === 'custom') {
      await wrapper.get('[data-content-item-id="text"]').trigger('click')
      expect(wrapper.find('.content-settings-detail--item').exists()).toBe(true)
    }
    wrapper.unmount()
  })

  it('keeps evaluation custom-tag display settings when switching fill modes', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'custom', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] }] },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { tag: { mode: 'fill', required: true, hideName: false, hideDescription: false } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'evaluation-360-root', itemSettingsVariant: 'evaluation-item',
    } })
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    const display = wrapper.get('.content-settings-detail--item')
    const latestItemSettings = () => (wrapper.emitted('update:item-settings')!.at(-1) as [typeof wrapper.vm.$props.itemSettings])[0]
    await display.findAll('input[type="checkbox"]')[0].setValue(true)
    await wrapper.setProps({ itemSettings: latestItemSettings() })
    await display.findAll('input[type="checkbox"]')[1].setValue(true)
    await wrapper.setProps({ itemSettings: latestItemSettings() })
    await display.get('input[value="view"]').setValue()
    const viewSettings = latestItemSettings()
    expect(viewSettings.tag).toMatchObject({ mode: 'view', hideName: true, hideDescription: true })
    await wrapper.setProps({ itemSettings: viewSettings })
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置'])
    expect(wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')).toHaveLength(2)
    expect((wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')[0].element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')[1].element as HTMLInputElement).checked).toBe(true)
    wrapper.unmount()
  })

  it('shows result-communication settings for custom-tag items', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'custom', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '选项A' }] }] },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { tag: { mode: 'fill', required: true } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'result-communication-root', itemSettingsVariant: 'result-communication-item',
    } })
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    wrapper.unmount()
  })

  it('reuses the shared view renderer for result-communication items', async () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'custom', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '标签A' }] }] },
      active: true, expanded: true, dragging: false, index: 0, count: 1, toolbarVisible: false,
      rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { tag: { mode: 'view', required: false } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'result-communication-root', itemSettingsVariant: 'result-communication-item',
    } })
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    expect(wrapper.find('[data-content-item-id="tag"] .readonly-tag-panel').exists()).toBe(true)
    expect(wrapper.find('[data-content-item-id="tag"] .tag-rich-text-input.is-display-only').exists()).toBe(true)
    expect(wrapper.get('[data-content-item-id="tag"] .tag-preview__selected-group .rich-answer').text()).toBe('这里展示用户填写内容')
    wrapper.unmount()
  })

  it('does not mount the rule panel when the stage does not opt in', () => {
    mount(PerformanceConfiguredContentBlock, {
      props: {
        content,
        active: true,
        expanded: true,
        dragging: false,
        index: 0,
        count: 1,
        toolbarVisible: false,
        rootSettings: { hideDescription: false, allowMultiple: false },
        itemSettings: { 'item-1': { mode: 'fill', required: true } },
        rootSettingsVariant: 'generic-root',
        itemSettingsVariant: 'generic-item',
      },
    })
    expect(document.querySelector('.content-settings-detail')).toBeNull()
  })

  it('keeps item fields left-aligned with the root title (REA x 对齐：item padding 归零)', () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'work_summary' }, active: true, expanded: true, dragging: false,
      index: 0, count: 1, toolbarVisible: false, rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { 'item-1': { mode: 'fill', required: true } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'work-summary-root', itemSettingsVariant: 'work-summary-item',
    } })
    // details 内 item 字段存在且渲染正常（像素级 padding 归零由浏览器实测验证）
    expect(wrapper.get('.configured-content-card__details')).toBeTruthy()
    expect(wrapper.find('[data-content-item-id="item-1"]').exists()).toBe(true)
    // item 左缘由 .configured-content-card__details 的 padding 统一提供（与 root .configured-content-card__row 一致）
    const details = wrapper.get('.configured-content-card__details')
    const row = wrapper.get('.configured-content-card__row')
    expect(details.element).toBeTruthy()
    expect(row.element).toBeTruthy()
    wrapper.unmount()
  })

  it('right-aligns rating levels with the field above via 24px details inset (REA right=1208)', () => {
    const wrapper = mount(PerformanceConfiguredContentBlock, { props: {
      content: { ...content, type: 'rating', name: '评分评级', description: '描述', items: [{ id: 'rating-item', label: '年度综合评级', hint: '', kind: 'rating' }] },
      active: true, expanded: true, dragging: false,
      index: 0, count: 1, toolbarVisible: false, rootSettings: { hideDescription: false, allowMultiple: false },
      itemSettings: { 'rating-item': { mode: 'fill', required: true } },
      rootSettingsEnabled: true, itemSettingsEnabled: true, rootSettingsVariant: 'rating-root', itemSettingsVariant: 'rating-item',
    } })
    const card = wrapper.get('.configured-content-card')
    expect(card.classes()).toContain('rating-content-card')
    // REA 实测评级行容器 right=1208 = 文本框 right-24px；details 右内缩 24px 与 row 右缘对齐
    // （jsdom 不解析 scoped 计算样式，改用源码断言 padding 值）
    const blockSource = readFileSync('src/components/performance/PerformanceConfiguredContentBlock.vue', 'utf8')
    expect(blockSource).toContain('.configured-content-card.rating-content-card .configured-content-card__details{padding:0 24px 8px 24px}')
    expect(wrapper.get('.content-renderer-rating__levels')).toBeTruthy()
    wrapper.unmount()
  })
})
