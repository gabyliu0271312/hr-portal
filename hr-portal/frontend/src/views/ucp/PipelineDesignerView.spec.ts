import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  hasOp: vi.fn(), menus: [{ code: 'ucp.events' }],
  createTemplate: vi.fn(), updateTemplate: vi.fn(), routeQuery: { code: 'PIPELINE_DEMO' } as Record<string, string>,
  nodeTypes: vi.fn(), getTemplate: vi.fn(), systems: vi.fn(), resources: vi.fn(), capabilityCatalog: vi.fn(), resourceDataObjects: vi.fn(),
  masterCreateOptions: vi.fn(), masterCreate: vi.fn(),
  masterMatch: vi.fn(), masterTargets: vi.fn(), resourceFieldCatalog: vi.fn(), adapterSchema: vi.fn(),
  pipelineTriggers: vi.fn(), platformEventCatalog: vi.fn(), listAssets: vi.fn(), listAssetColumns: vi.fn(),
}))

vi.mock('@/api/ucp', () => ({
  pipelineTemplateApi: { masterCreateOptions: mocks.masterCreateOptions, masterCreate: mocks.masterCreate, masterMatch: mocks.masterMatch, masterTargets: mocks.masterTargets, nodeTypes: mocks.nodeTypes, get: mocks.getTemplate, create: mocks.createTemplate, update: mocks.updateTemplate },
  ucpApi: {
    systems: mocks.systems, resources: mocks.resources, capabilityCatalog: mocks.capabilityCatalog, resourceDataObjects: mocks.resourceDataObjects,
    resourceFieldCatalog: mocks.resourceFieldCatalog, adapterSchema: mocks.adapterSchema,
    pipelineTriggers: mocks.pipelineTriggers, platformEventCatalog: mocks.platformEventCatalog,
  },
}))
vi.mock('@/api/warehouse', () => ({ listAssets: mocks.listAssets, listAssetColumns: mocks.listAssetColumns }))
vi.mock('@/components/mapping/MappingWorkspace.vue', () => ({ default: { name: 'MappingWorkspace', props: ['modelValue', 'policy', 'compatibility', 'sourceFields', 'targetFields'], emits: ['update:modelValue'], template: '<div class="mapping-workspace-stub" :data-caller="policy.caller" :data-source-format="compatibility?.sourceFormat || \'\'">MappingWorkspace</div>' } }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ hasOp: mocks.hasOp, menus: mocks.menus }) }))
vi.mock('element-plus', () => ({ ElButton: { template: '<button><slot /></button>' }, ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn() }, ElMessageBox: { confirm: vi.fn() } }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: mocks.routeQuery }), useRouter: () => ({ push: vi.fn() }) }))

const { default: PipelineDesignerView } = await import('./PipelineDesignerView.vue')

const stubs = {
  teleport: true,
  'el-button': { props: ['disabled', 'loading'], template: '<button :disabled="disabled" @click="$emit(\'click\')"><slot /></button>' },
  'el-tooltip': { template: '<span><slot /></span>' },
  'el-divider': true, 'el-icon': true, 'el-skeleton': true, 'el-tag': true, 'el-dialog': true,
  'el-form': { template: '<form><slot /></form>' }, 'el-form-item': { props: ['error'], template: '<div><slot /><span v-if="error" class="field-error">{{ error }}</span></div>' },
  'el-row': { template: '<div><slot /></div>' }, 'el-col': { template: '<div><slot /></div>' }, 'el-table': true, 'el-table-column': true, 'el-input-number': true,
  'el-input': { inheritAttrs: false, props: ['modelValue'], methods: { focus() {} }, template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />' },
  'el-switch': { template: '<input type="checkbox" />' },
  'el-select': { props: ['modelValue', 'disabled'], template: '<select :value="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', $event.target.value); $emit(\'change\')"><slot /></select>' },
  'el-option': { props: ['label', 'value'], template: '<option :value="value">{{ label }}</option>' },
  WarehouseAssetSinkConfig: { name: 'WarehouseAssetSinkConfig', props: ['modelValue', 'upstreamFields', 'upstreamLoading', 'upstreamError'], emits: ['save-state', 'retry-upstream'], template: '<div class="sink-config-stub" />' },
  ScheduleSelector: { template: '<div />' },
}

function mountView() {
  return mount(PipelineDesignerView, { global: { stubs, directives: { loading: {} } } })
}

describe('PipelineDesignerView canvas interaction', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((mock: any) => mock.mockReset?.())
    mocks.routeQuery.code = 'PIPELINE_DEMO'
    mocks.hasOp.mockReturnValue(true)
    mocks.menus = [{ code: 'ucp.events' }]
    mocks.createTemplate.mockImplementation(async payload => ({ ...payload, version: '1.0.0' }))
    mocks.updateTemplate.mockImplementation(async (code, payload) => ({ ...payload, template_code: code, version: '1.0.1' }))
    mocks.nodeTypes.mockResolvedValue({ node_types: [
      { type: 'START_TRIGGER', label: '流程起点', color: '#1f9d7a', palette: true, config_schema: {} },
      { type: 'CONNECTOR', label: '资源调用', color: '#409eff', palette: true, config_schema: {} },
    ] })
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_DEMO', name: '演示流程', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 145, y: 96, label: '资源调用', config: { system_code: '北森', resource_name: '待入职报表' } },
      ],
      edges: [{ from: 'start', to: 'source' }],
    })
    mocks.systems.mockResolvedValue({ items: [] }); mocks.resources.mockResolvedValue({ items: [] }); mocks.capabilityCatalog.mockResolvedValue([]); mocks.resourceDataObjects.mockResolvedValue({ items: [] })
    mocks.pipelineTriggers.mockResolvedValue({ items: [{ trigger_code: 'MANUAL_DEMO', trigger_type: 'MANUAL', trigger_name: '人工启动', is_active: true }] })
    mocks.platformEventCatalog.mockResolvedValue({ items: [{ category: 'DATA_CHANGE', category_name: '数据变更', source: 'DATA_WAREHOUSE', source_name: '数据仓库', event_type: 'datasource_sync_completed', event_name: '入仓同步完成', enabled: true, filter_fields: ['table_name'] }] })
    mocks.listAssets.mockResolvedValue({ items: [] }); mocks.listAssetColumns.mockResolvedValue({ items: [] })
    mocks.resourceFieldCatalog.mockResolvedValue({ items: [] }); mocks.adapterSchema.mockResolvedValue({ categories: [] })
  })

  it('仅有新建权限时，打开已有流程不显示保存和试运行', async () => {
    mocks.menus = []
    mocks.hasOp.mockImplementation((menu, op) => menu === 'ucp.pipelines' && op === 'C')
    const wrapper = mountView()
    await flushPromises()
    expect(mocks.platformEventCatalog).not.toHaveBeenCalled()
    expect(mocks.pipelineTriggers).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('无权查看触发配置')
    expect(wrapper.find('.toolbar-title').text()).toContain('编辑流程')
    expect(wrapper.find('.toolbar-right').text()).not.toMatch(/保存|试运行/)
  })

  const target = {
    entity_id: 7, form_key: 'people_roster', revision: 3, key_field_id: 8,
    modes: ['incremental_upsert', 'current_snapshot'],
    fields: [
      { id: 8, code: 'employee_no', name: '工号', source_field: 'no', data_type: 'string', required: true },
      { id: 9, code: 'display_name', name: '姓名', source_field: 'external_name', data_type: 'string', required: false },
    ],
  }
  const savedTarget = {
    input_key: '${source.result.data}', entity_id: 7, form_key: 'people_roster', revision: 3,
    write_mode: 'incremental_upsert', field_map: { '8': 'no', '9': 'external_name' },
  }
  async function openMaster(config: Record<string, unknown> = {}) {
    mocks.masterTargets.mockResolvedValue([target])
    const template = await mocks.getTemplate()
    template.nodes[1].config = { system_id: 1, system_code: 'syn', resource_id: 2, data_object_id: 3, output_field_catalog: [] }
    template.nodes.push({ id: 'master', type: 'MASTER_DATA_SINK', x: 600, y: 96, label: '接入目标', config })
    template.edges.push({ from: 'source', to: 'master' })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.get('[data-node-id="master"] .node-body').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    return wrapper
  }

  const matched = {
    ready: true, reason: '', match_state: { token: 'start' }, field_map: { '8': 'no' },
    catalog: target.fields.map(f => ({ ...f, entity: '人员', applied: true, role: '自有属性' })),
    rows: [
      { source_id: 's1', code: 'no', name: '工号', data_type: 'string', target_id: 8, status: 'auto', writable: true, required: true, included: true, candidate_ids: [8] },
      { source_id: 's2', code: 'external_name', name: '姓名', data_type: 'string', target_id: null, status: 'pending', writable: false, required: false, included: false, candidate_ids: [9] },
    ],
  }

  it('初选目标自动匹配，人工确认及重匹配只传服务端状态，保存不带候选目录', async () => {
    mocks.masterMatch.mockResolvedValueOnce(matched).mockResolvedValue({ ...matched, field_map: savedTarget.field_map, match_state: { token: 'confirmed' } })
    const wrapper = await openMaster()
    expect(mocks.masterTargets).toHaveBeenCalledWith(2, 3, true)
    expect(mocks.masterMatch).not.toHaveBeenCalled()
    await wrapper.get('.master-sink select').setValue('people_roster')
    await flushPromises()
    const request = { entity_id: 7, resource_id: 2, data_object_id: 3, revision: 3 }
    expect(mocks.masterMatch.mock.calls).toEqual([[request]])
    expect(wrapper.get('.master-sink').text()).toContain('待处理 1 项')
    const matches = wrapper.getComponent({ name: 'MasterFieldMatches' })
    const vm = matches.vm as any
    vm.edit(matched.rows[1])
    vm.draft.ruleSet.rules[0].targetFields = ['9']
    vm.decide(matched.rows[1], 'confirm')
    await flushPromises()
    expect(mocks.masterMatch).toHaveBeenLastCalledWith({ ...request, match_state: matched.match_state, decision: { action: 'confirm', source_id: 's2', target_id: 9 } })
    await wrapper.findAll('.master-sink button').find(b => b.text() === '重新匹配')!.trigger('click')
    await flushPromises()
    expect(mocks.masterMatch).toHaveBeenLastCalledWith({ ...request, match_state: { token: 'confirmed' } })
    await wrapper.get('.ingestion-mode-row select').setValue('incremental_upsert')
    await (wrapper.vm as any).saveTemplate()
    expect(mocks.updateTemplate.mock.calls[0][1].nodes[2].config).toEqual({ ...savedTarget, match_state: { token: 'confirmed' } })
    expect(mocks.resourceFieldCatalog).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  const missing = Array.from({ length: 19 }, (_, i) => ({ ...matched.rows[1], source_id: `m${i}`, name: `属性${i}`, code: `c${i}`, status: 'missing', candidate_ids: [] }))
  const createOptions = {
    entities: [{ id: 42, name: '权威实体', revision: 8 }], groups: [{ id: 3, name: '基本信息' }],
    categories: [{ id: 6, name: '联系方式', is_sensitive: true }],
    items: missing.map((r, i) => ({ source_id: r.source_id, field_name: r.name, field_code: i ? `attr_${i}` : '', data_type: i ? 'string' : '', business_definition: `定义${i}` })),
  }
  async function openMissing() {
    mocks.masterMatch.mockResolvedValueOnce({ ...matched, rows: [...matched.rows, ...missing] }).mockResolvedValue(matched)
    const wrapper = await openMaster({ ...savedTarget, match_state: matched.match_state })
    const button = (name: string) => wrapper.findAll('button').find(b => b.text() === name)!
    await button('查看匹配与差异').trigger('click')
    return { wrapper, button }
  }

  it('只批建跨页勾选的缺失定义，冲突保留人工编码，提交防重且成功仅重匹配', async () => {
    mocks.menus.push({ code: 'system.field_categories' })
    mocks.masterCreateOptions.mockResolvedValue(createOptions)
    mocks.masterCreate.mockRejectedValueOnce({ response: { data: { detail: '编码已存在' } } })
    const { wrapper, button } = await openMissing()
    expect(wrapper.get('input[aria-label="选择工号"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('input[aria-label="选择姓名"]').attributes('disabled')).toBeDefined()
    await wrapper.get('input[aria-label="选择属性0"]').setValue(true)
    await wrapper.get('button[aria-label="下一页"]').trigger('click')
    await wrapper.get('input[aria-label="选择属性18"]').setValue(true)
    await button('批量创建标准字段（2）').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(mocks.masterCreateOptions).toHaveBeenCalledWith({ match_state: matched.match_state })
    expect(button('确认创建').attributes('disabled')).toBeDefined()
    async function select(label: string, value: string) {
      await wrapper.get(`button[aria-label="${label}"]`).trigger('click')
      await wrapper.findAll('[role="option"]').find(b => b.text() === value)!.trigger('click')
    }
    await select('归属实体', '权威实体')
    await select('业务分组', '基本信息')
    await select('批量设置类型', '字符串')
    await select('属性0 数据类型', '日期')
    const code = () => wrapper.get('input[aria-label="属性0 英文编码"]')
    const input = code().element
    await code().setValue('attr')
    expect(code().element === input).toBe(true)
    await code().setValue('attr_18')
    await button('确认创建').trigger('click')
    expect(wrapper.text()).toContain('名称或编码重复')
    expect(mocks.masterCreate).not.toHaveBeenCalled()
    await code().setValue('start_date')
    await wrapper.get('input[aria-label="属性0 字段名称"]').setValue('起始日')
    await wrapper.get('textarea[aria-label="属性0 业务定义"]').setValue('合同起始日')
    wrapper.getComponent({ name: 'PerformanceMultiSelect' }).vm.$emit('update:modelValue', ['6'])
    await flushPromises()
    await button('确认创建').trigger('click')
    await flushPromises()
    expect(mocks.masterCreate).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('编码已存在')
    expect((code().element as HTMLInputElement).value).toBe('start_date')
    expect(mocks.masterCreate).toHaveBeenCalledWith({ match_state: matched.match_state, entity_id: 42, expected_revision: 8, group_id: 3, category_ids: [6], items: [
      { source_id: 'm0', field_code: 'start_date', field_name: '起始日', business_definition: '合同起始日', data_type: 'date' }, createOptions.items[18],
    ] })
    let done!: (value: unknown) => void
    mocks.masterCreate.mockImplementationOnce(() => new Promise(resolve => done = resolve))
    await code().setValue('contract_start_date')
    await button('确认创建').trigger('click')
    expect(button('创建中…').attributes('disabled')).toBeDefined()
    await button('创建中…').trigger('click')
    expect(mocks.masterCreate).toHaveBeenCalledTimes(2)
    done({ items: [{ id: 10 }, { id: 11 }] })
    await flushPromises()
    expect(mocks.masterMatch).toHaveBeenCalledTimes(2)
    expect(mocks.masterMatch).toHaveBeenLastCalledWith({ resource_id: 2, data_object_id: 3, entity_id: 7, revision: 3, match_state: matched.match_state })
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('确认创建')
    wrapper.unmount()
  })

  it.each(['system.field_categories', 'system.master_entities', 'warehouse.standard_fields.catalog', 'ucp.pipelines'])('缺少 %s 权限时不展示批建入口和勾选列', async denied => {
    if (denied !== 'system.field_categories') mocks.menus.push({ code: 'system.field_categories' })
    mocks.hasOp.mockImplementation(menu => menu !== denied)
    const { wrapper } = await openMissing()
    expect(wrapper.text()).toContain('待创建')
    expect(wrapper.text()).not.toContain('批量创建标准字段')
    expect(wrapper.find('input[aria-label="选择属性0"]').exists()).toBe(false)
    expect(mocks.masterCreateOptions).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('切换来源后不再打开晚到的批建草稿', async () => {
    mocks.menus.push({ code: 'system.field_categories' })
    let done!: (value: unknown) => void
    mocks.masterCreateOptions.mockImplementationOnce(() => new Promise(resolve => done = resolve))
    const { wrapper, button } = await openMissing()
    await wrapper.get('input[aria-label="选择属性0"]').setValue(true)
    await button('批量创建标准字段（1）').trigger('click')
    await vi.dynamicImportSettled()
    await wrapper.get('[data-node-id="source"] .node-body').trigger('keydown', { key: 'Enter' })
    const vm = wrapper.vm as any
    vm.form.nodes[1].config.data_object_id = 10
    vm.selectBeisenDataObject()
    done(createOptions)
    await flushPromises()
    expect(wrapper.text()).not.toContain('确认创建')
    expect(vm.form.nodes[2].config).toEqual({})
    expect(mocks.masterCreate).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('重开时核验人工映射，空来源阻止旧配置保存，重试成功可以留待处理', async () => {
    mocks.menus = [{ code: 'ucp.pipelines' }]
    mocks.masterMatch.mockResolvedValueOnce({ rows: [], reason: '来源字段目录为空' }).mockResolvedValueOnce({ ...matched, ready: false, reason: '授权缺失' })
    const wrapper = await openMaster({ ...savedTarget, match_state: matched.match_state })
    expect(mocks.masterMatch).toHaveBeenCalledWith(expect.objectContaining({ match_state: matched.match_state }))
    expect(wrapper.get('.master-sink').text()).toContain('来源字段目录为空')
    await (wrapper.vm as any).saveTemplate()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    await wrapper.get('.master-sink button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.master-sink').text()).toContain('仅可保存配置，暂不能执行')
    await (wrapper.vm as any).saveTemplate()
    expect(mocks.updateTemplate.mock.calls[0][1].nodes[2].config.field_map).toEqual(matched.field_map)
    wrapper.unmount()
  })

  it('切换报表后忽略晚到的匹配，不沿用获准字段', async () => {
    let resolve!: (value: typeof matched) => void
    mocks.masterMatch.mockImplementation(() => new Promise(done => resolve = done))
    const wrapper = await openMaster()
    await wrapper.get('.master-sink select').setValue('people_roster')
    expect(wrapper.get('.master-sink').text()).toContain('正在匹配来源字段')
    await wrapper.get('[data-node-id="source"] .node-body').trigger('keydown', { key: 'Enter' })
    const vm = wrapper.vm as any
    vm.form.nodes[1].config.data_object_id = 10
    vm.selectBeisenDataObject()
    resolve(matched)
    await flushPromises()
    expect(vm.form.nodes[2].config).toEqual({})
    expect(mocks.resourceFieldCatalog).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('旧配置需显式重匹配且只带原勾选，后续撤权不显示旧结果', async () => {
    const original = { ...savedTarget, field_map: { '8': 'no' } }
    mocks.masterMatch.mockResolvedValueOnce(matched).mockRejectedValueOnce({ response: { status: 403, data: { detail: 'hidden' } } })
    const wrapper = await openMaster(original)
    expect(mocks.masterMatch).not.toHaveBeenCalled()
    for (let i = 0; i < 2; i++) {
      await wrapper.findAll('.master-sink button').find(b => b.text() === '重新匹配')!.trigger('click')
      await flushPromises()
    }
    expect(mocks.masterMatch.mock.calls[0][0].legacy_map).toEqual(original.field_map)
    expect(mocks.masterMatch.mock.calls[1][0].match_state).toEqual(matched.match_state)
    expect(wrapper.get('.master-sink').text()).toContain('无权查看')
    expect(wrapper.get('.master-sink').text()).not.toMatch(/hidden|查看匹配与差异|姓名/)
    await (wrapper.vm as any).saveTemplate()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('原流程按核准字段和方式，按标准 ID 保存且不发送来源字段样例', async () => {
    const wrapper = await openMaster({ ...savedTarget, field_map: { '8': 'no' } })
    expect(mocks.masterTargets).toHaveBeenCalledWith(2, 3)
    expect(mocks.masterMatch).not.toHaveBeenCalled()
    expect(mocks.resourceFieldCatalog).not.toHaveBeenCalled()
    expect(wrapper.get('.master-sink').text()).toContain('业务主键：工号（employee_no）')
    expect(wrapper.get('.master-sink').text()).not.toMatch(/流水追加|期间覆盖|资产字段/)
    const checks = wrapper.findAll('.master-sink input')
    expect(checks[0].attributes('disabled')).toBeDefined()
    expect((checks[1].element as HTMLInputElement).checked).toBe(false)
    await checks[1].setValue(true)
    await wrapper.get('.ingestion-mode-row select').setValue('incremental_upsert')
    await (wrapper.vm as any).saveTemplate()
    const nodes = mocks.updateTemplate.mock.calls[0][1].nodes
    expect(nodes[1].config).toEqual({ system_id: 1, resource_id: 2, data_object_id: 3 })
    expect(nodes[2].config).toEqual(savedTarget)
    await wrapper.get('[data-node-id="source"] .node-body').trigger('keydown', { key: 'Enter' })
    ;(wrapper.vm as any).selectBeisenDataObject()
    expect((wrapper.vm as any).form.nodes[2].config).toEqual({})
    wrapper.unmount()
  })

  it('已保存的人员表单和字段在只读重开时回显，不能改动', async () => {
    mocks.hasOp.mockReturnValue(false)
    const wrapper = await openMaster(savedTarget)
    expect(wrapper.get('.master-sink').text()).toContain('只读')
    expect(wrapper.findAll('.master-sink select:disabled')).toHaveLength(2)
    expect(wrapper.findAll('.master-sink input:checked:disabled')).toHaveLength(2)
    expect((wrapper.get('.ingestion-mode-row select').element as HTMLSelectElement).value).toBe('incremental_upsert')
    wrapper.unmount()
  })

  it('起点未直连来源时不请求目标目录或保存', async () => {
    const wrapper = await openMaster(savedTarget)
    const vm = wrapper.vm as any
    mocks.masterTargets.mockClear()
    vm.form.edges.shift()
    await flushPromises()
    expect(wrapper.get('.master-sink').text()).toContain('流程起点 → 资源调用 → 接入目标')
    expect(mocks.masterTargets).not.toHaveBeenCalled()
    await vm.saveTemplate()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('保存时撤权后重新核验目标并隐藏原字段', async () => {
    const wrapper = await openMaster(savedTarget)
    mocks.updateTemplate.mockRejectedValueOnce({ response: { status: 403 } })
    mocks.masterTargets.mockRejectedValueOnce({ response: { status: 403 } })
    await (wrapper.vm as any).saveTemplate()
    await flushPromises()
    expect(wrapper.get('.master-sink').text()).toContain('无权查看')
    expect(wrapper.text()).not.toContain('external_name')
    wrapper.unmount()
  })

  it('失效映射不显示旧字段，不自动重绑，也不能保存', async () => {
    const wrapper = await openMaster({ ...savedTarget, field_map: { '8': 'no', '9': 'hidden' } })
    expect(wrapper.get('.master-sink').text()).toContain('已失效')
    expect(wrapper.text()).not.toContain('hidden')
    await (wrapper.vm as any).saveTemplate()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('拒绝、空态和加载失败不泄露目录，重试可恢复', async () => {
    mocks.menus = [{ code: 'ucp.pipelines' }]
    mocks.masterTargets.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'hidden' } } })
      .mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('hidden'))
    const wrapper = await openMaster()
    for (const text of ['无权查看', '暂无获准', '加载失败']) {
      expect(wrapper.get('.master-sink').text()).toContain(text)
      expect(wrapper.text()).not.toContain('hidden')
      await wrapper.get('.master-sink button').trigger('click')
      await flushPromises()
    }
    expect(wrapper.get('.master-sink').text()).toContain('人员信息')
    wrapper.unmount()
  })

  function sinkTemplate(sourceConfig: Record<string, any>) {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_SINK_FIELDS', name: '成本中心同步', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 328, y: 96, label: '成本中心报表', config: sourceConfig },
        { id: 'sink', type: 'WAREHOUSE_ASSET_SINK', x: 608, y: 96, label: '成本中心写入', config: { target_asset: 'cost_center_tree', write_mode: 'upsert', field_whitelist: ['code'], mapping: [] } },
      ],
      edges: [{ from: 'start', to: 'source' }, { from: 'source', to: 'sink' }],
    })
  }

  it('reads asset sink source fields from the selected Beisen report without the admin adapter schema', async () => {
    sinkTemplate({ resource_id: 1, adapter_code: 'BEISEN_REPORT_PULL_ADAPTER', data_object_id: 2, resource_name: '成本中心报表' })
    mocks.resourceFieldCatalog.mockResolvedValue({ items: [{ source_key: 'cost_code', label: '成本中心编码', type: 'string' }] })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const sink = wrapper.get('.node-card[data-node-id="sink"] .node-body')
    expect(sink.attributes('tabindex')).toBe('0')
    await sink.trigger('keydown', { key: 'Enter' }); await flushPromises()
    expect(sink.attributes('aria-pressed')).toBe('true')

    expect(mocks.resourceFieldCatalog).toHaveBeenCalledWith(1, 2)
    expect(mocks.adapterSchema).not.toHaveBeenCalled()
    const vm = wrapper.vm as any
    expect(vm.upstreamFieldsError).toBe('')
    expect(vm.form.nodes.find((node: any) => node.id === 'sink').config.mapping_source_catalog).toEqual([
      { field_id: 'cost_code', label: '成本中心编码', type: 'string', sensitive: false, parent_field_id: null, ordinal: 0 },
    ])
    expect(wrapper.getComponent({ name: 'WarehouseAssetSinkConfig' }).props('upstreamError')).toBe('')
    wrapper.unmount()
  })

  it('surfaces source field load failures with a retry instead of an empty-catalog hint', async () => {
    sinkTemplate({ resource_id: 1, adapter_code: 'BEISEN_REPORT_PULL_ADAPTER', data_object_id: 2, resource_name: '成本中心报表' })
    mocks.resourceFieldCatalog.mockRejectedValueOnce(Object.assign(new Error('Request failed with status code 403'), { response: { data: { detail: '无权限执行 V 操作 (ucp.admin)' } } }))
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.get('.node-card[data-node-id="sink"]').trigger('click'); await flushPromises()

    const vm = wrapper.vm as any
    expect(mocks.adapterSchema).not.toHaveBeenCalled()
    expect(vm.upstreamFieldsError).toContain('无权限执行 V 操作 (ucp.admin)')
    expect(vm.form.nodes.find((node: any) => node.id === 'sink').config.mapping_source_catalog).toBeUndefined()

    mocks.resourceFieldCatalog.mockResolvedValue({ items: [{ source_key: 'cost_code', label: '成本中心编码', type: 'string' }] })
    await wrapper.getComponent({ name: 'WarehouseAssetSinkConfig' }).vm.$emit('retry-upstream'); await flushPromises()
    expect(vm.upstreamFieldsError).toBe('')
    expect(vm.upstreamFields).toEqual([{ name: 'cost_code', label: '成本中心编码', type: 'string' }])
    wrapper.unmount()
  })

  it('asks for the Beisen report selection instead of probing the adapter schema', async () => {
    sinkTemplate({ resource_id: 1, adapter_code: 'BEISEN_REPORT_PULL_ADAPTER', resource_name: '成本中心报表' })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.get('.node-card[data-node-id="sink"]').trigger('click'); await flushPromises()

    expect(mocks.resourceFieldCatalog).not.toHaveBeenCalled()
    expect(mocks.adapterSchema).not.toHaveBeenCalled()
    expect((wrapper.vm as any).upstreamFieldsError).toContain('请先在上游资源调用节点选择具体北森报表')
    wrapper.unmount()
  })

  it('新建编码错误在字段处显示完整要求并拦截请求，修正后可保存', async () => {
    delete mocks.routeQuery.code
    const wrapper = mountView(); await flushPromises()
    const vm = wrapper.vm as any
    vm.form.template_code = 'cost_center'
    vm.form.name = '成本中心同步'
    await wrapper.findAll('button').find(button => button.text() === '保存')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('#pipeline-code-requirements').text()).toContain('大写字母开头')
    expect(wrapper.get('.field-error').text()).toContain('仅允许大写字母、数字和下划线，长度 3–64 位')
    expect(wrapper.get('.field-error').text()).toContain('COST_CENTER_SYNC')
    expect(mocks.createTemplate).not.toHaveBeenCalled()
    vm.form.template_code = 'COST_CENTER_SYNC'
    await flushPromises()
    expect(wrapper.find('.field-error').exists()).toBe(false)
    await wrapper.findAll('button').find(button => button.text() === '保存')!.trigger('click')
    await flushPromises()
    expect(mocks.createTemplate).toHaveBeenCalledWith(expect.objectContaining({ template_code: 'COST_CENTER_SYNC' }))
    wrapper.unmount()
  })

  it('未挂载的资产写入节点包含空草稿也禁止保存，修正后恢复', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const vm = wrapper.vm as any
    vm.form.nodes.push({ id: 'sink', type: 'WAREHOUSE_ASSET_SINK', label: '成本中心写入', x: 600, y: 96, config: {
      target_asset: 'cost_center_tree', write_mode: 'upsert', field_whitelist: ['code', 'name'], storageMode: 'component_v1', mapping: [],
      mapping_component: { mappingSchemaVersion: 1, ruleSet: { code: 'sink', name: 'sink', targetAsset: 'cost_center_tree', sourceSchemaHash: '', targetSchemaHash: '', rules: [
        { id: 'valid', type: 'field', enabled: true, sourceFields: ['src_code'], targetFields: ['code'], config: { mode: 'rename' } },
        { id: 'draft', type: 'field', enabled: true, sourceFields: [], targetFields: [], config: { mode: 'rename' } },
      ] } },
    } })
    await vm.saveTemplate(); await flushPromises()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    const { ElMessage } = await import('element-plus')
    expect(ElMessage.error).toHaveBeenLastCalledWith(expect.stringContaining('第 2 条映射缺少源字段和目标字段'))
    expect(vm.selectedNodeId).toBe('sink')
    const sink = vm.form.nodes.find((node: any) => node.id === 'sink')
    sink.config.mapping_component.ruleSet.rules.pop()
    const configComponent = wrapper.getComponent({ name: 'WarehouseAssetSinkConfig' })
    await configComponent.vm.$emit('save-state', { canSave: false, message: '目标字段不在白名单中' })
    await wrapper.get('.node-card.start-trigger').trigger('click')
    await vm.saveTemplate(); await flushPromises()
    expect(mocks.updateTemplate).not.toHaveBeenCalled()
    await flushPromises()
    await wrapper.getComponent({ name: 'WarehouseAssetSinkConfig' }).vm.$emit('save-state', { canSave: true, message: '' })
    await vm.saveTemplate(); await flushPromises()
    expect(mocks.updateTemplate).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('keeps the start card fixed and moves platform-event controls to the right panel', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const startCard = wrapper.get('.node-card.start-trigger')
    expect(startCard.find('select').exists()).toBe(false)
    expect(startCard.find('input').exists()).toBe(false)
    expect(startCard.findAll('.port')).toHaveLength(4)
    expect(startCard.attributes('style')).toContain('left: 48px')
    expect(wrapper.findAll('.node-card')[1].attributes('style')).toContain('left: 328px')
    await startCard.trigger('click')
    const triggerMode = wrapper.findAll('select')[0]
    await triggerMode.setValue('PLATFORM_EVENT'); await flushPromises()
    expect(wrapper.findAll('select').length).toBeGreaterThanOrEqual(4)
    expect(wrapper.text()).toContain('数据变更')
    expect(wrapper.find('.node-card.start-trigger').text()).toContain('平台事件')
    expect(wrapper.get('.canvas-controls').findAll('button')).toHaveLength(3)
  })

  it('mounts MappingWorkspace for TRANSFORM and rehydrates legacy v1 without changing the canvas', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_TRANSFORM_LEGACY', name: 'Legacy transform', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 328, y: 96, label: '来源', config: { output_field_catalog: [{ field_id: 'employee_no', label: '工号', type: 'string' }] } },
        { id: 'transform', type: 'TRANSFORM', x: 608, y: 96, label: '转换', config: { mapping: { version: 1, mode: 'strict', source_schema_hash: 'source', target_schema_hash: 'target', target_field_catalog: [{ field_id: 'staff_code', label: '员工编码', type: 'string' }], rules: [{ source_field_id: 'employee_no', target_field_id: 'staff_code', source_kind: 'upstream_field' }] }, retry: { max_attempts: 3 }, input_key: '${source.data}' } },
      ],
      edges: [{ from: 'start', to: 'source' }, { from: 'source', to: 'transform' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[2].trigger('click'); await flushPromises()
    const workspace = wrapper.get('.mapping-workspace-stub')
    expect(workspace.attributes('data-caller')).toBe('ucp_transform')
    expect(workspace.attributes('data-source-format')).toBe('ucp_transform_legacy_v1')
    expect(wrapper.text()).toContain('Legacy v1')
    const node = (wrapper.vm as any).form.nodes.find((item: any) => item.id === 'transform')
    expect(node.config.retry).toEqual({ max_attempts: 3 })
    expect(node.config.input_key).toBe('${source.data}')
  })

  it('keeps lossless field rules in legacy_v1 and preserves legacy rule extensions', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_TRANSFORM_FIELD', name: 'Legacy field transform', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 328, y: 96, label: '来源', config: { output_field_catalog: [{ field_id: 'employee_no', label: '工号', type: 'string' }] } },
        { id: 'transform', type: 'TRANSFORM', x: 608, y: 96, label: '转换', config: { mapping: { version: 1, mode: 'strict', extension: { owner: 'hr' }, rules: [{ source_field_id: 'employee_no', target_field_id: 'staff_code', source_kind: 'upstream_field', audit_tag: 'keep-me' }] }, retry: { max_attempts: 2 } } },
      ],
      edges: [{ from: 'start', to: 'source' }, { from: 'source', to: 'transform' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[2].trigger('click'); await flushPromises()
    const workspace = wrapper.getComponent({ name: 'MappingWorkspace' })
    const document = JSON.parse(JSON.stringify(workspace.props('modelValue'))) as any
    document.ruleSet.rules[0].targetFields = ['employee_code']
    await workspace.vm.$emit('update:modelValue', document); await flushPromises()
    const node = (wrapper.vm as any).form.nodes.find((item: any) => item.id === 'transform')
    expect(node.config.storageMode).toBe('legacy_v1')
    expect(node.config.mapping_component).toBeUndefined()
    expect(node.config.legacy_mapping_snapshot).toBeUndefined()
    expect(node.config.mapping.extension).toEqual({ owner: 'hr' })
    expect(node.config.mapping.rules[0]).toMatchObject({ target_field_id: 'employee_code', audit_tag: 'keep-me' })
    expect(node.config.retry).toEqual({ max_attempts: 2 })
  })

  it('writes component_v1 and preserves legacy snapshot when a non-field rule is selected', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_TRANSFORM_COMPONENT', name: 'Component transform', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 328, y: 96, label: '来源', config: { output_field_catalog: [{ field_id: 'status', label: '状态', type: 'string' }] } },
        { id: 'transform', type: 'TRANSFORM', x: 608, y: 96, label: '转换', config: { mapping: { version: 1, rules: [{ source_field_id: 'status', target_field_id: 'status', source_kind: 'upstream_field' }] }, failure_policy: 'RETRY' } },
      ],
      edges: [{ from: 'start', to: 'source' }, { from: 'source', to: 'transform' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[2].trigger('click'); await flushPromises()
    const workspace = wrapper.getComponent({ name: 'MappingWorkspace' })
    const document = workspace.props('modelValue') as any
    document.ruleSet.rules[0] = { ...document.ruleSet.rules[0], type: 'value_map', config: { mappings: { active: '在职' }, unmatched: 'keep' } }
    await workspace.vm.$emit('update:modelValue', document); await flushPromises()
    const node = (wrapper.vm as any).form.nodes.find((item: any) => item.id === 'transform')
    expect(node.config.storageMode).toBe('component_v1')
    expect(node.config.mapping_component).toEqual(document)
    expect(node.config.legacy_mapping_snapshot).toBeTruthy()
    expect(node.config.mapping.rules).toHaveLength(1)
    expect(node.config.failure_policy).toBe('RETRY')
  })

  it('treats an empty TRANSFORM as a writable component_v1 document', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_TRANSFORM_EMPTY', name: 'Empty transform', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'transform', type: 'TRANSFORM', x: 328, y: 96, label: '转换', config: { retry: { max_attempts: 1 } } },
      ],
      edges: [{ from: 'start', to: 'transform' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[1].trigger('click'); await flushPromises()
    const workspace = wrapper.get('.mapping-workspace-stub')
    expect(workspace.attributes('data-source-format')).toBe('ucp_transform_component_v1')
    expect(wrapper.text()).not.toContain('保存已阻断')
    const node = (wrapper.vm as any).form.nodes.find((item: any) => item.id === 'transform')
    expect(node.config.retry).toEqual({ max_attempts: 1 })
  })

  it('keeps system options available when the resource API returns 403', async () => {
    mocks.systems.mockResolvedValue({ items: [{ id: 1, system_code: 'BEISEN', system_name: '北森系统' }] })
    mocks.resources.mockRejectedValue(new Error('Request failed with status code 403'))

    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[1].trigger('click'); await flushPromises()

    expect(wrapper.findAll('option').some(option => option.text() === 'BEISEN - 北森系统')).toBe(true)
    expect((wrapper.vm as any).allResources).toEqual([])
    expect((wrapper.vm as any).resourcesLoading).toBe(false)
    const { ElMessage } = await import('element-plus')
    expect(ElMessage.warning).toHaveBeenCalledWith('加载资源失败: Request failed with status code 403')
    wrapper.unmount()
  })

  it('keeps system and resource options available when the capability API fails', async () => {
    mocks.systems.mockResolvedValue({ items: [{ id: 1, system_code: 'BEISEN', system_name: '北森系统' }] })
    mocks.resources.mockResolvedValue({ items: [{ id: 1, system_id: 1, resource_code: 'REPORT', resource_name: '北森报表' }] })
    mocks.capabilityCatalog.mockRejectedValue(new Error('能力目录暂不可用'))

    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const vm = wrapper.vm as any
    vm.form.nodes.find((node: any) => node.id === 'source').config.system_id = 1
    await wrapper.findAll('.node-card')[1].trigger('click'); await flushPromises()

    const optionLabels = wrapper.findAll('option').map(option => option.text())
    expect(optionLabels).toContain('BEISEN - 北森系统')
    expect(optionLabels).toContain('REPORT - 北森报表')
    expect(vm.capabilityCatalog).toEqual([])
    expect(vm.resourcesLoading).toBe(false)
    wrapper.unmount()
  })

  it('loads enabled unverified capabilities for lookup configuration', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PENDING_HIRE_OFFER_ENRICHMENT', name: 'Offer 补充', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'lookup', type: 'CAPABILITY_LOOKUP', x: 328, y: 96, label: '逐条查询', config: {} },
      ], edges: [{ from: 'start', to: 'lookup' }],
    })
    mocks.capabilityCatalog.mockResolvedValue([{
      capability_id: 8, system_id: 2, system_name: '招聘系统', object_code: 'OFFER', operation_name: '按投递记录 ID 查询 Offer', verification_status: 'NOT_TESTED',
    }])

    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[1].trigger('click'); await flushPromises()

    expect(mocks.capabilityCatalog).toHaveBeenCalledWith({ include_unverified: true })
    expect(wrapper.text()).toContain('招聘系统')
    expect(wrapper.text()).toContain('待验证能力可先编排，发布或执行前仍需验证成功。')
  })

  it('rehydrates a saved schedule trigger when reopening the pipeline', async () => {
    mocks.pipelineTriggers.mockResolvedValue({ items: [{
      trigger_code: 'SCHEDULE_OFFER_ENRICHMENT', trigger_type: 'SCHEDULE', trigger_name: '每天同步',
      schedule_config: { cron: '0 6 * * *' }, is_active: true,
    }] })

    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.get('.node-card.start-trigger').trigger('click'); await flushPromises()

    expect((wrapper.findAll('select')[0].element as HTMLSelectElement).value).toBe('SCHEDULE')
    expect(wrapper.get('.node-card.start-trigger').text()).toContain('每日 06:00')
  })

  it('preloads persisted Beisen report options on connector selection', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PENDING_HIRE_OFFER_ENRICHMENT', name: 'Offer 补充', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: '流程起点', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 328, y: 96, label: '资源调用', config: { system_id: 1, resource_id: 1, adapter_code: 'BEISEN_REPORT_PULL_ADAPTER', data_object_id: 1 } },
      ], edges: [{ from: 'start', to: 'source' }],
    })
    mocks.resourceDataObjects.mockResolvedValue({ items: [{ id: 1, object_code: 'PENDING_HIRE_REPORT', object_name: '待入职人员报表', is_active: true }] })

    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.findAll('.node-card')[1].trigger('click'); await flushPromises()

    expect(mocks.resourceDataObjects).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('PENDING_HIRE_REPORT - 待入职人员报表')
  })

  it('zooms around the pointer with the mouse wheel and keeps only reset, fit, and center controls', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const canvas = wrapper.get('.designer-canvas')
    Object.defineProperty(canvas.element, 'getBoundingClientRect', { configurable: true, value: () => ({ left: 20, top: 30, right: 820, bottom: 630, width: 800, height: 600 }) })
    Object.defineProperty(canvas.element, 'clientWidth', { configurable: true, value: 800 })
    Object.defineProperty(canvas.element, 'clientHeight', { configurable: true, value: 600 })
    await wrapper.get('.zoom-value').trigger('click')
    await flushPromises()
    canvas.element.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: -100, clientX: 220, clientY: 230 }))
    await flushPromises()
    expect(wrapper.get('.zoom-value').text()).toBe('111%')
    expect((canvas.element as HTMLElement).scrollLeft).toBeCloseTo(22, 0)
    expect((canvas.element as HTMLElement).scrollTop).toBeCloseTo(22, 0)
    expect(wrapper.get('.canvas-controls').findAll('button')).toHaveLength(3)
  })

  it('pans only from an empty canvas area while controls remain in the fixed viewport overlay', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const canvas = wrapper.get('.designer-canvas')
    const viewport = canvas.element as HTMLElement
    viewport.scrollLeft = 300
    viewport.scrollTop = 250
    canvas.element.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, clientX: 500, clientY: 400 }))
    window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 460, clientY: 370 }))
    await flushPromises()
    expect(wrapper.get('.designer-canvas').classes()).toContain('is-panning')
    expect(viewport.scrollLeft).toBe(340)
    expect(viewport.scrollTop).toBe(280)
    window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    await flushPromises()
    expect(wrapper.get('.designer-canvas').classes()).not.toContain('is-panning')
    expect(wrapper.get('.canvas-controls').element.parentElement?.classList.contains('canvas-viewport')).toBe(true)
    expect(wrapper.get('.canvas-controls').element.parentElement?.classList.contains('designer-canvas')).toBe(false)
  })

  it('uses the single layout action to align and evenly distribute a vertical workflow without selection', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_VERTICAL_LAYOUT', name: 'Vertical layout', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 80, y: 60, label: 'Start', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 130, y: 360, label: 'Source', config: {} },
        { id: 'sink', type: 'CONNECTOR', x: 20, y: 760, label: 'Sink', config: {} },
      ],
      edges: [{ from: 'start', to: 'source' }, { from: 'source', to: 'sink' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.find('.toolbar-right button').trigger('click'); await flushPromises()
    const cards = wrapper.findAll('.node-card')
    expect(cards[0].attributes('style')).toContain('left: 48px')
    expect(cards[0].attributes('style')).toContain('top: 96px')
    expect(cards[1].attributes('style')).toContain('left: 48px')
    expect(cards[1].attributes('style')).toContain('top: 338px')
    expect(cards[2].attributes('style')).toContain('left: 48px')
    expect(cards[2].attributes('style')).toContain('top: 580px')
  })

  it('uses the single layout action to organize an ambiguous diagonal workflow', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_MIXED_LAYOUT', name: 'Mixed layout', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: 'Start', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 348, y: 396, label: 'Source', config: {} },
      ],
      edges: [{ from: 'start', to: 'source' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.find('.toolbar-right button').trigger('click'); await flushPromises()
    const cards = wrapper.findAll('.node-card')
    expect(cards[0].attributes('style')).toContain('left: 48px')
    expect(cards[0].attributes('style')).toContain('top: 96px')
    expect(cards[1].attributes('style')).toContain('left: 328px')
    expect(cards[1].attributes('style')).toContain('top: 96px')
  })

  it('renders persisted edges with a visible directional marker', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const marker = wrapper.get('marker#arrowhead')
    expect(marker.attributes('viewBox')).toBe('0 0 10 10')
    expect(marker.attributes('refX')).toBe('10')
    expect(wrapper.find('path[marker-end="url(#arrowhead)"]').exists()).toBe(true)
  })

  it('routes persisted edges through visible vertical and reverse-direction anchors after manual movement', async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_VERTICAL', name: 'Vertical flow', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: 'Start', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 48, y: 300, label: 'Source', config: {} },
      ],
      edges: [{ from: 'start', to: 'source' }],
    })
    const vertical = mountView(); await flushPromises(); await flushPromises()
    expect(vertical.find('path[marker-end="url(#arrowhead)"]').attributes('d')).toBe('M142,199 L142,293')
    vertical.unmount()

    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_REVERSE', name: 'Reverse flow', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 350, y: 96, label: 'Start', config: {} },
        { id: 'source', type: 'CONNECTOR', x: 48, y: 96, label: 'Source', config: {} },
      ],
      edges: [{ from: 'start', to: 'source' }],
    })
    const reverse = mountView(); await flushPromises(); await flushPromises()
    expect(reverse.find('path[marker-end="url(#arrowhead)"]').attributes('d')).toBe('M343,144 L243,144')
  })

  it('re-routes a persisted edge to vertical anchors when a user drags a node below its source', async () => {
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    const canvas = wrapper.get('.designer-canvas')
    Object.defineProperty(canvas.element, 'getBoundingClientRect', { configurable: true, value: () => ({ left: 0, top: 0, right: 1000, bottom: 700, width: 1000, height: 700 }) })
    await wrapper.get('.zoom-value').trigger('click')
    await flushPromises()
    const sourceCard = wrapper.findAll('.node-card')[1]
    sourceCard.element.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, clientX: 422, clientY: 144 }))
    window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 142, clientY: 348 }))
    window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    await flushPromises()
    expect(wrapper.find('path[marker-end="url(#arrowhead)"]').attributes('d')).toBe('M142,199 L142,293')
  })
  it(`preserves U-shaped turns while aligning same-axis runs`, async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_U_LAYOUT', name: 'U layout', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 48, y: 96, label: 'Start', config: {} },
        { id: 'down', type: 'CONNECTOR', x: 48, y: 350, label: 'Down', config: {} },
        { id: 'across', type: 'CONNECTOR', x: 380, y: 350, label: 'Across', config: {} },
        { id: 'up', type: 'CONNECTOR', x: 380, y: 96, label: 'Up', config: {} },
      ],
      edges: [{ from: 'start', to: 'down' }, { from: 'down', to: 'across' }, { from: 'across', to: 'up' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.find('.toolbar-right button').trigger('click'); await flushPromises()
    const cards = wrapper.findAll('.node-card')
    expect(cards[0].attributes('style')).toContain('left: 48px')
    expect(cards[1].attributes('style')).toContain('left: 48px')
    expect(cards[1].attributes('style')).toContain('top: 350px')
    expect(cards[2].attributes('style')).toContain('left: 380px')
    expect(cards[2].attributes('style')).toContain('top: 350px')
    expect(cards[3].attributes('style')).toContain('left: 380px')
    expect(cards[3].attributes('style')).toContain('top: 96px')
    const uPaths = wrapper.findAll(`path[marker-end='url(#arrowhead)']`)
    expect(uPaths).toHaveLength(3)
    expect(uPaths.every((path) => (path.attributes('d') || '').includes(' L'))).toBe(true)
  })

  it(`distributes a vertical run evenly and straightens its arrows`, async () => {
    mocks.getTemplate.mockResolvedValue({
      template_code: 'PIPELINE_VERTICAL_EVEN', name: 'Vertical even', description: '', version: '1.0.0',
      nodes: [
        { id: 'start', type: 'START_TRIGGER', x: 80, y: 60, label: 'Start', config: {} },
        { id: 'one', type: 'CONNECTOR', x: 130, y: 360, label: 'One', config: {} },
        { id: 'two', type: 'CONNECTOR', x: 20, y: 760, label: 'Two', config: {} },
        { id: 'three', type: 'CONNECTOR', x: 110, y: 1040, label: 'Three', config: {} },
      ],
      edges: [{ from: 'start', to: 'one' }, { from: 'one', to: 'two' }, { from: 'two', to: 'three' }],
    })
    const wrapper = mountView(); await flushPromises(); await flushPromises()
    await wrapper.find('.toolbar-right button').trigger('click'); await flushPromises()
    const cards = wrapper.findAll('.node-card')
    const top = cards.map((card) => Number((card.attributes('style') || '').match(/top: ([\d.]+)px/)?.[1] || 0))
    const [first = 0, second = 0, third = 0, fourth = 0] = top
    expect(second - first).toBe(third - second)
    expect(third - second).toBe(fourth - third)
    const verticalPaths = wrapper.findAll(`path[marker-end='url(#arrowhead)']`)
    expect(verticalPaths).toHaveLength(3)
    expect(verticalPaths.every((path) => (path.attributes('d') || '').includes(' L'))).toBe(true)
  })
})
