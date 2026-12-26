import type { EventOccurrence, FreeSlot, ScheduleEntry } from '../api/schedule'
import type { Task } from '../api/tasks'
import { addDays, hmToMinutes, minutesToHm } from './date'

export type PlanTarget = { date: string; slot?: FreeSlot }
export type PlanDraft = { date: string; start_time: string; end_time: string; note: string }
export type SavedPlan = { entry: ScheduleEntry; title: string }

/** 同一任务每天只有一条排期。新增默认从选定日往后找，保留已有排期。 */
export function nextPlanDate(date: string, entries: Pick<ScheduleEntry, 'date'>[]) {
  const days = new Set(entries.map(entry => entry.date))
  while (days.has(date)) date = addDays(date, 1)
  return date
}

export function planTime(entry: Pick<ScheduleEntry, 'start_time' | 'end_time'>) {
  const { start_time: start, end_time: end } = entry
  if (!start && !end) return '时间未定'
  if (!start) return `${end} 结束`
  return end ? `${start}–${end}` : `${start} 开始`
}

export function planDuration(start?: string | null, end?: string | null) {
  const a = hmToMinutes(start ?? '')
  const b = hmToMinutes(end ?? '')
  return a !== null && b !== null && b > a ? b - a : null
}

export function fitSlot(slot: FreeSlot, duration: number) {
  const minutes = Math.min(slot.minutes, duration)
  return { start_time: slot.start, end_time: minutesToHm(hmToMinutes(slot.start)! + minutes) }
}

/** 空档分散时每段给一个起点。只有一个长空档时也可选中段或靠近结束的时段。 */
export function slotOptions(free: FreeSlot[], duration: number, dueTime?: string | null) {
  const deadline = hmToMinutes(dueTime ?? '')
  const timely = deadline === null || !dueTime ? free : free.flatMap(slot => {
    if (slot.end <= dueTime) return [slot]
    const minutes = deadline - hmToMinutes(slot.start)!
    return minutes > 0 ? [{ start: slot.start, end: dueTime, minutes }] : []
  })
  const late = timely.length === 0 && free.length > 0
  const available = late ? free : timely
  const full = available.filter(slot => slot.minutes >= duration)
  const slots = full.length ? full : available
  const choices = slots.map(slot => ({ ...fitSlot(slot, duration), slot }))
  if (full.length === 1) {
    const slot = full[0]
    const first = hmToMinutes(slot.start)!
    const last = hmToMinutes(slot.end)! - duration
    const gap = Math.max(30, duration)
    const add = (minutes: number) => choices.push({
      start_time: minutesToHm(minutes), end_time: minutesToHm(minutes + duration), slot,
    })
    const afternoon = 14 * 60
    const middle = first + gap <= afternoon && afternoon + gap <= last
      ? afternoon : Math.round((first + last) / 60) * 30
    if (middle - first >= gap && last - middle >= gap) add(middle)
    if (last - first >= gap) add(last)
  }
  return { choices, short: !full.length, late, single: slots.length === 1 ? slots[0] : undefined }
}

/** 截止、开始等日期节点不占用整段时间。相邻的两个时段可以首尾相接。 */
export function overlapping(items: EventOccurrence[], draft: Omit<PlanDraft, 'note'>, editing?: number) {
  const { start_time: start, end_time: end } = draft
  if (!start || !end || end <= start) return []
  return items.filter(item => item.date === draft.date && (editing == null || item.entry_id !== editing) &&
    item.start_time && item.end_time && item.start_time < end && item.end_time > start)
}

export function planTimingNote(task: Task, draft: PlanDraft) {
  const due = task.due_date?.slice(0, 10)
  const begins = task.start_date?.slice(0, 10)
  if (due && (draft.date > due || (draft.date === due && task.due_time &&
    (draft.end_time || draft.start_time) > task.due_time))) {
    return '这次排期晚于任务截止时间。保存排期不会更改截止时间。'
  }
  if (begins && draft.date < begins) return '这次排期早于任务开始日期。'
  return ''
}
