// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { createApp, h, nextTick, ref, type App } from 'vue'
import * as api from '../../api/search'
import * as chat from '../../api/ai'
import { registerFocusFormControl } from '../../composables/hotkeyPorts'
import { useJournalStore } from '../../stores/journal'
import { useHelpStore } from '../../stores/help'
import { useLibraryStore } from '../../stores/library'
import { hitTarget, matchingLinks, pageLinks } from '../../utils/searchTargets'
import { parseCalendarTarget } from '../../api/calendarTarget'
import QuickSearch from './QuickSearch.vue'
import ShortcutsOverlay from './ShortcutsOverlay.vue'

const open = ref(true)
const keys = ref(false)
const dialog = () => document.querySelector<HTMLDialogElement>('.quick-search')!
const field = () => dialog().querySelector<HTMLInputElement>('input')!
const selected = () => dialog().querySelector('[aria-selected=true]')!
const results = () => [...dialog().querySelectorAll<HTMLElement>('[role=option]')]
const getButton = (text: string) => [...dialog().querySelectorAll('button')].find(b => b.textContent?.trim() === text)!
const item = { id: 61, title: '开题答辩', day: '2025-08-05', clock: '09:30' }
let app: App
let router: Router
function key(key: string, options: KeyboardEventInit = {}) {
  field().dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...options }))
}
async function input(value: string) {
  field().value = value
  field().dispatchEvent(new Event('input'))
  await nextTick()
}
function group(kind: api.SearchKind, items = [item], total = items.length): api.SearchGroup {
  return { kind, total, items }
}

beforeEach(async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const routes = [
    ['/', 'today', '今日'], ['/calendar', 'calendar', '日历'], ['/board', 'board', '看板'],
    ['/journal', 'journal', '日记'], ['/library', 'library', '资料库'], ['/settings', 'settings', '设置'],
  ].map(([path, name, title]) => ({ path, name, meta: { title, group: 'main' }, component: { render: () => null } }))
  router = createRouter({ history: createMemoryHistory(), routes: [
    ...routes, { path: '/chat', redirect: to => ({ path: '/', query: to.query }) },
  ] })
  await router.push('/')
  document.body.innerHTML = '<div id="app"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(api, 'searchLocal').mockResolvedValue([])
  open.value = true
  keys.value = false
  app = createApp({
    render: () => [
      h(QuickSearch, {
        open: open.value, onClose: () => { open.value = false },
        onShortcuts: () => { keys.value = true },
      }),
      h(ShortcutsOverlay, { open: keys.value, onClose: () => { keys.value = false } }),
    ],
  })
  app.use(pinia).use(router).mount('#app')
  await nextTick()
  await nextTick()
})

afterEach(() => {
  app.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('全局搜索', () => {
  it('指定资料范围后，Ctrl+Enter 将正文查询交给资料库，搜索词不出现在路由中', async () => {
    getButton('资料').click()
    await input('阶段总结与补充材料')
    key('Enter', { ctrlKey:true, isComposing:true })
    expect(useLibraryStore().incoming).toBeNull()
    key('Enter', { ctrlKey:true })
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/library'))
    expect(useLibraryStore().incoming).toEqual({ term:'阶段总结与补充材料' })
    expect(open.value).toBe(false)
  })

  it('同一会话的多条消息按编号分页，先阅览再继续会话，路由不记录搜索词', async () => {
    vi.spyOn(chat, 'conversationContext').mockResolvedValue({
      title: '研究讨论', has_older: false, has_newer: false,
      messages: [{ id: 31, text: '开题日期', role: 'user', attachments: [], created_at: '2026-09-09T11:00:00' }],
    })
    const hits = Array.from({ length: 33 }, (_, i) =>
      ({ ...item, id: 12, title: '研究讨论', message_id: i + 1, excerpt: '开题日期' + (i + 1) }))
    vi.mocked(api.searchLocal).mockImplementation(async ({ offset = 0, limit }) => [
      group('chat', hits.slice(offset, offset + limit!), hits.length),
    ])
    getButton('对话').click()
    await input('开题日期')
    await vi.waitFor(() => expect(results()).toHaveLength(30))
    getButton('查看更多结果').click()
    await vi.waitFor(() => expect(results()).toHaveLength(33))
    expect(selected().textContent).toContain('开题日期31')
    key('Enter')
    await vi.waitFor(() => expect(document.querySelector('.conversation-reader article')).toBeTruthy())
    expect(chat.conversationContext).toHaveBeenCalledWith(12, 31, 'around', expect.anything())
    expect(router.currentRoute.value.fullPath).toBe('/')
    document.querySelector<HTMLButtonElement>('.conversation-reader .back')!.click()
    await nextTick()
    expect(open.value).toBe(true)
    expect(selected().textContent).toContain('开题日期31')
    key('Enter')
    await vi.waitFor(() => expect(document.querySelector('.conversation-reader .primary')).toBeTruthy())
    document.querySelector<HTMLButtonElement>('.conversation-reader .primary')!.click()
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/?conversation=12'))
    expect(open.value).toBe(false)
  })
  it('本机无匹配时可以带着关键词查看内置教程，不写入地址栏', async () => {
    await input('看到提醒')
    await vi.waitFor(() => expect(getButton('在使用教程中查找')).toBeTruthy())
    getButton('在使用教程中查找').click()
    await nextTick()
    expect(open.value).toBe(false)
    expect(useHelpStore().guideQuery).toBe('看到提醒')
    expect(useHelpStore().guideOpen).toBe(true)
    expect(router.currentRoute.value.fullPath).toBe('/')
  })
  it.each([['补记时间', 'add'], ['计时记录', 'list'], ['补记专注', 'add']])('%s 在原页面打开计时窗口', async (word, target) => {
    const history = vi.fn()
    const detach = registerFocusFormControl({ expand: vi.fn(), collapse: vi.fn(), history })
    try {
      await input(word)
      key('Enter')
      await vi.waitFor(() => expect(history).toHaveBeenCalledWith(target))
      expect(dialog().open).toBe(false)
      expect(router.currentRoute.value.fullPath).toBe('/')
    } finally { detach() }
  })
  it('未输入时仅列页面，方向键循环选择，输入别名直接跳转到设置分区', async () => {
    expect(dialog().open).toBe(true)
    expect(document.activeElement).toBe(field())
    expect(api.searchLocal).not.toHaveBeenCalled()
    expect(results()).toHaveLength(6)
    key('ArrowUp')
    await nextTick()
    expect(selected().textContent).toContain('设置')
    expect(field().getAttribute('aria-activedescendant')).toBe(selected().id)
    await input('主题')
    expect(selected().textContent).toContain('外观与 AI 助手')
    key('Enter', { isComposing: true })
    expect(open.value).toBe(true)
    key('Enter')
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/settings?section=assistant'))
    expect(dialog().open).toBe(false)
    expect(matchingLinks(pageLinks(router.options.routes), 'api')[0].title).toBe('AI 模型')
    for (const term of ['备份', '换机', '数据目录', 'zip']) {
      expect(matchingLinks(pageLinks(router.options.routes), term)[0].target).toBe('/settings?section=backup')
    }
  })

  it('回车先于防抖也能打开当前搜索结果，不在 URL 传递词条', async () => {
    vi.mocked(api.searchLocal).mockResolvedValue([group('journal')])
    await input('开题答辩')
    key('Enter')
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/journal?date=2025-08-05'))
    const store = useJournalStore()
    expect(store.historyQuery).toBe('开题答辩')
    store.historyQuery = ''
  })

  it('在各组之间移动，输入特殊符号仅显示文本，点击跳到对应日程', async () => {
    vi.mocked(api.searchLocal).mockResolvedValue([
      { kind: 'task', total: 1, items: [{ ...item, excerpt: '清单 <i>100%_</i>', field: '子任务' }] },
      group('event'),
    ])
    await input('<i>')
    await vi.waitFor(() => expect(results()).toHaveLength(2))
    expect(selected().querySelector('mark')?.textContent).toBe('<i>')
    expect(selected().querySelector('i')).toBeNull()
    expect(selected().textContent).toContain('2025-08-05 09:30')
    key('ArrowDown')
    await nextTick()
    expect(selected()).toBe(results()[1])
    results()[1].click()
    await vi.waitFor(() => expect(parseCalendarTarget(router.currentRoute.value.fullPath)).toEqual({
      date: '2025-08-05', eventId: 61,
    }))
  })

  it('展开一个来源后继续翻页，重新打开仍选中原记录，切换筛选不沿用旧页', async () => {
    const rows = Array.from({ length: 43 }, (_, i) => ({ ...item, id: i + 1, title: '材料' + i }))
    vi.mocked(api.searchLocal).mockImplementation(async ({ offset = 0, limit, scope }) =>
      scope === 'event' ? [] : [group('task', rows.slice(offset, offset + limit!), rows.length)])
    await input('材料')
    await vi.waitFor(() => expect(results()).toHaveLength(5))
    expect(results()[4].textContent).toContain('查看全部 43 条任务')
    results()[4].click()
    await vi.waitFor(() => expect(results()).toHaveLength(30))
    expect(document.activeElement).toBe(field())
    getButton('查看更多结果').click()
    await vi.waitFor(() => expect(results()).toHaveLength(43))
    expect(selected().textContent).toContain('材料30')
    key('Escape')
    await nextTick()
    expect(dialog().open).toBe(false)
    open.value = true
    await vi.waitFor(() => expect(selected()?.textContent).toContain('材料30'))
    expect(field().value).toBe('材料')
    expect(field().selectionEnd).toBe(2)
    getButton('日程').click()
    await vi.waitFor(() => expect(dialog().innerText ?? dialog().textContent).toContain('没有匹配的日程'))
    expect(results()).toHaveLength(0)
    expect(api.searchLocal).toHaveBeenLastCalledWith(
      { query: '材料', scope: 'event', limit: 30, offset: 0 }, expect.anything(),
    )
  })

  it('失败可重试，快捷键面板与搜索面板互斥', async () => {
    vi.mocked(api.searchLocal).mockRejectedValueOnce(new Error('offline')).mockResolvedValue([group('task')])
    await input('开题')
    await vi.waitFor(() => expect(getButton('重试')).toBeTruthy())
    getButton('重试').click()
    await vi.waitFor(() => expect(selected()?.textContent).toContain('开题答辩'))
    getButton('键盘快捷键').click()
    await nextTick()
    expect(document.querySelectorAll('dialog[open]')).toHaveLength(1)
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Ctrl+K')
  })

  it('记录链接只使用 ID 和日期', () => {
    expect(hitTarget('task', item)).toBe('/board?task=61')
    expect(hitTarget('event', item)).toBe('/calendar?date=2025-08-05&event=61')
    expect(hitTarget('journal', item)).toBe('/journal?date=2025-08-05')
    expect(hitTarget('project', item)).toBe('/research?project=61')
    expect(hitTarget('file', item)).toBe('/library?item=61')
    expect(hitTarget('chat', item)).toBe('/chat?conversation=61')
    expect(hitTarget('habit', item)).toBe('/habits?habit=61')
    expect(hitTarget('goal', item)).toBe('/goals?goal=61')
    expect(hitTarget('ledger', item)).toBe('/ledger?entry=61')
    expect(hitTarget('bill', item)).toBe('/ledger?bill=61')
    expect(hitTarget('report', item)).toBe('/reports?report=61')
  })
})
