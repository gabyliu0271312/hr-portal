import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReportList from './ReportList.vue'
import { reportErrorMessage } from '@/api/reports'
import { reactive } from 'vue'
import ReportExecutionAuthorization from '@/components/report/ReportExecutionAuthorization.vue'
import ReportViewerPanel from '@/components/report/ReportViewerPanel.vue'
import ReportBasicInfo from '@/components/report/ReportBasicInfo.vue'
import { ElMessage } from 'element-plus'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  run: vi.fn(),
  binding: vi.fn(),
  readiness: vi.fn(),
  bind: vi.fn(),
  permission: null as any,
  list: vi.fn(),
  datasets: vi.fn(),
  replace: vi.fn(),
  push: vi.fn(),
  pushReport: vi.fn(),
  route: { query: {}, fullPath: '/report/list' } as { query: Record<string, string>; fullPath: string },
}))

vi.mock('@/api/reports', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/reports')>(),
  reportsApi: {
    list: mocks.list,
    get: mocks.get,
    run: mocks.run,
    executionBinding: mocks.binding,
    executionReadiness: mocks.readiness,
    bindExecution: mocks.bind,
    create: vi.fn(),
    remove: vi.fn(),
    push: mocks.pushReport,
  },
  REPORT_VISIBILITY_LABELS: { private: '私密', scoped: '指定范围', public: '公开' },
}))
vi.mock('@/api/datasets', () => ({ datasetsApi: { list: mocks.datasets } }))
vi.mock('@/stores/user', () => ({
  useUserStore: () => mocks.permission || {
    menus: [{ code: 'report.list' }],
    hasOp: () => true,
  },
}))
vi.mock('vue-router', () => ({
  useRoute: () => mocks.route,
  useRouter: () => ({ replace: mocks.replace, push: mocks.push }),
}))

const stubs = {
  ElIcon: { template: '<span><slot /></span>' },
  ElSelect: { props: ['modelValue'], emits: ['update:modelValue', 'change'], template: '<select class="dataset-select" :value="modelValue ?? \'\'" @change="$emit(\'update:modelValue\', $event.target.value ? Number($event.target.value) : null); $emit(\'change\', Number($event.target.value))"><slot /></select>' },
  ElOption: { props: ['value', 'label'], template: '<option :value="value">{{ label }}</option>' },
  ElInput: { props: ['modelValue'], emits: ['update:modelValue'], template: '<label><input class="name-input" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" /><slot name="prefix" /></label>' },
  ElFormItem: { template: '<label><slot /></label>' },
  ElRadioGroup: { template: '<div><slot /></div>' },
  ElRadioButton: { props: ['value'], template: '<span><slot /></span>' },
  ElButton: { template: '<button @click="$emit(\'click\')"><slot /></button>' },
  ElTooltip: { template: '<span><slot /></span>' },
  ElTable: { template: '<div><slot /><slot name="empty" /></div>' },
  ElTableColumn: true, ElTag: true, ElDropdown: true, ElDropdownMenu: true, ElDropdownItem: true, ElPagination: true,
  ElEmpty: { props: ['description'], template: '<div>{{ description }}<slot /></div>' },
}
const authorizationStubs = {
  ...stubs,
  PermissionButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
  ElDrawer: { props: ['modelValue'], template: '<div v-if="modelValue"><slot /></div>' },
  'el-alert': { props: ['title', 'description'], template: '<div>{{ title }}{{ description }}<slot /></div>' },
  ElAlert: { props: ['title', 'description'], template: '<div>{{ title }}{{ description }}<slot /></div>' },
  ElForm: { template: '<form><slot /></form>' },
  ElFormItem: { template: '<label><slot /></label>' },
  ElInput: { props: ['modelValue'], emits: ['update:modelValue'], template: '<textarea :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />' },
  ElCheckbox: { props: ['modelValue'], emits: ['update:modelValue'], template: '<label><input type="checkbox" :checked="modelValue" @change="$emit(\'update:modelValue\', $event.target.checked)" /><slot /></label>' },
  FullscreenWorkspaceShell: { template: '<main><slot name="actions" /><slot name="title-extra" /><slot /></main>' },
  ReportPreviewTable: { props: ['items'], template: '<div class="result-items">{{ items }}</div>' },
  ReportRuntimeFilters: { template: '<div class="runtime-filters" />' },
}
const fixture = (id = 1) => ({ id, name: `报表${id}`, dataset_id: id + 10, can_edit: true,
  execution_version: 'authorized_v1', config: { columns: [], filters: [] }, visibility: 'private', run_count: 0 } as any)
const ready = (datasetId = 11) => ({ dataset_id: datasetId, eligible: true, runtime_enabled: true, contract_id: 8, contract_version: 2, issues: [] })
const deferred = () => { let resolve!: (value: any) => void; const promise = new Promise((r) => { resolve = r }); return { promise, resolve } }
const button = (wrapper: any, text: string) => wrapper.findAll('button').find((node: any) => node.text() === text)!

describe('021 report execution authorization', () => {
  beforeEach(() => {
    vi.useRealTimers()
    mocks.permission = reactive({ user: { id: 7 }, roles: [], menus: [{ code: 'report.list' }, { code: 'warehouse.assets' }],
      reportUpdate: true, warehouseUpdate: true,
      hasOp(code: string, op: string) { return code === 'report.list' ? (op === 'U' ? this.reportUpdate : true) : this.warehouseUpdate },
    })
    mocks.binding.mockReset().mockResolvedValue({ execution_version: 'legacy_v1', fingerprint: 'a'.repeat(64) })
    mocks.readiness.mockReset().mockResolvedValue(ready())
    mocks.bind.mockReset().mockResolvedValue({ execution_version: 'authorized_v1', fingerprint: 'a'.repeat(64) })
    mocks.get.mockReset().mockResolvedValue(fixture())
    mocks.run.mockReset().mockResolvedValue({ columns: [], items: [{ amount: 600 }], total: 1, page: 1, page_size: 50 })
  })
  afterEach(() => { mocks.permission = null; vi.restoreAllMocks() })
  const mountAuthorization = () => mount(ReportExecutionAuthorization, { props: { report: fixture() }, global: { stubs: authorizationStubs, directives: { loading: {} } } })
  async function prepare(wrapper: any) {
    await button(wrapper, '执行授权').trigger('click'); await flushPromises()
    await wrapper.get('textarea').setValue('批准无出口试点')
    await wrapper.get('input[type="checkbox"]').setValue(true)
  }
  it('requires both U permissions and can_edit before any metadata request', async () => {
    mocks.permission.warehouseUpdate = false
    const wrapper = mountAuthorization()
    expect(wrapper.find('button').exists()).toBe(false)
    expect(mocks.binding).not.toHaveBeenCalled()
    mocks.permission.warehouseUpdate = true
    await wrapper.setProps({ report: { ...fixture(), can_edit: false } })
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
  })
  it('requires warehouse view access even when update is allowed', () => {
    mocks.permission.menus = [{ code: 'report.list' }]
    const wrapper = mountAuthorization()
    expect(wrapper.find('button').exists()).toBe(false)
    expect(mocks.readiness).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('extracts safe messages after the shared interceptor stringifies details', () => {
    expect(reportErrorMessage({ response: { data: { detail: JSON.stringify({ code: 'execution_binding_stale', message: '请重新批准' }) } } }, '失败')).toBe('请重新批准')
    expect(reportErrorMessage({ detail: '网络异常' }, '失败')).toBe('网络异常')
  })
  it('rechecks current readiness and posts only fingerprint, contract version and explicit reason', async () => {
    const wrapper = mountAuthorization()
    await prepare(wrapper)
    expect(wrapper.text()).toContain('无明细下钻、复杂过滤或对外出口')
    await button(wrapper, '批准执行授权').trigger('click'); await flushPromises()
    expect(mocks.readiness).toHaveBeenCalledTimes(2)
    expect(mocks.bind).toHaveBeenCalledWith(1, { expected_fingerprint: 'a'.repeat(64), contract_id: 8, contract_version: 2, reason: '批准无出口试点' })
    expect(wrapper.emitted('approved')).toHaveLength(1)
    wrapper.unmount()
  })
  it('blocks approval when the fresh readiness no longer passes', async () => {
    const wrapper = mountAuthorization(); await prepare(wrapper)
    mocks.readiness.mockResolvedValueOnce({ ...ready(), runtime_enabled: false })
    await button(wrapper, '批准执行授权').trigger('click'); await flushPromises()
    expect(mocks.bind).not.toHaveBeenCalled()
    expect(wrapper.get('textarea').element.value).toBe('批准无出口试点')
    expect(wrapper.text()).toContain('主动重新加载')
    wrapper.unmount()
  })
  it('preserves the reason on 409 and requires an explicit reload and confirmation', async () => {
    mocks.bind.mockRejectedValueOnce({ response: { status: 409, data: { detail: { message: '报表已变化' } } } })
    const wrapper = mountAuthorization(); await prepare(wrapper)
    await button(wrapper, '批准执行授权').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('报表已变化')
    expect(wrapper.text()).not.toContain('[object Object]')
    expect(wrapper.get('textarea').element.value).toBe('批准无出口试点')
    expect(button(wrapper, '批准执行授权').attributes('disabled')).toBeDefined()
    await button(wrapper, '重新加载').trigger('click'); await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('批准无出口试点')
    expect((wrapper.get('input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
    wrapper.unmount()
  })
  it.each(['object', 'permission'])('ignores pending approval after %s changes, without success feedback', async (kind) => {
    const pending = deferred(); mocks.bind.mockReturnValue(pending.promise)
    const success = vi.spyOn(ElMessage, 'success')
    const wrapper = mountAuthorization(); await prepare(wrapper)
    await button(wrapper, '批准执行授权').trigger('click'); await flushPromises()
    if (kind === 'object') await wrapper.setProps({ report: fixture(2) })
    else mocks.permission.warehouseUpdate = false
    await flushPromises(); pending.resolve({ execution_version: 'authorized_v1', fingerprint: 'a'.repeat(64) }); await flushPromises()
    expect(success).not.toHaveBeenCalled(); expect(wrapper.emitted('approved')).toBeUndefined()
    wrapper.unmount()
  })
  it('runs authorized-version reports through the normal report entry without an execution-authorization button', async () => {
    const wrapper = mount(ReportViewerPanel, { props: { reportId: 1 }, global: { stubs: authorizationStubs, directives: { loading: {} } } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('当前授权范围内汇总')
    expect(wrapper.find('.runtime-filters').exists()).toBe(true)
    expect(wrapper.find('.result-items').text()).toContain('600')
    expect(wrapper.text()).not.toContain('执行授权')
    mocks.run.mockRejectedValueOnce({ response: { data: { detail: { message: '运行校验失败' } } } })
    await (wrapper.vm as any).run(); await flushPromises()
    expect(wrapper.text()).toContain('运行校验失败')
    expect(wrapper.text()).not.toContain('[object Object]')
    expect(wrapper.find('.result-items').exists()).toBe(false)
    wrapper.unmount()
  })
  it('discards late readiness after switching the report', async () => {
    const pending = deferred(); mocks.readiness.mockReturnValueOnce(pending.promise)
    const wrapper = mountAuthorization()
    await button(wrapper, '执行授权').trigger('click'); await flushPromises()
    await wrapper.setProps({ report: fixture(2) })
    mocks.readiness.mockResolvedValueOnce(ready(12))
    await button(wrapper, '执行授权').trigger('click'); await flushPromises()
    pending.resolve({ ...ready(), contract_id: 999 }); await flushPromises()
    expect(wrapper.text()).toContain('报表2')
    expect(wrapper.text()).not.toContain('999')
    wrapper.unmount()
  })
  it('discards a late run response after switching the report', async () => {
    const pending = deferred(); mocks.run.mockReturnValueOnce(pending.promise)
    const wrapper = mount(ReportViewerPanel, { props: { reportId: 1 }, global: { stubs: authorizationStubs, directives: { loading: {} } } })
    await flushPromises()
    mocks.get.mockResolvedValueOnce(fixture(2))
    mocks.run.mockResolvedValueOnce({ columns: [], items: [{ amount: 300 }], total: 1 })
    await wrapper.setProps({ reportId: 2 }); await flushPromises()
    pending.resolve({ columns: [], items: [{ amount: 999 }], total: 1 }); await flushPromises()
    expect(wrapper.find('.result-items').text()).toContain('300')
    expect(wrapper.text()).not.toContain('999')
    wrapper.unmount()
  })
  it('discards a late run response after permission revocation', async () => {
    const pending = deferred(); mocks.run.mockReturnValueOnce(pending.promise)
    const wrapper = mount(ReportViewerPanel, { props: { reportId: 1 }, global: { stubs: authorizationStubs, directives: { loading: {} } } })
    await flushPromises(); mocks.permission.menus = []; await flushPromises()
    pending.resolve({ columns: [], items: [{ amount: 999 }], total: 1 }); await flushPromises()
    expect(wrapper.text()).not.toContain('999')
    expect(wrapper.text()).toContain('权限已变更')
    wrapper.unmount()
  })
})

describe('report dataset selection', () => {
  it('shows only allowed datasets and flags a revoked current dataset without exposing its metadata', () => {
    const wrapper = mount(ReportBasicInfo, {
      props: {
        name: '已有报表', description: '', datasetId: 99, visibility: 'private', scopeStrategy: null,
        acl: [], datasets: [{ id: 8, name: '有权数据集', is_active: true }] as any,
        currentDataset: null, datasetUnavailable: true,
      },
      global: { stubs },
    })
    expect(wrapper.text()).toContain('当前绑定的数据集已无权访问')
    expect(wrapper.text()).not.toContain('无权来源表')
    expect(wrapper.findAllComponents({ name: 'ElOption' }).map(item => item.props('value'))).not.toContain(99)
    wrapper.unmount()
  })
})

describe('ReportList', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mocks.list.mockReset().mockResolvedValue([])
    mocks.datasets.mockReset().mockResolvedValue([{ id: 8, name: '工资数据集' }])
    mocks.replace.mockReset().mockResolvedValue(undefined)
    mocks.push.mockReset()
    mocks.pushReport.mockReset().mockResolvedValue([{ ok: true, rows: 2 }])
    mocks.route.query = {}
    mocks.route.fullPath = '/report/list'
  })

  afterEach(() => {
    mocks.permission = null
    vi.useRealTimers()
  })

  it('filters automatically without query or reset buttons', async () => {
    const wrapper = mount(ReportList, {
      global: { stubs, directives: { loading: {} } },
    })
    await flushPromises()
    expect(mocks.list).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('查询')
    expect(wrapper.text()).not.toContain('重置')
    expect(wrapper.findAll('th').map(header => header.text())).toEqual(['报表名称', '描述', '数据集', '所有者', '操作'])
    expect(wrapper.get('.list-toolbar').element.firstElementChild?.querySelector('input')?.getAttribute('aria-label')).toBe('搜索报表名称')

    await wrapper.get('input[aria-label="搜索报表名称"]').setValue('薪酬')
    await vi.advanceTimersByTimeAsync(299)
    expect(mocks.list).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()
    expect(mocks.list).toHaveBeenLastCalledWith({ dataset_id: undefined, keyword: '薪酬' })
    expect(mocks.replace).toHaveBeenLastCalledWith({ query: { keyword: '薪酬' } })

    await wrapper.get('button[aria-label="清除搜索"]').trigger('click')
    await flushPromises()
    expect(mocks.list).toHaveBeenLastCalledWith({ dataset_id: undefined, keyword: undefined })

    await wrapper.get('.dataset-select').setValue('8')
    await flushPromises()
    expect(mocks.list).toHaveBeenLastCalledWith({ dataset_id: 8, keyword: undefined })
    wrapper.unmount()
  })

  it('keeps descriptions in their own column and paginates the actual results', async () => {
    mocks.list.mockResolvedValueOnce(Array.from({ length: 21 }, (_, index) => ({
      ...fixture(index + 1), description: `说明${index + 1}`,
    })))
    const wrapper = mount(ReportList, { global: { stubs } })
    await flushPromises()

    const cells = wrapper.findAll('tbody tr:first-child td')
    expect(cells[0].text()).not.toContain('说明1')
    expect(cells[1].text()).toBe('说明1')
    expect(wrapper.findAll('tbody tr')).toHaveLength(20)
    expect(wrapper.get('.result-count').text()).toBe('共 21 条')
    expect(wrapper.get<HTMLSelectElement>('select[aria-label="每页条数"]').element.value).toBe('20')
    expect(wrapper.find('[aria-label="跳至页码"]').exists()).toBe(false)

    await wrapper.get('button[aria-label="下一页"]').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('.report-description').text()).toBe('说明21')
    expect(mocks.replace).toHaveBeenLastCalledWith({ query: { page: '2' } })
    await wrapper.get('.report-name-link').trigger('click')
    expect(mocks.push).toHaveBeenLastCalledWith({ path: '/report/run/21', query: { returnTo: '/report/list' } })

    await wrapper.get<HTMLSelectElement>('select[aria-label="每页条数"]').setValue('10')
    expect(wrapper.get('[aria-current="page"]').text()).toBe('1')
    expect(wrapper.findAll('tbody tr')).toHaveLength(10)
    expect(wrapper.get('.report-description').text()).toBe('说明1')
    expect(mocks.replace).toHaveBeenLastCalledWith({ query: { page_size: '10' } })
    expect(mocks.list).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('keeps the page-size selector available when only one page is needed', async () => {
    mocks.route.query = { page_size: '50' }
    mocks.list.mockResolvedValueOnce([fixture()])
    const wrapper = mount(ReportList, { global: { stubs } })
    await flushPromises()

    expect(wrapper.get('[aria-current="page"]').text()).toBe('1')
    expect(wrapper.get('button[aria-label="上一页"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button[aria-label="下一页"]').attributes('disabled')).toBeDefined()
    const size = wrapper.get<HTMLSelectElement>('select[aria-label="每页条数"]')
    expect(size.element.value).toBe('50')
    expect(size.findAll('option').map(option => option.text())).toEqual(['10 条/页', '20 条/页', '50 条/页', '100 条/页'])
    await size.setValue('20')
    expect(mocks.replace).toHaveBeenLastCalledWith({ query: {} })
    wrapper.unmount()
  })

  it('puts push next to edit only for editable reports with an active target', async () => {
    mocks.list.mockResolvedValue([
      { ...fixture(), active_push_target_count: 1 },
      { ...fixture(2), active_push_target_count: 0 },
      { ...fixture(3), active_push_target_count: 1, can_edit: false },
    ])
    const wrapper = mount(ReportList, { global: { stubs: { ...stubs, ElDropdown: { template: '<div><slot /></div>' } } } })
    await flushPromises()

    const [eligible, noTarget, readOnly] = wrapper.findAll('.row-actions')
    expect(eligible.findAll('button.performance-button--link').map(node => node.text())).toEqual(['编辑', '推送', '更多'])
    expect(readOnly.get('button.performance-button--link').text()).toBe('编辑为副本')
    expect(noTarget.text()).not.toContain('推送')
    expect(readOnly.text()).not.toContain('推送')
    await button(eligible, '推送').trigger('click')
    await flushPromises()
    expect(mocks.pushReport.mock.calls).toEqual([[1]])
    wrapper.unmount()
  })

  it('keeps the report link without exposing actions to a viewer without write permissions', async () => {
    mocks.permission = { menus: [{ code: 'report.list' }], hasOp: () => false }
    mocks.list.mockResolvedValueOnce([{ ...fixture(), active_push_target_count: 1 }])
    const wrapper = mount(ReportList, { global: { stubs } })
    await flushPromises()

    expect(wrapper.get('.report-name-link').text()).toBe('报表1')
    expect(wrapper.text()).not.toContain('新建报表')
    expect(wrapper.get('.row-actions').text()).toBe('')
    expect(wrapper.get('.row-actions').findComponent({ name: 'ElDropdown' }).exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows an inline retry state when loading fails', async () => {
    mocks.list.mockRejectedValueOnce({ response: { data: { detail: '服务暂不可用' } } })
    const wrapper = mount(ReportList, {
      global: { stubs, directives: { loading: {} } },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('服务暂不可用')
    await button(wrapper, '重新加载').trigger('click')
    await flushPromises()
    expect(mocks.list).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.report-empty').text()).toContain('暂无报表')
    wrapper.unmount()
  })
})
