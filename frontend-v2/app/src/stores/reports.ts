import { defineStore } from 'pinia'
import {
  createReport, deleteReport, getReport, getReview, listReports,
  type GeneratableReportType, type Report, type ReportEntry, type ReportType, type Review,
} from '../api/reports'

export type ReportFilter = ReportType | 'all'
export const REPORTS_PAGE = 30

export const useReportsStore = defineStore('reports', {
  state: () => ({
    reports: null as ReportEntry[] | null,
    filter: 'all' as ReportFilter,
    keyword: '',
    incoming: null as { id: number; term: string } | null,
    containsDay: '',
    selectedId: null as number | null,
    selected: null as Report | null,
    reading: false,
    readRequest: 0,
    readError: null as string | null,
    loading: false,
    more: false,
    loadingMore: false,
    request: 0,
    error: null as string | null,
    moreError: null as string | null,
    generating: [] as GeneratableReportType[],
    deleting: [] as number[],
    actionError: null as string | null,
    review: null as Review | null,
    reviewLoading: false,
    reviewError: null as string | null,
    reviewRequest: 0,
    refreshKey: 0,
  }),
  getters: {
    located(state): Report | null {
      if (!state.selected || state.reports?.some(row => row.id === state.selectedId)) return null
      return state.selected
    },
    filtered: state => !!(state.filter !== 'all' || state.keyword || state.containsDay),
  },
  actions: {
    async loadReview(type: GeneratableReportType, day: string) {
      const request = ++this.reviewRequest
      this.reviewLoading = true
      this.reviewError = null
      try {
        const data = await getReview(type, day)
        if (request === this.reviewRequest) this.review = data
      } catch (e) {
        if (request === this.reviewRequest) this.reviewError = e instanceof Error ? e.message : '复盘数据加载失败'
      } finally {
        if (request === this.reviewRequest) this.reviewLoading = false
      }
    },
    clearFilters() {
      this.filter = 'all'
      this.keyword = ''
      this.containsDay = ''
    },
    /** 额外读取一条目录项判断是否有下一页。正文只保留当前一份。 */
    async load(targetId?: number, append = false) {
      if (append && (!this.more || this.loading || this.loadingMore)) return
      const request = ++this.request
      this.loading = !append
      this.loadingMore = append
      this.moreError = this.error = null
      const current = append && this.reports ? this.reports : []
      try {
        const rows = await listReports({
          report_type: this.filter === 'all' ? undefined : this.filter,
          q: this.keyword || undefined, day: this.containsDay || undefined,
          before_id: current[current.length - 1]?.id, limit: REPORTS_PAGE + 1,
        })
        if (request !== this.request) return
        const page = [...current, ...rows.slice(0, REPORTS_PAGE)]
        this.more = rows.length > REPORTS_PAGE
        this.reports = page
        if (!append) {
          const currentId = page.find(row => row.id === this.selectedId)?.id
          await this.select(targetId ?? currentId ?? page[0]?.id ?? null)
        }
      } catch (e) {
        if (request !== this.request) return
        const message = e instanceof Error ? e.message : '报告加载失败'
        if (append) this.moreError = message
        else this.error = message
      } finally {
        if (request === this.request) this.loading = this.loadingMore = false
      }
    },
    async setFilter(filter: ReportFilter) {
      if (filter === this.filter) return
      this.filter = filter
      await this.load()
    },
    async select(id: number | null, report?: Report) {
      const request = ++this.readRequest
      this.selectedId = id
      this.readError = this.actionError = null
      this.reading = false
      if (report || id === null) {
        this.selected = report ?? null
        return
      }
      if (this.selected?.id === id) return
      this.selected = null
      this.reading = true
      try {
        const row = await getReport(id)
        if (request === this.readRequest) this.selected = row
      } catch (e) {
        if (request === this.readRequest) this.readError = e instanceof Error ? e.message : '正文加载失败'
      } finally {
        if (request === this.readRequest) this.reading = false
      }
    },
    async generate(type: GeneratableReportType, day?: string, local = false) {
      if (this.generating.includes(type)) return
      this.generating.push(type)
      this.actionError = null
      try {
        const row = await createReport(type, day, local)
        if (!this.filtered || (this.filter === row.report_type && !this.keyword && !this.containsDay)) {
          const rest = (this.reports ?? []).filter(r => r.id !== row.id)
          this.reports = [row, ...rest].sort((a, b) => b.id - a.id)
        }
        return row
      } catch (e) {
        this.actionError = e instanceof Error ? e.message : '报告生成失败'
      } finally {
        this.generating = this.generating.filter(t => t !== type)
      }
    },
    async remove(id: number) {
      if (this.deleting.includes(id)) return
      this.deleting.push(id)
      this.actionError = null
      try {
        await deleteReport(id)
        const rest = (this.reports ?? []).filter(r => r.id !== id)
        this.reports = rest
        if (this.selectedId === id) await this.select(rest[0]?.id ?? null)
        return true
      } catch (e) {
        this.actionError = e instanceof Error ? e.message : '删除失败'
        return false
      } finally {
        this.deleting = this.deleting.filter(x => x !== id)
      }
    },
  },
})
