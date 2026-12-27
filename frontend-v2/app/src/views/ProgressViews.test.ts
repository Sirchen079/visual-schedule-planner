// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createApp, nextTick, type App, type Component } from 'vue'
import GoalsView from './GoalsView.vue'
import HabitsView from './HabitsView.vue'
import * as goals from '../api/goals'
import * as habits from '../api/habits'
import * as tasks from '../api/tasks'
import { useLocalClock } from '../stores/clock'
import { useGoalsStore } from '../stores/goals'

const habit: habits.Habit = {
  id: 3, name: '阅读', notes: '外文原著', period: 'weekly', target_count: 3, color: '#005588',
  status: { period_count: 3, today_count: 0, done_today: false, streak: 2 },
  recent_logs: [{ date: '2026-12-26', count: 3 }],
}
const linked: goals.KeyResult = {
  id: 12, goal_id: 7, title: '书目', unit: '次', link: '阅读', target_value: 4, current_value: 1,
  kind: 'habit_checkins', habit_id: 3,
}
const goal: goals.Goal = {
  id: 7, title: '读四本书', notes: '', status: 'active', start_date: '2026-12-01',
  end_date: '2026-12-31', key_results: [linked],
}

let app: App
let pinia: ReturnType<typeof createPinia>
const el = <T extends HTMLElement = HTMLElement>(selector: string) => document.querySelector<T>(selector)!
async function click(selector: string) {
  el(selector).click()
  await nextTick()
}
async function enter(selector: string, value: string, event = 'input') {
  const field = el<HTMLInputElement>(selector)
  field.value = value
  field.dispatchEvent(new Event(event, { bubbles: true }))
  await nextTick()
}
async function mount(view: Component, path: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/habits', component: HabitsView }, { path: '/goals', component: GoalsView },
    { path: '/trash', component: view },
  ] })
  await router.push(path)
  await router.isReady()
  app = createApp(view)
  app.use(pinia).use(router).mount('#root')
  await vi.waitFor(() => expect(el('article')).toBeTruthy())
  return router
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  useLocalClock().now = new Date(2026, 11, 27, 13)
  document.body.innerHTML = '<header id="head-actions"></header><div id="root"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(habits, 'listHabits').mockImplementation(async () => [structuredClone(habit)])
  vi.spyOn(goals, 'listGoals').mockImplementation(async () => [structuredClone(goal)])
})
afterEach(() => {
  app?.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('习惯进度', () => {
  it('按周展示达标与连续周数，点昨天支持补记及单次撤销', async () => {
    const save = vi.spyOn(habits, 'checkIn').mockResolvedValue({ id: 2, habit_id: 3, date: '2026-12-26', count: 4 })
    const undo = vi.spyOn(habits, 'uncheckHabit').mockResolvedValue({ ok: true })
    await mount(HabitsView, '/habits?habit=3')
    expect(document.activeElement).toBe(el('article'))
    expect(el('.hv-note').textContent).toContain('1 / 1')
    expect(el('article').textContent).toContain('本周 3/3 次今日 0 次连续 2 周')
    expect(el('.hc-actions button:nth-child(2)')).toBeNull()
    expect(document.querySelectorAll('.strip-dot')).toHaveLength(14)
    await click('[aria-label="阅读 2026-12-26，3 次"]')
    expect(el('.day-total').textContent).toContain('2026-12-26 · 已记 3 次')
    vi.mocked(habits.listHabits).mockResolvedValueOnce([{ ...habit, recent_logs: [{ date: '2026-12-26', count: 4 }] }])
    await click('dialog .submit')
    await vi.waitFor(() => expect(el('.day-total').textContent).toContain('已记 4 次'))
    expect(save).toHaveBeenCalledWith(3, '2026-12-26')
    await vi.waitFor(() => expect(el('dialog .dialog-actions button:enabled')).toBeTruthy())
    await click('dialog .dialog-actions button')
    expect(undo).toHaveBeenCalledWith(3, '2026-12-26')
    await vi.waitFor(() => expect(el('.day-total').textContent).toContain('已记 3 次'))
  })

  it('修改周期后重算，撤销删除恢复名称、打卡点和焦点', async () => {
    const api = vi.spyOn(habits, 'updateHabit').mockResolvedValue({
      ...habit, name: '摘抄', period: 'daily', target_count: 1,
      status: { period_count: 0, today_count: 0, streak: 1, done_today: false },
    })
    vi.spyOn(habits, 'deleteHabit').mockResolvedValue()
    const restore = vi.spyOn(habits, 'restoreHabit').mockResolvedValue(habit)
    await mount(HabitsView, '/habits')
    await click('[aria-label="编辑习惯 阅读"]')
    expect(document.activeElement).toBe(el('#habit-form [data-focus]'))
    await enter('#habit-form [data-focus]', '摘抄')
    await enter('#habit-form select', 'daily', 'change')
    await enter('#habit-form input[type=number]', '1')
    await click('dialog .submit')
    await vi.waitFor(() => expect(el('.hc-count').textContent).toContain('今日 0/1 次'))
    expect(api).toHaveBeenCalledWith(3, { name: '摘抄', period: 'daily', target_count: 1, notes: '外文原著' })
    await click('[aria-label="删除习惯 摘抄"]')
    await vi.waitFor(() => expect(el('.record-feedback')).toBeTruthy())
    expect(el('article')).toBeNull()
    vi.mocked(habits.listHabits).mockResolvedValueOnce([{ ...habit, name: '摘抄' }])
    await click('.record-feedback button')
    await vi.waitFor(() => expect(el('.habit-card.located')).toBeTruthy())
    expect(restore).toHaveBeenCalledWith(3)
    expect(document.activeElement).toBe(el('article'))
    expect(el('[aria-label="摘抄 2026-12-26，3 次"]')).toBeTruthy()
  })
})

describe('目标与关键结果', () => {
  it('切到其他列表后再次搜索同一目标会重新定位，归档后也能直接找回', async () => {
    vi.spyOn(goals, 'updateGoal').mockResolvedValue({ ...goal, status: 'archived' })
    const router = await mount(GoalsView, '/goals?goal=7')
    await click('.gv-head button:last-child')
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/goals'))
    expect(el('.goal-card')).toBeNull()
    await router.push('/goals?goal=7')
    await vi.waitFor(() => expect(document.activeElement).toBe(el('.goal-card')))
    await click('.gc-actions button:nth-child(3)')
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/goals'))
    await router.push('/goals?goal=7')
    await vi.waitFor(() => expect(el('.gc-status')?.textContent).toBe('已归档'))
    expect(document.activeElement).toBe(el('.goal-card'))
  })

  it('自动计数只能查看；打开归档目标、恢复并定位，不再停在空列表', async () => {
    vi.mocked(goals.listGoals).mockResolvedValue([{ ...goal, status: 'archived' }])
    const api = vi.spyOn(goals, 'updateGoal').mockResolvedValue(goal)
    await mount(GoalsView, '/goals?goal=7')
    expect(el('.gv-head button:last-child').getAttribute('aria-pressed')).toBe('true')
    expect(el('.gc-overall .pct').textContent).toBe('25%')
    expect(el('.kr-input input')).toBeNull()
    await click('.gc-actions button:nth-child(2)')
    await vi.waitFor(() => expect(el('.gc-status')?.textContent).toBe('进行中'))
    expect(api).toHaveBeenCalledWith(7, { status: 'active' })
    expect(el('.kr-input input')).toBeNull()
    expect(el('.kr-title a').getAttribute('href')).toContain('/habits?habit=3')
    expect(document.activeElement).toBe(el('.goal-card'))
  })

  it('已删除的关联习惯指向回收站中的原记录', async () => {
    vi.mocked(goals.listGoals).mockResolvedValue([{ ...goal, key_results: [
      { ...linked, habit_deleted: true, current_value: 0 },
    ] }])
    await mount(GoalsView, '/goals')
    expect(el('.kr-title a').getAttribute('href')).toContain('/trash?habit=3')
    expect(el('.kr-title a').textContent).toContain('恢复')
  })

  it('同名习惯按编号关联并使用服务返回的真实进度，创建时不触发手动写值', async () => {
    vi.mocked(habits.listHabits).mockResolvedValue([{ ...habit, id: 2 }, habit])
    vi.mocked(goals.listGoals).mockResolvedValue([{ ...goal, key_results: [] }])
    const create = vi.spyOn(goals, 'createKeyResult').mockResolvedValue(linked)
    const update = vi.spyOn(goals, 'updateKeyResult')
    await mount(GoalsView, '/goals')
    await click('.gc-actions button')
    await enter('#kr-form [data-focus]', ' 书目 ')
    await enter('#kr-form select', 'habit_checkins', 'change')
    await vi.waitFor(() => expect(el('#kr-form select[required]')).toBeTruthy())
    expect(el<HTMLButtonElement>('dialog .submit').disabled).toBe(true)
    await enter('#kr-form select[required]', '3', 'change')
    await enter('#kr-form input[type=number]', '4')
    await click('dialog .submit')
    await vi.waitFor(() => expect(el('.kr-input output')?.textContent).toBe('1'))
    expect(create).toHaveBeenCalledWith(7, {
      title: '书目', kind: 'habit_checkins', unit: '次', target_value: 4, link: '阅读', habit_id: 3,
    })
    expect(update).not.toHaveBeenCalled()
    expect(el('.gc-overall .pct').textContent).toBe('25%')
  })

  it('支持任务标签和手动进度，写入失败保留原值并提示', async () => {
    const manual = { ...linked, id: 9, kind: 'manual', habit_id: null, link: '', current_value: 1 }
    const tag = { ...linked, id: 11, habit_id: null, title: '稿件', unit: '项', kind: 'tag_task_count', link: '写作' }
    vi.mocked(goals.listGoals).mockResolvedValue([{ ...goal, key_results: [manual] }])
    vi.spyOn(tasks, 'listTags').mockResolvedValue(['写作'])
    const create = vi.spyOn(goals, 'createKeyResult').mockResolvedValue(tag)
    vi.spyOn(goals, 'updateKeyResult').mockRejectedValue(new Error('无法写入'))
    await mount(GoalsView, '/goals')
    await click('.gc-actions button')
    await enter('#kr-form [data-focus]', '稿件')
    await enter('#kr-form select', 'tag_task_count', 'change')
    await vi.waitFor(() => expect(el('#goal-tags option')).toBeTruthy())
    await enter('#kr-form input[list]', ' 写作 ')
    await click('dialog .submit')
    await vi.waitFor(() => expect(el('dialog')).toBeNull())
    expect(create).toHaveBeenCalledWith(7, {
      title: '稿件', kind: 'tag_task_count', unit: '项', target_value: 100, link: '写作',
    })
    await enter('.kr-input input', '4', 'change')
    await vi.waitFor(() => expect(el('[role=alert]')?.textContent).toContain('无法写入'))
    expect(el<HTMLInputElement>('.kr-input input').value).toBe('1')
    expect(useGoalsStore().pendingKrs).toEqual([])
  })
})
