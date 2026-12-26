import type { DayItem, EventOccurrence, FreeSlot } from '../api/schedule'
import { hmToMinutes, minutesToHm } from './date'
import { occurrenceKey, occurrenceTitle } from './eventPlacement'

/** 已过去的空闲不进入剩余时间。按钟面上的分钟计，和工作时间设置保持一致。 */
export function remainingSlots(slots: FreeSlot[], now: number, minimum = 30): FreeSlot[] {
  const result: FreeSlot[] = []
  for (const slot of slots) {
    const start = hmToMinutes(slot.start)
    const end = hmToMinutes(slot.end)
    if (start === null || end === null) continue
    const from = Math.max(start, now)
    if (end - from >= minimum) result.push({ start: minutesToHm(from), end: slot.end, minutes: end - from })
  }
  return result
}

export type TodayState = 'past' | 'now' | 'next' | 'upcoming' | 'overdue' | 'open'
export function todayEntries(rows: DayItem[], day: string, now: number) {
  let assigned = false
  return rows.map(item => {
    const source: EventOccurrence = {
      ...item, date: item.date ?? day, event_id: item.event_id ?? null,
      start_time: item.start_time ?? null, end_time: item.end_time ?? null,
      location: item.location ?? '', category: item.category ?? '',
    }
    return {
      source, key: occurrenceKey(source), title: occurrenceTitle(source), location: source.location,
      start: source.start_time ?? '', end: source.end_time,
      startMin: item.start_time ? hmToMinutes(item.start_time) : null,
      endMin: item.end_time ? hmToMinutes(item.end_time) : null,
    }
  }).sort((a, b) => (a.startMin ?? 1440) - (b.startMin ?? 1440))
    .map(item => {
      const { source, startMin, endMin } = item
      let state: TodayState
      if (source.task_status === 'done') state = 'past'
      else if (endMin !== null && endMin <= now) state = 'past'
      else if (startMin === null) state = 'open'
      else if (startMin <= now) {
        if (source.kind === 'task_due') state = startMin < now ? 'overdue' : 'now'
        else state = endMin !== null ? 'now' : 'open'
      } else if (!assigned) {
        assigned = true
        state = 'next'
      } else state = 'upcoming'
      return { ...item, state }
    })
}
