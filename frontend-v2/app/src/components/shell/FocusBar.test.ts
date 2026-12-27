// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, type App } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { getFocusFormControl, topEscLayer } from '../../composables/hotkeyPorts'
import { useTimerSync } from '../../composables/useTimerSync'
import { useRunStore } from '../../stores/run'
import { useFocusStore } from '../../stores/focus'
import { useTasksStore } from '../../stores/tasks'
import { useLocalClock } from '../../stores/clock'
import * as api from '../../api/focus'
import FocusBar from './FocusBar.vue'

const day = '2026-12-27'
const night: api.FocusLog = {
  id: 2, kind: 'focus', task_title: '校稿', task_id: null, minutes: 35, period_minutes: 25,
  started_at: '2026-12-26T23:45:00', ended_at: day + 'T00:35:00',
  pauses: [{ started_at: '2026-12-26T23:55:00', ended_at: day + 'T00:10:00' }],
}
const rest: api.FocusLog = {
  id: 3, kind: 'break', task_title: '散步', task_id: null, minutes: 20,
  started_at: day + 'T09:20:00', ended_at: day + 'T09:40:00',
}
const running: api.FocusLog = {
  id: 4, kind: 'focus', task_title: '核对报告', task_id: 11, minutes: 0,
  started_at: day + 'T10:04:05', ended_at: null,
}
let app: App
const input = (s: string) => document.querySelector<HTMLInputElement>(s)!
const timerName = () => input('.timer-form .field input')
async function click(s: string) {
  const button = Array.from(document.querySelectorAll('button')).find(node =>
    node.getAttribute('aria-label') === s || node.textContent?.trim() === s)
  expect(button, s).toBeTruthy()
  button!.click()
  await flush()
}
async function flush() {
  for (let i = 0; i < 12; i++) await nextTick()
}
async function key(name: string, ime = false) {
  timerName().dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true, isComposing: ime }))
  await flush()
}
function fill(node: HTMLInputElement, value: string) {
  node.value = value
  node.dispatchEvent(new Event('input', { bubbles: true }))
}
beforeEach(async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: FocusBar }, { path: '/reports', component: FocusBar },
  ] })
  await router.push('/')
  document.body.innerHTML = '<div id="app"></div><button id="outside">其他</button>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  Object.assign(HTMLElement.prototype, { scrollIntoView: vi.fn() })
  vi.spyOn(api, 'listFocusLogs').mockResolvedValue([night, rest])
  vi.spyOn(api, 'getFocusStats').mockResolvedValue({ total_minutes: 25, by_day: [], by_task: [] })
  vi.spyOn(api, 'startFocus').mockResolvedValue(running)
  useLocalClock().now = new Date(2026, 11, 27, 15, 0)
  useTasksStore().items = [10, 11].map(id => ({
    id, title: '核对报告', notes: '答辩文稿', priority: 'high', status: 'todo',
    tags: [], due_date: day, due_time: null, remind_offsets: [], estimated_minutes: 25,
    created_at: day, updated_at: day, completed_at: null, progress: 0, start_date: null,
    recur_rule: 'none', recur_interval: 1, recur_rrule: null, subtasks: [],
  }))
  app = createApp(FocusBar)
  app.use(pinia).use(router).mount('#app')
  await flush()
})
afterEach(() => {
  useFocusStore().dispose()
  app.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('底栏计时器', () => {
  it('补记快捷入口直达时间表单，取消后回到记录列表', async () => {
    getFocusFormControl()?.history('add')
    await flush()
    expect(document.querySelector('dialog[open] .times input')).toBeTruthy()
    await click('取消')
    expect(document.querySelector('dialog[open] .history')).toBeTruthy()
  })
  it('快捷键展开、选择同名任务、输入法确认不启动，暂停与继续都带当前编号', async () => {
    getFocusFormControl()?.expand()
    await flush()
    expect(document.activeElement).toBe(timerName())
    await click('关联任务')
    fill(timerName(), '答辩')
    await flush()
    expect(document.querySelectorAll('[role=option]')).toHaveLength(2)
    await key('ArrowDown')
    await key('ArrowDown')
    const chosen = document.querySelector('[aria-selected=true]')!.textContent!
    expect(chosen).toContain('#')
    await key('Enter')
    expect(timerName().readOnly).toBe(true)
    await key('Enter', true)
    expect(api.startFocus).not.toHaveBeenCalled()
    await key('Enter')
    expect(api.startFocus).toHaveBeenCalledWith({
      task_id: Number(chosen.split('#')[1]), task_title: running.task_title, kind: 'focus',
    })
    expect(topEscLayer()).toBeNull()
    expect(document.querySelector('button.subject')?.getAttribute('aria-label')).toBe('查看计时任务 核对报告')
    const toggle = vi.spyOn(api, 'pauseFocus').mockResolvedValueOnce({
      ...running, pauses: [{ started_at: day + 'T10:05:07', ended_at: null }],
    }).mockResolvedValueOnce(running)
    await click('暂停')
    expect(document.querySelector('.elapsed')?.textContent).toBe('01:02')
    await click('继续')
    expect(toggle.mock.calls).toEqual([[4, true], [4, false]])
  })
  it('先收起候选再收起表单，焦点返回启动按钮，点外部不会残留浮层', async () => {
    getFocusFormControl()?.expand()
    await flush()
    await click('关联任务')
    await key('Escape')
    expect(document.querySelector('[role=listbox]')).toBeNull()
    expect(timerName()).toBeTruthy()
    topEscLayer()?.close()
    await flush()
    expect(document.activeElement).toBe(document.querySelector('.idle'))
    getFocusFormControl()?.expand()
    await flush()
    input('#outside').focus()
    await flush()
    expect(topEscLayer()).toBeNull()
    expect(timerName()).toBeNull()
  })
  it('修改跨夜记录时显示两段时长，保留暂停，留在查看日期', async () => {
    const save = vi.spyOn(api, 'saveFocusLog').mockResolvedValue({ ...night, ended_at: day + 'T00:40', minutes: 40 })
    await click('记录')
    const summary = document.querySelector('dialog .summary')!.textContent
    expect(summary).toContain('专注 25 分钟')
    expect(summary).toContain('休息 20 分钟')
    expect(document.querySelector('dialog')?.textContent).toContain('共 35 分钟')
    await click('修改 校稿')
    expect(document.querySelector('.estimate b')?.textContent).toBe('35:00')
    fill(input('.times label:nth-child(2) input'), day + 'T00:40')
    await flush()
    expect(document.querySelector('.estimate b')?.textContent).toBe('40:00')
    await click('保存修改')
    expect(save).toHaveBeenCalledWith(expect.objectContaining({ started_at: night.started_at, ended_at: day + 'T00:40' }), 2)
    expect(api.listFocusLogs).toHaveBeenLastCalledWith(1, undefined, day)
    expect(useFocusStore().revision).toBe(1)
    await click('按周')
    await click('上一周')
    expect(api.listFocusLogs).toHaveBeenLastCalledWith(7, undefined, '2026-12-20')
    await click('关闭详情')
    expect(useFocusStore().logs).toBeNull()
  })
  it('补记冲突保留输入，改时间可重试，删除需确认', async () => {
    const save = vi.spyOn(api, 'saveFocusLog')
      .mockRejectedValueOnce(new Error('和散步重叠，请调整时间。')).mockResolvedValueOnce(night)
    const remove = vi.spyOn(api, 'deleteFocusLog').mockResolvedValue()
    await click('记录')
    await click('补记')
    fill(timerName(), '实验材料')
    await click('保存记录')
    expect(document.querySelector('dialog [role=alert]')?.textContent).toContain('重叠')
    expect(timerName().value).toBe('实验材料')
    fill(input('.times label:first-child input'), day + 'T14:52')
    await click('保存记录')
    expect(save).toHaveBeenCalledTimes(2)
    await click('删除 校稿')
    expect(remove).not.toHaveBeenCalled()
    await click('确认删除')
    expect(remove).toHaveBeenCalledWith(2)
    expect(document.querySelectorAll('dialog li')).toHaveLength(1)
  })
  it('仅随身秘书的成功计时调用触发变更通知，组件退出关闭通道', async () => {
    const send = vi.fn(), close = vi.fn()
    class Channel { postMessage = send; close = close }
    vi.stubGlobal('BroadcastChannel', Channel)
    const widget = createApp({ setup() { useTimerSync(); return () => h('span') } })
    const pinia = createPinia()
    widget.use(pinia)
    widget.mount(document.createElement('div'))
    const run = useRunStore(pinia)
    run.toolCalls.push({ callId: 'a', tool: 'start_timer', argsPreview: '', status: 'running', resultPreview: null, durationMs: null, seq: 1 })
    await flush()
    expect(send).not.toHaveBeenCalled()
    run.toolCalls[0].status = 'ok'
    await flush()
    expect(send).toHaveBeenCalledTimes(1)
    widget.unmount()
    expect(close).toHaveBeenCalledTimes(1)
    vi.unstubAllGlobals()
  })
})
