import { flushPromises, mount, shallowMount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import WarehouseModelingVisual from './WarehouseModelingVisual.vue'
import WarehouseModelingQuick from './WarehouseModelingQuick.vue'
import { api } from '@/api/client'
import WarehouseModelReadinessPanel from '@/components/warehouse/WarehouseModelReadinessPanel.vue'
import PermissionButton from '@/components/PermissionButton.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(), release: vi.fn(), publish: vi.fn(), update: vi.fn(), saveFields: vi.fn(), confirm: vi.fn(), refresh: vi.fn(), push: vi.fn(),
  readiness: vi.fn(), conversion: vi.fn(), authorization: vi.fn(),
  contracts: vi.fn(), standardFields: vi.fn(), preview: vi.fn(), previewV2: vi.fn(),
}))
vi.mock('element-plus', () => ({
  ElButton: 'button',
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
  ElMessageBox: { confirm: mocks.confirm },
}))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { id: '4' } }), useRouter: () => ({ back: vi.fn(), replace: vi.fn(), push: mocks.push }) }))
const editable = ref(true)
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ menus: [{ code: 'warehouse.assets' }], hasOp: () => editable.value }) }))
vi.mock('@/api/warehouse', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/warehouse')>(),
  getModel: mocks.get, releaseModel: mocks.release, publishModel: mocks.publish, updateModel: mocks.update, createModel: vi.fn(), saveOutputFields: mocks.saveFields,
  previewModel: mocks.preview, previewModelV2: mocks.previewV2,
  getReleaseReadiness: mocks.readiness, getConversionReadiness: mocks.conversion,
  getPermissionMappingReadiness: mocks.authorization, listAuthorizationContracts: mocks.contracts, getAuthorizationExecutionReadiness: vi.fn(() => { throw new Error('建模校验不得调用当前用户运行检查') }),
  listModelStandardFields: mocks.standardFields, approveAuthorizationContract: vi.fn(), approveConversion: vi.fn(),
}))
vi.mock('@/api/datasets', () => ({ datasetsApi: { list: vi.fn().mockResolvedValue([]) } }))

const model = { id: 4, name: 'model', label: '验收模型', status: 'draft', version: 3, warehouse_layer: 'DWD', tables: [], relations: [], output_fields: [] }
const wrap = { template: '<div><slot /></div>' }
const stubs = {
  'el-button': { props: ['disabled', 'loading'], emits: ['click'], template: '<button :disabled="disabled || loading" @click="$emit(\'click\')"><slot /></button>' },
  'el-alert': { props: ['title'], template: '<p role="alert">{{ title }}</p>' },
  'el-empty': { props: ['description'], template: '<p>{{ description }}</p>' },
  'el-input': { props: ['modelValue', 'size'], template: '<input :value="modelValue" />' },
  'el-option': true, 'el-select': true, 'el-collapse': true, 'el-collapse-item': true,
  'el-table': true, 'el-table-column': true, 'el-drawer': true, 'el-dialog': true,
  'el-form': true, 'el-form-item': true, 'el-switch': true, 'el-checkbox': true,
  'el-tag': wrap, 'el-icon': wrap, 'el-descriptions': wrap, 'el-descriptions-item': wrap,
  'el-card': wrap, 'el-steps': wrap, 'el-step': true, 'el-divider': true,
  PermissionButton,
}
const readinessStub = {
  emits: ['ready'],
  setup(_: unknown, { expose, emit }: any) { expose({ refresh: mocks.refresh }); emit('ready', false) },
  template: '<p>模型检查结果</p>',
}
function button(wrapper: ReturnType<typeof mount>, text: string) {
  return wrapper.findAll('button').find(item => item.text() === text)!
}
async function page() {
  const wrapper = shallowMount(WarehouseModelingVisual, { global: {
    stubs: { ...stubs, UiFullScreenModal: { template: '<main><slot name="actions" /><slot /></main>' },
      UiStepFlow: { props: ['steps'], template: '<nav><span v-for="item in steps" :key="item.key">{{ item.label }}</span></nav>' },
      WarehouseModelReadinessPanel: readinessStub },
    directives: { loading: () => {} },
  } })
  await flushPromises()
  for (let index = 0; index < 4; index++) {
    await button(wrapper, '下一步').trigger('click')
    await flushPromises()
  }
  return wrapper
}
function panel() {
  return shallowMount(WarehouseModelReadinessPanel, { props: { modelId: 4, modelVersion: 3, modelName: '验收模型' },
    global: { stubs, directives: { loading: () => {} } } })
}
beforeEach(() => {
  vi.clearAllMocks()
  editable.value = true
  mocks.get.mockResolvedValue({ ...model })
  mocks.publish.mockResolvedValue({ eligible: true, dataset_status: 'published' })
  mocks.release.mockResolvedValue({ eligible: true, dataset_status: 'published' })
  mocks.confirm.mockResolvedValue(undefined)
  mocks.refresh.mockResolvedValue(undefined)
  mocks.preview.mockResolvedValue({ columns: [], items: [], summary: {} })
  mocks.previewV2.mockResolvedValue({ tables: [], joins: [], summary: {} })
  mocks.readiness.mockResolvedValue({ eligible: true, fields_eligible: true, checked_output_count: 1, confirmed_output_count: 1, issues: [], isolation: null })
  mocks.conversion.mockResolvedValue({ eligible: true, issues: [] })
  mocks.authorization.mockResolvedValue({ eligible: true, issues: [] })
  mocks.contracts.mockResolvedValue([])
  mocks.standardFields.mockResolvedValue([])
})

async function quickPage(data: object) {
  mocks.get.mockResolvedValue(data)
  const wrapper = shallowMount(WarehouseModelingQuick, { global: {
    stubs: { ...stubs, WarehouseModelReadinessPanel, WarehouseAuthorizationContractForm: true }, directives: { loading: () => {} },
  } })
  await flushPromises()
  return wrapper
}
const single = { ...model, tables: [{ alias: 'fact', table_name: 'dwd_fact' }] }
const pair = { ...model, tables: [...single.tables, { alias: 'org', table_name: 'dwd_org' }], relations: [
  { left_alias: 'fact', right_alias: 'org', join_type: 'left', cardinality: 'N:1', keys: [{ left: 'dept', right: 'id' }] },
] }

describe('R17 quick modeling', () => {
  it.each([single, pair])('reopens $name for checks and publishes the displayed version without preview or rewriting outputs', async data => {
    const wrapper = await quickPage(data)
    expect(wrapper.text()).toContain('权限字段与关联路径检查通过')
    expect(mocks.authorization).toHaveBeenCalledWith(4)
    mocks.get.mockResolvedValue({ ...data, version: 7 })
    await button(wrapper, '发布模型').trigger('click')
    await flushPromises()
    expect(mocks.publish).toHaveBeenCalledWith(4, 3)
    expect(mocks.preview).not.toHaveBeenCalled()
    expect(mocks.update).not.toHaveBeenCalled()
    expect(mocks.saveFields).not.toHaveBeenCalled()
    expect(mocks.push).toHaveBeenCalledWith('/warehouse/modeling')
    wrapper.unmount()
  })

  it('requires a successful output save and uses the saved configuration version', async () => {
    const wrapper = await quickPage(pair)
    const field = { source_alias: 'fact', source_column: 'staff', output_code: 'staff', output_label: '员工' }
    ;(wrapper.vm as any).outputFields.push(field)
    await flushPromises()
    expect(button(wrapper, '发布模型').attributes('disabled')).toBeDefined()
    mocks.saveFields.mockRejectedValueOnce({ response: { status: 403, data: { detail: '保存被拒绝' } } })
    await button(wrapper, '保存草稿').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('保存被拒绝')
    expect(button(wrapper, '发布模型').attributes('disabled')).toBeDefined()
    expect(mocks.publish).not.toHaveBeenCalled()
    mocks.get.mockResolvedValue({ ...pair, version: 5, output_fields: [field] })
    await button(wrapper, '保存草稿').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('v5')
    await button(wrapper, '发布模型').trigger('click')
    await flushPromises()
    expect(mocks.publish).toHaveBeenCalledWith(4, 5)
    expect(mocks.saveFields).toHaveBeenCalledTimes(2)
    expect(mocks.preview).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not allow a complex join to be overwritten', async () => {
    const wrapper = await quickPage({ ...pair, relations: [...pair.relations, ...pair.relations] })
    expect(wrapper.text()).toContain('请返回列表使用可视建模')
    expect(button(wrapper, '发布模型')).toBeUndefined()
    expect(mocks.authorization).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('clears old preview on denial and still allows a separately checked publish request', async () => {
    const wrapper = await quickPage(single)
    mocks.preview.mockResolvedValueOnce({ columns: ['code'], items: [], summary: { result_count: 173 } })
    await button(wrapper, '预览数据').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('173')
    mocks.preview.mockRejectedValueOnce({ response: { status: 403, data: { detail: { message: '无预览权限' } } } })
    await button(wrapper, '预览数据').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('173')
    expect(wrapper.text()).toContain('无预览权限')
    mocks.publish.mockRejectedValueOnce({ response: { status: 409, data: { detail: '发布未通过', issues: [{ code: 'missing', target_code: 'staff', message: '绑定失效' }] } } })
    await button(wrapper, '发布模型').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('发布未通过')
    expect(wrapper.text()).toContain('staff：绑定失效')
    expect(mocks.publish).toHaveBeenCalledOnce()
    expect(mocks.push).not.toHaveBeenCalled()
    expect(ElMessage.success).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('cannot publish after failing to read a model', async () => {
    mocks.get.mockRejectedValueOnce({ response: { status: 403, data: { detail: '缺少模型资源权' } } })
    const wrapper = await quickPage(single)
    expect(wrapper.text()).toContain('缺少模型资源权')
    expect(button(wrapper, '发布模型')).toBeUndefined()
    wrapper.unmount()
  })
})

describe('R17 release requests', () => {
  it.each(['publish', 'release'] as const)('posts expected_version to %s and preserves issues through the client interceptor', async action => {
    const actual = await vi.importActual<typeof import('@/api/warehouse')>('@/api/warehouse')
    const original = api.defaults.adapter
    const issue = { code: 'missing', message: '需要确认' }
    const adapter = vi.fn(async config => { throw { config, response: { status: 409, data: { detail: { message: '拒绝', issues: [issue] } } } } })
    api.defaults.adapter = adapter
    try {
      const submit = action === 'publish' ? actual.publishModel : actual.releaseModel
      await expect(submit(4, 3)).rejects.toMatchObject({ response: { data: { detail: '拒绝', issues: [issue] } } })
      expect(adapter.mock.calls[0][0]).toMatchObject({ method: 'post', url: `/warehouse/models/4/${action}`, data: JSON.stringify({ expected_version: 3 }) })
    } finally { api.defaults.adapter = original }
  })
})

describe('R17 model validation and direct publishing', () => {
  it('clears old preview results on denial, then continues to configuration checks', async () => {
    const wrapper = await page()
    await button(wrapper, '上一步').trigger('click')
    expect(mocks.preview).not.toHaveBeenCalled()
    mocks.preview.mockResolvedValueOnce({ columns: [], items: [], summary: { main_count: 173 } })
    await button(wrapper, '预览数据').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('173')
    mocks.preview.mockRejectedValueOnce({ response: { status: 403, data: { detail: '无预览权限' } } })
    await button(wrapper, '预览数据').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('173')
    expect(wrapper.text()).toContain('无预览权限')
    expect(mocks.previewV2).toHaveBeenCalledOnce()
    await button(wrapper, '下一步').trigger('click')
    expect(button(wrapper, '发布').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps a validation step and publishes without a child publish method or a passing client snapshot', async () => {
    const wrapper = await page()
    expect(wrapper.text()).toContain('建模校验')
    expect(wrapper.text()).not.toContain('模型准入')
    expect(wrapper.text()).toContain('需检查')
    expect(button(wrapper, '发布').attributes('disabled')).toBeUndefined()
    mocks.get.mockResolvedValueOnce({ ...model, version: 7 }).mockResolvedValue({ ...model, version: 7, status: 'published' })
    await button(wrapper, '发布').trigger('click')
    await flushPromises()
    expect(mocks.release).toHaveBeenCalledTimes(1)
    expect(mocks.release).toHaveBeenCalledWith(4, 3)
    expect(mocks.preview).not.toHaveBeenCalled()
    expect(mocks.previewV2).not.toHaveBeenCalled()
    expect(mocks.get.mock.invocationCallOrder[1]).toBeGreaterThan(mocks.release.mock.invocationCallOrder[0])
    expect(mocks.refresh).toHaveBeenCalledOnce()
    expect(button(wrapper, '重新发布').exists()).toBe(true)
    expect(ElMessage.success).toHaveBeenCalledTimes(1)
    expect(ElMessage.success).toHaveBeenCalledWith('发布成功')
    wrapper.unmount()
  })

  it.each([403, 409, 422])('displays server rejection and issues without success or retry (%s)', async status => {
    const wrapper = await page()
    mocks.release.mockRejectedValueOnce({ response: { status, data: { detail: { message: '发布检查未通过', issues: [{ code: 'output_binding_missing', message: '请在来源映射中确认输出字段' }] } } } })
    await button(wrapper, '发布').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('发布检查未通过')
    expect(wrapper.find('[aria-label="发布检查问题"]').text()).toContain('请在来源映射中确认输出字段')
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(mocks.release).toHaveBeenCalledOnce()
    expect(button(wrapper, '发布').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('decodes the structured rejection serialized by the shared API interceptor', async () => {
    const wrapper = await page()
    mocks.release.mockRejectedValueOnce({ response: { status: 409, data: { detail: JSON.stringify({
      message: '当前模型未通过检查', issues: [{ code: 'authorization_org_tree_unhealthy', message: '权限树健康检查未通过' }],
    }) } } })
    await button(wrapper, '发布').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe('当前模型未通过检查')
    expect(wrapper.find('[aria-label="发布检查问题"]').text()).toContain('权限树健康检查未通过')
    expect(ElMessage.success).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not publish or show success without update permission', async () => {
    const wrapper = await page()
    editable.value = false
    await flushPromises()
    expect(button(wrapper, '发布').attributes('disabled')).toBeDefined()
    await button(wrapper, '发布').trigger('click')
    expect(mocks.release).not.toHaveBeenCalled()
    expect(mocks.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('cancels without requesting publication', async () => {
    const wrapper = await page()
    mocks.confirm.mockRejectedValueOnce('cancel')
    await button(wrapper, '发布').trigger('click')
    await flushPromises()
    expect(mocks.release).not.toHaveBeenCalled()
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(button(wrapper, '发布').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('prevents duplicate publication while awaiting confirmation', async () => {
    const wrapper = await page()
    let confirm!: () => void
    mocks.confirm.mockReturnValueOnce(new Promise<void>(resolve => { confirm = resolve }))
    await button(wrapper, '发布').trigger('click')
    await button(wrapper, '发布').trigger('click')
    expect(mocks.confirm).toHaveBeenCalledOnce()
    confirm()
    await flushPromises()
    expect(mocks.release).toHaveBeenCalledOnce()
    wrapper.unmount()
  })
})

describe('R17 model checks remain read-only until an explicit governance action', () => {
  it('loads useful checks without approving, publishing or selecting an execution version', async () => {
    const wrapper = panel()
    await flushPromises()
    expect(mocks.readiness).toHaveBeenCalledTimes(1)
    expect(mocks.readiness).toHaveBeenCalledWith(4)
    expect(mocks.conversion).toHaveBeenCalledTimes(1)
    expect(mocks.conversion).toHaveBeenCalledWith(4)
    expect(mocks.authorization).toHaveBeenCalledTimes(1)
    expect(mocks.authorization).toHaveBeenCalledWith(4)
    expect(wrapper.text()).toContain('字段与结构')
    expect(wrapper.text()).toContain('来源转换证据')
    expect(wrapper.text()).toContain('权限字段与关联路径校验')
    expect(wrapper.text()).toContain('事实与权限用途声明')
    expect(wrapper.text()).toContain('变更影响分析')
    expect(wrapper.text()).not.toContain('批准转换')
    expect(wrapper.text()).not.toContain('授权合同状态')
    expect(mocks.release).not.toHaveBeenCalled()
    expect((wrapper.vm as any).publish).toBeUndefined()
    wrapper.unmount()
  })

  it('shows the affected output field and offers existing repair entries', async () => {
    mocks.readiness.mockResolvedValueOnce({ eligible: false, fields_eligible: false, checked_output_count: 2, confirmed_output_count: 1,
      issues: [{ code: 'output_binding_missing', target_kind: 'dataset_output_field', target_id: 9, target_code: 'employee_no', message: '输出字段没有标准字段确认绑定' }], isolation: null })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('employee_no：输出字段没有标准字段确认绑定')
    expect(wrapper.text()).toContain('前往输出字段')
    expect(wrapper.text()).toContain('前往标准字段目录')
    expect(wrapper.text()).toContain('前往数据清洗')
    expect(wrapper.text()).toContain('返回数据建模')
    await button(wrapper, '前往标准字段目录').trigger('click')
    expect(mocks.push).toHaveBeenCalledWith('/people/settings/field-settings')
    wrapper.unmount()
  })

  it('keeps conversion evidence read-only even when the server still requires evidence approval', async () => {
    mocks.conversion.mockResolvedValueOnce({ eligible: false, issues: [{ code: 'conversion_approval_missing', message: '最新转换证据尚未批准' }] })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('最新转换证据尚未批准')
    expect(wrapper.text()).toContain('这里只展示当前证据')
    expect(wrapper.text()).not.toContain('批准转换')
    expect(wrapper.findAll('input').some(input => input.attributes('placeholder')?.includes('批准原因'))).toBe(false)
    wrapper.unmount()
  })

  it('labels an active declaration as blocked when its model snapshot drifted', async () => {
    mocks.contracts.mockResolvedValueOnce([{ id: 7, dataset_id: 4, contract_version: 2, revision: 1, status: 'active', approved_by: 1,
      approved_at: '2026-10-28T00:00:00Z', approval_reason: 'reviewed', created_by: 1, runtime_enabled: false, schema_version: 3,
      facts: [{ alias: 'fact', table_name: 'dwd_fact', fact_key: 'fact_id', employee_key: 'employee_no', cost_center_key: null,
        allow_cost_center_summary: false, role: 'person_fact' }], output_fields: [], dimensions: [], measures: [], internal_fields: [] }])
    mocks.authorization.mockResolvedValueOnce({ eligible: false, runtime_enabled: false,
      issues: [{ code: 'authorization_contract_drift', message: '数据集来源、关联或输出结构已偏离批准快照' }] })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('已失效：模型结构已变化')
    wrapper.unmount()
  })

  it('shows missing permission anchors even when field and conversion checks pass', async () => {
    mocks.authorization.mockResolvedValueOnce({ eligible: false,
      issues: [{ code: 'permission_anchor_binding_missing', message: '人员字段 fact.employee_no 缺少唯一标准字段映射，请到来源映射确认' }] })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('人员字段 fact.employee_no 缺少唯一标准字段映射')
    expect(wrapper.text()).not.toContain('权限字段与关联路径检查通过')
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it('does not show a successful mapping check when the server rejects without issues', async () => {
    mocks.authorization.mockResolvedValueOnce({ eligible: false, issues: [] })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('权限字段与关联路径尚未通过检查，请重新检查。')
    expect(wrapper.text()).not.toContain('权限字段与关联路径检查通过')
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it('rejects refreshed evidence from a newer model rather than silently changing the publication version', async () => {
    mocks.get.mockResolvedValueOnce({ ...model, version: 7 })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('模型版本已变化')
    expect(wrapper.text()).not.toContain('来源转换证据有效')
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it('does not claim success on an empty rejected conversion or field check', async () => {
    mocks.readiness.mockResolvedValueOnce({ eligible: false, fields_eligible: false, issues: [] })
    mocks.conversion.mockResolvedValueOnce({ eligible: false, issues: [] })
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.text()).toContain('字段与结构尚未通过检查')
    expect(wrapper.text()).toContain('来源转换证据尚未通过检查')
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it('clears previous results and never reports an empty successful check after refresh fails', async () => {
    mocks.contracts.mockResolvedValueOnce([{ contract_version: 3, id: 1, status: 'draft' }])
    const wrapper = panel()
    await flushPromises()
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([true])
    expect(wrapper.text()).toContain('声明 v3')
    mocks.readiness.mockRejectedValueOnce({ response: { status: 403 } })
    await button(wrapper, '重新检查').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('声明 v3')
    expect(wrapper.text()).not.toContain('使声明生效')
    expect(wrapper.text()).toContain('无权查看建模校验结果')
    expect(wrapper.text()).toContain('尚未取得字段检查结果')
    expect(wrapper.text()).not.toContain('权限字段与关联路径检查通过')
    expect(wrapper.emitted('ready')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })
})
