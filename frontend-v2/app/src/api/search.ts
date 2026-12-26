import type { components } from './contracts/rest'
import { request } from './http'

type Schemas = components['schemas']
export type SearchGroup = Schemas['SearchGroup']
export type SearchHit = Schemas['LocalSearchHit']
export type SearchKind = SearchGroup['kind']
export type SearchScope = NonNullable<Schemas['SearchRequest']['scope']>

export function searchLocal(body: Schemas['SearchRequest'], signal: AbortSignal) {
  return request<SearchGroup[]>('/api/search', { method: 'POST', body, signal })
}
