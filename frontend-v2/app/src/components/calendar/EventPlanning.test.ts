// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import * as api from '../../api/schedule'
import { useScheduleStore } from '../../stores/schedule'
import EventDetailCard from './EventDetailCard.vue'
import PaperDayView from './PaperDayView.vue'
import PaperCalendar from './PaperCalendar.vue'

const date = '2026-12-28'
const row: api.EventDetail = {
  id: 8, title: '项目例会', date, start_time: '14:00', end_time: '15:00',
  category: 'meeting', notes: '', location: '会议室', recur_rrule: null, remind_offsets: [15],
}
const occurrence: api.EventOccurrence = { ...row, event_id: 8, kind: 'event' }
let app: App
let pinia: ReturnType<typeof createPinia>
const el = <T extends HTMLElement = HTMLElement>(s: string) => document.querySelector<T>(s)!
const text = () => document.querySelector('dialog')?.textContent
async function input(selector: string, value: string) {
  const input = el<HTMLInputElement>(selector)
  expect(input, selector).toBeTruthy()
  input.value = value
  input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles:true }))
  await nextTick()
}
function key(s: string, key: string) {
  el(s).dispatchEvent(new KeyboardEvent('keydown', { key, bubbles:true, cancelable:true }))
}
beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  document.body.innerHTML = '<div id="root"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(api,'getEvent').mockResolvedValue(row)
  vi.spyOn(api,'getAgenda').mockResolvedValue([occurrence])
  vi.spyOn(api,'previewSeries').mockImplementation(async (_, __, start) => ({ dates:[start], busy:[] }))
  vi.spyOn(api,'createEvent').mockResolvedValue(row)
  vi.spyOn(api,'updateEvent').mockResolvedValue(row)
  vi.spyOn(useScheduleStore(),'refreshAll').mockResolvedValue()
})
afterEach(() => {
  app?.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

async function editor(event: api.EventDetail | null = null, viewed = event?.date, saved = vi.fn()) {
  if (event) vi.mocked(api.getEvent).mockResolvedValue(event)
  app = createApp(EventDetailCard, {
    eventId: event?.id ?? null,
    newSlot: event ? null : { date, start_time:'13:00',end_time:'14:00' },
    occurrenceDate: viewed ?? null, onSaved: saved,
  })
  app.use(pinia)
  app.mount('#root')
  await vi.waitFor(() => expect(el('#event-edit-title')).toBeTruthy())
  if (!event) await input('#event-edit-title','通报会')
  else el('details summary').click()
  await nextTick()
}

describe('日历上创建与修改日程', () => {
  it('重复次数和提醒分钟独立，保存提醒也收下尚未点添加的分钟数', async () => {
    const event = { ...row, recur_rrule:'FREQ=WEEKLY;COUNT=4', remind_offsets:[30] }
    vi.mocked(api.updateEvent).mockResolvedValue({ ...event, remind_offsets:[30,85] })
    await editor(event)
    el('.reminder-editor').closest('details')!.open = true
    await input('.custom-reminder input','85')
    el('#event-reminder-save').click()
    expect(api.updateEvent).toHaveBeenCalledWith(8, { remind_offsets:[30,85], reminder_time:null })
    await vi.waitFor(() => expect(text()).toContain('日程提醒已保存'))
    expect(el<HTMLInputElement>('#event-repeat-count').value).toBe('4')
    expect(el<HTMLInputElement>('.custom-reminder input').value).toBe('')
    el('input[value="85"]').click()
    await nextTick()
    expect(text()).not.toContain('日程提醒已保存')
  })
  it('刚刚保存后的修改或关闭提醒清除旧回执，重复添加同一提前量不叠加', async () => {
    await editor(row)
    el('#event-reminder-save').click()
    await vi.waitFor(() => expect(text()).toContain('日程提醒已保存'))
    await input('.custom-reminder input','15')
    expect(text()).not.toContain('日程提醒已保存')
    el('#event-reminder-save').click()
    expect(api.updateEvent).toHaveBeenLastCalledWith(8, { remind_offsets:[15], reminder_time:null })
    await vi.waitFor(() => expect(text()).toContain('日程提醒已保存'))
    el('.custom-reminder button:last-child').click()
    await nextTick()
    expect(text()).not.toContain('日程提醒已保存')
    el('#event-reminder-save').click()
    expect(api.updateEvent).toHaveBeenLastCalledWith(8, { remind_offsets:[], reminder_time:null })
  })
  it('全天新日程输入自定义分钟时就展示必填时刻，填写后可直接保存', async () => {
    await editor()
    await input('#event-edit-start','')
    await input('#event-edit-end','')
    await input('.custom-reminder input','0')
    expect(el<HTMLFormElement>('.event-editor').checkValidity()).toBe(false)
    await input('[aria-label="全天日程提醒时间"]','09:00')
    el('#event-edit-save').click()
    expect(api.createEvent).toHaveBeenCalledWith(expect.objectContaining({
      remind_offsets:[0], reminder_time:'09:00', start_time:null,
    }))
  })
  it('已有八个日程提醒时保留用户输入，移除一项后可再保存', async () => {
    await editor({ ...row, remind_offsets:[0,1,2,3,4,5,6,7] })
    await input('.custom-reminder input','42')
    el('#event-reminder-save').click()
    await nextTick()
    expect(api.updateEvent).not.toHaveBeenCalled()
    expect(text()).toContain('最多设置 8 个提醒时间')
    el('input[value="6"]').click()
    await nextTick()
    el('#event-reminder-save').click()
    expect(api.updateEvent).toHaveBeenCalledWith(8, { remind_offsets:[0,1,2,3,4,5,7,42], reminder_time:null })
  })
  it('单次日程沿用原请求，不写入重复规则', async () => {
    await editor()
    el('#event-edit-save').click()
    expect(api.createEvent).toHaveBeenCalledOnce()
    expect(vi.mocked(api.createEvent).mock.calls[0][0]).not.toHaveProperty('recur_rrule')
  })
  it('从预填时段创建每两周一次的会议，按次数结束，提醒随系列保存', async () => {
    await editor()
    await input('#event-repeat','biweekly')
    await input('#event-repeat-count','6')
    el<HTMLInputElement>('input[type=checkbox][value="15"]').click()
    await nextTick()
    expect(text()).toContain('共 6 次')
    el('#event-edit-save').click()
    expect(api.createEvent).toHaveBeenCalledWith(expect.objectContaining({
      title:'通报会', date, start_time:'13:00', end_time:'14:00',
      recur_rrule:'FREQ=WEEKLY;INTERVAL=2;COUNT=6', remind_offsets:[15],
    }))
  })
  it('更改系列次数仅提交重复规则', async () => {
    await editor({ ...row, recur_rrule: 'FREQ=WEEKLY;COUNT=3' })
    expect(el<HTMLSelectElement>('#event-repeat')?.value).toBe('weekly')
    await input('#event-repeat-count','4')
    el('#event-edit-save').click()
    expect(api.updateEvent).toHaveBeenCalledWith(8, { recur_rrule:'FREQ=WEEKLY;COUNT=4' })
  })
  it('取消系列重复会明确标明保留开始日期，撤销回到原规则', async () => {
    await editor({ ...row, recur_rrule:'FREQ=DAILY;COUNT=5' })
    await input('#event-repeat','none')
    expect(text()).toContain('只保留 2026-12-28')
    el('.event-edit-actions .btn-dismiss').click()
    await nextTick()
    expect(el<HTMLSelectElement>('#event-repeat').value).toBe('daily')
    expect(el<HTMLInputElement>('#event-repeat-count').value).toBe('5')
    expect(api.updateEvent).not.toHaveBeenCalled()
  })
  it('修改导入课表时保留复杂规则及原周次说明', async () => {
    await editor({ ...row, repeat_note:'双周课（第 2–16 周）',
      recur_rrule:'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;UNTIL=20270601' })
    expect(el('#event-repeat')).toBeNull()
    expect(text()).toContain('双周课')
    await input('#event-edit-location','北楼 202')
    el('#event-edit-save').click()
    expect(api.updateEvent).toHaveBeenCalledWith(8, { location:'北楼 202' })
  })
  it('显示冲突日程名称，首尾相接不算重叠，编辑时排除自己', async () => {
    await editor(row)
    await input('#event-edit-end','15:30')
    expect(text()).not.toContain('重叠')
    vi.mocked(api.getAgenda).mockResolvedValue([{ ...occurrence,date:'2026-12-29', title:'演示',event_id:99 }])
    await input('#event-edit-date','2026-12-29')
    await vi.waitFor(() => expect(text()).toContain('与「演示」重叠'))
    await input('#event-edit-start','15:00')
    expect(text()).not.toContain('重叠')
  })
  it('检查后续场次的冲突，调整时刻不重复读取，改为单次后清空后续冲突', async () => {
    vi.mocked(api.previewSeries).mockResolvedValue({
      dates: [date,'2027-01-11','2027-01-25'],
      busy: [{ date:'2027-01-11', title:'后续答辩',start_time:'13:40',end_time:'15:00' }],
    })
    await editor()
    await input('#event-repeat','biweekly')
    await vi.waitFor(() => expect(text()).toContain('与「后续答辩」重叠'))
    expect(text()).toContain('已检查 3 次')
    expect(text()).toContain('2027-01-25')
    await input('#event-edit-end','13:40')
    expect(text()).not.toContain('后续答辩')
    await input('#event-edit-end','14:30')
    expect(text()).toContain('后续答辩')
    expect(api.previewSeries).toHaveBeenCalledOnce()
    await input('#event-repeat','none')
    expect(text()).not.toContain('后续答辩')
  })
  it('编辑后续场次时从查看日检查，改了开始日期后详情与日历都定位到新首日', async () => {
    const series = { ...row, recur_rrule:'FREQ=WEEKLY;COUNT=5' }
    const saved = vi.fn()
    await editor(series, '2027-01-18', saved)
    await vi.waitFor(() => expect(api.previewSeries).toHaveBeenCalledWith(date, series.recur_rrule, '2027-01-18', 8))
    expect(text()).toContain('1 月 18 日')
    await input('#event-edit-date','2027-02-02')
    const moved = { ...series, date:'2027-02-02' }
    vi.mocked(api.updateEvent).mockResolvedValue(moved)
    el('#event-edit-save').click()
    await vi.waitFor(() => expect(text()).toContain('2 月 2 日'))
    expect(saved).toHaveBeenCalledWith(moved, moved.date)
    expect(text()).not.toContain('1 月 18 日')
    await input('#event-edit-location','小会议室')
    expect(text()).not.toContain('整个系列已更新')
  })
  it('预览仍在返回时切回单次不显示过期结果', async () => {
    let finish!: (v: api.SeriesPreview) => void
    vi.mocked(api.previewSeries).mockReturnValue(new Promise(resolve => { finish = resolve }))
    await editor()
    await input('#event-repeat','weekly')
    expect(text()).toContain('正在检查')
    await input('#event-repeat','none')
    finish({ dates: [date], busy: [{title:'过期',date,start_time:'13:00',end_time:'14:00'}] })
    await nextTick()
    expect(text()).not.toContain('过期')
    expect(text()).not.toContain('正在检查')
  })
  it('选择每月 31 日时说明短月份会跳过，清空次数为持续重复', async () => {
    await editor()
    await input('#event-edit-date','2026-12-31')
    await input('#event-repeat','monthly')
    await input('#event-repeat-count','')
    expect(text()).toContain('跳过')
    el('#event-edit-save').click()
    expect(api.createEvent).toHaveBeenCalledWith(expect.objectContaining({ recur_rrule:'FREQ=MONTHLY' }))
  })
})

describe('日历空白时段选择', () => {
  it('周视图按日期选时段，键盘每次向后 15 分钟，已有日程按钮仍走详情', async () => {
    const schedule = useScheduleStore()
    schedule.agenda.week.anchor = date
    schedule.agenda.week.items = [occurrence]
    const select = vi.fn(), open = vi.fn()
    app = createApp(PaperCalendar, { onCreate: select, onOpen: open })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    const second = '.week .col[data-day="2026-12-29"] .slot-target'
    expect(document.querySelectorAll('.slot-target')).toHaveLength(7)
    el('.course').click()
    expect(open).toHaveBeenCalledOnce()
    expect(select).not.toHaveBeenCalled()
    el(second).focus()
    key(second,'ArrowDown')
    await nextTick()
    el(second).click()
    expect(select).toHaveBeenCalledWith({date:'2026-12-29',start_time:'09:15',end_time:'09:45'})
  })
  it('单日跨时段向上拖动、Esc 取消和最下方单击都不会超出 08–21 时', async () => {
    const schedule = useScheduleStore()
    schedule.agenda.day.anchor = date
    const select = vi.fn()
    app = createApp(PaperDayView, { onCreate: select })
    app.use(pinia)
    app.mount('#root')
    await nextTick()
    const target = el('.slot-target')
    expect(target).toBeTruthy()
    Object.assign(target, { setPointerCapture: vi.fn(), releasePointerCapture:vi.fn() })
    vi.spyOn(target,'getBoundingClientRect').mockReturnValue(new DOMRect(0,0,400,780))
    function pointer(name: string, clientY: number) {
      target.dispatchEvent(new MouseEvent('pointer'+name,{ bubbles:true, clientY, button:0 }))
    }
    pointer('down',210)
    pointer('move',120)
    pointer('up',120)
    expect(select).toHaveBeenCalledWith({date,start_time:'10:00',end_time:'11:30'})
    pointer('down',405)
    key('.slot-target','Escape')
    pointer('up',445)
    expect(select).toHaveBeenCalledOnce()
    pointer('down',779)
    pointer('up',779)
    expect(select).toHaveBeenLastCalledWith({date,start_time:'20:45',end_time:'21:00'})
  })
})
