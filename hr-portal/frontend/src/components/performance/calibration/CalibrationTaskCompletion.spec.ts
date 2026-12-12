import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import type { PerformanceCalibrationCompletion, PerformanceDistributionTips } from '@/api/performance'
import CalibrationTaskCompletion from './CalibrationTaskCompletion.vue'
import { performanceCalibrationApi, type CalibrationMissingResults, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'

vi.mock('@/api/performanceCalibration', () => ({ performanceCalibrationApi: { missingResults: vi.fn(), distribution: vi.fn(), confirm: vi.fn() } }))
const scope: PerformanceCalibrationTaskScope = { scope_key: 'scope-A', project_id: 8, project_name: '项目A', node_id: 'calibration', node_name: '校准', phase_id: 'phase-1', source_rule_id: 'rule-A', task_number: 1, scope_label: '项目全员', rule: null, status: 'pending', start_at: null, end_at: null, member_count: 2, can_complete: true, read_only: false }
const missing: CalibrationMissingResults = { missing_result_count: 1, completed: false, started: true }
const emptyTips: PerformanceDistributionTips = { enabled: false, total_people: 2, rated_people: 1, rules: [], lines: [] }
const preview: PerformanceCalibrationCompletion = { scope_version: 'v1', total_count: 2, completed_count: 0, missing_result_count: 1, can_complete: true, completed: false }
const hard: PerformanceDistributionTips['rules'][number]['conditions'][number] = { control_mode: 'HARD', grades: ['优秀'], operator: 'LTE', value: 25, unit: 'PERCENT', rounding: 'ROUND', target_people: 0, current_people: 1, diff: 1, violated: true }
const soft = { ...hard, control_mode: 'SOFT' as const, grades: ['良好'], operator: 'GTE' as const, value: 50, target_people: 2, diff: -1 }
const tips = (...conditions: typeof hard[]): PerformanceDistributionTips => ({ enabled: true, total_people: 2, rated_people: 1, rules: [{ assessment_item_id: 'grade', assessment_label: '绩效评级', conditions }], lines: [] })
const blocked: PerformanceCalibrationCompletion = { ...preview, can_complete: false, blocked_reason: 'CALIBRATION_DISTRIBUTION_VIOLATED', distribution_tips: tips(hard, soft) }
const create = (value = scope, distributionTips: PerformanceDistributionTips | null = emptyTips) => mount(CalibrationTaskCompletion, { attachTo: document.body, props: { scope: value, distributionTips } })
const dialog = () => document.querySelector('[role="dialog"]')
const actions = () => [...(dialog()?.querySelectorAll('button') ?? [])].map(button => button.textContent?.trim())
const click = async (text: string) => { const button = [...document.querySelectorAll('button')].find(node => node.textContent?.trim() === text); expect(button).toBeTruthy(); button!.click(); await flushPromises() }
beforeEach(() => { vi.clearAllMocks(); vi.mocked(performanceCalibrationApi.missingResults).mockResolvedValue(missing) })
afterEach(() => { document.body.innerHTML = '' })

describe('task-scoped calibration completion', () => {
  it('silently waits for one missing-results read and opens the complete dialog', async () => {
    let resolve: (result: CalibrationMissingResults) => void = () => {}
    vi.mocked(performanceCalibrationApi.missingResults).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const seenWhileRefreshing = vi.fn(() => new Promise<void>(() => {}))
    let dialogAtRefresh: Element | null | undefined
    const wrapper = mount(CalibrationTaskCompletion, {
      attachTo: document.body,
      props: { scope, distributionTips: tips({ ...hard, violated: false }, soft), onCompleted: () => {
        dialogAtRefresh = dialog()
        return seenWhileRefreshing()
      } },
    })
    const entry = wrapper.get('button')
    vi.useFakeTimers()
    try {
      await entry.trigger('click')
      vi.advanceTimersByTime(800)
      await entry.trigger('click')
      expect(entry.attributes('disabled')).toBeUndefined()
      expect(wrapper.find('[role="status"], [role="alert"]').exists()).toBe(false)
      expect(dialog()).toBeNull()
      expect(wrapper.emitted('busy')).toBeUndefined()
      expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
    expect(performanceCalibrationApi.distribution).not.toHaveBeenCalled()
    resolve(missing); await flushPromises()
    expect(dialog()?.getAttribute('aria-modal')).toBe('true')
    expect(dialog()?.textContent).toContain('确定要完成校准吗？')
    expect(dialog()?.querySelector('.calibration-completion-missing span')?.textContent).toBe('1')
    expect(dialog()?.textContent).toContain('不符合建议分布')
    expect(dialog()?.textContent).toContain('良好 ≥ 50%： 最少需 2 人，当前 1 人，需增加 1 人')
    expect(dialog()?.textContent).not.toMatch(/优秀|正在校验|展开全部|取整|系统将不再提醒/)
    expect(actions()).toEqual(['取消', '确定'])
    let finish: (result: PerformanceCalibrationCompletion) => void = () => {}
    vi.mocked(performanceCalibrationApi.confirm).mockReturnValueOnce(new Promise(done => { finish = done }))
    const confirm = dialog()!.querySelectorAll('button')[1]
    confirm.click(); confirm.click(); await flushPromises()
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledWith(scope)
    expect(dialog()).toBeNull()
    await wrapper.setProps({ scope: { ...scope } })
    await click('完成校准')
    expect(entry.attributes('disabled')).toBeUndefined()
    expect(entry.attributes('aria-busy')).not.toBe('true')
    expect(wrapper.text()).toBe('完成校准')
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(1)
    expect(seenWhileRefreshing).not.toHaveBeenCalled()
    finish({ ...preview, completed: true }); await flushPromises()
    expect(seenWhileRefreshing).toHaveBeenCalledTimes(1)
    expect(dialogAtRefresh).toBeNull()
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('busy')).toBeUndefined()
    expect(wrapper.emitted('completed')).toHaveLength(1)
    expect(dialog()).toBeNull()
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([false, true])('blocks HARD with only the continue action; also shows SOFT violations when present (%s)', async (showSoft) => {
    const wrapper = create({ ...scope, status: 'overdue' }, tips(hard, showSoft ? soft : { ...soft, violated: false }))
    await click('完成校准')
    expect(dialog()?.textContent).toContain(`不符合强制分布${showSoft ? '和建议分布' : ''}规则，请调整后重新提交`)
    expect(dialog()?.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(dialog()?.textContent).toContain('需减少 1 人')
    expect(dialog()?.textContent?.includes('不符合建议分布')).toBe(showSoft)
    expect(dialog()?.textContent).not.toContain('没有绩效结果')
    expect(actions()).toEqual(['继续校准'])
    await click('继续校准')
    expect(dialog()).toBeNull()
    expect(performanceCalibrationApi.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('groups violated conditions under one heading per assessment item, not per label or control mode', async () => {
    const distribution = tips(hard, { ...hard, grades: ['卓越'] }, soft, { ...soft, grades: ['达标'], violated: false })
    distribution.rules.push({ assessment_item_id: 'other', assessment_label: '绩效评级', conditions: [{ ...soft, grades: ['待改进'] }] })
    const wrapper = create(scope, distribution)
    await click('完成校准')
    const groups = [...(dialog()?.querySelectorAll('.distribution-tips__group') ?? [])]
    expect(groups).toHaveLength(2)
    expect(groups.map(group => group.querySelectorAll('h3').length)).toEqual([1, 1])
    expect([...groups[0].querySelectorAll('.distribution-tips__rule-formula')].map(rule => rule.textContent?.trim())).toEqual(['优秀 ≤ 25%', '卓越 ≤ 25%', '良好 ≥ 50%'])
    expect([...groups[0].querySelectorAll('.distribution-tips__status-tag')].map(tag => tag.textContent)).toEqual(['不符合强制分布', '不符合建议分布'])
    expect(groups[1].textContent).toContain('待改进')
    wrapper.unmount()
  })

  it('waits for scoped distribution to be ready and refreshes a stale HARD block after continue', async () => {
    const wrapper = create(scope, null)
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.get('button').trigger('click')
    expect(performanceCalibrationApi.missingResults).not.toHaveBeenCalled()
    await wrapper.setProps({ distributionTips: tips(hard) })
    await click('完成校准'); await click('继续校准')
    expect(wrapper.emitted('refresh-distribution')).toHaveLength(1)
    await wrapper.setProps({ distributionTips: emptyTips })
    await click('完成校准')
    expect(actions()).toEqual(['取消', '确定'])
    wrapper.unmount()
  })

  it('shows the plain completion explanation when there are no warnings', async () => {
    vi.mocked(performanceCalibrationApi.missingResults).mockResolvedValueOnce({ ...missing, missing_result_count: 0 })
    const wrapper = create()
    await click('完成校准')
    expect(dialog()?.textContent).toContain('完成后，系统将不再提醒校准，但仍可在校准截止前修改任务内所有人员的评估结果。')
    expect(dialog()?.textContent).not.toMatch(/没有绩效结果|授权任务|锁定该范围终评/)
    expect(dialog()?.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    await click('取消')
    expect(performanceCalibrationApi.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows missing results without distribution and reopens the existing HARD block UI with the latest confirm result', async () => {
    const wrapper = create()
    await click('完成校准')
    const initial = dialog()
    expect(initial?.textContent).toContain('有1名员工没有绩效结果')
    expect(initial?.querySelector('.performance-distribution-tips')).toBeNull()
    vi.mocked(performanceCalibrationApi.confirm).mockResolvedValueOnce(blocked)
    await click('确定')
    expect(initial?.isConnected).toBe(false)
    expect(dialog()?.textContent).toContain('不符合强制分布和建议分布规则')
    expect(dialog()?.textContent).not.toContain('没有绩效结果')
    expect(actions()).toEqual(['继续校准'])
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('keeps window denial and a missing-results failure outside the dialog and supports retry without a write', async () => {
    vi.mocked(performanceCalibrationApi.missingResults).mockResolvedValueOnce({ ...missing, started: false }).mockRejectedValueOnce({ response: { status: 403 } })
    const wrapper = create({ ...scope, can_complete: false })
    await click('完成校准')
    expect(dialog()).toBeNull()
    expect(wrapper.find('[role="alert"]').text()).toContain('尚未开始')
    await click('完成校准')
    expect(wrapper.find('[role="alert"]').text()).toContain('没有完成此任务的权限')
    vi.mocked(performanceCalibrationApi.missingResults).mockRejectedValueOnce(new Error('network'))
    await click('完成校准')
    expect(dialog()).toBeNull()
    expect(wrapper.get('[role="alert"]').text()).toBe('查询缺绩效人数失败，请重试。')
    await click('完成校准')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(dialog()?.textContent).toContain('有1名员工没有绩效结果')
    expect(performanceCalibrationApi.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each([[403, '没有完成此任务的权限'], [404, '当前校准任务已失效'], [422, '完成校准失败']] as const)('uses the existing error outlet on confirm %s, without another request', async (status, message) => {
    const wrapper = create()
    await click('完成校准')
    vi.mocked(performanceCalibrationApi.confirm).mockRejectedValueOnce({ response: { status } })
    await click('确定')
    expect(dialog()).toBeNull()
    expect(wrapper.get('[role="alert"]').text()).toContain(message)
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('completed')).toBeUndefined()
    wrapper.unmount()
  })

  it.each(['completed', 'pending', 'read failure'] as const)('reconciles an uncertain write by reading the same scope once: %s', async outcome => {
    const wrapper = create()
    await click('完成校准')
    vi.mocked(performanceCalibrationApi.confirm).mockRejectedValueOnce(new Error('network'))
    const read = vi.mocked(performanceCalibrationApi.missingResults)
    let settle!: () => void
    read.mockReturnValueOnce(new Promise((resolve, reject) => { settle = () => outcome === 'read failure' ? reject(new Error('network')) : resolve({ ...missing, completed: outcome === 'completed' }) }))
    await click('确定'); await click('完成校准')
    expect(dialog()).toBeNull()
    expect(wrapper.text()).toBe('完成校准')
    expect(read).toHaveBeenCalledTimes(2)
    expect(read).toHaveBeenLastCalledWith(scope)
    expect(wrapper.emitted('completed')).toBeUndefined()
    settle(); await flushPromises()
    if (outcome === 'completed') {
      expect(wrapper.emitted('completed')).toHaveLength(1)
      expect(wrapper.find('button').exists()).toBe(false)
    } else {
      expect(wrapper.get('[role="alert"]').text()).toContain(outcome === 'pending' ? '完成校准失败' : '查询缺绩效人数失败')
      expect(wrapper.emitted('completed')).toBeUndefined()
      await click('完成校准')
      expect(read).toHaveBeenCalledTimes(3)
      expect(actions()).toEqual(['取消', '确定'])
    }
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('keeps an incomplete business result outside the closed dialog', async () => {
    const wrapper = create()
    await click('完成校准')
    vi.mocked(performanceCalibrationApi.confirm).mockResolvedValueOnce(preview)
    await click('确定')
    expect(dialog()).toBeNull()
    expect(wrapper.get('[role="alert"]').text()).toContain('任务尚未完成')
    expect(wrapper.emitted('completed')).toBeUndefined()
    wrapper.unmount()
  })

  it.each(['late HARD', 'late success', 'late error', 'late read'] as const)('ignores stale confirmation or reconciliation: %s', async outcome => {
    const wrapper = create()
    await click('完成校准')
    let settle!: () => void
    if (outcome === 'late read') {
      vi.mocked(performanceCalibrationApi.confirm).mockRejectedValueOnce({ response: { status: 502 } })
      vi.mocked(performanceCalibrationApi.missingResults).mockReturnValueOnce(new Promise(resolve => { settle = () => resolve({ ...missing, completed: true }) }))
    } else {
      vi.mocked(performanceCalibrationApi.confirm).mockReturnValueOnce(new Promise((resolve, reject) => { settle = () => outcome === 'late error' ? reject(new Error('timeout')) : resolve(outcome === 'late HARD' ? blocked : { ...preview, completed: true }) }))
    }
    await click('确定')
    if (outcome === 'late HARD' || outcome === 'late error') await wrapper.setProps({ scope: { ...scope, scope_key: 'scope-B' } })
    else employeeSwitchEpoch.value++
    settle(); await flushPromises()
    expect(dialog()).toBeNull()
    expect(wrapper.text()).toBe('完成校准')
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(outcome === 'late read' ? 2 : 1)
    wrapper.unmount()
  })

  it('isolates late missing results after a scope change and stops Escape at the inner dialog', async () => {
    let resolve: (result: CalibrationMissingResults) => void = () => {}
    vi.mocked(performanceCalibrationApi.missingResults).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = create()
    await click('完成校准')
    await wrapper.setProps({ scope: { ...scope, scope_key: 'scope-B' } })
    resolve(missing); await flushPromises()
    expect(dialog()).toBeNull()
    await click('完成校准')
    const outer = vi.fn()
    document.addEventListener('keydown', outer)
    dialog()?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await flushPromises()
    expect(outer).not.toHaveBeenCalled()
    document.removeEventListener('keydown', outer)
    expect(dialog()).toBeNull()
    wrapper.unmount()
  })
})
