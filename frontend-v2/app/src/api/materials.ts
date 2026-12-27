import type { components } from './contracts/rest'
import { request } from './http'
type S = components['schemas']
export type MaterialRead = S['MaterialRead']
export type ReadingPosition = S['ReadingPosition']
export type DocumentResults = S['DocumentResults']
export type DocumentHit = S['DocumentHit']
export interface ReaderStart {
  fileId: number
  part?: number
  revision?: string
  terms?: string[]
  parts?: number[]
  quote?: string
}

export function readMaterial(id: number, part = 1, revision?: string, signal?: AbortSignal): Promise<MaterialRead> {
  return request(`/api/materials/${id}`, { query: { part, revision }, signal })
}

export function saveReadingPosition(id: number, position: ReadingPosition): Promise<ReadingPosition> {
  return request(`/api/materials/${id}/position`, { method: 'PUT', body: position })
}

export function searchMaterials(body: S['DocumentQuery'], signal?: AbortSignal): Promise<DocumentResults> {
  return request('/api/materials/search', { method: 'POST', body, signal })
}

export function materialTarget(file: number, part = 1, revision?: string): string {
  const query = new URLSearchParams({ file: String(file), part: String(part) })
  if (revision) query.set('revision', revision)
  return '/library?' + query.toString()
}
