import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { performanceReviewRelationsApi, type ReviewRelationPage } from '@/api/performanceReviewRelations'
import CycleReviewRelationManagement from './CycleReviewRelationManagement.vue'

const listData: ReviewRelationPage = {
  items: [{ id: '1', project_name_zh: '示例项目', project_name_en: null, member_name: '成员甲', member_employee_no: '001', member_role: '成员角色甲', manager_name: '上级乙', manager_employee_no: '002', manager_role: '负责人' }],
  total: 21,
  options: { projects: [{ value: 'p1', label: '示例项目' }], members: [{ value: '001', label: '成员甲' }], managers: [] },
  can_import: true,
}
const cycleRoute = '/performance/settings/cycles/1/review-relation-manage?tab=pdt_manager'
let wrapper: VueWrapper | undefined

async function mountView(path = cycleRoute) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/performance/settings/cycles', name: 'PerformanceCycles', component: { template: '<div>周期与项目</div>' } },
      { path: '/performance/settings/cycles/:cycleId/review-relation-manage', component: CycleReviewRelationManagement },
    ],
  })
  await router.push(path)
  wrapper = mount({ template: '<RouterView />' }, { attachTo: document.body, global: { plugins: [router] } })
  await flushPromises()
  return router
}

function button(label: string, root: ParentNode = document.body) {
  return [...root.querySelectorAll<HTMLButtonElement>('button')].find(el => el.textContent?.trim() === label)!
}
async function click(label: string, root?: ParentNode) {
  button(label, root).click()
  await flushPromises()
}
function observeDownload() {
  const created = vi.fn(() => 'blob:cycle-relations')
  const nativeUrl = globalThis.URL
  class DownloadURL extends nativeUrl {
    static createObjectURL = created
    static revokeObjectURL = vi.fn()
  }
  vi.stubGlobal('URL', DownloadURL)
  const filenames: string[] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    filenames.push(this.download)
  })
  return { created, filenames }
}

beforeEach(() => {
  vi.spyOn(performanceReviewRelationsApi, 'list').mockResolvedValue(listData)
  vi.spyOn(performanceReviewRelationsApi, 'logs').mockResolvedValue({ items: [], total: 0 })
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('周期评估关系管理', () => {
  it('reserves the toolbar while the first list request is pending without showing empty results or pagination', async () => {
    let finish!: (value: ReviewRelationPage) => void
    vi.mocked(performanceReviewRelationsApi.list).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await mountView()
    const surface = wrapper!.get('.cycle-review-relation__surface')
    const toolbar = surface.get('.list-toolbar').element
    expect(toolbar.hasAttribute('inert')).toBe(true)
    expect(surface.find('[aria-label="正在加载评估关系"]').exists()).toBe(true)
    expect(surface.text()).not.toContain('暂无内容')
    expect(surface.find('.cycle-relation-grid__pagination').exists()).toBe(false)
    finish({ items: [], total: 0, options: { projects: [], members: [], managers: [] }, can_import: false })
    await flushPromises()
    expect(surface.get('.list-toolbar').element).toBe(toolbar)
    expect(toolbar.hasAttribute('inert')).toBe(false)
    expect(surface.text()).toContain('暂无内容')
    expect(surface.find('.cycle-relation-grid__pagination').exists()).toBe(false)
    expect(button('导入').disabled).toBe(true)
  })

  it('removes the reserved toolbar if the first read is denied', async () => {
    vi.mocked(performanceReviewRelationsApi.list).mockRejectedValueOnce({ response: { status: 403 } })
    await mountView()
    expect(wrapper!.get('[role="alert"]').text()).toContain('无权查看')
    expect(wrapper!.find('.cycle-review-relation__surface .list-toolbar').exists()).toBe(false)
  })

  it('only applies confirmed filters and exports the entire matching workbook without pagination', async () => {
    const workbook = new Blob(['xlsx fixture'], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
    const exportApi = vi.spyOn(performanceReviewRelationsApi, 'export').mockResolvedValue(workbook)
    const { created, filenames } = observeDownload()
    await mountView()
    expect(wrapper!.text()).toContain('成员甲')
    expect(button('编辑')).toBeUndefined()
    await click('筛选')
    const filter = document.body.querySelector<HTMLElement>('[aria-label="评估关系筛选"]')!
    expect(filter.textContent).toContain('项目成员')
    expect(filter.textContent).toContain('项目上级')
    filter.querySelector<HTMLElement>('.performance-select-shell__selector')!.click()
    await flushPromises()
    document.body.querySelector<HTMLElement>('[role="option"]')!.click()
    await flushPromises()
    expect(performanceReviewRelationsApi.list).toHaveBeenCalledTimes(1)
    await click('确定', filter)
    expect(performanceReviewRelationsApi.list).toHaveBeenLastCalledWith(1, { project: 'p1', page: 1, page_size: 20 }, expect.any(AbortSignal))
    await click('2')
    await click('导出')
    expect(exportApi).toHaveBeenCalledWith(1, { project: 'p1' })
    expect(created).toHaveBeenCalledWith(workbook)
    expect(filenames).toEqual(['直属项目上级评估关系.xlsx'])
  })

  it('keeps member and manager avatars separate, without deriving initials from snapshot names', async () => {
    const row = listData.items[0]
    vi.mocked(performanceReviewRelationsApi.list).mockResolvedValueOnce({ ...listData, items: [{
      ...row, member_avatar_url: '/member.png', member_avatar_fallback_text: '王',
      manager_avatar_url: '/manager.png', manager_avatar_fallback_text: '李',
    }, { ...row, id: '2' }] })
    await mountView()
    const [member, manager, unmatchedMember, unmatchedManager] = wrapper!.findAll('.cycle-relation-grid .ui-person-avatar')
    expect(member.get('img').attributes('src')).toBe('/member.png')
    expect(manager.get('img').attributes('src')).toBe('/manager.png')
    await member.get('img').trigger('error')
    await manager.get('img').trigger('error')
    expect(member.text()).toBe('王')
    expect(manager.text()).toBe('李')
    expect(unmatchedMember.find('svg').exists()).toBe(true)
    expect(unmatchedManager.find('svg').exists()).toBe(true)
  })

  it('opens records as a query view and supports direct access and back', async () => {
    const router = await mountView()
    await click('查看导入记录')
    expect(router.currentRoute.value.fullPath).toBe(`${cycleRoute}&view=log`)
    expect(wrapper!.text()).toContain('评估角色：直属项目上级')
    expect(wrapper!.text()).toContain('导入文件')
    expect(wrapper!.text()).toContain('暂无内容')
    expect(performanceReviewRelationsApi.logs).toHaveBeenCalledWith(1, { page: 1, page_size: 20 }, expect.any(AbortSignal))
    await click('返回')
    expect(router.currentRoute.value.fullPath).toBe(cycleRoute)
    expect(wrapper!.text()).toContain('成员甲')
  })

  it('downloads the real template response, reports a row conflict, and refreshes on successful retry', async () => {
    const template = new Blob(['template fixture'])
    vi.spyOn(performanceReviewRelationsApi, 'template').mockResolvedValue(template)
    const uploadApi = vi.spyOn(performanceReviewRelationsApi, 'upload')
      .mockRejectedValueOnce({ response: { data: { detail: '第 7 行：与第 4 行的直属项目上级不一致' } } })
      .mockResolvedValueOnce({ imported_count: 1 })
    const { created } = observeDownload()
    await mountView()
    await click('导入')
    const dialog = document.body.querySelector<HTMLElement>('[aria-modal="true"]')!
    expect(button('确定', dialog).disabled).toBe(true)
    await click('下载模板', dialog)
    expect(created).toHaveBeenCalledWith(template)
    const file = new File(['relation'], 'relations.xlsx')
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"]')!
    Object.defineProperty(input, 'files', { value: [file] })
    input.dispatchEvent(new Event('change', { bubbles: true }))
    await flushPromises()
    await click('确定', dialog)
    expect(uploadApi).toHaveBeenCalledWith(1, file)
    expect(dialog.querySelector('[role="alert"]')?.textContent).toContain('第 7 行')
    expect(performanceReviewRelationsApi.list).toHaveBeenCalledTimes(1)
    await click('确定', dialog)
    expect(document.body.querySelector('[aria-modal="true"]')).toBeNull()
    expect(performanceReviewRelationsApi.list).toHaveBeenCalledTimes(2)
    expect(wrapper!.text()).toContain('导入成功')
  })

  it('withholds protected actions on denied reads and disables import for a locked cycle', async () => {
    vi.mocked(performanceReviewRelationsApi.list).mockResolvedValueOnce({ ...listData, can_import: false })
    await mountView()
    expect(button('导入').disabled).toBe(true)
    expect(button('导出').disabled).toBe(false)
    vi.mocked(performanceReviewRelationsApi.logs).mockRejectedValueOnce({ response: { status: 403 } })
    await click('查看导入记录')
    expect(wrapper!.text()).toContain('无权查看')
    expect(wrapper!.text()).not.toContain('成员甲')
    expect(button('导出')).toBeUndefined()
  })
})
