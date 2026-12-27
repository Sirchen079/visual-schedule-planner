// @vitest-environment jsdom
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../api/ai'
import * as search from '../../api/search'
import { useConversationStore } from '../../stores/conversation'
import { useRunStore } from '../../stores/run'
import ConversationList from './ConversationList.vue'

const row = (id: number, title = '开题讨论') => ({
  id, title, updated_at: '2026-12-26T19:11:00', preview: '第 ' + id + ' 次会议',
})
let app: App
let resume: ReturnType<typeof vi.fn>
let close: ReturnType<typeof vi.fn>
const dialog = () => document.querySelector<HTMLDialogElement>('.conversation-list')!
const input = () => dialog().querySelector<HTMLInputElement>('[role=combobox]')!
const items = () => Array.from(dialog().querySelectorAll<HTMLElement>('[role=option]'))
const selected = () => dialog().querySelector<HTMLElement>('[aria-selected=true]')!
const button = (name: string) => Array.from(dialog().querySelectorAll('button')).find(b =>
  b.getAttribute('aria-label') === name || b.textContent!.trim().startsWith(name))!
const edit = () => dialog().querySelector<HTMLInputElement>('form input')!
async function tick() {
  await nextTick()
  await nextTick()
  await nextTick()
}
async function type(text: string, el = input()) {
  el.value = text
  el.dispatchEvent(new Event('input'))
  await tick()
}
async function key(key: string, isComposing = false) {
  input().dispatchEvent(new KeyboardEvent('keydown', { key, isComposing, cancelable: true, bubbles: true }))
  await tick()
}
async function mount(currentOnly = false) {
  app = createApp(ConversationList, { currentOnly, onClose: close, onResume: resume })
  app.mount('#app')
  await tick()
}
beforeEach(() => {
  document.body.innerHTML = '<div id="app"></div>'
  setActivePinia(createPinia())
  useConversationStore().activeId = 2
  resume = vi.fn()
  close = vi.fn()
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  HTMLElement.prototype.scrollIntoView = vi.fn()
  vi.spyOn(api, 'listConversations').mockResolvedValue([row(2), row(7)])
  vi.spyOn(api, 'renameConversation').mockImplementation(async (id, title) => ({ id, title }))
  vi.spyOn(api, 'exportConversation').mockResolvedValue()
  vi.spyOn(search, 'searchLocal').mockResolvedValue([{ kind: 'chat', total: 0, items: [] }])
})
afterEach(() => {
  app.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('会话列表', () => {
  it('用预览区分同名会话，输入法确认不打开，按编号导出和切换', async () => {
    await mount()
    expect(document.activeElement).toBe(input())
    expect(items().map(r => r.querySelector('.preview')!.textContent)).toEqual(['第 2 次会议', '第 7 次会议'])
    await key('ArrowDown')
    await key('Enter', true)
    expect(resume).not.toHaveBeenCalled()
    dialog().querySelectorAll<HTMLButtonElement>('.manage')[1].click()
    await tick()
    button('导出 Markdown').click()
    await tick()
    expect(api.exportConversation).toHaveBeenCalledWith(7, '开题讨论')
    dialog().dispatchEvent(new Event('cancel'))
    await tick()
    expect(close).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(input())
    await key('Enter')
    expect(resume).toHaveBeenCalledWith(7)
  })

  it('加载第二页后 F2 只改选中会话，失败保留输入，保存不重置列表', async () => {
    vi.mocked(api.listConversations).mockResolvedValueOnce(Array.from({ length: 31 }, (_, i) => row(i + 1)))
      .mockResolvedValueOnce([row(31), row(32)])
    await mount()
    expect(items()).toHaveLength(30)
    await key('ArrowUp')
    await key('ArrowDown')
    expect(api.listConversations).toHaveBeenLastCalledWith(30, undefined, expect.any(AbortSignal))
    expect(selected().textContent).toContain('第 31 次会议')
    await key('F2')
    expect(document.activeElement).toBe(edit())
    await type('   ', edit())
    expect(button('保存').disabled).toBe(true)
    await type('  第三十一场  ', edit())
    vi.mocked(api.renameConversation).mockRejectedValueOnce(new Error('改名失败'))
    button('保存').click()
    await tick()
    expect(edit().value).toContain('第三十一场')
    expect(dialog().textContent).toContain('改名失败')
    button('保存').click()
    await tick()
    expect(api.renameConversation).toHaveBeenLastCalledWith(31, '第三十一场')
    expect(selected().textContent).toContain('第三十一场')
    expect(items()).toHaveLength(32)
    expect(api.listConversations).toHaveBeenCalledTimes(2)
    expect(items()[0].textContent).toContain('开题讨论')
  })

  it('新对话和旧会话的附件草稿均只在本窗口筛选', async () => {
    useConversationStore().drafts = {
      new: { text: '开头待改', attachments: [] },
      187: { text: '', attachments: [{ id: 42, name: '记录 100%_.pdf' }] },
    }
    await mount()
    vi.mocked(api.listConversations).mockResolvedValueOnce([row(187)])
    button('草稿').click()
    await tick()
    expect(api.listConversations).toHaveBeenLastCalledWith(0, [187], expect.any(AbortSignal))
    expect(items()).toHaveLength(2)
    await type('100%_')
    expect(items()).toHaveLength(1)
    expect(selected().textContent).toContain('记录 100%_.pdf')
    await key('Enter')
    expect(resume).toHaveBeenCalledWith(187)
    await type('待改')
    await key('Enter')
    expect(resume).toHaveBeenLastCalledWith(null)
    expect(search.searchLocal).not.toHaveBeenCalled()
  })

  it('当前范围只搜当前消息，无结果可保持关键词转搜所有会话', async () => {
    await mount(true)
    expect(api.listConversations).not.toHaveBeenCalled()
    expect(items()).toHaveLength(0)
    await type('下周三')
    await key('Enter')
    expect(search.searchLocal).toHaveBeenCalledWith(expect.objectContaining({
      query: '下周三', conversation_id: 2, scope: 'chat',
    }), expect.any(AbortSignal))
    vi.mocked(search.searchLocal).mockResolvedValueOnce([{ kind: 'chat', total: 1, items: [
      { id: 37, title: '下周三', field: '最近发送', excerpt: '讨论汇报模板' },
    ] }])
    button('搜索全部会话').click()
    await tick()
    await key('Enter')
    expect(search.searchLocal).toHaveBeenLastCalledWith(expect.objectContaining({
      query: '下周三', conversation_id: undefined,
    }), expect.any(AbortSignal))
    expect(selected().textContent).toContain('讨论汇报模板')
    expect(resume).toHaveBeenCalledWith(37)
  })

  it('运行中可查看已有会话，不能新建，Esc 取消改名后再关闭', async () => {
    vi.spyOn(useRunStore(), 'hasLiveStream').mockReturnValue(true)
    await mount()
    expect(button('新建会话').disabled).toBe(true)
    await key('F2')
    await type('放弃', edit())
    dialog().dispatchEvent(new Event('cancel'))
    await tick()
    expect(api.renameConversation).not.toHaveBeenCalled()
    expect(close).not.toHaveBeenCalled()
    await key('Enter')
    expect(resume).toHaveBeenCalledWith(2)
    dialog().dispatchEvent(new Event('cancel'))
    expect(close).toHaveBeenCalledOnce()
  })
})
