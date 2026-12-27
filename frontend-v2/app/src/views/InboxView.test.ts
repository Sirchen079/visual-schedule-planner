// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App, type Component } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import * as api from '../api/inbox'
import { HttpError } from '../api/http'
import { useInboxStore } from '../stores/inbox'
import { useFocusStore } from '../stores/focus'
import * as tasks from '../api/tasks'
import * as schedule from '../api/schedule'
import FocusBar from '../components/shell/FocusBar.vue'
import InboxView from './InboxView.vue'

const at = '2026-12-20T09:00:00'
const title = '.editor .draft-fields input[required]'
const kind = '.editor .kind select'
const actions = '.inbox-row .actions'
function candidate(overrides: Partial<api.InboxItem> = {}): api.InboxItem {
  return {
    id: 1, version: 1, item_key: 'receipt', status: 'pending', uncertainty: '',
    source_excerpt: '请核对第 3 张票据', source_name: '文字输入', source_file_id: null, source_state: null,
    proposal: { kind: 'task', data: { title: '核对票据', due_date: at, tag_names: ['财务'] } },
    target_id: null, target_day: null, target_title: null, target_state: null,
    created_at: at, updated_at: at, ...overrides,
  }
}
function page(items: api.InboxItem[], total = items.length): api.InboxPage {
  return { items, total, counts: { pending: total, applied: 0, rejected: 0 } }
}
let app: App
const get = (selector: string) => document.querySelector<HTMLInputElement>(selector)!
async function settle() {
  await new Promise(resolve => setTimeout(resolve, 0))
  await nextTick()
}
async function click(selector: string) {
  get(selector).click()
  await settle()
}
async function fill(selector: string, value: string) {
  const input = get(selector)
  input.value = value
  input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  await nextTick()
}
async function mount(path = '/inbox', component: Component = RouterView) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/inbox', component: InboxView },
    ...['/calendar', '/board', '/trash', '/library'].map(path => ({ path, component: { render: () => null } })),
  ] })
  await router.push(path)
  await router.isReady()
  app = createApp(component)
  app.use(setActivePinia(createPinia())).use(router).mount('#root')
  await settle()
  return router
}
beforeEach(() => {
  document.body.innerHTML = '<div id="root"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
})
afterEach(() => {
  app?.unmount()
  document.body.replaceChildren()
  vi.restoreAllMocks()
})

describe('收件箱', () => {
  it('从底部计时任务回看原文时，关掉跨页面保留的详情框，不影响计时', async () => {
    vi.spyOn(tasks, 'getTask').mockResolvedValue({
      id: 5, title: '核对票据', tags: [], status: 'todo', priority: 'medium', focus_minutes: 0,
      inbox_id: 1, remind_offsets: [], recur_rule: 'none', recur_interval: 1, subtasks: [],
      progress: 0, notes: '', recur_rrule: null, start_date: null, due_date: null, due_time: null, estimated_minutes: null,
      created_at: at, updated_at: at, completed_at: null,
    })
    vi.spyOn(schedule, 'getTaskEntries').mockResolvedValue([])
    const router = await mount('/board', FocusBar)
    const focus = useFocusStore()
    focus.current = { id: 9, task_id: 5, task_title: '核对票据', kind: 'focus', started_at: at, ended_at: null, minutes: 0 }
    await nextTick()
    await click('.focusbar button.subject')
    await vi.waitFor(() => expect(get('dialog[open] a.source-link')).toBeTruthy())
    await click('dialog[open] a.source-link')
    expect(router.currentRoute.value.fullPath).toBe('/inbox?item=1')
    expect(get('dialog[open]')).toBeNull()
    expect(focus.current.id).toBe(9)
  })

  it('输入中切换筛选，过期的响应不能覆盖新的结果', async () => {
    let finish!: (result: api.InboxPage) => void
    const list = vi.spyOn(api, 'listInbox').mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValue(page([candidate({ uncertainty: '备注' })]))
    await mount()
    await fill('.filters input[type=search]', '  票据  ')
    await fill('.filters select', 'task')
    await click('.filters [type=checkbox]')
    expect(list).toHaveBeenLastCalledWith({ status: 'pending', kind: 'task', query: '票据', uncertain_only: true, offset: 0, limit: 30 })
    finish(page([]))
    await settle()
    expect(get('.inbox-row mark').textContent).toBe('票据')
    expect(get(actions).textContent).not.toContain('确认落实')
    await click('.filters .subtle')
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ kind: null, query: '', uncertain_only: false }))
  })

  it('最后一页仅剩一条时，忽略后回落到上一页，撤销沿用返回的版本和疑问', async () => {
    const draft = candidate({ id: 31, uncertainty: '币种？' })
    const rejected = { ...draft, status: 'rejected' as const, version: 2 }
    const list = vi.spyOn(api, 'listInbox').mockResolvedValueOnce(page([candidate()], 31))
      .mockResolvedValueOnce(page([draft], 31)).mockResolvedValueOnce(page([], 30))
      .mockResolvedValue(page([candidate()], 30))
    vi.spyOn(api, 'rejectInbox').mockResolvedValue(rejected)
    const revise = vi.spyOn(api, 'reviseInbox').mockResolvedValue({ ...draft, version: 3 })
    await mount()
    await click('.pager button:last-child')
    await click(actions + ' .plain')
    expect(list.mock.calls.map(([q]) => q.offset)).toEqual([0, 30, 30, 0])
    expect(get('.notice').textContent).toContain('撤销忽略')
    await click('.notice button:first-of-type')
    expect(revise).toHaveBeenCalledWith(31, { version: 2, uncertainty: '币种？', proposal: draft.proposal })
    expect(get('.notice a').getAttribute('href')).toContain('/inbox?item=31')
  })

  it('在三类草稿间切换保留日期、时刻、标签和输入内容，保存不会落实', async () => {
    const draft = candidate({ uncertainty: '待确认币种' })
    vi.spyOn(api, 'listInbox').mockResolvedValue(page([draft]))
    vi.spyOn(api, 'readInbox').mockResolvedValue(draft)
    const revise = vi.spyOn(api, 'reviseInbox').mockResolvedValue({ ...draft, version: 2, uncertainty: '' })
    const apply = vi.spyOn(api, 'applyInbox')
    await mount()
    await click(actions + ' .primary')
    expect(get('.editor .field textarea').readOnly).toBe(true)
    await fill(title, '补交票据')
    await fill('.editor [placeholder="用逗号分隔多个标签"]', ' 财务，外勤,财务 ')
    await fill(kind, 'event')
    expect(get(title).value).toBe('补交票据')
    expect(get('.editor [type=date]').value).toBe('2026-12-20')
    await fill(title, '跑一趟银行')
    await fill(kind, 'ledger')
    await fill(kind, 'event')
    expect(get(title).value).toBe('跑一趟银行')
    await fill(kind, 'task')
    expect(get(title).value).toBe('补交票据')
    expect(get('.editor [type=time]').value).toBe('09:00')
    await click('.editor .row .link')
    await click('.editor .buttons .primary')
    expect(revise).toHaveBeenCalledWith(1, { version: 1, uncertainty: '', proposal: {
      kind: 'task', data: { title: '补交票据', due_date: at, tag_names: ['财务', '外勤'] },
    } })
    expect(apply).not.toHaveBeenCalled()
    expect(draft.proposal.data).toMatchObject({ title: '核对票据', tag_names: ['财务'] })
  })

  it('保存遇到版本冲突保留本地输入，明确重载后才替换编辑器和列表', async () => {
    const latest = candidate({ version: 3, proposal: { kind: 'task', data: { title: '外部修改' } } })
    vi.spyOn(api, 'listInbox').mockResolvedValueOnce(page([candidate()])).mockResolvedValue(page([latest]))
    vi.spyOn(api, 'readInbox').mockResolvedValueOnce(candidate()).mockResolvedValue(latest)
    vi.spyOn(api, 'reviseInbox').mockRejectedValue(new HttpError(409, '候选已更新'))
    await mount()
    await click(actions + ' button:nth-child(2)')
    await fill(title, '我的修改')
    await click('.editor .buttons .primary')
    expect(get(title).value).toBe('我的修改')
    expect(get('.editor .buttons .primary').disabled).toBe(true)
    await click('.editor [role=alert] button')
    expect(get(title).value).toBe('外部修改')
    expect(get('.inbox-row h2').textContent).toBe('外部修改')
    expect(get('.editor .buttons .primary').disabled).toBe(false)
  })

  it('从日程返回时保留列表筛选，点击前重新查询实际日期', async () => {
    const row = candidate({ status: 'applied', target_id: 4, target_state: 'active', target_day: '2026-12-20',
      proposal: { kind: 'event', data: { title: '核对票据', date: '2026-12-20' } } })
    vi.spyOn(api, 'listInbox').mockResolvedValue(page([row]))
    vi.spyOn(api, 'readInbox').mockResolvedValue({ ...row, target_day: '2027-01-16' })
    const router = await mount()
    await click('.tabs button:nth-child(2)')
    await fill('.filters input[type=search]', '核对')
    await fill('.filters select', 'event')
    await settle()
    await click('.applied button')
    expect(router.currentRoute.value.fullPath).toBe('/calendar?date=2027-01-16&event=4')
    await router.push('/inbox')
    await settle()
    expect(get('.filters input').value).toBe('核对')
    expect(useInboxStore().status).toBe('applied')
    expect(get('.filters select').value).toBe('event')
  })

  it('独立入口打开回收站中的文件，原记录已彻底删除时不提供跳转', async () => {
    vi.spyOn(api, 'readInbox').mockResolvedValue(candidate({ source_file_id: 9, source_state: 'deleted',
      source_name: '收据.pdf', status: 'applied', target_state: 'missing' }))
    const router = await mount('/inbox?item=1')
    expect(document.activeElement).toBe(get('.inbox-row'))
    expect(get('.applied').textContent).toContain('原记录已删除')
    expect(get('.applied button')).toBeNull()
    await click('.inbox-row .link')
    expect(router.currentRoute.value.fullPath).toBe('/trash?file=9')
  })
})
