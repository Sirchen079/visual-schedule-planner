// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useHelpStore } from '../../stores/help'
import { GUIDES } from '../../content/guides'
import HelpCenter from './HelpCenter.vue'

let app: App
let marks: Map<string, Set<Range>>
const field = () => document.querySelector<HTMLInputElement>('.guide-search')!
const title = () => document.querySelector('.guide-article h1')?.textContent
const current = () => marks.get('guide-current')?.values().next().value?.toString()
async function flush() {
  await nextTick()
  await nextTick()
  await nextTick()
}
async function search(word: string) {
  field().value = word
  field().dispatchEvent(new Event('input'))
  await flush()
}
async function key(key: string, isComposing = false) {
  field().dispatchEvent(new KeyboardEvent('keydown', { key, isComposing, bubbles: true, cancelable: true }))
  await flush()
}
async function click(selector: string) {
  document.querySelector<HTMLButtonElement>(selector)!.click()
  await flush()
}
async function mount(word = '') {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: HelpCenter }] })
  await router.push('/')
  useHelpStore().openGuide('usage', 0, word)
  app = createApp(HelpCenter)
  app.use(pinia).use(router).mount('#app')
  await flush()
}
beforeEach(() => {
  marks = new Map()
  vi.stubGlobal('CSS', { highlights: marks })
  vi.stubGlobal('Highlight', class extends Set<Range> {
    constructor(...ranges: Range[]) { super(ranges) }
  })
  Object.assign(Range.prototype, { getBoundingClientRect: () => ({ top: 125 }) })
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  document.body.innerHTML = '<div id="app"></div>'
})
afterEach(() => {
  app?.unmount()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('使用教程的正文搜索', () => {
  it('空搜索保留目录顺序，输入词条优先打开对应功能说明', async () => {
    await mount()
    expect(document.querySelectorAll('.guide-contents > button').length).toBe(GUIDES.usage.length)
    expect(title()).toBe(GUIDES.usage[0].title)
    await search('付款')
    expect(title()).toContain('账本')
    expect(current()).toBe('付款')
    await search('补记时间')
    expect(title()).toContain('今日')
    expect(marks.get('guide-found')?.size).toBe(2)
    await click('.found button:nth-of-type(2)')
    expect(document.querySelector('.found')?.textContent).toContain('2 / 2')
    await key('ArrowDown', true)
    expect(title()).toContain('今日')
    await key('ArrowDown')
    expect(title()).toContain('日报周报')
    expect(document.querySelector('.found')?.textContent).toContain('1 / 1')
    await key('Enter')
    expect(document.activeElement?.classList.contains('guide-article')).toBe(true)
    await key('Escape')
    expect(field().value).toBe('')
    expect(title()).toContain('日报周报')
    expect(marks.size).toBe(0)
  })
  it('从本机搜索带词进入，切到另一份教程保留关键词，退出时清理高亮', async () => {
    await mount('base url')
    expect(field().value).toBe('base url')
    expect(title()).toBeUndefined()
    await click('.guide-contents .other')
    expect(useHelpStore().page).toBe('api')
    expect(current()?.toLowerCase()).toBe('base url')
    await search('一次找不到的关键词_439')
    expect(document.querySelector('.help-empty')).not.toBeNull()
    expect(marks.size).toBe(0)
    await search('api')
    expect(current()?.toLowerCase()).toBe('api')
    useHelpStore().closeGuide()
    await flush()
    expect(marks.size).toBe(0)
    expect(useHelpStore().guideQuery).toBe('')
  })
  it('从全局搜索首次打开就能定位到正文', async () => {
    await mount('补记时间')
    expect(current()).toBe('补记时间')
    expect(title()).toContain('今日')
    await click('.chapter-actions .next-chapter')
    expect(title()).toContain('日报周报')
    expect(document.querySelector('.chapter-actions .next-chapter')).toBeNull()
  })
})
