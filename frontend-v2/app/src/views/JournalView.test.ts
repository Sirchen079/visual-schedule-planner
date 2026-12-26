// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createApp, nextTick, type App } from 'vue'
import * as api from '../api/journal'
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
let app: App | undefined
let pinia: ReturnType<typeof createPinia>
let store: ReturnType<typeof useJournalStore>
function textarea() { return document.querySelector<HTMLTextAreaElement>('.ed-text')! }
async function mount() {
  app = createApp(JournalView)
  app.use(pinia)
  app.mount('#root')
  await vi.waitFor(() => expect(textarea()).toBeTruthy())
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
    const remove = vi.spyOn(api, 'deleteJournalDay').mockRejectedValue(new Error('磁盘忙'))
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
