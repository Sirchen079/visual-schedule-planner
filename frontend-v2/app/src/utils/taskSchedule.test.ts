import { describe, expect, it } from 'vitest'
import { slotOptions, nextPlanDate } from './taskSchedule'

const fullDay = [{ start:'09:00', end:'18:00', minutes:540 }]
const blocks = [
  { start:'09:05', end:'09:25', minutes:20 },
  { start:'09:40', end:'11:00', minutes:80 },
  { start:'13:00', end:'14:00', minutes:60 },
]

describe('空闲时段与截止时间', () => {
  it('截止前不足一次估时，仍优先提供能在截止前做完的部分', () => {
    const options = slotOptions(blocks, 45, '10:10')
    expect(options.short).toBe(true)
    expect(options.late).toBe(false)
    expect(options.choices.map(c => [c.start_time,c.end_time])).toEqual([
      ['09:05','09:25'], ['09:40','10:10'],
    ])
    expect(blocks[1].minutes).toBe(80)
  })

  it('刚好能完成，给出完整时长，避开较短的空档', () => {
    const options = slotOptions(blocks, 45, '10:25')
    expect(options.short).toBe(false)
    expect(options.choices.map(c => c.end_time)).toEqual(['10:25'])
  })

  it('过了截止分钟，仍可安排后续工作但明确标为逾期时段', () => {
    const options = slotOptions(blocks, 45, '09:00')
    expect(options.late).toBe(true)
    expect(options.choices.map(c => c.start_time)).toEqual(['09:40','13:00'])
    expect(slotOptions([], 45, '09:00').late).toBe(false)
  })

  it('一天只有一个长空档时可选上午、下午或末段，不改变原工作时段', () => {
    expect(slotOptions(fullDay, 45).choices.map(c => c.start_time)).toEqual(['09:00','14:00','17:15'])
    expect(slotOptions(fullDay, 45, '11:45').choices.map(c => c.end_time)).toEqual(['09:45','10:45','11:45'])
    expect(fullDay[0].end).toBe('18:00')
  })

  it('跨年连续两天已有排期，会跳过这两天', () => {
    expect(nextPlanDate('2026-12-31',[{date:'2027-01-01'},{date:'2026-12-31'}])).toBe('2027-01-02')
  })
})
