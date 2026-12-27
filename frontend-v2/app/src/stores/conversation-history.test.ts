import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useConversationStore } from './conversation'
import { useRunStore } from './run'
import type { ConversationState } from '../api/sessions'
import type { ConversationMessage } from '../api/ai'

const message = (id: number, text = '条目 ' + id): ConversationMessage => ({
  id, role: id % 2 ? 'user' : 'assistant', display: { text, run_id: 'run-' + Math.ceil(id / 2) },
  created_at: '2026-09-15T11:00:00',
})
const page = (start: number, count = 40) => Array.from({ length: count }, (_, i) => message(start + i))
const state = (id = 1, count = 90): ConversationState => ({
  conversation_id: id, title: '会话 ' + id, active_run_id: null, latest_run_id: 'run-' + Math.ceil(count / 2),
  status: 'completed', message_count: count, working_rounds: 1, archive_count: 0, approvals: [],
  model: '', summary: '', questions: [], plan: null, can_resume: false, context_window: null,
})
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
}
function deferred() {
  let resolve!: (r: Response) => void
  const promise = new Promise<Response>(r => { resolve = r })
  return { resolve, promise }
}
beforeEach(() => setActivePinia(createPinia()))
afterEach(() => {
  vi.unstubAllGlobals()
  useRunStore().reset(null)
})

describe('会话历史分页和草稿归属', () => {
  it('恢复窗口只读取一页，轮询不重读正文，重命名同步不影响已展开的消息', async () => {
    const conv = useConversationStore()
    const snap = state()
    const request = vi.fn(async (url: string) => {
      if (url === '/ai/workspaces/main') return json({ revision: 9, state: {
        active_id: 1, drafts: { 1: { text: '第一版', attachments: [] } },
      } })
      if (url.endsWith('/state')) return json(snap)
      if (url.endsWith('/folders')) return json([])
      if (url.endsWith('?limit=40')) return json(page(snap.message_count - 39))
      if (url.endsWith('&before=51')) return json(page(11))
      if (url.endsWith('&before=11')) return json(page(1, 10))
      throw new Error(url)
    })
    vi.stubGlobal('fetch', request)
    await conv.initialize()
    expect(conv.error).toBeNull()
    expect(conv.activeId).toBe(1)
    expect(conv.messages).toHaveLength(40)
    expect(conv.draftText).toBe('第一版')
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      '/ai/workspaces/main', '/ai/conversations/1/state', '/ai/conversations/1?limit=40', '/ai/conversations/1/folders',
    ])
    expect(await conv.earlier()).toBe(true)
    expect(conv.hasEarlier).toBe(true)
    snap.title = '改过名'
    await conv.syncState()
    await conv.syncState()
    expect(conv.activeTitle).toBe('改过名')
    expect(conv.messages).toHaveLength(80)
    expect(request.mock.calls.filter(([url]) => url.endsWith('?limit=40'))).toHaveLength(1)
    snap.message_count += 2
    snap.latest_run_id = 'run-46'
    await conv.syncState()
    expect(conv.messages).toEqual(page(11, 82))
    expect(await conv.earlier()).toBe(true)
    expect(conv.messages).toEqual(page(1, 92))
    expect(conv.hasEarlier).toBe(false)
    expect(await conv.earlier()).toBe(false)
    expect(conv.draftText).toBe('第一版')
  })

  it('附件目录尚未返回时，原会话与草稿仍配对，写入的最后一个字不会串到新会话', async () => {
    const folders = deferred()
    const writes: any[] = []
    const req = vi.fn(async (url: string, opts?: RequestInit) => {
      if (url.endsWith('/state')) return json(state(2, 1))
      if (url.endsWith('/folders')) return folders.promise
      if (url.endsWith('?limit=40')) return json([message(20)])
      if (opts?.method === 'PUT') {
        writes.push(JSON.parse(String(opts.body)))
        return json({ revision: 3 })
      }
      throw new Error(url)
    })
    vi.stubGlobal('fetch', req)
    const conv = useConversationStore()
    conv.activeId = 1
    conv.initialized = true
    conv.messages = [message(1)]
    conv.draftText = '原稿'
    conv.draftAttachments = [{ id: 4, name: '原稿.pdf' }]
    conv.drafts[2] = { text: '第二段', attachments: [{ id: 8, name: 'B.txt' }] }
    const switching = conv.select(2)
    await vi.waitFor(() => expect(req.mock.calls.some(([url]) => url.endsWith('/folders'))).toBe(true))
    expect(conv.activeId).toBe(1)
    expect(conv.messages[0].id).toBe(1)
    conv.draftText += '！'
    conv.saveDraft(true)
    folders.resolve(json({ detail: '目录离线' }, 503))
    await switching
    expect(conv.folders).toEqual([])
    expect(conv.activeId).toBe(2)
    expect(conv.messages[0].id).toBe(20)
    expect(conv.attachmentIds).toEqual([8])
    expect(conv.drafts[1].text).toBe('原稿！')
    expect(conv.draftText).toBe('第二段')
    expect(writes).toHaveLength(1)
    expect(writes[0].state).toMatchObject({
      active_id: 2, drafts: { 1: { text: '原稿！', attachments: [{ id: 4 }] }, 2: { text: '第二段' } },
    })
  })

  it('同轮插话按最小编号翻页，快速重复点击只读一页', async () => {
    const conv = useConversationStore()
    conv.activeId = 1
    conv.sessionState = state(1, 7)
    conv.messages = [message(5), message(6), message(4), message(7)]
    const response = deferred()
    const fetch = vi.fn(() => response.promise)
    vi.stubGlobal('fetch', fetch)
    const earlier = conv.earlier()
    expect(await conv.earlier()).toBe(false)
    expect(fetch).toHaveBeenCalledOnce()
    expect(fetch).toHaveBeenCalledWith('/ai/conversations/1?limit=40&before=4', expect.anything())
    response.resolve(json(page(1, 3)))
    expect(await earlier).toBe(true)
    expect(conv.messages.map(m => m.id)).toEqual([1, 2, 3, 5, 6, 4, 7])
    expect(conv.hasEarlier).toBe(false)
  })

  it('切到别处后，迟到的上一页或后台状态不再覆盖当前会话', async () => {
    const conv = useConversationStore()
    conv.activeId = 1
    conv.sessionState = state()
    conv.messages = page(51)
    const old = deferred(), status = deferred()
    vi.stubGlobal('fetch', vi.fn((url: string) => url.endsWith('/state') ? status.promise : old.promise))
    const loading = conv.earlier()
    const syncing = conv.syncState()
    conv.startNew()
    old.resolve(json(page(11)))
    status.resolve(json(state(1, 92)))
    expect(await loading).toBe(false)
    await syncing
    expect(conv.messages).toEqual([])
    expect(conv.sessionState).toBeNull()
    expect(conv.error).toBeNull()
    expect(conv.loadingEarlier).toBe(false)
  })

  it('后台更新覆盖尾部，新增超过一页时不把两段不连续的消息拼在一起', () => {
    const conv = useConversationStore()
    conv.messages = page(11, 80)
    conv.applyLatest([...page(51, 39), message(90, '流式更新')])
    expect(conv.messages).toHaveLength(80)
    expect(conv.messages[conv.messages.length - 1].display.text).toBe('流式更新')
    conv.applyLatest(page(140))
    expect(conv.messages).toEqual(page(140))
    conv.applyLatest([])
    expect(conv.messages).toEqual([])
  })

  it('恢复其他窗口的待批准状态，切换时不执行审批或启动模型', async () => {
    const conv = useConversationStore()
    const run = useRunStore()
    conv.initialized = true
    const snap = state(2, 4)
    snap.status = 'awaiting_approval'
    snap.approvals = [{ action_id: 7, tool: 'update_task', status: 'pending', preview: '标题', grant_available: false, args: { title: '更新' } }]
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/state')) return json(snap)
      if (url.endsWith('/folders')) return json([])
      if (url.endsWith('/main')) return json({ revision: 2 })
      return json(page(1, 4))
    })
    vi.stubGlobal('fetch', fetch)
    await conv.select(2)
    expect(run.phase).toBe('awaiting_approval')
    expect(run.pendingApproval?.actionId).toBe(7)
    await conv.sendMessage('新的任务')
    expect(fetch.mock.calls.some(([p]) => /stream|resolve|confirm/.test(p))).toBe(false)
  })
})
