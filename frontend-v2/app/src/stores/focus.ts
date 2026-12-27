/** 全局计时器。每秒按本地起点和暂停区间重算，校时及跨窗同步复用 /current。 */
import { defineStore } from 'pinia'
import {
  deleteFocusLog, getCurrentFocus, getFocusStats, listFocusLogs, pauseFocus, saveFocusLog,
  startFocus, stopFocus, type FocusInput, type FocusKind, type FocusLog,
} from '../api/focus'
import { HttpError } from '../api/http'

export const FOCUS_TICK_MS = 1_000
export const FOCUS_RECONCILE_TICKS = 45

/** 后端按本机墙上时间记录，不把相邻两天的夏令时切换计入时长。 */
function localStamp(ms: number) {
  return ms - new Date(ms).getTimezoneOffset() * 60_000
}

function wallTime(iso: string) {
  return iso.endsWith('Z') ? localStamp(Date.parse(iso)) : Date.parse(iso + 'Z')
}

export function elapsedSecondsOf(log: FocusLog | null, nowMs: number): number {
  if (!log) return 0
  const start = wallTime(log.started_at)
  if (Number.isNaN(start)) return 0
  const end = log.ended_at ? wallTime(log.ended_at) : localStamp(nowMs)
  let elapsed = end - start
  for (const pause of log.pauses ?? []) {
    const left = Math.max(start, wallTime(pause.started_at))
    const right = pause.ended_at ? Math.min(end, wallTime(pause.ended_at)) : end
    elapsed -= Math.max(0, right - left)
  }
  return Math.max(0, Math.floor(elapsed / 1000))
}

export function formatElapsed(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(s / 3600)
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

function message(e: unknown, fallback: string) {
  return e instanceof Error ? e.message : fallback
}

let tickTimer: ReturnType<typeof setInterval> | null = null
let tickCount = 0

export const useFocusStore = defineStore('focus', {
  state: () => ({
    current: null as FocusLog | null,
    todayMinutes: 0,
    logs: null as FocusLog[] | null,
    logsLoading: false,
    logsError: null as string | null,
    logActionError: null as string | null,
    logsDays: 1,
    logsThrough: undefined as string | undefined,
    logsRequest: 0,
    now: Date.now(),
    starting: false,
    stopping: false,
    pausing: false,
    error: null as string | null,
    currentRequest: 0,
    statsRequest: 0,
    revision: 0,
  }),

  getters: {
    isRunning: state => state.current !== null,
    isBreak: state => state.current?.kind === 'break',
    isPaused: state => {
      const items = state.current?.pauses
      return items?.[items.length - 1]?.ended_at === null
    },
    busy: state => state.starting || state.stopping || state.pausing,
    elapsedSeconds: state => elapsedSecondsOf(state.current, state.now),
    elapsedLabel(): string { return formatElapsed(this.elapsedSeconds) },
  },

  actions: {
    async init() {
      await Promise.all([this.reconcile(false), this.refreshToday()])
    },
    async syncFromTools() {
      await Promise.all([this.reconcile(false), this.refreshHistory()])
    },
    dispose() {
      this.currentRequest++
      this.stopTick()
    },

    async refreshToday() {
      const request = ++this.statsRequest
      try {
        const stats = await getFocusStats(1)
        if (request === this.statsRequest) this.todayMinutes = stats.total_minutes
      } catch (e) {
        if (request === this.statsRequest) this.error = message(e, '专注统计加载失败')
      }
    },

    async loadLogs(days = 1, through?: string): Promise<void> {
      const request = ++this.logsRequest
      if (this.logsDays !== days || this.logsThrough !== through) this.logs = null
      this.logsDays = days
      this.logsThrough = through
      this.logsLoading = true
      this.logsError = this.logActionError = null
      try {
        const rows = await listFocusLogs(days, undefined, through)
        if (request !== this.logsRequest) return
        this.logs = [...rows].sort((a, b) => b.started_at.localeCompare(a.started_at) || b.id - a.id)
      } catch (e) {
        if (request === this.logsRequest) this.logsError = message(e, '计时记录加载失败')
      } finally {
        if (request === this.logsRequest) this.logsLoading = false
      }
    },
    closeLogs() {
      this.logsRequest++
      this.logsLoading = false
      this.logs = null
      this.logsThrough = undefined
      this.logsDays = 1
      this.logsError = this.logActionError = null
    },
    async removeLog(id: number): Promise<boolean> {
      this.logActionError = null
      try {
        await deleteFocusLog(id)
        if (this.logs) this.logs = this.logs.filter(log => log.id !== id)
        this.revision++
        await this.refreshToday()
        return true
      } catch (e) {
        this.logActionError = message(e, '删除失败，请重试。')
        return false
      }
    },
    async saveLog(data: FocusInput, id?: number): Promise<FocusLog | null> {
      this.logActionError = null
      try {
        const saved = await saveFocusLog(data, id)
        this.revision++
        await this.refreshToday()
        return saved
      } catch (e) {
        this.logActionError = message(e, '记录保存失败，请重试。')
        return null
      }
    },
    setCurrent(log: FocusLog | null) {
      this.current = log
      this.now = Date.now()
      if (log) this.startTick()
      else this.stopTick()
    },
    async refreshHistory() {
      this.revision++
      await Promise.all([this.refreshToday(), this.logs || this.logsLoading
        ? this.loadLogs(this.logsDays, this.logsThrough) : null])
    },

    /** 只有最近一次读取可采纳。开始、暂停或结束会作废先发后到的旧读数。 */
    async reconcile(refresh = true) {
      if (this.busy) return
      const request = ++this.currentRequest
      try {
        const remote = await getCurrentFocus()
        if (request !== this.currentRequest) return
        const changed = this.current?.id !== remote?.id
        this.setCurrent(remote)
        if (refresh && changed) await this.refreshHistory()
      } catch {
        // 网络不可用时仍保留当前秒针。
      }
    },

    async start(kind: FocusKind, taskTitle = '', taskId?: number) {
      if (this.current || this.busy) return
      this.starting = true
      this.currentRequest++
      this.error = null
      try {
        const log = await startFocus({ kind, task_title: taskTitle, task_id: taskId })
        this.setCurrent(log)
        await this.refreshToday()
      } catch (e) {
        this.error = message(e, '计时启动失败')
      } finally {
        this.starting = false
      }
    },
    async setPaused(paused: boolean) {
      const log = this.current
      if (!log || this.busy || paused === this.isPaused) return
      this.pausing = true
      this.currentRequest++
      this.error = null
      let changed = false
      try {
        this.setCurrent(await pauseFocus(log.id, paused))
      } catch (e) {
        this.error = message(e, paused ? '暂停失败，请重试。' : '继续计时失败，请重试。')
        changed = e instanceof HttpError && e.status === 409
      } finally {
        this.pausing = false
      }
      if (changed) await this.reconcile()
    },
    async stop() {
      const log = this.current
      if (!log || this.busy) return
      this.stopping = true
      this.currentRequest++
      this.error = null
      let changed = false
      try {
        const result = await stopFocus(log.id)
        changed = 'stopped' in result
        if (!changed) this.setCurrent(null)
      } catch (e) {
        // 未收到成功回执时保留计时与重试入口。
        this.error = message(e, '结束计时失败，请重试。')
        return
      } finally {
        this.stopping = false
      }
      if (changed) await this.reconcile()
      else await this.refreshHistory()
    },

    startTick() {
      if (tickTimer !== null) return
      tickCount = 0
      tickTimer = setInterval(() => {
        if (!this.isPaused) this.now = Date.now()
        if (++tickCount % FOCUS_RECONCILE_TICKS === 0) void this.reconcile()
      }, FOCUS_TICK_MS)
    },
    stopTick() {
      if (tickTimer !== null) clearInterval(tickTimer)
      tickTimer = null
    },
  },
})
