import { describe, it, expect } from 'vitest'
import { remainingSlots, todayEntries } from './today'
import { axisInterval } from './eventPlacement'

const day = '2026-09-11'
const slots = [{ start: '09:00', end: '12:00', minutes: 180 }, { start: '13:30', end: '18:00', minutes: 270 }]

describe('今天剩余的工作时段', () => {
  it('从当前时刻算起，刚好 30 分钟也显示，过去和不足 30 分钟的空档不再显示', () => {
    expect(remainingSlots(slots, 480)).toEqual(slots)
    expect(remainingSlots(slots, 10 * 60 + 7)).toEqual([{ start: '10:07', end: '12:00', minutes: 113 }, slots[1]])
    expect(remainingSlots(slots, 720)).toEqual([slots[1]])
    expect(remainingSlots(slots, 1050)).toEqual([{ start: '17:30', end: '18:00', minutes: 30 }])
    expect(remainingSlots(slots, 1051)).toEqual([])
    expect(remainingSlots(slots, 1090)).toEqual([])
    expect(slots[0]?.start).toBe('09:00')
  })

  it('只有开始时间的日程保留时间轴标记，不推测结束时刻', () => {
    const [item] = todayEntries([{ title: '听讲座', kind: 'event', start_time: '10:00' }], day, 660)
    expect(item.state).toBe('open')
    expect(item.end).toBeNull()
    expect(axisInterval(item.source)?.openEnd).toBe(true)
  })

  it('分开统计已完成、过截止时间、进行中和未定时间，按开始时间找下一项', () => {
    const items = todayEntries([
      { title: '截止', kind: 'task_due', task_status: 'todo', start_time: '09:00' },
      { title: '晚上', kind: 'event', start_time: '19:00' },
      { title: '完成', kind: 'task_due', task_status: 'done' },
      { title: '全天', kind: 'event' },
      { title: '学习', kind: 'event', start_time: '12:15', end_time: '15:00' },
      { title: '午餐', kind: 'event', start_time: '11:00', end_time: '12:00' },
      { title: '午休', kind: 'task', start_time: '12:00', end_time: '12:15' },
    ], day, 720)
    expect(Object.fromEntries(items.map(item => [item.source.title, item.state]))).toEqual({
      截止: 'overdue', 晚上: 'upcoming', 完成: 'past', 全天: 'open', 学习: 'next', 午餐: 'past', 午休: 'now',
    })
  })
})
