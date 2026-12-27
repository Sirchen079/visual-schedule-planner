// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import { useConversationStore } from '../../stores/conversation'
import { useSettingsStore } from '../../stores/settings'
import ChatPanel from './ChatPanel.vue'

vi.mock('./ChatInput.vue', () => ({ default: { render: () => null } }))
vi.mock('./ChatThread.vue', () => ({ default: { render: () => null } }))

it('排版先触发滚动再通知尺寸变化时跟读，主动向上翻页后保持原位', async () => {
  let resize!: () => void
  vi.stubGlobal('ResizeObserver', class {
    constructor(notify: () => void) { resize = notify }
    observe() {}
    disconnect() {}
  })
  const app = createApp(ChatPanel)
  app.use(createPinia())
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: ChatPanel }] })
  app.use(router)
  await router.isReady()
  useSettingsStore().configs = []
  useConversationStore().initialized = true
  const root = document.createElement('div')
  document.body.appendChild(root)
  try {
    app.mount(root)
    await nextTick()
    const thread = root.querySelector<HTMLElement>('.thread')!
    let height = 2733
    Object.defineProperties(thread, {
      clientHeight: { value: 677 },
      scrollHeight: { get: () => height },
    })
    resize()
    expect(thread.scrollTop).toBe(2056)
    height = 10971
    thread.scrollTop = 8268
    thread.dispatchEvent(new Event('scroll'))
    resize()
    await nextTick()
    expect(thread.scrollTop).toBe(10294)
    expect(root.querySelector('.jump')).toBeNull()
    thread.scrollTop = 3025
    thread.dispatchEvent(new Event('scroll'))
    height += 275
    resize()
    await nextTick()
    expect(thread.scrollTop).toBe(3025)
    root.querySelector<HTMLButtonElement>('.jump button')!.click()
    expect(thread.scrollTop).toBe(10569)
  } finally {
    app.unmount()
    root.remove()
    vi.unstubAllGlobals()
  }
})
