import type { components } from './contracts/rest'
import { http } from './http'

export type ReportType = 'briefing' | 'daily' | 'weekly'
export type GeneratableReportType = Exclude<ReportType, 'briefing'>
export type Report = components['schemas']['ReportOut']
export type ReportEntry = components['schemas']['ReportEntry']
export type Review = components['schemas']['Review']
export type ReportSearch = components['schemas']['ReportSearch']

export function getReview(reportType: GeneratableReportType, day: string): Promise<Review> {
  return http.get('/ai/review', { report_type: reportType, target_date: day })
}

/** 目录不含正文，搜索词不进入地址或访问日志。 */
export function listReports(filters: ReportSearch = {}): Promise<ReportEntry[]> {
  return http.post('/ai/reports/search', filters)
}

export function getReport(id: number): Promise<Report> {
  return http.get('/ai/reports/' + id)
}

export function createReport(reportType: GeneratableReportType, targetDate?: string, local = false): Promise<Report> {
  return http.post('/ai/reports/' + reportType, { target_date: targetDate, local })
}

export function deleteReport(reportId: number): Promise<void> {
  return http.del('/ai/reports/' + reportId)
}
