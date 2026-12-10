import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, nextTick } from 'vue'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import type { PushTargetOut } from '@/api/push_targets'
import PushFieldMapper from './PushFieldMapper.vue'
import PushTargetDialog from './PushTargetDialog.vue'
import PushTargetList from './PushTargetList.vue'

const mocks = vi.hoisted(() => ({
  list: vi.fn(), update: vi.fn(), run: vi.fn(), remove: vi.fn(), capabilities: vi.fn(), hasOp: vi.fn(),
}))
vi.mock('@/api/push_targets', () => ({ pushTargetsApi: { ...mocks, sourceCapabilities: mocks.capabilities } }))
vi.mock('@/api/data', () => ({ dataApi: { columns: async () => [] } }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ hasOp: mocks.hasOp }) }))

const MappingWorkspaceStub = defineComponent({
  name: 'MappingWorkspace',
  props: ['modelValue', 'policy', 'compatibility', 'sourceFields', 'targetFields'],
  template: '<div data-test="mapping-workspace" />',
})

function mountMapper(mappings: Array<Record<string, unknown>> = []) {
  return mount(PushFieldMapper, {
    props: {
      mappings: mappings as any,
      sourceColumns: [
        {
          code: 'employee_no', label: '工号', data_type: 'string', is_pk_part: false,
          is_sensitive: false, is_visible: true, display_order: 0, auto_discovered: false,
          enum_options: null, agg_role: '', is_computed: false,
        },
      ],
      sourceAsset: 'employee_source',
    },
    global: { stubs: { MappingWorkspace: MappingWorkspaceStub } },
  })
}

describe('PushTarget 公共字段映射接入', () => {
  it('实际挂载 MappingWorkspace，并设置 push_target policy 与源字段白名单', () => {
    const wrapper = mountMapper([{ source: 'employee_no', target: 'staff_code' }])
    const workspace = wrapper.findComponent(MappingWorkspaceStub)

    expect(workspace.exists()).toBe(true)
    expect(workspace.props('policy')).toMatchObject({
      caller: 'push_target',
      source: { allowedFieldIds: ['employee_no'] },
      metadata: { permissionScope: 'warehouse.service' },
    })
    expect(workspace.props('modelValue').ruleSet.rules[0]).toMatchObject({
      type: 'field',
      sourceFields: ['employee_no'],
      targetFields: ['staff_code'],
      config: { mode: 'rename' },
    })
  })

  it('空 mapping 无损写回为空，保持原样推送语义', () => {
    const wrapper = mountMapper()
    expect((wrapper.vm as any).serialize()).toEqual({
      ok: true,
      storageMode: 'legacy_v1',
      mappings: [],
    })
  })

  it('field rename 保存时保留旧 mapping 的未知字段', () => {
    const wrapper = mountMapper([
      { source: 'employee_no', target: 'staff_code', future_option: 'keep' },
    ])
    expect((wrapper.vm as any).serialize()).toEqual({
      ok: true,
      storageMode: 'legacy_v1',
      mappings: [
        { source: 'employee_no', target: 'staff_code', future_option: 'keep' },
      ],
    })
  })

  it('非 field 规则保存为 component_v1 文档', async () => {
    const wrapper = mountMapper()
    const workspace = wrapper.findComponent(MappingWorkspaceStub)
    const document = workspace.props('modelValue')
    document.ruleSet.rules.push({
      id: 'value-rule', type: 'value_map', enabled: true, displayOrder: 0,
      sourceFields: ['employee_no'], targetFields: ['employee_no'],
      config: { mappings: { E001: 'S001' }, unmatched: 'keep' },
    })
    workspace.vm.$emit('update:modelValue', document)
    await nextTick()

    expect((wrapper.vm as any).serialize()).toMatchObject({
      ok: true,
      storageMode: 'component_v1',
      document: { ruleSet: { rules: [{ type: 'value_map' }] } },
    })
  })
})

const sheet: PushTargetOut = {
  id: 18, name: '测试在线表格', source_table: 'report:3', push_type: 'feishu_sheet', description: null,
  settings: {
    spreadsheet_token: 'sheet-fixture', wiki_url_or_token: '', sheet_id: 'tab-fixture',
    period_ym: '', start_cell: 'B2', include_header: false, batch_size: 200,
  },
  field_mappings: [], is_active: true, last_push_at: null, last_status: 'pending', last_rows: null, last_message: null,
  created_at: '', updated_at: '', source_type: 'report', source_id: '3', source_label: '测试报表',
}

const mountDialog = () => mount(PushTargetDialog, {
  props: { sourceTable: 'report:3' },
  global: {
    plugins: [ElementPlus],
    stubs: { Teleport: true, ElSelect: true, ElOption: true, MappingWorkspace: MappingWorkspaceStub, ServiceSourcePicker: true },
  },
})
const button = (wrapper: { findAll: ReturnType<typeof mount>['findAll'] }, text: string) =>
  wrapper.findAll('button').find((node) => node.text() === text)!

beforeEach(() => {
  vi.clearAllMocks()
  mocks.hasOp.mockReturnValue(true)
  mocks.capabilities.mockResolvedValue({ capabilities: {} })
  mocks.update.mockResolvedValue(sheet)
  mocks.run.mockResolvedValue({ message: '测试成功' })
  mocks.list.mockResolvedValue([sheet, { ...sheet, id: 12, name: '测试BI', push_type: 'db_snapshot' }, { ...sheet, id: 1, push_type: 'api_expose' }])
})

it('编辑飞书目标时回填并保留目标参数，空凭证不提交；只换密钥时不提交空 App ID', async () => {
  const wrapper = mountDialog()
  await wrapper.vm.open(sheet)
  await flushPromises()
  await wrapper.get('input[placeholder="如 推送到IT系统"]').setValue('仅改名称')
  await button(wrapper, '保存').trigger('click')
  await flushPromises()
  expect(mocks.update).toHaveBeenLastCalledWith(sheet.id, expect.objectContaining({ name: '仅改名称', settings: sheet.settings, secrets: {} }))

  await wrapper.vm.open(sheet)
  await wrapper.get('input[type="password"]').setValue('secret-fixture')
  await button(wrapper, '保存').trigger('click')
  await flushPromises()
  expect(mocks.update).toHaveBeenLastCalledWith(sheet.id, expect.objectContaining({ secrets: { app_secret: 'secret-fixture' } }))

  await wrapper.vm.open(sheet)
  await button(wrapper, '保存').trigger('click')
  expect(mocks.update).toHaveBeenLastCalledWith(sheet.id, expect.objectContaining({ secrets: {} }))
  wrapper.unmount()
})

it('飞书目标地址缺失时不提交保存', async () => {
  const warning = vi.spyOn(ElMessage, 'warning').mockImplementation(() => ({ close: () => {} }))
  const wrapper = mountDialog()
  await wrapper.vm.open({ ...sheet, settings: { spreadsheet_token: ' ', wiki_url_or_token: '' } })
  await button(wrapper, '保存').trigger('click')
  expect(warning).toHaveBeenCalledWith(expect.objectContaining({ message: '请填写 Spreadsheet Token 或 Wiki 链接/节点 Token' }))
  expect(mocks.update).not.toHaveBeenCalled()
  warning.mockRestore()
  wrapper.unmount()
})

it.each([true, false])('行操作按推送、编辑、更多排序，删除沿用原权限（有删除权：%s）', async (canDelete) => {
  mocks.hasOp.mockImplementation((_menu: string, op: string) => op !== 'D' || canDelete)
  const wrapper = mount(PushTargetList, {
    props: { sourceTable: 'report:3', compact: true, hideHeader: true },
    attachTo: document.body,
    global: {
      plugins: [ElementPlus],
      stubs: { PushTargetDialog: true, PushRunHistory: true },
    },
  })
  await flushPromises()
  const actions = wrapper.findAll('.push-row-actions')
  expect(actions.map((row) => row.findAll('button').map((node) => node.text() || node.attributes('aria-label')))).toEqual([
    ['立即推送', '编辑', '更多操作'], ['立即同步', '编辑', '更多操作'], ['编辑', '更多操作'],
  ])
  await actions[0].get('button').trigger('click')
  expect(mocks.run).toHaveBeenCalledWith(sheet.id)
  await flushPromises()
  await wrapper.get('.push-row-actions button[aria-label="更多操作"]').trigger('click')
  await flushPromises()
  const menu = [...document.body.querySelectorAll<HTMLElement>('.el-dropdown-menu__item')]
  expect(menu.some((item) => item.textContent?.trim() === '历史')).toBe(true)
  expect(menu.some((item) => item.textContent?.trim() === '删除')).toBe(canDelete)
  if (canDelete) {
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel')
    menu.find((item) => item.textContent?.trim() === '删除')!.click()
    await flushPromises()
    expect(confirm).toHaveBeenCalled()
    expect(mocks.remove).not.toHaveBeenCalled()
    confirm.mockRestore()
  }
  wrapper.unmount()
})
