import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useConversationStore } from './conversation'
import { useRunStore } from './run'
import { buildTimeline } from '../components/chat/timeline'

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const message = (id: number, text: string, run_id?: string) => ({ id, role: 'user', display: { text, run_id }, created_at:'2026-01-01T10:00:00' })
function pending<T>() { let resolve!: (v:T)=>void; const promise = new Promise<T>(r => {resolve=r}); return { promise, resolve } }
function stream(cid:number) { return new Response([{type:'run_started',run_id:'accepted',conversation_id:cid,v:1},{type:'done',run_id:'accepted',v:1}].map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''), {headers:{'Content-Type':'text/event-stream'}}) }
beforeEach(() => setActivePinia(createPinia()))
afterEach(() => { useRunStore().reset(null); vi.unstubAllGlobals() })

describe('durable sessions and late asynchronous responses', () => {
  it('identifies each attachment and keeps the draft on a stale reference', async () => {
    const conv = useConversationStore()
    conv.draftText = '核对图表'
    conv.draftAttachments = [{id: 7, name: '原始数据.csv'}]
    const send = vi.fn(async (_url: string, _opts: RequestInit) => json({detail: '附件“原始数据.csv”已移除或变更。'}, 422))
    vi.stubGlobal('fetch', send)
    await conv.sendMessage(conv.draftText, {attachmentIds: [7]})
    expect(JSON.parse(String(send.mock.calls[0][1].body))).toMatchObject({
      attachment_ids: [7], attachment_names: {7: '原始数据.csv'},
    })
    expect(useRunStore().error?.message).toContain('已移除')
    expect(conv.attachmentIds).toEqual([7])
    expect(conv.draftText).toBe('核对图表')
  })
  it('sends a board repair request without consuming unsent files', async () => {
    const conv = useConversationStore()
    conv.draftText = '未发送'
    conv.draftAttachments = [{id: 7, name: '数据.csv'}]
    vi.stubGlobal('fetch', vi.fn(async () => stream(3)))
    await conv.sendMessage('请修复黑板')
    expect(conv.sentEchoAttachments).toEqual([])
    expect(conv.attachmentIds).toEqual([7])
    expect(conv.draftText).toBe('未发送')
  })
  it('reuses saved messages while idle and reloads updates from another window', async () => {
    const conv = useConversationStore()
    conv.activeId = 12
    const state = { conversation_id: 12, status: 'completed', latest_run_id: 'abc', active_run_id: null as string | null,
      approvals: [], plan: null, can_resume: false, message_count: 1, archive_count: 0, working_rounds: 1,
      summary: '', model: 'test', context_window: null }
    const fetch = vi.fn(async (url: string) => url.endsWith('/state') ? json(state) : json([message(1, state.status)]))
    vi.stubGlobal('fetch', fetch)
    await conv.syncState()
    await conv.syncState()
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/12?limit=40'))).toHaveLength(1)
    state.active_run_id = state.latest_run_id = 'def'
    state.status = 'running'
    await conv.syncState()
    await conv.syncState()
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/12?limit=40'))).toHaveLength(3)
    state.status = 'completed'
    state.active_run_id = null
    await conv.syncState()
    expect(conv.messages[0].display.text).toBe('completed')
  })

  it('accepts a follow-up while the original response stream is still running', async () => {
    const conv = useConversationStore()
    const run = useRunStore()
    let streamController!: ReadableStreamDefaultController<Uint8Array>
    const response = new ReadableStream<Uint8Array>({ start(controller) { streamController = controller } })
    const push = (event: Record<string, unknown>) => streamController.enqueue(
      new TextEncoder().encode(`data: ${JSON.stringify({ v: 1, ...event })}\n\n`),
    )
    const fetch = vi.fn(async (url: string) => {
      if (url === '/ai/chat/stream') return new Response(response, { headers: { 'Content-Type': 'text/event-stream' } })
      if (url.endsWith('/steer')) return json({ run_id: 'abc' })
      return json([])
    })
    vi.stubGlobal('fetch', fetch)
    const sending = conv.sendMessage('第一条')
    push({ type: 'run_started', run_id: 'abc', conversation_id: 42 })
    await vi.waitFor(() => expect(conv.activeId).toBe(42))
    expect(conv.sending).toBe(false)
    expect(run.hasLiveStream()).toBe(true)
    await conv.sendMessage('补充一句')
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/steer'))).toHaveLength(1)
    const entry = conv.steerEntries[0]
    expect(entry.text).toBe('补充一句')
    push({ type: 'steer_accepted', token: entry.token, message_id: 33, run_id: 'abc' })
    push({ type: 'done', run_id: 'abc' })
    streamController.close()
    await sending
    expect(fetch.mock.calls.filter(([url]) => url === '/ai/chat/stream')).toHaveLength(1)
  })

  it('does not send pending text while the conversation is waiting for approval', async () => {
    const conv = useConversationStore(), run = useRunStore()
    conv.activeId = run.conversationId = 1
    run.phase = 'awaiting_approval'
    conv.draftText = '下一条请求'
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    await conv.sendMessage(conv.draftText)
    expect(conv.draftText).toBe('下一条请求')
    expect(fetch).not.toHaveBeenCalled()
  })
  it('a failed selection retains the old conversation and its draft', async () => {
    const conv = useConversationStore()
    conv.activeId = 1; conv.messages = [message(1,'A原文')]; conv.draftText='A草稿'
    vi.stubGlobal('fetch', vi.fn(async () => json({detail:'暂时离线'},503)))
    await conv.select(2)
    expect(conv.activeId).toBe(1)
    expect(conv.messages[0]?.display.text).toBe('A原文')
    expect(conv.draftText).toBe('A草稿')
    expect(conv.error).toContain('暂时离线')
  })
  it('switches drafts with their own attachments and keeps them after failed send', async () => {
    const conv = useConversationStore()
    conv.activeId=1; conv.draftText='A草稿'; conv.draftAttachments=[{id:7,name:'A.txt'}]
    vi.stubGlobal('fetch',vi.fn(async () => json([])))
    await conv.select(2)
    expect(conv.draftText).toBe(''); expect(conv.draftAttachments).toEqual([])
    conv.draftText='B草稿'
    await conv.select(1)
    expect(conv.draftText).toBe('A草稿'); expect(conv.attachmentIds).toEqual([7])
    vi.stubGlobal('fetch',vi.fn(async () => json({detail:'加载失败'},500)))
    await conv.sendMessage('A草稿',{attachmentIds:[7]})
    expect(conv.draftText).toBe('A草稿'); expect(conv.attachmentIds).toEqual([7])
    expect(useRunStore().sentMessage).toBeNull()
  })
  it('clears the draft only after acceptance and preserves text edited while connecting', async () => {
    const conv = useConversationStore(), accepted = pending<Response>()
    conv.draftText='原始输入'; conv.draftAttachments=[{id:7,name:'原附件'}]
    vi.stubGlobal('fetch',vi.fn((url:string) => url==='/ai/chat/stream' ? accepted.promise : Promise.resolve(json([]))))
    const sending = conv.sendMessage('原始输入',{attachmentIds:[7]})
    expect(conv.draftText).toBe('原始输入'); expect(conv.attachmentIds).toEqual([7])
    conv.draftText='修改后的下一条输入'
    accepted.resolve(stream(9)); await sending
    expect(conv.activeId).toBe(9)
    expect(conv.draftText).toBe('修改后的下一条输入')
    expect(conv.attachmentIds).toEqual([])
  })
  it('late approval cannot resume or mark a different conversation', async () => {
    const run = useRunStore(), response = pending<Response>()
    run.conversationId=1; run.runId='r1'; run.phase='awaiting_approval'
    run.approvalLedger=[{actionId:1,tool:'delete_task',args:{},preview:'A',grantAvailable:false,outcome:null}]
    const fetch = vi.fn(() => response.promise); vi.stubGlobal('fetch',fetch)
    const approving = run.approve(1)
    run.reset(2); run.runId='r2'; run.notice='B仍在当前视图'
    response.resolve(json({ok:true,ready_to_resume:true,resume:'/ai/conversations/1/resume/stream'}))
    await approving
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(run.conversationId).toBe(2); expect(run.notice).toBe('B仍在当前视图')
    expect(run.error).toBeNull()
  })
  it('late rejection does not clear a different conversation plan with the same numeric id', async () => {
    const run=useRunStore(), response=pending<Response>()
    run.conversationId=1; run.planCard={planId:1,title:'A计划',steps:[]}
    vi.stubGlobal('fetch',vi.fn(() => response.promise))
    const rejecting=run.rejectPlan()
    run.reset(2); run.planCard={planId:1,title:'B计划',steps:[]}
    response.resolve(json({ok:true})); await rejecting
    expect(run.planCard?.title).toBe('B计划')
  })
  it('groups consecutive keystrokes, keeping both chat and question drafts in memory', async () => {
    vi.useFakeTimers()
    try {
      const conv = useConversationStore()
      conv.initialized = true
      const write = vi.fn(async (_url: string, init: RequestInit) => json({ ...JSON.parse(String(init.body)), revision: 1 }))
      vi.stubGlobal('fetch', write)
      for (const letter of '计划周末出行') {
        conv.draftText += letter
        conv.saveDraft(true)
        await vi.advanceTimersByTimeAsync(80)
      }
      conv.saveQuestionDraft(4, { when: { selected: [], text: '周六' } })
      expect(conv.drafts.new.text).toBe('计划周末出行')
      expect(conv.questionDrafts[4].when.text).toBe('周六')
      expect(write).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(300)
      expect(write).toHaveBeenCalledOnce()
      const state = JSON.parse(String(write.mock.calls[0][1].body)).state
      expect(state.drafts.new.text).toBe('计划周末出行')
      expect(state.question_drafts[4].when.text).toBe('周六')
      expect(conv.workspaceDirty).toBe(false)
    } finally { vi.useRealTimers() }
  })
  it('flushes the current draft immediately on a switch and cancels the typing timer', async () => {
    vi.useFakeTimers()
    try {
      const conv = useConversationStore()
      conv.initialized = true
      conv.activeId = 3
      const write = vi.fn(async (_url: string, init: RequestInit) => json({ ...JSON.parse(String(init.body)), revision: 1 }))
      vi.stubGlobal('fetch', write)
      conv.draftText = '保留这段输入'
      conv.saveDraft(true)
      conv.startNew()
      expect(write).toHaveBeenCalledOnce()
      const state = JSON.parse(String(write.mock.calls[0][1].body)).state
      expect(state.drafts[3].text).toBe('保留这段输入')
      expect(state.active_id).toBeNull()
      await vi.advanceTimersByTimeAsync(500)
      expect(write).toHaveBeenCalledOnce()
    } finally { vi.useRealTimers() }
  })
  it('serializes workspace saves so a late older write cannot overwrite a newer draft', async () => {
    const conv=useConversationStore(), first=pending<Response>(), bodies:any[]=[]
    conv.initialized=true
    vi.stubGlobal('fetch',vi.fn((_url:string,init:RequestInit) => {
      const body=JSON.parse(String(init.body)); bodies.push(body)
      return bodies.length===1 ? first.promise : Promise.resolve(json({...body,revision:body.revision+1}))
    }))
    conv.draftText='第一版'; conv.saveDraft()
    conv.draftText='第二版'; conv.saveDraft()
    expect(bodies).toHaveLength(1)
    first.resolve(json({...bodies[0],revision:1}))
    await vi.waitFor(()=>expect(conv.savingWorkspace).toBe(false))
    expect(bodies).toHaveLength(2)
    expect(bodies[1].revision).toBe(1)
    expect(bodies[1].state.drafts.new.text).toBe('第二版')
  })
  it('deduplicates a persisted in-progress checkpoint against the matching live run', () => {
    const run=useRunStore(); run.conversationId=1; run.runId='r1'; run.sentMessage='输入'
    run.segments=[{kind:'text',content:'部分回复',seq:1}]
    const history=[message(1,'输入','r1'),{...message(2,'部分回复','r1'),role:'assistant'}]
    expect(buildTimeline({messages:history,run,activeConversationId:1}).map(i=>i.kind)).toEqual(['sent','text'])
    expect(buildTimeline({messages:history,run,activeConversationId:2}).map(i=>i.kind)).toEqual(['history-user','history-assistant'])
  })
})
