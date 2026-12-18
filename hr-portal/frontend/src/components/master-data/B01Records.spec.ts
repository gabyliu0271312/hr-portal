import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import RecordEntityRecords from './RecordEntityRecords.vue'
import RecordAccessEditor from './RecordAccessEditor.vue'
import PersonReferencePicker from './PersonReferencePicker.vue'
import EntityDefinitionList from './EntityDefinitionList.vue'
import MasterDataEntities from '@/views/system/MasterDataEntities.vue'
import Scopes from '@/views/system/Scopes.vue'
import { distinctApi, treesApi } from '@/api/data'

const api = vi.hoisted(() => ({ recordEntities: vi.fn(), records: vi.fn(), record: vi.fn(), list: vi.fn(), publish: vi.fn(), recordAccess: vi.fn(), setUserRecordAccess: vi.fn(), scopes: vi.fn(), createScope: vi.fn(), updateScope: vi.fn(), persons: vi.fn() }))
vi.mock('@/api/masterData', () => ({ masterDataApi: api }))
vi.mock('@/api/scopes', () => ({ scopesApi: { list: api.scopes, create: api.createScope, update: api.updateScope } }))
vi.mock('@/api/data', () => ({ treesApi: { orgComparison: vi.fn(), ccComparison: vi.fn(), ccCandidate: vi.fn(), costCenter: vi.fn().mockResolvedValue([]), org: vi.fn().mockResolvedValue([]) }, distinctApi: { persons: api.persons, employmentTypes: vi.fn().mockResolvedValue([]), employmentEntities: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/api/client', () => ({ api: { get: vi.fn().mockResolvedValue({ data: { items: [], total: 0 } }) } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn() }, ElMessageBox: { confirm: vi.fn() } }))
const store = reactive({ user: { id: 7 }, menus: [{ code: 'system.master_entities' }, { code: 'system.scopes' }], writable: true, hasOp: () => store.writable })
vi.mock('@/stores/user', () => ({ useUserStore: () => store }))
const Box = defineComponent({ template: '<div><slot name="header"/><slot/><slot name="footer"/></div>' })
const Button = defineComponent({ props: ['disabled', 'op', 'menu'], template: '<button :disabled="disabled"><slot/></button>' })
const stubs = { PermissionButton: Button, ElCard: Box, ElForm: Box, ElFormItem: Box, ElDrawer: Box, ElTable: defineComponent({ props: ['data'], template: '<div>{{ JSON.stringify(data) }}<slot/></div>' }), ElTableColumn: true, ElPagination: true, ElInput: true, ElInputNumber: true, ElSelect: true, ElOption: true, ElEmpty: true, ElDescriptions: Box, ElDescriptionsItem: Box, ElAlert: defineComponent({ props: ['title'], template: '<p>{{ title }}</p>' }), ElCheckbox: true, ElSwitch: true, ElIcon: true, ElButton: Button, HierarchyTreePicker: true }
const options = { global: { stubs, directives: { loading: () => {} } } }
const entity = { id: 12, name: '人员', entity_code: 'person', revision: 4, is_active: true, description: '定义' }
const records = { total: 42, fields: [{ id: 5, name: '工作地', code: 'work_location' }], items: [{ id: 9, revision: 0, created_at: '2026-10-29T00:00:00Z', values: { '5': 'SYNTHETIC' } }] }
const oldTag = { id: 3, name: '旧标签', description: '', dimension: 'org', org_scope_enabled: false, org_scope_unlimited: false, selections: [], person_scope_enabled: true, filters: [{ field_code: 'person', operator: 'eq', values: ['旧姓名'] }], person_references: [], used_by_users: 0, created_at: '', updated_at: '' }
const click = async (wrapper: ReturnType<typeof mount>, label: string) => { await wrapper.findAll('button').find(b => b.text() === label)!.trigger('click'); await flushPromises() }
beforeEach(() => {
  vi.clearAllMocks(); store.user = { id: 7 }; store.writable = true; store.menus = [{ code: 'system.master_entities' }, { code: 'system.scopes' }]
  api.recordEntities.mockResolvedValue({ items: [entity], total: 1 }); api.records.mockResolvedValue(records); api.record.mockResolvedValue(records)
  api.list.mockResolvedValue({ items: [entity], total: 1 }); api.recordAccess.mockResolvedValue({ user_ids: [21], role_ids: [4] }); api.setUserRecordAccess.mockResolvedValue({ ok: true })
  api.scopes.mockResolvedValue([]); api.createScope.mockResolvedValue({}); api.updateScope.mockResolvedValue({})
})

describe('B01.b read-only records and access', () => {
  it('reads ACL entities independently of definition owner and paginates with the field-ID contract', async () => {
    const wrapper = mount(RecordEntityRecords, options); await flushPromises()
    expect(api.list).not.toHaveBeenCalled(); expect(api.records).toHaveBeenCalledWith(12, { offset: 0, limit: 20 })
    expect(wrapper.text()).toContain('SYNTHETIC'); expect(wrapper.text()).not.toContain('新增记录')
    wrapper.findComponent({ name: 'ElPagination' }).exists()
    ;(wrapper.vm as any).page = 2; await flushPromises()
    expect(api.records).toHaveBeenLastCalledWith(12, { offset: 20, limit: 20 }); wrapper.unmount()
  })
  it('clears records and fields on errors, rejecting late data after identity changes', async () => {
    const wrapper = mount(RecordEntityRecords, options); await flushPromises()
    let resolve!: (value: unknown) => void
    api.records.mockReturnValueOnce(new Promise(r => { resolve = r }))
    void (wrapper.vm as any).loadRecords(); await flushPromises()
    api.recordEntities.mockResolvedValue({ items: [], total: 0 }); store.user = { id: 8 }; await flushPromises()
    resolve(records); await flushPromises()
    expect(wrapper.text()).not.toContain('SYNTHETIC'); wrapper.unmount()
  })
  it('uses detail API and clears stale results when detail becomes forbidden', async () => {
    const wrapper = mount(RecordEntityRecords, options); await flushPromises()
    await (wrapper.vm as any).showDetail(9); await flushPromises()
    expect(api.record).toHaveBeenCalledWith(12, 9); expect(wrapper.text()).toContain('记录详情 · 9')
    api.record.mockRejectedValue({ response: { status: 404, data: { detail: '记录不存在或无权访问' } } })
    await (wrapper.vm as any).showDetail(9); await flushPromises()
    expect(wrapper.text()).not.toContain('SYNTHETIC'); expect(api.record).toHaveBeenLastCalledWith(12, 9); wrapper.unmount()
  })
  it('does not request business data without menu access', async () => {
    store.menus = []
    api.recordEntities.mockClear(); api.records.mockClear()
    const wrapper = mount(RecordEntityRecords, options); await flushPromises()
    expect(api.recordEntities).not.toHaveBeenCalled(); expect(api.records).not.toHaveBeenCalled(); wrapper.unmount()
  })
  it('uses the narrow user grant API without replacing role or other-user ACLs', async () => {
    const wrapper = mount(RecordAccessEditor, { ...options, props: { userId: 21, enabled: true } }); await flushPromises()
    await click(wrapper, '撤销直接授权')
    expect(api.setUserRecordAccess).toHaveBeenCalledWith(12, 21, false)
    expect(wrapper.text()).toContain('未直接授权'); wrapper.unmount()
  })
  it('keeps failed ACL writes unusable until reload and ignores late ACL responses', async () => {
    const wrapper = mount(RecordAccessEditor, { ...options, props: { userId: 21, enabled: true } }); await flushPromises()
    api.setUserRecordAccess.mockRejectedValue({ response: { data: { detail: '拒绝授权' } } })
    await click(wrapper, '撤销直接授权'); expect(api.setUserRecordAccess).toHaveBeenCalledWith(12, 21, false); expect(wrapper.text()).not.toContain('撤销直接授权')
    let resolve!: (value: unknown) => void
    api.recordAccess.mockReturnValueOnce(new Promise(r => { resolve = r }))
    void (wrapper.vm as any).loadAccess(); await flushPromises(); await wrapper.setProps({ enabled: false })
    resolve({ user_ids: [21], role_ids: [] }); await flushPromises(); expect(wrapper.text()).toBe(''); wrapper.unmount()
  })
  it('publishes with revision and displays published status', async () => {
    api.publish.mockResolvedValue({ ...entity, revision: 5, published_at: '2026-10-29T00:00:00Z' })
    const wrapper = mount(MasterDataEntities, options); await flushPromises()
    wrapper.findComponent(EntityDefinitionList).vm.$emit('publish', entity); await flushPromises()
    expect(api.publish).toHaveBeenCalledWith(12, 4)
    expect(wrapper.findComponent(EntityDefinitionList).props('items')[0].published_at).toBeTruthy(); wrapper.unmount()
  })
})

describe('B13 organization comparison', () => {
  const read = vi.mocked(treesApi.orgComparison)
  const node = { id: '2', code: 'SYNTH', parent_id: '1', path: '/根/甲/', expected_path: '/根/甲/', level: 1, active: true, legacy: ['SYNTH'], projected: ['SYNTH'] }
  const initial = { nodes: [node], tags: [], changed_users: 0 }
  const mountPage = () => mount(Scopes, { global: { ...options.global, stubs: { ...stubs, UiDrawerShell: Box,
    UiTable: defineComponent({ props: ['rows'], template: '<div>{{ JSON.stringify(rows) }}</div>' }) } } })
  it('reads approved candidates on demand with a separate server baseline and clears stale results', async () => {
    const candidate = vi.mocked(treesApi.ccCandidate)
    const snapshot = { batch: 'batch42', source_count: 1, source_fields: ['code','name'], version: '1.2.3', read_at: '2026-10-01T00:00:00Z',
      baseline: { ...initial, nodes: [{ ...node, code: 'OLD' }] },
      candidate: { ...initial, nodes: [{ ...node, code: 'NEW', id: 'new:NEW' }] } }
    store.menus.push({ code: 'people.cost_center' }, { code: 'system.users' }, { code: 'ucp.pipelines' })
    vi.mocked(treesApi.ccComparison).mockResolvedValue(initial)
    const wrapper = mountPage()
    try {
      await click(wrapper, '成本中心树对照')
      expect(candidate).not.toHaveBeenCalled()
      candidate.mockResolvedValueOnce(snapshot)
      await click(wrapper, '读取写前候选')
      for (const text of ['batch42', '1.2.3', 'OLD', 'NEW', '待分配', '来源缺行']) expect(wrapper.text()).toContain(text)
      expect(wrapper.text()).not.toMatch(/new:NEW|SYNTH/)
      expect(wrapper.text()).toContain('来源字段：编码、名称')
      expect(wrapper.text()).toContain('保留现有上级和启停状态')
      expect(wrapper.text()).toContain('新增默认挂根并启用')
      for (const [fields, note] of [[['parent_code'], '保留现有启停状态'], [['is_active'], '保留现有上级'],
        [['parent_code', 'is_active'], '来源字段：编码、名称、上级编码、启停状态']] as const) {
        candidate.mockResolvedValueOnce({ ...snapshot, source_fields: ['code','name', ...fields] })
        await click(wrapper, '读取写前候选')
        expect(wrapper.text()).toContain(note)
        expect(wrapper.text()).not.toContain('保留现有上级和启停状态')
      }
      await click(wrapper, '返回现树')
      expect(wrapper.text()).toContain('首次读取')
      expect(wrapper.text()).not.toMatch(/batch42|OLD|NEW/)
      for (const [status, text] of [[409, '候选批次无法核验'], [403, '无权'], [500, '读取失败']] as const) {
        candidate.mockRejectedValueOnce({ response: { status, data: { detail: 'private' } } })
        await click(wrapper, '读取写前候选')
        expect(wrapper.text()).toContain(text)
        expect(wrapper.text()).not.toMatch(/private|batch42|OLD|NEW/)
      }
      let finish!: () => void
      candidate.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve(snapshot) }))
      await click(wrapper, '读取写前候选')
      expect(wrapper.text()).toContain('正在读取')
      store.menus.pop(); finish(); await flushPromises()
      expect(wrapper.text()).not.toMatch(/batch42|读取写前候选|NEW/)
    } finally { wrapper.unmount() }
  })
  it('isolates cost center comparison and tracks ownership, identity and projected grants', async () => {
    const ccRead = vi.mocked(treesApi.ccComparison)
    const center = { ...node, name: '甲', path: '/甲/', expected_path: '/甲/', source_mode: 'external_sync' as const, ambiguous: true }
    const tag = { id: '12', invalid: false, mixed: false, unlimited: false, selections: ['2:1'], legacy: ['A'], projected: ['B'] }
    store.menus.push({ code: 'people.cost_center' })
    const wrapper = mountPage()
    try {
      expect(wrapper.text()).not.toContain('成本中心树对照')
      store.menus.push({ code: 'system.users' }); await flushPromises()
      expect(wrapper.text()).not.toContain('组织树对照')
      expect(ccRead).not.toHaveBeenCalled()
      ccRead.mockResolvedValueOnce({ ...initial, nodes: [center], tags: [tag] })
      await click(wrapper, '成本中心树对照')
      expect(wrapper.text()).toContain('路径歧义')
      expect(wrapper.text()).toContain('外部托管')
      ccRead.mockResolvedValueOnce({ ...initial, nodes: [{ ...center, name: '乙', parent_id: '8', source_mode: 'local', active: false }], tags: [{ ...tag, projected: [] }] })
      await click(wrapper, '重新对照')
      for (const text of ['名称变化', '本地维护', '上级 ID 变化', '启停状态', '父链授权变化']) expect(wrapper.text()).toContain(text)
      expect(read).not.toHaveBeenCalled()
      expect(api.persons).not.toHaveBeenCalled()
      ccRead.mockRejectedValueOnce({ response: { status: 409, data: { detail: '成本中心上级编码不存在或与父链不符，停止对照' } } })
      await click(wrapper, '重新对照')
      expect(wrapper.text()).toContain('上级编码不存在或与父链不符')
      expect(wrapper.text()).not.toMatch(/SYNTH|private/)
      for (const [status, message] of [[409, '结构异常'], [500, '读取失败'], [403, '无权']] as const) {
        ccRead.mockRejectedValueOnce({ response: { status, data: { detail: 'private' } } })
        await click(wrapper, '重新对照')
        expect(wrapper.text()).toContain(message)
        expect(wrapper.text()).not.toMatch(/SYNTH|private/)
        ccRead.mockResolvedValueOnce({ ...initial, nodes: [] }); await click(wrapper, '重新对照')
        expect(wrapper.text()).toContain('暂无成本中心节点')
        expect(wrapper.text()).not.toContain('节点消失')
      }
      let finish!: () => void
      ccRead.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve({ ...initial, nodes: [center] }) }))
      await click(wrapper, '重新对照')
      expect(wrapper.text()).toContain('正在核验')
      store.menus.pop(); finish(); await flushPromises()
      expect(wrapper.text()).not.toMatch(/成本中心树对照|SYNTH/)
    } finally { wrapper.unmount() }
  })
  it('compares stable IDs and state only after rechecking access; drops failed reads', async () => {
    const wrapper = mountPage()
    try {
      expect(wrapper.text()).not.toContain('组织树对照')
      store.menus.push({ code: 'people.organization' }, { code: 'system.users' }); await flushPromises()
      expect(read).not.toHaveBeenCalled()
      read.mockResolvedValueOnce(initial)
      await click(wrapper, '组织树对照')
      expect(wrapper.text()).toContain('首次读取')
      read.mockResolvedValueOnce({ ...initial, nodes: [{ ...node, id: '9', active: false }] })
      await click(wrapper, '重新对照')
      expect(wrapper.text()).toContain('存续 ID')
      expect(wrapper.text()).toContain('启停状态')
      read.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'private' } } })
      await click(wrapper, '重新对照')
      expect(wrapper.text()).toContain('无权')
      expect(wrapper.text()).not.toMatch(/SYNTH|private/)
      read.mockResolvedValueOnce(initial); await click(wrapper, '重新对照')
      expect(wrapper.text()).toContain('首次读取')
    } finally { wrapper.unmount() }
  })
  it('separates current range discrepancies from changes since opening, even for equal counts', async () => {
    store.menus.push({ code: 'people.organization' }, { code: 'system.users' })
    const wrapper = mountPage()
    const tag = { id: '12', invalid: false, mixed: false, unlimited: false, selections: ['2:1'], legacy: ['A'], projected: ['B'] }
    try {
      read.mockResolvedValueOnce({ ...initial, tags: [tag], changed_users: 1 })
      await click(wrapper, '组织树对照')
      expect(wrapper.text()).toContain('− A')
      expect(wrapper.text()).toContain('+ B')
      read.mockResolvedValueOnce({ ...initial, nodes: [{ ...node, code: 'NEW' }], tags: [{ ...tag, invalid: true, selections: [] }] })
      await click(wrapper, '重新对照')
      for (const text of ['编码变化', '节点消失', '新增节点', '组织段规则变化', '引用失效或冲突', '并集差异账号数变化']) expect(wrapper.text()).toContain(text)
      read.mockResolvedValueOnce({ ...initial, tags: [tag], changed_users: 1 })
      await click(wrapper, '重新对照')
      expect(wrapper.text()).not.toMatch(/编码变化|组织段规则变化|节点消失/)
      expect(api.createScope).not.toHaveBeenCalled()
      expect(api.updateScope).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
  it('discards a late read on identity change', async () => {
    store.menus.push({ code: 'people.organization' }, { code: 'system.users' })
    const wrapper = mountPage()
    let finish!: () => void
    try {
      read.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve(initial) }))
      await click(wrapper, '组织树对照'); store.user.id++; finish(); await flushPromises()
      expect(wrapper.text()).not.toContain('首次读取')
    } finally { wrapper.unmount() }
  })
})

describe('B05 organization references', () => {
  const tag = { ...oldTag, org_scope_enabled: true, person_scope_enabled: false, filters: [], selections: [{ node_id: 7, include_descendants: true }] }
  const branch = { id: 7, name: '新名称', code: 'A', parent_id: null, level: 1, is_active: true, is_leaf: true, children: [], can_select: true, can_include_descendants: true, can_unlimited: false }
  it('checks cost centers on each open without reading employees or keeping revoked selections', async () => {
    const cc = vi.mocked(treesApi.costCenter)
    const center = { ...tag, dimension: 'cost_center' }
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    try {
      expect(distinctApi.employmentTypes).not.toHaveBeenCalled()
      cc.mockResolvedValueOnce([branch])
      await vm.openEdit(center); await vm.save()
      expect(api.updateScope).toHaveBeenCalledWith(3, expect.objectContaining({ dimension: 'cost_center', selections: tag.selections }))
      cc.mockResolvedValueOnce([{ ...branch, name: '改名中心', can_include_descendants: false }])
      await vm.openEdit(center); await vm.save()
      expect(vm.currentTree[0].name).toBe('改名中心')
      vm.form.org_scope_unlimited = true; await vm.save()
      vm.drawerOpen = false
      cc.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'private' } } })
      await vm.openEdit(center); await vm.save()
      expect(vm.currentTree).toEqual([])
      expect(wrapper.text()).toContain('没有成本中心选择权限')
      expect(api.updateScope).toHaveBeenCalledTimes(1)
      expect(cc).toHaveBeenCalledTimes(3)
      expect(treesApi.org).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
  it('blocks pending center creation and ignores the response after changing dimension', async () => {
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    try {
      let finish!: () => void
      vi.mocked(treesApi.costCenter).mockReturnValueOnce(new Promise(resolve => { finish = () => resolve([branch]) }))
      vm.openCreate(); vm.form.name = '中心'; vm.form.selections = tag.selections
      await vm.save(); expect(api.createScope).not.toHaveBeenCalled()
      vi.mocked(treesApi.org).mockResolvedValueOnce([{ ...branch, name: '同号组织' }])
      vm.form.dimension = 'org'; finish(); await flushPromises()
      expect(vm.currentTree[0].name).toBe('同号组织')
      expect(vm.form.selections).toEqual([])
    } finally { wrapper.unmount() }
  })
  it('reloads by ID on open and blocks stale, unlimited and expanded grants', async () => {
    const org = vi.mocked(treesApi.org)
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    try {
      expect(org).not.toHaveBeenCalled()
      org.mockResolvedValueOnce([branch])
      vm.openEdit(tag); await flushPromises()
      expect(vm.currentTree[0].name).toBe('新名称')
      await vm.save(); await flushPromises()
      expect(api.updateScope).toHaveBeenCalledWith(3, expect.objectContaining({ selections: tag.selections }))
      org.mockResolvedValueOnce([{ ...branch, can_include_descendants: false }])
      vm.openEdit(tag); await flushPromises(); await vm.save()
      vm.form.org_scope_unlimited = true; await vm.save()
      vm.form.org_scope_unlimited = false; vm.form.selections = [{ node_id: 99, include_descendants: false }]; await vm.save()
      expect(api.updateScope).toHaveBeenCalledTimes(1)
    } finally { wrapper.unmount() }
  })
  it('rechecks each open without rebuilding unchanged rows, but discards drafts and revoked grants', async () => {
    const org = vi.mocked(treesApi.org)
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    try {
      org.mockResolvedValueOnce([branch])
      await vm.openEdit(tag)
      const tree = vm.currentTree, selection = vm.form.selections
      vm.drawerOpen = false
      org.mockResolvedValueOnce([{ ...branch }])
      await vm.openEdit({ ...tag, selections: [{ ...tag.selections[0] }] })
      expect(vm.currentTree).toBe(tree)
      expect(vm.form.selections).toBe(selection)
      vm.form.selections = [{ node_id: 7, include_descendants: false }]
      vm.drawerOpen = false
      org.mockResolvedValueOnce([{ ...branch, name: '改名' }])
      await vm.openEdit(tag)
      expect(vm.currentTree[0].name).toBe('改名')
      expect(vm.form.selections).toEqual([{ node_id: 7, include_descendants: true }])
      vm.drawerOpen = false
      let revoke!: () => void
      org.mockReturnValueOnce(new Promise((_, reject) => { revoke = () => reject({ response: { status: 403 } }) }))
      const pending = vm.openEdit(tag)
      await flushPromises(); await vm.save()
      expect(vm.drawerOpen).toBe(false)
      revoke(); await pending
      expect(vm.currentTree).toEqual([])
      expect(vm.orgProblem).toContain('权限')
      expect(api.updateScope).not.toHaveBeenCalled()
      expect(org).toHaveBeenCalledTimes(4)
    } finally { wrapper.unmount() }
  })
  it('discards stale candidates and blocks save on permission failure', async () => {
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    try {
      let finish!: () => void
      vi.mocked(treesApi.org).mockReturnValueOnce(new Promise(resolve => { finish = () => resolve([branch]) }))
      vm.openEdit(tag); await flushPromises(); await vm.save()
      store.user.id++; finish(); await flushPromises()
      expect(vm.currentTree).toEqual([])
      vi.mocked(treesApi.org).mockRejectedValueOnce({ response: { status: 403, data: { detail: 'private' } } })
      vm.openEdit(tag); await flushPromises(); await vm.save()
      expect(vm.orgError).toContain('权限')
      expect(wrapper.text()).not.toContain('private')
      expect(api.updateScope).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
})

describe('B01.b stable Person scopes', () => {
  it('creates a standalone stable-ID scope and never searches names', async () => {
    const wrapper = mount(Scopes, options); await flushPromises(); await click(wrapper, '新建稳定人员标签')
    ;(wrapper.vm as any).form.name = '合成人员范围'
    wrapper.findComponent(PersonReferencePicker).vm.$emit('update:modelValue', [{ entity_id: 12, record_id: 9 }]); await flushPromises(); await click(wrapper, '保存')
    expect(api.createScope).toHaveBeenCalledWith(expect.objectContaining({ dimension: 'org', org_scope_enabled: false, person_scope_enabled: true, filters: [], person_references: [{ entity_id: 12, record_id: 9 }] }))
    expect(api.persons).not.toHaveBeenCalled(); wrapper.unmount()
  })
  it('round-trips new references when editing and preserves legacy text filters', async () => {
    const wrapper = mount(Scopes, options); await flushPromises()
    const vm = wrapper.vm as any
    vm.openEdit({ ...oldTag, filters: [], person_references: [{ entity_id: 12, record_id: 9 }] }); await flushPromises(); await click(wrapper, '保存')
    expect(api.updateScope).toHaveBeenLastCalledWith(3, expect.objectContaining({ person_references: [{ entity_id: 12, record_id: 9 }], filters: [] }))
    vm.openEdit(oldTag); await flushPromises(); await click(wrapper, '保存')
    expect(api.updateScope).toHaveBeenLastCalledWith(3, expect.objectContaining({ person_references: [], filters: [{ field_code: 'person', operator: 'eq', values: ['旧姓名'], order_index: 0 }] })); wrapper.unmount()
  })
  it('validates positive unique references without mapping names or requesting candidates', async () => {
    const wrapper = mount(PersonReferencePicker, { ...options, props: { modelValue: [], op: 'C' } }); const vm = wrapper.vm as any
    vm.entityId = -1; vm.recordId = 9; await click(wrapper, '添加记录引用'); expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    vm.entityId = 12; await click(wrapper, '添加记录引用'); expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([[{ entity_id: 12, record_id: 9 }]])
    wrapper.unmount()
  })
})
