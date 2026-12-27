// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createApp, nextTick, type App, type Component } from 'vue'
import BoardView from './BoardView.vue'
import TimelineView from './TimelineView.vue'
import TrashView from './TrashView.vue'
import LibraryView from './LibraryView.vue'
import * as settingsApi from '../api/settings'
import TodayView from './TodayView.vue'
import InboxView from './InboxView.vue'
import * as inbox from '../api/inbox'
import { useScheduleStore } from '../stores/schedule'
import * as taskApi from '../api/tasks'
import * as files from '../api/files'
import * as habits from '../api/habits'
import * as goals from '../api/goals'
import * as journal from '../api/journal'
import * as schedule from '../api/schedule'
import { useTasksStore } from '../stores/tasks'
import { useSettingsStore } from '../stores/settings'
import { useLocalClock } from '../stores/clock'
import { useLibraryStore } from '../stores/library'

const today = '2026-12-31'
const tomorrow = '2027-01-01'
const task: taskApi.Task = {
  id: 7, title: '提交年报', notes: '约好 15:00 复核 <A> 组数据', priority: 'high', status: 'todo',
  tags: ['季度 4'], due_date: today, due_time: '16:00', remind_offsets: [], estimated_minutes: 45,
  created_at: today, updated_at: today, completed_at: null, progress: 0, start_date: null,
  recur_rule: 'none', recur_interval: 1, recur_rrule: null,
  subtasks: [{ id: 3, title: '联系受访人', done: false, completed_at: null, estimated_minutes: 15 }],
}
const file: files.LibraryFile = {
  id: 7, original_name: '科目明细.pdf', uploaded_at: today, parse_status: 'parsed',
  md_status: 'done', mime_type: 'application/pdf', resource_type: 'file', notes: '', size: 2048,
  storage_path:'attachments/科目明细.pdf',
}

let app: App
let pinia: ReturnType<typeof createPinia>

async function mount(view: Component, path = '/') {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: view }, { path: '/library', component: view },
    ...['/habits', '/goals', '/board', '/ledger', '/journal', '/trash', '/inbox'].map(path => ({ path, component: view })),
  ] })
  await router.push(path)
  await router.isReady()
  app = createApp(view)
  app.use(pinia).use(router)
  app.mount('#root')
  await nextTick()
  return router
}

function field<T extends HTMLElement = HTMLElement>(selector: string) {
  return document.querySelector<T>(selector)!
}
async function click(label: string, parent = 'body') {
  const target = [...field(parent).querySelectorAll('button')].find(btn =>
    btn.getAttribute('aria-label') === label || btn.textContent?.trim() === label)
  expect(target, label).toBeTruthy()
  target!.click()
  await nextTick()
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  document.body.innerHTML = '<header id="head-actions"></header><div id="root"></div>'
  useLocalClock().now = new Date(2026, 11, 31, 16, 0)
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  useTasksStore().items = [structuredClone(task),
    { ...structuredClone(task), id: 8, title: '整理进度', status: 'done', subtasks: [] },
    { ...structuredClone(task), id: 9, title: '立项', due_date: tomorrow, due_time: null, subtasks: [] },
  ]
  vi.spyOn(taskApi, 'listTrashTasks').mockResolvedValue([task])
  vi.spyOn(taskApi, 'restoreTask').mockResolvedValue(task)
  vi.spyOn(taskApi, 'purgeTask').mockResolvedValue()
  vi.spyOn(habits, 'listDeletedHabits').mockResolvedValue([])
  vi.spyOn(goals, 'listDeletedGoals').mockResolvedValue([])
  vi.spyOn(journal, 'listDeletedJournals').mockResolvedValue([])
  vi.spyOn(files, 'listTrashFiles').mockResolvedValue([file])
  vi.spyOn(files, 'purgeFile').mockResolvedValue()
  vi.spyOn(files, 'restoreFile').mockResolvedValue(file)
})

afterEach(() => {
  app?.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('从本机搜索进入资料库', () => {
  beforeEach(() => {
    vi.spyOn(settingsApi, 'getOcrConfig').mockResolvedValue({ base_url: '', model: '', has_api_key: false })
  })

  it('清除旧筛选并聚焦目标行，备注保存失败时保留编辑内容', async () => {
    const library = useLibraryStore()
    library.query = '其他资料'
    library.items = []
    const list = vi.spyOn(files, 'searchFiles').mockResolvedValue({
      items: [{ ...file, id: 6, original_name: '别的文件' }, file], offset:30, total:32, positions:{},
    })
    const patched = vi.spyOn(files, 'patchFile').mockRejectedValueOnce(new Error('备注写入失败'))
    const scrolled = vi.fn()
    const scroll = HTMLElement.prototype.scrollIntoView
    HTMLElement.prototype.scrollIntoView = scrolled
    try {
      await mount(LibraryView, '/library?item=7')
      await vi.waitFor(() => expect(document.activeElement).toBe(field('.row[aria-current]')))
      expect(document.activeElement?.textContent).toContain(file.original_name)
      expect(scrolled.mock.instances[0]).toBe(document.activeElement)
      expect(library.query).toBe('')
      expect(list).toHaveBeenCalledWith(expect.objectContaining({ query: '', locate: 7 }))
      expect(library.offset).toBe(30)
      field<HTMLButtonElement>('.row[aria-current] .notes').click()
      await nextTick()
      const note = field<HTMLInputElement>('.notes-in')
      note.value = '还需校对'
      note.dispatchEvent(new Event('input'))
      await click('保存')
      expect(patched).toHaveBeenCalledWith(7, { notes: '还需校对', previous: '' })
      expect(field<HTMLInputElement>('.notes-in').value).toBe('还需校对')
      expect(field('[role=alert]').textContent).toContain('备注写入失败')
    } finally {
      HTMLElement.prototype.scrollIntoView = scroll
    }
  })

  it('快速输入资料名时，晚返回的第一批结果不替换最终结果', async () => {
    const library = useLibraryStore()
    let finish!: (rows: files.FilePage) => void
    vi.spyOn(files, 'searchFiles').mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValueOnce({ items:[file], total:1, offset:0, positions:{} })
    const pending = library.load('科')
    await library.load('科目明细')
    finish({ items:[{ ...file, id: 3 }], total:23, offset:0, positions:{} })
    await pending
    expect(library.items).toEqual([file])
    expect(library.query).toBe('科目明细')
    expect(library.total).toBe(1)
  })
})

describe('收件箱的日程提醒', () => {
  it('自定义分钟与全天时刻随候选保存，仍需用户确认才落实', async () => {
    vi.spyOn(inbox, 'listInbox').mockResolvedValue({ items:[], total:0, counts:{ pending:0, applied:0, rejected:0 } })
    const capture = vi.spyOn(inbox, 'captureInbox').mockResolvedValue([{
      id: 1, version: 1, status:'pending', item_key:'manual', source_file_id:null, source_state:null, source_name:'文字输入',
      proposal:{ kind:'event', data:{ title:'系统维护', date:tomorrow } }, source_excerpt:'周五系统维护，提前一小时十五分钟通知',
      uncertainty:'', target_id:null, target_day:null, target_state:null, target_title:null, created_at:tomorrow, updated_at:tomorrow,
    }])
    const apply = vi.spyOn(inbox, 'applyInbox')
    await mount(InboxView)
    await click('＋ 手动整理')
    const input = async (selector:string, value:string) => {
      const node = field<HTMLInputElement>('.editor ' + selector)
      node.value = value
      node.dispatchEvent(new Event(node.tagName === 'SELECT' ? 'change' : 'input', { bubbles:true }))
      await nextTick()
    }
    await input('select', 'event')
    await input('textarea', '周五系统维护，提前一小时十五分钟通知')
    await input('.draft-fields input[required]', '系统维护')
    await input('input[type=date]', tomorrow)
    await input('.custom-reminder input', '75')
    await input('[aria-label="全天日程提醒时间"]', '10:00')
    await click('保存候选')
    expect(capture).toHaveBeenCalledOnce()
    expect(capture.mock.calls[0][0].items[0].proposal).toMatchObject({
      kind:'event', data:{ date:tomorrow, title:'系统维护', remind_offsets:[75], reminder_time:'10:00' },
    })
    expect(apply).not.toHaveBeenCalled()
  })
})

describe('今日任务', () => {
  it('创建后显示任务名称，可直接查看任务和安排时间', async () => {
    vi.spyOn(useScheduleStore(), 'loadToday').mockResolvedValue()
    vi.spyOn(useTasksStore(), 'create').mockResolvedValue(task)
    vi.spyOn(taskApi, 'getTask').mockResolvedValue({ ...task, focus_minutes: 0 })
    vi.spyOn(schedule, 'getTaskEntries').mockResolvedValue([])
    await mount(TodayView)
    await click('新建任务')
    const title = field<HTMLInputElement>('.title-in')
    title.value = task.title
    title.dispatchEvent(new Event('input',{bubbles:true}))
    await nextTick()
    await click('创建')
    await vi.waitFor(() => expect(field('.created')?.textContent).toContain(task.title))
    await click('查看任务')
    await vi.waitFor(() => expect(field('dialog[open]')?.textContent).toContain('安排时间'))
    expect(taskApi.getTask).toHaveBeenCalledWith(task.id)
    expect(field('.created')).toBeNull()
  })
})

describe('看板和时间轴', () => {
  it('截止分钟、次日、统计筛选和完成状态同步更新', async () => {
    await mount(BoardView)
    await click('按日期')
    await click('今日到期，1 项')
    expect(field('.card-title').textContent).toBe(task.title)
    useLocalClock().now = new Date(2026, 11, 31, 16, 1)
    await nextTick()
    expect(field('.card')).toBeNull()
    await click('已逾期，1 项')
    expect(field('.col-title').textContent).toBe('已逾期')
    await click('清除筛选')
    useLocalClock().now = new Date(2027, 0, 1, 2, 5)
    await nextTick()
    expect([...document.querySelectorAll('.col-title')].map(el => el.textContent)).toEqual(['已逾期','今天','已完成'])
    await click('今日到期，1 项')
    expect(field('.card-title').textContent).toBe('立项')
  })

  it('按任务状态搜索子任务、标签和备注，呈现匹配片段，清空后恢复全部', async () => {
    await mount(BoardView)
    await click('待办，2 项')
    const search = field<HTMLInputElement>('.task-search')
    for (const [text, expected] of [['联系受访', '子任务 · 联系受访人'], ['季度', '标签 · 季度 4'], ['<a>', '复核 <A>']]) {
      search.value = text
      search.dispatchEvent(new Event('input', { bubbles:true }))
      await nextTick()
      expect(field('.card-title')?.textContent).toContain(expected)
      expect(field('.card-title mark')?.textContent?.toLowerCase()).toBe(text)
      expect(field('.card-title a')).toBeNull()
    }
    await click('清除筛选')
    expect(search.value).toBe('')
    expect(document.querySelectorAll('.card')).toHaveLength(3)
    expect(field('.card-title mark')).toBeNull()
  })

  it('使用实际安排的时长和设置的每日容量，日期导航可跳至末日并同步跨年', async () => {
    useSettingsStore().settings = { daily_capacity_minutes: '120' }
    useTasksStore().range = { [today]: { estimated_minutes: 45, items: [{
      task_id: task.id, title: task.title, start_time: '09:00', end_time: '09:30', estimated_minutes:45,
    }] } }
    Object.assign(HTMLElement.prototype, { scrollIntoView: vi.fn() })
    await mount(TimelineView)
    const jump = '.day-jump button'
    expect(document.querySelectorAll(jump)).toHaveLength(14)
    expect(field(jump + ' .load-fill').style.width).toBe('25%')
    expect(field('.tl-row .load-num').textContent).toBe('30 分')
    await click('跳至 2027-01-13，0 项排期，0 项截止')
    expect(field('.plan-main').title).toContain('2027-01-13')
    expect(document.activeElement?.getAttribute('data-day')).toBe('2027-01-13')
    useLocalClock().now = new Date(2027, 0, 1, 0, 1)
    await nextTick()
    expect(field('.tl-row[data-today=true]').dataset.day).toBe(tomorrow)
    expect(field(jump + ':last-child').getAttribute('aria-label')).toContain('2027-01-14')
    useSettingsStore().settings = { daily_capacity_minutes: '0' }
    await nextTick()
    expect(field('.load-bar')).toBeNull()
  })

  it('晚到的任务和排期响应不会盖掉切换日期后的数据', async () => {
    const store = useTasksStore()
    let oldList!: (items: taskApi.Task[]) => void
    let oldRange!: (items: Record<string,schedule.RangeDayLoad>) => void
    vi.spyOn(taskApi,'listTasks').mockReturnValueOnce(new Promise(r => { oldList=r })).mockResolvedValue([task])
    const loads = vi.spyOn(schedule,'getRangeView').mockReturnValueOnce(new Promise(r => { oldRange=r }))
      .mockResolvedValue({ [tomorrow]:{ items:[], estimated_minutes:0 } })
    const pending = Promise.all([store.load(), store.loadRange()])
    useLocalClock().now = new Date(2027, 0, 1)
    await store.refreshAll()
    oldList([])
    oldRange({})
    await pending
    expect(loads).toHaveBeenLastCalledWith(tomorrow, '2027-01-14')
    expect(store.items).toEqual([task])
    expect(Object.keys(store.range!)).toEqual([tomorrow])
    expect(store.loadingRange).toBe(false)
  })
})

describe('回收站', () => {
  it('只在点开时预览已删除日记，另选日期恢复，自动打开的分类只聚焦对应记录', async () => {
    const row = { id: 7, date: today, length: 2, occupied: true, deleted_at: today + 'T16:12:00' }
    vi.mocked(journal.listDeletedJournals).mockResolvedValueOnce([row])
    const preview = vi.spyOn(journal, 'previewJournal').mockResolvedValue({
      ...row, content: '私密原文', mood: 'happy', suggestion: '2026-12-29',
    })
    const api = vi.spyOn(journal, 'restoreJournal').mockResolvedValue({
      id: 85, date: '2026-12-29', content: '私密原文', mood: 'happy', created_at: today, updated_at: today,
    })
    await mount(TrashView, '/trash?journal=7')
    await vi.waitFor(() => expect(field('.item.located')).toBeTruthy())
    expect(preview).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(field('[data-journal-id="7"]'))
    expect(document.body.textContent).not.toContain('私密原文')
    await click('预览并恢复')
    await vi.waitFor(() => expect(field('dialog')?.textContent).toContain('私密原文'))
    expect(field<HTMLButtonElement>('.submit').disabled).toBe(true)
    const date = field<HTMLInputElement>('#restore-day')
    expect(date.value).toBe('')
    await click('使用最近空白日 · 2026-12-29')
    expect(date.value).toBe('2026-12-29')
    expect(api).not.toHaveBeenCalled()
    await click('恢复日记')
    await vi.waitFor(() => expect(field('.feedback a')?.getAttribute('href')).toContain('/journal?date=2026-12-29'))
    expect(api).toHaveBeenCalledWith(7, '2026-12-29')
    expect(document.querySelector('.item')).toBeNull()
    expect(document.body.textContent).not.toContain('私密原文')
  })

  it('按分类恢复并提供原记录入口，同编号的其他分类不变', async () => {
    const habit = { id: 7, name: '阅读', target_count: 4, period: 'weekly', notes: '', color: '' }
    const goal = { id: 7, title: '读完四本书', status: 'archived', notes: '', key_results: [] }
    vi.mocked(habits.listDeletedHabits).mockResolvedValue([habit])
    vi.mocked(goals.listDeletedGoals).mockResolvedValue([goal])
    const restoreHabit = vi.spyOn(habits, 'restoreHabit').mockResolvedValue(habit)
    const restoreGoal = vi.spyOn(goals, 'restoreGoal').mockResolvedValue(goal)
    await mount(TrashView)
    await vi.waitFor(() => expect(document.querySelectorAll('.panel .item')).toHaveLength(4))
    expect(field('.ledger-link').getAttribute('href')).toContain('/ledger?trash=1')
    await click('习惯 1')
    expect(document.querySelectorAll('.panel .item')).toHaveLength(1)
    expect(field('.panel').textContent).toContain('每周 4 次')
    expect(document.querySelector('.panel .danger')).toBeNull()
    await click('恢复', '.panel')
    await vi.waitFor(() => expect(field('.feedback a').getAttribute('href')).toContain('/habits?habit=7'))
    expect(restoreHabit).toHaveBeenCalledWith(7)
    expect(restoreGoal).not.toHaveBeenCalled()
    await click('目标 1')
    expect(field('.it-meta').textContent).toContain('已归档')
    await click('恢复', '.panel')
    await vi.waitFor(() => expect(field('.feedback a').getAttribute('href')).toContain('/goals?goal=7'))
    expect(restoreGoal).toHaveBeenCalledWith(7)
    await click('全部 2')
    expect(document.querySelectorAll('.panel .item')).toHaveLength(2)
    expect(taskApi.restoreTask).not.toHaveBeenCalled()
  })

  it('单类读取失败不影响其他分类，重试只重读该类', async () => {
    vi.mocked(habits.listDeletedHabits).mockRejectedValueOnce(new Error('习惯未读取'))
    await mount(TrashView)
    await vi.waitFor(() => expect(field('.ds-error')?.textContent).toContain('习惯未读取'))
    expect(field('[data-kind="task"] .item')).toBeTruthy()
    await click('重试', '[data-kind="habit"]')
    await vi.waitFor(() => expect(field('[data-kind="habit"]')).toBeNull())
    expect(habits.listDeletedHabits).toHaveBeenCalledTimes(2)
    expect(taskApi.listTrashTasks).toHaveBeenCalledTimes(1)
  })

  it('恢复走看板撤销同一操作，列表和已加载主视图同步，成功后显示名称', async () => {
    const store = useTasksStore()
    store.items = []
    const restore = vi.spyOn(store, 'restore')
    await mount(TrashView)
    await vi.waitFor(() => expect(field('.panel .item')).toBeTruthy())
    await click('恢复', '.panel')
    await vi.waitFor(() => expect(field('[role=status]')?.textContent).toContain('提交年报'))
    expect(restore).toHaveBeenCalledWith(7)
    expect(store.items.map(t => t.id)).toEqual([7])
    expect(document.querySelectorAll('[data-kind="task"] .item')).toHaveLength(0)
  })

  it('重新进入时能看到刚删除的资料，恢复不影响同编号任务', async () => {
    const library = useLibraryStore()
    library.trash = []
    library.items = []
    await mount(TrashView)
    await vi.waitFor(() => expect(field('[data-kind="file"] .item')).toBeTruthy())
    await click('恢复', '[data-kind="file"]')
    await vi.waitFor(() => expect(library.items).toEqual([file]))
    expect(field('[data-kind="task"] .item')?.textContent).toContain('提交年报')
    expect(taskApi.restoreTask).not.toHaveBeenCalled()
  })

  it('彻底删除先核对名称和范围，取消不发请求，确认后只移除对应文件', async () => {
    await mount(TrashView)
    await vi.waitFor(() => expect(field('[data-kind="file"] .item')).toBeTruthy())
    await click('彻底删除', '[data-kind="task"]')
    expect(taskApi.purgeTask).not.toHaveBeenCalled()
    await vi.waitFor(() => expect(document.activeElement?.textContent).toBe('取消'))
    expect(field('dialog')?.textContent).toContain(task.title)
    expect(field('dialog')?.textContent).toContain('子任务')
    await click('取消', 'dialog')
    await click('彻底删除', '[data-kind="file"]')
    expect(files.purgeFile).not.toHaveBeenCalled()
    expect(field('dialog')?.textContent).toContain(file.original_name)
    await click('确认删除', 'dialog')
    await vi.waitFor(() => expect(files.purgeFile).toHaveBeenCalledWith(7))
    expect(taskApi.purgeTask).not.toHaveBeenCalled()
    expect(field('[data-kind="task"] .item')).toBeTruthy()
  })

  it('恢复的资料不插入无关搜索结果，恢复失败留在回收站', async () => {
    const library = useLibraryStore()
    library.query = '发票'
    library.items = []
    const list = vi.spyOn(files, 'searchFiles').mockResolvedValue({ items:[], total:0, offset:0, positions:{} })
    vi.mocked(files.restoreFile).mockRejectedValueOnce(new Error('连接中断'))
    await mount(TrashView)
    await vi.waitFor(() => expect(field('[data-kind="file"] .item')).toBeTruthy())
    await click('恢复', '[data-kind="file"]')
    await vi.waitFor(() => expect(field('[role=alert]')?.textContent).toBe('连接中断'))
    expect(field('[data-kind="file"] .item')).toBeTruthy()
    await click('恢复', '[data-kind="file"]')
    await vi.waitFor(() => expect(field('[role=status]')?.textContent).toContain('科目明细.pdf'))
    expect(library.items).toEqual([])
    expect(list).toHaveBeenCalledWith(expect.objectContaining({ query: '发票' }))
    expect(field('[role=alert]')).toBeNull()
  })

  it('彻底删除失败保留原条目，窗口内可以重试', async () => {
    vi.mocked(taskApi.purgeTask).mockRejectedValueOnce(new Error('未能删除'))
    await mount(TrashView)
    await vi.waitFor(() => expect(field('[data-kind="task"] .item')).toBeTruthy())
    await click('彻底删除', '[data-kind="task"]')
    await click('确认删除', 'dialog')
    await vi.waitFor(() => expect(field('dialog [role=alert]')?.textContent).toContain('未能删除'))
    expect(field('[data-kind="task"] .item')).toBeTruthy()
    await click('确认删除', 'dialog')
    await vi.waitFor(() => expect(field('[data-kind="task"] .item')).toBeNull())
    expect(taskApi.purgeTask).toHaveBeenCalledTimes(2)
    expect(files.purgeFile).not.toHaveBeenCalled()
  })
})
