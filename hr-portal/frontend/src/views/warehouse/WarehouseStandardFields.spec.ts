import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import WarehouseStandardFields from './WarehouseStandardFields.vue'

const fieldsApi = vi.hoisted(() => ({ list: vi.fn(), groups: vi.fn(), reorder: vi.fn() }))
const masterApi = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock('@/api/standardFields', () => ({ standardFieldsApi: fieldsApi }))
vi.mock('@/api/masterData', () => ({ masterDataApi: masterApi }))

const menus = reactive<{ code: string }[]>([{ code: 'warehouse.standard_fields.catalog' }])
const hasOpMap: Record<string, Record<string, boolean>> = { 'warehouse.standard_fields.catalog': { C: true, U: true } }
const store = reactive<{
  user: { id: number; display_name: string }
  menus: { code: string }[]
  hasOp: (menu: string, op: string) => boolean
}>({
  user: { id: 1, display_name: '测试管理员' },
  menus,
  hasOp: (menu: string, op: string) => Boolean(hasOpMap[menu]?.[op]),
})
vi.mock('@/stores/user', () => ({ useUserStore: () => store }))
const route = reactive<{ name?: string; query: { entity_id?: string } }>({ query: {} })
vi.mock('vue-router', () => ({ useRoute: () => route }))

const stubs = {
  PageTitle: defineComponent({ props: ['title', 'description'], template: '<div class="page-title">{{ title }}<p>{{ description }}</p></div>' }),
  UiSurface: defineComponent({ template: '<div><slot/></div>' }),
  UiListToolbar: defineComponent({ props: ['keyword'], emits: ['update:keyword', 'search', 'clear'], template: '<div class="list-toolbar-stub"><slot name="filters" /><slot name="actions" /></div>' }),
  PerformanceFilterButton: defineComponent({ props: ['label', 'disabled'], emits: ['click'], template: '<button class="filter-button" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>' }),
  PerformanceSearchInput: defineComponent({ template: '<input class="search-input" />' }),
  PerformanceLineTabs: defineComponent({ props: ['tabs', 'modelValue'], emits: ['update:modelValue'], template: '<div class="line-tabs-stub"><button v-for="tab in tabs" :key="tab.key" @click="$emit(\'update:modelValue\', tab.key)">{{ tab.label }}</button></div>' }),
  UiSortableTable: defineComponent({ props: ['columns', 'rows', 'loading', 'emptyText', 'disabled'], emits: ['reorder'], template: '<div class="sortable-table-stub"><span>{{ columns.length }} 列 / {{ rows.length }} 行</span><button class="sortable-reorder" @click="$emit(\'reorder\', 0, 1)">reorder</button></div>' }),
  UiPagination: defineComponent({ template: '<div class="pagination-stub" />' }),
  UiDialogShell: defineComponent({ props: ['modelValue', 'title'], emits: ['update:modelValue'], template: '<div v-if="modelValue" class="dialog-shell"><h3>{{ title }}</h3><slot /><slot name="footer" /></div>' }),
  UiButton: defineComponent({ props: ['variant'], emits: ['click'], template: '<button @click="$emit(\'click\')"><slot /></button>' }),
  StandardFieldDrawer: defineComponent({ props: ['modelValue', 'groupId'], template: '<div v-if="modelValue" class="drawer-stub">{{ groupId }}</div>' }),
  ElAlert: defineComponent({ props: ['title', 'type'], template: '<p class="alert">{{ title }}</p>' }),
  ElSelect: defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], template: '<select :value="modelValue" @change="$emit(\'update:modelValue\', $event.target.value)"><slot /></select>' }),
  ElOption: defineComponent({ props: ['label', 'value'], template: '<option :value="value">{{ label }}</option>' }),
  PermissionButton: defineComponent({ props: ['menu', 'op', 'type'], template: '<button v-if="allowed"><slot /></button>', setup(props) { return { allowed: store.hasOp(props.menu, props.op) } } }),
}
const options = { global: { stubs, directives: { loading: () => {} } } }

const sampleFields = [
  { id: 1, field_code: 'employee_no', field_name: '工号', data_type: 'string', entity_id: 1, entity_name: '人员(person)', group_id: 1, group_name: '工作信息', category_ids: [], revision: 1, display_order: 0, is_active: true, business_definition: '员工工号' },
  { id: 2, field_code: 'chinese_name', field_name: '姓名', data_type: 'string', entity_id: 1, entity_name: '人员(person)', group_id: 1, group_name: '工作信息', category_ids: [1], revision: 1, display_order: 1, is_active: true, business_definition: '中文姓名' },
]
const sampleGroups = [{ id: 1, name: '工作信息', display_order: 1, is_active: true, field_count: 2 }]

beforeEach(() => {
  vi.resetAllMocks()
  route.name = 'WarehouseStandardFields'; route.query = {}
  menus.length = 0; menus.push({ code: 'warehouse.standard_fields.catalog' })
  hasOpMap['warehouse.standard_fields.catalog'] = { C: true, U: true }
  fieldsApi.list.mockResolvedValue({ items: sampleFields, total: 2 })
  fieldsApi.groups.mockResolvedValue({ items: sampleGroups, total: 1 })
  fieldsApi.reorder.mockResolvedValue({ ok: true })
  masterApi.list.mockResolvedValue({ items: [{ id: 1, entity_code: 'person', name: '人员(person)', description: '', revision: 1, is_active: true, published_at: null }], total: 1 })
})

describe('warehouse standard fields page', () => {
  it('renders fixed title, unified toolbar with filter button and create button', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    expect(wrapper.text()).toContain('标准字段目录')
    expect(wrapper.find('.list-toolbar-stub').exists()).toBe(true)
    expect(wrapper.find('.filter-button').exists()).toBe(true)
    expect(wrapper.text()).toContain('新建字段')
    wrapper.unmount()
  })

  it('renders group tabs from backend groups', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    expect(wrapper.text()).toContain('全部')
    expect(wrapper.text()).toContain('工作信息 (2)')
    wrapper.unmount()
  })

  it('uses sortable table component with field columns', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    const table = wrapper.find('.field-catalog-table__scroll .sortable-table-stub')
    expect(table.exists()).toBe(true)
    expect(table.text()).toContain('8 列')
    wrapper.unmount()
  })

  it('persists drag reorder to backend with full ordered id list', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    await wrapper.find('.sortable-reorder').trigger('click'); await flushPromises()
    expect(fieldsApi.reorder).toHaveBeenCalledWith([2, 1]) // 拖拽后 0→1，id 顺序变为 2,1
    wrapper.unmount()
  })

  it('opens filter dialog and applies entity filter', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    await wrapper.find('.filter-button').trigger('click'); await flushPromises()
    const dialog = wrapper.find('.dialog-shell')
    expect(dialog.exists()).toBe(true)
    expect(dialog.text()).toContain('筛选')
    // 确定按钮 → 应用筛选并重新加载
    const applyButton = wrapper.findAll('button').find(b => b.text() === '确定')
    await applyButton!.trigger('click'); await flushPromises()
    expect(fieldsApi.list).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('resets filter back to all', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    await wrapper.find('.filter-button').trigger('click'); await flushPromises()
    const resetButton = wrapper.findAll('button').find(b => b.text() === '重置')
    await resetButton!.trigger('click'); await flushPromises()
    expect(fieldsApi.list).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows permission notice without catalog permission', async () => {
    menus.length = 0
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    expect(fieldsApi.list).not.toHaveBeenCalled()
    expect(fieldsApi.groups).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('people admin field settings', () => {
  const employee = ['工作信息', '个人信息', '银行卡信息', '证件信息', '教育经历', '工作经历', '紧急联系人', '家庭成员', '合同信息', '资料附件']
  beforeEach(() => {
    route.name = 'PeopleAdminFieldSettings'
    const groups = [...employee, '组织信息', '成本中心', '薪酬信息', '分摊结果', '自定义分组', '已停用分组']
      .map((name, index) => ({ id: index + 41, name, is_active: name !== '已停用分组', display_order: index, field_count: 0 }))
    fieldsApi.groups.mockResolvedValue({ items: groups, total: groups.length })
  })

  it('nests all ten employee groups as sections and switches peer domains without changing group IDs', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    const headings = () => wrapper.findAll('.field-catalog-table h3').map(item => item.text())
    const clickTab = (text: string) => wrapper.findAll('.line-tabs-stub button').find(item => item.text() === text)!.trigger('click')
    expect(wrapper.text()).toContain('字段设置')
    expect(headings()).toEqual(employee.map(name => `${name} (2)`))
    expect(fieldsApi.list.mock.calls.map(([args]) => args.group_id)).toEqual([41, 42, 43, 44, 45, 46, 47, 48, 49, 50])
    expect(wrapper.findAll('.sortable-table-stub')).toHaveLength(0)
    await clickTab('组织'); await flushPromises()
    expect(headings()).toEqual(['组织信息 (2)', '成本中心 (2)'])
    expect(wrapper.findAll('.field-catalog-table__toggle[aria-expanded="false"]')).toHaveLength(2)
    await clickTab('薪酬'); await flushPromises()
    expect(headings()).toEqual(['薪酬信息 (2)', '分摊结果 (2)'])
    expect(wrapper.findAll('.field-catalog-table__toggle[aria-expanded="false"]')).toHaveLength(2)
    await clickTab('其他分组'); await flushPromises()
    expect(headings()).toEqual(['自定义分组 (2)'])
    expect(wrapper.findAll('.field-catalog-table__toggle[aria-expanded="false"]')).toHaveLength(1)
    await clickTab('全部字段'); await flushPromises()
    expect(headings()).toEqual([])
    expect(wrapper.findAll('.sortable-table-stub')).toHaveLength(1)
    expect(wrapper.find('.field-catalog-table__scroll').exists()).toBe(false)
    expect(fieldsApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ group_id: undefined }))
    wrapper.unmount()
  })

  it('opens and closes each section independently', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    const [work, personal] = wrapper.findAll('.field-catalog-table')
    const workToggle = work.get('.field-catalog-table__toggle')
    const personalToggle = personal.get('.field-catalog-table__toggle')
    expect(workToggle.attributes('aria-expanded')).toBe('false')
    expect(personalToggle.attributes('aria-expanded')).toBe('false')
    const workBody = work.get(`#${workToggle.attributes('aria-controls')}`)
    expect(workBody.attributes('hidden')).toBeDefined()
    await workToggle.trigger('click')
    await personalToggle.trigger('click')
    expect(workToggle.attributes('aria-expanded')).toBe('true')
    expect(workBody.attributes('hidden')).toBeUndefined()
    expect(work.find('.sortable-table-stub').exists()).toBe(true)
    expect(personal.find('.sortable-table-stub').exists()).toBe(true)
    expect(wrapper.find('.field-catalog-table__scroll').exists()).toBe(false)
    await workToggle.trigger('click')
    expect(workBody.attributes('hidden')).toBeDefined()
    expect(work.find('.sortable-table-stub').exists()).toBe(false)
    expect(personalToggle.attributes('aria-expanded')).toBe('true')
    expect(personal.find('.sortable-table-stub').exists()).toBe(true)
    wrapper.unmount()
  })

  it('reveals matching search results without discarding manual expansion', async () => {
    fieldsApi.list.mockImplementation(async ({ keyword, group_id }) => keyword && group_id !== 42
      ? { items: [], total: 0 } : { items: sampleFields, total: 2 })
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    const [work, personal, bank] = wrapper.findAll('.field-catalog-table__toggle')
    await work.trigger('click')
    const toolbar = wrapper.getComponent(stubs.UiListToolbar).vm
    toolbar.$emit('update:keyword', '姓名')
    toolbar.$emit('search')
    await flushPromises()
    expect(personal.attributes('aria-expanded')).toBe('true')
    expect(bank.attributes('aria-expanded')).toBe('false')
    await personal.trigger('click')
    expect(personal.attributes('aria-expanded')).toBe('false')
    toolbar.$emit('clear')
    await flushPromises()
    expect(work.attributes('aria-expanded')).toBe('true')
    expect(personal.attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })

  it('opens the existing create drawer with the selected section ID and blocks global reorder from a section', async () => {
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    const personal = wrapper.findAll('.field-catalog-table')[1]
    const add = personal.get('.field-catalog-table__header button[link]')
    expect(add.text()).toBe('添加字段')
    expect(personal.getComponent(stubs.PermissionButton).props('type')).toBe('primary')
    await add.trigger('click')
    expect(wrapper.find('.drawer-stub').text()).toBe('42')
    await personal.get('.field-catalog-table__toggle').trigger('click')
    await personal.get('.sortable-reorder').trigger('click')
    expect(fieldsApi.reorder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps scoped entity deep links in the full catalog', async () => {
    route.query = { entity_id: '9' }
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    expect(fieldsApi.list).toHaveBeenCalledTimes(1)
    expect(fieldsApi.list).toHaveBeenCalledWith(expect.objectContaining({ entity_id: 9, group_id: undefined }))
    expect(wrapper.find('.field-catalog-table h3').exists()).toBe(false)
    wrapper.unmount()
  })

  it('does not show Add fields for read-only users', async () => {
    hasOpMap['warehouse.standard_fields.catalog'] = { C: false, U: false }
    const wrapper = mount(WarehouseStandardFields, options); await flushPromises()
    expect(wrapper.findAll('.field-catalog-table h3')).toHaveLength(10)
    expect(wrapper.text()).not.toContain('添加字段')
    await wrapper.get('.field-catalog-table__toggle').trigger('click')
    expect(wrapper.find('.sortable-table-stub').exists()).toBe(true)
    expect(wrapper.find('.drawer-stub').exists()).toBe(false)
    wrapper.unmount()
  })
})
