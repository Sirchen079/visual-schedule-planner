// @vitest-environment jsdom
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useRunStore } from '../../stores/run'
import BlackboardPanel from './BlackboardPanel.vue'

let app: App
const dialog = () => document.querySelector<HTMLDialogElement>('.bb-panel')!
const frame = () => document.querySelector<HTMLIFrameElement>('.bb-frame')!
const button = (name: string) => Array.from(dialog().querySelectorAll('button')).find(b => b.textContent?.trim() === name)!
const send = (type: string, source = frame().contentWindow) =>
  window.dispatchEvent(new MessageEvent('message', { source, data: { type } }))

beforeEach(() => {
  setActivePinia(createPinia())
  document.body.innerHTML = '<div id="app"></div>'
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  app = createApp(BlackboardPanel)
  app.mount('#app')
})

afterEach(() => {
  app.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('会话黑板', () => {
  it('放大、返回、收起和展开复用同一页，只有本页发出的 Esc 可退出放大', async () => {
    const run = useRunStore()
    run.blackboard = { title: '分工表', html: '<button>标记</button>' }
    await nextTick()
    const original = frame()
    expect(original.getAttribute('sandbox')).toBe('allow-scripts')
    const post = vi.spyOn(original.contentWindow!, 'postMessage').mockImplementation(() => undefined)
    send('blackboard:ready')
    await nextTick()
    button('放大').click()
    await nextTick()
    expect(dialog().classList.contains('enlarged')).toBe(true)
    send('blackboard:escape', window)
    await nextTick()
    expect(dialog().classList.contains('enlarged')).toBe(true)
    send('blackboard:escape')
    await nextTick()
    expect(document.activeElement).toBe(button('放大'))
    button('收起').click()
    await nextTick()
    expect(button('展开').getAttribute('aria-expanded')).toBe('false')
    button('放大').click()
    await nextTick()
    button('返回对话').click()
    await nextTick()
    button('展开').click()
    await nextTick()
    expect(frame()).toBe(original)
    expect(post.mock.calls.filter(([m]) => m.type === 'blackboard:finalize')).toHaveLength(1)
  })

  it('没有内容时不占位，再打开时新 iframe 能收到相同页面', async () => {
    const run = useRunStore()
    run.blackboard = { title: '空页', html: '' }
    await nextTick()
    expect(dialog()).toBeNull()
    for (let i = 0; i < 2; i++) {
      run.blackboard = { title: '示例', html: '<p>检查内容</p>' }
      await nextTick()
      const post = vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(() => undefined)
      send('blackboard:ready')
      await nextTick()
      expect(post).toHaveBeenCalledWith({ type: 'blackboard:finalize', html: '<p>检查内容</p>' }, '*')
      run.blackboard = null
      await nextTick()
      expect(dialog()).toBeNull()
    }
  })
})
