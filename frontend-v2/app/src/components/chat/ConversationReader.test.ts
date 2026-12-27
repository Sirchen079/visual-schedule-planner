// @vitest-environment jsdom
import { createApp, nextTick, type App } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../api/ai'
import ConversationReader from './ConversationReader.vue'

const item = (id: number, text = '这是上下文') => ({
  id, text, created_at: '2026-12-25T10:00:00', role: 'assistant' as const, attachments: [] as string[],
})
const base = {
  title: '访谈记录', messages: [item(8), item(9, '确认**下一步**安排，下一步安排'), item(10)],
  has_older: true, has_newer: true,
}
let app: App
let marks: Map<string, Set<Range>>
let close: ReturnType<typeof vi.fn>, resume: ReturnType<typeof vi.fn>
const dialog = () => document.querySelector<HTMLDialogElement>('.conversation-reader')!
const articles = () => Array.from(dialog().querySelectorAll('article'))
const selected = () => dialog().querySelector('article[data-target=true]')!
function button(name: string) {
  return Array.from(dialog().querySelectorAll('button')).find(b =>
    b.getAttribute('aria-label') === name || b.textContent?.trim() === name)!
}
function mark() {
  return [...marks.get('conversation-current') ?? []][0]
}
async function mount(term = '下一步安排') {
  app = createApp(ConversationReader, { cid: 12, mid: 9, term, onClose: close, onResume: resume })
  app.mount('#app')
  await nextTick()
  await nextTick()
  await nextTick()
}
beforeEach(() => {
  document.body.innerHTML = '<div id="app"></div>'
  marks = new Map()
  vi.stubGlobal('CSS', { highlights: marks })
  vi.stubGlobal('Highlight', class extends Set<Range> {
    constructor(...ranges: Range[]) { super(ranges) }
  })
  Object.assign(Range.prototype, { getBoundingClientRect: () => ({ top: 103 }) })
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(api, 'conversationContext').mockResolvedValue(base)
  vi.spyOn(api, 'exportConversation').mockResolvedValue()
  close = vi.fn()
  resume = vi.fn()
})
afterEach(() => {
  app.unmount()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('历史消息阅读', () => {
  it('只标记命中的消息，跨粗体定位多处并循环，切换原文重新计算', async () => {
    await mount()
    expect(api.conversationContext).toHaveBeenCalledWith(12, 9, 'around', expect.any(AbortSignal))
    expect(selected().querySelector('strong + time')?.textContent).toBe('2026-12-25 10:00')
    expect(mark()?.toString()).toBe('下一步安排')
    expect(marks.get('conversation-found')?.size).toBe(2)
    const first = mark()
    button('本条下一处').click()
    await nextTick()
    expect(mark()).not.toBe(first)
    button('本条下一处').click()
    expect(mark()).toBe(first)
    button('看原文').click()
    await nextTick()
    await nextTick()
    expect(selected().textContent).toContain('**下一步**')
    expect(marks.get('conversation-found')?.size).toBe(1)
  })

  it('直接搜索标记时自动打开原文，撤销阅读不触发继续会话', async () => {
    await mount('**下一步**')
    expect(mark().toString()).toBe('**下一步**')
    expect(button('看排版')).toBeTruthy()
    dialog().dispatchEvent(new Event('cancel'))
    expect(close).toHaveBeenCalledOnce()
    expect(resume).not.toHaveBeenCalled()
  })

  it('插话顺序与消息编号不同时仍按最小、最大编号向两边翻页，锚点不动', async () => {
    vi.mocked(api.conversationContext)
      .mockResolvedValueOnce({ ...base, messages: [item(9, '下一步安排'), item(8), item(11), item(10)] })
      .mockResolvedValueOnce({ ...base, messages: [item(7)], has_older: false })
      .mockResolvedValueOnce({ ...base, messages: [item(12)], has_newer: false })
    await mount()
    const anchor = selected()
    button('查看更早的消息').click()
    await vi.waitFor(() => expect(articles()).toHaveLength(5))
    button('查看后续消息').click()
    await vi.waitFor(() => expect(articles()).toHaveLength(6))
    expect(vi.mocked(api.conversationContext).mock.calls.map(row => row.slice(1, 3))).toEqual([
      [9, 'around'], [8, 'before'], [11, 'after'],
    ])
    expect(selected()).toBe(anchor)
    expect(button('查看后续消息')).toBeUndefined()
    expect(button('查看更早的消息')).toBeUndefined()
    button('继续此会话').click()
    expect(resume).toHaveBeenCalledOnce()
  })

  it('点击下载按会话导出，复制只写入对应消息的完整原文', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    await mount()
    selected().querySelector<HTMLButtonElement>('.message-copy')!.click()
    await nextTick()
    expect(writeText).toHaveBeenCalledWith(base.messages[1].text)
    button('导出 Markdown').click()
    await nextTick()
    expect(api.exportConversation).toHaveBeenCalledWith(12, base.title)
  })

  it('定位并复制问题卡里的回答，只有问答的消息不显示空白提示', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const question_text = '问题：哪天开会？\n回答：下周三；考虑上午十点'
    vi.mocked(api.conversationContext).mockResolvedValueOnce({
      ...base, messages: [{ ...item(9, ''), question_text }],
    })
    await mount('上午十点')
    expect(mark()?.toString()).toBe('上午十点')
    expect(selected().textContent).not.toContain('没有正文')
    selected().querySelector<HTMLButtonElement>('.message-copy')!.click()
    expect(writeText).toHaveBeenCalledWith(question_text)
  })

  it('消息读取失败后允许重试，附件名可以单独命中', async () => {
    vi.mocked(api.conversationContext)
      .mockRejectedValueOnce(new Error('暂时无法读取'))
      .mockResolvedValueOnce({ ...base, messages: [{ ...item(9, ''), attachments: ['收据 100%_.pdf'] }] })
    await mount('100%_')
    expect(dialog().textContent).toContain('暂时无法读取')
    button('重试').click()
    await vi.waitFor(() => expect(mark()?.toString()).toBe('100%_'))
    expect(selected().querySelector('.file')?.textContent).toBe('收据 100%_.pdf')
    expect(dialog().textContent).not.toContain('暂时无法读取')
  })
})
