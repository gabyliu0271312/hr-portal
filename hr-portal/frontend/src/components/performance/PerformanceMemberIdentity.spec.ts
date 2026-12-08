import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceAuthorizationReviewees from './PerformanceAuthorizationReviewees.vue'
import type { PerformanceMemberDelegation } from '@/api/performance'

const record = (overrides: Partial<PerformanceMemberDelegation> = {}): PerformanceMemberDelegation => ({
  id: 1, authorization_type: 'AUTHORIZE', status: 'ACTIVE', operator_name: '操作人', recipient_name: '接收人', original_handler_name: '原处理人', stage_name: '上级评估', created_at: '2026-11-01T00:00:00Z', operated_at: '2026-11-01T00:00:00Z', revoked_by_name: null, ...overrides,
})
afterEach(() => { document.body.innerHTML = '' })

describe('PerformanceMemberIdentity', () => {
  it('renders notice names as inline text with the full name and no person action', () => {
    const displayName = '<b>长姓名示例</b>'.repeat(8)
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName, notice: true, avatarUrl: 'https://example.test/avatar.png', dimission: true } })
    expect(wrapper.element.tagName).toBe('SPAN')
    expect(wrapper.classes()).toContain('member-identity__notice')
    expect(wrapper.text()).toBe(displayName)
    expect(wrapper.attributes('title')).toBe(displayName)
    expect(wrapper.find('a, button, img, b').exists()).toBe(false)
    wrapper.unmount()
  })
  it('记录里的发起人和接收人复用头像，但只有接收人显示胶囊', async () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '人员示例', avatarUrl: 'https://example.test/avatar.png', record: true } })
    expect(wrapper.classes()).toContain('is-record')
    expect(wrapper.classes()).not.toContain('is-tag')
    expect(wrapper.get('img').attributes('src')).toBe('https://example.test/avatar.png')
    await wrapper.setProps({ tag: true })
    expect(wrapper.classes()).toContain('is-tag')
    wrapper.unmount()
  })

  it('被评估人复用头像胶囊，同时保留多人溢出与空值', async () => {
    const wrapper = mount(PerformanceAuthorizationReviewees, { props: { reviewees: ['人员甲', '人员乙'], avatars: [{ avatar_fallback_text: '甲' }] } })
    expect(wrapper.get('.is-record.is-tag').text()).toContain('人员甲')
    expect(wrapper.get('.member-avatar').text()).toBe('甲')
    expect(wrapper.get('button').text()).toBe('+1')
    await wrapper.setProps({ reviewees: [] })
    expect(wrapper.text()).toBe('--')
    expect(wrapper.find('.member-avatar').exists()).toBe(false)
    wrapper.unmount()
  })
  it('保持旧姓名与紧凑离职胶囊兼容', () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', size: 'sm', dimission: true, tag: true } })
    expect(wrapper.text()).toContain('员工示例（已离职）')
    expect(wrapper.classes()).toContain('is-dimission')
    wrapper.unmount()
  })

  it('授权、转交、离职固定顺序，离职不改变姓名为置灰旧态', () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: { live_employment_status: '离职', delegations: [record({ authorization_type: 'TRANSFER', id: 2 }), record()] } } })
    expect(wrapper.findAll('.member-status-tag').map(tag => tag.text())).toEqual(['已授权', '已转交', '已离职'])
    expect(wrapper.classes()).not.toContain('is-dimission')
    wrapper.unmount()
  })

  it('显示含校准及撤销替换的完整历史，最新操作在上，且不触发行点击', async () => {
    let clicked = 0
    const wrapper = mount({ components: { PerformanceMemberIdentity }, template: '<div @click="clicked"><PerformanceMemberIdentity display-name="员工示例" :identity-status="identity" /></div>', setup: () => ({ clicked: () => { clicked++ }, identity: { live_employment_status: '在职', delegations: [record(), record({ id: 2, status: 'REVOKED', stage_name: '公司校准', operated_at: '2026-11-03T00:00:00Z', revoked_by_name: '管理员' }), record({ id: 3, status: 'REPLACED', operated_at: '2026-11-02T00:00:00Z' })] } }) }, { attachTo: document.body })
    await wrapper.get('button').trigger('click')
    const history = document.body.querySelectorAll('.member-delegation-record')
    expect(history.length).toBe(3)
    expect(history[0].textContent).toContain('公司校准')
    expect(history[0].textContent).toContain('管理员撤销')
    expect(history[1].textContent).toContain('已替换')
    expect(history[2].textContent).toContain('生效中')
    expect(clicked).toBe(0)
    wrapper.unmount()
  })

  it('撤销最后有效记录后标签和已打开的浮层同时消失', async () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: { live_employment_status: '在职', delegations: [record()] } }, attachTo: document.body })
    await wrapper.get('button').trigger('focus')
    expect(document.body.querySelector('.member-delegation-popover')).not.toBeNull()
    await wrapper.setProps({ identityStatus: { live_employment_status: '在职', delegations: [record({ status: 'REVOKED' })] } })
    expect(wrapper.find('button').exists()).toBe(false)
    expect(document.body.querySelector('.member-delegation-popover')).toBeNull()
    wrapper.unmount()
  })

  it('键盘聚焦可打开记录并通过Escape关闭', async () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: { live_employment_status: '在职', delegations: [record()] } }, attachTo: document.body })
    await wrapper.get('button').trigger('focus')
    expect(document.body.querySelector('.member-delegation-popover')).not.toBeNull()
    await wrapper.get('button').trigger('keydown', { key: 'Escape' })
    expect(document.body.querySelector('.member-delegation-popover')).toBeNull()
    wrapper.unmount()
  })

  it('渲染后端允许的人员组名称及配置色，保留状态标签顺序', () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: {
      live_employment_status: '离职', delegations: [record({ authorization_type: 'TRANSFER', id: 2 }), record()],
      group_tags: [{ group_id: 11, name: '核心管理干部', text_color: '#151b70', bg_color: 'rgba(91,101,245,0.2)' }, { group_id: 12, name: '同名组', text_color: '#2f0080', bg_color: 'rgba(141,85,237,0.2)' }],
    } } })
    expect(wrapper.findAll('.member-status-tag').map(tag => tag.text())).toEqual(['已授权', '已转交', '已离职', '核心管理干部', '同名组'])
    const group = wrapper.get('.member-status-tag--group')
    expect(group.attributes('style')).toContain('rgb(21, 27, 112)')
    expect(group.attributes('style')).toContain('rgba(91, 101, 245, 0.2)')
    expect(group.attributes('title')).toBe('核心管理干部')
    expect(wrapper.findAll('button')).toHaveLength(2)
    wrapper.unmount()
  })

  it('刷新组配置后名称颜色及成员标签跟随响应，纯姓名模式同样复用', async () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', showAvatar: false, avatarUrl: 'https://example.test/avatar.png', fallbackText: '花', identityStatus: { live_employment_status: '在职', delegations: [], group_tags: [{ group_id: 1, name: '旧组名', text_color: '#151b70', bg_color: 'rgba(91,101,245,0.2)' }] } } })
    expect(wrapper.find('.member-avatar').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    await wrapper.setProps({ identityStatus: { live_employment_status: '在职', delegations: [], group_tags: [{ group_id: 1, name: '修改后组名', text_color: '#2f0080', bg_color: 'rgba(141,85,237,0.2)' }] } })
    expect(wrapper.text()).not.toContain('旧组名')
    expect(wrapper.get('.member-status-tag--group').text()).toBe('修改后组名')
    await wrapper.setProps({ identityStatus: { live_employment_status: '在职', delegations: [], group_tags: [] } })
    expect(wrapper.find('.member-status-tag--group').exists()).toBe(false)
    wrapper.unmount()
  })

  it('人员组标签拒绝非颜色CSS值且组名按文本渲染', () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: { live_employment_status: '在职', delegations: [], group_tags: [{ group_id: 1, name: '<img src=x onerror=alert(1)>', text_color: 'url(https://example.test/)', bg_color: 'var(--untrusted)' }] } } })
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.get('.member-status-tag--group').attributes('style')).toBeUndefined()
    wrapper.unmount()
  })

  it('单行名单折叠放不下的组标签，保留身份状态并通过 +N 查看完整组名', async () => {
    const measure = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const width = this.classList.contains('member-group-tags') ? 150 : this.classList.contains('member-group-count--probe') ? 24 : 80
      return { width } as DOMRect
    })
    const wrapper = mount(PerformanceMemberIdentity, { attachTo: document.body, props: {
      displayName: '员工示例', tableCell: true,
      identityStatus: { live_employment_status: '离职', delegations: [record()], group_tags: [
        { group_id: 1, name: '第一个人员组', text_color: '', bg_color: '' },
        { group_id: 2, name: '第二个人员组', text_color: '', bg_color: '' },
        { group_id: 3, name: '第三个人员组', text_color: '', bg_color: '' },
      ] },
    } })
    try {
      await wrapper.vm.$nextTick()
      expect(wrapper.classes()).toContain('member-identity--table')
      expect(wrapper.get('.member-delegation button').text()).toBe('已授权')
      expect(wrapper.get('.member-status-tag--departed').text()).toBe('已离职')
      expect(wrapper.findAll('.member-status-tag--group[aria-hidden=true]').map(tag => tag.text())).toEqual(['第二个人员组', '第三个人员组'])
      const more = wrapper.get('button.member-group-count')
      expect(more.text()).toBe('+2')
      await more.trigger('click')
      expect([...document.querySelectorAll('.member-group-overflow li')].map(item => item.textContent)).toEqual(['第二个人员组', '第三个人员组'])
      await more.trigger('keydown', { key: 'Escape' })
      expect(document.querySelector('.member-group-overflow')).toBeNull()
      await wrapper.setProps({ identityStatus: { live_employment_status: '在职', delegations: [], group_tags: [{ group_id: 1, name: '第一个人员组', text_color: '', bg_color: '' }] } })
      expect(wrapper.find('button.member-group-count').exists()).toBe(false)
    } finally {
      wrapper.unmount()
      measure.mockRestore()
    }
  })

  it('暂停账号不当作离职', () => {
    const wrapper = mount(PerformanceMemberIdentity, { props: { displayName: '员工示例', identityStatus: { live_employment_status: '暂停', delegations: [] } } })
    expect(wrapper.find('.member-status-tag--departed').exists()).toBe(false)
    wrapper.unmount()
  })
})
