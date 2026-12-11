import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PerformanceTemplateOperateBar from '@/components/performance/PerformanceTemplateOperateBar.vue'
import PerformanceExpandButton from '@/components/performance/PerformanceExpandButton.vue'
import PerformanceTemplateContentSettings from './PerformanceTemplateContentSettings.vue'
import PerformanceAssessmentContentLayers from '@/components/performance/PerformanceAssessmentContentLayers.vue'
import PerformanceRatingControl from '@/components/performance/PerformanceRatingControl.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import PerformancePromptModal from '@/components/performance/PerformancePromptModal.vue'
import PerformanceConfiguredContentBlock from '@/components/performance/PerformanceConfiguredContentBlock.vue'
import PerformanceTextField from '@/components/performance/PerformanceTextField.vue'
import PerformanceContentSelectionFrame from '@/components/performance/PerformanceContentSelectionFrame.vue'
import PerformanceReviewer360Content from '@/components/performance/PerformanceReviewer360Content.vue'
import reviewer360ContentSource from '@/components/performance/PerformanceReviewer360Content.vue?raw'
import stageRendererSource from '@/components/performance/ContentSettingsStageRenderer.vue?raw'
import workspaceSource from '@/components/performance/PerformanceContentWorkspace.vue?raw'
import selectionFrameSource from '@/components/performance/PerformanceContentSelectionFrame.vue?raw'
import contentSettingsSource from './PerformanceTemplateContentSettings.vue?raw'
import configuredBlockSource from '@/components/performance/PerformanceConfiguredContentBlock.vue?raw'
import { readFileSync } from 'node:fs'
import { performanceReviewQuestionApi, performanceTagFillQuestionApi, performanceTemplateApi } from '@/api/performance'

const mockNodes = [
  { node_id: 'n1', node_type: 'work_summary', name: '工作总结环节', executor_label: '被评估人', executor_role_code: 'assessment.reviewee' },
  { node_id: 'n2', node_type: 'reviewer_360_invite', name: '360°邀请环节', executor_label: '被评估人', executor_role_code: 'assessment.reviewee' },
  { node_id: 'n3', node_type: 'reviewer_360_confirm', name: '360°确认环节', executor_label: '直属上级', executor_types: ['DIRECT_MANAGER'], executor_role_code: 'assessment.line_manager' },
  { node_id: 'n4', node_type: 'evaluation', name: '评估型环节', executor_label: '360°评估人', executor_role_code: 'assessment.reviewer_360' },
  { node_id: 'n5', node_type: 'calibration', name: '校准环节', executor_label: '在项目配置时指定', executor_role_code: 'assessment.calibrator' },
  { node_id: 'n6', node_type: 'result_communication', name: '结果沟通', executor_label: '直属上级', executor_role_code: 'assessment.line_manager' },
  { node_id: 'n7', node_type: 'evaluation', name: '评估型环节', executor_label: '直属上级', executor_role_code: 'assessment.line_manager' },
  { node_id: 'n8', node_type: 'result_view', name: '绩效结果查看环节', executor_label: '被评估人', executor_role_code: 'assessment.reviewee' },
  { node_id: 'n9', node_type: 'result_reconsideration', name: '结果复议处理', executor_label: '复议处理人', executor_role_code: null },
] as any[]

function pointerEvent(type: string, values: Record<string, number>) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.defineProperties(event, Object.fromEntries(Object.entries(values).map(([key, value]) => [key, { value }])))
  return event
}

describe('PerformanceTemplateContentSettings', () => {
  it('keeps used-template add disabled, business delete disabled and moves available at list boundaries', async () => {
    const contents = ['first', 'last'].map(id => ({ content_id: id, type: 'custom', name: id, description: '', items: [{ id: `${id}-item`, kind: 'fill', label: id, hint: '' }] }))
    const usage_summary = { project_count: 1 }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: contents }], usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    expect(wrapper.get('[aria-label="添加内容"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="添加提示"]').attributes('disabled')).toBeUndefined()
    wrapper.getComponent(PerformanceTemplateOperateBar).vm.$emit('action', 'add-content')
    await wrapper.vm.$nextTick()
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('open')).toBe(false)
    let blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    await blocks[0].get('.configured-content-card__row').trigger('click')
    expect(blocks[0].get('[aria-label="Move up"]').attributes('disabled')).toBeDefined()
    expect(blocks[0].get('[aria-label="Move down"]').attributes('disabled')).toBeUndefined()
    expect(blocks[0].get('[aria-label="Edit content"]').attributes('disabled')).toBeUndefined()
    expect(blocks[0].get('[aria-label="Delete content"]').attributes('disabled')).toBeDefined()
    blocks[0].vm.$emit('delete')
    blocks[0].vm.$emit('move-up')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').id)).toEqual(['first', 'last'])
    await wrapper.get('[aria-label="添加提示"]').trigger('click')
    wrapper.getComponent(PerformancePromptModal).vm.$emit('save', { title: '新提示', content: '提示内容', color: '#3B82F6', scope: 'cycle' })
    await wrapper.vm.$nextTick()
    blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    expect(blocks).toHaveLength(3)
    blocks[2].vm.$emit('move-up')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').name)).toEqual(['first', '新提示', 'last'])
    blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    await blocks[2].get('.configured-content-card__row').trigger('click')
    expect(blocks[2].get('[aria-label="Move down"]').attributes('disabled')).toBeDefined()
    blocks[1].vm.$emit('edit')
    await wrapper.vm.$nextTick()
    wrapper.getComponent(PerformancePromptModal).vm.$emit('save', { title: '已改提示', content: '已改正文', color: '#10B981', scope: 'all' })
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[0].content!.map(content => content.name)).toEqual(['first', '已改提示', 'last'])
    wrapper.findAllComponents(PerformanceConfiguredContentBlock)[1].vm.$emit('delete')
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[0].content!.map(content => content.name)).toEqual(['first', 'last'])
    wrapper.unmount()
  })

  it('projects used-template inline prompt changes across shared nodes without adding or removing business items', async () => {
    const oldPrompt = { id: 'old-prompt', kind: 'prompt', label: '', hint: '', prompt: { title: '原提示', content: '原内容', color: '#3B82F6', scope: 'all' } }
    const mixed = { content_id: 'shared', type: 'custom', name: '共享内容', description: '旧描述', items: [{ id: 'business', kind: 'fill', label: '填写项', hint: '', questionType: 'tag', tagOptionId: 'old-tag', settings: { mode: 'fill', required: true } }, oldPrompt] }
    const usage_summary = { project_count: 1 }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: [mixed] }, { ...mockNodes[6], content: [mixed] }], usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ ...mixed, description: '新描述', items: [{ ...mixed.items[0], label: '更新题目', tagOptionId: 'forged-tag' }, { ...oldPrompt, id: 'new-prompt', prompt: { ...oldPrompt.prompt, content: '新增提示' } }, { id: 'forged-fill', kind: 'fill', label: '不许新增' }] }])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const payload = update.mock.calls.at(-1)![1]
    for (const definition of [payload.content_library![0], ...payload.nodes.map(node => node.content![0])]) {
      expect(definition.description).toBe('新描述')
      expect(definition.items.map(item => item.id)).toEqual(['business', 'new-prompt'])
      expect(definition.items[0]).toMatchObject({ label: '更新题目', questionType: 'tag', tagOptionId: 'old-tag' })
      expect(definition.items[1].prompt?.content).toBe('新增提示')
    }
    wrapper.unmount()
  })

  it('saves used-template reference selection, removal and region order independently of fill locks', async () => {
    const usage_summary = { cycle_count: 1 }
    const nodes = [{ ...mockNodes[0], content: [] }, { ...mockNodes[5], content: [] }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    await wrapper.get('.reference-entry-bar__button').trigger('click')
    const drawer = wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' })
    expect(drawer.props('open')).toBe(true)
    drawer.vm.$emit('confirm', ['n1', 'okr'])
    await wrapper.vm.$nextTick()
    const regions = wrapper.getComponent({ name: 'PerformanceContentRegionList' })
    expect(regions.props('disabled')).toBe(false)
    regions.vm.$emit('reorder', 1, 0)
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[1].content!.map(content => content.reference_value)).toEqual(['okr', 'n1'])
    const reopenedDrawer = wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' })
    reopenedDrawer.vm.$emit('confirm', ['n1'])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[1].content!.map(content => content.reference_value)).toEqual(['n1'])
    wrapper.unmount()
  })

  it.each([{ cycle_count: 1 }, { cycle_count: 0, project_count: 1 }])('allows used-template text/display leaves while rejecting structure and write changes: %o', async usage_summary => {
    const summary = { content_id: 'summary', type: 'work_summary', name: '总结', description: '原描述', content_slot: 'fill', settings: { allowMultiple: true }, items: [{ id: 'item', kind: 'fill', label: '原题', hint: '原提示', settings: { mode: 'fill', required: true } }] }
    const nodes = [{ ...mockNodes[0], content: [summary], content_bindings: { fill: ['summary'] } }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    const block = wrapper.getComponent(PerformanceConfiguredContentBlock)
    expect(block.props('structureEditable')).toBe(true)
    expect(block.props('deleteEditable')).toBe(false)
    expect(block.props('writeSettingsDisabled')).toBe(true)
    expect(block.props('displaySettingsDisabled')).toBe(false)
    await block.get('.configured-content-card__row').trigger('click')
    const root = wrapper.get('.content-settings-detail--root')
    expect((root.findAll('input')[0].element as HTMLInputElement).disabled).toBe(false)
    expect((root.findAll('input')[1].element as HTMLInputElement).disabled).toBe(true)
    await root.findAll('input')[0].setValue(true)
    block.vm.$emit('update:item-settings', { item: { mode: 'hidden', required: false, hideName: true } })
    block.vm.$emit('delete')
    block.vm.$emit('move-down')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ ...summary, name: '新总结', description: '新描述', items: [{ ...summary.items[0], label: '新题', hint: '新提示', questionType: 'tag' }, { id: 'new', label: '新增题' }] }])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const payload = update.mock.calls.at(-1)![1]
    expect(payload.nodes[0].content).toHaveLength(1)
    expect(payload.nodes[0].content_bindings).toEqual({ fill: ['summary'] })
    expect(payload.nodes[0].content![0]).toMatchObject({ name: '新总结', description: '新描述', settings: { hideDescription: true, allowMultiple: true } })
    expect(payload.nodes[0].content![0].items).toHaveLength(1)
    expect(payload.nodes[0].content![0].items[0]).toMatchObject({ label: '新题', hint: '新提示', settings: { mode: 'fill', required: true, hideName: true } })
    expect(payload.nodes[0].content![0].items[0].questionType).toBeUndefined()
    expect(payload.content_library![0].name).toBe('新总结')
    wrapper.unmount()
  })

  it('does not hydrate rating structure into a used-template text save after async catalog loading', async () => {
    let resolveRatings!: (questions: any[]) => void
    vi.mocked(performanceReviewQuestionApi.list).mockImplementation(() => new Promise(resolve => { resolveRatings = resolve }))
    const rating = { content_id: 'rating', type: 'rating', name: '原评级', description: '', content_slot: 'fill', items: [{ id: 'annual', label: '原题', hint: '' }] }
    const usage_summary = { cycle_count: 1, project_count: 0 }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: [rating] }], content_library: [rating], usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    resolveRatings([{ id: 'annual', name: '题库名称', display_mode: '下拉样式', rule: { name: '新规则', status: 'active', review_type: '评级', config: { levels: ['A', 'B'] } } }])
    await flushPromises()
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ ...rating, name: '新评级', items: [{ ...rating.items[0], label: '新题' }] }])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const payload = update.mock.calls.at(-1)![1]
    for (const content of [payload.nodes[0].content![0], payload.content_library![0]]) {
      expect(content.name).toBe('新评级')
      expect(content.items[0].label).toBe('新题')
      expect(content).not.toHaveProperty('ratingOptionId')
      expect(content).not.toHaveProperty('ratingDisplayMode')
      expect(content).not.toHaveProperty('options')
      expect(content.items[0]).not.toHaveProperty('ratingOptionId')
      expect(content.items[0]).not.toHaveProperty('options')
    }
    wrapper.unmount()
  })

  it('keeps usage workflow=false locked when cached counts are zero and retains permitted edits after save failure', async () => {
    const summary = { content_id: 'summary', type: 'custom', name: '文本', items: [{ id: 'item', kind: 'fill', label: '原题', hint: '' }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: [summary] }], usage_summary: { cycle_count: 0 }, editable_scope: { workflow: false, data_write_settings: false, reference_and_prompt_content: true } } as any)
    vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockRejectedValue(new Error('locked-save-failed'))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    expect(wrapper.getComponent({ name: 'UiSortableList' }).props('disabled')).toBe(false)
    await wrapper.get('.template-section__heading').trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).disabled).toBe(false)
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ ...summary, name: '待保存名称' }])
    await wrapper.vm.$nextTick()
    await expect((wrapper.vm as any).save()).rejects.toThrow('locked-save-failed')
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('content').name).toBe('待保存名称')
    wrapper.unmount()
  })

  it('saves, reorders, edits and reopens page prompts alongside mixed content', async () => {
    const mixed = { id: 'mixed', content_id: 'mixed', type: 'rating', name: '混合评级', description: '', ratingOptionId: 'rating', items: [
      { id: 'rating', kind: 'rating', label: '评级', hint: '' },
      { id: 'fill', kind: 'fill', label: '说明', hint: '', questionType: 'text' },
      { id: 'inline', kind: 'prompt', label: '', hint: '', prompt: { title: '内部提示', content: '内部说明', color: '#3B82F6', scope: 'all' } },
    ] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: [mixed] }] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    const emitPrompt = async (title: string, content: string) => {
      wrapper.getComponent(PerformanceTemplateOperateBar).vm.$emit('action', 'add-prompt')
      await wrapper.vm.$nextTick()
      wrapper.getComponent(PerformancePromptModal).vm.$emit('save', { title, content, color: '#3B82F6', scope: 'all' })
      await wrapper.vm.$nextTick()
    }
    await emitPrompt('页面提示', '页面说明')
    const sortable = wrapper.getComponent({ name: 'UiSortableList' })
    sortable.vm.$emit('reorder', 1, 0)
    await wrapper.vm.$nextTick()
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [mixed])
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').type)).toEqual(['prompt', 'rating'])
    wrapper.findAllComponents(PerformanceConfiguredContentBlock)[0].vm.$emit('edit')
    await wrapper.vm.$nextTick()
    expect(wrapper.getComponent(PerformancePromptModal).props('initialValue')).toMatchObject({ title: '页面提示', content: '页面说明' })
    wrapper.getComponent(PerformancePromptModal).vm.$emit('save', { title: '更新提示', content: '更新说明', color: '#3B82F6', scope: 'cycle' })
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[0].content!.map(content => content.type)).toEqual(['prompt', 'rating'])
    expect(saved.nodes[0].content![0].prompt).toEqual({ title: '更新提示', content: '更新说明', color: '#3B82F6', scope: 'cycle' })
    expect(saved.nodes[0].content![1].items.map(item => item.kind)).toEqual(['rating', 'fill', 'prompt'])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await reopened.get('.stage-card').trigger('click')
    expect(reopened.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').name)).toEqual(['更新提示', '混合评级'])
    expect(reopened.text()).toContain('更新说明')
    expect(reopened.text()).toContain('内部说明')
    reopened.unmount()
  })

  it('preserves page and embedded prompt view flags independently through save and reopen', async () => {
    const prompt = { title: '提示', content: '正文', color: '#EF4444', scope: 'all', showIcon: true }
    const pagePrompt = { id: 'page', content_id: 'page', type: 'prompt', name: '提示', description: '', items: [], prompt }
    const mixed = { id: 'mixed', content_id: 'mixed', type: 'custom', name: '混合内容', description: '', items: [{ id: 'inline', kind: 'prompt', label: '', hint: '', prompt }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[1], content: [pagePrompt, mixed] }] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    const blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    await blocks[0].get('.configured-content-card__row').trigger('click')
    await blocks[0].findAll('.content-settings-detail--prompt input')[1].setValue(true)
    await blocks[1].get('[data-content-item-id="inline"]').trigger('click')
    await blocks[1].get('.content-settings-detail--prompt input').setValue(false)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[0].content![0].prompt).toMatchObject({ ...prompt, allowView: true, onlyWhenFilling: true })
    expect(saved.nodes[0].content![1].items[0].prompt).toMatchObject({ ...prompt, allowView: false, onlyWhenFilling: false })
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await reopened.get('.stage-card').trigger('click')
    await reopened.findAllComponents(PerformanceConfiguredContentBlock)[0].get('.configured-content-card__row').trigger('click')
    expect((reopened.findAll('.content-settings-detail--prompt input')[1].element as HTMLInputElement).checked).toBe(true)
    expect(reopened.findAll('.performance-prompt-display')[1].classes()).toContain('is-unavailable')
    reopened.unmount()
  })

  it('locks source fill-only prompts in reference and result-view references after save and reopen', async () => {
    const prompt = { title: '填写提示', content: '填写时显示', color: '#3370ff', scope: 'all' as const, onlyWhenFilling: true }
    const source = { ...mockNodes[0], content: [
      { content_id: 'page-prompt', type: 'prompt', name: '填写提示', items: [], prompt },
      { content_id: 'mixed', type: 'custom', name: '混合内容', items: [{ id: 'inline', kind: 'prompt', label: '', hint: '', prompt }] },
    ] }
    const targets = [mockNodes[5], mockNodes[7]].map(node => ({ ...node, content: [{ content_id: 'reference-n1', content_slot: 'reference', type: 'reference', name: '工作总结环节', reference_kind: 'node', reference_value: 'n1', items: [] }] }))
    const nodes = [source, ...targets]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    for (const stageIndex of [1, 2]) {
      await wrapper.findAll('.stage-card')[stageIndex].trigger('click')
      if (stageIndex === 1) await wrapper.findAll('.content-tab')[1].trigger('click')
      const blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
      const page = blocks.find(block => block.props('content').type === 'prompt')!
      expect(page.props('content').prompt).toMatchObject({ onlyWhenFilling: true, allowView: false })
      expect(page.find('.performance-prompt-display').classes()).toContain('is-unavailable')
      await page.get('.configured-content-card__row').trigger('click')
      const pageControl = wrapper.get('.content-settings-detail--prompt input').element as HTMLInputElement
      expect(pageControl.checked).toBe(false)
      expect(pageControl.disabled).toBe(true)
      await blocks.find(block => block.props('content').type === 'custom')!.get('[data-content-item-id="inline"]').trigger('click')
      const inlineControl = wrapper.get('.content-settings-detail--prompt input').element as HTMLInputElement
      expect(inlineControl.checked).toBe(false)
      expect(inlineControl.disabled).toBe(true)
    }
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[0].content).toEqual(source.content)
    expect(saved.nodes[1].content![0].reference_settings?.content_settings).toMatchObject({ 'page-prompt': { root: { allowView: false, onlyWhenFilling: true } }, mixed: { items: { inline: { allowView: false, onlyWhenFilling: true } } } })
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    const reopened = wrapper.findAllComponents(PerformanceConfiguredContentBlock).find(block => block.props('content').type === 'prompt')!
    expect(reopened.props('content').prompt).toMatchObject({ onlyWhenFilling: true, allowView: false })
    await reopened.get('.configured-content-card__row').trigger('click')
    expect((wrapper.get('.content-settings-detail--prompt input').element as HTMLInputElement).disabled).toBe(true)
    wrapper.unmount()
  })

  beforeEach(() => {
    vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({ nodes: mockNodes } as any)
    vi.spyOn(performanceReviewQuestionApi, 'list').mockResolvedValue([])
    vi.spyOn(performanceTagFillQuestionApi, 'options').mockResolvedValue([])
  })

  afterEach(() => {
    document.body.innerHTML = ''
    vi.restoreAllMocks()
  })

  it.each(['work_summary', 'evaluation', 'result_view', 'result_communication'] as const)('keeps %s configuration available without employee preview', async nodeType => {
    const node = { ...mockNodes.find(candidate => candidate.node_type === nodeType), node_id: 'current', node_type: nodeType }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [node] } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    expect(wrapper.find('.employee-preview-entry, .employee-preview, .employee-preview-error').exists()).toBe(false)
    expect(wrapper.get('.text-normal').text()).toContain('内容设置')
    expect(wrapper.find('.content-stage-renderer').exists()).toBe(true)
    wrapper.unmount()
  })

  it('keeps configuration and unsaved content available without employee preview', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.find('.stage-card').trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ content_id: 'draft', type: 'work_summary', name: '未保存内容', description: '', items: [{ id: 'visible', label: '可见题', hint: '' }] }])
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.configured-content-panel').text()).toContain('未保存内容')
    expect(wrapper.get('.text-normal').text()).toContain('内容设置')
    expect(wrapper.find('.employee-preview-entry, .employee-preview, .employee-preview-error').exists()).toBe(false)
    wrapper.unmount()
  })



  it('keeps result-view content configuration without employee preview', async () => {
    const tags = { content_id: 'tags', content_slot: 'view', type: 'custom', name: '终评标签', items: [{ id: 'allowed', label: '允许题', questionType: 'tag', options: [{ id: 'a', label: '协作' }] }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[7], content: [tags] }] } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评标签')
    expect(wrapper.find('.employee-preview-entry, .employee-preview, .employee-preview-error').exists()).toBe(false)
    wrapper.unmount()
  })

  it('persists result tag allow-view and display flags independently and reopens them', async () => {
    const tags = { content_id: 'tags', type: 'custom', name: '终评标签', description: '模块说明', items: [{ id: 'tag', label: '标签题', hint: '题目描述', questionType: 'tag', options: [{ id: 'a', label: '协作' }] }] }
    const nodes = [
      { ...mockNodes[6], include_final_result: true, content: [{ ...tags, content_slot: 'fill' }] },
      { ...mockNodes[7], content: [{ ...tags, content_slot: 'view' }] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const save = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ nodes: payload.nodes, content_library: payload.content_library } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.get('[data-content-item-id="tag"]').trigger('click')
    const panel = () => wrapper.get('.content-settings-detail--item')
    expect(panel().text()).toContain('允许查看')
    await panel().findAll('input')[1].setValue(true)
    await panel().findAll('input')[2].setValue(true)
    await panel().findAll('input')[0].setValue(false)
    await (wrapper.vm as any).save()
    const saved = save.mock.calls.at(-1)![1].nodes
    expect(saved[1].content![0].items[0].settings).toMatchObject({ allowView: false, hideName: true, hideDescription: true })
    expect(saved[0].content![0].items[0].settings?.allowView).toBeUndefined()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: saved } as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[1].trigger('click')
    await reopened.get('[data-content-item-id="tag"]').trigger('click')
    expect(reopened.find('.work-summary-view-options').exists()).toBe(false)
    await reopened.get('.content-settings-detail--item input').setValue(true)
    expect((reopened.findAll('.work-summary-view-options input')[0].element as HTMLInputElement).checked).toBe(true)
    expect((reopened.findAll('.work-summary-view-options input')[1].element as HTMLInputElement).checked).toBe(true)
    expect(reopened.find('.template-field-label').exists()).toBe(false)
    expect(reopened.find('.template-field-description').exists()).toBe(false)
    await (reopened.vm as any).save()
    expect(save.mock.calls.at(-1)![1].nodes[1].content![0].items[0].settings?.allowView).toBe(true)
    const drawer = reopened.getComponent(PerformanceAssessmentContentLayers)
    drawer.vm.$emit('confirm', [{ ...tags, id: 'tags' }])
    await reopened.vm.$nextTick()
    await (reopened.vm as any).save()
    expect(save.mock.calls.at(-1)![1].nodes[1].content![0].items[0].settings).toMatchObject({ allowView: true, hideName: true, hideDescription: true })
    wrapper.unmount()
    reopened.unmount()
  })

  it('shares dashed hover and solid selection tokens between headings and content blocks', async () => {
    const tokenSource = readFileSync('src/styles/tokens.css', 'utf8')
    expect(tokenSource).toContain('--performance-content-hover-outline: 1px dashed var(--performance-content-hover-border)')
    expect(selectionFrameSource).toContain('border: 1px dashed transparent')
    expect(selectionFrameSource).toContain('border-color: var(--performance-content-hover-border)')
    expect(selectionFrameSource).toContain('opacity: 0')
    expect(contentSettingsSource.replace(/\r\n/g, '\n')).toContain('.text-normal__divider {\n  position: relative;\n  z-index: 31;')
    expect(configuredBlockSource).toContain('position:fixed;top:104px')
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ content_id: 'block', type: 'work_summary', name: '内容块', description: '', items: [{ id: 'item', label: '问题', hint: '' }] }])
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceContentSelectionFrame)).toHaveLength(3)
    const divider = wrapper.get('.text-normal__divider').element
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.get('.text-normal__divider').element).toBe(divider)
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    await wrapper.get('.template-section__heading').trigger('click')
    expect(wrapper.findAll('.performance-content-selection-frame.is-selected')).toHaveLength(1)
    expect(wrapper.get('.template-section__heading').classes()).toContain('is-selected')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(false)
    await wrapper.get('[data-content-item-id="item"]').trigger('click')
    expect(wrapper.findAll('.performance-content-selection-frame.is-selected')).toHaveLength(1)
    expect(wrapper.get('.template-section__heading').classes()).not.toContain('is-selected')
    expect(wrapper.find('.page-name-settings').exists()).toBe(false)
    await wrapper.get('.template-section__heading').trigger('keydown', { key: 'Enter' })
    expect(wrapper.findAll('.performance-content-selection-frame.is-selected')).toHaveLength(1)
    expect(wrapper.get('.template-section__heading').attributes('aria-pressed')).toBe('true')
    wrapper.unmount()
  })

  it('edits only the page name, preserves it per node, and reopens the saved payload', async () => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.get('.template-section__heading').trigger('click')
    const input = wrapper.getComponent(PerformanceTextField)
    expect(input.props('variant')).toBe('feishu-input')
    expect(input.props('modelValue')).toBe('工作总结环节')
    await input.get('input').setValue('  本季度工作总结  ')
    expect(wrapper.get('.template-section__title').text()).toBe('本季度工作总结')
    expect(wrapper.findAll('.stage-card__title')[0].text()).toBe('工作总结环节')
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(false)
    expect(wrapper.get('.template-section__title').text()).toBe('360°确认环节')
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.get('.template-section__title').text()).toBe('本季度工作总结')
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    expect(payload.nodes[0]).toMatchObject({ name: '工作总结环节', content_page_name: '本季度工作总结' })
    expect(payload.nodes[2].content_page_name).toBeUndefined()
    expect(payload.content_library).toEqual([])
    expect(wrapper.get('.template-section__title').text()).toBe('本季度工作总结')
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[0].trigger('click')
    await reopened.get('.template-section__heading').trigger('click')
    expect((reopened.get('#content-page-name').element as HTMLInputElement).value).toBe('本季度工作总结')
    reopened.unmount()
  })

  it('blocks empty page names, locates the invalid node, and retains input after API failure', async () => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockRejectedValue(new Error('保存失败'))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.get('.template-section__heading').trigger('click')
    await wrapper.get('#content-page-name').setValue(' ')
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await expect((wrapper.vm as any).save()).rejects.toThrow('页面名称长度必须为 1-100')
    expect(update).not.toHaveBeenCalled()
    expect(wrapper.get('.page-name-settings__error').text()).toBe('页面名称长度必须为 1-100')
    expect(wrapper.get('.stage-card.selected .stage-card__title').text()).toBe('工作总结环节')
    await wrapper.get('#content-page-name').setValue('待保存页面')
    await expect((wrapper.vm as any).save()).rejects.toThrow('保存失败')
    expect(wrapper.get('.template-section__title').text()).toBe('待保存页面')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('待保存页面')
    wrapper.unmount()
  })

  it('clears selection on tab changes and keeps page names editable on used templates (REA)', async () => {
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: mockNodes, usage_summary: { cycle_count: 1, project_count: 0 } } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.get('.template-section__heading').trigger('click')
    expect(wrapper.get('#content-page-name').attributes('disabled')).toBeUndefined()
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(false)
    await wrapper.findAll('.content-tab')[0].trigger('click')
    expect(wrapper.get('.template-section__heading').classes()).not.toContain('is-selected')
    wrapper.unmount()
  })

  it('shows rating item display settings inside a work-summary stage', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.find('.stage-card').trigger('click')
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{ type: 'rating', name: '评分评级', description: '', items: [{ id: 'rating-item', label: '季度评级', hint: '' }], options: [{ id: 'a', label: '符合预期' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('隐藏名称')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('必填项设置')
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-content-item-id="rating-item"] strong').exists()).toBe(false)
    expect(wrapper.find('[data-content-item-id="rating-item"] > i').exists()).toBe(false)
  })
  it('saves and reopens rating unknown root settings without changing grade definitions', async () => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.find('.stage-card').trigger('click')
    wrapper.findComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ content_id: 'rating-unknown', type: 'rating', name: '评级内容', description: '', items: [{ id: 'r', label: '评级题', hint: '' }], options: [{ id: 'a', label: 'A' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(['显示设置', '评估设置'])
    await wrapper.findAll('.content-settings-detail--root input')[1].setValue(true)
    expect(wrapper.findAll('.performance-rating-control__option').map(option => option.text())).toEqual(['A', '不了解'])
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    expect(payload.nodes[0].content?.[0].settings?.allowUnknown).toBe(true)
    expect(payload.nodes[0].content?.[0].options).toEqual([{ id: 'a', label: 'A' }])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.find('.stage-card').trigger('click')
    await reopened.get('.configured-content-card__row').trigger('click')
    expect((reopened.findAll('.content-settings-detail--root input')[1].element as HTMLInputElement).checked).toBe(true)
    expect(reopened.findAll('.performance-rating-control__option').map(option => option.text())).toEqual(['A', '不了解'])
    reopened.unmount()
  })

  it('toggles custom text names independently and preserves hideName through save and reopen', async () => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{
      content_id: 'custom-text', type: 'custom', name: '自定义内容', description: '', items: [
        { id: 'text-1', label: '第一题', hint: '填写内容', questionType: 'text' },
        { id: 'text-2', label: '第二题', hint: '', questionType: 'text' },
      ],
    }])
    await wrapper.vm.$nextTick()
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(['显示设置'])
    expect(wrapper.get('.content-settings-detail--root').text()).not.toContain('允许添加多个')
    await wrapper.get('[data-content-item-id="text-1"]').trigger('click')
    expect(wrapper.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    expect(wrapper.get('[data-content-item-id="text-1"]').classes()).toContain('content-renderer-item--name-hidden')
    expect(wrapper.get('[data-content-item-id="text-2"]').classes()).not.toContain('content-renderer-item--name-hidden')
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.get('[data-content-item-id="text-1"]').classes()).toContain('content-renderer-item--name-hidden')
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    expect(payload.nodes[0].content?.[0].items.map(item => item.settings?.hideName)).toEqual([true, false])
    expect(payload.content_library?.find(content => content.content_id === 'custom-text')?.items[0].settings?.hideName).not.toBe(true)
    wrapper.unmount()

    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[0].trigger('click')
    await reopened.get('.configured-content-card__row').trigger('click')
    expect(reopened.findAll('.content-settings-detail--root legend').map(group => group.text())).toEqual(['显示设置'])
    await reopened.get('[data-content-item-id="text-1"]').trigger('click')
    expect(reopened.findAll('.content-settings-detail--item legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    const checkbox = reopened.get('.content-settings-detail--item input[type="checkbox"]')
    expect((checkbox.element as HTMLInputElement).checked).toBe(true)
    expect(reopened.get('[data-content-item-id="text-1"]').classes()).toContain('content-renderer-item--name-hidden')
    await checkbox.setValue(false)
    expect(reopened.get('[data-content-item-id="text-1"]').classes()).not.toContain('content-renderer-item--name-hidden')
    expect(reopened.get('[data-content-item-id="text-1"] .performance-assessment-rich-text-field__label').text()).toBe('第一题*')
    reopened.unmount()
  })

  it.each([false, true])('persists rating level rule toggle %s independently through save and reopen', async enabled => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.find('.stage-card').trigger('click')
    wrapper.findComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ content_id: 'rating-rules', type: 'rating', name: '评分评级', description: '', items: [{ id: 'rating-item', label: '季度评级', hint: '' }], options: [{ id: 'a', label: '符合预期' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    const toggle = wrapper.get('.rating-level-rule-settings .performance-switch')
    expect(toggle.attributes('aria-checked')).toBe('false')
    await toggle.trigger('click')
    if (!enabled) await toggle.trigger('click')
    expect(wrapper.find('.rating-level-rule-settings__details').exists()).toBe(enabled)
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(wrapper.get('.rating-level-rule-settings .performance-switch').attributes('aria-checked')).toBe(String(enabled))
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    expect(payload.nodes[0].content?.[0].items[0].settings).toMatchObject({ levelRulesEnabled: enabled, required: true, hideName: false })
    expect(payload.content_library?.[0].items[0].settings?.levelRulesEnabled).not.toBe(true)
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.find('.stage-card').trigger('click')
    await reopened.get('[data-content-item-id="rating-item"]').trigger('click')
    expect(reopened.get('.rating-level-rule-settings .performance-switch').attributes('aria-checked')).toBe(String(enabled))
    expect(reopened.find('.rating-level-rule-settings__details').exists()).toBe(enabled)
    reopened.unmount()
  })

  it('renders the result reconsideration module structure with reason module and action bar (REA)', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[8].trigger('click')

    expect(wrapper.get('.template-section__title').text()).toBe('结果复议处理')
    expect(wrapper.findAll('.stage-card').find(card => card.text().includes('结果复议处理'))?.get('.stage-card__executor').text()).toBe('执行人：复议处理人')
    // 模块1：复议理由（表头 + 内容 + 底部操作条）
    expect(wrapper.get('.recon-module--reason .recon-module__title').text()).toBe('复议理由')
    expect(wrapper.get('.recon-module--reason .result-reconsideration-section__preview').text()).toBe('这里展示被评估人发起复议时填写的内容')
    expect(wrapper.get('.recon-module--reason .recon-module__bar').findComponent(PerformanceTemplateOperateBar).exists()).toBe(true)

    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.find('.recon-module').exists()).toBe(false)
    wrapper.unmount()
  })

  it('reconsideration defaults to the final-result stage contents like calibration (REA appeal modifyTemplates=上级评估)', async () => {
    // 终评环节（include_final_result）有填写内容 → 复议处理默认投影为供调整内容
    const final = { ...mockNodes[6], include_final_result: true, content: [
      { content_id: 'f-summary', type: 'work_summary', name: '工作总结', content_slot: 'fill', items: [{ id: 'f-item', kind: 'fill', label: '重点工作', settings: { required: true } }] },
    ] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [final, mockNodes[8]],
      content_library: [],
      usage_summary: { cycle_count: 1 },
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    // 选中结果复议处理环节（最后一个）
    const cards = wrapper.findAll('.stage-card')
    const reconCard = cards.find(c => c.text().includes('结果复议处理'))
    expect(reconCard).toBeTruthy()
    await reconCard!.trigger('click')
    await flushPromises()
    // 模块1：复议理由保留
    expect(wrapper.get('.recon-module--reason .recon-module__title').text()).toBe('复议理由')
    // 模块2：最终评估结果(final)独立模块含表头，默认展示终评环节内容（工作总结）
    expect(wrapper.get('.recon-module--final .recon-module__title').text()).toContain('评估')
    expect(wrapper.get('.recon-module--final .recon-module__contents').text()).toContain('工作总结')
    expect(wrapper.get('.recon-module--final .recon-module__contents').text()).toContain('重点工作')
    // 空操作栏不再显示（有默认内容）
    expect(wrapper.find('.recon-module--reason [class*=operate-bar]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('reconsideration uses its own settings instead of the first calibration node overrides', async () => {
    const final = { ...mockNodes[6], include_final_result: true, content: [
      { content_id: 'f-rating', type: 'rating', name: '年度综合评级', content_slot: 'fill', items: [{ id: 'f-level', kind: 'rating', label: '综合评级' }] },
    ] }
    const calibration = { ...mockNodes[4], content: [], calibration_settings: { 'f-rating': { items: { 'f-level': { hideName: true, allowModify: false } } } } }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [final, calibration, mockNodes[8]],
      content_library: [],
      usage_summary: { cycle_count: 1 },
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const reconCard = wrapper.findAll('.stage-card').find(c => c.text().includes('结果复议处理'))
    await reconCard!.trigger('click')
    await flushPromises()
    const contents = wrapper.get('.recon-module--final .recon-module__contents')
    expect(contents.text()).toContain('年度综合评级')
    // 复议不继承校准节点的 hideName / allowModify。
    expect(contents.find('[data-content-item-id="f-level"] strong').exists()).toBe(true)
    wrapper.unmount()
  })
  it('persists reconsideration root/item overrides on its own node through switch, save and reopen', async () => {
    const summary = { content_id: 'shared-result', type: 'custom', name: '终评内容', description: '说明', content_slot: 'fill', items: [{ id: 'note', kind: 'fill', label: '终评说明', settings: { mode: 'fill', required: true } }] }
    const calibrationSettings = { 'shared-result': { settings: { hideDescription: false }, items: { note: { allowModify: true, hideName: false } } } }
    const nodes = [{ ...mockNodes[6], include_final_result: true, content: [summary] }, { ...mockNodes[4], calibration_settings: calibrationSettings }, { ...mockNodes[8], content: [], content_bindings: {} }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    let block = wrapper.getComponent(PerformanceConfiguredContentBlock)
    block.vm.$emit('update:root-settings', { hideDescription: true, allowMultiple: false })
    block.vm.$emit('update:item-settings', { note: { mode: 'fill', required: true, hideName: true, allowModify: false } })
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings').note.allowModify).toBe(true)
    await wrapper.findAll('.stage-card')[2].trigger('click')
    block = wrapper.getComponent(PerformanceConfiguredContentBlock)
    expect(block.props('rootSettings').hideDescription).toBe(true)
    expect(block.props('itemSettings').note).toMatchObject({ hideName: true, allowModify: false })
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[2].calibration_settings).toEqual({ 'shared-result': { settings: { hideDescription: true }, items: { note: { allowModify: false, hideName: true } } } })
    expect(saved.nodes[2].content).toEqual([])
    expect(saved.nodes[2].content_bindings).toEqual({})
    expect(saved.nodes[1].calibration_settings).toEqual(calibrationSettings)
    expect(saved.nodes[0].content).toEqual([summary])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings').note).toMatchObject({ hideName: true, allowModify: false })
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('rootSettings').hideDescription).toBe(true)
    wrapper.unmount()
  })

  it('persists reconsideration rating display and write overrides without rewriting the source rating', async () => {
    const rating = { content_id: 'result-rating', type: 'rating', name: '综合评级', content_slot: 'fill', items: [{ id: 'grade', kind: 'rating', label: '评级', settings: { required: true } }], options: [{ id: 'A', label: 'A' }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[6], include_final_result: true, content: [rating] }, { ...mockNodes[8], content: [] }] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    wrapper.getComponent(PerformanceConfiguredContentBlock).vm.$emit('update:item-settings', { grade: { mode: 'fill', required: true, hideName: true, allowModify: false, levelRulesEnabled: true } })
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].calibration_settings).toEqual({ 'result-rating': { items: { grade: { hideName: true, allowModify: false, levelRulesEnabled: true } } } })
    expect(saved.nodes[0].content![0].items[0].settings).toEqual({ required: true })
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings').grade).toMatchObject({ hideName: true, allowModify: false, levelRulesEnabled: true })
    wrapper.unmount()
  })

  it('keeps used-template reconsideration write switches locked while allowing display leaves', async () => {
    const summary = { content_id: 'result', type: 'custom', name: '结果', content_slot: 'fill', items: [{ id: 'note', kind: 'fill', label: '说明', settings: { mode: 'fill', required: true } }] }
    const settings = { result: { items: { note: { allowModify: false } } } }
    const usage_summary = { project_count: 1 }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[6], include_final_result: true, content: [summary] }, { ...mockNodes[8], calibration_settings: settings }], usage_summary } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, usage_summary } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    const block = wrapper.getComponent(PerformanceConfiguredContentBlock)
    block.vm.$emit('update:item-settings', { note: { mode: 'hidden', required: false, hideName: true, allowModify: true } })
    await wrapper.vm.$nextTick()
    expect(block.props('writeSettingsDisabled')).toBe(true)
    await wrapper.get('.recon-module--final .recon-module__head').trigger('click')
    expect((wrapper.get('.recon-result-settings__option input[type="checkbox"]').element as HTMLInputElement).disabled).toBe(true)
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[1].calibration_settings).toEqual({ result: { items: { note: { allowModify: false, hideName: true } } } })
    wrapper.unmount()
  })

  it('reconsideration final panel shows the result settings checkbox that hides the content chain when unchecked (REA)', async () => {
    const final = { ...mockNodes[6], include_final_result: true, content: [
      { content_id: 'f-summary', type: 'work_summary', name: '工作总结', content_slot: 'fill', items: [{ id: 'f-item', kind: 'fill', label: '重点工作', settings: { required: true } }] },
    ] }
    const recon = { ...mockNodes[8], show_result_and_modify: true }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [final, recon],
      content_library: [],
      usage_summary: { cycle_count: 0, project_count: 0 },
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const reconCard = wrapper.findAll('.stage-card').find(c => c.text().includes('结果复议处理'))
    await reconCard!.trigger('click')
    await flushPromises()
    // 点击「上级评估」final 表头 → 右侧出现「绩效结果设置」区块 + 勾选框（默认勾选）
    const finalHead = wrapper.get('.recon-module--final .recon-module__head')
    await finalHead.trigger('click')
    await flushPromises()
    expect(wrapper.get('.recon-result-settings__title').text()).toBe('绩效结果设置')
    const checkbox = wrapper.get('.recon-result-settings__option input[type="checkbox"]')
    expect((checkbox.element as HTMLInputElement).checked).toBe(true)
    // 内容链默认显示
    expect(wrapper.get('.recon-module--final .recon-module__contents').text()).toContain('工作总结')
    // 取消勾选 → 内容链隐藏只剩表头
    await checkbox.setValue(false)
    await flushPromises()
    expect(wrapper.find('.recon-module--final .recon-module__contents').exists()).toBe(false)
    expect(wrapper.get('.recon-module--final .recon-module__title').text()).toContain('评估')
    wrapper.unmount()
  })
  it('renders the three-column architecture and workflow-driven stage list in API order', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(wrapper.find('.stage-panel').exists()).toBe(true)
    expect(wrapper.find('.content-canvas').exists()).toBe(true)
    expect(wrapper.find('.content-tabs__divider').exists()).toBe(true)
    expect(wrapper.get('.text-normal__title').text()).toBe('内容设置')
    expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
    expect(wrapper.findAll('.stage-card')).toHaveLength(9)
    expect(wrapper.findAll('.stage-card__title').map((node) => node.text())).toEqual([
      '工作总结环节',
      '360°邀请环节',
      '360°确认环节',
      '评估型环节',
      '校准环节',
      '结果沟通',
      '评估型环节',
      '绩效结果查看环节',
      '结果复议处理',
    ])
  })

  it('uses the shared executor display labels for every workflow stage', async () => {
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [
      { ...mockNodes[0], node_id: 'reviewee', executor_label: '被评估人', executor_role_code: 'assessment.reviewee' },
      { ...mockNodes[6], node_id: 'manager', executor_label: '实线上级', executor_role_code: 'assessment.line_manager', executor_types: ['DIRECT_MANAGER', 'LEVEL_1_MANAGER'] },
      { ...mockNodes[5], node_id: 'dotted', executor_label: '虚线上级', executor_role_code: 'assessment.dotted_manager', executor_types: ['VIRTUAL_LINE_MANAGER'] },
      { ...mockNodes[4], node_id: 'calibration', executor_label: '在项目配置时指定', executor_role_code: 'assessment.calibrator' },
      { ...mockNodes[8], node_id: 'reconsideration', executor_label: 'HRBP、指定人员', executor_role_code: null },
    ] } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(wrapper.findAll('.stage-card__executor').map(item => item.text())).toEqual([
      '执行人：被评估人',
      '执行人：直属上级、隔 1 级上级',
      '执行人：虚线上级',
      '执行人：在项目配置时指定',
      '执行人：复议处理人',
    ])
    wrapper.unmount()
  })

  it('keeps the content tab bar outside the scroll container so it never scrolls away', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await flushPromises()
    const canvas = wrapper.get('.content-canvas')
    expect(canvas.element.children[0].classList.contains('content-tabs')).toBe(true)
    expect(canvas.element.children[1].classList.contains('content-canvas__body')).toBe(true)
    // tab 栏与内容区是兄弟节点，滚动条只长在内容区上
    expect(wrapper.find('.content-canvas__body .content-tabs').exists()).toBe(false)
    expect(wrapper.find('.content-canvas__body .content-pane').exists()).toBe(true)
    // 切换标签时内容区回顶（找一个有两个 tab 的环节）
    const stages = wrapper.findAll('.stage-card')
    for (const stage of stages) {
      await stage.trigger('click')
      await flushPromises()
      if (wrapper.findAll('.content-tab').length > 1) break
    }
    const body = wrapper.get('.content-canvas__body').element as HTMLElement
    body.scrollTop = 240
    await wrapper.findAll('.content-tab')[1].trigger('click')
    await flushPromises()
    expect(body.scrollTop).toBe(0)
    wrapper.unmount()
  })

  it('uses one stable content workspace frame across stages', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.get('.content-pane').classes()).toContain('performance-content-workspace')
    expect(workspaceSource).toContain('width:var(--performance-content-width)')
    expect(stageRendererSource).toContain('scrollbar-gutter: stable')
    wrapper.unmount()
  })

  it('derives calibration content from the final-result evaluation without edit actions', async () => {
    const finalContent = { content_id: 'final-content', content_slot: 'fill', type: 'work_summary', name: '终评内容', description: '', items: [{ id: 'final-item', label: '终评意见', hint: '' }] }
    const nodes = [
      { ...mockNodes[6], include_final_result: true, content: [finalContent] },
      { ...mockNodes[4], content: [], content_bindings: {} },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ nodes: payload.nodes, content_library: payload.content_library } as any))
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.find('.calibration-notice').text()).toBe('绩效校准人修改评估内容后会产生修改记录')
    expect(wrapper.find('.calibration-notice .prompt-notice__icon').exists()).toBe(true)
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评内容')
    expect(wrapper.find('.configured-content-footer').exists()).toBe(false)
    expect(wrapper.find('.configured-card-action-toolbar').exists()).toBe(false)
    expect(wrapper.find('.all-content-button').exists()).toBe(false)
    await (wrapper.vm as any).save()
    const savedNodes = update.mock.calls.at(-1)![1].nodes
    expect(savedNodes[1].content).toEqual([])
    wrapper.unmount()
  })

  it.each([['fill', true], ['fill', false], ['hidden', true], ['view', false]] as const)('loads final %s/required=%s into calibration without changing its source', async (mode, required) => {
    const source = { content_id: 'summary', content_slot: 'fill', type: 'work_summary', name: '终评总结', description: '', items: [
      { id: 'target', label: '继承题', hint: '', settings: { mode, required } },
      { id: 'visible', label: '保留题', hint: '', settings: { mode: 'fill', required: true } },
    ] }
    const final = { ...mockNodes[6], include_final_result: true, content: [source] }
    const calibration = { ...mockNodes[4], content: [], calibration_settings: { summary: { items: { target: { allowModify: false } } } } }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [final, calibration] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.get('[data-content-item-id="target"]').trigger('click')
    const selected = wrapper.findAll('.content-settings-detail input[type="radio"]').find(input => (input.element as HTMLInputElement).checked)!
    expect((selected.element as HTMLInputElement).value).toBe(mode)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(mode === 'fill')
    if (mode === 'fill') expect((wrapper.get('.work-summary-required-setting input').element as HTMLInputElement).checked).toBe(required)
    if (mode !== 'view') expect(wrapper.get('[data-content-item-id="target"]').classes()).toContain('content-renderer-item--readonly-surface')
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(mode !== 'fill')
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(false)
    await wrapper.get('.work-summary-allow-modify-setting input').setValue(true)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(JSON.stringify(saved)).not.toContain('readonlySurface')
    if (mode === 'fill') expect(wrapper.get('[data-content-item-id="target"]').classes()).not.toContain('content-renderer-item--readonly-surface')
    expect(saved.nodes[0].content).toEqual([source])
    expect(saved.nodes[1].content).toEqual([])
    expect(saved.nodes[1].calibration_settings).toEqual(mode === 'fill'
      ? { summary: { items: { target: { allowModify: true }, visible: { allowModify: true } } } }
      : { summary: { items: { target: { allowModify: false } } } })
    expect(saved.content_library?.find(content => content.content_id === 'summary')?.items[0].settings).toEqual({ mode, required })
    wrapper.unmount()
  })

  it('locks calibration modifications for a used template and leaves an empty source empty', async () => {
    const summary = { content_id: 'summary', type: 'work_summary', name: '总结', items: [{ id: 'item', label: '意见', hint: '' }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[6], include_final_result: true, content: [summary] }, mockNodes[4]], usage_summary: { cycle_count: 1 } } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.get('[data-content-item-id="item"]').trigger('click')
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.getComponent({ name: 'UiSortableList' }).props('disabled')).toBe(true)
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [mockNodes[4]] } as any)
    const empty = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await empty.get('.stage-card').trigger('click')
    await empty.get('.content-tab').trigger('click')
    expect(empty.findComponent(PerformanceConfiguredContentBlock).exists()).toBe(false)
    empty.unmount()
  })

  it('isolates calibration overrides by node/content/item across tab, refresh, save and reopen', async () => {
    let resolveRatings!: (value: any[]) => void
    vi.mocked(performanceReviewQuestionApi.list).mockImplementation(() => new Promise(resolve => { resolveRatings = resolve }))
    const source = (id: string) => ({ content_id: id, content_slot: 'fill', type: 'work_summary', name: id, description: '', items: [{ id: 'same-item', label: '同名题', hint: '', settings: { mode: 'fill', required: false } }] })
    const sources = [source('a'), source('b')]
    const nodes = [{ ...mockNodes[6], include_final_result: true, content_bindings: { fill: ['a', 'b'] } }, { ...mockNodes[4], node_id: 'cal-a', content: [] }, { ...mockNodes[4], node_id: 'cal-b', content: [] }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, content_library: sources } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const select = async (block = 0) => { await wrapper.findAllComponents(PerformanceConfiguredContentBlock)[block].get('[data-content-item-id="same-item"]').trigger('click') }
    const checked = () => (wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await select()
    expect(checked()).toBe(true)
    await wrapper.get('.work-summary-allow-modify-setting input').setValue(false)
    await select(1)
    expect(checked()).toBe(true)
    await wrapper.get('.content-tab').trigger('click')
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock)).toHaveLength(2)
    await select()
    expect(checked()).toBe(false)
    resolveRatings([])
    await flushPromises()
    await select()
    expect(checked()).toBe(false)
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await select()
    expect(checked()).toBe(true)
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await select()
    expect(checked()).toBe(false)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].calibration_settings).toEqual({ a: { items: { 'same-item': { allowModify: false } } } })
    expect(saved.nodes[2].calibration_settings).toBeUndefined()
    expect(saved.nodes[1].content).toEqual([])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    vi.mocked(performanceReviewQuestionApi.list).mockResolvedValue([])
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await select()
    expect(checked()).toBe(false)
    await wrapper.findAll('.stage-card')[0].trigger('click')
    wrapper.findAllComponents(PerformanceConfiguredContentBlock)[0].vm.$emit('update:item-settings', { 'same-item': { mode: 'view', required: true } })
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await select()
    expect((wrapper.get('.content-settings-detail input[value="view"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(false)
    expect(checked()).toBe(false)
    wrapper.unmount()
  })

  it.each([true, false])('matches final display with hidden descriptions=%s without opening other calibration settings', async hideDescription => {
    const sources = [
      { content_id: 'summary', type: 'work_summary', name: '总结', description: '总结描述', settings: { hideDescription, allowMultiple: true }, items: [
        { id: 'summary-fill', label: '选填总结', hint: '', settings: { mode: 'fill', required: false } },
        { id: 'summary-view', label: '查看总结', hint: '', settings: { mode: 'view', required: true } },
      ] },
      { content_id: 'text', type: 'custom', name: '文本', description: '文本描述', settings: { hideDescription }, items: [
        { id: 'text-hidden', label: '隐藏题', hint: '', settings: { mode: 'hidden', required: true, hideName: true } },
        { id: 'text-view', label: '查看题', hint: '', settings: { mode: 'view', required: true, hideName: true } },
        { id: 'text-fill', label: '填写题', hint: '', settings: { mode: 'fill', required: true, hideName: true } },
      ] },
      { content_id: 'rating', type: 'rating', name: '评级', description: '评级描述', settings: { hideDescription }, ratingOptionId: 'rating-item', options: [{ id: 'A', label: 'A' }], items: [
        { id: 'rating-item', kind: 'rating', label: '选填评级', hint: '', settings: { mode: 'fill', required: false, hideName: true } },
        { id: 'rating-fill', kind: 'fill', label: '评级内查看文本', hint: '', settings: { mode: 'view', required: false } },
      ] },
      { content_id: 'tag', type: 'custom', questionType: 'tag', name: '标签', description: '标签描述', settings: { hideDescription }, items: [
        { id: 'tag-fill', label: '隐藏名称描述', hint: '标签填写说明', questionType: 'tag', options: [{ id: 'a', label: '协作' }], settings: { mode: 'fill', required: true, hideName: true, hideDescription: true } },
        { id: 'tag-view', label: '查看标签', hint: '', questionType: 'tag', options: [{ id: 'b', label: '创新' }], settings: { mode: 'view', required: false } },
      ] },
    ].map(content => ({ ...content, content_slot: 'fill' }))
    const nodes = [{ ...mockNodes[6], include_final_result: true, content: sources }, { ...mockNodes[4], content: [] }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const appearance = () => wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => ({
      description: block.find('.configured-content-card__description').exists() ? block.get('.configured-content-card__description').text() : '',
      allowsMultiple: block.find('.configured-content-card__add-item').exists(),
      items: block.findAll('[data-content-item-id]').map(item => ({
        id: item.attributes('data-content-item-id'),
        state: item.classes().filter(name => ['content-renderer-item--hidden', 'content-renderer-item--view', 'content-renderer-item--name-hidden', 'content-renderer-rating--name-hidden'].includes(name)),
        required: item.find('.content-renderer-rating__header i,.performance-assessment-rich-text-field__label i,.template-field-label em').exists(),
        tagLabel: item.find('.template-field-label').exists(),
        tagDescription: item.find('.template-field-description').exists(),
        readonly: item.find('.content-renderer-view-preview').exists(),
      })),
    }))
    await wrapper.findAll('.stage-card')[0].trigger('click')
    const expected = appearance()
    expect(expected[0].allowsMultiple).toBe(true)
    expect(expected[0].description).toBe(hideDescription ? '' : '总结描述')
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(appearance()).toEqual(expected)
    const blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    for (const block of blocks) {
      await block.get('.configured-content-card__row').trigger('click')
      expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    }
    for (const block of blocks.slice(1)) {
      const targetId = block.props('content').content_id === 'text' ? 'text-fill' : block.props('content').content_id === 'rating' ? 'rating-item' : block.props('content').content_id === 'tag' ? 'tag-fill' : ''
      await block.get(targetId ? `[data-content-item-id="${targetId}"]` : '[data-content-item-id]').trigger('click')
      expect(wrapper.find('.content-settings-detail--item').exists()).toBe(true)
      expect(wrapper.get('.content-settings-detail--item').text()).toContain('允许修改')
      await wrapper.get('.work-summary-allow-modify-setting input').setValue(false)
    }
    await blocks[0].get('[data-content-item-id="summary-fill"]').trigger('click')
    await wrapper.get('.work-summary-allow-modify-setting input').setValue(false)
    await wrapper.get('.content-tab').trigger('click')
    expect(appearance()).toEqual(expected)
    await (wrapper.vm as any).save()
    await flushPromises()
    expect(appearance()).toEqual(expected)
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].content).toEqual([])
    expect(saved.nodes[1].calibration_settings?.summary.items?.['summary-fill'].allowModify).toBe(false)
    for (const contentId of ['text', 'rating', 'tag']) expect(saved.nodes[1].calibration_settings?.[contentId]?.items?.[contentId === 'text' ? 'text-fill' : contentId === 'rating' ? 'rating-item' : 'tag-fill']?.allowModify).toBe(false)
    expect(saved.nodes[0].content?.[1].items[1].settings?.mode).toBe('view')
    expect(saved.nodes[0].content?.[3].items[1].settings?.mode).toBe('view')
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[1].trigger('click')
    expect(reopened.findAll('.content-renderer-item--view')).toHaveLength(4)
    expect(reopened.find('.configured-content-card__add-item').exists()).toBe(true)
    reopened.unmount()
  })

  it.each(['inline', 'binding'])('keeps all-hidden %s final content in calibration without widening result-view selection', async sourceForm => {
    const hidden = (id: string, type = 'work_summary', questionType = 'text') => ({ content_id: id, type, name: id, description: '', content_slot: 'fill', items: [
      { id: 'hidden', kind: type === 'rating' ? 'rating' : 'fill', label: '隐藏题', hint: '', questionType, options: [{ id: 'a', label: '协作' }], settings: { mode: 'hidden', required: false } },
    ] })
    const sources = [hidden('summary'), hidden('rating', 'rating'), hidden('text', 'custom'), hidden('tag', 'custom', 'tag')]
    const visible = { ...hidden('visible'), items: [{ id: 'visible', kind: 'fill', label: '可见题', hint: '', settings: { mode: 'fill', required: true } }] }
    const prompt = { title: '提示', content: '说明', color: '#3370ff', scope: 'all' }
    const excluded = [
      { content_id: 'prompt', type: 'prompt', name: '提示', description: '', content_slot: 'fill', items: [], prompt },
      { content_id: 'prompt-only', type: 'work_summary', name: '纯提示块', description: '', content_slot: 'fill', items: [{ id: 'inline', kind: 'prompt', label: '', hint: '', prompt }] },
      { content_id: 'reference', type: 'reference', name: '参考', description: '', content_slot: 'fill', items: [] },
    ]
    const library = [...sources, visible, ...excluded]
    const final = { ...mockNodes[6], include_final_result: true, ...(sourceForm === 'inline' ? { content: library } : { content_bindings: { fill: library.map(content => content.content_id) } }) }
    const nodes = [final, { ...mockNodes[4], content: [], calibration_settings: { summary: { items: { hidden: { allowModify: false } } } } }, { ...mockNodes[7], content: [] }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, content_library: library } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').content_id)).toEqual(['summary', 'rating', 'text', 'tag', 'visible', 'prompt', 'prompt-only'])
    expect(wrapper.findAll('.content-renderer-item--hidden')).toHaveLength(4)
    const selectHidden = async () => { await wrapper.findAllComponents(PerformanceConfiguredContentBlock)[0].get('[data-content-item-id="hidden"]').trigger('click') }
    await selectHidden()
    expect((wrapper.get('.content-settings-detail input[value="hidden"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(false)
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).disabled).toBe(true)
    wrapper.findAllComponents({ name: 'PerformanceCheckbox' }).find(checkbox => checkbox.props('label') === '允许修改')!.vm.$emit('update:modelValue', true)
    await wrapper.vm.$nextTick()
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(false)
    await wrapper.get('.content-tab').trigger('click')
    await selectHidden()
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(false)
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('selectableContentIds')).toEqual(['visible'])
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].content).toEqual([])
    expect(saved.nodes[1].calibration_settings?.summary.items?.hidden.allowModify).toBe(false)
    expect(saved.nodes[0].content!.find(content => content.content_id === 'summary')!.items[0].settings).toMatchObject({ mode: 'hidden', required: false })
    expect(saved.nodes[0].content!.find(content => content.content_id === 'summary')!.items[0].settings).not.toHaveProperty('allowModify')
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAll('.content-renderer-item--hidden')).toHaveLength(4)
    await selectHidden()
    expect((wrapper.get('.content-settings-detail input[value="hidden"]').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.get('.work-summary-allow-modify-setting input').element as HTMLInputElement).checked).toBe(false)
    wrapper.unmount()
  })

  it('persists calibration display settings and rating rule settings through the shared item panel', async () => {
    const text = { content_id: 'text', content_slot: 'fill', type: 'custom', name: '文本', description: '', items: [{ id: 'text-item', kind: 'fill', questionType: 'text', label: '文本题', hint: '', settings: { mode: 'fill', required: true, hideName: false } }] }
    const tag = { content_id: 'tag', content_slot: 'fill', type: 'custom', questionType: 'tag', name: '标签', description: '', items: [{ id: 'tag-item', kind: 'fill', questionType: 'tag', label: '标签题', hint: '标签描述', options: [{ id: 'a', label: '协作' }], settings: { mode: 'fill', required: true, hideName: false, hideDescription: false } }] }
    const rating = { content_id: 'rating', content_slot: 'fill', type: 'rating', name: '评级', description: '', options: [{ id: 'a', label: 'A' }], items: [{ id: 'rating-item', kind: 'rating', label: '评级题', hint: '', settings: { mode: 'fill', required: true, hideName: false, levelRulesEnabled: false } }] }
    const final = { ...mockNodes[6], include_final_result: true, content: [text, tag, rating] }
    const calibration = { ...mockNodes[4], content: [] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [final, calibration] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    const blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    await blocks[0].get('[data-content-item-id="text-item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    expect(wrapper.get('[data-content-item-id="text-item"]').classes()).toContain('content-renderer-item--name-hidden')
    await blocks[1].get('[data-content-item-id="tag-item"]').trigger('click')
    const tagCheckboxes = wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')
    await tagCheckboxes[1].setValue(true)
    expect(wrapper.find('[data-content-item-id="tag-item"] .template-field-description').exists()).toBe(false)
    await blocks[2].get('[data-content-item-id="rating-item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    wrapper.getComponent(UiSwitch).vm.$emit('update:modelValue', true)
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].calibration_settings).toMatchObject({
      text: { items: { 'text-item': { allowModify: true, hideName: true } } },
      tag: { items: { 'tag-item': { allowModify: true, hideName: false, hideDescription: true } } },
      rating: { items: { 'rating-item': { allowModify: true, levelRulesEnabled: true } } },
    })
    expect(JSON.stringify(saved)).not.toContain('readonlySurface')
    expect(saved.nodes[0].content?.[0].items[0].settings).toEqual(text.items[0].settings)
    expect(saved.nodes[0].content?.[1].items[0].settings).toEqual(tag.items[0].settings)
    expect(saved.nodes[0].content?.[2].items[0].settings).toEqual(rating.items[0].settings)
    wrapper.unmount()
  })

  it('persists calibration root hide-description settings independently for all content types', async () => {
    const contents = [
      { content_id: 'summary', content_slot: 'fill', type: 'work_summary', name: '总结', description: '总结描述', items: [{ id: 'summary-item', kind: 'fill', label: '总结题', hint: '' }] },
      { content_id: 'text', content_slot: 'fill', type: 'custom', name: '文本', description: '文本描述', items: [{ id: 'text-item', kind: 'fill', questionType: 'text', label: '文本题', hint: '' }] },
      { content_id: 'tag', content_slot: 'fill', type: 'custom', questionType: 'tag', name: '标签', description: '标签描述', items: [{ id: 'tag-item', kind: 'fill', questionType: 'tag', label: '标签题', hint: '', options: [{ id: 'a', label: '协作' }] }] },
      { content_id: 'rating', content_slot: 'fill', type: 'rating', name: '评级', description: '评级描述', options: [{ id: 'a', label: 'A' }], items: [{ id: 'rating-item', kind: 'rating', label: '评级题', hint: '' }] },
    ]
    const final = { ...mockNodes[6], include_final_result: true, content: contents }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [final, { ...mockNodes[4], content: [] }] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    const blocks = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    for (const block of blocks) {
      await block.get('.configured-content-card__row').trigger('click')
      await wrapper.get('.content-settings-detail--root input').setValue(true)
      expect(block.find('.configured-content-card__description').exists()).toBe(false)
    }
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    for (const content of contents) expect(saved.nodes[1].calibration_settings?.[content.content_id]?.settings).toEqual({ hideDescription: true })
    expect(saved.nodes[0].content?.map(content => content.description)).toEqual(contents.map(content => content.description))
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[1].trigger('click')
    expect(reopened.findAll('.configured-content-card__description')).toHaveLength(0)
    reopened.unmount()
  })

  it('exposes page-name selection in calibration after switching from a fill stage', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.get('.template-section__heading').trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(true)
    await wrapper.findAll('.stage-card')[4].trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(false)
    expect(wrapper.get('.template-section__heading').attributes('role')).toBe('button')
    expect(wrapper.get('.template-section__title').text()).toBe('校准环节')
    await wrapper.get('.template-section__heading').trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(true)
    wrapper.unmount()
  })

  it('selects the first workflow stage on load without selecting a content item', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(wrapper.findAll('.stage-card.selected')).toHaveLength(1)
    expect(wrapper.findAll('.stage-card')[0].classes()).toContain('selected')
    expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
    expect(wrapper.get('.template-section__title').text()).toBe('工作总结环节')
    expect(wrapper.findAll('.template-operate__button').map((button) => button.text())).toEqual(['添加内容', '添加提示'])
    wrapper.unmount()
  })

  it('opens all assessment content with the shared drawer and keeps the normal add-content title', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()

    const allContentButton = wrapper.get('.all-content-button')
    expect(allContentButton.get('svg').attributes('data-icon')).toBe('ArrangeOutlined')
    expect(allContentButton.get('svg').attributes('width')).toBe('14')
    expect(allContentButton.get('svg').attributes('height')).toBe('14')
    expect(allContentButton.findAll('path').map(path => path.attributes('d'))).toEqual([
      'M2.467 11.5a1 1 0 0 1 1.366-.366L12 15.846l8.167-4.712a1 1 0 0 1 1 1.732l-8.534 4.923a1.267 1.267 0 0 1-1.266 0l-8.534-4.923a1 1 0 0 1-.366-1.366Z',
      'M2.453 16.193a1 1 0 0 1 1.354-.407L12 20.198l8.192-4.412a1 1 0 1 1 .949 1.761l-8.54 4.599a1.267 1.267 0 0 1-1.202 0l-8.54-4.599a1 1 0 0 1-.406-1.354ZM12 4.267l5.942 3.169L12 11 6.058 7.436 12 4.266Zm.502-2a1.067 1.067 0 0 0-1.004 0L2.83 6.89a.533.533 0 0 0-.023.928l8.643 5.186c.338.203.76.203 1.098 0l8.643-5.186a.533.533 0 0 0-.023-.928l-8.667-4.622Z',
    ])
    await allContentButton.trigger('click')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('title')).toBe('全部评估内容')
    expect(document.body.querySelector('.performance-drawer__header h2')?.textContent).toBe('全部评估内容')

    ;(document.body.querySelector('.performance-drawer__close') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.find('.template-operate__button').trigger('click')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('title')).toBe('选择评估内容')
    expect(document.body.querySelector('.performance-drawer__header h2')?.textContent).toBe('选择评估内容')
  })

  it('derives the middle tabs from the selected workflow node and moves the active ink', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAll('.content-tab').map((tab) => tab.text())).toEqual(['配置填写内容', '配置参考内容'])
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.findAll('.content-tab')[1].classes()).toContain('content-tab--active')
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.findAll('.content-tab').map((tab) => tab.text())).toEqual(['配置填写内容'])
    expect(wrapper.get('.content-tab').classes()).toContain('content-tab--active')
  })

  it('opens shared content layers and restricts result-view selection by source instead of type', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()

    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.findAll('.template-operate__button')[0].trigger('click')
    expect(document.body.querySelector('.performance-drawer__header h2')?.textContent).toBe('选择评估内容')
    ;(document.body.querySelector('.performance-drawer__close') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()

    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAll('.template-operate__button').map(button => button.text())).toEqual(['添加提示'])
    expect(wrapper.findAll('.template-operate__item')).toHaveLength(1)
    await wrapper.get('.template-operate__button').trigger('click')
    expect(wrapper.getComponent(PerformancePromptModal).props('open')).toBe(true)
    expect(document.body.querySelector('[role="dialog"]')?.textContent).toContain('添加提示')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('open')).toBe(false)
    ;([...document.body.querySelectorAll('.prompt-modal__footer button')].find(button => button.textContent === '取消') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.getComponent(PerformancePromptModal).props('open')).toBe(false)

    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.findAll('.template-operate__button')[0].trigger('click')
    expect(document.body.querySelector('.performance-drawer__header h2')?.textContent).toBe('选择评估内容')
    expect(Array.from(document.body.querySelectorAll('.create-menu [role="menuitem"]')).map((node) => node.textContent)).toEqual([])
    ;(document.body.querySelector('.create-button') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(Array.from(document.body.querySelectorAll('.create-menu [role="menuitem"]')).map((node) => node.textContent)).toEqual(['工作总结', '评分评级', '自定义'])
    ;(document.body.querySelector('.performance-drawer__close') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[7].trigger('click')
    await wrapper.findAll('.template-operate__button')[0].trigger('click')
    expect(document.body.querySelector('.create-button')).not.toBeNull()
    expect(document.body.querySelector('.created-item__edit')).toBeNull()
    expect(document.body.textContent).not.toContain('仅可选择终评环节执行人「未配置」填写的内容')
    expect(wrapper.findComponent(PerformanceAssessmentContentLayers).props('selectableContentIds')).toEqual([])
  })

  it('reuses the same 360 content component for invitation and confirmation previews', async () => {
    expect(contentSettingsSource).toContain("import PerformanceReviewer360Content from '@/components/performance/PerformanceReviewer360Content.vue'")
    expect(reviewer360ContentSource).toContain('pointer-events:none')
    expect(contentSettingsSource).not.toContain('.reviewer-360-content__table{')
    expect(contentSettingsSource).toContain('<PerformanceReviewer360Content')
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAllComponents(PerformanceReviewer360Content)).toHaveLength(1)
    expect(wrapper.getComponent(PerformanceReviewer360Content).props('pageTitle')).toBe('360°邀请环节')
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.findAllComponents(PerformanceReviewer360Content)).toHaveLength(1)
    expect(wrapper.getComponent(PerformanceReviewer360Content).props('pageTitle')).toBe('360°确认环节')
    expect(wrapper.find('.reviewer-360-content__actions').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows the updated empty settings copy after selecting either 360 preview root', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    for (const stageIndex of [1, 2]) {
      await wrapper.findAll('.stage-card')[stageIndex].trigger('click')
      expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
      await wrapper.get('.reviewer-360-content__body').trigger('click')
      expect(wrapper.get('.text-normal__body').text()).toBe('暂无可配置内容')
      await wrapper.get('.template-section__heading').trigger('click')
      expect(wrapper.find('.text-normal__body').exists()).toBe(false)
      expect(wrapper.get('.page-name-settings').text()).toContain('页面名称')
      expect(wrapper.get('.reviewer-360-content__body').classes()).not.toContain('is-selected')
      await wrapper.get('.reviewer-360-content__body').trigger('click')
      await wrapper.findAll('.content-tab')[1].trigger('click')
      expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
      expect(wrapper.findComponent(PerformanceReviewer360Content).exists()).toBe(false)
    }
    wrapper.unmount()
  })

  it.each([1, 2])('renders the captured non-interactive 360 preview in fill tab for stage %s', async (stageIndex) => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[stageIndex].trigger('click')
    const preview = wrapper.get('.reviewer-360-content')
    expect(preview.get('.template-section__title').text()).toBe(mockNodes[stageIndex].name)
    expect(wrapper.get('.template-section__heading').classes()).not.toContain('is-selected')
    expect(wrapper.get('.reviewer-360-content__body').classes()).not.toContain('is-selected')
    await wrapper.get('.template-section__heading').trigger('click')
    expect(wrapper.get('.template-section__heading').classes()).toContain('is-selected')
    expect(wrapper.get('.page-name-settings').text()).toContain('页面名称')
    expect(wrapper.get('.reviewer-360-content__body').classes()).not.toContain('is-selected')
    await wrapper.get('.reviewer-360-content__body').trigger('click')
    expect(wrapper.get('.template-section__heading').classes()).not.toContain('is-selected')
    expect(wrapper.get('.reviewer-360-content__body').classes()).toContain('is-selected')
    expect(preview.get('.reviewer-360-content__intro').text()).toBe('通过「搜索」添加 360° 评估人除系统默认邀请外，建议至少邀请 5 人。上级和 HRBP 也可继续补充邀请 360° 评估人。')
    expect(preview.get('.reviewer-360-content__search').text()).toBe('搜索成员')
    expect(preview.get('.reviewer-360-content__list-title').text()).toBe('已邀请列表：当前共 0 人')
    expect(preview.findAll('.segment').map(item => [item.text(), (item.get('input[type="radio"]').element as HTMLInputElement).checked])).toEqual([['按关系', true], ['按邀请人', false]])
    expect(preview.findAll('tr').map(row => row.findAll('td').map(cell => cell.text()))).toEqual([
      ['不同上级同事', '暂无人员'], ['相同上级同事', '暂无人员'],
    ])
    expect(preview.findAll('input:not(:disabled), textarea, select')).toHaveLength(0)
    expect(preview.get('[tabindex="0"]').attributes('aria-label')).toBe('选择页面标题')
    expect(preview.findAll('button')).toHaveLength(1)
    expect(preview.get('button').text()).toBe('添加提示')
    await preview.get('button').trigger('click')
    expect(wrapper.getComponent(PerformancePromptModal).props('open')).toBe(true)
    wrapper.getComponent(PerformancePromptModal).vm.$emit('update:open', false)
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    expect(update.mock.calls[0][1].nodes.find(node => node.node_id === mockNodes[stageIndex].node_id)?.content).toEqual([])
    expect(update.mock.calls[0][1].content_library).toEqual([])
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.reviewer-360-content').exists()).toBe(false)
    expect(wrapper.get('.reference-entry-bar button').text()).toBe('选择参考内容')
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.find('.reviewer-360-content').exists()).toBe(true)
    expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
    await wrapper.findAll('.stage-card')[3].trigger('click')
    expect(wrapper.find('.reviewer-360-content').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([[1, false], [1, true], [2, false], [2, true]])('reuses the prompt dialog for 360 fill stage %s with existing content: %s', async (stageIndex, hasContent) => {
    const content = { content_id: 'legacy-invite', content_slot: 'fill', type: 'custom', name: '已有邀请内容', description: '', items: [] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[stageIndex], content: hasContent ? [content] : [] }, mockNodes[stageIndex === 1 ? 2 : 1], mockNodes[3]],
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.findAll('.template-operate__button').map(button => button.text())).toEqual(['添加提示'])
    expect(wrapper.findAll('.template-operate__item')).toHaveLength(1)
    expect(wrapper.find('.configured-content-footer').exists()).toBe(hasContent)
    if (hasContent) expect(wrapper.get('.configured-content-panel').text()).toContain('已有邀请内容')

    await wrapper.get('.template-operate__button').trigger('click')
    const prompt = wrapper.getComponent(PerformancePromptModal)
    expect(prompt.props('open')).toBe(true)
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('open')).toBe(false)
    const confirm = document.body.querySelector('.prompt-modal__footer button') as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    const textarea = document.body.querySelector('.prompt-modal__body textarea') as HTMLTextAreaElement
    textarea.value = '请邀请熟悉你工作表现的同事'
    textarea.dispatchEvent(new Event('input', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(confirm.disabled).toBe(false)
    confirm.click()
    await wrapper.vm.$nextTick()
    expect(prompt.emitted('save')?.[0][0]).toEqual(expect.objectContaining({ content: '请邀请熟悉你工作表现的同事' }))
    expect(prompt.props('open')).toBe(false)

    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.get('.reference-entry-bar button').text()).toBe('选择参考内容')
    await wrapper.get('.reference-entry-bar button').trigger('click')
    expect(document.body.querySelector('.performance-drawer__panel')).not.toBeNull()
    ;(document.body.querySelector('.reference-drawer__footer button') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAll('.template-operate__button').map(button => button.text())).toEqual(['添加提示'])
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.findAll('.template-operate__button').map(button => button.text())).toEqual(['添加内容', '添加提示'])
    wrapper.unmount()
  })

  it('reuses the configured item selection component for reviewer 360 confirmation without selecting its stage heading', async () => {
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[2], content: [{ content_id: 'confirm-content', content_slot: 'fill', type: 'custom', name: '确认内容', description: '', items: [{ id: 'confirm-item', label: '确认问题', hint: '' }] }] }],
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    expect(wrapper.get('.template-section__title').text()).toBe('360°确认环节')
    expect(wrapper.findAll('[data-content-item-id="confirm-item"]').length).toBe(1)
    await wrapper.get('.reviewer-360-content__body').trigger('click')
    expect(wrapper.get('.text-normal__body').text()).toBe('暂无可配置内容')
    await wrapper.get('[data-content-item-id="confirm-item"]').trigger('click')
    expect(wrapper.get('.text-normal__body').text()).toBe('暂未选择内容')
    expect(wrapper.get('.reviewer-360-content__body').classes()).not.toContain('is-selected')
    expect(wrapper.get('[data-content-item-id="confirm-item"]').classes()).toContain('is-selected')
    expect(wrapper.get('.configured-content-card').classes()).not.toContain('is-selected')
    expect(wrapper.get('.template-section__heading').classes()).not.toContain('is-selected')
  })

  it('renders the captured result section and keeps non-final contents visible but disabled', async () => {
    const finalContent = { content_id: 'final-content', content_slot: 'fill', type: 'work_summary', name: '终评意见', description: '', items: [{ id: 'final-item', label: '意见', hint: '' }] }
    const otherContent = { ...finalContent, content_id: 'other-content', name: '自评意见' }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[6], include_final_result: true, executor_label: '实线上级', executor_types: ['DIRECT_MANAGER'], content: [finalContent] }, mockNodes[7]],
      content_library: [otherContent, finalContent],
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(wrapper.find('.result-view-section').exists()).toBe(false)
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.content-tab').map(tab => tab.text())).toEqual(['配置查看内容'])
    expect(wrapper.get('.result-view-section h2').text()).toBe('绩效结果')
    expect(wrapper.get('.result-view-section__empty').text()).toBe('此区域应添加终评环节执行人「直属上级」填写的内容')
    expect(wrapper.get('.result-view-section__content').attributes('aria-label')).toBe('选择页面标题')
    expect(wrapper.get('.result-view-section__overlay').classes()).not.toContain('is-selected')
    await wrapper.get('.result-view-section__content').trigger('click')
    expect(wrapper.get('.result-view-section__overlay').classes()).toContain('is-selected')
    expect(wrapper.get('.page-name-settings').text()).toContain('页面名称')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('绩效结果')
    await wrapper.get('.template-operate__button').trigger('click')
    await flushPromises()
    const layer = wrapper.getComponent(PerformanceAssessmentContentLayers)
    expect(layer.props('open')).toBe(true)
    expect(layer.props('availableContents')).toHaveLength(2)
    const rows = [...document.body.querySelectorAll('.created-item')]
    expect(rows).toHaveLength(2)
    expect(document.body.querySelector('.content-selection-restriction')).toBeNull()
    expect(document.body.querySelector('.create-button')).not.toBeNull()
    expect(document.body.querySelector('.created-item__edit')).not.toBeNull()
    expect((rows.find(row => row.textContent?.includes('自评意见'))?.querySelector('input') as HTMLInputElement).disabled).toBe(true)
    const allowed = rows.find(row => row.textContent?.includes('终评意见'))?.querySelector('input') as HTMLInputElement
    expect(allowed.disabled).toBe(false)
    allowed.click()
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.drawer-footer .button--primary') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评意见')
    expect(wrapper.find('.result-view-section__empty').exists()).toBe(false)
    await wrapper.get('[data-content-item-id="final-item"]').trigger('click')
    expect(wrapper.get('.result-view-section__overlay').classes()).not.toContain('is-selected')
    expect(wrapper.get('[data-content-item-id="final-item"]').classes()).toContain('is-selected')
  })

  it.each(['inline', 'binding'])('selects same-identity communication %s content, preserves source settings and reopens without widening calibration', async sourceForm => {
    const content = { content_id: 'communication', type: 'custom', name: '沟通意见', description: '沟通描述', content_slot: 'fill', settings: { hideDescription: true }, items: [
      { id: 'visible', kind: 'fill', label: '沟通题', hint: '说明', settings: { mode: 'fill', required: false, hideName: true, hideDescription: true } },
      { id: 'hidden', kind: 'fill', label: '隐藏题', settings: { mode: 'hidden', required: false } },
    ] }
    const final = { ...mockNodes[6], include_final_result: true, executor_types: ['DIRECT_MANAGER', 'LEVEL_1_MANAGER'], content: [{ ...content, content_id: 'final', name: '终评意见' }] }
    const communication = { ...mockNodes[5], executor_label: '不同显示名称', executor_types: ['LEVEL_1_MANAGER', 'DIRECT_MANAGER'], ...(sourceForm === 'inline' ? { content: [content] } : { content_bindings: { fill: ['communication'] } }) }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [final, communication, mockNodes[7], mockNodes[4], mockNodes[8]], content_library: [sourceForm === 'inline' ? { ...content, settings: {}, items: content.items.map(item => ({ ...item, settings: {} })) } : content] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await wrapper.get('[aria-label="添加终评内容"]').trigger('click')
    const layer = wrapper.getComponent(PerformanceAssessmentContentLayers)
    expect(layer.props('selectableContentIds')).toEqual(['final', 'communication'])
    const candidate = layer.props('availableContents')!.find((item: any) => item.content_id === 'communication')!
    expect(candidate.settings).toEqual(content.settings)
    expect(candidate.items.map((item: any) => item.settings)).toEqual(content.items.map(item => item.settings))
    const row = [...document.body.querySelectorAll('.created-item')].find(item => item.textContent?.includes('沟通意见'))!
    const checkbox = row.querySelector('input') as HTMLInputElement
    expect(checkbox.disabled).toBe(false)
    checkbox.click()
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.drawer-footer .button--primary') as HTMLButtonElement).click()
    await flushPromises()
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('rootSettings').hideDescription).toBe(true)
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings').visible).toMatchObject({ required: false, hideName: true, hideDescription: true })
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[2].content_bindings?.view).toEqual(['communication'])
    expect(saved.nodes[2].content!.find(item => item.content_slot === 'view')!.items[1].settings?.mode).toBe('hidden')
    expect(saved.nodes[1].content![0].items[0].settings).toEqual(content.items[0].settings)
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('content').content_id).toBe('communication')
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('rootSettings').hideDescription).toBe(true)
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings').visible).toMatchObject({ required: false, hideName: true, hideDescription: true })
    for (const index of [3, 4]) {
      await wrapper.findAll('.stage-card')[index].trigger('click')
      expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock).map(block => block.props('content').content_id)).toEqual(['final'])
    }
    wrapper.unmount()
  })

  it.each([
    ['assessment.line_manager', ['DIRECT_MANAGER']],
    ['assessment.line_manager', ['LEVEL_1_MANAGER', 'LEVEL_2_MANAGER']],
    ['assessment.dotted_manager', ['DIRECT_MANAGER', 'LEVEL_1_MANAGER']],
    [null, ['DIRECT_MANAGER', 'LEVEL_1_MANAGER']],
  ])('rejects communication identity mismatch role=%s types=%j despite matching display names', async (role, types) => {
    const content = { content_id: 'other', type: 'custom', name: '不匹配意见', items: [{ id: 'item', label: '意见' }] }
    const nodes = [{ ...mockNodes[6], include_final_result: true, executor_types: ['DIRECT_MANAGER', 'LEVEL_1_MANAGER'] }, { ...mockNodes[5], executor_role_code: role, executor_types: types, content: [content] }, mockNodes[7]]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    const layer = wrapper.getComponent(PerformanceAssessmentContentLayers)
    expect(layer.props('selectableContentIds')).toEqual([])
    layer.vm.$emit('confirm', [content])
    await wrapper.vm.$nextTick()
    expect(wrapper.findComponent(PerformanceConfiguredContentBlock).exists()).toBe(false)
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[2].content_bindings?.view).toEqual([])
    wrapper.unmount()
  })

  it.each([0, 2])('does not enable matching communication contents with %s final-result nodes', async finalCount => {
    const content = { content_id: 'communication', type: 'custom', name: '沟通意见', items: [{ id: 'item', label: '意见' }] }
    const nodes = [...Array.from({ length: finalCount }, (_, index) => ({ ...mockNodes[6], node_id: `final-${index}`, include_final_result: true, executor_types: ['DIRECT_MANAGER'] })), { ...mockNodes[5], executor_types: ['DIRECT_MANAGER'], content: [content] }, mockNodes[7]]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card').at(-1)!.trigger('click')
    const layer = wrapper.getComponent(PerformanceAssessmentContentLayers)
    expect(layer.props('selectableContentIds')).toEqual([])
    layer.vm.$emit('confirm', [content])
    await wrapper.vm.$nextTick()
    expect(wrapper.findComponent(PerformanceConfiguredContentBlock).exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps matching communication prompts, references, prompt-only and all-hidden blocks unselectable', async () => {
    const content = { content_id: 'hidden', type: 'custom', name: '隐藏内容', items: [{ id: 'item', label: '隐藏题', settings: { mode: 'hidden' } }] }
    const sources = [content, { ...content, content_id: 'prompt', type: 'prompt', items: [] }, { ...content, content_id: 'reference', type: 'reference' }, { ...content, content_id: 'reference-slot', content_slot: 'reference', items: [{ id: 'item', label: '参考题' }] }, { ...content, content_id: 'prompt-only', items: [{ id: 'prompt', kind: 'prompt', label: '' }] }]
    const nodes = [{ ...mockNodes[6], include_final_result: true, executor_types: ['DIRECT_MANAGER'] }, { ...mockNodes[5], executor_types: ['DIRECT_MANAGER'], content: sources }, mockNodes[7]]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('selectableContentIds')).toEqual([])
    wrapper.unmount()
  })

  it('prefers final definitions for shared IDs and the earliest matching source for non-final IDs without changing ordinary candidates', async () => {
    const content = (id: string, name: string, hidden = false) => ({ content_id: id, type: 'custom', name, content_slot: 'fill', settings: { hideDescription: hidden }, items: [{ id: 'item', label: name, settings: { mode: hidden ? 'hidden' : 'fill', required: false } }] })
    const early = { ...mockNodes[5], node_id: 'early', order: 1, executor_types: ['DIRECT_MANAGER'], content: [content('shared', '沟通旧定义'), content('communication', '首个沟通定义'), content('blocked', '首个隐藏定义', true)] }
    const late = { ...early, node_id: 'late', order: 3, content: [content('communication', '后续沟通定义', true), content('blocked', '后续可见定义')] }
    const final = { ...mockNodes[6], order: 2, include_final_result: true, executor_types: ['DIRECT_MANAGER'], content: [content('shared', '终评优先定义')] }
    const nodes = [late, early, final, { ...mockNodes[7], content: [{ ...content('shared', '查看旧定义'), content_slot: 'view' }] }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    const layer = wrapper.getComponent(PerformanceAssessmentContentLayers)
    expect(layer.props('selectableContentIds')).toEqual(['shared', 'communication'])
    expect(layer.props('availableContents')!.find((item: any) => item.content_id === 'shared')!.name).toBe('终评优先定义')
    expect(layer.props('availableContents')!.find((item: any) => item.content_id === 'communication')!.name).toBe('首个沟通定义')
    expect(layer.props('initialContents')![0].name).toBe('终评优先定义')
    layer.vm.$emit('confirm', [content('shared', '伪造定义'), content('communication', '伪造定义')])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[3].content!.filter(item => item.content_slot === 'view').map(item => item.name)).toEqual(['终评优先定义', '首个沟通定义'])
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('selectableContentIds')).toBeUndefined()
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('availableContents')!.find((item: any) => item.content_id === 'shared')!.name).toBe('沟通旧定义')
    wrapper.unmount()
  })

  it('uses current final content instead of the previously selected view copy', async () => {
    const source = { content_id: 'same', type: 'custom', name: '最新终评意见', description: '', items: [{ id: 'item', label: '最新问题', hint: '' }] }
    const stale = { ...source, name: '旧终评意见', items: [{ id: 'item', label: '旧问题', hint: '' }], content_slot: 'view' }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[6], include_final_result: true, content: [{ ...source, content_slot: 'fill' }] }, { ...mockNodes[7], content: [stale] }],
      content_library: [stale],
    } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.get('.result-view-content-footer .template-operate__button').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('.created-list')?.textContent).toContain('最新终评意见')
    expect(document.body.querySelector('.created-list')?.textContent).not.toContain('旧终评意见')
    ;(document.body.querySelector('.drawer-footer .button--primary') as HTMLButtonElement).click()
    await flushPromises()
    await (wrapper.vm as any).save()
    expect(update.mock.calls[0][1].nodes[1].content?.[0].name).toBe('最新终评意见')
    // 内容库为唯一权威：终评环节的真实定义会回写库，避免查看环节与其他环节长期不一致。
    expect(update.mock.calls[0][1].content_library?.find(content => content.content_id === 'same')?.name).toBe('最新终评意见')
  })

  it('renders result-view references with the shared grouped readonly content and persists isolated settings', async () => {
    const sourceContent = { content_id: 'source-content', type: 'custom', name: '来源填写内容', description: '来源描述', items: [{ id: 'source-item', label: '来源题目', hint: '' }] }
    const secondContent = { content_id: 'second-content', type: 'work_summary', name: '第二来源内容', description: '', items: [] }
    const relations = [
      { type: 'reference', name: '工作总结环节', content_id: 'reference-n1', content_slot: 'reference', reference_kind: 'node', reference_value: 'n1', items: [] },
      { type: 'reference', name: '结果沟通', content_id: 'reference-n6', content_slot: 'reference', reference_kind: 'node', reference_value: 'n6', items: [] },
    ]
    const nodes = [
      { ...mockNodes[0], content: [sourceContent] },
      { ...mockNodes[5], content: [secondContent] },
      { ...mockNodes[7], content: relations },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')

    expect(wrapper.get('.result-view-reference-entry button').text()).toBe('添加其他参考内容')
    expect(wrapper.find('.result-view-references').exists()).toBe(false)
    expect(wrapper.findAll('.reference-content-group h2').map(header => header.text())).toEqual(['工作总结环节', '结果沟通'])
    expect(wrapper.findAll('.reference-content-group')).toHaveLength(2)
    expect(wrapper.find('.content-region-list').exists()).toBe(true)
    expect(wrapper.text()).toContain('来源题目')

    const sourceBlock = wrapper.findAllComponents(PerformanceConfiguredContentBlock).find(block => block.props('content').name === '来源填写内容')!
    sourceBlock.vm.$emit('update:root-settings', { allowView: false, hideDescription: true })
    sourceBlock.vm.$emit('update:item-settings', { 'source-item': { mode: 'view', required: false, allowView: false, hideName: true, hideDescription: true } })
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()

    const saved = update.mock.calls.at(-1)![1]
    const savedView = saved.nodes[2]
    const savedRelations = savedView.content!.filter(content => content.content_slot === 'reference')
    expect(savedRelations).toHaveLength(2)
    expect(savedRelations[0].reference_settings?.content_settings?.['source-content']).toMatchObject({
      root: { allowView: false, hideDescription: true },
      items: { 'source-item': { allowView: false, hideName: true, hideDescription: true } },
    })
    expect(savedRelations[0].items).toEqual([])
    expect(JSON.stringify(savedRelations)).not.toContain('来源题目')
    expect(saved.nodes[0].content![0]).toEqual(sourceContent)

    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.findAll('.stage-card')[2].trigger('click')
    const reopenedBlock = wrapper.findAllComponents(PerformanceConfiguredContentBlock).find(block => block.props('content').name === '来源填写内容')!
    expect(reopenedBlock.props('rootSettings')).toMatchObject({ allowView: false, hideDescription: true })
    expect(reopenedBlock.props('itemSettings')['source-item']).toMatchObject({ mode: 'view', required: false, allowView: false, hideName: true, hideDescription: true })
    wrapper.unmount()
  })

  it('keeps result references isolated through selection, main-content changes, save and a fresh reopen', async () => {
    const prompt = { title: '参考提示', content: '提示正文', color: '#3B82F6', scope: 'all' }
    const source = { content_id: 'shared', type: 'custom', name: '来源内容', description: '来源说明', items: [
      { id: 'item', label: '来源题目', hint: '' },
      { id: 'inline', kind: 'prompt', label: '', hint: '', prompt },
    ] }
    const main = { content_id: 'main', type: 'custom', name: '终评主内容', description: '', items: [{ id: 'item', label: '终评题目', hint: '' }] }
    const nodes = [
      { ...mockNodes[0], content: [source, { content_id: 'prompt', type: 'prompt', name: '来源提示', items: [], prompt }] },
      { ...mockNodes[5], content: [source] },
      { ...mockNodes[6], include_final_result: true, content: [main] },
      { ...mockNodes[7], content: [{ ...main, content_slot: 'view' }] },
      { ...mockNodes[8], content: [] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    const blocks = () => wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    const sourceBlock = () => blocks().find(block => block.props('content').id === 'n1:shared')!
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.get('.result-view-reference-entry button').trigger('click')
    wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' }).vm.$emit('confirm', ['n1', 'n6', 'n9'])
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.reference-content-group h2').map(h => h.text())).toEqual(['工作总结环节', '结果沟通', '结果复议处理'])
    expect(wrapper.findAll('.reference-content-group')[2].text()).toContain('该环节尚未配置内容')
    expect(wrapper.findAll('.reference-content-group').every(group => !group.find('[contenteditable="true"], .configured-card-action-toolbar').exists())).toBe(true)
    await sourceBlock().get('.configured-content-card__row').trigger('click')
    await wrapper.get('.content-settings-detail--root .work-summary-view-options input').setValue(true)
    await sourceBlock().get('[data-content-item-id="item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input').setValue(false)
    await sourceBlock().get('[data-content-item-id="inline"]').trigger('click')
    await wrapper.get('.content-settings-detail--prompt input').setValue(false)
    await blocks().find(block => block.props('content').id === 'n1:prompt')!.get('.configured-content-card__row').trigger('click')
    await wrapper.get('.content-settings-detail--prompt input').setValue(false)
    expect(blocks().find(block => block.props('content').id === 'n6:shared')!.props('itemSettings').item.allowView).toBe(true)

    wrapper.getComponent(PerformanceTemplateOperateBar).vm.$emit('action', 'add-final-content')
    await wrapper.vm.$nextTick()
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [main])
    await wrapper.vm.$nextTick()
    expect(sourceBlock().props('rootSettings').hideDescription).toBe(true)
    expect(sourceBlock().props('itemSettings').item.allowView).toBe(false)
    await wrapper.get('.result-view-reference-entry button').trigger('click')
    const drawer = wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' })
    expect(drawer.props('selected')).toEqual(['n1', 'n6', 'n9'])
    drawer.vm.$emit('confirm', ['n1', 'n6'])
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.reference-content-group')).toHaveLength(2)
    expect(sourceBlock().props('rootSettings').hideDescription).toBe(true)
    expect(sourceBlock().props('itemSettings').item.allowView).toBe(false)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[0].content).toEqual(nodes[0].content)
    expect(saved.nodes[1].content).toEqual(nodes[1].content)
    expect(saved.nodes[3].content!.filter(content => content.content_slot === 'view')).toMatchObject([{ ...main, content_slot: 'view', settings: { hideDescription: false } }])
    const relation = saved.nodes[3].content!.find(content => content.reference_value === 'n1')!
    expect(relation.items).toEqual([])
    expect(relation.reference_settings?.content_settings).toMatchObject({
      shared: { root: { hideDescription: true }, items: { item: { allowView: false }, inline: { allowView: false, onlyWhenFilling: false } } },
      prompt: { root: { allowView: false, onlyWhenFilling: false } },
    })
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    expect(sourceBlock().props('rootSettings').hideDescription).toBe(true)
    expect(sourceBlock().props('itemSettings').item.allowView).toBe(false)
    expect(sourceBlock().props('content').items[1].prompt?.allowView).toBe(false)
    expect(blocks().find(block => block.props('content').id === 'n1:prompt')!.props('content').prompt?.allowView).toBe(false)
    wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' }).vm.$emit('confirm', [])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.reference-content-group').exists()).toBe(false)
    expect(wrapper.findAll('.result-view-reference-entry')).toHaveLength(1)
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[3].content!.map(content => content.content_slot)).toEqual(['view'])
    wrapper.unmount()
  })

  it('reorders result and reference regions together and persists the independent region order', async () => {
    const source = { content_id: 'source', type: 'custom', name: '来源内容', description: '', items: [] }
    const relations = [
      { type: 'reference', name: '工作总结环节', content_id: 'reference-n1', content_slot: 'reference', reference_kind: 'node', reference_value: 'n1', items: [] },
      { type: 'reference', name: '结果沟通', content_id: 'reference-n6', content_slot: 'reference', reference_kind: 'node', reference_value: 'n6', items: [] },
    ]
    const nodes = [
      { ...mockNodes[0], content: [source] },
      { ...mockNodes[5], content: [{ ...source, name: '沟通内容' }] },
      { ...mockNodes[6], include_final_result: true, content: [{ ...source, content_id: 'final', name: '终评内容' }] },
      { ...mockNodes[7], content: [{ ...source, content_id: 'final', name: '终评内容', content_slot: 'view' }, ...relations] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    expect(wrapper.findAll('[data-region-id]').map(region => region.attributes('data-region-id'))).toEqual(['result', 'reference:reference-n1', 'reference:reference-n6'])
    wrapper.getComponent({ name: 'PerformanceContentRegionList' }).vm.$emit('reorder', 2, 0)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('[data-region-id]').map(region => region.attributes('data-region-id'))).toEqual(['reference:reference-n6', 'result', 'reference:reference-n1'])
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[3].content_region_order).toEqual(['reference:reference-n6', 'result', 'reference:reference-n1'])
    expect(saved.nodes[3].content!.filter(content => content.content_slot === 'view')).toHaveLength(1)
    expect(saved.nodes[3].content!.filter(content => content.content_slot === 'reference')).toHaveLength(2)
    wrapper.unmount()
  })

  it('shows template handles and result/reference root selection only on root hover or selection', async () => {
    const source = { content_id: 'source', type: 'custom', name: '来源内容', description: '', items: [{ id: 'item', label: '来源题目', hint: '' }] }
    const refs = [
      { type: 'reference', name: '工作总结环节', content_id: 'reference-n1', content_slot: 'reference', reference_kind: 'node', reference_value: 'n1', items: [] },
      { type: 'reference', name: '结果沟通', content_id: 'reference-n6', content_slot: 'reference', reference_kind: 'node', reference_value: 'n6', items: [] },
    ]
    const nodes = [
      { ...mockNodes[0], content: [source] },
      { ...mockNodes[5], content: [{ ...source, name: '沟通内容' }] },
      { ...mockNodes[6], include_final_result: true, content: [{ ...source, content_id: 'final', name: '终评内容' }] },
      { ...mockNodes[7], content: [{ ...source, content_id: 'final', name: '终评内容', content_slot: 'view' }, ...refs] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    const regions = () => wrapper.findAll('[data-region-id]')
    expect(wrapper.findAll('.content-region > .performance-horizontal-drag-handle').every(handle => handle.classes().includes('is-concealed'))).toBe(true)
    const referenceRegion = regions().find(region => region.attributes('data-region-id') === 'reference:reference-n1')!
    await referenceRegion.trigger('mouseenter')
    expect(referenceRegion.get('.performance-horizontal-drag-handle').classes()).not.toContain('is-concealed')
    await referenceRegion.trigger('click')
    expect(referenceRegion.classes()).toContain('is-selected')
    expect(wrapper.get('.result-view-section__overlay').classes()).not.toContain('is-selected')
    expect(wrapper.findAll('.content-region.is-selected')).toHaveLength(1)
    await referenceRegion.trigger('mouseleave')
    expect(referenceRegion.get('.performance-horizontal-drag-handle').classes()).not.toContain('is-concealed')
    expect(wrapper.find('.page-name-settings').exists()).toBe(true)
    const resultRegion = regions().find(region => region.attributes('data-region-id') === 'result')!
    await resultRegion.find('.configured-content-card').trigger('mouseenter')
    expect(resultRegion.find('.configured-card-action-toolbar').exists()).toBe(true)
    await resultRegion.find('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.page-name-settings').exists()).toBe(false)
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    expect(resultRegion.find('.performance-horizontal-drag-handle').exists()).toBe(true)
    wrapper.unmount()
  })

  it('persists result view and other references independently and reopens binding-only content', async () => {
    const content = { content_id: 'final', type: 'custom', name: '终评意见', description: '', items: [{ id: 'item', label: '意见', hint: '' }] }
    const nodes = [{ ...mockNodes[6], include_final_result: true, content_bindings: { fill: ['final'] } }, { ...mockNodes[7], content_bindings: { view: ['final'] } }]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, content_library: [content] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评意见')
    await wrapper.get('.result-view-reference-entry button').trigger('click')
    const okr = document.body.querySelector('.reference-drawer__group:nth-of-type(2) input') as HTMLInputElement
    okr.click()
    await wrapper.vm.$nextTick()
    ;([...document.body.querySelectorAll('.reference-drawer__footer button')].find(node => node.textContent === '确认') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评意见')
    expect(wrapper.get('.reference-content-group').text()).toContain('OKR')
    await (wrapper.vm as any).save()
    const view = update.mock.calls[0][1].nodes[1]
    expect(view.content_bindings).toEqual({ view: ['final'], reference: ['reference-okr'] })
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.get('.configured-content-panel').text()).toContain('终评意见')
    expect(wrapper.get('.reference-content-group').text()).toContain('OKR')
  })

  it('loads tag fill questions from assessment management for the custom tag selector', async () => {
    vi.mocked(performanceTagFillQuestionApi.options).mockResolvedValue([
      { id: '301', name: '价值贡献', description: '说明', tags: [{ id: 'tag-1', name: '做得好的', description: '', prompt: '填写亮点' }] },
    ])
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()

    expect(performanceTagFillQuestionApi.options).toHaveBeenCalledTimes(1)
    expect(wrapper.findComponent(PerformanceAssessmentContentLayers).props('tagOptions')).toEqual([
      { id: '301', label: '价值贡献', description: '说明', defaultFields: [{ label: '做得好的', content: '填写亮点' }] },
    ])
  })

  it('loads only active rating questions and maps their rule name as the option description', async () => {
    vi.mocked(performanceReviewQuestionApi.list).mockResolvedValue([
      { id: 101, name: '绩效评级', display_mode: '下拉样式', rule: { name: '7档绩效等级', review_type: '评级', status: 'active', config: { display_mode: '标签样式', levels: [{ id: 'excellent', code: 'A', name: '优秀', color: '#3370ff' }] } } },
      { id: 102, name: '评分项', rule: { name: '百分制评分', review_type: '评分', status: 'active', config: {} } },
      { id: 103, name: '停用评级', rule: { name: '停用规则', review_type: '评级', status: 'inactive', config: {} } },
    ] as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(performanceReviewQuestionApi.list).toHaveBeenCalledWith('评级')
    expect(wrapper.findComponent(PerformanceAssessmentContentLayers).props('ratingOptions')).toEqual([
      expect.objectContaining({ id: '101', label: '绩效评级', description: '7档绩效等级', displayMode: '下拉样式', levels: ['优秀'], levelOptions: [{ id: 'excellent', code: 'A', name: '优秀', label: '优秀', color: '#3370ff' }] }),
    ])
    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.find('.template-operate__button').trigger('click')
    await (document.body.querySelector('.create-button') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    await (Array.from(document.body.querySelectorAll('.create-menu [role="menuitem"]')).find((node) => node.textContent === '评分评级') as HTMLElement).click()
    await wrapper.vm.$nextTick()
    ;(document.body.querySelector('.select-shell > button') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()

    const options = Array.from(document.body.querySelectorAll('.option-menu [role="option"]'))
    expect(options).toHaveLength(1)
    expect(options[0].textContent).toContain('绩效评级')
    expect(options[0].textContent).toContain('7档绩效等级')
    expect(options[0].textContent).not.toContain('评分项')
    expect(options[0].textContent).not.toContain('停用评级')
  })

  it('takes the rating level definition from the question bank while keeping stage settings', async () => {
    let resolveQuestions!: (questions: any[]) => void
    vi.mocked(performanceReviewQuestionApi.list).mockReturnValue(new Promise(resolve => { resolveQuestions = resolve }))
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[0], content: [{ content_id: 'rating-content', content_slot: 'fill', type: 'rating', name: '评分评级', description: '', ratingOptionId: '101', ratingDisplayMode: '标签样式', settings: { customRoot: { enabled: true } }, items: [{ id: 'old', label: '旧项', hint: '' }, { id: '101', label: '本地评级名称', hint: '本地提示', settings: { required: false, customItem: { enabled: true } } }], options: [{ id: 'local-level', label: '本地等级' }] }] }],
      content_library: [],
    } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    await wrapper.get('[data-content-item-id="101"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input[type="checkbox"]').setValue(true)
    resolveQuestions([{ id: 101, name: '当前全局评级', display_mode: '下拉样式', rule: { name: '当前评级规则', review_type: '评级', status: 'active', config: { levels: [{ id: 'current-level', name: '当前等级' }] } } }])
    await flushPromises()

    expect(wrapper.findAll('.content-renderer-rating')).toHaveLength(1)
    const control = wrapper.getComponent(PerformanceRatingControl)
    expect(control.props('displayMode')).toBe('标签样式')
    // 等级定义以评级题库为唯一权威：题库改了等级后，所有引用该评级内容的环节同步展示新等级。
    expect(control.props('options')).toEqual([{ id: 'current-level', name: '当前等级', label: '当前等级' }])
    expect(wrapper.find('.content-renderer-rating__header strong').exists()).toBe(false)
    await (wrapper.vm as any).save()
    const local = update.mock.calls[0][1].nodes[0].content![0]
    expect(local.settings).toEqual({ hideDescription: false, allowMultiple: false, customRoot: { enabled: true } })
    expect(local.items).toEqual([{ id: '101', label: '本地评级名称', hint: '本地提示', settings: { mode: 'fill', required: false, hideName: true, customItem: { enabled: true } } }])
    expect(local.options).toEqual([{ id: 'current-level', name: '当前等级', label: '当前等级' }])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(update.mock.calls[0][1] as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.get('.stage-card').trigger('click')
    expect(reopened.find('.content-renderer-rating__header strong').exists()).toBe(false)
    await reopened.get('[data-content-item-id="101"]').trigger('click')
    expect(reopened.findAll('.content-settings-detail--item input[type="checkbox"]').map(input => (input.element as HTMLInputElement).checked)).toEqual([true, false])
    reopened.unmount()
  })

  it('fills rating levels from the question bank even when the content has an empty snapshot', async () => {
    vi.mocked(performanceReviewQuestionApi.list).mockResolvedValue([{ id: 101, name: '当前绩效评级', display_mode: '下拉样式', rule: { name: '规则', review_type: '评级', status: 'active', config: { levels: ['优秀'] } } }] as any)
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [{ ...mockNodes[0], content: [
      { content_id: 'missing', type: 'rating', name: '缺失定义', ratingOptionId: '101', items: [] },
      { content_id: 'empty', type: 'rating', name: '空选项', ratingOptionId: '101', items: [{ id: '101', label: '', hint: '' }], options: [] },
    ] }] } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    const controls = wrapper.findAllComponents(PerformanceRatingControl)
    expect(wrapper.findAll('.content-renderer-rating__header strong').map(item => item.text())).toEqual(['当前绩效评级', ''])
    expect(controls[0].props('options').map((option: { label: string }) => option.label)).toEqual(['优秀'])
    expect(controls[1].props('options').map((option: { label: string }) => option.label)).toEqual(['优秀'])
    wrapper.unmount()
  })

  it('shows only the captured reference entry bar for an empty reference tab', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    expect(wrapper.find('.reference-entry-bar').exists()).toBe(false)
    expect(wrapper.findAll('.content-tab').map((tab) => tab.text())).toEqual(['配置填写内容', '配置参考内容'])
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.content-card--reference').exists()).toBe(false)
    expect(wrapper.find('.template-section').exists()).toBe(false)
    expect(wrapper.find('.configured-content-panel').exists()).toBe(false)
    const pane = wrapper.get('.reference-entry-pane')
    expect(pane.element.contains(wrapper.get('.reference-entry-bar').element)).toBe(true)
    expect(pane.get('button').text()).toBe('选择参考内容')
    await pane.get('button').trigger('click')
    const referenceDrawer = document.body.querySelector('.performance-drawer__panel')
    expect(referenceDrawer).not.toBeNull()
    expect(referenceDrawer?.querySelector('.performance-drawer__header h2')?.textContent).toBe('选择参考内容')
    expect(referenceDrawer?.getAttribute('role')).toBe('dialog')
  })

  it('opens the reference drawer with node candidates and fixed more options, then confirm writes reference contents', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    await wrapper.get('.reference-entry-bar button').trigger('click')
    await wrapper.vm.$nextTick()

    const groupTitles = [...document.body.querySelectorAll('.reference-drawer__group-title')].map((node) => node.textContent)
    expect(groupTitles).toEqual(['评估环节内容', '更多参考内容'])
    const nodeCards = [...document.body.querySelectorAll('.reference-drawer__group:nth-of-type(1) .reference-option-card__text')].map((node) => node.textContent)
    expect(nodeCards).toEqual(['工作总结环节', '校准环节', '结果沟通', '评估型环节', '结果复议处理'])
    const moreCards = [...document.body.querySelectorAll('.reference-drawer__group:nth-of-type(2) .reference-option-card__text')].map((node) => node.textContent)
    expect(moreCards).toEqual(['OKR', '更多参考', '团队统计'])

    const okrInput = document.body.querySelector('.reference-drawer__group:nth-of-type(2) .reference-option-card input[type=checkbox]') as HTMLInputElement
    okrInput.click()
    await wrapper.vm.$nextTick()
    ;([...document.body.querySelectorAll('.reference-drawer__footer button')].find((node) => node.textContent === '确认') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()

    expect(wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' }).props('open')).toBe(false)
    expect(wrapper.get('.reference-content-group').text()).toContain('OKR')
    // 内容设置区 OKR 与模板预览一致：渲染 OKR 数据面板（PerformanceOkrPanel placeholder，含周期/条目/进度）
    const okrPanel = wrapper.find('.okr-card')
    expect(okrPanel.exists()).toBe(true)
    expect(okrPanel.text()).toContain('OKR 内容')
    expect(okrPanel.text()).toContain('OKR 详情')
    // OKR 内置引用不产生内容条目（无下方重复段落/卡片）
    expect(wrapper.findAll('.configured-content-panel').filter(w => w.text().includes('OKR')).length).toBe(0)
    expect(wrapper.findAll('.reference-content-group .configured-content-card').length).toBe(0)
  })

  it('adds the calibration more-reference group and persists unit settings independently', async () => {
    const calibration = { ...mockNodes[4], content: [] }
    const sibling = { ...calibration, node_id: 'second-calibration', name: '另一校准环节' }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [calibration, sibling] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const openReferenceTab = async (wrapper: ReturnType<typeof mount>) => {
      await flushPromises()
      await wrapper.findAll('.stage-card')[0].trigger('click')
      await wrapper.findAll('.content-tab')[1].trigger('click')
    }
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await openReferenceTab(wrapper)
    await wrapper.get('.reference-entry-bar button').trigger('click')
    ;(document.body.querySelector('.reference-option-card input[type=checkbox][value="more_reference"]') as HTMLInputElement).click()
    ;(document.body.querySelector('.reference-drawer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    const unit = (key: string) => wrapper.get(`[data-more-reference-unit="${key}"]`)
    const checkbox = () => wrapper.get<HTMLInputElement>('.more-reference-settings input[type="checkbox"]')
    expect(wrapper.findAll('.more-reference__name').map(item => item.text())).toEqual(['绩效信息', '异动信息', '补充信息'])
    await wrapper.get('.more-reference__group-trigger').trigger('click')
    expect(wrapper.get('.text-normal__title').text()).toBe('内容设置')
    await wrapper.get('#content-page-name').setValue('校准参考')
    await unit('transaction').trigger('keydown', { key: 'Enter' })
    expect(wrapper.get('.text-normal__title').text()).toBe('更多参考设置')
    expect(wrapper.get('.content-region').classes()).not.toContain('is-selected')
    expect(checkbox().element.checked).toBe(true)
    await checkbox().setValue(false)
    expect(unit('transaction').find('.more-reference__body--hidden').exists()).toBe(true)
    await unit('import').trigger('click')
    await checkbox().setValue(false)
    await unit('performance').trigger('click')
    await checkbox().setValue(false)
    expect(checkbox().element.checked).toBe(true)
    expect(wrapper.get('.more-reference-settings [role="status"]').text()).toBe('至少开启一项')
    await wrapper.get('#more-reference-unit-name').setValue(' ')
    await expect(wrapper.vm.save()).rejects.toThrow('名称长度必须为 1-100')
    expect(update).not.toHaveBeenCalled()
    expect(wrapper.find('.more-reference-settings [role="alert"]').exists()).toBe(true)
    await wrapper.get('#more-reference-unit-name').setValue('往期绩效')
    await wrapper.vm.save()
    const saved = update.mock.calls[0][1]
    expect(saved.nodes[0].content).toEqual([expect.objectContaining({
      reference_kind: 'more', reference_value: 'more_reference', items: [], reference_settings: {
        content_settings: {}, page_name: '校准参考', more_reference_units: {
          performance: { name: '往期绩效' }, transaction: { viewable: false }, import: { viewable: false },
        },
      },
    })])
    expect(saved.nodes[1].content).toEqual([])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await openReferenceTab(reopened)
    expect(reopened.get('.more-reference__group-trigger').text()).toBe('校准参考')
    expect(reopened.get('[data-more-reference-unit="performance"]').text()).toContain('往期绩效')
    expect(reopened.findAll('.more-reference__body--hidden')).toHaveLength(2)
    reopened.unmount()
  })

  it.each([3, 5, 7])('locates invalid more-reference names and preserves stage settings on save and reopen (%i)', async (targetIndex) => {
    const resultView = targetIndex === 7
    const calibrationReference = {
      content_id: 'reference-more_reference', type: 'reference', content_slot: 'reference', name: '更多参考', reference_kind: 'more', reference_value: 'more_reference', items: [],
      reference_settings: { page_name: '校准参考', more_reference_units: { performance: { name: '校准历史' }, import: { viewable: false } } },
    }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ template_id: 1, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: [
      { ...mockNodes[4], content: [calibrationReference] },
      { ...mockNodes[targetIndex], content: [] },
    ] })
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    const openTarget = async () => {
      await wrapper.findAll('.stage-card')[1].trigger('click')
      if (!resultView) await wrapper.findAll('.content-tab')[1].trigger('click')
    }
    const unit = () => wrapper.get('[data-more-reference-unit="transaction"]')
    const nameInput = () => wrapper.get<HTMLInputElement>('#more-reference-unit-name')
    await flushPromises()
    await openTarget()
    await wrapper.get('.reference-entry-bar button').trigger('click')
    ;(document.body.querySelector('.reference-option-card input[type=checkbox][value="more_reference"]') as HTMLInputElement).click()
    ;(document.body.querySelector('.reference-drawer__confirm') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.more-reference__name').map(item => item.text())).toEqual(['绩效信息', '异动信息', '补充信息'])
    await wrapper.get('.more-reference__group-trigger').trigger('click')
    await wrapper.get('#content-page-name').setValue('本环节参考')
    await unit().trigger('click')
    await wrapper.get('.more-reference-settings input[type="checkbox"]').setValue(false)
    await nameInput().setValue(' ')
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await expect(wrapper.vm.save()).rejects.toThrow('名称长度必须为 1-100')
    expect(update).not.toHaveBeenCalled()
    expect(wrapper.get('.stage-card.selected').text()).toContain(mockNodes[targetIndex].name)
    expect(wrapper.find('.more-reference-settings [role="alert"]').exists()).toBe(true)
    expect(nameInput().element.value).toBe(' ')
    await nameInput().setValue('本环节异动')
    await wrapper.vm.save()
    const saved = update.mock.calls[0][1]
    expect(saved.nodes[0].content).toEqual([calibrationReference])
    expect(saved.nodes[1].content).toEqual([expect.objectContaining({ reference_kind: 'more', reference_value: 'more_reference', items: [], reference_settings: {
      content_settings: {}, page_name: '本环节参考', more_reference_units: { transaction: { name: '本环节异动', viewable: false } },
    } })])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(saved as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await openTarget()
    expect(wrapper.get('.more-reference__group-trigger').text()).toBe('本环节参考')
    expect(unit().get('.more-reference__body--hidden').text()).toContain('本环节异动')
    expect(wrapper.findAll('.more-reference__body--hidden')).toHaveLength(1)
    wrapper.unmount()
  })

  it('loads live reference content and persists isolated display overrides without source copies', async () => {
    const prompt = { title: '来源提示', content: '完整提示正文', color: '#3370ff', scope: 'all' }
    const sourceContent = { content_id: 'shared', type: 'custom', name: '真实来源内容', description: '局部描述', items: [
      { id: 'item', label: '局部标签题', hint: '标签描述', questionType: 'tag', options: [{ id: 'a', label: '协作' }], settings: { mode: 'hidden', required: true } },
      { id: 'notice', kind: 'prompt', label: '', hint: '', prompt },
    ] }
    const target = { ...mockNodes[3], node_id: 'target', content: [] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [
      { ...mockNodes[0], name: '真实流程名称', content_page_name: '不是流程名称', content: [sourceContent, { content_id: 'page-prompt', type: 'prompt', name: '来源提示', items: [], prompt }] },
      { ...mockNodes[6], content: [{ ...sourceContent, name: '第二来源内容' }] }, target,
    ], content_library: [{ ...sourceContent, name: '旧公共种子' }] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' }).vm.$emit('confirm', ['n1', 'n7'])
    await wrapper.vm.$nextTick()
    const blocks = () => wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    expect(blocks()).toHaveLength(3)
    expect(wrapper.findAll('.reference-content-group h2').map(h => h.text())).toEqual(['真实流程名称', '评估型环节'])
    expect(wrapper.text()).not.toContain('旧公共种子')
    expect(wrapper.text()).toContain('完整提示正文')
    expect(wrapper.find('.performance-rich-toolbar, .performance-rich-text-box, [contenteditable="true"], .configured-card-action-toolbar').exists()).toBe(false)
    expect(blocks()[0].props('itemSettings').item).toMatchObject({ mode: 'view', required: false })
    await blocks()[0].get('.configured-content-card__row').trigger('click')
    await wrapper.get('.content-settings-detail--root .work-summary-view-options input').setValue(true)
    await blocks()[0].get('[data-content-item-id="item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input').setValue(false)
    expect(blocks()[2].props('itemSettings').item.allowView).not.toBe(false)
    await blocks()[1].get('.configured-content-card__row').trigger('click')
    await wrapper.get('.content-settings-detail--prompt input').setValue(false)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    const relations = saved.nodes[2].content!
    expect(relations).toHaveLength(2)
    expect(relations.every(content => content.type === 'reference' && content.items.length === 0)).toBe(true)
    expect(relations[0].reference_settings?.content_settings?.shared).toMatchObject({ root: { hideDescription: true }, items: { item: { allowView: false } } })
    expect(relations[0].reference_settings?.content_settings?.['page-prompt']?.root?.allowView).toBe(false)
    expect(JSON.stringify(relations)).not.toContain('局部标签题')
    expect(JSON.stringify(relations[0].reference_settings)).not.toMatch(/"mode"|"required"|"allowMultiple"/)
    expect(saved.nodes[0].content![0]).toEqual(sourceContent)
    wrapper.unmount()
    const payload = structuredClone(saved)
    payload.nodes[0].name = '重命名流程'
    payload.nodes[0].content![0].name = '更新后的来源内容'
    payload.nodes[0].content![0].items[0].label = '更新后的来源题'
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.get('.reference-content-group h2').text()).toBe('重命名流程')
    expect(wrapper.text()).toContain('更新后的来源内容')
    expect(blocks()[0].props('content').items[0].label).toBe('更新后的来源题')
    expect(blocks()[0].props('itemSettings').item.allowView).toBe(false)
    expect(blocks()[1].props('content').prompt?.allowView).toBe(false)
    wrapper.unmount()
  })

  it('exposes the reference content tab in calibration with shared reference logic', async () => {
    const source = { content_id: 'eval-text', content_slot: 'fill', type: 'custom', name: '评估填写', description: '', items: [{ id: 'eval-item', label: '评估题', hint: '' }] }
    const nodes = [
      { ...mockNodes[6], include_final_result: true, content: [source] },
      { ...mockNodes[4], content: [] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.findAll('.content-tab').map((tab) => tab.text())).toEqual(['配置供调整内容', '配置参考内容'])
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.get('.reference-entry-pane .reference-entry-bar button').text()).toBe('选择参考内容')
    const drawer = wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' })
    drawer.vm.$emit('confirm', ['n7'])
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.reference-content-group h2').text()).toBe('评估型环节')
    expect(wrapper.text()).toContain('评估题')
    await wrapper.getComponent(PerformanceConfiguredContentBlock).get('[data-content-item-id="eval-item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input').setValue(false)
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    const relation = saved.nodes[1].content!.find((content: any) => content.content_slot === 'reference')
    expect(relation?.reference_settings?.content_settings?.['eval-text']?.items?.['eval-item']?.allowView).toBe(false)
    expect(saved.nodes[1].calibration_settings).toBeUndefined()
    wrapper.unmount()
  })

  it('edits the reference view page name without touching the source stage', async () => {
    const sourceContent = { content_id: 'eval-text', content_slot: 'fill', type: 'custom', name: '评估填写', description: '', items: [{ id: 'eval-item', label: '评估题', hint: '' }] }
    const nodes = [
      { ...mockNodes[0], content: [sourceContent] },
      { ...mockNodes[7], content: [
        { content_id: 'reference-n1', content_slot: 'reference', type: 'reference', name: '工作总结环节', reference_kind: 'node', reference_value: 'n1', items: [] },
        { content_id: 'reference-okr', content_slot: 'reference', type: 'reference', name: 'OKR', reference_kind: 'more', reference_value: 'okr', items: [] },
      ] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    let wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    const regions = wrapper.findAll('[data-region-id]')
    expect(regions.map(region => region.attributes('data-region-id'))).toEqual(['result', 'reference:reference-n1', 'reference:reference-okr'])
    await regions[1].trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('工作总结环节')
    expect(wrapper.get('#content-page-name').attributes('disabled')).toBeUndefined()
    await wrapper.get('#content-page-name').setValue('参考环节页面')
    expect(wrapper.get('.reference-content-group h2').text()).toBe('参考环节页面')
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    expect(saved.nodes[1].content![0].reference_settings?.page_name).toBe('参考环节页面')
    expect(saved.nodes[1].content![0].name).toBe('工作总结环节')
    expect(saved.nodes[0].content_page_name).toBeUndefined()
    expect(saved.nodes[1].content_page_name).toBeUndefined()
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(structuredClone(saved) as any)
    wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.get('.reference-content-group h2').text()).toBe('参考环节页面')
    await wrapper.findAll('[data-region-id]')[1].trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('参考环节页面')
    await wrapper.findAll('[data-region-id]')[2].trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('OKR')
    expect(wrapper.get('#content-page-name').attributes('disabled')).toBeUndefined()
    await wrapper.findAll('[data-region-id]')[0].trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('绩效结果')
    wrapper.unmount()
  })

  it('edits the reference view page name inside the calibration reference tab', async () => {
    const nodes = [
      { ...mockNodes[6], include_final_result: true, content: [{ content_id: 'eval-text', content_slot: 'fill', type: 'custom', name: '评估填写', description: '', items: [{ id: 'eval-item', label: '评估题', hint: '' }] }] },
      { ...mockNodes[4], content: [{ content_id: 'reference-n6', content_slot: 'reference', type: 'reference', name: '结果沟通', reference_kind: 'node', reference_value: 'n6', items: [] }] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    await wrapper.get('[data-region-id="reference:reference-n6"]').trigger('click')
    expect((wrapper.get('#content-page-name').element as HTMLInputElement).value).toBe('结果沟通')
    await wrapper.get('#content-page-name').setValue('校准参考页')
    await (wrapper.vm as any).save()
    const saved = update.mock.calls.at(-1)![1]
    const relation = saved.nodes[1].content!.find((content: any) => content.content_slot === 'reference')
    expect(relation?.reference_settings?.page_name).toBe('校准参考页')
    expect(saved.nodes[0].content_page_name).toBeUndefined()
    expect(saved.nodes[1].content_page_name).toBeUndefined()
    wrapper.unmount()
  })

  it('loads binding-only and calibration reference sources and preserves overrides when reselecting or removing', async () => {    const content = { content_id: 'bound', type: 'custom', name: '绑定文本', description: '', items: [{ id: 'bound-item', label: '绑定题', hint: '' }] }
    const nodes = [
      { ...mockNodes[6], include_final_result: true, content_bindings: { fill: ['bound'] } },
      { ...mockNodes[4], calibration_settings: { bound: { settings: { hideDescription: true } } } },
      { ...mockNodes[3], content: [{ content_id: 'own', type: 'custom', name: '独立填写内容', description: '', items: [] }] },
      { ...mockNodes[5], content: [] },
    ]
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes, content_library: [content] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => structuredClone(payload) as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[2].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    const drawer = wrapper.getComponent({ name: 'PerformanceReferenceContentDrawer' })
    drawer.vm.$emit('confirm', ['n7', 'n5', 'n6'])
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceConfiguredContentBlock)).toHaveLength(2)
    expect(wrapper.text()).toContain('该环节尚未配置内容')
    expect(wrapper.text()).toContain('绑定题')
    await wrapper.findAllComponents(PerformanceConfiguredContentBlock)[0].get('[data-content-item-id="bound-item"]').trigger('click')
    await wrapper.get('.content-settings-detail--item input').setValue(false)
    await wrapper.get('.reference-entry-bar button').trigger('click')
    drawer.vm.$emit('confirm', ['n7'])
    await wrapper.vm.$nextTick()
    expect(wrapper.getComponent(PerformanceConfiguredContentBlock).props('itemSettings')['bound-item'].allowView).toBe(false)
    drawer.vm.$emit('confirm', [])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.reference-content-group').exists()).toBe(false)
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[2].content).toEqual([expect.objectContaining({ name: '独立填写内容', content_slot: 'fill' })])
    wrapper.unmount()
  })

  it('shares one content definition across stages while keeping per-stage settings independent', async () => {
    const seed = { content_id: 'shared', type: 'custom', name: '初始种子', description: '种子描述', items: [{ id: 'item', label: '种子题目', hint: '种子提示', questionType: 'tag', options: [{ id: 'tag', label: '种子标签' }] }] }
    const edited = { ...seed, name: '统一内容名', description: '统一描述', items: [{ ...seed.items[0], label: '统一题目', options: [{ id: 'tag', label: '统一标签' }] }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [
      { ...mockNodes[0], node_id: 'first', content_bindings: { fill: ['shared'] } },
      { ...mockNodes[0], node_id: 'second', content_bindings: { fill: ['shared'] } },
      { ...mockNodes[0], node_id: 'third', content_bindings: { fill: ['shared'] } },
    ], content_library: [seed] } as any)
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    // 在第一个环节修改内容定义（内容库是唯一权威，所有引用它的环节同步）
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [edited])
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.configured-content-card').text()).toContain('统一内容名')
    // 第一个环节的环节级设置
    await wrapper.get('.configured-content-card__row').trigger('click')
    await wrapper.findAll('.content-settings-detail--root input[type="checkbox"]')[0].setValue(true)
    await wrapper.get('[data-content-item-id="item"]').trigger('click')
    const tagSettings = wrapper.get('.content-settings-detail--item')
    expect(tagSettings.findAll('legend').map(group => group.text())).toEqual(['显示设置', '填写设置', '必填项设置'])
    await tagSettings.findAll('input[type="checkbox"]')[0].setValue(true)
    await tagSettings.findAll('input[type="checkbox"]')[1].setValue(true)
    await tagSettings.findAll('input[type="checkbox"]')[2].setValue(false)
    expect(wrapper.find('.template-field-label').exists()).toBe(false)
    expect(wrapper.find('.template-field-description').exists()).toBe(false)
    // 其他环节立即看到新的内容定义，而不是添加时的旧快照
    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.get('.configured-content-card').text()).toContain('统一内容名')
    expect(wrapper.get('.tag-options').text()).toBe('统一标签')
    // 第二个环节只改自己的环节级设置
    await wrapper.get('[data-content-item-id="item"]').trigger('click')
    await wrapper.findAll('.content-settings-detail--item input[type="checkbox"]')[0].setValue(true)
    await wrapper.findAll('.stage-card')[2].trigger('click')
    expect(wrapper.get('.configured-content-card').text()).toContain('统一内容名')
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    expect(payload.content_library).toEqual([edited])
    const first = payload.nodes[0].content![0] as any
    expect(first).toMatchObject({ content_id: 'shared', name: '统一内容名', description: '统一描述', settings: { hideDescription: true } })
    expect(first.items[0]).toMatchObject({ label: '统一题目', options: [{ id: 'tag', label: '统一标签' }], settings: { mode: 'fill', required: false, hideName: true, hideDescription: true } })
    expect(payload.nodes[1].content![0]).toMatchObject({ content_id: 'shared', name: '统一内容名', settings: { hideDescription: false } })
    expect((payload.nodes[1].content![0] as any).items[0].settings).toMatchObject({ mode: 'fill', required: true, hideName: true })
    expect((payload.nodes[1].content![0] as any).items[0].settings.hideDescription).toBeUndefined()
    expect(payload.nodes[2].content![0]).toMatchObject({ content_id: 'shared', name: '统一内容名', settings: { hideDescription: false } })
    expect((payload.nodes[2].content![0] as any).items[0].settings).toMatchObject({ mode: 'fill', required: true, hideName: false })
    expect((payload.nodes[2].content![0] as any).items[0].settings.hideDescription).toBeUndefined()
    expect(seed.items[0].options[0].label).toBe('种子标签')
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    for (const index of [0, 1, 2] as const) {
      await reopened.findAll('.stage-card')[index].trigger('click')
      expect(reopened.get('.configured-content-card').text()).toContain('统一内容名')
      expect(reopened.get('.tag-options').text()).toBe('统一标签')
      expect(reopened.find('.template-field-label').exists()).toBe(index === 2)
      expect(reopened.find('.template-field-description').exists()).toBe(index !== 0)
      if (index === 0) {
        await reopened.get('[data-content-item-id="item"]').trigger('click')
        const checked = reopened.findAll('.content-settings-detail--item input[type="checkbox"]').map(control => (control.element as HTMLInputElement).checked)
        expect(checked).toEqual([true, true, false])
      }
    }
    reopened.unmount()
  })

  it('shows the edited definition when another stage adds the same content from the library', async () => {
    // 用户上报场景：自评环节改了内容名称/描述后，上级评估环节再添加同一内容时仍显示旧快照。
    const content = { content_id: 'annual-rating', type: 'rating', name: '年度综合评级', description: '旧描述', ratingOptionId: '101', items: [{ id: '101', kind: 'rating', label: '绩效评级', hint: '' }] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({ nodes: [
      { ...mockNodes[3], content: [{ ...content, content_slot: 'fill' }] },
      { ...mockNodes[6], content: [] },
    ], content_library: [content] } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ ...content, name: '年度综合评级（调整）', description: '新描述' }])
    await wrapper.vm.$nextTick()
    await wrapper.findAll('.stage-card')[1].trigger('click')
    const candidates = wrapper.getComponent(PerformanceAssessmentContentLayers).props('availableContents') as Array<{ name: string; description: string }>
    expect(candidates).toEqual([expect.objectContaining({ name: '年度综合评级（调整）', description: '新描述' })])
    wrapper.unmount()
  })

  it('keeps reference selection accessible for existing legacy content', async () => {
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: [{ ...mockNodes[3], content: [{ content_id: 'ref-1', content_slot: 'reference', type: 'custom', name: '参考材料', description: '', items: [] }] }],
      content_library: [],
    } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.reference-entry-bar').exists()).toBe(true)
    expect(wrapper.find('.configured-content-panel').exists()).toBe(true)
  })

  it('projects confirmed assessment content into the configuration panel', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '总结内容', description: '描述', items: [{ id: 'i1', label: '本周产出', hint: '' }] }])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.configured-content-panel').text()).toContain('总结内容')
    expect(wrapper.find('.configured-content-panel').text()).toContain('本周产出')
    expect(wrapper.get('.configured-content-card__description').text()).toBe('描述')
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.get('.configured-content-card').classes()).toContain('is-selected')
    expect(wrapper.get('.configured-content-card__row').classes()).not.toContain('is-selected')
    expect(wrapper.get('.configured-content-card__row').classes()).not.toContain('is-focused')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    expect(wrapper.get('.content-settings-detail--root').text()).toContain('显示设置')
    expect(wrapper.get('.content-settings-detail--root').text()).toContain('隐藏描述')
    expect(wrapper.get('.content-settings-detail--root').text()).toContain('允许添加多个')
    expect(wrapper.get('.content-settings-detail--root').text()).not.toContain('在此环节填写')
    expect(wrapper.get('.content-settings-detail--root').text()).not.toContain('必填项设置')
    await wrapper.get('[data-content-item-id="i1"]').trigger('click')
    expect(wrapper.find('.content-settings-detail--item').exists()).toBe(true)
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('在此环节填写')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('在此环节隐藏')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('必填项设置')
    expect(wrapper.get('.content-settings-detail--item').text()).not.toContain('隐藏描述')
    expect(wrapper.get('.content-settings-detail--item').text()).not.toContain('允许添加多个')
  })
  it('persists allowMultiple in the configured content snapshot', async () => {
    const updateWorkflow = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockResolvedValue({ nodes: mockNodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    wrapper.findComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{ type: 'work_summary', name: '总结内容', description: '', items: [{ id: 'i1', label: '本周产出', hint: '' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('.configured-content-card__row').trigger('click')
    await wrapper.findAll('.content-settings-detail--root input[type="checkbox"]')[1].setValue(true)
    await (wrapper.vm as any).save()

    const payload = updateWorkflow.mock.calls[0][1]
    const content = payload.nodes.flatMap(node => node.content || []).find(item => item.name === '总结内容')
    expect(content?.settings).toEqual({ hideDescription: false, allowMultiple: true })
  })

  it('persists every configured stage instead of only the active stage', async () => {
    const updateWorkflow = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockResolvedValue({ nodes: mockNodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '首环节内容', description: '', items: [{ id: 'first-item', label: '首项', hint: '' }] }])
    await wrapper.findAll('.stage-card')[3].trigger('click')
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '当前环节内容', description: '', items: [{ id: 'current-item', label: '当前项', hint: '' }] }])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()

    const payload = updateWorkflow.mock.calls[0][1]
    expect(payload.nodes).toEqual(expect.arrayContaining([
      expect.objectContaining({ node_id: 'n1', content: [expect.objectContaining({ name: '首环节内容' })] }),
      expect.objectContaining({ node_id: 'n4', content: [expect.objectContaining({ name: '当前环节内容' })] }),
    ]))
  })


  it('keeps configured blocks independent per stage and per content tab', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)

    await wrapper.findAll('.stage-card')[0].trigger('click')
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '工作总结块', description: '', items: [{ id: 'work-item', label: '工作项', hint: '' }] }])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.configured-content-panel').text()).toContain('工作总结块')

    await wrapper.findAll('.stage-card')[1].trigger('click')
    expect(wrapper.find('.configured-content-panel').exists()).toBe(false)
    await wrapper.findAll('.template-operate__button')[0].trigger('click')
    expect(wrapper.findComponent(PerformanceAssessmentContentLayers).props('initialContents')).toEqual([])
    expect(wrapper.getComponent(PerformancePromptModal).props('open')).toBe(true)
    expect(wrapper.getComponent(PerformanceAssessmentContentLayers).props('open')).toBe(false)
    ;([...document.body.querySelectorAll('.prompt-modal__footer button')].find(button => button.textContent === '取消') as HTMLButtonElement).click()
    await wrapper.vm.$nextTick()

    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.configured-content-panel').exists()).toBe(false)
  })


  it('persists configured content and hydrates it on reopen', async () => {
    const updateWorkflow = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockResolvedValue({ nodes: mockNodes } as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '已保存总结', description: '', items: [{ id: 'saved-item', label: '已保存填写项', hint: '' }] }])
    await wrapper.vm.$nextTick()
    await (wrapper.vm as any).save()

    expect(updateWorkflow).toHaveBeenCalledWith(1, expect.objectContaining({
      nodes: expect.arrayContaining([expect.objectContaining({ node_id: 'n4', content: [expect.objectContaining({ name: '已保存总结' })] })]),
    }))

    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue({
      nodes: mockNodes.map((node) => node.node_id === 'n4' ? { ...node, content: [{ type: 'work_summary', name: '重开总结', description: '', items: [{ id: 'reopen-item', label: '重开填写项', hint: '' }] }] } : node),
    } as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[3].trigger('click')
    expect(reopened.find('.configured-content-panel').text()).toContain('重开总结')
    expect(reopened.find('.configured-content-panel').text()).toContain('重开填写项')
  })

  it('scopes root and item selection to the rendered content card', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [
      { type: 'work_summary', name: '第一块', description: '', items: [{ id: 'same-item', label: '相同填写项', hint: '' }] },
      { type: 'work_summary', name: '第二块', description: '', items: [{ id: 'same-item', label: '相同填写项', hint: '' }] },
    ])
    await wrapper.vm.$nextTick()

    const cards = wrapper.findAll('.configured-content-card')
    expect(cards).toHaveLength(2)
    await cards[0].find('.configured-content-card__row').trigger('click')
    expect(wrapper.findAll('.performance-content-selection-frame--root.is-selected')).toHaveLength(1)
    await cards[0].find('[data-content-item-id="same-item"]').trigger('click')
    expect(wrapper.findAll('.performance-content-selection-frame--item.is-selected')).toHaveLength(1)
    expect(wrapper.findAll('.performance-content-selection-frame--root.is-selected')).toHaveLength(0)
  })

  it('applies the captured work-summary root and item settings without crossing owners', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[0].trigger('click')
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '工作总结', description: '描述', items: [{ id: 'fill-item', label: '填写题名称', hint: '' }] }])
    await wrapper.vm.$nextTick()

    const card = wrapper.get('.configured-content-card')
    await card.get('.configured-content-card__row').trigger('click')
    let rootCheckboxes = wrapper.findAll('.content-settings-detail--root input[type="checkbox"]')
    expect(rootCheckboxes).toHaveLength(2)
    expect(wrapper.get('.content-settings-detail--root').text()).not.toContain('在此环节填写')

    await rootCheckboxes[0].setValue(true)
    expect(card.classes()).toContain('hides-description')
    expect(card.find('.configured-content-card__description').exists()).toBe(false)
    await rootCheckboxes[0].setValue(false)
    expect(card.classes()).not.toContain('hides-description')
    expect(card.get('.configured-content-card__description').text()).toBe('描述')

    await rootCheckboxes[1].setValue(true)
    expect(card.classes()).toContain('allows-multiple')
    expect(card.get('.configured-content-card__add-item').text()).toBe('添加')
    expect(card.find('[data-icon="AddOutlined"]').exists()).toBe(true)
    await card.get('.configured-content-card__add-item').trigger('click')
    expect(card.findAll('[data-content-item-id]')).toHaveLength(1)

    await card.get('.configured-content-card__row').trigger('click')
    rootCheckboxes = wrapper.findAll('.content-settings-detail--root input[type="checkbox"]')
    await rootCheckboxes[1].setValue(false)
    expect(card.find('.configured-content-card__add-item').exists()).toBe(false)

    await card.findAll('[data-content-item-id]')[0].trigger('click')
    let itemRadios = wrapper.findAll('.content-settings-detail--item input[type="radio"]')
    expect(itemRadios).toHaveLength(2)
    expect(wrapper.get('.content-settings-detail--item').text()).not.toContain('隐藏描述')
    expect(wrapper.get('.content-settings-detail--item').text()).not.toContain('允许添加多个')

    await itemRadios[1].setValue()
    const firstItem = card.get('[data-content-item-id="fill-item"]')
    expect(firstItem.classes()).toContain('content-renderer-item--hidden')
    expect(firstItem.find('[data-icon="VisibleLockOutlined"]').exists()).toBe(true)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(false)
    expect(firstItem.find('.performance-assessment-rich-text-field__label i').exists()).toBe(false)

    itemRadios = wrapper.findAll('.content-settings-detail--item input[type="radio"]')
    await itemRadios[0].setValue()
    expect(card.find('[data-icon="VisibleLockOutlined"]').exists()).toBe(false)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(true)

    const required = wrapper.get('.content-settings-detail--item input[type="checkbox"]')
    await required.setValue(false)
    expect(firstItem.find('.performance-assessment-rich-text-field__label i').exists()).toBe(false)
    await required.setValue(true)
    expect(firstItem.get('.performance-assessment-rich-text-field__label i').text()).toBe('*')

    await card.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    expect(wrapper.get('.content-settings-detail--root').text()).not.toContain('必填项设置')
  })

  it('applies the complete content-rule component by stage variant instead of content type', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)

    await wrapper.findAll('.stage-card')[0].trigger('click')
    layer.vm.$emit('confirm', [{ type: 'custom', name: '复用区块', description: '描述', items: [{ id: 'custom-item', label: '填写项', hint: '' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)

    await wrapper.findAll('.stage-card')[3].trigger('click')
    layer.vm.$emit('confirm', [{ type: 'work_summary', name: '非应用环节内容', description: '描述', items: [{ id: 'other-item', label: '填写项', hint: '' }] }])
    await wrapper.vm.$nextTick()
    await wrapper.get('.configured-content-card__row').trigger('click')
    expect(wrapper.find('.content-settings-detail--root').exists()).toBe(true)
    expect(wrapper.find('.text-normal__body').exists()).toBe(false)
  })

  it.each(['work_summary', 'custom'] as const)('saves and reopens evaluation %s view mode without enabling other slots or item types', async type => {
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => payload as any)
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await wrapper.findAll('.stage-card')[3].trigger('click')
    wrapper.getComponent(PerformanceAssessmentContentLayers).vm.$emit('confirm', [{
      content_id: 'evaluation-view', type, name: '查看内容', description: '', items: [
        { id: 'view', label: '查看题', hint: '', questionType: 'tag' },
        { id: 'fill', label: '填写题', hint: '', questionType: 'tag' },
      ],
    }])
    await wrapper.vm.$nextTick()
    await wrapper.get('[data-content-item-id="view"]').trigger('click')
    expect(wrapper.get('.content-settings-detail--item').text()).toContain('在此环节查看被评估人的填写结果')
    await wrapper.get('.content-settings-detail--item input[value="view"]').setValue()
    expect(wrapper.get('[data-content-item-id="view"]').find('.content-renderer-view-preview').exists()).toBe(true)
    expect(wrapper.find('.work-summary-required-setting').exists()).toBe(false)
    await wrapper.findAll('.stage-card')[6].trigger('click')
    await wrapper.findAll('.stage-card')[3].trigger('click')
    await wrapper.get('[data-content-item-id="view"]').trigger('click')
    expect((wrapper.get('.content-settings-detail--item input[value="view"]').element as HTMLInputElement).checked).toBe(true)
    await wrapper.findAll('.content-tab')[1].trigger('click')
    expect(wrapper.find('.reference-entry-bar').exists()).toBe(true)
    await (wrapper.vm as any).save()
    const payload = update.mock.calls[0][1]
    const saved = payload.nodes.find(node => node.node_id === 'n4')!.content!.find(content => content.content_slot === 'fill')!
    expect(saved.items.map(item => item.settings?.mode)).toEqual(['view', 'fill'])
    wrapper.unmount()
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(payload as any)
    const reopened = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    await reopened.findAll('.stage-card')[3].trigger('click')
    await reopened.get('[data-content-item-id="view"]').trigger('click')
    expect((reopened.get('.content-settings-detail--item input[value="view"]').element as HTMLInputElement).checked).toBe(true)
    expect(reopened.get('[data-content-item-id="view"]').find('.performance-rich-text-box').exists()).toBe(false)
    expect(reopened.get('[data-content-item-id="fill"]').find('.performance-rich-text-box').exists()).toBe(type === 'work_summary')
    reopened.unmount()
  })

  it('normalizes legacy duplicate rating items to the explicitly selected question', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [{
      type: 'rating', name: '评分评级', description: '', ratingOptionId: 'new',
      items: [{ id: 'old', label: '旧评估项', hint: '' }, { id: 'new', label: '新评估项', hint: '' }],
      options: [{ id: 'excellent', label: '优秀', color: '#3370ff' }],
    }])
    await wrapper.vm.$nextTick()

    expect(wrapper.findAll('.content-renderer-rating')).toHaveLength(1)
    expect(wrapper.get('.content-renderer-rating__header strong').text()).toBe('新评估项')
    expect(wrapper.text()).not.toContain('旧评估项')
    expect(wrapper.findAll('.content-renderer-rating__levels .performance-rating-control__option').map(item => item.text())).toEqual(['优秀'])
  })

  it('exposes captured card actions, enforces move boundaries, and deletes a configured card', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [
      { type: 'work_summary', name: 'First', description: '', items: [{ id: 'a', label: 'A', hint: '' }] },
      { type: 'rating', name: 'Second', description: '', items: [{ id: 'b', label: 'B', hint: '' }] },
    ])
    await wrapper.vm.$nextTick()

    const cards = () => wrapper.findAll('.configured-content-card')
    await cards()[0].trigger('mouseenter')
    const actions = cards()[0].findAll('.captured-actions .performance-icon-button')
    expect(actions).toHaveLength(4)
    expect(actions[0].attributes('disabled')).toBeDefined()
    expect(actions[1].attributes('disabled')).toBeUndefined()
    expect(cards()[0].find('.performance-expand-button').exists()).toBe(true)
    expect(cards()[0].find('[data-drag-handle]').exists()).toBe(true)

    await actions[1].trigger('click')
    expect(cards().map((card) => card.find('strong').text())).toEqual(['Second', 'First'])
    await cards()[0].trigger('mouseenter')
    await cards()[0].find('[aria-label="Delete content"]').trigger('click')
    expect(cards()).toHaveLength(1)
    expect(cards()[0].find('strong').text()).toBe('First')
  })
  it('reorders different-height content cards through the shared sortable list', async () => {
    const wrapper = mount(PerformanceTemplateContentSettings, { props: { templateId: 1 } })
    await flushPromises()
    const layer = wrapper.findComponent(PerformanceAssessmentContentLayers)
    layer.vm.$emit('confirm', [
      { type: 'work_summary', name: 'Short card', description: '', items: [{ id: 'a', label: 'A', hint: '' }] },
      { type: 'rating', name: 'Expanded card', description: 'More details', items: [{ id: 'b', label: 'B', hint: '' }, { id: 'c', label: 'C', hint: '' }] },
    ])
    await wrapper.vm.$nextTick()

    const cards = wrapper.findAll('.configured-content-card')
    cards.forEach((card, index) => {
      vi.spyOn(card.element, 'getBoundingClientRect').mockReturnValue({
        top: index === 0 ? 0 : 64,
        left: 0,
        right: 800,
        bottom: index === 0 ? 56 : 160,
        width: 800,
        height: index === 0 ? 56 : 96,
        x: 0,
        y: index === 0 ? 0 : 64,
        toJSON: () => ({}),
      } as DOMRect)
    })

    await cards[0].trigger('mouseenter')
    await cards[0].find('[data-drag-handle]').trigger('pointerdown', { button: 0, pointerId: 10, clientX: 20, clientY: 20 })
    window.dispatchEvent(pointerEvent('pointermove', { pointerId: 10, clientX: 20, clientY: 100 }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.configured-content-sortable-list [data-sortable-placeholder]').exists()).toBe(true)
    window.dispatchEvent(pointerEvent('pointerup', { pointerId: 10, clientX: 20, clientY: 100 }))
    await wrapper.vm.$nextTick()

    expect(wrapper.findAll('.configured-content-card').map((card) => card.find('strong').text())).toEqual(['Expanded card', 'Short card'])
  })
})
