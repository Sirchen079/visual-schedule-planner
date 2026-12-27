// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createApp, nextTick, type App } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import * as api from '../api/journal'
import * as search from '../api/search'
import { HttpError } from '../api/http'
import { useJournalStore } from '../stores/journal'
import JournalView from './JournalView.vue'

const day = '2026-09-11'
const nextDay = '2026-09-12'
const saved = {
  id: 2, date: day, content: '原文', mood: 'tired',
  created_at: '2026-09-11T10:30:00', updated_at: '2026-09-11T10:30:00',
}
const later = { ...saved, content: '另一端保存的版本', updated_at: '2026-09-11T11:00:00' }
const moved = { id: 33, date: day, length: 2, deleted_at: '2026-09-11T13:45:00', occupied: false }
let app: App | undefined
let pinia: ReturnType<typeof createPinia>
let store: ReturnType<typeof useJournalStore>
function textarea() { return document.querySelector<HTMLTextAreaElement>('.ed-text')! }
async function mount(path = '/journal') {
  app = createApp(JournalView)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/journal', component: JournalView }, { path: '/trash', component: JournalView },
  ] })
  await router.push(path)
  app.use(router)
  app.use(pinia)
  app.mount('#root')
  await vi.waitFor(() => expect(textarea()).toBeTruthy())
  return router
}
async function input(content: string) {
  textarea().value = content
  textarea().dispatchEvent(new Event('input'))
  await nextTick()
}
async function click(selector: string) {
  document.querySelector<HTMLButtonElement>(selector)!.click()
  await nextTick()
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  store = useJournalStore()
  store.activeDay = day
  document.body.innerHTML = '<div id="head-actions"></div><div id="root"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(api, 'listJournal').mockResolvedValue([saved])
  vi.spyOn(api, 'getJournalDay').mockImplementation(async d => d === day ? saved : null)
  vi.spyOn(api, 'listJournalDrafts').mockResolvedValue([])
  vi.spyOn(api, 'writeJournalDraft').mockResolvedValue()
})

afterEach(async () => {
  app?.unmount()
  app = undefined
  await store.flushDraft()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('日记编辑', () => {
  it('切换日期和栏目都保留原文、已清除的心情和草稿', async () => {
    await mount()
    expect(textarea().value).toBe('原文')
    await click('.mood-chip[aria-pressed="true"]')
    await input('续写内容')
    await store.openDay(nextDay)
    expect(textarea().value).toBe('')
    expect(api.writeJournalDraft).toHaveBeenCalledWith(day, {
      date: day, base_updated_at: saved.updated_at, content: '续写内容', mood: null,
    })
    await store.openDay(day)
    expect(textarea().value).toBe('续写内容')
    expect(document.querySelector('[aria-pressed="true"]')).toBeNull()
    app!.unmount()
    await mount()
    expect(textarea().value).toBe('续写内容')
    await click('.cancel')
    await click('.choice .drop')
    await vi.waitFor(() => expect(textarea().value).toBe('原文'))
    app!.unmount()
    await mount()
    expect(textarea().value).toBe('原文')
  })

  it('恢复旧草稿后先核对新版本，快捷键不能直接替换', async () => {
    vi.mocked(api.listJournalDrafts).mockResolvedValue([{ date: day, content: '刚才的草稿', mood: 'happy', base_updated_at: null }])
    const put = vi.spyOn(api, 'upsertJournalDay').mockResolvedValue({ ...later, content: '刚才的草稿' })
    await mount()
    expect(textarea().value).toBe('刚才的草稿')
    textarea().dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true }))
    await nextTick()
    expect(document.querySelector('details')?.open).toBe(true)
    expect(document.querySelector('details p')?.textContent).toContain('原文')
    expect(put).not.toHaveBeenCalled()
    await click('.choice .drop')
    await vi.waitFor(() => expect(store.draft).toBeUndefined())
    expect(put).toHaveBeenCalledWith(day, { content: '刚才的草稿', mood: 'happy', expected_updated_at: saved.updated_at })
  })

  it('后台刷新不移走输入焦点，版本冲突保留草稿与两份内容', async () => {
    await mount()
    textarea().focus()
    await input('我还在写')
    vi.mocked(api.getJournalDay).mockResolvedValue(later)
    await store.refreshAll()
    expect(document.activeElement).toBe(textarea())
    expect(textarea().value).toBe('我还在写')
    expect(store.changedElsewhere).toBe(true)
    expect(document.querySelector('details')?.textContent).toContain(later.content)
  })

  it('删除要再次确认，失败后停在原日期', async () => {
    const remove = vi.spyOn(api, 'moveJournalDay').mockRejectedValue(new Error('磁盘忙'))
    await mount()
    await click('.drop')
    expect(document.querySelector('.choice')?.textContent).toContain(day)
    expect(remove).not.toHaveBeenCalled()
    await click('.choice .cancel')
    expect(remove).not.toHaveBeenCalled()
    await click('.drop')
    await click('.choice .drop')
    await vi.waitFor(() => expect(document.body.textContent).toContain('磁盘忙'))
    expect(store.activeDay).toBe(day)
    expect(textarea().value).toBe('原文')
    expect(remove).toHaveBeenCalledWith(day, saved.updated_at)
  })

  it('移入回收站后可立即撤销，期间新写的草稿和恢复的版本分别保留', async () => {
    vi.spyOn(api, 'moveJournalDay').mockResolvedValue(moved)
    const restore = vi.spyOn(api, 'restoreJournal').mockResolvedValue(saved)
    await mount()
    await click('.drop')
    expect(document.querySelector('.choice')?.textContent).toContain('移入回收站')
    await click('.choice .drop')
    await vi.waitFor(() => expect(document.querySelector('.moved a')?.getAttribute('href')).toContain('/trash?journal=33'))
    await input('删除后重新起草')
    await click('.moved button')
    await vi.waitFor(() => expect(store.activeEntry?.content).toBe(saved.content))
    expect(restore).toHaveBeenCalledWith(33, undefined)
    expect(store.changedElsewhere).toBe(true)
    expect(textarea().value).toBe('删除后重新起草')
    await vi.waitFor(() => expect(document.querySelector('.moved')).toBeNull())
  })

  it('导出沿用搜索词，选择月份会复核实际篇数，没有匹配时禁止下载空文件', async () => {
    vi.spyOn(search, 'searchLocal').mockResolvedValue([])
    store.historyQuery = ' 议程 '
    const summary = vi.spyOn(api, 'journalRange')
      .mockResolvedValueOnce({ count: 0, first: null, last: null })
      .mockResolvedValue({ count: 2, first: day, last: nextDay })
    const download = vi.spyOn(api, 'exportJournal').mockResolvedValue()
    await mount()
    await click('.export-btn')
    await vi.waitFor(() => expect(document.querySelector('dialog')?.textContent).toContain('没有符合条件'))
    expect(document.querySelector<HTMLButtonElement>('dialog .submit')?.disabled).toBe(true)
    await click('dialog .shortcuts button:nth-child(2)')
    await vi.waitFor(() => expect(document.querySelector('dialog .count')?.textContent).toContain('2 篇'))
    const filters = { start: '2026-09-01', end: '2026-09-30', query: '议程' }
    expect(summary).toHaveBeenLastCalledWith(filters, expect.anything())
    await click('dialog .submit')
    await vi.waitFor(() => expect(download).toHaveBeenCalledWith(filters, '知时日记-' + day + '至' + nextDay + '.md'))
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('保存时继续写入的新文字仍属于同一天，晚到的响应不覆盖另一天', async () => {
    let complete!: (row: api.JournalEntry) => void
    const put = vi.spyOn(api, 'upsertJournalDay').mockImplementation(() => new Promise(resolve => { complete = resolve }))
    await store.openDay(day)
    store.edit('提交', null)
    const result = store.save(day, '提交', null)
    await vi.waitFor(() => expect(put).toHaveBeenCalled())
    store.edit('继续补写', 'calm')
    await store.openDay(nextDay)
    complete({ ...later, content: '提交' })
    await result
    await store.flushDraft()
    expect(store.activeDay).toBe(nextDay)
    expect(store.activeEntry).toBeNull()
    expect(store.drafts[day]).toMatchObject({ content: '继续补写', mood: 'calm', base_updated_at: later.updated_at })
    expect(api.writeJournalDraft).toHaveBeenLastCalledWith(day, store.drafts[day])
  })

  it('跨日期异步读取只应用最后的选择，读取失败不会提供空白编辑器', async () => {
    let complete!: (row: api.JournalEntry) => void
    vi.mocked(api.getJournalDay).mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const slow = store.openDay(day)
    await store.openDay(nextDay)
    complete(saved)
    await slow
    expect(store.activeDay).toBe(nextDay)
    expect(store.activeEntry).toBeNull()
    vi.mocked(api.getJournalDay).mockRejectedValueOnce(new Error('无法读取'))
    await store.openDay(day)
    expect(store.readError).toBe('无法读取')
    store.edit('意外覆盖', 'tired')
    expect(store.drafts).toEqual({})
  })

  it('写入冲突会读取新版本，手稿和失败状态都还在', async () => {
    await store.openDay(day)
    vi.spyOn(api, 'upsertJournalDay').mockRejectedValue(new HttpError(409, '请核对'))
    vi.mocked(api.getJournalDay).mockResolvedValueOnce(later)
    vi.mocked(api.writeJournalDraft).mockRejectedValueOnce(new Error('写入失败'))
    store.edit('草稿', null)
    expect(await store.save(day, '草稿', null)).toBe(false)
    expect(store.draftStatus[day]).toBe('failed')
    expect(store.draft?.content).toBe('草稿')
    expect(store.activeEntry).toEqual(later)
    expect(store.changedElsewhere).toBe(true)
    await store.flushDraft(day)
    expect(store.draftStatus[day]).toBeUndefined()
  })
})

describe('搜索全部日记和草稿', () => {
  const old = '2024-04-10'
  const hit: search.SearchHit = { id: 9, title: old, day: old, excerpt: '…开题答辩安排在周五' }
  const filter = () => document.querySelector<HTMLInputElement>('.search')!
  const rows = () => [...document.querySelectorAll<HTMLButtonElement>('.jv-item')]
  const result = (items: search.SearchHit[], total = items.length): search.SearchGroup[] =>
    [{ kind: 'journal', total, items }]
  function typeQuery(q: string) {
    filter().value = q
    filter().dispatchEvent(new Event('input'))
  }

  it('直接打开旧日期时目录跟随，翻页失败重试仍以首批末日为界，并保留原文', async () => {
    const recent = Array.from({ length: 31 }, (_, index) => ({
      ...saved, date: '2026-08-' + String(31 - index).padStart(2, '0'),
    }))
    const full = { ...saved, date: old, content: '长记录'.repeat(90) }
    const list = vi.mocked(api.listJournal)
      .mockResolvedValueOnce(recent)
      .mockRejectedValueOnce(new Error('读取失败'))
      .mockResolvedValueOnce([recent[30], { ...full, content: '长记录' }])
    vi.mocked(api.getJournalDay).mockResolvedValue(full)
    await mount('/journal?date=' + old)
    const selected = () => document.querySelector('.jv-item[aria-current="date"]')
    expect(selected()?.textContent).toContain(old)
    expect(rows()).toHaveLength(31)
    await click('.more')
    await vi.waitFor(() => expect(document.querySelector('.retry')).toBeTruthy())
    expect(rows()).toHaveLength(31)
    await click('.retry')
    await vi.waitFor(() => expect(rows()).toHaveLength(32))
    expect(list.mock.calls).toEqual([[31, undefined], [31, '2026-08-02'], [31, '2026-08-02']])
    expect(selected()?.textContent).toContain(old)
    expect(textarea().value).toBe(full.content)
    expect(document.querySelector('.more')).toBeNull()
  })

  it('从未加载的日期打开正文，只在点击定位时选中原文，重进日记本保留筛选', async () => {
    const long = '前文。'.repeat(75) + '开题答辩安排在周五'
    vi.mocked(api.getJournalDay).mockImplementation(async d => d === old ? { ...saved, date: old, content: long } : saved)
    const find = vi.spyOn(search, 'searchLocal').mockResolvedValue(result([hit]))
    await mount()
    typeQuery('  开题答辩 ')
    await vi.waitFor(() => expect(rows()[0]?.querySelector('mark')?.textContent).toBe('开题答辩'))
    expect(find).toHaveBeenCalledWith({ query: '开题答辩', scope: 'journal', limit: 30, offset: 0 }, expect.anything())
    filter().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true }))
    expect(store.activeDay).toBe(day)
    await click('.jv-item')
    await vi.waitFor(() => expect(textarea()?.value).toBe(long))
    expect(textarea().selectionStart).toBe(textarea().selectionEnd)
    await click('.locate')
    expect(long.slice(textarea().selectionStart, textarea().selectionEnd)).toBe('开题答辩')
    app!.unmount()
    await mount()
    expect(filter().value.trim()).toBe('开题答辩')
    expect(textarea().value).toBe(long)
    expect(store.draft).toBeUndefined()
    expect(api.listJournal).toHaveBeenCalledTimes(1)
  })

  it('已保存内容和新草稿同日同条，可查看命中的原文，保留编辑中的草稿', async () => {
    const find = vi.spyOn(search, 'searchLocal').mockResolvedValue(result([
      { id: 2, title: day, day, excerpt: saved.content },
    ]))
    vi.mocked(api.listJournalDrafts).mockResolvedValue([
      { date: day, content: '新稿', base_updated_at: saved.updated_at, mood: null },
      { date: old, content: '独立草稿里的原文', base_updated_at: null, mood: null },
    ])
    const router = await mount('/journal?date=' + day)
    typeQuery('原文')
    await nextTick()
    await vi.waitFor(() => expect(rows()).toHaveLength(2))
    expect(rows()[0].textContent).toContain('已保存版')
    expect(rows()[1].textContent).toContain('草稿')
    expect(textarea().value).toBe('新稿')
    expect(document.querySelector('details')?.open).toBe(true)
    expect(document.querySelector('details p mark')?.textContent).toBe('原文')
    await input('原文修改后')
    expect(rows()).toHaveLength(2)
    expect(rows()[0].textContent).toContain('草稿')
    expect(document.querySelector('details')).toBeNull()
    expect(find).toHaveBeenCalledTimes(1)
    await router.push('/journal?date=' + old)
    await vi.waitFor(() => expect(textarea()?.value).toBe('独立草稿里的原文'))
    expect(store.drafts[day].content).toBe('原文修改后')
    expect(router.currentRoute.value.fullPath).not.toContain('原文')
  })

  it('输入后立即回车打开首个匹配，定位下一处只改变选区', async () => {
    vi.mocked(api.getJournalDay).mockImplementation(async d => d === old
      ? { ...saved, date: old, content: '首次答辩记录，再次答辩。' } : saved)
    vi.spyOn(search, 'searchLocal').mockResolvedValue(result([hit]))
    await mount()
    filter().focus()
    typeQuery('答辩')
    filter().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await vi.waitFor(() => expect(textarea()?.value).toContain('首次答辩'))
    await click('.locate')
    expect(textarea().selectionStart).toBe(2)
    await click('.locate')
    expect(textarea().selectionStart).toBe(9)
    await click('.locate')
    expect(textarea().selectionStart).toBe(2)
    expect(store.draft).toBeUndefined()
    expect(api.writeJournalDraft).not.toHaveBeenCalled()
  })

  it('翻页失败保留已有匹配，重试从原位置追加，清空还原普通日记本', async () => {
    const find = vi.spyOn(search, 'searchLocal')
      .mockResolvedValueOnce(result([{ id: 1, title: day, day }], 2))
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(result([hit], 2))
    await mount()
    typeQuery('答辩')
    await vi.waitFor(() => expect(document.querySelector('.more')).toBeTruthy())
    await click('.more')
    await vi.waitFor(() => expect(document.querySelector('.retry')).toBeTruthy())
    expect(rows()).toHaveLength(1)
    await click('.retry')
    await vi.waitFor(() => expect(rows()).toHaveLength(2))
    expect(find.mock.calls.map(([body]) => body.offset)).toEqual([0, 1, 1])
    expect(document.querySelector('.more')).toBeNull()
    app!.unmount()
    await mount()
    expect(rows()).toHaveLength(2)
    filter().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await nextTick()
    expect(filter().value).toBe('')
    expect(rows()[0].textContent).toContain('原文')
  })

  it('后发的搜索先完成时忽略过期结果，删除后重新查询', async () => {
    let finish!: (hits: search.SearchGroup[]) => void
    const find = vi.spyOn(search, 'searchLocal')
      .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValueOnce(result([{ id: 2, title: day, day, excerpt: '原文' }]))
      .mockResolvedValueOnce(result([]))
    vi.spyOn(api, 'moveJournalDay').mockResolvedValue(moved)
    await mount()
    typeQuery('前一次')
    await vi.waitFor(() => expect(find).toHaveBeenCalledTimes(1))
    typeQuery('原文')
    await vi.waitFor(() => expect(rows()[0]?.querySelector('mark')).toBeTruthy())
    expect(find.mock.calls[0][1].aborted).toBe(true)
    finish(result([hit]))
    await nextTick()
    expect(rows()[0].textContent).toContain(day)
    await click('.ed-foot .drop')
    await click('.choice .drop')
    await vi.waitFor(() => expect(document.body.textContent).toContain('没有匹配的日记'))
    expect(find).toHaveBeenCalledTimes(3)
    await click('.jv-state .retry')
    expect(filter().value).toBe('')
  })
})
