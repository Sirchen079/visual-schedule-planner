/** 今日按次累加。周期达标与当天次数分开计算，补记历史后从本机重读连续纪录。 */
import { defineStore } from 'pinia'
import type { Habit, HabitLog } from '../api/habits'
import { checkIn, createHabit, deleteHabit, listHabits, normalizeHabit, uncheckHabit, updateHabit } from '../api/habits'
import { addDays, toIsoDate } from '../utils/date'

/**
 * logs → {date: count} 映射（打卡带渲染直接查表）。
 */
export function logsToCountMap(logs: HabitLog[]): Record<string, number> {
  const map: Record<string, number> = {}
  for (const l of logs) map[l.date] = l.count
  return map
}

/** 近 N 天（含今天）的 ISO 日期序列，升序。 */
export function recentDays(todayIso: string, days: number): string[] {
  return Array.from({ length: days }, (_, i) => addDays(todayIso, i - (days - 1)))
}

export function isAchieved(habit: Habit): boolean {
  return habit.status.period_count >= habit.target_count
}

function countToday(habit: Habit, count: number) {
  const s = habit.status
  const completed = isAchieved(habit)
  s.period_count += count - s.today_count
  s.today_count = count
  s.done_today = count >= habit.target_count
  if (completed !== isAchieved(habit)) s.streak = Math.max(0, s.streak + (completed ? -1 : 1))
}

export const useHabitsStore = defineStore('habits', {
  state: () => ({
    items: null as Habit[] | null,
    loading: false,
    revision: 0,
    /** 打卡/撤销进行中的习惯 id（视图禁用按钮） */
    pendingIds: [] as number[],
    /** 各习惯近 14 天打卡带（habitId → {date: count}） */
    logsByHabit: {} as Record<number, Record<string, number>>,
    error: null as string | null,
    actionError: null as string | null,
    lastRefreshedAt: null as number | null,
  }),

  actions: {
    async load(): Promise<void> {
      const id = ++this.revision
      this.loading = true
      this.error = null
      try {
        const items = await listHabits()
        if (id !== this.revision) return
        this.items = items
        this.logsByHabit = Object.fromEntries(items.map(habit => [habit.id, logsToCountMap(habit.recent_logs ?? [])]))
        this.lastRefreshedAt = Date.now()
      } catch (e) {
        if (id === this.revision) this.error = e instanceof Error ? e.message : '习惯加载失败'
      } finally {
        if (id === this.revision) this.loading = false
      }
    },

    async refreshAll(): Promise<void> {
      if (this.items !== null) await this.load()
    },

    async update(id: number, input: Parameters<typeof updateHabit>[1]): Promise<boolean> {
      this.actionError = null
      try {
        const updated = normalizeHabit(await updateHabit(id, input))
        const habit = this.items?.find(h => h.id === id)
        if (habit) Object.assign(habit, updated)
        return true
      } catch (e) {
        this.actionError = e instanceof Error ? e.message : '习惯修改失败'
        return false
      }
    },

    async create(input: Parameters<typeof createHabit>[0]): Promise<Habit | null> {
      this.actionError = null
      try {
        // 创建响应可能缺少 status，补充初始状态以满足视图要求。
        const habit = normalizeHabit(await createHabit(input))
        this.items = [...(this.items ?? []), habit]
        this.logsByHabit[habit.id] = {}
        return habit
      } catch (e) {
        this.actionError = e instanceof Error ? e.message : '习惯创建失败'
        return null
      }
    },

    async remove(habitId: number): Promise<boolean> {
      const items = this.items
      const idx = items?.findIndex((h) => h.id === habitId) ?? -1
      if (!items || idx < 0) return true
      const removed = items.splice(idx, 1)[0]
      const { [habitId]: _removedLogs, ...restLogs } = this.logsByHabit
      this.logsByHabit = restLogs
      this.actionError = null
      try {
        await deleteHabit(habitId)
        return true
      } catch (e) {
        items.splice(idx, 0, removed)
        this.logsByHabit = { ...this.logsByHabit, [habitId]: _removedLogs }
        this.actionError = e instanceof Error ? e.message : '习惯删除失败'
        return false
      }
    },

    checkInToday(habitId: number) {
      return this.record(habitId, toIsoDate(new Date()), 1)
    },

    uncheckToday(habitId: number) {
      return this.record(habitId, toIsoDate(new Date()), -1)
    },

    async record(habitId: number, day: string, delta: 1 | -1): Promise<boolean> {
      const habit = this.items?.find(h => h.id === habitId)
      if (!habit || this.pendingIds.includes(habitId)) return false
      const today = day === toIsoDate(new Date())
      const previous = { ...habit.status }
      const count = today ? previous.today_count : this.logsByHabit[habitId]?.[day] ?? 0
      if (!count && delta < 0) return false
      this.pendingIds.push(habitId)
      this.actionError = null
      if (today) countToday(habit, count + delta)
      try {
        let actual = count - 1
        if (delta > 0) actual = (await checkIn(habitId, day)).count
        else await uncheckHabit(habitId, day)
        const logs = this.logsByHabit[habitId] ?? {}
        if (actual) logs[day] = actual
        else delete logs[day]
        this.logsByHabit[habitId] = logs
        if (today && this.items?.includes(habit)) countToday(habit, actual)
        else await this.load()
        return true
      } catch (e) {
        if (today) habit.status = previous
        const info = e instanceof Error ? e.message : '请重试'
        this.actionError = `「${habit.name}」${delta === 1 ? '打卡' : '撤销'}未保存，${info}`
        return false
      } finally {
        this.pendingIds = this.pendingIds.filter(id => id !== habitId)
      }
    },
  },
})
