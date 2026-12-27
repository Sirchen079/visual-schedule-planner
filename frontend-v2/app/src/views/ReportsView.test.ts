// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import * as api from '../api/reports'
import * as timer from '../api/focus'
import * as downloads from '../api/download'
import { useLocalClock } from '../stores/clock'
import { useSettingsStore } from '../stores/settings'
import { useReportsStore } from '../stores/reports'
import { useFocusStore } from '../stores/focus'
import { textMatches } from '../utils/textMatches'
import ReportsView from './ReportsView.vue'

const weekly: api.Review = {
  report_type: 'weekly', period_start: '2026-12-28', period_end: '2027-01-03', days: [
    { date: '2026-12-28', created: 4, completed: 2, minutes: 35 }, { date: '2026-12-29', minutes: 10 },
    { date: '2026-12-30' }, { date: '2026-12-31' }, { date: '2027-01-01' },
    { date: '2027-01-02' }, { date: '2027-01-03' },
  ], created_count: 4, completed_count: 2, due_count: 1, overdue_count: 0, focus_minutes: 45,
  completed: [{ id: 3, title: '记账', date: '2026-12-28' }, { id: 8, title: '验收', date: '2026-12-28' }],
  due_in_period: [{ id: 4, title: '评估', date: '2027-01-02' }], overdue: [],
  by_task: [{ task_id: 3, task_title: '记账', minutes: 35 }, { task_title: '散记', minutes: 10 }],
}
const report: api.Report = {
  id: 51, title: '日报 2026-12-28', period_start: '2026-12-28', period_end: '2026-12-28',
  created_at: '2026-12-31T14:15:00', report_type: 'daily', model_name: 'local',
  content: '完成 **记账**，查看[清单](https://example.org)。\n\n总分类账里再次记账。',
}
let app: App
let router: Router
let pinia: ReturnType<typeof createPinia>
let marks: Map<string, Set<Range>>
async function flush() {
  await new Promise<void>(resolve => setTimeout(resolve, 0))
  await nextTick()
}
async function mount(path = '/reports') {
  await router.push(path)
  await router.isReady()
  app = createApp(ReportsView)
  app.use(pinia).use(router).mount('#app')
  await flush()
}
function button(name: string) {
  const element = Array.from(document.querySelectorAll('button')).find(node =>
    node.getAttribute('aria-label') === name || node.textContent?.trim() === name)
  expect(element, name).toBeTruthy()
  return element!
}
async function click(name: string) {
  button(name).click()
  await flush()
}
beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: ReportsView }, { path: '/reports', component: ReportsView }, { path: '/settings', component: ReportsView },
  ] })
  document.body.innerHTML = '<div id="app"></div>'
  useLocalClock().now = new Date(2026, 11, 31, 14, 50)
  useSettingsStore().configs = []
  marks = new Map()
  vi.stubGlobal('CSS', { highlights: marks })
  vi.stubGlobal('Highlight', class extends Set<Range> {
    constructor(...ranges: Range[]) { super(ranges) }
  })
  Object.assign(Range.prototype, { getBoundingClientRect: () => ({ top: 122 }) })
  vi.spyOn(api, 'getReview').mockImplementation(async (kind, day) => kind === 'weekly' ? weekly : {
    ...weekly, report_type: kind, period_start: day, period_end: day, days: [weekly.days[0]],
    focus_minutes: 35, by_task: weekly.by_task.slice(0, 1),
  })
  vi.spyOn(api, 'listReports').mockResolvedValue([report])
  vi.spyOn(api, 'getReport').mockResolvedValue(report)
  vi.spyOn(api, 'createReport').mockResolvedValue(report)
})
afterEach(() => {
  app?.unmount()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('本地复盘与已保存报告', () => {
  it('空周可以直接补记时间，有到期事项时仍显示任务清单', async () => {
    const empty = { ...weekly, focus_minutes: 0, created_count: 0, completed_count: 0, due_count: 0,
      completed: [], due_in_period: [], by_task: [], days: weekly.days.map(item => ({ date: item.date })) }
    vi.mocked(api.getReview).mockResolvedValueOnce(empty)
    const logs = vi.spyOn(timer, 'listFocusLogs').mockResolvedValue([])
    Object.assign(HTMLDialogElement.prototype, {
      showModal(this: HTMLDialogElement) { this.open = true },
      close(this: HTMLDialogElement) { this.open = false },
    })
    await mount()
    expect(document.querySelector('.week')).toBeNull()
    expect(document.querySelector('.empty a')?.textContent).toBe('去今日添加任务')
    await click('补记时间')
    expect(document.querySelector('dialog[open] .times input')).toBeTruthy()
    expect(logs).toHaveBeenCalledWith(7, undefined, '2027-01-03')
    await click('取消')
    await click('关闭详情')
    vi.mocked(api.getReview).mockResolvedValueOnce({ ...empty, due_count: 1, due_in_period: weekly.due_in_period })
    await click('刷新')
    expect(document.querySelector('.empty')).toBeNull()
    expect(document.querySelector('.work')?.textContent).toContain('评估')
  })
  it('等待生成时打开旧报告，返回后只显示通知，点打开才切换正文', async () => {
    useSettingsStore().configs = [{ id: 7, name: '测试模型', provider_kind: 'openai_compat', model: 'unit', enabled: true }]
    let finish!: (row: api.Report) => void
    vi.mocked(api.createReport).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await mount('/reports?day=2026-12-28&period=daily')
    await click('AI 生成日报')
    await click('已保存的报告')
    expect(document.querySelector('.paper h2')?.textContent).toBe(report.title)
    const generated = { ...report, title: '新报告', content: '已更新', id: 52 }
    finish(generated)
    await flush()
    expect(document.querySelector('.paper h2')?.textContent).toBe(report.title)
    expect(document.querySelector('.report-container > [role=status]')?.textContent).toContain('新报告')
    vi.mocked(api.getReport).mockResolvedValue(generated)
    await click('打开报告')
    expect(document.querySelector('.paper h2')?.textContent).toBe(generated.title)
  })
  it('跨年自然周可下钻到一天，纯本地保存不需要模型，返回保留日期', async () => {
    await mount()
    expect(document.querySelector('.range')?.textContent).toContain('2026-12-28 至 2027-01-03')
    expect(document.querySelectorAll('.week button')).toHaveLength(7)
    expect(button('查看 2027-01-01 复盘').disabled).toBe(true)
    expect(document.querySelector('.sheet .summary')?.textContent).toContain('专注 45 分钟')
    expect(api.listReports).not.toHaveBeenCalled()
    expect(document.querySelector('.save .ai')).toBeNull()
    await click('查看 2026-12-28 复盘')
    expect(api.getReview).toHaveBeenLastCalledWith('daily', '2026-12-28')
    expect(api.createReport).not.toHaveBeenCalled()
    await click('保存本地日报')
    expect(api.createReport).toHaveBeenCalledWith('daily', '2026-12-28', true)
    expect(router.currentRoute.value.query.report).toBe('51')
    expect(document.querySelector('.paper strong')?.textContent).toBe('记账')
    await click('本地复盘')
    expect(router.currentRoute.value.query.day).toBe('2026-12-28')
    expect(document.querySelector('.sheet .summary')?.textContent).toContain('专注 35 分钟')
  })
  it('计时变化时刷新数据，AI 请求失败后仍能本地保存', async () => {
    useSettingsStore().configs = [{ id: 7, name: '测试模型', provider_kind: 'openai_compat', model: 'unit', enabled: true }]
    vi.mocked(api.createReport).mockRejectedValueOnce(new Error('服务未响应'))
    await mount('/reports?day=2026-12-28&period=daily')
    expect(document.querySelector('.save')?.textContent).toContain('测试模型')
    useFocusStore().revision++
    await flush()
    expect(api.getReview).toHaveBeenCalledTimes(2)
    expect(api.createReport).not.toHaveBeenCalled()
    await click('AI 生成日报')
    expect(api.createReport).toHaveBeenCalledWith('daily', '2026-12-28', false)
    expect(document.querySelector('[role=alert]')?.textContent).toContain('服务未响应')
    await click('保存本地日报')
    expect(document.querySelector('.paper h2')?.textContent).toBe(report.title)
  })
  it('直达旧报告会定位正文，跨粗体查词，复制与导出仍是原始 Markdown', async () => {
    vi.mocked(api.listReports).mockResolvedValue([{ ...report, id: 100 }])
    useReportsStore().incoming = { id: 51, term: '记账' }
    await mount('/reports?report=51')
    expect(api.getReport).toHaveBeenCalledWith(51)
    expect(marks.get('report-found')?.size).toBe(2)
    expect(document.querySelector('.matches')?.textContent).toContain('1 / 2')
    await click('下一处')
    expect(document.querySelector('.matches')?.textContent).toContain('2 / 2')
    await click('下一处')
    expect(document.querySelector('.matches')?.textContent).toContain('1 / 2')
    const result = textMatches(document.querySelector('.body')!, '完成 记账，')
    expect(result[0].toString()).toBe('完成 记账，')
    await click('关闭报告定位')
    expect(marks.size).toBe(0)
    const save = vi.spyOn(downloads, 'saveBlob').mockImplementation(() => undefined)
    await click('导出文件')
    expect(save).toHaveBeenCalledWith(expect.any(Blob), '知时-日报-2026-12-28-51.md')
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    await click('复制 Markdown')
    expect(writeText).toHaveBeenCalledWith('# ' + report.title + '\n\n' + report.content + '\n')
    expect(router.currentRoute.value.fullPath).toBe('/reports?report=51')
    Reflect.deleteProperty(navigator, 'clipboard')
  })
  it('链接地址仅在原文中存在，退出定位恢复排版，删除要求确认', async () => {
    const remove = vi.spyOn(api, 'deleteReport').mockResolvedValue()
    useReportsStore().keyword = 'example.org'
    await mount('/reports?tab=saved')
    expect(document.querySelector('.body a')?.textContent).toBe('清单')
    await click('查看原文')
    expect(document.querySelector('.body')?.textContent).toContain('example.org')
    expect(marks.get('report-found')?.size).toBe(1)
    await click('关闭报告定位')
    expect(document.querySelector('.body a')?.textContent).toBe('清单')
    await click('删除报告')
    await click('取消')
    expect(remove).not.toHaveBeenCalled()
    await click('删除报告')
    await click('确认删除')
    expect(remove).toHaveBeenCalledWith(51)
    expect(document.querySelector('.archive .hint')?.textContent).toContain('没有匹配')
  })
  it('已删除的直达记录报错，可回到全部记录', async () => {
    vi.mocked(api.getReport).mockRejectedValueOnce(new Error('报告不存在'))
    await mount('/reports?report=32')
    expect(document.querySelector('[role=alert]')?.textContent).toContain('不存在')
    await click('查看全部')
    expect(document.querySelector('.paper h2')?.textContent).toBe(report.title)
  })
  it('匹配字面符号与重音字符，不改写标签和链接', () => {
    const div = document.createElement('div')
    div.innerHTML = '<em>École</em> [x] 5%_ <b>$.*</b> <a href="https://example.org">[x]</a>'
    const before = div.innerHTML
    expect(textMatches(div, 'école [x]')[0].toString()).toBe('École [x]')
    expect(textMatches(div, '[x]')).toHaveLength(2)
    expect(textMatches(div, '5%_ $.*')).toHaveLength(1)
    expect(div.innerHTML).toBe(before)
  })
})
