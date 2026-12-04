import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import CalibrationSingleTask from './CalibrationSingleTask.vue'
import CalibrationScopeAnalysis from './CalibrationScopeAnalysis.vue'
import CalibrationTaskCompletion from './CalibrationTaskCompletion.vue'
import PerformanceReviewContent from '../PerformanceReviewContent.vue'
import ProjectMemberListPanel from '../ProjectMemberListPanel.vue'
import reviewContentSource from '../PerformanceReviewContent.vue?raw'
import { performanceFilterPresetApi, performanceWorkbenchApi } from '@/api/performance'
import { performanceCalibrationApi, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
vi.mock('@/api/performanceCalibration', async original => ({ ...await original<typeof import('@/api/performanceCalibration')>(), performanceCalibrationApi: { missingResults: vi.fn(), distribution: vi.fn(), confirm: vi.fn(), scopeMembers: vi.fn(), scopeFilterOptions: vi.fn() } }))
const scope: PerformanceCalibrationTaskScope = { scope_key: 'single', project_id: 2, project_name: '项目', node_id: 'calibration', node_name: '绩效校准', phase_id: 'phase', source_rule_id: 'rule', task_number: 1, scope_label: '项目全员', rule: null, status: 'pending', start_at: null, end_at: null, member_count: 2, read_only: false, can_complete: true }
const missing = { missing_result_count: 1, completed: false, started: true }
const preview = { scope_version: 'v1', total_count: 2, completed_count: 0, missing_result_count: 1, completed: false, can_complete: true }
const tips = { enabled: false, total_people: 2, rated_people: 1, rules: [], lines: [] }
const blockedTips = { ...tips, enabled: true, rules: [{ assessment_item_id: 'grade', assessment_label: '绩效评级', conditions: [{ control_mode: 'HARD' as const, grades: ['优秀'], operator: 'LTE' as const, value: 25, unit: 'PERCENT' as const, rounding: 'ROUND' as const, target_people: 0, current_people: 1, diff: 1, violated: true }] }] }
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(performanceCalibrationApi.missingResults).mockResolvedValue(missing)
  vi.mocked(performanceCalibrationApi.distribution).mockResolvedValue(tips)
  vi.spyOn(performanceWorkbenchApi, 'taskDistributionTips').mockResolvedValue(tips)
})
afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })
const mountSingle = () => mount(CalibrationSingleTask, { attachTo: document.body, props: { scope, cycleId: 1, pendingMemberCount: 2 }, global: { stubs: { ProjectMemberListPanel: true } } })
const click = async (text: string) => { const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(node => node.textContent?.trim() === text); expect(button).toBeTruthy(); button!.click(); await flushPromises() }
describe('single calibration shares task completion and scoped distribution', () => {
  it('passes scoped member filters and candidates through the real review content', async () => {
    const wrapper = mountSingle(); await flushPromises()
    const panel = wrapper.getComponent(ProjectMemberListPanel)
    const query = { page: 1, pageSize: 50, filters: { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E1'] }] } }
    await panel.props('provider')!(query)
    await panel.props('filterOptionsProvider')!('name', '成员')
    expect(panel.props('cycleId')).toBe(1)
    expect(performanceCalibrationApi.scopeMembers).toHaveBeenCalledWith([scope], 1, query)
    expect(performanceCalibrationApi.scopeFilterOptions).toHaveBeenCalledWith([scope], 1, 'name', '成员')
    wrapper.unmount()
  })
  it('shares prepared calibration fields and applied conditions between member and analysis tabs', async () => {
    vi.mocked(performanceCalibrationApi.scopeFilterOptions).mockResolvedValue({ fields: [] })
    const wrapper = mount(CalibrationSingleTask, { props: { scope, cycleId: 1, pendingMemberCount: 2 }, global: { stubs: { ProjectMemberListPanel: true, CalibrationScopeAnalysis: true } } })
    const panel = wrapper.getComponent(ProjectMemberListPanel)
    const provider = panel.props('filterOptionsProvider')
    const presetProvider = panel.props('filterPresetProvider')
    const list = vi.spyOn(performanceFilterPresetApi, 'list').mockResolvedValue({ items: [] })
    await presetProvider!.list()
    expect(list).toHaveBeenCalledWith({ cycle_id: 1, source: 'calibration', scope_keys: '["single"]' })
    const filters = { logic: 'and' as const, conditions: [{ key: 'name', op: 'in' as const, values: ['E1'] }] }
    panel.vm.$emit('update:filters', filters)
    for (const label of ['矩阵分析', '统计报表']) {
      await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
      expect(wrapper.getComponent(CalibrationScopeAnalysis).props()).toMatchObject({ filterOptionsProvider: provider, filterPresetProvider: presetProvider, filters })
    }
    expect(vi.mocked(performanceCalibrationApi.scopeFilterOptions).mock.calls).toEqual([[[scope], 1, undefined, undefined]])
    wrapper.unmount()
  })

  it('shows the task scope, absolute deadline and pending count below the title, without a pending badge', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-01T00:00:00Z'))
    const wrapper = mountSingle()
    await wrapper.setProps({ scope: { ...scope, scope_label: '直属下级', member_count: 9, end_at: '2026-12-31T15:59:00Z' }, pendingMemberCount: 7 })
    const heading = wrapper.get('h2')
    const summary = wrapper.get('.calibration-heading-meta')
    expect(heading.text()).toBe('绩效校准')
    expect(heading.find('.ui-tag').exists()).toBe(false)
    expect(heading.element.nextElementSibling?.contains(summary.element)).toBe(true)
    expect(wrapper.findAll('.review-heading .review-deadline')).toHaveLength(1)
    expect(summary.findAll('.calibration-heading-meta__item').map(item => item.text())).toEqual([
      '校准范围：直属下级', '截止时间：2026-12-31 23:59（GMT+8）', '待校准：7 人',
    ])
    expect(summary.findAll('[aria-hidden="true"]')).toHaveLength(2)
    await wrapper.setProps({ scope: { ...scope, end_at: '2026-12-02T12:00:00Z' } })
    expect(summary.text()).toContain('截止时间：36 小时 0 分钟后')
    wrapper.unmount()
  })

  it('keeps the same heading-to-card gap as the other review modules', async () => {
    const wrapper = mountSingle()
    await wrapper.setProps({ scope: { ...scope, end_at: '2099-12-31T15:59:00Z' } })
    await flushPromises()
    expect(wrapper.get('.review-content').classes()).toContain('review-content--calibration')
    expect(wrapper.get('.review-heading .review-deadline').text()).toContain('截止时间')
    expect(wrapper.get('.review-heading').element.nextElementSibling).toBe(wrapper.get('.review-body').element)
    expect(wrapper.find('.review-body > .tabbed-contained-surface').exists()).toBe(true)
    expect(reviewContentSource).toMatch(/\.review-content--calibration \.review-body\s*\{\s*margin-top:\s*var\(--spacing-4\);\s*\}/)
    wrapper.unmount()
  })

  it('keeps the direct review layout but uses the shared completion component and scoped initial tips', async () => {
    const wrapper = mountSingle(); await flushPromises()
    expect(wrapper.getComponent(PerformanceReviewContent).props()).toMatchObject({ projectId: 2, node: { node_type: 'calibration', phase_id: 'phase', scope_key: 'single' } })
    expect(wrapper.getComponent(CalibrationTaskCompletion).props('scope')).toEqual(scope)
    expect(performanceWorkbenchApi.taskDistributionTips).toHaveBeenCalledWith(2, 'calibration', 'phase', 'single')
    await click('完成校准')
    expect(document.body.textContent).toContain('确定要完成校准吗？')
    expect(document.body.textContent).toContain('有1名员工没有绩效结果')
    vi.mocked(performanceCalibrationApi.confirm).mockResolvedValueOnce({ ...preview, completed: true })
    await click('确定')
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledWith(scope)
    expect(wrapper.emitted('completed')).toHaveLength(1)
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-31T16:00:00Z'))
    await wrapper.setProps({ scope: { ...scope, status: 'completed', end_at: '2026-12-31T15:59:00Z' }, pendingMemberCount: 2 }); await flushPromises()
    const heading = wrapper.get('h2')
    expect(heading.element.firstChild?.textContent?.trim()).toBe('绩效校准')
    expect(heading.get('.ui-tag').text()).toBe('已校准')
    expect(wrapper.get('.calibration-heading-meta').findAll('.calibration-heading-meta__item').map(item => item.text())).toEqual([
      '校准范围：项目全员', '截止时间：2026-12-31 23:59（GMT+8）', '待校准：0 人',
    ])
    expect(wrapper.text()).not.toContain('完成校准')
    expect(performanceWorkbenchApi.taskDistributionTips).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it('shows HARD distribution details with only continue-calibration and never confirms', async () => {
    vi.mocked(performanceWorkbenchApi.taskDistributionTips).mockResolvedValueOnce(blockedTips)
    const wrapper = mountSingle(); await flushPromises(); await click('完成校准')
    expect(document.querySelector('[role="dialog"], [role="alertdialog"]')?.textContent).toContain('不符合强制分布规则，请调整后重新提交')
    expect(document.querySelector('[role="dialog"], [role="alertdialog"]')?.textContent).toContain('绩效评级')
    expect(document.querySelector('[role="dialog"], [role="alertdialog"]')?.textContent).toContain('当前 1 人')
    expect([...document.querySelectorAll('.performance-confirm-dialog__footer-actions button')].map(button => button.textContent?.trim())).toEqual(['继续校准'])
    await click('继续校准')
    expect(performanceCalibrationApi.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('keeps the selected task and uses current distribution details when confirm is blocked', async () => {
    const wrapper = mountSingle(); await flushPromises(); await click('完成校准')
    vi.mocked(performanceCalibrationApi.confirm).mockResolvedValueOnce({ ...preview, can_complete: false, blocked_reason: 'CALIBRATION_DISTRIBUTION_VIOLATED', distribution_tips: blockedTips })
    await click('确定')
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(wrapper.find('h2 .ui-tag').exists()).toBe(false)
    expect(wrapper.get('.calibration-heading-meta').text()).toContain('待校准：2 人')
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('不符合强制分布规则')
    expect(performanceCalibrationApi.confirm).toHaveBeenCalledWith(scope)
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
  it('uses unified confirmation without delegated wording or a parent-lock promise', async () => {
    const wrapper = mountSingle(); await flushPromises(); await click('完成校准')
    expect(document.body.textContent).toContain('确定要完成校准吗？')
    expect(document.body.textContent).not.toContain('本次仅完成你的授权任务')
    expect(document.body.textContent).not.toContain('锁定该范围终评')
    wrapper.unmount()
  })
  it('shows failed initial tips and retries with the same task scope', async () => {
    vi.mocked(performanceWorkbenchApi.taskDistributionTips).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(blockedTips)
    const wrapper = mountSingle(); await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('分布提示加载失败')
    await click('重试')
    expect(performanceWorkbenchApi.taskDistributionTips).toHaveBeenLastCalledWith(2, 'calibration', 'phase', 'single')
    expect(wrapper.text()).toContain('绩效评级')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('uses only current task distribution and ignores late missing results on a scope change', async () => {
    let resolveTips!: (value: typeof tips) => void
    let resolveMissing!: (value: typeof missing) => void
    vi.mocked(performanceWorkbenchApi.taskDistributionTips).mockReturnValueOnce(new Promise(done => { resolveTips = done }))
    vi.mocked(performanceCalibrationApi.missingResults).mockReturnValueOnce(new Promise(done => { resolveMissing = done }))
    const wrapper = mountSingle()
    expect(wrapper.getComponent(CalibrationTaskCompletion).get('button').attributes('disabled')).toBeDefined()
    resolveTips(tips); await flushPromises(); await click('完成校准')
    expect(performanceCalibrationApi.missingResults).toHaveBeenCalledWith(scope)
    await wrapper.setProps({ scope: { ...scope, scope_key: 'new' } }); await flushPromises()
    resolveMissing({ ...missing, completed: true }); await flushPromises()
    expect(performanceWorkbenchApi.taskDistributionTips).toHaveBeenLastCalledWith(2, 'calibration', 'phase', 'new')
    expect(wrapper.text()).not.toContain('绩效评级')
    expect(document.querySelector('[role="dialog"], [role="alertdialog"]')).toBeNull()
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(performanceCalibrationApi.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
