import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { performanceReviewQuestionApi, performanceTagFillQuestionApi, performanceTemplateApi } from '@/api/performance'
import PerformanceConfiguredContentBlock from '@/components/performance/PerformanceConfiguredContentBlock.vue'
import PerformancePromptModal from '@/components/performance/PerformancePromptModal.vue'
import PerformanceTemplateCreate from './PerformanceTemplateCreate.vue'

const push = vi.fn()
const routeState = vi.hoisted(() => ({ query: {} as Record<string, string> }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push, currentRoute: { get value() { return { query: routeState.query } } } }) }))

function mountView() {
  return mount(PerformanceTemplateCreate, {
    global: { stubs: { 'el-icon': { template: '<span><slot /></span>' } } },
  })
}

beforeEach(() => {
  vi.restoreAllMocks()
  push.mockReset()
  routeState.query = {}
  localStorage.clear()
  vi.spyOn(performanceReviewQuestionApi, 'list').mockResolvedValue([])
  vi.spyOn(performanceTagFillQuestionApi, 'options').mockResolvedValue([])
  vi.spyOn(performanceTemplateApi, 'create').mockResolvedValue({ template_id: 901, name: '新的模板' })
  vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
    template_id: 901,
    usage_summary: { cycle_count: 0, project_count: 0 },
    editable_scope: { workflow: true, data_write_settings: true, reference_and_prompt_content: true },
    nodes: [],
  })
})

describe('PerformanceTemplateCreate', () => {
  it('renders the reference header and body order', () => {
    const wrapper = mountView()
    expect(wrapper.find('.full-screen-modal-header-title').text()).toBe('新建绩效模板')
    expect(wrapper.find('.full-screen-modal-header-back').text()).toContain('返回')
    expect(wrapper.find('.full-screen-modal-header-back-icon path').attributes('d')).toContain('M1.293 11.293')
    expect(wrapper.findAll('.basic-info-form > .form-item').map(item => item.find('.field-label').exists() ? item.find('.field-label').text() : item.find('.calculation-heading').text())).toEqual(['模板语言', '名称*', '描述', '配置「计算规则」'])
    expect(wrapper.find('.full-screen-modal-header .step-flow').exists()).toBe(true)
    expect(wrapper.findAll('.language-options input[type="checkbox"]')).toHaveLength(2)
    const chinese = wrapper.get('.language-options label:first-child')
    expect(chinese.get('input').element.checked).toBe(true)
    expect(chinese.get('input').element.disabled).toBe(true)
    expect(chinese.text()).toBe('中文')
    expect(wrapper.find('.calculation-options').exists()).toBe(false)
  })

  it('keeps workflow header actions right-aligned as shared 80px buttons', async () => {
    const wrapper = mountView()
    await wrapper.get('[aria-label="模板名称"]').setValue('新的模板')
    await wrapper.get('.next-button').trigger('click')

    expect(wrapper.find('.full-screen-modal-header-actions').exists()).toBe(true)
    expect(wrapper.find('.previous-button').text()).toBe('上一步')
    expect(wrapper.find('.next-button').text()).toBe('下一步')
    expect(wrapper.find('.full-screen-modal-header-actions').attributes('style')).toBeUndefined()
  })

  it('returns to the template list from the header back action and changes title after next', async () => {
    const wrapper = mountView()
    expect(wrapper.find('.full-screen-modal-header-title').text()).toBe('新建绩效模板')
    await wrapper.get('.full-screen-modal-header-back').trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'PerformanceTemplates' })

    const nextWrapper = mountView()
    await nextWrapper.get('[aria-label="模板名称"]').setValue('新的模板')
    await nextWrapper.get('.next-button').trigger('click')
    expect(nextWrapper.find('.full-screen-modal-header-title').text()).toBe('编辑绩效模板')
    expect(performanceTemplateApi.create).toHaveBeenCalledWith(expect.objectContaining({ name: '新的模板' }))
    expect(localStorage.getItem('performance-template-draft')).toContain('"templateId":901')
  })

  it('loads and updates an existing template without creating a duplicate', async () => {
    routeState.query = { template_id: '42' }
    vi.spyOn(performanceTemplateApi, 'get').mockResolvedValue({
      template_id: 42,
      name: '已有模板',
      description: '已有描述',
      language: 'zh-CN',
      english_enabled: true,
      calculation_enabled: false,
      selected_rules: [],
      status: 'DRAFT',
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-01T00:00:00Z',
    })
    const update = vi.spyOn(performanceTemplateApi, 'update').mockResolvedValue({
      template_id: 42,
      name: '修改后的模板',
      description: '已有描述',
      language: 'zh-CN',
      english_enabled: true,
      calculation_enabled: false,
      selected_rules: [],
      status: 'DRAFT',
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-31T00:00:00Z',
    })

    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.find('.full-screen-modal-header-title').text()).toBe('编辑绩效模板')
    expect((wrapper.get('[aria-label="模板名称"]').element as HTMLInputElement).value).toBe('已有模板')
    expect((wrapper.get('[aria-label="模板描述"]').element as HTMLTextAreaElement).value).toBe('已有描述')

    await wrapper.get('[aria-label="模板名称"]').setValue('修改后的模板')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()

    expect(update).toHaveBeenCalledWith(42, expect.objectContaining({ name: '修改后的模板' }))
    expect(update.mock.calls[0][1]).not.toHaveProperty('configuration_completed')
    expect(performanceTemplateApi.create).not.toHaveBeenCalled()
    expect(wrapper.find('.full-screen-modal-header-title').text()).toBe('编辑绩效模板')
    expect(wrapper.find('.basic-info-panel').exists()).toBe(false)
  })

  it('changes the final header action to save and persists the template through the real update API', async () => {
    routeState.query = { template_id: '42', step: 'content' }
    vi.spyOn(performanceTemplateApi, 'get').mockResolvedValue({
      template_id: 42,
      name: '已有模板',
      description: '已有描述',
      language: 'zh-CN',
      english_enabled: false,
      calculation_enabled: false,
      selected_rules: [],
      status: 'DRAFT',
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-01T00:00:00Z',
    })
    const update = vi.spyOn(performanceTemplateApi, 'update').mockResolvedValue({
      template_id: 42,
      name: '已有模板',
      description: '已有描述',
      language: 'zh-CN',
      english_enabled: false,
      calculation_enabled: false,
      selected_rules: [],
      status: 'DRAFT',
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-09-02T00:00:00Z',
    })
    vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockResolvedValue({ nodes: [] } as any)

    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.get('.next-button').text()).toBe('下一步')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.next-button').text()).toBe('保存')
    update.mockRejectedValueOnce({ response: { data: { detail: { message: '模板保存失败' } } } })
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(push).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('模板保存失败')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()

    expect(update).toHaveBeenCalledWith(42, expect.objectContaining({ name: '已有模板', configuration_completed: true }))
    expect(push).toHaveBeenCalledWith({ name: 'PerformanceTemplates' })
  })


  it('edits a used template prompt without copying locked settings into the library and shows the reason if saving fails', async () => {
    routeState.query = { template_id: '42', step: 'content' }
    vi.spyOn(performanceTemplateApi, 'get').mockResolvedValue({
      template_id: 42, name: '已使用模板', description: '', language: 'zh-CN', english_enabled: false,
      calculation_enabled: false, selected_rules: [], status: 'active', created_at: '', updated_at: '',
    })
    const shared = { content_id: 'shared', type: 'work_summary' as const, name: '工作总结', description: '', items: [{ id: 'q', kind: 'fill' as const, label: '填写题', hint: '' }] }
    const local = { ...shared, content_slot: 'fill' as const, settings: { allowMultiple: true }, items: [{ ...shared.items[0], settings: { mode: 'hidden' as const, required: false } }] }
    const prompt = { content_id: 'notice', type: 'prompt' as const, name: '提示', description: '', items: [], prompt: { title: '提示', content: '原提示', color: '#3B82F6', scope: 'all' as const } }
    const node = { node_id: 'summary', node_type: 'work_summary', name: '工作总结', description: '', order: 1, executor_types: ['SUBJECT'], executor_label: '被评估人', evaluation_type: 'SINGLE' as const, include_final_result: true, system: false, allow_invite_other_executors: false, invite_executor_scope: 'ALL' as const, invite_executor_types: [], require_previous_node_completion: false, content: [local, { ...prompt, content_slot: 'fill' as const }], content_bindings: { fill: ['shared', 'notice'] } }
    const workflow = { template_id: 42, usage_summary: { cycle_count: 1, project_count: 1 }, editable_scope: { workflow: false, data_write_settings: false, reference_and_prompt_content: true }, nodes: [node], content_library: [shared, prompt] }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(workflow)
    const reason = '模板使用的项目启动中，暂不能修改模板'
    const updateWorkflow = vi.spyOn(performanceTemplateApi, 'updateWorkflow')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: reason } } })
      .mockImplementation(async (_, payload) => ({ ...workflow, ...payload }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.stage-card').trigger('click')
    const [business, notice] = wrapper.findAllComponents(PerformanceConfiguredContentBlock)
    expect(business.props('writeSettingsDisabled')).toBe(true)
    await business.get('.configured-content-card__row').trigger('click')
    const [, allowMultiple] = wrapper.get('.content-settings-detail--root').findAll('input')
    expect(allowMultiple.element.disabled).toBe(true)
    expect(allowMultiple.element.checked).toBe(true)
    notice.vm.$emit('edit')
    await wrapper.vm.$nextTick()
    const modal = wrapper.getComponent(PerformancePromptModal)
    expect(modal.props('open')).toBe(true)
    modal.vm.$emit('save', { ...prompt.prompt, content: '已修改提示' })

    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    const payload = updateWorkflow.mock.calls[0][1]
    expect(payload.content_library?.[0]).toEqual(shared)
    expect(payload.nodes[0].content?.[0]).toMatchObject(local)
    expect(payload.content_library?.[1].prompt?.content).toBe('已修改提示')
    expect(payload.nodes[0].content?.[1].prompt?.content).toBe('已修改提示')
    expect(wrapper.get('[role="alert"]').text()).toBe(reason)
    expect(wrapper.get('.next-button').text()).toBe('下一步')

    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(updateWorkflow.mock.calls[1][1].content_library?.[1].prompt?.content).toBe('已修改提示')
    expect(wrapper.get('.next-button').text()).toBe('保存')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('previews a library deletion without writing, then saves removal from all bound stages', async () => {
    routeState.query = { template_id: '42', step: 'content' }
    const template = { template_id: 42, name: '待测试模板', description: '', language: 'zh-CN', english_enabled: false, calculation_enabled: false, selected_rules: [], status: 'DRAFT', created_at: '', updated_at: '' } as const
    vi.spyOn(performanceTemplateApi, 'get').mockResolvedValue({ ...template, selected_rules: [] })
    vi.spyOn(performanceTemplateApi, 'update').mockResolvedValue({ ...template, selected_rules: [] })
    const item = { content_id: 'shared', type: 'custom' as const, name: '待删除评估内容', description: '', items: [{ id: 'q', label: '填写题', hint: '' }] }
    const other = { ...item, content_id: 'other', name: '保留评估内容' }
    const stage = { node_id: 'stage', node_type: 'evaluation', name: '评估', description: '', order: 1, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE' as const, include_final_result: true, system: false, allow_invite_other_executors: false, invite_executor_scope: 'ALL' as const, invite_executor_types: [], require_previous_node_completion: false }
    const workflow = {
      template_id: 42,
      usage_summary: { cycle_count: 0, project_count: 0 },
      editable_scope: { workflow: true, data_write_settings: true, reference_and_prompt_content: true },
      content_library: [item, other],
      nodes: [
        { ...stage, content: [item, other], content_bindings: { fill: ['shared', 'other'] } },
        { ...stage, node_id: 'second', order: 2, include_final_result: false, content: [item], content_bindings: { fill: ['shared'] } },
      ],
    }
    vi.mocked(performanceTemplateApi.getWorkflow).mockResolvedValue(workflow)
    const updateWorkflow = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_, payload) => ({ ...workflow, ...payload }))
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('.all-content-button').trigger('click')
    document.body.querySelector<HTMLButtonElement>('button[aria-label="删除待删除评估内容"]')!.click()
    await flushPromises()
    const confirm = [...document.body.querySelectorAll<HTMLButtonElement>('.performance-anchored-confirm button')].find(button => button.textContent?.trim() === '删除')
    expect(confirm).toBeDefined()
    confirm!.click()
    await flushPromises()
    expect(document.body.querySelector('button[aria-label="删除待删除评估内容"]')).toBeNull()
    expect(updateWorkflow).not.toHaveBeenCalled()

    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.next-button').text()).toBe('保存')
    expect(wrapper.find('.full-screen-modal-content').text()).toContain('保留评估内容')
    expect(wrapper.find('.full-screen-modal-content').text()).not.toContain('待删除评估内容')
    expect(updateWorkflow).not.toHaveBeenCalled()

    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(updateWorkflow).toHaveBeenCalledTimes(1)
    const payload = updateWorkflow.mock.calls[0][1]
    expect(payload.deleted_content_ids).toEqual(['shared'])
    expect(payload.content_library?.map(content => content.content_id)).toEqual(['other'])
    expect(payload.nodes.map(node => node.content_bindings?.fill)).toEqual([['other'], []])
    expect(payload.nodes.flatMap(node => node.content?.map(content => content.content_id))).toEqual(['other'])
    expect(push).toHaveBeenCalledWith({ name: 'PerformanceTemplates' })
    wrapper.unmount()
  })

  it('leaves a new template unfinished when exiting after basic information', async () => {
    const update = vi.spyOn(performanceTemplateApi, 'update')
    const wrapper = mountView()
    await wrapper.get('[aria-label="模板名称"]').setValue('中途退出模板')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    await wrapper.get('.full-screen-modal-header-back').trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'PerformanceTemplates' })
    expect(performanceTemplateApi.create).toHaveBeenCalledWith(expect.not.objectContaining({ configuration_completed: true }))
    expect(update).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('requires a name without calling the create API', async () => {
    const wrapper = mountView()
    await wrapper.get('.next-button').trigger('click')
    expect(wrapper.text()).toContain('名称为必填')
    expect(performanceTemplateApi.create).not.toHaveBeenCalled()
  })

  it.each(['11', '半年度绩效评估（2026模板）', '全年度绩效评估', '半年度绩效评估'])(
    'allows the backend to create the former demo name: %s', async name => {
      const wrapper = mountView()
      await wrapper.get('[aria-label="模板名称"]').setValue(name)
      await wrapper.get('.next-button').trigger('click')
      await flushPromises()
      expect(performanceTemplateApi.create).toHaveBeenCalledWith(expect.objectContaining({ name }))
      expect(wrapper.find('.basic-info-panel').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('该模板名称已存在，请重新输入')
      wrapper.unmount()
    },
  )

  it.each(['string', 'object'])( 'shows a real server duplicate and allows retry after renaming: %s', async format => {
    const message = '该模板名称已存在，请重新输入'
    vi.mocked(performanceTemplateApi.create).mockRejectedValueOnce({ response: { status: 409, data: {
      detail: format === 'string' ? message : { code: 'PERFORMANCE_TEMPLATE_NAME_DUPLICATE', message },
    } } })
    const wrapper = mountView()
    await wrapper.get('[aria-label="模板名称"]').setValue('全年度绩效评估')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(performanceTemplateApi.create).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.field-error').text()).toBe(message)
    expect(wrapper.find('.basic-info-panel').exists()).toBe(true)
    expect(localStorage.getItem('performance-template-draft')).toBeNull()
    await wrapper.get('[aria-label="模板名称"]').setValue('全年度绩效评估新版')
    await wrapper.get('.next-button').trigger('click')
    await flushPromises()
    expect(performanceTemplateApi.create).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.basic-info-panel').exists()).toBe(false)
    wrapper.unmount()
  })

  it('requires a rule after enabling calculation rules', async () => {
    const wrapper = mountView()
    await wrapper.get('[aria-label="模板名称"]').setValue('新的模板')
    await wrapper.get('[aria-label="配置计算规则"]').trigger('click')
    expect(wrapper.find('.step-flow').text()).toContain('计算规则')
    await wrapper.get('.next-button').trigger('click')
    expect(wrapper.text()).toContain('如果开启计算规则配置，则至少配置一个计算规则')
    await wrapper.get('.option-row input').setValue(true)
    await wrapper.get('.next-button').trigger('click')
    expect(wrapper.find('.basic-info-panel').exists()).toBe(false)
    expect(localStorage.getItem('performance-template-draft')).toContain('新的模板')
  })
})



