import { config, flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { performanceTemplateApi, type PerformanceWorkflowNode } from '@/api/performance'
import { createMemoryHistory, createRouter } from 'vue-router'
import PerformanceTemplateCreate from './PerformanceTemplateCreate.vue'
import PerformanceTemplateWorkflowSettings from './PerformanceTemplateWorkflowSettings.vue'
import PerformanceWorkflowStageIcon from './PerformanceWorkflowStageIcon.vue'
import PerformanceInfoPopover from '@/components/performance/PerformanceInfoPopover.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import workflowSource from './PerformanceTemplateWorkflowSettings.vue?raw'
import infoPopoverSource from '@/components/performance/PerformanceInfoPopover.vue?raw'
import executorFieldSource from '@/components/performance/WorkflowExecutorField.vue?raw'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import textFieldSource from '@/components/performance/PerformanceTextField.vue?raw'

config.global.stubs = { Teleport: true }

describe('PerformanceTemplateWorkflowSettings', () => {
  it('opens the workflow template menu on hover and shows a non-destructive replacement confirmation', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { attachTo: document.body })
    const entry = wrapper.get('button.template-entry')
    const initialNodes = wrapper.findAll('.stage-node').map(node => node.text())
    expect(entry.find('svg').exists()).toBe(true)
    expect(entry.attributes('aria-expanded')).toBe('false')

    await entry.trigger('mouseenter')
    expect(entry.attributes('aria-expanded')).toBe('true')
    await entry.trigger('mouseleave')
    await wrapper.get('.performance-popover').trigger('mouseenter')
    const option = wrapper.get('[role="menuitem"]')
    expect(option.text()).toBe('360° 评估最佳实践模板')
    expect(option.get('svg[data-icon="WorkflowTemplateDocument"]').findAll('path')).toHaveLength(3)
    await option.trigger('click')
    expect(entry.attributes('aria-expanded')).toBe('false')
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    const dialog = wrapper.get('[role="alertdialog"]')
    expect(dialog.text()).toContain('使用新模板后，现有评估流程将会被替换，确定使用吗？')
    expect(dialog.get('.performance-confirm-dialog__title svg').attributes('data-icon')).toBe('WarningFilled')
    const confirm = dialog.get('button.performance-button--primary')
    expect(confirm.text()).toBe('确定')
    expect(confirm.find('svg').exists()).toBe(false)
    expect(confirm.attributes('aria-disabled')).toBe('true')
    await confirm.trigger('click')
    expect(wrapper.getComponent(PerformanceConfirmDialog).emitted('confirm')).toBeUndefined()
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(true)
    await dialog.get('.performance-confirm-dialog__button--cancel').trigger('click')
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(false)
    expect(wrapper.findAll('.stage-node').map(node => node.text())).toEqual(initialNodes)
    expect(document.activeElement).toBe(entry.element)

    await entry.trigger('keydown', { key: 'ArrowDown' })
    expect(document.activeElement).toBe(wrapper.get('[role="menuitem"]').element)
    await wrapper.get('[role="menuitem"]').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    expect(document.activeElement).toBe(entry.element)
    wrapper.unmount()
  })

  it.each([{ cycle_count: 1, project_count: 0 }, { cycle_count: 0, project_count: 0 }])('locks used node structure while saving both appeal text leaves %o', async usage_summary => {
    const nodes = [
      { node_id: 'final', node_type: 'evaluation', name: '终评', description: '', order: 1, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', include_final_result: true, system: false },
      { node_id: 'appeal', node_type: 'result_reconsideration', name: '复议处理', description: '', order: 2, executor_types: ['HRBP'], executor_label: 'HRBP', include_final_result: false, system: false, appeal_prompt_content: '原提示', appeal_reason_instruction: '原说明' },
    ] as PerformanceWorkflowNode[]
    const get = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({ template_id: 1, nodes, usage_summary, editable_scope: { workflow: false, data_write_settings: false, reference_and_prompt_content: true } })
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({ ...payload, template_id: 1, usage_summary }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 1 } })
    await flushPromises()
    expect(wrapper.find('.delete-node').exists()).toBe(false)
    expect(wrapper.get('button.template-entry').attributes('disabled')).toBeDefined()
    await wrapper.get('.flow-connector').trigger('focus')
    expect(wrapper.find('.stage-popover').exists()).toBe(false)
    await wrapper.findAll('.stage-node')[1].trigger('click')
    expect((wrapper.get('.panel-scroll input').element as HTMLInputElement).disabled).toBe(true)
    await wrapper.get('.appeal-prompt-edit').trigger('click')
    await wrapper.get('#appeal-prompt-input').setValue('新提示')
    await wrapper.get('#appeal-reason-instruction-input').setValue('新说明')
    await wrapper.get('.appeal-button--primary').trigger('click')
    await (wrapper.vm as any).save()
    expect(update.mock.calls.at(-1)![1].nodes[0]).toEqual(nodes[0])
    expect(update.mock.calls.at(-1)![1].nodes[1]).toEqual({ ...nodes[1], appeal_prompt_content: '新提示', appeal_reason_instruction: '新说明' })
    wrapper.unmount()
    get.mockRestore()
    update.mockRestore()
  })

  it('keeps the right-panel title at the standard node label after a custom name edit', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('评估型环节'))

    await evaluationNode?.trigger('click')
    expect(wrapper.get('.panel-title').text()).toBe('评估型环节')
    await wrapper.get('.panel-scroll input').setValue('自定义评估名称')

    expect(wrapper.get('.panel-title').text()).toBe('评估型环节')
    expect((wrapper.get('.panel-scroll input').element as HTMLInputElement).value).toBe('自定义评估名称')
  })

  it('preserves the panel content width by removing native scrollbar occupation', () => {
    expect(workflowSource).toContain('.panel-scroll{flex:1 1 auto;min-height:0;overflow:auto;scrollbar-width:none}')
    expect(workflowSource).toContain('.panel-scroll::-webkit-scrollbar{width:0;height:0}')
    expect(workflowSource).toContain('.config-panel{display:flex;flex-direction:column;overflow:hidden}')
  })

  it('renders the icon and title in one row with an independent executor row', () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const resultNode = wrapper.findAll('.stage-node').find(node => node.text().includes('绩效结果查看环节'))

    expect(resultNode?.find('.node-title-row').find('.node-title').text()).toBe('绩效结果查看环节')
    expect(resultNode?.find('.node-title-row').find('.node-icon').exists()).toBe(true)
    expect(resultNode?.find('.node-executor').text()).toBe('执行人：被评估人')
    expect(resultNode?.element.children[0].classList.contains('node-title-row')).toBe(true)
    expect(resultNode?.element.children[1].classList.contains('node-executor')).toBe(true)
    expect(workflowSource).toContain('width:max-content')
    expect(workflowSource).toContain('text-overflow:ellipsis')
  })

  it('reuses the subject executor field and renders a default-off confirmation switch for result view', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const resultNode = wrapper.findAll('.stage-node').find(node => node.text().includes('绩效结果查看环节'))

    await resultNode?.trigger('click')

    expect(wrapper.findAll('.workflow-fixed-executor-field')).toHaveLength(1)
    expect(wrapper.get('.performance-executor-tag').text()).toBe('被评估人')
    const confirmationSwitch = wrapper.get('.subject-confirm-setting .performance-switch')
    expect(confirmationSwitch.attributes('aria-checked')).toBe('false')

    await confirmationSwitch.trigger('click')
    expect(confirmationSwitch.attributes('aria-checked')).toBe('true')
  })

  it('blocks next when two nodes are marked as final results', async () => {
    const nodes: PerformanceWorkflowNode[] = [
      { node_id: 'evaluation-1', node_type: 'evaluation', name: '评估环节一', description: '', order: 1, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE', include_final_result: true, system: false, allow_invite_other_executors: false, invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false },
      { node_id: 'evaluation-2', node_type: 'evaluation', name: '评估环节二', description: '', order: 2, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE', include_final_result: true, system: false, allow_invite_other_executors: false, invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false },
    ]
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({ template_id: 98, usage_summary: { cycle_count: 0, project_count: 0 }, nodes })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow')
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 98 } })
    await flushPromises()
    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
    expect(wrapper.get('.workflow-validation-error span:last-child').text()).toBe('请且仅请选择一个环节作为最终结果')
    expect(updateSpy).not.toHaveBeenCalled()
    expect(wrapper.emitted('next')).toBeUndefined()
    wrapper.unmount()
    getSpy.mockRestore()
    updateSpy.mockRestore()
  })

  it('switches the evaluation card icon with the assignee without requiring a selected manager level', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.stage-node').trigger('click')
    expect(wrapper.get('.node-icon svg').attributes('data-icon')).toBe('WorkflowLineManager')
    for (const [label, icon] of [
      ['被评估人', 'WorkflowEvaluation'], ['360°评估人', 'WorkflowReview360'],
      ['虚线上级', 'WorkflowDottedManager'], ['实线上级', 'WorkflowLineManager'],
    ]) {
      await wrapper.get('.ud__select__selector').trigger('mouseenter')
      await wrapper.findAll('.executor-option').find(option => option.text() === label)!.trigger('click')
      expect(wrapper.get('.stage-node.selected .node-icon svg').attributes('data-icon')).toBe(icon)
    }
    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：--')
    wrapper.unmount()
  })

  it('blocks next with an ordered, collapsible list and rechecks without saving', async () => {
    const get = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 99, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: [],
    })
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 99, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 99 } })
    await flushPromises()
    await wrapper.findAll('button.flow-connector')[1].trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text() === '360°邀请环节')!.trigger('click')
    await wrapper.vm.save()
    expect(wrapper.findAll('.workflow-validation-error span:last-child').map(row => row.text())).toEqual([
      '「绩效结果查看环节」必须紧接在工作总结型、评估型、校准型或结果沟通环节之后',
      '请至少指定 1 个最终结果的评估型环节',
      expect.stringContaining('该环节后并没有 360° 评估环节'),
    ])
    expect(wrapper.emitted('next')).toBeUndefined()
    await wrapper.get('.errors-toggle').trigger('click')
    expect(wrapper.get('.errors-toggle').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('.errors-body').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('.errors-count').text()).toBe('（3处设置需调整）')
    await wrapper.get('.errors-check').trigger('click')
    expect(wrapper.get('.errors-toggle').attributes('aria-expanded')).toBe('true')
    expect(update).not.toHaveBeenCalled()

    await wrapper.get('.stage-node').trigger('click')
    await wrapper.get('.final-result-row .performance-switch').trigger('click')
    await wrapper.findAll('button.flow-connector')[2].trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text() === '评估型环节')!.trigger('click')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')!.trigger('click')
    await wrapper.get('.errors-check').trigger('click')
    expect(wrapper.find('.workflow-errors').exists()).toBe(false)
    expect(update).not.toHaveBeenCalled()
    await wrapper.vm.save()
    expect(update).toHaveBeenCalledOnce()
    expect(wrapper.emitted('next')).toHaveLength(1)
    wrapper.unmount()
    get.mockRestore()
    update.mockRestore()
  })

  it('saves a workflow with result communication immediately before result view', async () => {
    const get = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 99, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: [],
    })
    const update = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 99, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 99 } })
    await flushPromises()
    await wrapper.get('.stage-node').trigger('click')
    await wrapper.get('.final-result-row .performance-switch').trigger('click')
    await wrapper.findAll('button.flow-connector')[1].trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text() === '结果沟通环节')!.trigger('click')
    await wrapper.vm.save()

    expect(wrapper.find('.workflow-errors').exists()).toBe(false)
    expect(update).toHaveBeenCalledOnce()
    expect(update.mock.calls[0][1].nodes.map(node => node.node_type)).toEqual(['evaluation', 'result_communication', 'result_view'])
    expect(wrapper.emitted('next')).toHaveLength(1)
    wrapper.unmount()
    get.mockRestore()
    update.mockRestore()
  })

  it('normalizes and persists result-view subject confirmation through the workflow API', async () => {
    const nodes: PerformanceWorkflowNode[] = [
      {
        node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 1,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE',
        include_final_result: true, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
        subject_confirm_required: true, content_page_name: '自定义填写页面',
      },
      {
        node_id: 'result-view-1', node_type: 'result_view', name: '绩效结果查看环节', description: '', order: 2,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: null,
        include_final_result: false, system: true, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
        subject_confirm_required: true, content_page_name: '自定义填写页面',
      },
    ]
    vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 97, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 97, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 97 } })
    await flushPromises()
    await wrapper.findAll('.stage-node')[1].trigger('click')

    expect(wrapper.get('.subject-confirm-setting .performance-switch').attributes('aria-checked')).toBe('true')
    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()

    expect(updateSpy.mock.calls[0][1].nodes[0].content_page_name).toBe('自定义填写页面')
    expect(updateSpy.mock.calls[0][1].nodes[1].content_page_name).toBe('自定义填写页面')
    expect(updateSpy.mock.calls[0][1].nodes[0].subject_confirm_required).toBe(false)
    expect(updateSpy.mock.calls[0][1].nodes[1]).toMatchObject({
      executor_label: '被评估人', executor_types: ['SUBJECT'], subject_confirm_required: true,
    })
  })

  it('applies fixed evaluation defaults and the executor-specific final-result behavior', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('评估型环节'))

    await evaluationNode?.trigger('click')
    const finalResultSwitch = wrapper.get('.final-result-row .performance-switch')
    await finalResultSwitch.trigger('click')
    expect(finalResultSwitch.attributes('aria-checked')).toBe('true')

    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '被评估人')?.trigger('click')

    const evaluationRadios = wrapper.findAll('.evaluation-type-row input[type="radio"]')
    expect((evaluationRadios[0].element as HTMLInputElement).checked).toBe(true)
    expect((evaluationRadios[1].element as HTMLInputElement).checked).toBe(false)
    expect(evaluationRadios.every(radio => (radio.element as HTMLInputElement).disabled)).toBe(true)
    expect(evaluationRadios).toHaveLength(2)
    expect(new Set(evaluationRadios.map(radio => radio.attributes('name'))).size).toBe(1)
    expect(wrapper.get('[aria-label="评估类型"]').findAll('[data-icon="InfoOutlined"]')).toHaveLength(2)
    expect(wrapper.get('.final-result-row .performance-switch').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.final-result-row .performance-switch').attributes('aria-checked')).toBe('false')

    await wrapper.get('.final-result-switch-anchor').trigger('mouseenter')
    vi.advanceTimersByTime(137)
    await wrapper.vm.$nextTick()
    const restrictedInfo = wrapper.findAllComponents(PerformanceInfoPopover).find(component => component.props('content') === '执行人为被评估人时无法开启此功能。')
    expect(restrictedInfo?.props('variant')).toBe('disabled-action')
    expect(restrictedInfo?.props('width')).toBe('auto')
    vi.advanceTimersByTime(1)
    await wrapper.vm.$nextTick()
    expect(restrictedInfo?.props('delay')).toBe(138)

    await wrapper.get('.final-result-switch-anchor').trigger('mouseleave')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')

    expect(wrapper.findAll('.evaluation-type-row input[type="radio"]').every(radio => (radio.element as HTMLInputElement).disabled)).toBe(true)
    expect((wrapper.get('.evaluation-type-row input[type="radio"][value="SINGLE"]').element as HTMLInputElement).checked).toBe(false)
    expect((wrapper.get('.evaluation-type-row input[type="radio"][value="MULTI"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('.final-result-row .performance-switch').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.final-result-row .performance-switch').attributes('aria-checked')).toBe('false')

    await wrapper.get('.final-result-switch-anchor').trigger('mouseenter')
    vi.advanceTimersByTime(138)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceInfoPopover).some(component => component.props('content') === '执行人为360°评估人时无法开启此功能。')).toBe(true)

    await wrapper.get('.final-result-switch-anchor').trigger('mouseleave')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '实线上级')?.trigger('click')

    expect(wrapper.findAll('.evaluation-type-row input[type="radio"]').every(radio => (radio.element as HTMLInputElement).disabled)).toBe(true)
    expect((wrapper.get('.evaluation-type-row input[type="radio"][value="SINGLE"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('.final-result-row .performance-switch').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.final-result-row .performance-switch').attributes('aria-checked')).toBe('false')
    await wrapper.get('.final-result-row .performance-switch').trigger('click')
    expect(wrapper.get('.final-result-row .performance-switch').attributes('aria-checked')).toBe('true')
    expect(wrapper.get('.final-result-help').text()).toBe('设置了最终绩效结果的环节必须在评估内容中添加评估型问题')
    expect(workflowSource).toContain('.final-result-help{width:var(--performance-multi-executor-width)')
    expect(workflowSource).toContain('margin-top:var(--spacing-1)')

    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '虚线上级')?.trigger('click')

    expect(wrapper.findAll('.evaluation-type-row input[type="radio"]').every(radio => !(radio.element as HTMLInputElement).disabled)).toBe(true)
    expect((wrapper.get('.evaluation-type-row input[type="radio"][value="SINGLE"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('.final-result-row .performance-switch').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.final-result-row .performance-switch').attributes('aria-checked')).toBe('false')
    expect(wrapper.find('.final-result-help').exists()).toBe(false)
    await wrapper.get('.evaluation-type-row input[type="radio"][value="MULTI"]').setValue(true)
    expect((wrapper.get('.evaluation-type-row input[type="radio"][value="MULTI"]').element as HTMLInputElement).checked).toBe(true)

    await wrapper.get('.final-result-switch-anchor').trigger('mouseenter')
    vi.advanceTimersByTime(138)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceInfoPopover).some(component => component.props('content') === '执行人为虚线上级时无法开启此功能。')).toBe(true)

    wrapper.unmount()
    vi.useRealTimers()
  })

  it('updates the flow node executor label when manager levels are selected', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('评估型环节'))!
    await evaluationNode.trigger('click')

    const inputs = wrapper.get('.sub-options').findAll('.ud__checkbox__input')
    await inputs[1].setValue(true)

    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：直属上级、隔 1 级上级')
    expect(wrapper.get('.stage-node.selected .node-executor').text()).not.toContain('实线上级')
  })

  it('keeps result reconsideration stage display as the business executor label', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.findAll('.flow-connector')[2].trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text() === '结果复议处理')?.trigger('click')
    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：复议处理人')
    wrapper.unmount()
  })

  it('shows an empty executor when no manager level is selected', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('评估型环节'))!
    await evaluationNode.trigger('click')

    const input = wrapper.get('.sub-options .ud__checkbox__input')
    await input.setValue(false)

    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：--')
  })

  it('updates the result-communication flow node executor label when manager levels are selected', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('结果沟通'))?.trigger('click')
    await wrapper.get('.stage-node.selected').trigger('click')

    const inputs = wrapper.get('.sub-options').findAll('.ud__checkbox__input')
    await inputs[1].setValue(true)

    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：直属上级、隔 1 级上级')
    expect(wrapper.get('.stage-node.selected .node-executor').text()).not.toContain('实线上级')
  })

  it('shows an empty result-communication executor when no manager level is selected', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('结果沟通'))?.trigger('click')
    await wrapper.get('.stage-node.selected').trigger('click')

    const input = wrapper.get('.sub-options .ud__checkbox__input')
    await input.setValue(false)

    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：--')
  })

  it('renders the captured real-line manager options with the selected state', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('评估型环节'))

    await evaluationNode?.trigger('click')

    const optionPanel = wrapper.get('.sub-options')
    const rows = optionPanel.findAll('.check-row')
    const inputs = optionPanel.findAll('.ud__checkbox__input')
    expect(rows).toHaveLength(4)
    expect(rows.map(row => row.text())).toEqual(['直属上级', '隔 1 级上级', '隔 2 级上级', '隔 3 级上级及以上'])
    expect((inputs[0].element as HTMLInputElement).checked).toBe(true)
    expect((inputs[1].element as HTMLInputElement).checked).toBe(false)
    expect(rows[0].get('.ud__checkbox__wallpaper').classes()).toContain('ud__checkbox__wallpaper--checked')
    expect(rows[0].get('.ud__checkbox__checked-svg').attributes('width')).toBe('12')
    expect(rows[0].get('.ud__checkbox__checked-svg path').attributes('d')).toBe('M9.589 2.903l.808.809a.35.35 0 010 .495L5.18 9.425a.35.35 0 01-.495 0l-2.981-2.98a.35.35 0 010-.496l.808-.808a.35.35 0 01.495 0l1.925 1.925 4.163-4.163a.35.35 0 01.495 0z')
    expect(rows[1].find('.ud__checkbox__checked-svg').exists()).toBe(false)

    await inputs[1].setValue(true)
    expect((inputs[1].element as HTMLInputElement).checked).toBe(true)
    expect(rows[1].get('.ud__checkbox__wallpaper').classes()).toContain('ud__checkbox__wallpaper--checked')
    expect(executorFieldSource).toContain('.sub-options{display:flex;flex-direction:column;gap:8px;width:263.333px;margin:0 0 20px;padding:12px')
    expect(executorFieldSource).toContain('border-radius:6px;background:#f8f9fa')
    expect(executorFieldSource).toContain('.check-row{width:100%}')
    expect(rows[0].getComponent(UiCheckbox).props('modelValue')).toBe(true)
    expect(rows[1].getComponent(UiCheckbox).props('modelValue')).toBe(true)
  })

  it.each([
    ['evaluation', 3],
    ['work_summary', 3],
    ['reviewer_360_invite', 5],
    ['reviewer_360_confirm', 4],
    ['calibration', 3],
    ['result_communication', 4],
    ['result_view', 4],
    ['result_reconsideration', 3],
  ])('renders the captured SVG paths for %s', (type, pathCount) => {
    const icon = mount(PerformanceWorkflowStageIcon, { props: { type } })

    expect(icon.get('svg').classes()).toContain('stage-icon')
    expect(icon.findAll('path')).toHaveLength(pathCount)
    expect(icon.text()).toBe('')
  })

  it('opens the add-stage popover on hover and closes it after leaving', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connector = wrapper.get('.flow-connector')

    await connector.trigger('mouseenter')
    expect(wrapper.find('.stage-popover').exists()).toBe(true)

    await connector.trigger('mouseleave')
    vi.advanceTimersByTime(120)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.stage-popover').exists()).toBe(false)
    wrapper.unmount()
    vi.useRealTimers()
  })

  it('shows the captured trash icon for deletable nodes without selecting them', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('工作总结环节'))?.trigger('click')
    const workSummaryNode = wrapper.findAll('.stage-node').find(node => node.text().includes('工作总结环节'))
    const resultNode = wrapper.findAll('.stage-node').find(node => node.text().includes('绩效结果查看环节'))
    const deleteButton = workSummaryNode?.get('.delete-node')

    expect(deleteButton?.attributes('aria-label')).toBe('删除工作总结环节')
    expect(deleteButton?.get('svg').attributes('width')).toBe('16')
    expect(deleteButton?.get('path').attributes('d')).toContain('M8 4a2 2 0 0 1 2-2h4')
    expect(resultNode?.find('.delete-node').exists()).toBe(false)
    expect(workflowSource).toContain('.stage-node:hover .delete-node')
  })

  it('applies the captured node and trash-button hover states without a dead pointer gap', () => {
    expect(workflowSource).toContain('.stage-node:hover,.stage-node:focus-visible{border-color:var(--color-primary);background:var(--performance-workflow-node-hover);color:var(--color-primary)}')
    expect(workflowSource).toContain('height:calc(var(--spacing-6) + var(--ui-control-border-width))')
    expect(workflowSource).toContain('.delete-node::before{position:absolute;top:0;bottom:0;left:calc(-1 * var(--spacing-1));width:var(--spacing-1);content:""}')
    expect(workflowSource).toContain('.delete-node:hover,.delete-node:focus-visible{background-color:var(--performance-workflow-delete-hover)}')
  })

  it('shows the delete button only while the pointer hovers the node', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('工作总结环节'))?.trigger('click')

    const workSummaryNode = wrapper.findAll('.stage-node').find(node => node.text().includes('工作总结环节'))

    expect(workSummaryNode?.classes()).toContain('selected')
    expect(workSummaryNode?.find('.delete-node').exists()).toBe(true)
    expect(workflowSource).toContain('.stage-node:hover .delete-node{visibility:visible;opacity:1;pointer-events:auto}')
    expect(workflowSource).not.toContain('.stage-node.selected .delete-node')
    expect(workflowSource).not.toContain('.stage-node:focus-within .delete-node')
  })

  it('protects the last evaluation node and allows deletion only when more than one exists', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const evaluationNodes = () => wrapper.findAll('.stage-node').filter(node => node.text().includes('评估型环节'))

    expect(evaluationNodes()).toHaveLength(1)
    expect(evaluationNodes()[0].find('.delete-node').exists()).toBe(false)

    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('评估型环节'))?.trigger('click')
    expect(evaluationNodes()).toHaveLength(2)
    expect(evaluationNodes().every(node => node.find('.delete-node').exists())).toBe(true)

    await evaluationNodes()[0].get('.delete-node').trigger('click')
    expect(evaluationNodes()).toHaveLength(1)
    expect(evaluationNodes()[0].find('.delete-node').exists()).toBe(false)
  })

  it('does not expose the built-in result-view node in the add-stage popover', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')

    expect(wrapper.get('.stage-popover').text()).not.toContain('绩效结果查看环节')
  })

  it.each([
    '工作总结环节',
    '360°邀请环节',
    '校准环节',
    '结果沟通环节',
  ])('removes %s from the add-stage popover after it has been added', async (label) => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes(label))?.trigger('click')
    await wrapper.get('.flow-connector').trigger('mouseenter')

    expect(wrapper.get('.stage-popover').text()).not.toContain(label)
    expect(wrapper.get('.stage-popover').text()).toContain('评估型环节')
  })

  it('reuses the executor field for result communication with only real and virtual managers', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('结果沟通环节'))?.trigger('click')

    expect(wrapper.get('.panel-title').text()).toBe('结果沟通环节')
    expect(wrapper.get('.stage-node.selected .node-title').text()).toBe('结果沟通')
    expect((wrapper.get('.panel-scroll input').element as HTMLInputElement).value).toBe('结果沟通')
    expect(wrapper.get('.executor-row .form-label').text()).toContain('环节执行人')
    expect(wrapper.get('.executor-row .required-mark').text()).toBe('*')
    expect(wrapper.get('.ud__select__selector__selectItem').text()).toBe('实线上级')
    expect(wrapper.findAll('.sub-options .check-row')).toHaveLength(4)
    expect(wrapper.find('.evaluation-type-row').exists()).toBe(false)
    expect(wrapper.find('.final-result-setting').exists()).toBe(false)

    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    expect(wrapper.findAll('.executor-option').map(option => option.text())).toEqual(['实线上级', '虚线上级'])
    await wrapper.findAll('.executor-option').find(option => option.text() === '虚线上级')?.trigger('click')

    expect(wrapper.find('.sub-options').exists()).toBe(false)
    expect(wrapper.get('.stage-node.selected .node-executor').text()).toBe('执行人：虚线上级')
  })

  it('reuses the result-communication executor field for 360 confirmation with only three manager levels', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    expect(wrapper.findAll('.popover-stage').map(option => option.text())).toEqual([
      '工作总结环节', '360°邀请环节', '评估型环节', '校准环节', '结果沟通环节',
    ])
    await wrapper.findAll('.popover-stage').find(option => option.text() === '360°邀请环节')!.trigger('click')
    await wrapper.findAll('button.flow-connector')[1].trigger('mouseenter')
    expect(wrapper.findAll('.popover-stage').map(option => option.text())).toEqual([
      '工作总结环节', '360°确认环节', '评估型环节', '校准环节', '结果沟通环节',
    ])
    await wrapper.findAll('.popover-stage').find(option => option.text() === '360°确认环节')!.trigger('click')

    expect(wrapper.findAll('.node-title').slice(0, 2).map(node => node.text())).toEqual(['360°邀请环节', '360°确认环节'])
    expect(wrapper.find('.stage-popover').exists()).toBe(false)
    expect(wrapper.get('.panel-title').text()).toBe('360°确认环节')
    expect(wrapper.findAll('.workflow-executor-field')).toHaveLength(1)
    expect(wrapper.get('.ud__select__selector__selectItem').text()).toBe('实线上级')
    expect(wrapper.findAll('.sub-options .check-row').map(row => row.text())).toEqual(['直属上级', '隔 1 级上级', '隔 2 级上级'])
    expect(wrapper.find('.evaluation-type-row').exists()).toBe(false)
    expect(wrapper.find('.final-result-setting').exists()).toBe(false)

    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    expect(wrapper.findAll('.executor-option').map(option => option.text())).toEqual(['实线上级', '虚线上级'])
    await wrapper.findAll('.executor-option').find(option => option.text() === '虚线上级')?.trigger('click')

    expect(wrapper.find('.sub-options').exists()).toBe(false)
    expect(wrapper.findAll('.stage-node').find(node => node.text().includes('360°确认环节'))?.text()).toContain('执行人：虚线上级')
  })

  it('normalizes and persists the supported 360-confirmation executor values after reopen', async () => {
    const nodes: PerformanceWorkflowNode[] = [
      {
        node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 1,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE',
        include_final_result: true, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
      },
      {
        node_id: 'confirm-1', node_type: 'reviewer_360_confirm', name: '360°确认环节', description: '', order: 2,
        executor_types: ['DIRECT_MANAGER', 'LEVEL_2_MANAGER', 'LEVEL_3_MANAGER_PLUS', 'LEVEL_2_MANAGER'],
        executor_label: '不支持的执行人', evaluation_type: null, include_final_result: false, system: false,
        allow_invite_other_executors: false, invite_executor_scope: 'ALL', invite_executor_types: [],
        require_previous_node_completion: false,
      },
    ]
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 93, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 93, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 93 } })
    await flushPromises()
    await wrapper.findAll('.stage-node')[1].trigger('click')

    expect(wrapper.get('.ud__select__selector__selectItem').text()).toBe('实线上级')
    expect(wrapper.findAll('.sub-options .check-row')).toHaveLength(3)

    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
    expect(updateSpy.mock.calls[0][1].nodes[1]).toMatchObject({
      executor_label: '实线上级',
      executor_types: ['DIRECT_MANAGER', 'LEVEL_2_MANAGER'],
    })
    wrapper.unmount()
    getSpy.mockRestore()
    updateSpy.mockRestore()
  })

  it('uses the shared fixed executor field for work summary with the canonical subject code', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('工作总结环节'))?.trigger('click')

    const field = wrapper.get('.workflow-fixed-executor-field')
    expect(field.get('h4').text()).toBe('环节执行人')
    expect(field.get('.workflow-fixed-executor-field__required').text()).toBe('*')
    expect(field.get('.performance-executor-tag').text()).toBe('被评估人')
    expect(field.get('.performance-executor-tag').attributes('data-executor-type')).toBe('SUBJECT')
    expect(wrapper.find('.executor-row').exists()).toBe(false)
    expect(wrapper.findAll('.stage-node').find(node => node.text().includes('工作总结环节'))?.text()).toContain('执行人：被评估人')
  })

  it('uses the shared fixed executor field for calibration with a project-configured API placeholder', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('校准环节'))?.trigger('click')

    expect(wrapper.get('.panel-title').text()).toBe('校准环节')
    expect(wrapper.get('.workflow-fixed-executor-field').text()).toContain('在项目配置时指定')
    expect(wrapper.get('.performance-executor-tag').attributes('data-executor-type')).toBe('PROJECT_CONFIGURED')
    expect(wrapper.find('.ud__select__selector').exists()).toBe(false)
    expect(wrapper.get('.calibration-reason-setting__title').text()).toBe('填写调整原因')
    expect(wrapper.get('.calibration-reason-setting .performance-switch').attributes('aria-checked')).toBe('false')
    expect(wrapper.get('.calibration-reason-setting__help').text()).toBe('在校准时调整评分或评级结果，需填写原因')
    expect(wrapper.find('.calibration-reason-setting__required').exists()).toBe(false)
    await wrapper.get('.calibration-reason-setting .performance-switch').trigger('click')
    expect((wrapper.get('.calibration-reason-setting__required input').element as HTMLInputElement).checked).toBe(false)
    expect(wrapper.get('.calibration-reason-setting__required').element.children[1].textContent).toBe('必填')

    await wrapper.get('.calibration-reason-setting__required input').setValue(true)
    expect((wrapper.get('.calibration-reason-setting__required input').element as HTMLInputElement).checked).toBe(true)
    await wrapper.get('.calibration-reason-setting .performance-switch').trigger('click')
    expect(wrapper.find('.calibration-reason-setting__required').exists()).toBe(false)
    await wrapper.get('.calibration-reason-setting .performance-switch').trigger('click')
    expect((wrapper.get('.calibration-reason-setting__required input').element as HTMLInputElement).checked).toBe(false)
  })

  it('normalizes a persisted calibration executor to the project-configured placeholder', async () => {
    const nodes: PerformanceWorkflowNode[] = [
      {
        node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 1,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE',
        include_final_result: true, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
      },
      {
        node_id: 'calibration-1', node_type: 'calibration', name: '校准环节', description: '', order: 2,
        executor_types: ['DIRECT_MANAGER'], executor_label: '旧执行人', evaluation_type: null,
        include_final_result: false, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
        calibration_reason_enabled: true, calibration_reason_required: true,
      },
    ]
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 94, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 94, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 94 } })
    await flushPromises()
    await wrapper.findAll('.stage-node')[1].trigger('click')

    expect(wrapper.get('.performance-executor-tag').attributes('data-executor-type')).toBe('PROJECT_CONFIGURED')
    expect((wrapper.get('.calibration-reason-setting__required input').element as HTMLInputElement).checked).toBe(true)
    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
    expect(updateSpy.mock.calls[0][1].nodes[1]).toMatchObject({
      executor_label: '在项目配置时指定', executor_types: ['PROJECT_CONFIGURED'],
      calibration_reason_enabled: true, calibration_reason_required: true,
    })
    wrapper.unmount()
    getSpy.mockRestore()
    updateSpy.mockRestore()
  })

  it('keeps evaluation available after adding another evaluation node', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('评估型环节'))?.trigger('click')
    await wrapper.get('.flow-connector').trigger('mouseenter')

    expect(wrapper.get('.stage-popover').text()).toContain('评估型环节')
  })

  it('makes a single-instance stage available again after deleting it', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.get('.flow-connector').trigger('mouseenter')
    await wrapper.findAll('.popover-stage').find(option => option.text().includes('工作总结环节'))?.trigger('click')
    const workSummaryNode = wrapper.findAll('.stage-node').find(node => node.text().includes('工作总结环节'))
    await workSummaryNode?.get('.delete-node').trigger('click')
    await wrapper.get('.flow-connector').trigger('mouseenter')

    expect(wrapper.get('.stage-popover').text()).toContain('工作总结环节')
    expect(wrapper.findAll('.popover-stage').filter(option => option.text() === '工作总结环节')).toHaveLength(1)
  })

  it('offers result reconsideration only from the connector after result view', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connectors = wrapper.findAll('button.flow-connector')

    await connectors[0].trigger('mouseenter')
    expect(wrapper.get('.stage-popover').text()).not.toContain('结果复议处理')

    await connectors[connectors.length - 1].trigger('mouseenter')
    const options = wrapper.findAll('.popover-stage')
    expect(options).toHaveLength(1)
    expect(options[0].text()).toBe('结果复议处理')
    expect(options[0].findAll('path')).toHaveLength(3)
    expect(workflowSource).toContain('.popover-icon :deep(.stage-icon){width:var(--spacing-4);height:var(--spacing-4)}')
  })

  it('sizes both regular and result-reconsideration popovers from their current options', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connectors = wrapper.findAll('button.flow-connector')

    await connectors[0].trigger('mouseenter')
    expect(wrapper.findAll('.popover-stage').length).toBeGreaterThan(1)

    await connectors[connectors.length - 1].trigger('mouseenter')
    expect(wrapper.findAll('.popover-stage')).toHaveLength(1)
    expect(wrapper.get('.popover-stage').text()).toBe('结果复议处理')
    expect(workflowSource).not.toContain('height:327px')
    expect(workflowSource).toContain('.stage-popover{position:absolute;top:0;left:0;overflow:visible;width:var(--performance-workflow-menu-width);box-sizing:border-box')
    expect(workflowSource).toContain('.stage-popover-content{overflow:auto;max-height:inherit')
    expect(workflowSource).toContain('.popover-stage:last-child{margin-bottom:0}')
  })

  it('anchors the popover and original arrow to the active add circle with viewport avoidance', async () => {
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 })
    let addTop = 58
    const makeRect = (left: number, top: number, width: number, height: number) => ({
      x: left,
      y: top,
      top,
      right: left + width,
      bottom: top + height,
      left,
      width,
      height,
      toJSON: () => ({}),
    }) as DOMRect
    const rectSpy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.classList.contains('workflow-canvas')) return makeRect(0, 50, 960, 250)
      if (this.classList.contains('add-circle')) return makeRect(464, addTop, 16, 16)
      if (this.classList.contains('stage-popover')) return makeRect(490, 50, 313, 143)
      return makeRect(0, 0, 0, 0)
    })
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { attachTo: document.body })
    const connector = wrapper.get('.flow-connector')

    await connector.trigger('mouseenter')
    const popover = wrapper.get('.stage-popover')

    window.dispatchEvent(new Event('resize'))
    await wrapper.vm.$nextTick()
    expect(popover.attributes('style')).toContain('translate3d(490px, 50px, 0)')
    expect(popover.get('.popover-arrow').attributes('style')).toContain('top: 16px')

    wrapper.unmount()
    addTop = 276
    const bottomWrapper = mount(PerformanceTemplateWorkflowSettings, { attachTo: document.body })
    await bottomWrapper.get('.flow-connector').trigger('mouseenter')
    const bottomPopover = bottomWrapper.get('.stage-popover')
    expect(bottomPopover.attributes('style')).toContain('translate3d(490px, 157px, 0)')
    expect(bottomPopover.get('.popover-arrow').attributes('style')).toContain('top: 127px')
    expect(bottomPopover.get('.popover-arrow').attributes('width')).toBe('8')
    expect(bottomPopover.get('.popover-arrow').attributes('height')).toBe('16')
    expect(bottomPopover.get('.popover-arrow path').attributes('d')).toBe('M-.5 8v8h1c0-1.553.664-3.033 1.825-4.065l3.166-2.814a1.5 1.5 0 000-2.242L2.325 4.065A5.438 5.438 0 01.5 0h-1v8z')
    expect(workflowSource).not.toContain('top:112px;left:calc(50% + 24px)')
    expect(workflowSource).not.toContain('Math.min(Math.max(addCenterY - top, 16)')
    expect(workflowSource).toContain('useTopArrow ? 16 : Math.max(16, popoverHeight - 16)')
    expect(workflowSource).toContain('addRect.right + 10 + window.scrollX')
    expect(workflowSource).toContain('@scroll.passive="updatePopoverPosition"')
    expect(workflowSource).toContain("window.addEventListener('resize', updatePopoverPosition)")
    expect(workflowSource).toContain("window.addEventListener('scroll', updatePopoverPosition, true)")
    rectSpy.mockRestore()
    bottomWrapper.unmount()
  })

  it('adds result reconsideration directly after result view and removes both following add actions', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connectors = wrapper.findAll('button.flow-connector')
    await connectors[connectors.length - 1].trigger('mouseenter')
    await wrapper.get('.popover-stage').trigger('click')

    const nodes = wrapper.findAll('.stage-node')
    const resultViewIndex = nodes.findIndex(node => node.text().includes('绩效结果查看环节'))
    const reconsiderationNode = nodes[resultViewIndex + 1]

    expect(reconsiderationNode.text()).toContain('结果复议处理')
    expect(wrapper.get('.panel-title').text()).toBe('复议型环节')
    expect(reconsiderationNode.findAll('.node-icon path')).toHaveLength(3)
    expect(nodes[resultViewIndex].element.nextElementSibling?.classList).toContain('flow-connector--passive')
    expect(reconsiderationNode.element.nextElementSibling?.classList).toContain('flow-connector--passive')
    expect(wrapper.findAll('button.flow-connector')).toHaveLength(2)
  })

  it('edits the result-reconsideration appeal prompt with captured modal behavior', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connectors = wrapper.findAll('button.flow-connector')
    await connectors[connectors.length - 1].trigger('mouseenter')
    await wrapper.get('.popover-stage').trigger('click')

    expect(wrapper.get('.appeal-prompt-label').text()).toBe('发起复议提示')
    expect(wrapper.get('.appeal-prompt-help').text()).toBe('此提示内容将在被评估人填写复议理由时展示')
    expect(wrapper.get('.appeal-prompt-edit').text()).toBe('编辑')
    await wrapper.get('.appeal-prompt-edit').trigger('click')

    expect(wrapper.get('.appeal-modal').attributes('role')).toBe('dialog')
    expect(wrapper.get('#appeal-modal-title').text()).toBe('发起复议提示')
    const inputs = wrapper.findAll('.appeal-modal .native-textarea')
    const counts = wrapper.findAll('.appeal-modal .performance-text-field .count')
    expect(inputs).toHaveLength(2)
    expect(wrapper.findAll('.performance-form-field .field-label').map(label => label.text())).toEqual(['提示文案*', '填写说明*'])
    expect((inputs[0].element as HTMLTextAreaElement).value).toBe('如果你不认可本次绩效结果，请详细说明复议原因并提供事实依据')
    expect((inputs[1].element as HTMLTextAreaElement).value).toBe('请输入复议理由')
    expect(counts.map(count => count.text())).toEqual(['29/1500', '7/1000'])
    await inputs[0].setValue('自定义复议提示')
    await inputs[1].setValue('自定义填写说明')
    await wrapper.findAll('.appeal-button').find(button => button.text() === '取消')?.trigger('click')
    await wrapper.get('.appeal-prompt-edit').trigger('click')
    expect((wrapper.findAll('.appeal-modal .native-textarea')[0].element as HTMLTextAreaElement).value).not.toBe('自定义复议提示')
    expect((wrapper.findAll('.appeal-modal .native-textarea')[1].element as HTMLTextAreaElement).value).not.toBe('自定义填写说明')

    await wrapper.findAll('.appeal-modal .native-textarea')[0].setValue('自定义复议提示')
    await wrapper.findAll('.appeal-modal .native-textarea')[1].setValue('自定义填写说明')
    await wrapper.get('.appeal-button--primary').trigger('click')
    await wrapper.get('.appeal-prompt-edit').trigger('click')
    expect((wrapper.findAll('.appeal-modal .native-textarea')[0].element as HTMLTextAreaElement).value).toBe('自定义复议提示')
    expect((wrapper.findAll('.appeal-modal .native-textarea')[1].element as HTMLTextAreaElement).value).toBe('自定义填写说明')
    expect(workflowSource).toContain('appeal_prompt_content')
    expect(workflowSource).toContain('appeal_reason_instruction')
    expect(textFieldSource).toContain('resizeTextarea')
    expect(textFieldSource).toContain('overflow-y: hidden')
  })

  it('renders the measured appeal preview button and delayed popover', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    const connectors = wrapper.findAll('button.flow-connector')
    await connectors[connectors.length - 1].trigger('mouseenter')
    await wrapper.get('.popover-stage').trigger('click')

    const preview = wrapper.get('.appeal-preview-button')
    expect(preview.text()).toBe('预览')
    expect(wrapper.get('.appeal-prompt-setting').classes()).toContain('appeal-prompt-setting')
    await preview.trigger('mouseenter')
    expect(wrapper.find('.appeal-preview-popover').exists()).toBe(false)
    vi.advanceTimersByTime(117)
    await flushPromises()
    expect(wrapper.find('.appeal-preview-popover').exists()).toBe(false)
    vi.advanceTimersByTime(1)
    await flushPromises()
    expect(wrapper.get('.appeal-preview-popover').text()).toContain('发起复议')
    expect(wrapper.find('.appeal-preview-overlay').exists()).toBe(true)
    expect(wrapper.get('.appeal-preview-popover').text()).toContain('HRBP会收到通知并负责跟进')
    expect(wrapper.get('.appeal-preview-popover').text()).toContain('如果你不认可本次绩效结果，请详细说明复议原因并提供事实依据')
    const previewTextarea = wrapper.get('.appeal-preview-textarea textarea')
    expect(previewTextarea.attributes('placeholder')).toBe('请输入复议理由')
    expect(previewTextarea.attributes('readonly')).toBeDefined()
    expect(wrapper.find('.appeal-preview-textarea-suffix').exists()).toBe(true)
    expect(wrapper.get('.appeal-preview-popover').attributes('style')).toContain('left: 16px')
    expect(workflowSource).toContain('zoom:var(--performance-workflow-appeal-preview-scale)')
    expect(workflowSource).toContain('appeal-preview-overlay')
    expect(workflowSource).toContain('appeal-preview-textarea')
    expect(workflowSource).toContain('resize:vertical')
    await preview.trigger('mouseleave')
    expect(wrapper.find('.appeal-preview-popover').exists()).toBe(false)
    vi.useRealTimers()
  })

  it('restores the result-view add action after deleting result reconsideration', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    let connectors = wrapper.findAll('button.flow-connector')
    await connectors[connectors.length - 1].trigger('mouseenter')
    await wrapper.get('.popover-stage').trigger('click')
    const reconsiderationNode = wrapper.findAll('.stage-node').find(node => node.text().includes('结果复议处理'))
    await reconsiderationNode?.get('.delete-node').trigger('click')

    connectors = wrapper.findAll('button.flow-connector')
    expect(connectors).toHaveLength(3)
    await connectors[connectors.length - 1].trigger('mouseenter')
    expect(wrapper.get('.stage-popover').text()).toContain('结果复议处理')
  })

  it('shows the measured invitation setting only for the 360 executor and preserves it on the same node', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.findAll('.stage-node')[0].trigger('click')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')

    expect(wrapper.get('.invite-executor-title').text()).toBe('允许邀请其他评估环节执行人')
    await wrapper.get('.invite-executor-title-row .performance-switch').trigger('click')
    expect(wrapper.get('.invite-scope-panel').text()).toContain('全部执行人')
    await wrapper.get('.invite-scope-panel input[value="PARTIAL"]').setValue(true)

    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '实线上级')?.trigger('click')
    expect(wrapper.find('.invite-executor-setting').exists()).toBe(false)
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')

    expect(wrapper.get('.invite-executor-title-row .performance-switch').attributes('aria-checked')).toBe('true')
    expect((wrapper.get('.invite-scope-panel input[value="PARTIAL"]').element as HTMLInputElement).checked).toBe(true)
  })

  it('shows shared empty options when partial invitation has no candidate roles', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { attachTo: document.body })
    await wrapper.findAll('.stage-node')[0].trigger('click')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')
    await wrapper.get('.invite-executor-title-row .performance-switch').trigger('click')
    await wrapper.get('.invite-scope-panel input[value="PARTIAL"]').setValue(true)

    const roleSelector = wrapper.get('.performance-role-multi-select')
    expect(roleSelector.classes()).not.toContain('has-options')
    await roleSelector.get('.performance-select-shell__selector').trigger('click')

    expect(document.body.querySelector('.performance-flat-option-list__empty')?.textContent).toContain('暂无可选项')
    expect(document.body.querySelector('.role-select-dropdown')).toBeNull()
    expect(document.body.querySelectorAll('.role-select-option')).toHaveLength(0)
    wrapper.unmount()
  })

  it('renders the captured information tooltip after the measured delay', async () => {
    vi.useFakeTimers()
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.findAll('.stage-node')[0].trigger('click')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')
    await wrapper.get('.invite-info-icon').trigger('mouseenter')
    vi.advanceTimersByTime(138)
    await wrapper.vm.$nextTick()

    const inviteInfo = wrapper.findAllComponents(PerformanceInfoPopover).find(component => Array.isArray(component.props('content')))
    expect(String(inviteInfo?.props('content'))).toContain('此设置默认关闭')
    expect(String(inviteInfo?.props('content'))).toContain('可邀请其他环节的执行人角色作为 360° 评估人')
    expect(inviteInfo?.props('content')).toHaveLength(3)
    expect(infoPopoverSource).toContain('--performance-info-icon-size')
    expect(infoPopoverSource).toContain('--performance-info-icon-color')
    wrapper.unmount()
    vi.useRealTimers()
  })

  it('blocks next and renders the exact local error when every 360 partial scope is empty', async () => {
    const wrapper = mount(PerformanceTemplateWorkflowSettings)
    await wrapper.findAll('.stage-node')[0].trigger('click')
    await wrapper.get('.ud__select__selector').trigger('mouseenter')
    await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')?.trigger('click')
    await wrapper.get('.invite-executor-title-row .performance-switch').trigger('click')
    await wrapper.get('.invite-scope-panel input[value="PARTIAL"]').setValue(true)

    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()

    expect(wrapper.emitted('next')).toBeUndefined()
    expect(wrapper.get('.invite-role-error').text()).toBe('请选择允许邀请的执行人角色')
    expect(workflowSource).toContain('.invite-role-error{display:inline;margin:0;padding:0;color:var(--performance-field-error-color);font:400 var(--font-size-md)/var(--performance-input-line-height)')
    expect(workflowSource).toContain('.invite-scope-panel--error:has(.invite-role-control){height:var(--performance-workflow-invite-error-height)}')
  })

  it('persists node invitation fields and allows an empty partial node when another 360 node is valid', async () => {
    const node = (id: string, scope: 'ALL' | 'PARTIAL'): PerformanceWorkflowNode => ({
      node_id: id, node_type: 'evaluation', name: id, description: '', order: 1,
      executor_types: [], executor_label: '360°评估人', evaluation_type: 'MULTI',
      include_final_result: false, system: false, allow_invite_other_executors: true,
      invite_executor_scope: scope, invite_executor_types: [], require_previous_node_completion: false,
    })
    const nodes = [node('360-1', 'PARTIAL'), node('360-2', 'ALL'), {
      ...node('manager-1', 'ALL'), executor_label: '实线上级', executor_types: ['DIRECT_MANAGER'], evaluation_type: 'SINGLE' as const, include_final_result: true,
    }]
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 88, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockResolvedValue({
      template_id: 88, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 88 } })
    await flushPromises()

    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()

    expect(updateSpy).toHaveBeenCalledOnce()
    expect(updateSpy.mock.calls[0][1].nodes[0]).toMatchObject({
      allow_invite_other_executors: true,
      invite_executor_scope: 'PARTIAL',
      invite_executor_types: [],
    })
    expect(wrapper.emitted('next')).toHaveLength(1)
    getSpy.mockRestore()
    updateSpy.mockRestore()
  })

  it('reuses the fixed subject executor and round-trips the previous-node setting for a non-first 360 invitation node', async () => {
    vi.useFakeTimers()
    const nodes: PerformanceWorkflowNode[] = [
      {
        node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 1,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE',
        include_final_result: true, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
      },
      {
        node_id: 'invite-1', node_type: 'reviewer_360_invite', name: '360°邀请环节', description: '', order: 2,
        executor_types: ['DIRECT_MANAGER'], executor_label: '错误执行人', evaluation_type: null,
        include_final_result: false, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: true,
      },
    ]
    nodes.push({
      ...nodes[0], node_id: 'reviewer-360', name: '360°评估', order: 3,
      executor_role_code: 'assessment.reviewer_360', executor_types: ['REVIEWER_360'], executor_label: '360°评估人',
      evaluation_type: 'MULTI', include_final_result: false,
    })
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 91, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 91, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 91 } })
    await flushPromises()
    await wrapper.findAll('.stage-node').find(node => node.text().includes('360°邀请环节'))?.trigger('click')

    expect(wrapper.get('.workflow-fixed-executor-field .performance-executor-tag').text()).toBe('被评估人')
    expect(wrapper.get('.previous-node-setting .performance-switch-setting-row__label').text()).toBe('设置执行人需完成上一环节任务')
    expect(wrapper.get('.previous-node-setting .performance-switch').attributes('aria-checked')).toBe('true')
    await wrapper.get('.previous-node-setting .performance-info-popover__anchor').trigger('mouseenter')
    vi.advanceTimersByTime(124)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAllComponents(PerformanceInfoPopover).some(component => component.props('content') === '上一环节的执行人完成环节任务后，当前环节的执行人才可以完成此任务')).toBe(true)

    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
    expect(updateSpy.mock.calls[0][1].nodes[1]).toMatchObject({
      executor_label: '被评估人', executor_types: ['SUBJECT'], require_previous_node_completion: true,
    })
    wrapper.unmount()
    getSpy.mockRestore()
    updateSpy.mockRestore()
    vi.useRealTimers()
  })

  it('hides and clears the previous-node setting for a first 360 invitation node', async () => {
    const nodes: PerformanceWorkflowNode[] = [
      {
        node_id: 'invite-1', node_type: 'reviewer_360_invite', name: '360°邀请环节', description: '', order: 1,
        executor_types: ['SUBJECT'], executor_label: '被评估人', evaluation_type: null,
        include_final_result: false, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: true,
      },
      {
        node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 2,
        executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', evaluation_type: 'SINGLE',
        include_final_result: true, system: false, allow_invite_other_executors: false,
        invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false,
      },
    ]
    nodes.push({
      ...nodes[1], node_id: 'reviewer-360', name: '360°评估', order: 3,
      executor_role_code: 'assessment.reviewer_360', executor_types: ['REVIEWER_360'], executor_label: '360°评估人',
      evaluation_type: 'MULTI', include_final_result: false,
    })
    const getSpy = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({
      template_id: 92, usage_summary: { cycle_count: 0, project_count: 0 }, nodes,
    })
    const updateSpy = vi.spyOn(performanceTemplateApi, 'updateWorkflow').mockImplementation(async (_id, payload) => ({
      template_id: 92, usage_summary: { cycle_count: 0, project_count: 0 }, nodes: payload.nodes,
    }))
    const wrapper = mount(PerformanceTemplateWorkflowSettings, { props: { templateId: 92 } })
    await flushPromises()
    await wrapper.findAll('.stage-node')[0].trigger('click')

    expect(wrapper.find('.previous-node-setting').exists()).toBe(false)
    await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
    expect(updateSpy.mock.calls[0][1].nodes[0].require_previous_node_completion).toBe(false)
    getSpy.mockRestore()
    updateSpy.mockRestore()
  })
})

it('switches stable identity and executor types together without changing the available role list', async () => {
  const wrapper = mount(PerformanceTemplateWorkflowSettings)
  await wrapper.findAll('.stage-node')[0].trigger('click')
  await wrapper.get('.ud__select__selector').trigger('mouseenter')
  expect(wrapper.findAll('.executor-option').map(option => option.text())).toEqual(['被评估人', '360°评估人', '实线上级', '虚线上级', '指标评价人'])
  await wrapper.findAll('.executor-option').find(option => option.text() === '360°评估人')!.trigger('click')
  const state = (wrapper.vm as any).$?.setupState
  expect(state.businessNodes[0].executor_types).toEqual(['REVIEWER_360'])
  expect(state.businessNodes[0].executor_role_code).toBe('assessment.reviewer_360')
  await wrapper.get('.ud__select__selector').trigger('mouseenter')
  await wrapper.findAll('.executor-option').find(option => option.text() === '指标评价人')!.trigger('click')
  expect(state.businessNodes[0].executor_types).toEqual(['INDICATOR_EVALUATOR'])
  expect(state.businessNodes[0].executor_role_code).toBe('assessment.metric_evaluator')
  wrapper.unmount()
})

it('opens the usage dialog from the banner link and renders collapsible semesters with status badges', async () => {
  const nodes = [{ node_id: 'final', node_type: 'evaluation', name: '终评', description: '', order: 1, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', include_final_result: true, system: false }] as PerformanceWorkflowNode[]
  const refSemesterActivity = [
    { semester_id: 1, semester_name: '2025年全年度绩效考核', activities: [{ project_id: 10, project_name: '新疆项目', status: 'STARTED' }, { project_id: 11, project_name: '海南项目', status: 'ARCHIVED' }] },
    { semester_id: 2, semester_name: '2024年全年度绩效考核', activities: [{ project_id: 12, project_name: '北京项目', status: 'DRAFT' }] },
  ]
  const get = vi.spyOn(performanceTemplateApi, 'getWorkflow').mockResolvedValue({ template_id: 1, nodes, usage_summary: { cycle_count: 2, project_count: 3 }, editable_scope: { workflow: false, data_write_settings: false, reference_and_prompt_content: true }, ref_semester_activity: refSemesterActivity })
  const template = vi.spyOn(performanceTemplateApi, 'get').mockResolvedValue({
    template_id: 1, name: '已有模板', description: '', language: 'zh-CN', english_enabled: false,
    calculation_enabled: false, selected_rules: [], status: 'DRAFT',
    created_at: '2026-08-01T00:00:00Z', updated_at: '2026-08-01T00:00:00Z',
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: PerformanceTemplateCreate }] })
  await router.push('/?template_id=1&step=workflow')
  const wrapper = mount(PerformanceTemplateCreate, { global: { plugins: [router] } })
  await flushPromises()
  expect(wrapper.getComponent(PerformanceTemplateWorkflowSettings).props('templateId')).toBe(1)
  expect(wrapper.get('.usage-banner').text()).toContain('2 个周期的项目')
  await wrapper.get('.banner-copy a').trigger('click')
  await flushPromises()
  expect(wrapper.get('.performance-dialog__header h2').text()).toBe('使用该模板的周期与项目')
  expect(wrapper.get('.performance-dialog__description').text()).toBe('共 2 个周期，3 个项目')
  const semesterHeads = wrapper.findAll('.template-usage__period')
  expect(semesterHeads).toHaveLength(2)
  expect(semesterHeads.map(head => head.text())).toEqual(['2025年全年度绩效考核', '2024年全年度绩效考核'])
  // 默认全部展开
  expect(wrapper.findAll('.template-usage__activity')).toHaveLength(3)
  const badges = wrapper.findAll('.template-usage__activity-badge')
  expect(badges.map(badge => badge.text())).toEqual(['已启动', '已结束', '待完成配置'])
  expect(badges[0].classes()).toContain('is-started')
  expect(badges[1].classes()).toContain('is-finished')
  expect(badges[2].classes()).toContain('is-pending')
  // 收起第一周期
  await semesterHeads[0].trigger('click')
  await flushPromises()
  expect(wrapper.findAll('.template-usage__activity')).toHaveLength(1)
  // 关闭弹窗
  await wrapper.get('.performance-dialog__close').trigger('click')
  await flushPromises()
  expect(wrapper.find('.performance-dialog__header h2').exists()).toBe(false)
  template.mockRestore()
  get.mockRestore()
  wrapper.unmount()
})
