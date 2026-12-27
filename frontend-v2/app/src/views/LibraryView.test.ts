// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { nextTick, type App, createApp } from 'vue'
import LibraryView from './LibraryView.vue'
import { MD_POLL_INTERVAL_MS, useLibraryStore } from '../stores/library'
import * as api from '../api/files'
import * as material from '../api/materials'
import * as settings from '../api/settings'
import { HttpError } from '../api/http'
import type { LibraryFile } from '../api/files'

function jsonResponse(payload: unknown, status = 200): Response {
  const text = payload === undefined ? '' : JSON.stringify(payload)
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => text,
    json: async () => (text ? JSON.parse(text) : undefined),
  } as unknown as Response
}

function makeFile(partial: Partial<LibraryFile>): LibraryFile {
  return {
    id: 1,
    original_name: '讲义.pdf',
    storage_path: 'attachments\\讲义.pdf',
    size: 4096,
    mime_type: 'application/pdf',
    notes: '',
    source_url: null,
    resource_type: 'file',
    parse_status: 'parsed',
    md_status: 'none',
    uploaded_at: '2026-09-21T10:00:00',
    ...partial,
  }
}

/** 列表固件：none 无角标、pending 轮询、failed 可重解析、done 有「已转 Markdown」。 */
const FIXTURE: LibraryFile[] = [
  makeFile({ id: 1, md_status: 'none' }),
  makeFile({ id: 2, original_name: '扫描件A.pdf', md_status: 'pending' }),
  makeFile({ id: 3, original_name: '扫描件B.pdf', md_status: 'failed' }),
  makeFile({ id: 4, original_name: '笔记.docx', md_status: 'done' }),
]

interface Recorded { url: string; method: string; body: unknown }
let calls: Recorded[]
/** 轮询 GET /api/files/2 的回包状态 */
let pollStatus: string

function stubBackend(): void {
  calls = []
  pollStatus = 'pending'
  vi.stubGlobal('fetch', vi.fn(async (input: unknown, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body })
    if (method === 'GET' && /\/api\/files\/2$/.test(url)) return jsonResponse(makeFile({ id: 2, md_status: pollStatus }))
    if (method === 'POST' && /\/api\/files\/3\/reparse$/.test(url)) {
      return jsonResponse(makeFile({ id: 3, md_status: 'pending', parse_status: 'pending' }))
    }
    if (method === 'GET' && /\/api\/files\/3$/.test(url)) return jsonResponse(makeFile({ id: 3, md_status: 'done' }))
    if (method === 'POST' && url === '/api/files/search') return jsonResponse({ items: FIXTURE, total: FIXTURE.length, offset: 0, positions: {} })
    if (method === 'GET' && url.includes('/api/settings/ocr')) {
      return jsonResponse({ base_url: '', model: '', has_api_key: false })
    }
    return jsonResponse({ detail: 'unexpected' }, 404)
  }))
}

function methodCalls(method: string, urlPart: string): Recorded[] {
  return calls.filter((w) => w.method === method && w.url.includes(urlPart))
}

const flush = async (): Promise<void> => {
  await vi.advanceTimersByTimeAsync(0)
  await nextTick()
}

let router: Router
let app: App | null = null

async function mountView(): Promise<HTMLElement> {
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/library', component: LibraryView },
      { path: '/settings', component: { template: '<div data-settings-stub />' } },
    ],
  })
  await router.push('/library')
  await router.isReady()
  const host = document.createElement('div')
  document.body.innerHTML = ''
  // Teleport 目标（真实壳层由 App.vue 提供）；缺失会让 Teleport defer 的补丁报 null vnode
  const headActions = document.createElement('div')
  headActions.id = 'head-actions'
  document.body.appendChild(headActions)
  document.body.appendChild(host)
  app = createApp(LibraryView)
  app.use(createPinia())
  app.use(router)
  app.mount(host)
  await flush()
  return host
}

describe('LibraryView（jsdom）：md_status 角标 / 轮询 / 重新解析', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
    stubBackend()
  })

  afterEach(async () => {
    app?.unmount()
    app = null
    document.body.innerHTML = ''
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('按 md_status 渲染角标：none 不显示、pending/failed/done 各有文案', async () => {
    const root = await mountView()
    const badges = Array.from(root.querySelectorAll<HTMLSpanElement>('.row-parse[data-s^="md-"]'))
    expect(badges.map((b) => b.getAttribute('data-s'))).toEqual(['md-pending', 'md-failed', 'md-done'])
    expect(badges.map((b) => b.textContent?.trim())).toEqual(['OCR 识别中', '识别失败', '已转 Markdown'])
    // 每份资料只显示一个状态，没有 Markdown 副本的文件继续显示解析状态。
    expect(root.querySelectorAll('.row-parse[data-s="parsed"]').length).toBe(1)
    expect(root.querySelectorAll('.row-parse').length).toBe(4)
  })

  it('OCR 未配置：failed 行出现「OCR 未配置」引导链接，指向设置页', async () => {
    const root = await mountView()
    const link = root.querySelector<HTMLAnchorElement>('a.md-setup')
    expect(link).not.toBeNull()
    expect(link!.getAttribute('href')).toBe('/settings?section=ocr')
    expect(link!.textContent).toContain('OCR 未配置')
    // 只有 failed 行有引导
    expect(root.querySelectorAll('a.md-setup').length).toBe(1)
  })

  it('配置 OCR 后可重试未识别页，POST reparse 后行原位变 pending，随后轮询到 done', async () => {
    vi.spyOn(settings, 'getOcrConfig').mockResolvedValue({base_url:'https://example.org',model:'测试 OCR',has_api_key:true})
    const root = await mountView()
    expect(root.querySelector('a.md-setup')).toBeNull()
    expect(root.textContent).toContain('发送到 测试 OCR')
    const btn = Array.from(root.querySelectorAll<HTMLButtonElement>('.md-actions .mini'))
      .find((b) => b.textContent?.includes('重试未识别页'))
    expect(btn).toBeDefined()
    btn!.click()
    await flush()

    expect(methodCalls('POST', '/reparse')).toHaveLength(1)
    // 行原位更新为 pending 角标
    const failedBadge = root.querySelector('.row-parse[data-s="md-pending"]')
    expect(failedBadge).not.toBeNull()

    // reparse 返回 pending 自动接续轮询：3s 后拉到 done 并写回
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS)
    await nextTick()
    expect(methodCalls('GET', '/api/files/3')).toHaveLength(1)
    expect(root.textContent).toContain('扫描页识别完成')
    expect(root.textContent).not.toContain('正在识别扫描页')
    expect(root.querySelector('.row-parse[data-s="md-done"]')?.textContent?.trim()).toBe('已转 Markdown')
  })

  it('pending 行按 3s 轮询单文件详情，进入 done 停止', async () => {
    const root = await mountView()
    // 第一次 tick：回 pending，继续轮询
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS)
    await nextTick()
    expect(methodCalls('GET', '/api/files/2')).toHaveLength(1)
    expect(root.querySelector('.row-parse[data-s="md-pending"]')).not.toBeNull()
    // 第二次 tick：后端转 done → 写回角标并停表
    pollStatus = 'done'
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS)
    await nextTick()
    expect(root.querySelectorAll('.row-parse[data-s="md-pending"]').length).toBe(0)
    expect(root.textContent).toContain('已转 Markdown')
    const count = methodCalls('GET', '/api/files/2').length
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS * 3)
    expect(methodCalls('GET', '/api/files/2')).toHaveLength(count)
  })

  it('识别期间保留检索词与结果，提示更新后按原词重新检索', async () => {
    const call = vi.spyOn(material, 'searchMaterials').mockResolvedValue({
      hits: [], checked: 4, remaining: 0, next_before: null, terms:['附图'], partial: [], errors: [],
    })
    const root = await mountView()
    root.querySelectorAll<HTMLButtonElement>('.tabs button')[1].click()
    await flush()
    const input = root.querySelector<HTMLInputElement>('.material-search input')!
    input.value = '附图'
    input.dispatchEvent(new Event('input'))
    await nextTick()
    root.querySelector<HTMLButtonElement>('.material-search .submit')!.click()
    await flush()
    pollStatus = 'failed'
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS)
    expect(input.value).toBe('附图')
    expect(root.querySelector('.summary')?.textContent).toContain('已检查 4')
    expect(root.querySelector('.update')?.textContent).toContain('重新检索')
    root.querySelector<HTMLButtonElement>('.update button')!.click()
    await flush()
    expect(call).toHaveBeenCalledTimes(2)
    expect(call.mock.calls[1][0].query).toBe('附图')
    expect(root.querySelector('.update')).toBeNull()
  })

  it('视图卸载后停止全部轮询', async () => {
    await mountView()
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS)
    expect(methodCalls('GET', '/api/files/2')).toHaveLength(1)
    const count = calls.length
    app?.unmount()
    app = null
    await vi.advanceTimersByTimeAsync(MD_POLL_INTERVAL_MS * 3)
    expect(calls).toHaveLength(count)
  })

  it('目录与正文检索独立保留滚动位置，重复点击页签回到对应搜索框', async () => {
    const root = await mountView()
    const [catalog, results] = root.querySelectorAll<HTMLElement>('.lib-body')
    const [first, second] = root.querySelectorAll<HTMLButtonElement>('.tabs button')
    catalog.scrollTop = 674
    second.click()
    await flush()
    expect(document.activeElement).toBe(root.querySelector('.material-search input'))
    results.scrollTop = 2254
    first.click()
    await flush()
    expect(catalog.scrollTop).toBe(674)
    results.scrollTop = 0
    second.click()
    await flush()
    expect(results.scrollTop).toBe(2254)
    second.click()
    await flush()
    expect(document.activeElement).toBe(root.querySelector('.material-search input'))
    first.click()
    await flush()
    first.click()
    expect(document.activeElement).toBe(root.querySelector('.find input'))
  })

  it('正在检索时接收全局新查询，中断旧请求，不把检索词写进地址栏', async () => {
    const search = vi.spyOn(material,'searchMaterials').mockImplementationOnce(() => new Promise(() => {}))
      .mockResolvedValueOnce({hits:[],terms:['第二次'],errors:[],partial:[],checked:12,remaining:0,next_before:null})
    const root = await mountView()
    const store = useLibraryStore()
    store.incoming = {term:'第一次'}
    await flush()
    expect(search).toHaveBeenCalledTimes(1)
    store.incoming = {term:'第二次'}
    await flush()
    expect(search.mock.calls[0][1]?.aborted).toBe(true)
    expect(root.querySelector('.summary')?.textContent).toContain('已检查 12 份')
    expect(router.currentRoute.value.fullPath).toBe('/library')
    expect(store.incoming).toBeNull()
  })

  it('同一文件的多行备注遇到 409 时保留输入并对照新内容，选择后仍可继续编辑', async () => {
    const patch = vi.spyOn(api,'patchFile').mockRejectedValueOnce(new HttpError(409,'备注已被修改'))
      .mockResolvedValueOnce(makeFile({notes:'我的版本\n第二行'}))
    vi.spyOn(api,'getFile').mockResolvedValue(makeFile({notes:'管理员修订'}))
    const root = await mountView()
    const row = root.querySelector<HTMLElement>('.row[data-file="1"]')!
    row.querySelector<HTMLButtonElement>('.notes')!.click()
    await flush()
    const area = row.querySelector<HTMLTextAreaElement>('.notes-in')!
    area.value = '我的版本\n第二行'
    area.dispatchEvent(new Event('input'))
    area.dispatchEvent(new KeyboardEvent('keydown', { key:'Enter', isComposing:true }))
    area.dispatchEvent(new KeyboardEvent('keydown', { key:'Enter', shiftKey:true }))
    expect(patch).not.toHaveBeenCalled()
    area.dispatchEvent(new KeyboardEvent('keydown', { key:'Enter' }))
    await flush()
    expect(row.querySelector('.conflict')?.textContent).toContain('管理员修订')
    expect(area.value).toBe('我的版本\n第二行')
    row.querySelector<HTMLButtonElement>('.conflict button')!.click()
    await flush()
    expect(document.activeElement).toBe(area)
    area.dispatchEvent(new KeyboardEvent('keydown', { key:'Enter' }))
    await flush()
    expect(patch).toHaveBeenLastCalledWith(1,{notes:area.value,previous:'管理员修订'})
    expect(row.querySelector('.notes-in')).toBeNull()
    expect(document.activeElement).toBe(row.querySelector('.notes'))
    expect(row.textContent).toContain(area.value)
  })

  it('多文件上传保留逐个错误，重试只发送失败项', async () => {
    const upload = vi.spyOn(api,'uploadFile').mockResolvedValueOnce(makeFile({}))
      .mockRejectedValueOnce(new Error('空间不足')).mockResolvedValueOnce(makeFile({id:6}))
    const root = await mountView()
    const files = [new File(['A'],'a.txt'),new File(['B'],'b.txt')]
    const input = document.querySelector<HTMLInputElement>('#head-actions input[type=file]')!
    Object.defineProperty(input,'files',{value:files})
    input.dispatchEvent(new Event('change'))
    await flush()
    expect(root.querySelector('.progress')?.textContent).toContain('已保存 1 份 · 1 份失败')
    expect(root.querySelector('.progress details')?.textContent).toContain('b.txt · 空间不足')
    root.querySelector<HTMLButtonElement>('.progress button')!.click()
    await flush()
    expect(upload.mock.calls.map(([f])=>f.name)).toEqual(['a.txt','b.txt','b.txt'])
    expect(root.querySelector('.progress details')).toBeNull()
  })

  it('只在有剩余扫描页时展示数量，未配置密钥时不发送识别请求', async () => {
    const root = await mountView()
    const store = useLibraryStore()
    store.applyFile(makeFile({ id:3, md_status:'waiting',remaining_scan_pages:8 }))
    await flush()
    expect(root.querySelector('[data-s="md-waiting"]')?.textContent).toContain('还剩 8 页')
    expect(root.querySelector('.md-actions .mini')).toBeNull()
    expect(methodCalls('POST', '/reparse')).toHaveLength(0)
  })

  it('资料标题和续读按钮都使用目录中的上次阅读位置', async () => {
    const pos = {part:17,revision:'b'.repeat(64)}
    vi.spyOn(api,'searchFiles').mockResolvedValue({items:[makeFile({})],offset:0,total:1,positions:{1:pos}})
    const open = vi.spyOn(material,'readMaterial').mockImplementation(() => new Promise(() => {}))
    Object.assign(HTMLDialogElement.prototype, {
      showModal(this: HTMLDialogElement) { this.open = true },close(this: HTMLDialogElement) { this.open = false },
    })
    const root = await mountView()
    expect(root.querySelector('.read')?.textContent?.trim()).toBe('续读 17')
    for (const selector of ['.title','.read']) {
      root.querySelector<HTMLButtonElement>(selector)!.click()
      await flush()
      expect(open).toHaveBeenLastCalledWith(1,17,pos.revision,expect.any(AbortSignal))
      document.querySelector<HTMLButtonElement>('.material-reader .back')!.click()
      await flush()
    }
    expect(open).toHaveBeenCalledTimes(2)
  })
})
