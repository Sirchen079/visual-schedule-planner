import type { components } from './contracts/rest'
import { http } from './http'

type Schemas = components['schemas']
export type InboxItem = Schemas['InboxRead']
export type InboxProposal = Schemas['Revision']['proposal']
export type InboxStatus = InboxItem['status']
export type InboxKind = InboxProposal['kind']
export type InboxQuery = Schemas['InboxQuery']
export type InboxPage = Schemas['InboxPage']
export const listInbox = (filters: InboxQuery): Promise<InboxPage> => http.post('/api/inbox/search', filters)
export const readInbox = (id: number): Promise<InboxItem> => http.get(`/api/inbox/${id}`)
export const captureInbox = (body: Schemas['CaptureBatch']): Promise<InboxItem[]> => http.post('/api/inbox', body)
export const reviseInbox = (id: number, body: Schemas['Revision']): Promise<InboxItem> => http.put(`/api/inbox/${id}`, body)
export const applyInbox = (row: InboxItem): Promise<InboxItem> => http.post(`/api/inbox/${row.id}/apply`, { version: row.version })
export const rejectInbox = (row: InboxItem): Promise<InboxItem> => http.post(`/api/inbox/${row.id}/reject`, { version: row.version })
