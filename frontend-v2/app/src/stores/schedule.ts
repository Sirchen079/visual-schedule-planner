/** 日程状态：统一管理当天日程、日周月视图、冲突和空闲时段。
 * 日历通过 /agenda 获取日程、任务排期与日期节点，再按日期分组。
 * AI 执行结束后刷新已加载数据，今日数据加载时同时更新冲突与空闲时段。 */
import { defineStore } from 'pinia'
import type { ConflictDay, ConflictItem, DayItem, EventOccurrence, FreeSlot } from '../api/schedule'
import { getAgenda, getConflicts, getDayView, getFreeSlots } from '../api/schedule'
import { repeatRuleText } from '../utils/recurrence'
import { addDays, addMonths, firstOfMonth, mondayOf, monthGridBounds, toIsoDate, weekDates } from '../utils/date'

/** 审批幽灵块（与对话审批卡共用状态）。end 为 null = 只约定了开始时间（仅开始标注）。 */
export interface GhostBlock {
  date: string
  title: string
  start: string
  end: string | null
  location: string | null
}

/** 投影到纸面上的幽灵块：带审批状态与图章文案。 */
export interface GhostProject extends GhostBlock {
  actionId: number
  outcome: 'approved' | 'denied' | 'expired' | null
  /** 待批准（未决）/ 已批准（等待落库实体化） */
  stamp: string
  /** 重复规则文案（审批 args 带 recur_rrule 时经 repeatRuleText 生成；无则 null 不显示） */
  repeatText: string | null
}

/** 审批账目条目的结构形状（与 run store 的 PendingApproval 结构兼容，避免跨 store 类型耦合）。 */
export interface LedgerEntryLike {
  actionId: number
  tool: string
  args: Record<string, unknown>
  outcome: 'approved' | 'denied' | 'expired' | null
}

export function groupOccurrencesByDate(list: EventOccurrence[]): Record<string, EventOccurrence[]> {
  const by: Record<string, EventOccurrence[]> = {}
  for (const o of list) {
    ;(by[o.date] ??= []).push(o)
  }
  for (const k of Object.keys(by)) by[k].sort((a, b) => (a.start_time ?? '').localeCompare(b.start_time ?? ''))
  return by
}

export interface WeekSummary {
  /** 本周展开后的日程条数 */
  count: number
  /** 有日程的天数（0–7） */
  days: number
}

export function weekSummary(dates: string[], grouped: Record<string, EventOccurrence[]>): WeekSummary {
  let count = 0
  let days = 0
  for (const d of dates) {
    const n = grouped[d]?.length ?? 0
    count += n
    if (n > 0) days += 1
  }
  return { count, days }
}

/** 将待审批 create_event 调用投影为日历预览。
 * 支持带命名空间的工具名；日期参数为 day，时间兼容 start/end 别名。
 * 结束时间可缺（仅开始标注）；缺少日期或开始时间、或工具不匹配时返回 null。 */
export function ghostFromApproval(a: { tool: string; args: Record<string, unknown> } | null): GhostBlock | null {
  if (!a || !/create_event$/.test(String(a.tool))) return null
  const args = a.args
  const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null)
  const date = str(args['date']) ?? str(args['day'])
  const start = str(args['start_time']) ?? str(args['start'])
  if (!date || !start) return null
  return {
    date,
    title: str(args['title']) ?? '新日程',
    start,
    end: str(args['end_time']) ?? str(args['end']),
    location: str(args['location']),
  }
}

/**
 * 幽灵块投影：把审批账目（本 run 内请求过的全部 create_event 审批）画到纸面上。
 *
 * - 拒绝/过期 → 立即从纸面消失；
 * - 已批准但后端数据尚未刷新到前端（run 未到 done / refresh 未完成）→ 仍以虚线块存在，
 *   图章「已批准」，直到 expand 数据里出现同日同时刻的实体条目才算「转实体块」（自动隐去）；
 * - 待批准 → 图章「待批准」；多个待决/落地中事件可同时在纸面上并存投影。
 * - visibleDates 限定可见范围（当前周/当日/月网格）；传 null 表示不限。
 */
export function projectGhosts(
  ledger: LedgerEntryLike[] | null | undefined,
  byDate: Record<string, EventOccurrence[]>,
  visibleDates: string[] | null,
): GhostProject[] {
  const out: GhostProject[] = []
  for (const a of ledger ?? []) {
    if (a.outcome === 'denied' || a.outcome === 'expired') continue
    const g = ghostFromApproval(a)
    if (!g) continue
    if (visibleDates && !visibleDates.includes(g.date)) continue
    const materialized = (byDate[g.date] ?? []).some((o) => o.event_id != null && o.title === g.title && o.start_time === g.start && o.end_time === g.end)
    if (materialized) continue
    // 幽灵块的重复规则文案：审批 args 里的 recur_rrule → repeatRuleText（repeat_note
    // 优先、rrule 回退；args 无 repeat_note，AI create_event 不写该列——rrule 缺省则不显示）
    const rrule = typeof a.args['recur_rrule'] === 'string' ? (a.args['recur_rrule'] as string) : null
    out.push({
      ...g,
      actionId: a.actionId,
      outcome: a.outcome,
      stamp: a.outcome === 'approved' ? '已批准' : '待批准',
      repeatText: rrule ? repeatRuleText(null, rrule) : null,
    })
  }
  return out.sort((x, y) => x.date.localeCompare(y.date) || x.start.localeCompare(y.start))
}

export type CalendarMode = 'day' | 'week' | 'month'
const agendaView = () => ({
  anchor: '',
  items: [] as EventOccurrence[],
  loading: false,
  error: null as string | null,
  request: 0,
})
const agendaLabels = { day: '单日日程', week: '周日程', month: '月历' }

export const useScheduleStore = defineStore('schedule', {
  state: () => ({
    /** 今日视图条目（/api/schedule/day） */
    today: null as DayItem[] | null,
    todayDate: '' as string,
    agenda: { day: agendaView(), week: agendaView(), month: agendaView() },
    requests: { today: 0, conflicts: 0, freeSlots: 0 },
    /** 冲突检测（今日起 7 日窗，每天一条含无冲突日；null=尚未加载） */
    conflicts: null as ConflictDay[] | null,
    loadingConflicts: false,
    conflictsError: null as string | null,
    /** 今日空闲时段（工作时段内 ≥30 分钟整段空档；null=尚未加载） */
    freeSlots: null as FreeSlot[] | null,
    loadingFreeSlots: false,
    freeSlotsError: null as string | null,
    loadingToday: false,
    error: null as string | null,
    /** 最近一次成功刷新的时间戳（自动刷新的可见证据） */
    lastRefreshedAt: null as number | null,
  }),

  getters: {
    weekAnchor: state => state.agenda.week.anchor,
    dayDate: state => state.agenda.day.anchor,
    monthAnchor: state => state.agenda.month.anchor,
    occurrences: state => state.agenda.week.items,
    dayOccurrences: state => state.agenda.day.items,
    monthOccurrences: state => state.agenda.month.items,
    loadingWeek: state => state.agenda.week.loading,
    loadingDayView: state => state.agenda.day.loading,
    loadingMonth: state => state.agenda.month.loading,
    /** 当前加载周的 7 天（周一 → 周日） */
    weekDates(state): string[] {
      return state.agenda.week.anchor ? weekDates(state.agenda.week.anchor) : []
    },
    byDate(state): Record<string, EventOccurrence[]> {
      return groupOccurrencesByDate(state.agenda.week.items)
    },
    weekSummary(): WeekSummary {
      return weekSummary(this.weekDates, this.byDate)
    },
    /** 日视图条目（日内按开始时间排序） */
    dayItems(state): EventOccurrence[] {
      return state.agenda.day.items
    },
    /** 月视图按日分组（键为 6 周网格内的 ISO 日期） */
    monthByDate(state): Record<string, EventOccurrence[]> {
      return groupOccurrencesByDate(state.agenda.month.items)
    },
    /** 接口每条返回一对冲突，同一天可以有多对。 */
    todayConflictPairs(state): ConflictDay[] {
      const today = toIsoDate(new Date())
      return (state.conflicts ?? []).filter(c => c.date === today && c.items.length)
    },
    todayConflicts(): ConflictItem[] {
      return this.todayConflictPairs.flatMap(c => c.items)
    },
    /** 近 7 日窗内今日之后的冲突日（只含有 items 的，按日期升序）。 */
    upcomingConflictDays(state): ConflictDay[] {
      const today = toIsoDate(new Date())
      return (state.conflicts ?? [])
        .filter((c) => c.date > today && c.items.length > 0)
        .sort((a, b) => a.date.localeCompare(b.date))
    },
    loading(state): boolean {
      return (
        state.loadingToday ||
        Object.values(state.agenda).some(view => view.loading) ||
        state.loadingConflicts ||
        state.loadingFreeSlots
      )
    },
  },

  actions: {
    async loadToday(): Promise<void> {
      const request = ++this.requests.today
      this.loadingToday = true
      this.error = null
      const date = toIsoDate(new Date())
      if (this.todayDate && this.todayDate !== date) {
        this.today = this.freeSlots = this.conflicts = null
        this.todayDate = ''
      }
      const extras = Promise.all([this.loadConflicts(), this.loadFreeSlots()])
      try {
        const view = await getDayView(date)
        if (request !== this.requests.today || date !== toIsoDate(new Date())) return
        this.today = view.items
        this.todayDate = view.date
        this.lastRefreshedAt = Date.now()
      } catch (e) {
        if (request === this.requests.today) this.error = e instanceof Error ? e.message : '今日日程加载失败'
      } finally {
        if (request === this.requests.today) this.loadingToday = false
        await extras // 跨天早退路径也等到冲突/空闲落定，避免 loading 与断言竞态
      }
    },

    /** 冲突检测（今日起 7 日窗；今日页警示带 + 「近 7 日」展开区，逐日聚合、空 items 日自然过滤）。 */
    async loadConflicts(): Promise<void> {
      const request = ++this.requests.conflicts
      this.loadingConflicts = true
      this.conflictsError = null
      const start = toIsoDate(new Date())
      const end = addDays(start, 6)
      try {
        const days = await getConflicts(start, end)
        if (request !== this.requests.conflicts || start !== toIsoDate(new Date())) return
        this.conflicts = [...days].sort((a, b) => a.date.localeCompare(b.date))
        this.lastRefreshedAt = Date.now()
      } catch (e) {
        if (request === this.requests.conflicts) this.conflictsError = e instanceof Error ? e.message : '冲突检测加载失败'
      } finally {
        if (request === this.requests.conflicts) this.loadingConflicts = false
      }
    },

    /** 今日空闲时段（工作时段内 ≥30 分钟整段空档；今日页「今日空闲」展示）。 */
    async loadFreeSlots(): Promise<void> {
      const request = ++this.requests.freeSlots
      this.loadingFreeSlots = true
      this.freeSlotsError = null
      const date = toIsoDate(new Date())
      try {
        const slots = await getFreeSlots(date, 30)
        if (request !== this.requests.freeSlots || date !== toIsoDate(new Date())) return
        this.freeSlots = slots
        this.lastRefreshedAt = Date.now()
      } catch (e) {
        if (request === this.requests.freeSlots) this.freeSlotsError = e instanceof Error ? e.message : '空闲时段加载失败'
      } finally {
        if (request === this.requests.freeSlots) this.loadingFreeSlots = false
      }
    },

    /** 点击时先移到目标日期。连续翻页和保存后的刷新各自只采用最新结果。 */
    async loadAgenda(mode: CalendarMode, anchor: string): Promise<void> {
      const view = this.agenda[mode]
      const request = ++view.request
      if (view.anchor !== anchor) view.items = []
      view.anchor = anchor
      view.loading = true
      view.error = null
      const { start, end } = mode === 'month' ? monthGridBounds(anchor)
        : { start: anchor, end: mode === 'week' ? addDays(anchor, 6) : anchor }
      try {
        const items = await getAgenda(start, end)
        if (request !== view.request) return
        view.items = items.sort(
          (a, b) => a.date.localeCompare(b.date) || (a.start_time ?? '').localeCompare(b.start_time ?? ''),
        )
        this.lastRefreshedAt = Date.now()
      } catch (e) {
        if (request === view.request) view.error = e instanceof Error ? e.message : agendaLabels[mode] + '加载失败'
      } finally {
        if (request === view.request) view.loading = false
      }
    },

    loadWeek(anchor?: string) {
      return this.loadAgenda('week', anchor ?? mondayOf(toIsoDate(new Date())))
    },

    /** run 到达 done（写操作落库）后由壳层调用：今日 + 已加载过的视图一次拉齐
     *  （已批准的幽灵块在数据到达后自动转实体块；loadToday 连带刷新冲突/空闲）。 */
    async refreshAll(): Promise<void> {
      const tasks = [this.loadToday()]
      if (this.weekAnchor) tasks.push(this.loadWeek(this.weekAnchor))
      if (this.dayDate) tasks.push(this.loadSingleDay(this.dayDate))
      if (this.monthAnchor) tasks.push(this.loadMonth(this.monthAnchor))
      await Promise.all(tasks)
    },

    /** 本地换周（prev/next/本周）。换周即拉取。 */
    async shiftWeek(dir: 0 | -1 | 1): Promise<void> {
      const base = this.weekAnchor || mondayOf(toIsoDate(new Date()))
      await this.loadWeek(dir === 0 ? mondayOf(toIsoDate(new Date())) : addDays(base, dir * 7))
    },

    loadSingleDay(date?: string) {
      return this.loadAgenda('day', date || this.dayDate || toIsoDate(new Date()))
    },

    /** 日视图平移（prev/next/今天）。 */
    async shiftDay(dir: 0 | -1 | 1): Promise<void> {
      const base = this.dayDate || toIsoDate(new Date())
      await this.loadSingleDay(dir === 0 ? toIsoDate(new Date()) : addDays(base, dir))
    },

    loadMonth(anchor?: string) {
      return this.loadAgenda('month', anchor || this.monthAnchor || firstOfMonth(toIsoDate(new Date())))
    },

    /** 月视图平移（prev/next/本月）。 */
    async shiftMonth(dir: 0 | -1 | 1): Promise<void> {
      const base = this.monthAnchor || firstOfMonth(toIsoDate(new Date()))
      await this.loadMonth(dir === 0 ? firstOfMonth(toIsoDate(new Date())) : addMonths(base, dir))
    },
  },
})
