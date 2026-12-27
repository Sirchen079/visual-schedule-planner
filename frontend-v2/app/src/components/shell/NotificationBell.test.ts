// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import * as api from '../../api/notifications'
import { useNotificationsStore } from '../../stores/notifications'
import NotificationBell from './NotificationBell.vue'

let app: App
const at = '2026-12-24T16:00:00'
const notice: api.Notification = { id: 11, title: '课程表', body: '运动场 · 16:00', kind: 'event_reminder',
  remind_at: at, read_at: null, target_path: '/calendar?date=2026-12-24&event=9' }
const one = { items: [notice], offset: 0, total: 1, unread: 1 }
const empty = { items: [], offset: 0, total: 0, unread: 0 }
const get = (selector: string) => document.querySelector<HTMLInputElement>(selector)!
async function settle() {
  await new Promise(resolve => setTimeout(resolve, 0))
  await nextTick()
}
async function click(selector: string) {
  const el = get(selector)
  el.focus()
  el.click()
  await settle()
}
async function mount() {
  const router = createRouter({ history: createMemoryHistory(),
    routes: ['/', '/calendar'].map(path => ({ path, component: { render: () => null } })) })
  await router.push('/')
  await router.isReady()
  app = createApp(NotificationBell)
  app.use(createPinia()).use(router).mount('#root')
  await click('.bell')
  return router
}
beforeEach(() => {
  document.body.innerHTML = '<div id="root"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
})
afterEach(() => {
  app?.unmount()
  document.body.replaceChildren()
  vi.restoreAllMocks()
})

describe('通知面板', () => {
  it('翻页后搜索自动回到首页，叠加类型和未读后只对匹配项提供单条已读', async () => {
    const search = vi.spyOn(api, 'searchNotifications').mockResolvedValueOnce({ ...one, total: 68, unread: 5 })
      .mockResolvedValueOnce({ ...one, offset: 20, total: 68, unread: 5 }).mockResolvedValue({ ...one, unread: 5 })
    await mount()
    await click('.panel footer button:last-child')
    expect(get('.panel footer').textContent).toContain('2 / 4')
    const input = get('[type=search]')
    input.value = '  运动场 '
    input.dispatchEvent(new Event('input', { bubbles: true }))
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await settle()
    expect(get('.panel mark').textContent).toBe('运动场')
    get('select').value = 'event_reminder'
    get('select').dispatchEvent(new Event('change', { bubbles: true }))
    await click('[type=checkbox]')
    expect(search).toHaveBeenLastCalledWith({ offset: 0, limit: 20, kind: 'event_reminder', query: '运动场', unread_only: true })
    expect(get('.read-all')).toBeNull()
    expect(get('.li-read').textContent).toBe('标为已读')
    expect(get('.badge').textContent).toBe('5')
    await click('.filters button')
    expect(get('.read-all')).toBeTruthy()
    expect(get('[type=search]').value).toBe('')
    expect(search).toHaveBeenLastCalledWith({ offset: 0, limit: 20, kind: null, query: '', unread_only: false })
    expect(document.activeElement).toBe(get('[type=search]'))
  })

  it('单条已读后聚焦下一个未读，最后一条处理完后回到搜索框', async () => {
    const second = { ...notice, id: 12, title: '第二条', target_path: null }
    const both = { ...one, items: [{ ...notice }, second], unread: 2, total: 2 }
    vi.spyOn(api, 'searchNotifications').mockResolvedValueOnce(both).mockResolvedValueOnce(both)
      .mockResolvedValueOnce({ ...one, items: [second] }).mockResolvedValue(empty)
    const read = vi.spyOn(api, 'markNotificationRead').mockResolvedValue({ ok: true })
    await mount()
    await click('[type=checkbox]')
    await click('.li-read')
    expect(read).toHaveBeenCalledWith(11)
    expect(document.activeElement).toBe(get('.li-read'))
    expect(get('.missing').textContent).toBe('原记录已删除')
    expect(get('.li-open')).toBeNull()
    await click('.li-read')
    expect(read).toHaveBeenCalledWith(12)
    expect(get('.state').textContent).toBe('没有未读通知')
    expect(get('.badge')).toBeNull()
    expect(document.activeElement).toBe(get('[type=search]'))
  })

  it('点击时使用最新日期并标记已读，关闭面板后导航', async () => {
    vi.spyOn(api, 'searchNotifications').mockResolvedValue(structuredClone(one))
    const url = '/calendar?date=2027-01-01&event=9'
    const open = vi.spyOn(api, 'openNotification').mockResolvedValue({ ...notice, target_path: url, read_at: at })
    const router = await mount()
    expect(get('.li-open').getAttribute('href')).toBe(notice.target_path)
    await click('.li-open')
    expect(open).toHaveBeenCalledWith(11)
    expect(open).toHaveBeenCalledOnce()
    expect(router.currentRoute.value.fullPath).toBe(url)
    expect(get('dialog[open]')).toBeNull()
    expect(get('.badge')).toBeNull()
  })

  it('打开前被删除时保留通知正文并移除跳转链接', async () => {
    vi.spyOn(api, 'searchNotifications').mockResolvedValue(structuredClone(one))
    vi.spyOn(api, 'openNotification').mockResolvedValue({ ...notice, read_at: at, target_path: null })
    const router = await mount()
    await click('.li-open')
    expect(router.currentRoute.value.fullPath).toBe('/')
    expect(get('.body').textContent).toBe(notice.body)
    expect(get('.li-open')).toBeNull()
    expect(get('[role=alert]').textContent).toContain('原记录已删除')
    expect(get('.badge')).toBeNull()
  })

  it('关闭面板后抵达的请求不能覆盖再次打开时的结果或触发跳转', async () => {
    let finish!: (value: api.NotificationPage) => void
    vi.spyOn(api, 'searchNotifications').mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValue(structuredClone(one))
    const router = await mount()
    await click('.close')
    await click('.bell')
    finish(empty)
    await settle()
    expect(get('.badge').textContent).toBe('1')
    let opened!: (value: api.Notification) => void
    vi.spyOn(api, 'openNotification').mockImplementationOnce(() => new Promise(resolve => { opened = resolve }))
    await click('.li-open')
    await click('.close')
    opened({ ...notice, read_at: at })
    await settle()
    expect(router.currentRoute.value.fullPath).toBe('/')
    expect(get('.badge')).toBeNull()
  })

  it('读取失败可重试，桌面已读事件会同步刷新', async () => {
    const list = vi.spyOn(api, 'searchNotifications').mockRejectedValueOnce(new Error('暂时无法读取'))
      .mockResolvedValueOnce(structuredClone(one)).mockResolvedValue({ ...one, items: [{ ...notice, read_at: at }], unread: 0 })
    vi.spyOn(api, 'getUnreadCount').mockResolvedValue({ count: 0 })
    await mount()
    expect(get('[role=alert]').textContent).toContain('暂时无法读取')
    await click('.state button')
    expect(get('.li-read')).toBeTruthy()
    window.dispatchEvent(new Event('zhishi:notifications-changed'))
    await settle()
    expect(get('.li-read')).toBeNull()
    expect(list).toHaveBeenCalledTimes(3)
    get('[type=search]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    expect(useNotificationsStore().panelOpen).toBe(false)
  })
})
