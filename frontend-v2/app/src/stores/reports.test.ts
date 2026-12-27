import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { REPORTS_PAGE, useReportsStore } from './reports'
import type { Report } from '../api/reports'

function jsonResponse(payload: unknown, status = 200): Response {
  const text = payload === undefined ? '' : JSON.stringify(payload)
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => text,
    json: async () => (text ? JSON.parse(text) : undefined),
  } as unknown as Response
}

function makeReport(partial: Partial<Report>): Report {
  return {
    id: 1,
    report_type: 'daily',
    period_start: '2026-09-05',
    period_end: '2026-09-05',
    title: '日报 2026-09-05',
    content: '**今日** 完成 3 件事',
    model_name: 'example-model',
    created_at: '2026-09-05T08:00:00',
    ...partial,
  }
}

/** 按 URL 分派响应的最小 fetch 桩；返回捕获到的请求记录 */
function stubFetch(handler: (url: string, init?: RequestInit) => Response): { calls: [string, RequestInit | undefined][] } {
  const calls: [string, RequestInit | undefined][] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: unknown, init?: RequestInit) => {
      const url = String(input)
      calls.push([url, init])
      const item = url.match(/\/reports\/(\d+)$/)
      if (item && init?.method === 'GET') return jsonResponse(makeReport({ id: Number(item[1]) }))
      return handler(url, init)
    }),
  )
  return { calls }
}

describe('reports store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => vi.unstubAllGlobals())

  it('历史搜索词只走正文，按时间范围筛选，翻页以实际展示的末条为准', async () => {
    const store = useReportsStore()
    store.containsDay = '2026-12-31'
    store.keyword = '5%_校稿'
    store.filter = 'weekly'
    const { calls } = stubFetch((_url, init) => {
      const body = JSON.parse(String(init?.body))
      expect(body).toMatchObject({ day: '2026-12-31', q: '5%_校稿', report_type: 'weekly' })
      return jsonResponse(body.before_id ? [makeReport({ id: 10 })] :
        Array.from({ length: REPORTS_PAGE + 1 }, (_, i) => makeReport({ id: 10 + REPORTS_PAGE - i })))
    })
    await store.load()
    expect(store.more).toBe(true)
    expect(store.reports).toHaveLength(REPORTS_PAGE)
    await store.load(undefined, true)
    expect(calls.map(([url]) => url)).toEqual(['/ai/reports/search', '/ai/reports/40', '/ai/reports/search'])
    expect(JSON.parse(String(calls[2][1]?.body)).before_id).toBe(11)
    expect(store.reports).toHaveLength(REPORTS_PAGE + 1)
    expect(store.selectedId).toBe(10 + REPORTS_PAGE)
    expect(store.more).toBe(false)
  })

  it('快速切换筛选，迟到的旧结果不会覆盖新结果', async () => {
    const store = useReportsStore()
    let finish!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.endsWith('/9')
      ? Promise.resolve(jsonResponse(makeReport({ id: 9 }))) : String(init?.body).includes('weekly')
      ? Promise.resolve(jsonResponse([makeReport({ id: 9, report_type: 'weekly' })]))
      : new Promise<Response>(resolve => { finish = resolve })))
    const old = store.load()
    await store.setFilter('weekly')
    finish(jsonResponse([makeReport({ id: 2 })]))
    await old
    expect(store.selectedId).toBe(9)
    expect(store.loading).toBe(false)
  })

  it('全局搜索能直接读到末页报告，追加列表不跳回首条', async () => {
    const store = useReportsStore()
    const { calls } = stubFetch((_url, init) =>
      jsonResponse(String(init?.body).includes('before_id') ? [makeReport({ id: 2 }), makeReport({ id: 1 })]
        : Array.from({ length: REPORTS_PAGE + 1 }, (_, i) => makeReport({ id: REPORTS_PAGE + 2 - i }))))
    await store.load(1)
    expect(store.located?.id).toBe(1)
    expect(store.selected?.id).toBe(1)
    await store.load(undefined, true)
    expect(store.located).toBeNull()
    expect(store.selected?.id).toBe(1)
    expect(calls).toHaveLength(3)
  })

  it('连续选择时只显示最后点击的正文，读取失败时保留目录', async () => {
    const store = useReportsStore()
    const rows = [makeReport({ id: 4 }), makeReport({ id: 5 })]
    store.reports = rows
    let finish!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn((url: string) => url.endsWith('/4')
      ? new Promise<Response>(resolve => { finish = resolve })
      : Promise.resolve(jsonResponse(rows[1]))))
    const old = store.select(4)
    await store.select(5)
    finish(jsonResponse(rows[0]))
    await old
    expect(store.selected?.id).toBe(5)
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: '报告不存在' }, 404)))
    await store.select(4)
    expect(store.selected).toBeNull()
    expect(store.readError).toBe('报告不存在')
    expect(store.reports).toHaveLength(2)
  })

  it('复盘按目标日请求，旧日期失败不影响新日期', async () => {
    const store = useReportsStore()
    let finish!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn((url: string) => url.includes('report_type=daily') && url.includes('target_date=2026-12-11')
      ? Promise.resolve(jsonResponse({ period_start: '2026-12-11' }))
      : new Promise<Response>(resolve => { finish = resolve })))
    const old = store.loadReview('weekly', '2026-11-05')
    await store.loadReview('daily', '2026-12-11')
    finish(jsonResponse({ detail: '旧日' }, 500))
    await old
    expect(store.reviewError).toBeNull()
    expect(store.review?.period_start).toBe('2026-12-11')
    expect(store.reviewLoading).toBe(false)
  })

  it('本地保存显式传日期和模式，重复记录去重，不污染其他类型的列表', async () => {
    const store = useReportsStore()
    const { calls } = stubFetch(() => jsonResponse(makeReport({ id: 35, report_type: 'weekly', model_name: 'local' })))
    store.filter = 'daily'
    expect((await store.generate('weekly', '2026-09-05', true))?.id).toBe(35)
    expect(store.reports).toBeNull()
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ target_date: '2026-09-05', local: true })
    store.clearFilters()
    await store.generate('weekly', '2026-09-05', true)
    await store.generate('weekly', '2026-09-05', true)
    expect(store.reports).toHaveLength(1)
  })

  it('load 成功：落定列表并默认选中首条', async () => {
    const store = useReportsStore()
    stubFetch(() => jsonResponse([makeReport({ id: 2 }), makeReport({ id: 1 })]))
    await store.load()
    expect(store.reports).toHaveLength(2)
    expect(store.selectedId).toBe(2)
    expect(store.selected?.title).toBe('日报 2026-09-05')
    expect(store.error).toBeNull()
  })

  it('load 失败：error 落定，reports 保持原状', async () => {
    const store = useReportsStore()
    stubFetch(() => jsonResponse({ detail: 'boom' }, 500))
    await store.load()
    expect(store.error).toBe('boom')
    expect(store.reports).toBeNull()
  })

  it('setFilter 带 report_type 重拉目录；选中项被过滤掉时回落首条', async () => {
    const store = useReportsStore()
    const { calls } = stubFetch((_url, init) => {
      if (JSON.parse(String(init?.body)).report_type === 'weekly') return jsonResponse([makeReport({ id: 9, report_type: 'weekly' })])
      return jsonResponse([makeReport({ id: 1 }), makeReport({ id: 2, report_type: 'weekly' })])
    })
    await store.load()
    expect(store.selectedId).toBe(1)
    await store.setFilter('weekly')
    expect(JSON.parse(String(calls[2][1]?.body)).report_type).toBe('weekly')
    expect(store.selectedId).toBe(9)
  })

  it('生成成功会更新目录，保持读者选择的正文', async () => {
    const store = useReportsStore()
    stubFetch((_url, init) => {
      if (init?.method === 'POST' && !String(_url ?? '').includes('search')) return jsonResponse(makeReport({ id: 3, title: '日报 2026-09-05 (2)' }))
      return jsonResponse([makeReport({ id: 1 })])
    })
    await store.load()
    await store.generate('daily')
    expect(store.reports?.[0].id).toBe(3)
    expect(store.selectedId).toBe(1)
    expect(store.actionError).toBeNull()
  })

  it('generate 422（LLM 不可用）：actionError 透出后端 detail，列表不动', async () => {
    const store = useReportsStore()
    stubFetch((_url, init) => {
      if (init?.method === 'POST' && !String(_url ?? '').includes('search')) return jsonResponse({ detail: '报告生成失败：429 额度' }, 422)
      return jsonResponse([makeReport({ id: 1 })])
    })
    await store.load()
    await store.generate('weekly')
    expect(store.actionError).toBe('报告生成失败：429 额度')
    expect(store.reports).toHaveLength(1)
    expect(store.generating).toEqual([])
  })

  it('generate 同类型进行中不并发', async () => {
    const store = useReportsStore()
    let resolvePost: ((r: Response) => void) | null = null
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: unknown, init?: RequestInit) => {
        if (init?.method === 'POST' && !String(_url ?? '').includes('search')) return new Promise<Response>((res) => (resolvePost = res))
        return Promise.resolve(jsonResponse([]))
      }),
    )
    await store.load()
    const p1 = store.generate('daily')
    const p2 = store.generate('daily')
    expect(store.generating).toEqual(['daily'])
    resolvePost!(jsonResponse(makeReport({ id: 5 })))
    await Promise.all([p1, p2])
    expect(store.reports?.map((r) => r.id)).toEqual([5])
  })

  it('remove 成功：移除并回落选中；失败落 actionError', async () => {
    const store = useReportsStore()
    let failDelete = false
    stubFetch((_url, init) => {
      if (init?.method === 'DELETE') return failDelete ? jsonResponse({ detail: '报告不存在' }, 404) : jsonResponse(undefined, 204)
      return jsonResponse([makeReport({ id: 1 }), makeReport({ id: 2 })])
    })
    await store.load()
    expect(store.selectedId).toBe(1)
    await store.remove(1)
    expect(store.reports?.map((r) => r.id)).toEqual([2])
    expect(store.selectedId).toBe(2)

    failDelete = true
    await store.remove(2)
    expect(store.actionError).toBe('报告不存在')
    expect(store.reports).toHaveLength(1)
  })
})
