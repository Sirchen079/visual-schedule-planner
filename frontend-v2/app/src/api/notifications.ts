import type { components } from './contracts/rest'
import { http } from './http'

/** 通知实形 = 生成 NotificationOut。task_id/read_at 可空；read_at 为 null 即未读。 */
export type Notification = components['schemas']['NotificationOut']

/** 未读数 = 生成 UnreadOut（前端 30s 轮询依据）。 */
export type UnreadOut = components['schemas']['UnreadOut']

/** 已读标记回包 = 生成 EnableOut（启用/切换类统一回包；这里只用 ok）。 */
export type NotificationReadResult = components['schemas']['EnableOut']

export type NotificationQuery = components['schemas']['NotificationQuery']
export type NotificationKind = NonNullable<NotificationQuery['kind']>
export type NotificationPage = components['schemas']['NotificationPage']

export function searchNotifications(query: NotificationQuery): Promise<NotificationPage> {
  return http.post('/api/notifications/search', query)
}

export function openNotification(id: number): Promise<Notification> {
  return http.post(`/api/notifications/${id}/open`)
}

export function getUnreadCount(): Promise<UnreadOut> {
  return http.get('/api/notifications/unread')
}

export function markNotificationRead(id: number): Promise<NotificationReadResult> {
  return http.post(`/api/notifications/${id}/read`)
}

export function markAllNotificationsRead(): Promise<NotificationReadResult> {
  return http.post('/api/notifications/read-all')
}
