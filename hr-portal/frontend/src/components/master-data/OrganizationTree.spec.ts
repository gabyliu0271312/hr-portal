import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import Organization from '@/views/master-data/Organization.vue'
import { treesApi } from '@/api/data'
import { useUserStore } from '@/stores/user'
import OrganizationTree from './OrganizationTree.vue'

function treeNode(id: number, name: string, level: number, is_active = true, children: any[] = []) {
  return { id, code: `N${id}`, name, parent_id: null, level, is_leaf: children.length === 0, is_active, children }
}

const fixture = [
  treeNode(1, '创梦天地', 1, true, [
    treeNode(2, '游戏事业部', 2, true, [
      treeNode(3, '研发中心', 3, true),
      treeNode(4, '发行中心', 3, false),
    ]),
    treeNode(5, '职能中心', 2, false),
  ]),
]

describe('OrganizationTree', () => {
  it('renders first level only by default (deeper levels stay collapsed)', () => {
    const wrapper = mount(OrganizationTree, { props: { nodes: fixture } })
    expect(wrapper.text()).toContain('创梦天地')
    expect(wrapper.text()).toContain('游戏事业部')
    // 默认仅展开根组织：根下的一级(游戏事业部)可见，更深层级(研发中心/发行中心)收起
    expect(wrapper.text()).not.toContain('研发中心')
    expect(wrapper.text()).not.toContain('发行中心')
    wrapper.unmount()
  })

  it('reveals a newly created center without expanding unrelated branches', () => {
    const nodes = [treeNode(10, '根', 0, true, [...fixture, treeNode(11, '其他', 1, true, [treeNode(12, '不展开', 2)])])]
    const wrapper = mount(OrganizationTree, { props: { nodes, mode: 'cc', revealId: 3 } })
    expect(wrapper.text()).toContain('研发中心')
    expect(wrapper.text()).not.toContain('不展开')
    wrapper.unmount()
  })

  it('expands a collapsed node on toggle', async () => {
    const wrapper = mount(OrganizationTree, { props: { nodes: fixture } })
    expect(wrapper.text()).not.toContain('研发中心')
    // 默认仅展开根组织：根(创梦天地)展开其一级，一级(游戏事业部)收起；点击游戏事业部展开下一级
    const buttons = wrapper.findAll('button.org-table__expand')
    expect(buttons.length).toBe(2)
    await buttons[1].trigger('click')
    expect(wrapper.text()).toContain('研发中心')
    expect(wrapper.text()).toContain('发行中心')
    wrapper.unmount()
  })

  it('tags visible inactive nodes as 停用', () => {
    const wrapper = mount(OrganizationTree, { props: { nodes: fixture } })
    // 职能中心 level-1 停用、默认可见
    expect(wrapper.find('.org-table__inactive').text()).toBe('停用')
    wrapper.unmount()
  })

  it('auto-expands ancestor chains while searching so matches become visible', () => {
    const searchFixture = [
      { ...fixture[0], __searchMatch: false, __hasSearchDescendant: true, children: [
        { ...fixture[0].children[0], __searchMatch: false, __hasSearchDescendant: true, children: [
          { ...fixture[0].children[0].children[0], __searchMatch: true, __hasSearchDescendant: false },
        ]},
      ]},
    ]
    const wrapper = mount(OrganizationTree, { props: { nodes: searchFixture, searching: true } })
    expect(wrapper.text()).toContain('研发中心')
    wrapper.unmount()
  })

  it('shows authorized values and preserves keyboard expansion on automatic updates', async () => {
    const wrapper = mount(OrganizationTree, { props: { nodes: fixture } })
    const toggle = wrapper.get('[aria-label="展开游戏事业部"]')
    await toggle.trigger('keydown.right')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    const updated = { ...fixture[0], synced_at: '2026-11-11T08:00:00Z', hrbp: '甲、乙' }
    await wrapper.setProps({ nodes: [updated] })
    expect(wrapper.text()).toContain('研发中心')
    expect(wrapper.text()).toContain('甲、乙')
    expect(wrapper.text()).toContain('16:00')
    await toggle.trigger('keydown.left')
    expect(wrapper.text()).not.toContain('研发中心')
    wrapper.unmount()
  })

  it('reloads on focus, discards stale responses after revocation and hides server details', async () => {
    const pinia = createPinia()
    const store = useUserStore(pinia)
    const load = vi.spyOn(treesApi, 'orgDirectory').mockResolvedValue(fixture)
    const wrapper = mount(Organization, { global: { plugins: [pinia], stubs: { ElAlert: { props: ['title'], template: '<div>{{ title }}</div>' } } } })
    try {
      expect(load).not.toHaveBeenCalled()
      store.menus = [{ code: 'people.organization' } as typeof store.menus[number]]
      await flushPromises()
      expect(wrapper.text()).toContain('游戏事业部')
      load.mockRejectedValueOnce({ response: { status: 409, data: { detail: 'private SQL' } } })
      window.dispatchEvent(new Event('focus'))
      await flushPromises()
      expect(wrapper.text()).toContain('组织树')
      expect(wrapper.text()).not.toMatch(/private SQL|游戏事业部/)
      expect(wrapper.find('.ui-table__header').exists()).toBe(true)
      window.dispatchEvent(new Event('focus'))
      store.menus = []
      await flushPromises()
      expect(load).toHaveBeenCalledTimes(3)
      expect(wrapper.text()).not.toContain('游戏事业部')
    } finally {
      wrapper.unmount()
      load.mockRestore()
    }
  })

  it('renders cost-center columns (名称/编码/更新时间/操作) in cc mode', () => {
    const ccFixture = [
      { id: 1, code: 'C1', name: '一级成本中心', parent_id: null, level: 1, is_leaf: false, is_active: true, synced_at: '2026-11-11T08:00:00+00:00', children: [] },
    ]
    const wrapper = mount(OrganizationTree, { props: { nodes: ccFixture, mode: 'cc' } })
    const header = wrapper.find('.ui-table__header')
    expect(header.text()).toContain('名称')
    expect(header.text()).toContain('编码')
    expect(header.text()).toContain('更新时间')
    expect(header.text()).toContain('操作')
    // 组织专属列不出现
    expect(header.text()).not.toContain('部门负责人')
    expect(header.text()).not.toContain('部门 HRBP')
    // 编码与更新时间值渲染
    expect(wrapper.text()).toContain('C1')
    expect(wrapper.text()).toMatch(/2026\/11\/11|2026-11-11/)
    wrapper.unmount()
  })
})
