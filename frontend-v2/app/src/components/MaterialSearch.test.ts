// @vitest-environment jsdom
import { createPinia } from 'pinia'
import { createApp, h, nextTick, ref, type App } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api/materials'
import { useLibraryStore } from '../stores/library'
import MaterialSearch from './MaterialSearch.vue'
import MaterialReader from './MaterialReader.vue'

const version = 'a'.repeat(64)
const record = (id: number, name = '资料' + id): api.DocumentHit => ({
  file_id: id, name, revision: version, location: '第一章', parts: [1, 2, 4], excerpt: '下周汇报',
})
const batch = (hits: api.DocumentHit[], remaining = 0): api.DocumentResults => ({
  hits, checked: hits.length, remaining, next_before: remaining ? hits[hits.length - 1].file_id : null,
  terms: ['第一章', '汇报'], partial: [], errors: [],
})
const doc = (first: number): api.MaterialRead => ({
  document: { file_id: 7, name: '工作记录', kind: 'text', revision: version, total_parts: 4,
    partial: true, warnings: ['未识别扫描页'], indexed_chars: 3010 },
  parts: [first, first + 1, first + 2].filter(part => part <= 4).map(part => ({
    part, location: part === 1 ? '第一章' : '章节 ' + part, text: '先汇报' + part + '，再汇报。',
    citation: '工作记录 · 片段 ' + part, target_path: '/library?file=7&part=' + part,
  })),
  next_call: first === 1 ? { part: 4 } : null, boundary: '参考资料',
})
let app: App
let marks: Map<string, Set<Range>>
const project = ref<number>()
const field = (s: string) => document.querySelector<HTMLInputElement>(s)!
const label = (s: string) => document.querySelector(s)?.textContent
const results = () => Array.from(document.querySelectorAll<HTMLButtonElement>('.hit'))
const mark = () => [...marks.get('material-current') ?? []][0]
const button = (name: string) => Array.from(document.querySelectorAll('button')).find(b =>
  b.getAttribute('aria-label') === name || b.textContent?.trim() === name)!
const flush = async () => { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
async function fill(selector: string, q: string) {
  const input = field(selector)
  input.value = q
  input.dispatchEvent(new Event('input', { bubbles:true }))
  await nextTick()
}
async function search() {
  await fill('.material-search input', '第一章 汇报')
  button('检索正文').click()
  await flush()
}
async function mount(reader?: api.ReaderStart) {
  app = reader ? createApp(MaterialReader, { ...reader }) :
    createApp({ render: () => h(MaterialSearch, { projectId: project.value }) })
  app.use(createPinia()).mount('#app')
  await flush()
}
beforeEach(() => {
  document.body.innerHTML = '<div id="app"></div>'
  marks = new Map()
  vi.stubGlobal('CSS', { highlights: marks })
  vi.stubGlobal('Highlight', class extends Set<Range> {
    constructor(...ranges: Range[]) { super(ranges) }
  })
  Object.assign(Range.prototype, { getBoundingClientRect: () => ({ top: 103 }) })
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  project.value = undefined
  vi.spyOn(api, 'searchMaterials').mockResolvedValue(batch([record(7)]))
  vi.spyOn(api, 'readMaterial').mockImplementation(async (_id, part = 1) => doc(part))
  vi.spyOn(api, 'saveReadingPosition').mockImplementation(async (_id, p) => p)
})
afterEach(() => {
  app.unmount()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('资料检索', () => {
  it('按批次汇总所有片段，大量结果按需显示，新增一组后可直接回车阅读', async () => {
    vi.mocked(api.searchMaterials).mockResolvedValueOnce(batch(Array.from({ length: 20 }, (_,i) => record(27-i)), 1))
    await mount()
    expect(api.searchMaterials).not.toHaveBeenCalled()
    await search()
    expect(api.searchMaterials).toHaveBeenLastCalledWith(expect.objectContaining({ before_file_id:8 }), expect.any(AbortSignal))
    expect(label('.summary')).toContain('21 份资料 · 63 个片段')
    expect(results()).toHaveLength(20)
    field('.more').click()
    await nextTick()
    expect(document.activeElement).toBe(results()[20])
    results()[20].click()
    await flush()
    expect(api.readMaterial).toHaveBeenCalledWith(7, 1, version, expect.any(AbortSignal))
    expect(mark().toString()).toBe('第一章')
    button('返回').click()
    await nextTick()
    expect(results()).toHaveLength(21)
    expect(marks.size).toBe(0)
    expect(field('.material-search input').value).toBe('第一章 汇报')
  })

  it('完成当前批次再暂停，重试从断点接上，部分解析和失败文件分开提示', async () => {
    let finish!: (b: api.DocumentResults) => void
    vi.mocked(api.searchMaterials).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockRejectedValueOnce(new Error('本地服务未连接'))
    await mount()
    await search()
    button('暂停').click()
    finish({ ...batch([record(18)], 1), checked:2, partial:[{ file_id:18, name:'部分内容' }],
      errors:[{ file_id:20, name:'附件', error:'无法解析' }] })
    await flush()
    expect(api.searchMaterials).toHaveBeenCalledTimes(1)
    expect(label('details summary')).toContain('1 份未读取 · 1 份有解析提示')
    expect(label('.summary')).toContain('已检查 2/3 份')
    button('继续检索').click()
    await flush()
    expect(label('[role=alert]')).toBe('本地服务未连接')
    expect(results()).toHaveLength(1)
    button('重试').click()
    await flush()
    expect(vi.mocked(api.searchMaterials).mock.calls.map(([q]) => q.before_file_id)).toEqual([undefined,18,18])
    expect(label('.summary')).toContain('已检查 3 份')
    expect(results()).toHaveLength(2)
    expect(label('[role=alert]')).toBeUndefined()
  })

  it('输入新词或切换项目后，延迟到达的结果不能覆盖当前查询', async () => {
    project.value = 23
    let finish!: (b: api.DocumentResults) => void
    vi.mocked(api.searchMaterials).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await mount()
    await search()
    const [body,signal] = vi.mocked(api.searchMaterials).mock.calls[0]
    expect(body.project_id).toBe(23)
    await fill('.material-search input', '每周汇报')
    expect(signal?.aborted).toBe(true)
    button('检索正文').click()
    finish(batch([record(99, '旧结果')], 10))
    await flush()
    expect(label('.results')).toContain('资料7')
    expect(label('.results')).not.toContain('旧结果')
    project.value = 24
    await nextTick()
    expect(results()).toHaveLength(0)
    expect(field('.material-search input').value).toBe('')
  })
})

describe('原文阅读', () => {
  it('键盘逐处查找，在相邻片段、非相邻片段和首尾之间双向跳转', async () => {
    await mount({ fileId:7, part:1, revision:version, parts:[1,2,4], terms:['汇报','第一章'] })
    expect(mark()?.toString()).toBe('第一章')
    expect(marks.get('material-found')?.size).toBe(3)
    const input = field('.finder input')
    input.dispatchEvent(new KeyboardEvent('keydown', { bubbles:true, key:'f', ctrlKey:true }))
    expect(document.activeElement).toBe(input)
    const step = async (shiftKey = false) => {
      input.dispatchEvent(new KeyboardEvent('keydown', { bubbles:true, key:'Enter', shiftKey, cancelable:true }))
      await flush()
    }
    await step()
    expect(mark().toString()).toBe('汇报')
    expect(label('.place')).toBe('第 2/3 处')
    await step()
    await step()
    expect(label('article .part-meta')).toContain('片段 2')
    expect(label('.place')).toBe('第 1/2 处')
    expect(mark().startContainer.parentElement?.closest('article')).toBe(document.querySelector('article'))
    await step(true)
    expect(label('.place')).toBe('第 3/3 处')
    expect(label('article .part-meta')).toContain('片段 1')
    await step()
    await step(true)
    await step()
    await step()
    await step()
    expect(label('article .part-meta')).toContain('片段 4')
    expect(label('.place')).toBe('第 1/2 处')
    await step()
    await step()
    expect(label('.finder')).toContain('匹配段 1/3')
    await step(true)
    expect(label('.finder')).toContain('匹配段 3/3')
    expect(label('.place')).toBe('第 2/2 处')
    expect(api.saveReadingPosition).toHaveBeenLastCalledWith(7, { part:4,revision:version })
    expect(useLibraryStore().positions[7].part).toBe(4)
  })

  it('前后翻组、手工跳转、无结果时保留原文，保存的是实际已读片段', async () => {
    await mount({ fileId:7 })
    expect(api.saveReadingPosition).not.toHaveBeenCalled()
    expect(label('.paper details')).toContain('未识别扫描页')
    button('下一组').click()
    await flush()
    expect(button('下一组').disabled).toBe(true)
    button('上一组').click()
    await flush()
    expect(button('上一组').disabled).toBe(true)
    await fill('.jump input', '2')
    button('跳转').click()
    await flush()
    expect(api.readMaterial).toHaveBeenLastCalledWith(7, 2, version, expect.any(AbortSignal))
    vi.mocked(api.searchMaterials).mockResolvedValueOnce(batch([]))
    await fill('.finder input', '找不到')
    button('查找').click()
    await flush()
    expect(label('.notice')).toContain('没有匹配片段')
    expect(label('article .part-meta')).toContain('片段 2')
    expect(vi.mocked(api.saveReadingPosition).mock.calls.map(([,p]) => p.part)).toEqual([4,1,2])
    // 阅读组内第二段也应记录
    const [a,b] = [...document.querySelectorAll('article')]
    vi.spyOn(a,'getBoundingClientRect').mockReturnValue({bottom:-3} as DOMRect)
    vi.spyOn(b,'getBoundingClientRect').mockReturnValue({bottom:234} as DOMRect)
    field('.paper').dispatchEvent(new Event('scrollend'))
    await flush()
    expect(useLibraryStore().positions[7]).toEqual({ part:3, revision:version })
  })

  it('从目录以外打开第一页也能覆盖旧的阅读进度', async () => {
    vi.mocked(api.readMaterial).mockResolvedValueOnce({ ...doc(1), reading_part: 3 })
    await mount({ fileId:7, part:1 })
    expect(api.saveReadingPosition).toHaveBeenCalledWith(7, {part:1, revision:version})
    expect(useLibraryStore().positions[7].part).toBe(1)
  })

  it('按原表坐标定位，略去空行和空列，切换原文不丢失查询', async () => {
    const material = doc(1)
    material.document.kind = 'xlsx'
    const row = (tail: string) => '| ' + [...Array(30).fill(''),tail].join(' | ') + ' |'
    material.parts = [{ ...material.parts[0], first_row: 1000, text: row('') + '\n' + row('尾部凭据') }]
    vi.mocked(api.readMaterial).mockResolvedValueOnce(material)
    await mount({ fileId:7, part:1, revision:version, terms:['尾部凭据'], parts:[1] })
    expect(document.querySelectorAll('td')).toHaveLength(1)
    expect(document.querySelector('td')?.title).toBe('AE1001')
    expect(label('.finder')).toContain('AE1001')
    expect(mark().toString()).toBe('尾部凭据')
    button('查看原文').click()
    await flush()
    expect(label('pre')).toBe(material.parts[0].text)
    expect(mark().toString()).toBe('尾部凭据')
    button('查看表格').click()
    await flush()
    expect(mark().startContainer.parentElement?.closest('td')?.title).toBe('AE1001')
  })

  it('保留表格里的竖线，第二列单独匹配，不把两列拼成一条命中', async () => {
    const material = doc(1)
    material.document.kind = 'csv'
    const text = '| 项目 | 金额 |\n| --- | --- |\n| 收\\|入 | 123 |'
    material.parts = [{...material.parts[0], first_row:1, text}]
    vi.mocked(api.readMaterial).mockResolvedValueOnce(material)
    await mount({ fileId:7, part:1, revision:version, terms:['入1','123'], parts:[1] })
    expect(label('td[title="A2"]')).toBe('收|入')
    expect(label('td[title="B2"]')).toBe('123')
    expect(mark().toString()).toBe('123')
    expect(marks.get('material-found')?.size).toBe(1)
  })

  it('旧引用版本变化时明确提示，重新读取后移除旧引文的高亮', async () => {
    vi.mocked(api.readMaterial).mockRejectedValueOnce(new Error('资料解析版本已变化'))
    await mount({ fileId:7, part:4, revision:'f'.repeat(64), quote:'汇报4' })
    expect(label('[role=alert]')).toContain('资料解析版本已变化')
    expect(mark()).toBeUndefined()
    button('从最新版本重新读取').click()
    await flush()
    expect(api.readMaterial).toHaveBeenLastCalledWith(7,1,undefined,expect.any(AbortSignal))
    expect(field('.finder input').value).toBe('')
    expect(label('article .part-meta')).toContain('片段 1')
    expect(mark()).toBeUndefined()
  })

  it('核对项目引文只在相应段落定位；位置保存失败仍能继续阅读', async () => {
    vi.mocked(api.saveReadingPosition).mockRejectedValueOnce(new Error('阅读位置未保存'))
    await mount({ fileId:7, part:2, revision:version, quote:'汇报2' })
    expect(label('.finder')).toContain('引文')
    expect(mark().toString()).toBe('汇报2')
    expect(label('[role=alert]')).toContain('阅读位置未保存')
    expect(useLibraryStore().positions[7]).toBeUndefined()
    button('上一组').click()
    await flush()
    expect(label('[role=alert]')).toBeUndefined()
  })
})
