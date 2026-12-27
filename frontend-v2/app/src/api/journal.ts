/** 日记 REST 接口。列表按日期倒序；无指定日期的日记时返回 null；保存使用幂等 upsert。 */
import type { components } from './contracts/rest'
import { http, request } from './http'
import { downloadFile } from './download'

type schemas = components['schemas']

/** 日记条目 = 生成 JournalEntryOut（mood 生成面为可选可空）。 */
export type JournalEntry = schemas['JournalEntryOut']
export type JournalPreview = Pick<JournalEntry, 'date' | 'content' | 'mood'>
export type JournalDraft = schemas['JournalDraftOut']

/** upsert 入参 = 生成 JournalUpsert：content 全量覆盖，mood 可空（清除心情）。 */
export type JournalUpsertInput = schemas['JournalUpsert']

export function listJournal(limit = 30, before?: string): Promise<JournalPreview[]> {
  return http.get<schemas['JournalPreview'][]>('/api/journal/history', { limit, before })
}

export function getJournalToday(): Promise<JournalEntry | null> {
  return http.get<JournalEntry | null>('/api/journal/today')
}

export function getJournalDay(day: string): Promise<JournalEntry | null> {
  return http.get<JournalEntry | null>(`/api/journal/${day}`)
}

export function upsertJournalDay(day: string, input: JournalUpsertInput): Promise<JournalEntry> {
  return http.put<JournalEntry>(`/api/journal/${day}`, input)
}

export type JournalTrashItem = schemas['JournalTrashItem']
export type JournalTrashPage = schemas['JournalTrashPage']
export type JournalFilter = schemas['JournalFilter']
export type JournalRange = schemas['JournalRange']
export const moveJournalDay = (day: string, expected: string) =>
  http.post<JournalTrashItem>(`/api/journal/${day}/trash`, { expected_updated_at: expected })
export const listDeletedJournals = () => http.get<JournalTrashItem[]>('/api/journal/trash')
export const previewJournal = (id: number) => http.get<JournalTrashPage>(`/api/journal/trash/${id}`)
export const restoreJournal = (id: number, day?: string) =>
  http.post<JournalEntry>(`/api/journal/trash/${id}/restore`, { day })
export const purgeJournal = (id: number) => http.del(`/api/journal/trash/${id}`)
export const journalRange = (body: JournalFilter, signal: AbortSignal) =>
  request<JournalRange>('/api/journal/selection', { method: 'POST', body, signal })
export const exportJournal = (filters: JournalFilter, filename: string) =>
  downloadFile('/api/journal/export', filters, filename, '日记')

export function listJournalDrafts(): Promise<JournalDraft[]> {
  return http.get('/api/journal/drafts')
}

export function writeJournalDraft(day: string, draft: JournalDraft | undefined): Promise<void> {
  const path = `/api/journal/drafts/${day}`
  if (!draft) return http.del(path)
  const { content, mood, base_updated_at } = draft
  return http.put(path, { content, mood, base_updated_at })
}
