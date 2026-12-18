import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import CostCenter from './CostCenter.vue'
import CostCenterCreateDialog from '@/components/master-data/CostCenterCreateDialog.vue'

const api = vi.hoisted(() => ({
  costCenterDirectory: vi.fn(),
  createCostCenter: vi.fn(),
  updateCostCenter: vi.fn(),
  deleteCostCenter: vi.fn(),
}))
vi.mock('@/api/data', () => ({ treesApi: api, TreeNode: undefined }))

const hasOpField: Record<string, 'can_create' | 'can_update' | 'can_delete' | 'can_export'> = { C: 'can_create', U: 'can_update', D: 'can_delete', E: 'can_export' }
interface MenuRow { code: string; can_create: boolean; can_update: boolean; can_delete: boolean }
const menus = reactive<MenuRow[]>([{ code: 'people.cost_center', can_create: true, can_update: true, can_delete: true }])
const store = reactive<{ user: { id: number }; menus: MenuRow[]; hasOp: (menu: string, op: string) => boolean }>({
  user: { id: 1 },
  menus,
  hasOp: (menu: string, op: string): boolean => menus.some(m => m.code === menu && Boolean(m[hasOpField[op.toUpperCase()] as keyof MenuRow])),
})
vi.mock('@/stores/user', () => ({ useUserStore: () => store }))

const stubs = {
  PageTitle: defineComponent({ props: ['title', 'description'], template: '<div class="page-title">{{ title }}<p>{{ description }}</p></div>' }),
  UiSurface: defineComponent({ template: '<div><slot/></div>' }),
  SearchInput: defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />' }),
  OrganizationTree: defineComponent({ props: ['nodes', 'searching', 'mode', 'canEdit', 'canAddChild', 'canDelete'], emits: ['edit', 'add-child', 'delete'], template: '<div class="org-tree" :data-mode="mode">{{ nodes.length }}<button class="act-edit" @click="$emit(\'edit\', nodes[0])">编辑</button><button class="act-add" @click="$emit(\'add-child\', nodes[0])">添加子</button><button class="act-del" @click="$emit(\'delete\', nodes[0])">删除</button></div>' }),
  ElAlert: defineComponent({ props: ['title', 'type'], template: '<p class="alert">{{ title }}</p>' }),
  ElCheckbox: defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], template: '<input type="checkbox" :checked="modelValue" @change="$emit(\'update:modelValue\', $event.target.checked)" />' }),
  ElEmpty: defineComponent({ props: ['description'], template: '<p class="empty">{{ description }}</p>' }),
  ElTreeSelect: defineComponent({ props: ['modelValue', 'data'], emits: ['update:modelValue'], template: '<select :value="modelValue" @change="$emit(\'update:modelValue\', Number($event.target.value))"><option v-for="item in data" :key="item.value" :value="item.value" :disabled="item.disabled">{{ item.label }}</option></select>' }),
}
const options = { global: { stubs, directives: { loading: () => {} } } }
const tree = [
  { id: 1, code: 'C1', name: '一级成本中心', parent_id: null, level: 1, is_leaf: false, is_active: true, synced_at: '2026-11-11T08:00:00+00:00', children: [] },
]

beforeEach(() => {
  vi.resetAllMocks()
  menus.length = 0; menus.push({ code: 'people.cost_center', can_create: true, can_update: true, can_delete: true })
  api.costCenterDirectory.mockResolvedValue({ tree, warnings: [], local_maintenance: true, can_create_local: true })
})

describe('cost center directory shell', () => {
  it('opens the form, saves a trimmed code and stable parent id, then refreshes the directory', async () => {
    api.createCostCenter.mockResolvedValueOnce({ ...tree[0], id: 2, code: 'C2' })
    const wrapper = mount(CostCenter, { ...options, attachTo: document.body }); await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    const dialog = wrapper.getComponent(CostCenterCreateDialog)
    const vm = dialog.vm as any
    vm.name = ' 新中心 '; vm.code = ' C2 '; vm.parentId = 1
    await flushPromises()
    const confirm = document.querySelector<HTMLButtonElement>('.cost-center-form__actions button:last-child')!
    expect(confirm.disabled).toBe(false)
    confirm.click(); await flushPromises()
    expect(api.createCostCenter).toHaveBeenCalledWith({ name: '新中心', code: 'C2', parent_id: 1 })
    expect(api.costCenterDirectory).toHaveBeenCalledWith(true)
    expect(api.costCenterDirectory.mock.calls.filter(([inactive]) => inactive === false)).toHaveLength(2)
    expect((wrapper.vm as any).creating).toBe(false)
    wrapper.unmount()
  })

  it('allows local creation in a mixed directory without enabling edit or delete', async () => {
    api.costCenterDirectory.mockResolvedValue({ tree, local_maintenance: false, can_create_local: true })
    api.createCostCenter.mockResolvedValue({ ...tree[0], id: 2, code: 'NEW' })
    const wrapper = mount(CostCenter, options); await flushPromises()
    try {
      const vm = wrapper.vm as any
      expect([vm.canEdit, vm.canAddChild, vm.canDelete]).toEqual([false, true, false])
      await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
      const top = wrapper.getComponent(CostCenterCreateDialog).vm as any
      top.name = '本地'; top.code = 'NEW'
      await top.save(); await flushPromises()
      expect(api.createCostCenter).toHaveBeenCalledWith({ name: '本地', code: 'NEW', parent_id: null })
      await wrapper.get('.act-add').trigger('click'); await flushPromises()
      const child = wrapper.findAllComponents(CostCenterCreateDialog).find(d => d.vm.mode === 'addChild')!.vm as any
      expect(child.parentId).toBe(1)
      child.name = '下级'; child.code = 'SUB'
      await child.save(); await flushPromises()
      expect(api.createCostCenter).toHaveBeenLastCalledWith({ name: '下级', code: 'SUB', parent_id: 1 })
      menus[0].can_create = false; await flushPromises()
      expect(wrapper.find('.cost-center__create').exists()).toBe(false)
      expect(vm.canAddChild).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('blocks stale parent choices and loss of creation eligibility', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    api.costCenterDirectory.mockResolvedValueOnce({ tree, local_maintenance: false })
    await wrapper.get('.act-add').trigger('click'); await flushPromises()
    const dialog = wrapper.findAllComponents(CostCenterCreateDialog).find(d => d.vm.mode === 'addChild')!
    const vm = dialog.vm as any
    expect(vm.disabled).toBe(true)
    expect(vm.nodes).toEqual([])
    api.costCenterDirectory.mockResolvedValueOnce({ tree: [], local_maintenance: true, can_create_local: true })
    await vm.loadParents()
    expect(vm.disabled).toBe(true)
    api.costCenterDirectory.mockResolvedValueOnce({ tree: [{ ...tree[0], id: 9, is_active: false, children: tree }], local_maintenance: true, can_create_local: true })
    await vm.loadParents()
    expect(vm.disabled).toBe(true)
    await vm.loadParents()
    expect(vm.disabled).toBe(false)
    vm.parentId = undefined
    vm.name = '新增'; vm.code = 'NEW'
    await vm.save()
    expect(api.createCostCenter).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('never renders an arbitrary server error in the create dialog', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    const vm = wrapper.getComponent(CostCenterCreateDialog).vm as any
    vm.name = '新增'; vm.code = 'NEW'
    api.createCostCenter.mockRejectedValueOnce({ response: { status: 500, data: { detail: 'private SQL' } } })
    await vm.save()
    expect(vm.error).not.toContain('private SQL')
    expect(vm.name).toBe('新增')
    wrapper.unmount()
  })

  it('ignores old saves across a change of identity and blocks double submit and retries after a 403', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    const vm = wrapper.getComponent(CostCenterCreateDialog).vm as any
    let finish!: () => void
    api.createCostCenter.mockReturnValueOnce(new Promise<void>(resolve => { finish = resolve }))
    vm.name = '旧'; vm.code = 'OLD'
    const old = vm.save()
    await vm.save()
    expect(api.createCostCenter).toHaveBeenCalledTimes(1)
    store.user.id++; await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    vm.name = '新'; vm.code = 'NEW'
    finish(); await old; await flushPromises()
    expect((wrapper.vm as any).creating).toBe(true)
    expect(vm.pending).toBe(false)
    api.createCostCenter.mockRejectedValueOnce({ response: { status: 403 } })
    await vm.save(); await vm.save()
    expect(vm.disabled).toBe(true)
    expect(vm.nodes).toEqual([])
    expect((wrapper.vm as any).trees).toEqual([])
    expect(wrapper.find('.cost-center__create').exists()).toBe(false)
    expect(api.createCostCenter).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('keeps duplicate-code errors in the open form without refreshing the tree', async () => {
    api.createCostCenter.mockRejectedValueOnce({ response: { status: 409, data: { detail: '成本中心编码已存在' } } })
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    const vm = wrapper.getComponent(CostCenterCreateDialog).vm as any
    vm.name = '新中心'; vm.code = 'C1'
    await vm.save(); await flushPromises()
    expect(vm.codeError).toContain('编码已存在')
    expect((wrapper.vm as any).creating).toBe(true)
    expect(api.costCenterDirectory.mock.calls.filter(([inactive]) => inactive === false)).toHaveLength(1)
    wrapper.unmount()
  })

  it('does not send a create request without create permission or required fields', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.cost-center__create').trigger('click'); await flushPromises()
    const vm = wrapper.getComponent(CostCenterCreateDialog).vm as any
    await vm.save()
    expect(vm.nameError).toBeTruthy(); expect(vm.codeError).toBeTruthy()
    menus.length = 0; menus.push({ code: 'people.cost_center', can_create: false, can_update: false, can_delete: false })
    vm.name = '新中心'; vm.code = 'C2'
    await vm.save()
    expect(api.createCostCenter).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('loads tree and renders with cc mode when authorized', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    expect(api.costCenterDirectory).toHaveBeenCalledTimes(1)
    expect(api.costCenterDirectory).toHaveBeenCalledWith(false)
    expect(wrapper.text()).toContain('成本中心')
    expect(wrapper.text()).toContain('展示所有成本中心相关的信息')
    const treeStub = wrapper.find('.org-tree')
    expect(treeStub.attributes('data-mode')).toBe('cc')
    wrapper.unmount()
  })

  it('clears data, dialogs and maintenance rights on a failed identity change', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    const vm = wrapper.vm as any
    vm.onDelete(tree[0])
    api.costCenterDirectory.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'private SQL' } } })
    store.user.id++
    await flushPromises()
    expect(vm.error).toContain('查看权限')
    expect(vm.trees).toHaveLength(0)
    expect(vm.target).toBeNull()
    expect(vm.deleting).toBe(false)
    expect(wrapper.text()).not.toContain('private SQL')
    expect(wrapper.find('.cost-center__create').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps external or unknown ownership read-only even with menu operations', async () => {
    api.costCenterDirectory.mockResolvedValueOnce({ tree, warnings: [], local_maintenance: false })
    const wrapper = mount(CostCenter, options); await flushPromises()
    const vm = wrapper.vm as any
    expect([vm.canEdit, vm.canAddChild, vm.canDelete]).toEqual([false, false, false])
    expect(wrapper.find('.cost-center__create').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps toolbar and table headers without exposing structural error details', async () => {
    api.costCenterDirectory.mockRejectedValueOnce({ response: { status: 409, data: { detail: {
      message: 'private SQL', issues: [{ code: 'cycle', message: 'private', node_code: 'A1-1' }],
    } } } })
    const wrapper = mount(CostCenter, options); await flushPromises()
    expect((wrapper.vm as any).error).toContain('结构异常')
    expect(wrapper.find('.org-tree').exists()).toBe(true)
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(true)
    expect(wrapper.text()).not.toMatch(/private|A1-1/)
    wrapper.unmount()
  })

  it('renders tree without showing non-blocking health warnings banner', async () => {
    api.costCenterDirectory.mockResolvedValueOnce({
      tree,
      warnings: [
        { code: 'duplicate_path', message: '名称路径重复，后代展开可能扩大授权', node_id: 2, node_code: 'A1-1' },
      ],
    })
    const wrapper = mount(CostCenter, options); await flushPromises()
    const vm = wrapper.vm as any
    expect(vm.error).toBe('')
    // 树照常渲染，不再展示规范提示横幅
    expect(wrapper.find('.org-tree').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('成本中心树存在数据规范提示')
    expect(wrapper.text()).not.toContain('duplicate_path')
    wrapper.unmount()
  })

  it('refreshes external fields, submits only changes and blocks stale permissions', async () => {
    const ext = { ...tree[0], editable_fields: ['parent_id','is_active'] }
    api.costCenterDirectory.mockResolvedValue({ tree: [ext], local_maintenance: false })
    const wrapper = mount(CostCenter, options); await flushPromises()
    expect((wrapper.vm as any).canEdit).toBe(true)
    api.costCenterDirectory.mockResolvedValueOnce({ tree: [{ ...ext, name: '最新名称', editable_fields: ['is_active'] }] })
    await wrapper.get('.act-edit').trigger('click'); await flushPromises()
    const dialog = wrapper.findAllComponents(CostCenterCreateDialog).find(d => d.vm.mode === 'edit')!
    const vm = dialog.vm as any
    expect(vm.name).toBe('最新名称')
    await vm.save(); expect(api.updateCostCenter).not.toHaveBeenCalled()
    vm.name = '伪造'; vm.parentId = 9; vm.active = false
    api.updateCostCenter.mockRejectedValueOnce({ response: { status: 403 } })
    await vm.save(); await flushPromises()
    expect(api.updateCostCenter).toHaveBeenCalledWith(1, { is_active: false })
    expect(vm.disabled).toBe(true)
    expect((wrapper.vm as any).canEdit).toBe(false)
    wrapper.unmount()
  })

  it('edits a cost center: pre-fills name and parent, code disabled, saves', async () => {
    const child = { ...tree[0], id: 2, code: 'C2', name: '子中心', parent_id: 1, editable_fields: ['name','parent_id','is_active'] }
    api.costCenterDirectory.mockResolvedValue({ tree: [{ ...tree[0], children: [child] }], local_maintenance: false })
    api.updateCostCenter.mockResolvedValueOnce({ ...child, name: '改名中心' })
    const wrapper = mount(CostCenter, options); await flushPromises()
    // 直接触发 onEdit：传含父级的节点，验证上级回显
    const vm = wrapper.vm as any
    vm.onEdit({ id: 2, code: 'C2', name: '子中心', parent_id: 1, level: 2, is_leaf: true, is_active: true, synced_at: null, children: [] })
    await flushPromises()
    expect(vm.editing).toBe(true)
    expect(vm.target).toMatchObject({ id: 2, parent_id: 1 })
    const dialog = wrapper.findAllComponents(CostCenterCreateDialog).find(d => d.vm.mode === 'edit')!
    expect(dialog.exists()).toBe(true)
    const dvm = dialog.vm as any
    expect(dvm.name).toBe('子中心')
    expect(dvm.code).toBe('C2')
    expect(dvm.parentId).toBe(1)
    dvm.name = '改名中心'
    await dvm.save(); await flushPromises()
    expect(api.updateCostCenter).toHaveBeenCalledWith(2, { name: '改名中心' })
    expect(api.costCenterDirectory).toHaveBeenCalledWith(false)
    wrapper.unmount()
  })

  it('adds a child: parent auto-set, name/code empty for the new child, creates with parent_id', async () => {
    api.createCostCenter.mockResolvedValueOnce({ ...tree[0], id: 3, code: 'C3' })
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.act-add').trigger('click'); await flushPromises()
    const vm = wrapper.vm as any
    expect(vm.addingChild).toBe(true)
    expect(vm.target).toMatchObject({ id: 1 })
    const dialog = wrapper.findAllComponents(CostCenterCreateDialog).find(d => d.vm.mode === 'addChild')!
    expect(dialog.exists()).toBe(true)
    const dvm = dialog.vm as any
    // 上级自动带出当前节点 id；名称/编码是新建子节点的填写项，应为空
    expect(dvm.parentId).toBe(1)
    expect(dvm.name).toBe('')
    expect(dvm.code).toBe('')
    dvm.name = '子中心'; dvm.code = 'C3'
    await dvm.save(); await flushPromises()
    expect(api.createCostCenter).toHaveBeenCalledWith({ name: '子中心', code: 'C3', parent_id: 1 })
    wrapper.unmount()
  })

  it('deletes a leaf: confirms and calls delete API, removes row locally without clearing the tree', async () => {
    api.deleteCostCenter.mockResolvedValueOnce(undefined)
    const wrapper = mount(CostCenter, options); await flushPromises()
    await wrapper.get('.act-del').trigger('click'); await flushPromises()
    const vm = wrapper.vm as any
    expect(vm.deleting).toBe(true)
    await vm.confirmDelete(); await flushPromises()
    expect(api.deleteCostCenter).toHaveBeenCalledWith(1)
    // 删除成功后：本地立即移除该节点，树不清空（避免闪屏）
    expect(vm.trees).toHaveLength(0)
    expect(vm.deleting).toBe(false)
    wrapper.unmount()
  })

  it('blocks delete with a single-button failure dialog when the cost center has children', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    const vm = wrapper.vm as any
    const parent = { id: 5, code: 'P', name: '父中心', parent_id: null, level: 1, is_leaf: false, is_active: true, synced_at: null, children: [{ id: 6, code: 'C6', name: '子', parent_id: 5, level: 2, is_leaf: true, is_active: true, synced_at: null, children: [] }] }
    vm.trees = [parent]
    vm.onDelete(parent)
    await flushPromises()
    // 有子节点：不弹确认，直接弹失败弹窗
    expect(vm.deleting).toBe(false)
    expect(vm.removeFailed).toBe(true)
    expect(api.deleteCostCenter).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('blocks delete based on full tree children even when the row came from a filtered search view', async () => {
    const wrapper = mount(CostCenter, options); await flushPromises()
    const vm = wrapper.vm as any
    const parent = { id: 5, code: 'P', name: '父中心', parent_id: null, level: 1, is_leaf: false, is_active: true, synced_at: null, children: [{ id: 6, code: 'C6', name: '子', parent_id: 5, level: 2, is_leaf: true, is_active: true, synced_at: null, children: [] }] }
    // 搜索过滤裁剪了 children（visible 行看起来是叶子），但完整树里该节点仍有子
    vm.trees = [parent]
    const visibleLeaf = { ...parent, children: [] }
    vm.onDelete(visibleLeaf)
    await flushPromises()
    expect(vm.deleting).toBe(false)
    expect(vm.removeFailed).toBe(true)
    expect(api.deleteCostCenter).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
