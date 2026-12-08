import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FocusGroupMemberAddDialog from './FocusGroupMemberAddDialog.vue'
import { performanceFocusGroupApi } from '@/api/performance'

vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/performance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/performance')>()
  return {
    ...actual,
    performanceFocusGroupApi: {
      options: vi.fn(), searchPeople: vi.fn(), resolveScope: vi.fn(), addMembers: vi.fn(),
    },
  }
})

const dialogShellStub = {
  props: ['modelValue', 'title', 'width', 'loading'],
  emits: ['update:modelValue', 'close'],
  template: `
    <div v-if="modelValue" class="dialog-shell-stub" :data-title="title" :data-width="width">
      <slot name="description" />
      <slot />
      <slot name="footer" />
    </div>`,
}
const ruleEditorStub = {
  props: ['modelValue', 'scopeMode', 'allowedFields', 'groupTitlePattern', 'organizationTree'],
  emits: ['update:modelValue', 'open-options', 'search-people'],
  template: '<div class="rule-editor-stub" data-scope-mode="true" :data-department="organizationTree[0]?.label"><button class="set-rule" type="button" @click="$emit(\'update:modelValue\', [{ conditions: [{ field: \'department\', operator: \'include\', values: [\'D1\'] }] }])">set</button></div>',
}
const uiButtonStub = {
  props: ['variant', 'loading', 'disabled'],
  emits: ['click'],
  template: '<button class="ui-button" :class="variant" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
}

const evaluatorOptions: Awaited<ReturnType<typeof performanceFocusGroupApi.options>> = {
  organization_tree: [],
  people: [],
  employee_types: [],
  employment_statuses: [],
  job_families: [],
  position_levels: [],
  hire_date_range: { min: null, max: null },
  departure_date_range: { min: null, max: null },
  fields: [],
  api_document_url: null,
  communication_enabled: true,
}

function mountDialog() {
  return mount(FocusGroupMemberAddDialog, {
    props: { modelValue: true, cycleId: 1, groupId: 8 },
    global: { stubs: { PerformanceDialogShell: dialogShellStub, PerformanceAudienceRuleEditor: ruleEditorStub, UiButton: uiButtonStub } },
  })
}

describe('FocusGroupMemberAddDialog', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.useRealTimers()
    vi.mocked(performanceFocusGroupApi.options).mockResolvedValue(evaluatorOptions)
    vi.mocked(performanceFocusGroupApi.searchPeople).mockResolvedValue([])
  })

  it('renders 840 dialog shell with title, description, count line and footer buttons', async () => {
    const wrapper = mountDialog()
    await flushPromises()

    const shell = wrapper.find('.dialog-shell-stub')
    expect(shell.attributes('data-title')).toBe('添加人员范围')
    expect(shell.attributes('data-width')).toBe('var(--performance-dialog-md-width)')
    expect(wrapper.text()).toContain('按规则选择用户添加到人员组中，人员范围不支持动态更新。')
    expect(wrapper.text()).toContain('适用范围')
    expect(wrapper.text()).toContain('符合条件的人员，共 0 人')
    expect(wrapper.find('.ui-button.secondary').exists()).toBe(true)
    expect(wrapper.find('.ui-button.primary').exists()).toBe(true)
  })

  it('ignores an old options request completing after a cycle switch', async () => {
    let finishOld!: (value: typeof evaluatorOptions) => void
    const stale = new Promise<typeof evaluatorOptions>(resolve => { finishOld = resolve })
    const optionsFor = (label: string) => ({ ...evaluatorOptions, organization_tree: [{ value: label, label, level: 1, children: [] }] })
    vi.mocked(performanceFocusGroupApi.options).mockReturnValueOnce(stale).mockResolvedValueOnce(optionsFor('周期二'))
    const wrapper = mountDialog()
    await wrapper.setProps({ cycleId: 2, groupId: 9 })
    await flushPromises()
    expect(wrapper.get('.rule-editor-stub').attributes('data-department')).toBe('周期二')
    finishOld(optionsFor('周期一'))
    await flushPromises()
    expect(wrapper.get('.rule-editor-stub').attributes('data-department')).toBe('周期二')
    wrapper.unmount()
  })

  it('scopes preview and submit to the same group and waits for the resolved people to append', async () => {
    vi.useFakeTimers()
    vi.mocked(performanceFocusGroupApi.resolveScope)
      .mockResolvedValueOnce({ task_id: 'preview', status: 1, group_counts: [], group_peoples: [] })
      .mockResolvedValueOnce({ task_id: 'preview', status: 1, group_counts: [], group_peoples: [] })
      .mockResolvedValueOnce({ task_id: 'preview', status: 2, selected: ['E002', 'E003'] })
      .mockResolvedValueOnce({ task_id: 'submit', status: 1 })
      .mockResolvedValueOnce({ task_id: 'submit', status: 1 })
      .mockResolvedValueOnce({ task_id: 'submit', status: 2, scopes: [{ selected: ['E002', 'E003'] }] })
    vi.mocked(performanceFocusGroupApi.addMembers).mockResolvedValue({ group_id: 8, employee_nos: ['E001', 'E002', 'E003'], people: [], added_count: 2 })
    const wrapper = mountDialog()

    await wrapper.find('.set-rule').trigger('click')
    await nextTick()
    await vi.advanceTimersByTimeAsync(450)
    expect(wrapper.get('.performance-scope-count__num').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(500)
    expect(wrapper.text()).toContain('符合条件的人员，共 2 人')

    await wrapper.find('.ui-button.primary').trigger('click')
    const scopedPayload = expect.objectContaining({ member_group_id: 8 })
    expect(performanceFocusGroupApi.resolveScope).toHaveBeenNthCalledWith(1, 1, scopedPayload, '-1')
    expect(performanceFocusGroupApi.resolveScope).toHaveBeenNthCalledWith(4, 1, scopedPayload, '-1')
    await vi.advanceTimersByTimeAsync(500)
    expect(performanceFocusGroupApi.addMembers).not.toHaveBeenCalled()
    expect(wrapper.find('.ui-button.primary').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(500)
    expect(performanceFocusGroupApi.addMembers).toHaveBeenCalledTimes(1)
    expect(performanceFocusGroupApi.addMembers).toHaveBeenCalledWith(1, 8, ['E002', 'E003'])
    expect(wrapper.emitted('added')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount()
  })

  it.each([
    { resolved: { task_id: 'submit', status: 2, selected: [] }, message: '没有符合条件的人员', writes: false },
    { resolved: { task_id: 'submit', status: 2, selected: ['E002'] }, message: '符合条件的人员已在组内，无需重复添加', writes: true },
    { resolved: { task_id: 'submit', status: 4, error: '范围解析任务已过期' }, message: '范围解析任务已过期', writes: false },
  ])('does not report success for $message', async ({ resolved, message, writes }) => {
    vi.useFakeTimers()
    vi.mocked(performanceFocusGroupApi.resolveScope).mockResolvedValueOnce(resolved)
    vi.mocked(performanceFocusGroupApi.addMembers).mockResolvedValue({ group_id: 8, employee_nos: ['E002'], people: [], added_count: 0 })
    const wrapper = mountDialog()
    await wrapper.find('.set-rule').trigger('click')
    await wrapper.find('.ui-button.primary').trigger('click')
    await flushPromises()
    expect(performanceFocusGroupApi.addMembers).toHaveBeenCalledTimes(writes ? 1 : 0)
    expect(resolved.status === 4 ? ElMessage.error : ElMessage.warning).toHaveBeenCalledWith(message)
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(wrapper.emitted('added')).toBeUndefined()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('triggers inline required validation when rule stays incomplete on submit', async () => {
    const wrapper = mountDialog()
    await flushPromises()
    // 初始不完整规则 → 确定可点
    expect((wrapper.find('.ui-button.primary').attributes('disabled') as string | undefined)).toBeUndefined()
    // 点击确定：触发规则编辑器行内必填状态，不提交新增
    await wrapper.find('.ui-button.primary').trigger('click')
    await flushPromises()
    expect(performanceFocusGroupApi.addMembers).not.toHaveBeenCalled()
    expect(wrapper.find('.rule-editor-stub').attributes('highlight-invalid')).toBe('true')
  })
})
