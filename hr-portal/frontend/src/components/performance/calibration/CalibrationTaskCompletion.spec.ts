import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
    await click('确定')
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledWith(scope)
    expect(wrapper.emitted('busy')).toEqual([[true]])
    expect(seenWhileRefreshing).not.toHaveBeenCalled()
    expect(dialog()).not.toBeNull()
    finish({ ...preview, completed: true }); await flushPromises()
    expect(seenWhileRefreshing).toHaveBeenCalledTimes(1)
    expect(dialogAtRefresh).toBeNull()
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('busy')).toEqual([[true], [false]])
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

  it('shows missing results without distribution and switches the same dialog to the latest HARD block returned on confirm', async () => {
    const wrapper = create()
    await click('完成校准')
    const initial = dialog()
    expect(initial?.textContent).toContain('有1名员工没有绩效结果')
    expect(initial?.querySelector('.performance-distribution-tips')).toBeNull()
    vi.mocked(performanceCalibrationApi.confirm).mockResolvedValueOnce(blocked)
    await click('确定')
    expect(dialog()).toBe(initial)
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

  it('does not report completion when confirmation fails or returns an incomplete task', async () => {
    const wrapper = create()
    await click('完成校准')
    vi.mocked(performanceCalibrationApi.confirm).mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(preview)
    await click('确定')
    expect(dialog()?.textContent).toContain('完成校准失败，请重试')
    await click('确定')
    expect(dialog()?.textContent).toContain('任务尚未完成，请重试')
    expect(wrapper.emitted('completed')).toBeUndefined()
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
