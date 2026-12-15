import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import PerformanceOkrPanel from './PerformanceOkrPanel.vue'
import PerformanceReferenceContent from './PerformanceReferenceContent.vue'
import type { OkrProfileConfig, PerformanceOkrView, PerformanceReferenceTab } from '@/api/performance'

const api = vi.hoisted(() => ({ taskOkr: vi.fn(), profile: vi.fn() }))
const native = vi.hoisted(() => ({ configure: vi.fn(), watchError: vi.fn(() => () => {}) }))
vi.mock('@/api/performance', () => ({ performanceOkrApi: api }))
vi.mock('./feishuOkrProfile', () => ({ configureOkrProfile: native.configure, watchOkrProfileError: native.watchError }))

const okr: PerformanceOkrView = { source: 'feishu', okr_id: '7072', period_id: '6990', period_label: '2026 年度 OKR', objectives: [{ id: 'o1', content: '提升交付效率', weight: 100, percent: 66.7, status: 'normal', key_results: [{ id: 'k1', content: '自动化覆盖率 60%', weight: 50, percent: 100, status: 'normal' }, { id: 'k2', content: '平均交付周期 -20%', weight: 50, percent: 33.3, status: 'risk' }] }] }
const baseTab: PerformanceReferenceTab = { key: 'reference-okr', kind: 'okr', node_id: '', node_name: 'OKR', task_id: 17, employee_no: 'E001', status: 'not_started', submitted_at: null, form_schema: [], answers: {}, can_remind: false, okr: null }

it('rejects a failed SDK registration and can reload instead of caching a hung promise', async () => {
  const { configureOkrProfile } = await vi.importActual<typeof import('./feishuOkrProfile')>('./feishuOkrProfile')
  const original = Object.getOwnPropertyDescriptor(window, 'webComponent')
  const sdk = { config: vi.fn().mockResolvedValue(undefined), render: vi.fn(), onAuthError: vi.fn(), onError: vi.fn() }
  const config: OkrProfileConfig = { appId: 'cli_test', openId: 'ou_test', nonceStr: 'test', timestamp: 1, signature: 'test', url: 'https://example.test/performance/review', jsApiList: ['user_profile'], locale: 'zh-CN' }
  const append = document.body.appendChild.bind(document.body)
  const shim = vi.spyOn(document.body, 'appendChild').mockImplementation(node => {
    if (node instanceof HTMLScriptElement && node.src.includes('h5-js-sdk-1.2.21')) {
      queueMicrotask(() => node.dispatchEvent(new Event('load')))
      return node
    }
    return append(node)
  })
  try {
    Object.defineProperty(window, 'webComponent', { configurable: true, value: sdk })
    sdk.onAuthError.mockImplementationOnce(() => { throw new Error('hook failed') })
    await expect(configureOkrProfile(config, () => true)).rejects.toThrow('SDK unavailable')
    await expect(configureOkrProfile(config, () => true)).resolves.toBe(sdk)
    expect(sdk.config).toHaveBeenCalledOnce()
  } finally {
    shim.mockRestore()
    if (original) Object.defineProperty(window, 'webComponent', original)
    else Reflect.deleteProperty(window, 'webComponent')
  }
})

describe('PerformanceOkrPanel', () => {
  it('renders real objectives, key results, progress and status', () => {
    const wrapper = mount(PerformanceOkrPanel, { props: { okr } })
    expect(wrapper.text()).toContain('2026 年度 OKR')
    expect(wrapper.text()).toContain('提升交付效率')
    expect(wrapper.findAll('.okr-objective__tag, .okr-kr__tag').map(tag => tag.text())).toEqual(['O\u00a01', 'KR\u00a01', 'KR\u00a02'])
    expect(wrapper.findAll('.okr-kr__percent').map(node => node.text())).toEqual(['100%', '33.3%'])
    expect(wrapper.findAll('.okr-kr__badge').map(node => node.text())).toEqual(['正常', '有风险'])
  })
  it('shows the placeholder skeleton in template preview when no data', () => {
    const wrapper = mount(PerformanceOkrPanel, { props: { placeholder: true } })
    expect(wrapper.text()).toContain(`${new Date().getFullYear()} 年度 OKR`)
    expect(wrapper.text()).toContain('展示内容以实际数据为准')
  })
  it('shows an empty state when the employee has no OKR', () => {
    const wrapper = mount(PerformanceOkrPanel, { props: { okr: null } })
    expect(wrapper.find('.okr-empty').text()).toContain('暂无 OKR 内容')
  })
  it('selects any returned period and switches objective data with boundary-aware arrows', async () => {
    const periods = Array.from({ length: 52 }, (_, i) => ({ ...okr, okr_id: String(i), period_label: `周期 ${i + 1}`, objectives: [{ ...okr.objectives[0], content: `周期目标 ${i + 1}` }] }))
    const wrapper = mount(PerformanceOkrPanel, { props: { okr, okrs: periods } })
    expect(wrapper.findAll('option')).toHaveLength(52)
    expect(wrapper.get('[aria-label="上一个OKR周期"]').attributes('disabled')).toBeDefined()
    await wrapper.get('select').setValue('51')
    expect(wrapper.text()).toContain('周期目标 52')
    expect(wrapper.get('[aria-label="下一个OKR周期"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="上一个OKR周期"]').trigger('click')
    expect(wrapper.text()).toContain('周期目标 51')
    await wrapper.get('[aria-label="下一个OKR周期"]').trigger('click')
    expect(wrapper.text()).toContain('周期目标 52')
    await wrapper.setProps({ okrs: [periods[0]] })
    expect(wrapper.text()).toContain('周期目标 1')
  })

  it('uses the authorized default instead of array position and clears stale data on denial', async () => {
    const older = { ...okr, period_id: 'older', okr_id: 'old', period_label: '历史周期', objectives: [] }
    const wrapper = mount(PerformanceOkrPanel, { props: { okr, okrs: [older, okr] } })
    expect(wrapper.get('select').element.value).toBe('1')
    expect(wrapper.text()).toContain('提升交付效率')
    await wrapper.setProps({ okr: null, okrs: [] })
    expect(wrapper.get('select').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('提升交付效率')
    expect(wrapper.text()).not.toContain('年度 OKR')
  })

  it('keeps the period switcher identical to the REA two-arrow control', () => {
    // REA DOM：左右按钮完全同构（只有 top/left/bottom 三条边 + 左上左下 6px 圆角），
    // 右按钮靠整体 rotate(180deg) 翻到右侧。若给右按钮再加镜像边框/圆角，两次镜像会互相抵消，
    // 边框会跑到错误一侧、视觉上像「方向反了」。
    const wrapper = mount(PerformanceOkrPanel, { props: { okr } })
    const period = wrapper.find('.okr-period')
    expect(period.element.children).toHaveLength(3)
    const cursors = period.findAll('.okr-period__cursor')
    expect(cursors).toHaveLength(2)
    expect(cursors[0].classes()).toContain('okr-period__cursor--prev')
    expect(cursors[1].classes()).toEqual(['okr-period__cursor', 'okr-period__cursor--next'])
    expect(cursors[1].attributes('style')).toBeUndefined()
    expect(period.find('.okr-period__label > span').text()).toBe('2026 年度 OKR')
  })
})

describe('PerformanceReferenceContent · OKR tab', () => {
  it('opens the official widget in the OKR popover after a separate authorization and preserves text/identity', async () => {
    const objective = {
      ...okr.objectives[0], content: '与 @测试同事 核对 <b>原文</b>',
      content_parts: [{ text: '与 ' }, { text: '@测试同事', open_id: 'ou_target' }, { text: ' 核对 <b>原文</b>' }],
      key_results: [{ ...okr.objectives[0].key_results[0], content: '复核@测试同事。', content_parts: [{ text: '复核' }, { text: '@测试同事', open_id: 'ou_target' }, { text: '。' }] }],
    }
    const config = { openId: 'ou_viewer' }
    const unmount = vi.fn()
    const render = vi.fn((_kind, _target, mount: HTMLElement) => {
      vi.spyOn(mount, 'getBoundingClientRect').mockReturnValue({ height: 120 } as DOMRect)
      const fixture = document.createElement('div')
      fixture.textContent = 'SDK 原生挂载测试'
      mount.append(fixture)
      return { unmount }
    })
    native.configure.mockResolvedValue({ render })
    api.profile.mockReset().mockResolvedValueOnce({ authorize_url: 'https://accounts.feishu.cn/open-apis/authen/v1/authorize' }).mockResolvedValueOnce({ config })
    const wrapper = mount(PerformanceReferenceContent, { attachTo: document.body, props: { reference: { ...baseTab, content_loaded: true, okr: { ...okr, objectives: [objective] } } } })
    try {
      expect(wrapper.findAll('.okr-mention')).toHaveLength(2)
      expect(wrapper.get('.okr-objective__text').text()).toBe(objective.content)
      expect(wrapper.find('.okr-objective__text b').exists()).toBe(false)
      expect(api.profile).not.toHaveBeenCalled()
      await wrapper.get('.okr-kr__text .okr-mention').trigger('click')
      await flushPromises()
      const popup = document.querySelector('[aria-label="飞书成员名片"]')!
      expect(popup.querySelector('a')?.getAttribute('rel')).toBe('noopener noreferrer')
      expect(native.configure).not.toHaveBeenCalled()
      popup.querySelector('button')?.click()
      await flushPromises()
      expect(native.configure).toHaveBeenCalledWith(config, expect.any(Function))
      expect(render).toHaveBeenCalledWith('UserProfile', { openId: 'ou_target' }, expect.any(HTMLElement))
      expect(popup.textContent).toContain('SDK 原生挂载测试')
      await wrapper.setProps({ active: false })
      expect(unmount).toHaveBeenCalledOnce()
      expect(wrapper.find('.okr-mention').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
  it('fetches the task OKR and renders real data', async () => {
    api.taskOkr.mockResolvedValue({ enabled: true, source: 'feishu', employee_no: 'E001', okr })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    expect(api.taskOkr).toHaveBeenCalledWith(17)
    expect(wrapper.find('.okr-card').exists()).toBe(true)
    expect(wrapper.text()).toContain('提升交付效率')
  })

  it('switches periods returned by the task API without additional identity requests', async () => {
    const older = { ...okr, okr_id: 'older', period_label: '上个周期', objectives: [{ ...okr.objectives[0], content: '历史目标' }] }
    api.taskOkr.mockResolvedValue({ enabled: true, employee_no: 'E001', okr, okrs: [okr, older] })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    await wrapper.get('select').setValue('1')
    expect(wrapper.text()).toContain('历史目标')
    await wrapper.setProps({ reference: { ...baseTab, task_id: null, okr, okrs: [okr] } })
    await flushPromises()
    expect(wrapper.findAll('option')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('历史目标')
    wrapper.unmount()
  })

  it('retries without a separate OKR authorization and rechecks access when reopened', async () => {
    api.taskOkr.mockReset().mockResolvedValueOnce({ okr_error: 'session_required' }).mockResolvedValueOnce({ okr }).mockResolvedValueOnce({ okr: null, okrs: [] })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    expect(wrapper.get('.okr-empty [role="status"]').text()).toContain('重新进入创梦绩效')
    expect(wrapper.find('.okr-empty a').exists()).toBe(false)
    expect(wrapper.get('.okr-period select').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.okr-card__head > :last-child').text()).toBe('OKR 详情')
    await wrapper.get('.okr-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('提升交付效率')
    await wrapper.setProps({ active: false })
    await wrapper.setProps({ active: true })
    await flushPromises()
    expect(api.taskOkr).toHaveBeenCalledTimes(3)
    expect(wrapper.text()).not.toContain('提升交付效率')
    expect(wrapper.text()).toContain('暂无 OKR 内容')
    wrapper.unmount()
  })

  it('keeps the detail control on a failed request and retries the task', async () => {
    api.taskOkr.mockReset().mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({ okr })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    expect(wrapper.get('.okr-detail').text()).toBe('OKR 详情')
    expect(wrapper.get('.okr-empty').text()).toContain('OKR 加载失败')
    await wrapper.get('.okr-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('提升交付效率')
    wrapper.unmount()
  })

  it('asks the management drawer to retry an expired session without using a task identity', async () => {
    api.taskOkr.mockReset()
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: { ...baseTab, content_loaded: true, okr_error: 'session_required' } } })
    expect(wrapper.get('.okr-empty').text()).toContain('重新进入创梦绩效')
    await wrapper.get('.okr-empty button').trigger('click')
    expect(wrapper.emitted('retryOkr')).toHaveLength(1)
    expect(api.taskOkr).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps empty periods selectable without additional calls or leaking the previous content', async () => {
    const okr_periods = [{ period_id: 'new', period_label: '2026.11~2026.12' }, { period_id: '6990', period_label: '2026.09~2026.10' }]
    api.taskOkr.mockReset().mockResolvedValue({ enabled: true, employee_no: 'E001', okr: null, okrs: [], okr_periods })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    expect(wrapper.get('.okr-period__label > span').text()).toBe('2026.11~2026.12')
    expect(wrapper.findAll('option').map(option => option.text())).toEqual(['2026.11~2026.12', '2026.09~2026.10'])
    expect(wrapper.find('.okr-empty .metric-template-empty-illustration').exists()).toBe(true)
    await wrapper.get('.okr-period__cursor--next').trigger('click')
    expect(wrapper.get('.okr-period__label > span').text()).toBe('2026.09~2026.10')
    expect(wrapper.get('.okr-empty').text()).toContain('暂无 OKR 内容')
    await wrapper.setProps({ reference: { ...baseTab, task_id: null, content_loaded: true, okr, okrs: [okr], okr_periods } })
    expect(wrapper.get('select').element.value).toBe('0')
    expect(wrapper.get('.okr-period__label > span').text()).toBe('2026.11~2026.12')
    expect(wrapper.text()).not.toContain('提升交付效率')
    expect(wrapper.get('.okr-empty').text()).toContain('暂无 OKR 内容')
    await wrapper.get('select').setValue('1')
    expect(wrapper.get('.okr-period__label > span').text()).toBe('2026.09~2026.10')
    expect(wrapper.text()).toContain('提升交付效率')
    await wrapper.get('select').setValue('0')
    expect(wrapper.text()).not.toContain('提升交付效率')
    expect(wrapper.get('.okr-empty').text()).toContain('暂无 OKR 内容')
    expect(api.taskOkr).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('renders the empty panel when the task has no OKR', async () => {
    api.taskOkr.mockResolvedValue({ enabled: false, employee_no: 'E001', okr: null })
    const wrapper = mount(PerformanceReferenceContent, { props: { reference: baseTab } })
    await flushPromises()
    expect(wrapper.find('.okr-empty').text()).toContain('暂无 OKR 内容')
  })
})
