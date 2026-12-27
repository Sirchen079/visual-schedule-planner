// @vitest-environment jsdom
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as plans from '../../api/schedule'
import * as taskApi from '../../api/tasks'
import { useLocalClock } from '../../stores/clock'
import { useFocusStore } from '../../stores/focus'
import { useTasksStore } from '../../stores/tasks'
import { useScheduleStore } from '../../stores/schedule'
import TaskDetailCard from './TaskDetailCard.vue'
import TaskPlanPicker from './TaskPlanPicker.vue'
import TaskPlanner from './TaskPlanner.vue'
import TaskCreator from '../TaskCreator.vue'

const today = '2026-12-27'
const tomorrow = '2026-12-28'
const task: taskApi.TaskDetail = {
  focus_minutes: 18,
  id: 7, title: '核对周报', notes: '', priority: 'high', status: 'todo', tags: ['项目'],
  due_date: tomorrow + 'T00:00:00', due_time: '18:00', remind_offsets: [15, 90], estimated_minutes: 45,
  created_at: today, updated_at: today, completed_at: null, progress: 0, start_date: null,
  recur_rule: 'none', recur_interval: 1, recur_rrule: null, subtasks: [],
}
const entry: plans.ScheduleEntry = {
  id: 3, task_id: task.id, date: today, start_time: '10:00', end_time: '10:45', note: '第一组', source: 'ai',
}
const meeting: plans.EventOccurrence = {
  title: '周会', kind: 'event', date: today, event_id: 3, location: '', category: '',
  start_time: '09:00', end_time: '10:00',
}
const slot = { start: '10:00', end: '11:30', minutes: 90 }

let app: App | undefined
let pinia: ReturnType<typeof createPinia>

function find<T extends HTMLElement = HTMLElement>(selector: string) {
  return document.querySelector<T>(selector)!
}
const button = (label: string) => [...document.querySelectorAll('button')].find(b =>
  b.textContent?.trim() === label || b.getAttribute('aria-label') === label)!
async function click(label: string) {
  const target = button(label)
  expect(target, label).toBeTruthy()
  expect(target.matches(':disabled'), label).toBe(false)
  target.click()
  await nextTick()
}
async function fill(selector: string, value: string) {
  const input = find<HTMLInputElement>(selector)
  expect(input, selector).toBeTruthy()
  input.value = value
  input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  await nextTick()
}
async function details(entries: plans.ScheduleEntry[] = []) {
  vi.mocked(plans.getTaskEntries).mockResolvedValue(entries)
  app = createApp(TaskDetailCard, { taskId: task.id })
  app.use(pinia)
  app.mount('#root')
  await vi.waitFor(() => expect(button('编辑任务')).toBeTruthy())
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  document.body.innerHTML = '<div id="root"></div>'
  useLocalClock().now = new Date(2026, 11, 27, 9, 15)
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(taskApi, 'getTask').mockResolvedValue(task)
  vi.spyOn(taskApi, 'updateTask').mockResolvedValue(task)
  vi.spyOn(plans, 'getTaskEntries').mockResolvedValue([])
  vi.spyOn(plans, 'getFreeSlots').mockResolvedValue([slot])
  vi.spyOn(plans, 'getAgenda').mockResolvedValue([meeting])
  vi.spyOn(plans, 'createTaskEntry').mockResolvedValue(entry)
  vi.spyOn(plans, 'updateTaskEntry').mockResolvedValue(entry)
  vi.spyOn(plans, 'deleteTaskEntry').mockResolvedValue()
  vi.spyOn(useScheduleStore(), 'refreshAll').mockResolvedValue()
  vi.spyOn(useTasksStore(), 'refreshAll').mockResolvedValue()
  vi.spyOn(useTasksStore(), 'loadRange').mockResolvedValue()
})
afterEach(() => {
  app?.unmount()
  app = undefined
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('手动安排任务', () => {
  it('从详情按任务编号开始专注，保留排期和任务状态', async () => {
    const start = vi.spyOn(useFocusStore(), 'start').mockResolvedValue()
    await details()
    expect(document.body.textContent).toContain('已专注 18 分钟')
    await click('开始专注')
    expect(start).toHaveBeenCalledWith('focus', task.title, task.id)
    expect(taskApi.updateTask).not.toHaveBeenCalled()
    expect(plans.createTaskEntry).not.toHaveBeenCalled()
  })
  it('选空档只新增排期，保留截止时间，更新已打开的日历和时间轴', async () => {
    useTasksStore().range = {}
    await details()
    await click('安排时间')
    await vi.waitFor(() => expect(button('10:00–10:45')).toBeTruthy())
    await click('10:00–10:45')
    await fill('textarea', '第一组')
    expect(document.body.textContent).not.toContain('重叠')
    await click('保存排期')
    await vi.waitFor(() => expect(button('调整 ' + today + ' 排期')).toBeTruthy())
    expect(plans.createTaskEntry).toHaveBeenCalledWith({
      task_id: 7, date: today, start_time: '10:00', end_time: '10:45', note: '第一组',
    })
    expect(taskApi.updateTask).not.toHaveBeenCalled()
    expect(document.body.textContent).toContain('18:00')
    expect(useScheduleStore().refreshAll).toHaveBeenCalledOnce()
    expect(useTasksStore().loadRange).toHaveBeenCalledOnce()
  })

  it('只剩截止后空档时在点选前明确说明，点选后继续提示', async () => {
    vi.mocked(taskApi.getTask).mockResolvedValue({ ...task, due_date:today, due_time:'09:55' })
    await details()
    await click('安排时间')
    await vi.waitFor(() => expect(document.body.textContent).toContain('以下时段均晚于 09:55'))
    await click('10:00–10:45')
    expect(document.body.textContent).toContain('晚于任务截止时间')
  })

  it('改期不覆盖另一天，也不把当前排期识别为冲突', async () => {
    vi.mocked(plans.getAgenda).mockResolvedValue([meeting, {
      ...meeting, ...entry, title: task.title, event_id: null, kind: 'task', entry_id: entry.id,
    }])
    await details([entry, { ...entry, id: 4, date: tomorrow }])
    await click('调整 ' + today + ' 排期')
    await vi.waitFor(() => expect(plans.getFreeSlots).toHaveBeenCalledWith(today, 1, 3))
    expect(document.body.textContent).not.toContain('重叠')
    await fill('.plan-time label:first-child input', '09:45')
    expect(document.body.textContent).toContain('与「周会」')
    expect(button('仍然保存')).toBeTruthy()
    await fill('.plan-time label:first-child input', '11:00')
    expect(button('保存排期').disabled).toBe(true)
    await click('明天')
    expect(document.body.textContent).toContain('当天已有排期')
    await click('今天')
    await click('只定日期')
    await click('保存排期')
    expect(plans.updateTaskEntry).toHaveBeenCalledWith(3, { start_time: null, end_time: null })
    expect(plans.createTaskEntry).not.toHaveBeenCalled()
  })

  it('切换日期后忽略迟到的空档，保存失败保留输入供重试', async () => {
    let resolve!: (value: plans.FreeSlot[]) => void
    vi.mocked(plans.getFreeSlots).mockReturnValueOnce(new Promise(r => { resolve = r }))
    vi.mocked(plans.createTaskEntry).mockRejectedValueOnce(new Error('连接已断开'))
    await details()
    await click('安排时间')
    await click('明天')
    await vi.waitFor(() => expect(button('10:00–10:45')).toBeTruthy())
    resolve([{ start: '15:00', end: '16:00', minutes: 60 }])
    await nextTick()
    await click('10:00–10:45')
    await fill('textarea', '保留原意\n第二行')
    await click('保存排期')
    await vi.waitFor(() => expect(document.body.textContent).toContain('连接已断开'))
    expect(find<HTMLTextAreaElement>('textarea').value).toBe('保留原意\n第二行')
    expect(button('15:00–15:45')).toBeUndefined()
    await click('保存排期')
    expect(plans.createTaskEntry).toHaveBeenCalledTimes(2)
    expect(plans.createTaskEntry).toHaveBeenLastCalledWith(expect.objectContaining({ date: tomorrow, note: '保留原意\n第二行' }))
  })

  it('弹窗内的方向键不翻页，Esc 可退出移除，确认只移除选中排期', async () => {
    await details([entry])
    await click('调整 ' + today + ' 排期')
    const global = vi.fn()
    window.addEventListener('keydown', global)
    button('移除排期').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    window.removeEventListener('keydown', global)
    expect(global).not.toHaveBeenCalled()
    await click('移除排期')
    button('保留排期').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await vi.waitFor(() => expect(document.activeElement).toBe(button('移除排期')))
    expect(plans.deleteTaskEntry).not.toHaveBeenCalled()
    await click('移除排期')
    await click('确认移除')
    await vi.waitFor(() => expect(button('安排时间')).toBeTruthy())
    expect(plans.deleteTaskEntry).toHaveBeenCalledWith(3)
    expect(taskApi.updateTask).not.toHaveBeenCalled()
  })

  it('从今日空档选已有任务，保留原备注，不新增同日排期', async () => {
    useTasksStore().items = [task, { ...task, id: 8, status: 'done', title: '已交付' }]
    vi.mocked(plans.getTaskEntries).mockResolvedValue([entry])
    app = createApp(TaskPlanPicker, { target: { date: today, slot: { start: '12:00', end: '12:30', minutes: 30 } } })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    await fill('input[type=search]', '项目')
    expect(document.body.textContent).not.toContain('已交付')
    find<HTMLButtonElement>('.choice').click()
    await vi.waitFor(() => expect(button('保存排期')?.disabled).toBe(false))
    expect(document.body.textContent).toContain('原排期')
    expect(find<HTMLTextAreaElement>('textarea').value).toBe('第一组')
    await click('保存排期')
    expect(plans.updateTaskEntry).toHaveBeenCalledWith(entry.id, { start_time: '12:00', end_time: '12:30' })
    expect(plans.createTaskEntry).not.toHaveBeenCalled()
  })

  it('可用搜索内容创建任务并直接排入指定空档，取消或失败不丢输入', async () => {
    useTasksStore().items = [task]
    const saved = vi.fn()
    const created = vi.spyOn(plans, 'createScheduledTask').mockRejectedValueOnce(new Error('排期没有保存'))
      .mockResolvedValue({ ...entry, task_id: 14, end_time: '10:30' })
    app = createApp(TaskPlanPicker, { target: { date: today, slot }, onSaved: saved })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    await fill('input[type=search]', '整理预算')
    await click('新建任务')
    expect(find<HTMLInputElement>('.title-input').value).toBe('整理预算')
    await click('取消')
    expect(find<HTMLInputElement>('input[type=search]').value).toBe('整理预算')
    expect(created).not.toHaveBeenCalled()
    await click('新建任务')
    await vi.waitFor(() => expect(button('创建并安排').disabled).toBe(false))
    await fill('textarea', '第一组')
    await click('创建并安排')
    await vi.waitFor(() => expect(document.body.textContent).toContain('排期没有保存'))
    expect(saved).not.toHaveBeenCalled()
    await click('创建并安排')
    expect(created).toHaveBeenLastCalledWith({
      title: '整理预算', date: today, start_time: '10:00', end_time: '10:30', note: '第一组',
    })
    await vi.waitFor(() => expect(saved).toHaveBeenCalledWith({
      title:'整理预算', entry: expect.objectContaining({ task_id: 14 }),
    }))
    expect(useTasksStore().refreshAll).toHaveBeenCalled()
    expect(useScheduleStore().refreshAll).toHaveBeenCalled()
  })

  it('空看板直接显示标题并可只安排日期，未填标题时无法保存', async () => {
    useTasksStore().items = []
    const created = vi.spyOn(plans, 'createScheduledTask').mockResolvedValue(entry)
    app = createApp(TaskPlanPicker, { target: { date: tomorrow } })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    expect(button('新建任务')).toBeUndefined()
    expect(button('创建并安排').disabled).toBe(true)
    await fill('.title-input', '查对材料')
    await click('创建并安排')
    expect(created).toHaveBeenCalledWith({
      title: '查对材料', date: tomorrow, start_time: null, end_time: null, note: '',
    })
  })

  it('空看板正在录入任务时刷新列表，标题和排期草稿保持不变', async () => {
    useTasksStore().items = []
    app = createApp(TaskPlanPicker, { target: { date: tomorrow } })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    await fill('.title-input','查对材料')
    await fill('textarea','联系项目负责人')
    useTasksStore().items = [task]
    await nextTick()
    expect(find<HTMLInputElement>('.title-input')?.value).toBe('查对材料')
    expect(find<HTMLTextAreaElement>('textarea')?.value).toBe('联系项目负责人')
  })
  it('空看板从网络加载后直接聚焦新任务，长空档可一键填入下午或末段，取消直接关闭', async () => {
    vi.spyOn(taskApi, 'listTasks').mockResolvedValue([{ ...task, status:'done' }])
    vi.mocked(plans.getFreeSlots).mockResolvedValue([{ start: '09:00', end: '18:00', minutes: 540 }])
    const close = vi.fn()
    app = createApp(TaskPlanPicker, { target: { date: tomorrow }, onClose: close })
    app.use(pinia)
    app.mount('#root')
    await vi.waitFor(() => expect(button('14:00–14:30')).toBeTruthy())
    expect(document.activeElement).toBe(find('.title-input'))
    await click('14:00–14:30')
    expect(find<HTMLInputElement>('.plan-time input').value).toBe('14:00')
    await click('17:30–18:00')
    expect(find<HTMLInputElement>('.plan-time label:nth-child(2) input').value).toBe('18:00')
    await click('取消')
    expect(close).toHaveBeenCalledOnce()
  })

  it('排期搜索展示命中的子任务，移除后能回到任务', async () => {
    useTasksStore().items = [{ ...task, subtasks: [
      { id: 1, title: '核实销售报表', done: false, estimated_minutes: 15, completed_at: null },
    ] }]
    vi.mocked(plans.getTaskEntries).mockResolvedValue([entry])
    const view = vi.fn()
    app = createApp(TaskPlanner, { onView: view })
    app.use(pinia)
    const planner = app.mount('#root') as unknown as InstanceType<typeof TaskPlanner>
    planner.open(today)
    await nextTick()
    await fill('input[type=search]', '销售')
    expect(find('.choice mark')?.textContent).toBe('销售')
    expect(find('.choice').textContent).toContain('核实销售报表')
    find<HTMLButtonElement>('.choice').click()
    await vi.waitFor(() => expect(button('移除排期')).toBeTruthy())
    await click('移除排期')
    await click('确认移除')
    await vi.waitFor(() => expect(find('.plan-notice')?.textContent).toContain('已移除'))
    await click('查看任务')
    expect(view).toHaveBeenCalledWith(expect.objectContaining({ task_id: task.id }))
  })

  it('只改旧记录的截止日期，带上原本内嵌的具体时间', async () => {
    vi.mocked(taskApi.getTask).mockResolvedValue({ ...task, due_date: tomorrow + 'T18:00:00' })
    await details()
    await click('编辑任务')
    await fill('.fields label:nth-child(5) input', '2027-01-02')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, { due_date: '2027-01-02T00:00:00', due_time: '18:00' })
  })

  it('用回车添加标签，可移除旧标签、去重，点击保存时保留未回车的输入', async () => {
    await details()
    await click('编辑任务')
    await click('移除标签 项目')
    await fill('input[aria-label="添加标签"]', ' 交付 验收 ')
    find('input[aria-label="添加标签"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles:true }))
    await nextTick()
    expect(button('移除标签 交付 验收')).toBeTruthy()
    await fill('input[aria-label="添加标签"]', '交付 验收')
    await click('添加标签')
    await fill('input[aria-label="添加标签"]', '周一')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, { tag_names: ['交付 验收', '周一'] })
  })

  it('修改标题保留已有提醒，清除日期同时清除原时间和提醒', async () => {
    await details()
    await click('编辑任务')
    await fill('input[maxlength="200"]', '确认周报')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, { title: '确认周报' })
    await vi.waitFor(() => expect(button('编辑任务')).toBeTruthy())
    await click('编辑任务')
    await fill('.fields label:nth-child(5) input', '')
    expect(document.body.textContent).toContain('清除截止日期')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenLastCalledWith(7, { due_date: null, due_time: null, remind_offsets: [] })
  })

  it('创建隔周任务仅在有日期时显示重复选项，创建后恢复不重复', async () => {
    const create = vi.spyOn(useTasksStore(), 'create').mockResolvedValue(task)
    app = createApp(TaskCreator, { open: true })
    app.use(pinia)
    app.mount('#root')
    await fill('.title-in', '整理例会资料')
    expect(find('[aria-label="任务重复"]')).toBeNull()
    await fill('input[type=date]', tomorrow)
    await fill('[aria-label="任务重复"]', 'biweekly')
    await click('创建')
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ recur_rule:'weekly', recur_interval:2 }))
    await fill('input[type=date]', today)
    expect(find<HTMLSelectElement>('[aria-label="任务重复"]').value).toBe('none')
  })
  it('编辑保留指定星期的重复规则，主动切换才替换', async () => {
    const special = { ...task, recur_rrule:'FREQ=WEEKLY;BYDAY=MO,WE;COUNT=8' }
    vi.mocked(taskApi.getTask).mockResolvedValue(special)
    vi.mocked(taskApi.updateTask).mockResolvedValue(special)
    await details()
    await click('编辑任务')
    expect(find<HTMLSelectElement>('[aria-label="任务重复"]').value).toBe('custom')
    await fill('input[maxlength="200"]','周报')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, { title:'周报' })
    await vi.waitFor(() => expect(button('编辑任务')).toBeTruthy())
    await click('编辑任务')
    await fill('[aria-label="任务重复"]','weekdays')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenLastCalledWith(7, {
      recur_rule:'weekdays', recur_interval:1, recur_rrule:null,
    })
  })
  it('删除重复任务的截止日会提示并同时取消后续重复', async () => {
    vi.mocked(taskApi.getTask).mockResolvedValue({ ...task, recur_rule:'weekly', recur_interval:2 })
    await details()
    expect(document.body.textContent).toContain('每两周')
    await click('编辑任务')
    await fill('.fields label:nth-child(5) input', '')
    expect(document.body.textContent).toContain('取消重复')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, expect.objectContaining({
      due_date:null, recur_rule:'none', recur_interval:1,
    }))
  })
  it('完成后显示下一期截止日期，可前往新任务并返回原任务', async () => {
    const finished = { ...task, status:'done', recur_rule:'weekly', next_task_id:9 } as const
    const next = { ...task, title:'下一次核对', id:9, due_date:'2027-01-04' }
    useTasksStore().items = [finished, next]
    vi.mocked(taskApi.getTask).mockImplementation(async id => id === 7 ? finished : next)
    await details()
    expect(document.body.textContent).toContain('2027-01-04')
    await click('查看下一期')
    await vi.waitFor(() => expect(find('dialog h2')?.textContent).toBe(next.title))
    await click('返回上一期')
    await vi.waitFor(() => expect(find('dialog h2')?.textContent).toBe(task.title))
    await click('编辑任务')
    expect(find('[aria-label="任务重复"]')).toBeNull()
    expect(document.body.textContent).toContain('下一期已生成')
  })
  it('修改任务可直接保存自定义提醒，保留原有时间', async () => {
    await details()
    await click('编辑任务')
    await fill('.custom-reminder input','55')
    await click('保存修改')
    expect(taskApi.updateTask).toHaveBeenCalledWith(7, { remind_offsets:[15,55,90] })
  })
  it('新建任务的自定义提前量可直接随任务一起保存', async () => {
    const create = vi.spyOn(useTasksStore(), 'create').mockResolvedValue(task)
    app = createApp(TaskCreator, { open:true, today:true })
    app.use(pinia)
    app.mount('#root')
    await fill('.title-in','领取材料')
    await fill('input[type=time]', '15:00')
    await click('提醒')
    await fill('.custom-reminder input','45')
    await click('创建')
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ due_time:'15:00', remind_offsets:[45] }))
  })
  it('未填日期时创建请求保持精简，填入时间后可添加提醒', async () => {
    const create = vi.spyOn(useTasksStore(), 'create').mockResolvedValue(task)
    app = createApp(TaskCreator, { open: true })
    app.use(pinia)
    app.mount('#root')
    await fill('.title-in', '取快递')
    await click('创建')
    expect(create).toHaveBeenCalledWith({ title: '取快递', priority: 'medium', due_date: null, due_time: null })
    await nextTick()
    await fill('.title-in', '整理提纲')
    await fill('input[type=date]', tomorrow)
    await fill('input[type=time]', '15:00')
    await click('提醒')
    find<HTMLInputElement>('input[type=checkbox][value="15"]').click()
    await nextTick()
    await click('创建')
    expect(create).toHaveBeenLastCalledWith(expect.objectContaining({ due_time: '15:00', remind_offsets: [15] }))
  })
})
