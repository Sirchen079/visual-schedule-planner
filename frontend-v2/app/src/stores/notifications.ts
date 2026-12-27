import { defineStore } from 'pinia'
import {
  getUnreadCount, searchNotifications, openNotification, markAllNotificationsRead, markNotificationRead,
  type Notification, type NotificationKind,
} from '../api/notifications'

export const NOTIFICATIONS_POLL_MS = 30_000
export const PAGE_SIZE = 20

interface NotificationsState {
  unreadCount: number
  notifications: Notification[] | null
  panelOpen: boolean
  loading: boolean
  error: string | null
  actionError: string | null
  markingRead: number[]
  markingAll: boolean
  query: string
  kind: NotificationKind | null
  unreadOnly: boolean
  offset: number
  total: number
  revision: number
  readRevision: number
}

function message(error: unknown) { return error instanceof Error ? error.message : String(error) }

/** 页面是否隐藏（node 测试环境无 document，容错为「可见」） */
function isHidden(): boolean {
  return typeof document !== 'undefined' && document.visibilityState === 'hidden'
}

// 模块级定时器/监听器句柄：轮询是壳层级单例，不进响应式状态（同 run.ts 的 activeAbort 惯例）
let pollTimer: ReturnType<typeof setInterval> | null = null
let visibilityHandler: (() => void) | null = null

export const useNotificationsStore = defineStore('notifications', {
  state: (): NotificationsState => ({
    unreadCount: 0,
    notifications: null,
    panelOpen: false,
    loading: false,
    error: null,
    actionError: null,
    markingRead: [],
    markingAll: false,
    query: '',
    kind: null,
    unreadOnly: false,
    offset: 0,
    total: 0,
    revision: 0,
    readRevision: 0,
  }),

  actions: {
    /** 拉一次未读数（轮询 tick 与恢复可见补拉共用）；失败静默等下一 tick。 */
    async refreshUnread(): Promise<void> {
      try {
        const current = ++this.readRevision
        const r = await getUnreadCount()
        if (current !== this.readRevision || this.loading || this.markingRead.length || this.markingAll) return
        const changed = this.unreadCount !== r.count
        this.unreadCount = r.count
        if (changed && this.panelOpen) await this.search(this.offset)
      } catch {
        // 轮询失败不打扰：下一 tick 重试
      }
    },

    /** 启动未读数轮询（幂等）：立即拉一次，此后每 30s 一 tick；页面隐藏时暂停、恢复可见即补拉。 */
    startPolling(): void {
      if (pollTimer !== null) return
      void this.refreshUnread()
      pollTimer = setInterval(() => {
        if (isHidden()) return
        void this.refreshUnread()
      }, NOTIFICATIONS_POLL_MS)
      if (typeof document !== 'undefined') {
        visibilityHandler = () => {
          if (document.visibilityState === 'visible') void this.refreshUnread()
        }
        document.addEventListener('visibilitychange', visibilityHandler)
      }
    },

    /** 停止轮询并解绑可见性监听（壳层 onUnmounted 调用；幂等，绝不泄漏 interval）。 */
    stopPolling(): void {
      if (pollTimer !== null) {
        clearInterval(pollTimer)
        pollTimer = null
      }
      if (visibilityHandler !== null && typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', visibilityHandler)
      }
      visibilityHandler = null
    },

    async openPanel(): Promise<void> {
      this.panelOpen = true
      this.offset = this.total = 0
      this.query = ''
      this.kind = null
      this.unreadOnly = false
      this.actionError = null
      this.notifications = null
      await this.search(0)
    },

    closePanel(): void {
      this.panelOpen = false
      this.revision++
      this.loading = false
    },

    async search(offset = 0): Promise<void> {
      const current = ++this.revision
      this.readRevision++
      this.loading = true
      this.error = null
      try {
        const page = await searchNotifications({
          offset, limit: PAGE_SIZE, query: this.query.trim(), kind: this.kind, unread_only: this.unreadOnly,
        })
        if (current !== this.revision) return
        this.offset = page.offset
        this.total = page.total
        this.notifications = page.items
        this.unreadCount = page.unread
      } catch (e) {
        if (current === this.revision) this.error = message(e)
      } finally {
        if (current === this.revision) this.loading = false
      }
    },

    async markRead(id: number, opening = false): Promise<Notification | undefined> {
      const item = this.notifications?.find(n => n.id === id)
      if (!item || (!opening && item.read_at != null) || this.markingRead.includes(id) || this.markingAll) return
      this.markingRead.push(id)
      this.actionError = null
      try {
        const target = opening ? await openNotification(id) : undefined
        if (!opening) await markNotificationRead(id)
        this.readRevision++
        const visible = this.notifications?.find(n => n.id === id)
        if (visible && visible.read_at == null) {
          visible.read_at = target?.read_at ?? new Date().toISOString()
          if (this.unreadCount > 0) this.unreadCount--
        }
        if (visible && target) Object.assign(visible, target)
        if (this.panelOpen && (this.unreadOnly || this.loading || !visible)) await this.search(this.offset)
        return target
      } catch (e) {
        this.actionError = message(e)
      } finally {
        this.markingRead = this.markingRead.filter(x => x !== id)
      }
    },

    async markAllRead(): Promise<void> {
      if (this.markingAll || this.markingRead.length) return
      this.markingAll = true
      this.actionError = null
      try {
        await markAllNotificationsRead()
        this.readRevision++
        const now = new Date().toISOString()
        for (const n of this.notifications ?? []) {
          if (n.read_at == null) n.read_at = now
        }
        this.unreadCount = 0
        if (this.unreadOnly) {
          this.total = this.offset = 0
          this.notifications = []
        }
        if (this.loading) await this.search(this.offset)
      } catch (e) {
        this.actionError = message(e)
      } finally { this.markingAll = false }
    },
  },
})
