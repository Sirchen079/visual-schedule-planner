/** AI 会话与附件 REST 接口。历史消息包含展示文本、附件及持久化的执行元数据。 */
import { HttpError, http, request } from './http'
import type { components } from './contracts/rest'
import { downloadFile } from './download'
import type { UserInputRequest } from './userInput'

export interface ConversationSummary {
  id: number
  title: string
  updated_at: string
  preview?: string | null
}

export interface AttachmentMeta {
  id: number
  name: string
  excerpt?: string
}

/** 持久化消息的展示数据，包括文本、附件、推理和工具执行记录。 */
export interface ConversationMessageDisplay {
  text: string
  brainstorm_mode?: boolean
  run_id?: string
  /** 运行中插话行（steering）：已注入当轮并落库的独立 user 消息 */
  steered?: boolean
  status?: string
  error?: string | null
  reasoning?: string
  tools?: Array<Record<string, unknown>>
  questions?: UserInputRequest[]
  attachments?: AttachmentMeta[]
}

export interface ConversationMessage {
  id: number
  role: 'user' | 'assistant' | string
  display: ConversationMessageDisplay
  created_at: string
}

export interface UploadAttachmentResult {
  file_id: number
  name: string
  /** 解析类型：text/csv/docx/xlsx/pptx/pdf/image/audio/video，失败为 failed（后端 detect_media/parse）。 */
  kind: string
  parse_status: string
}

/** 附件解析类型 → 展示文案（前端此前无 kind 映射，这里集中维护；新增类型如 pptx 补进表即可）。 */
export function attachmentKindLabel(kind: string): string {
  const map: Record<string, string> = {
    text: '文本',
    csv: 'CSV',
    docx: 'Word',
    xlsx: 'Excel',
    pptx: 'PPT',
    pdf: 'PDF',
    image: '图片',
    audio: '音频',
    video: '视频',
    failed: '解析失败',
  }
  return map[kind] ?? kind
}

export const HISTORY_PAGE = 40
export const CONVERSATION_PAGE = 30

export function listConversations(offset = 0, ids?: number[], signal?: AbortSignal) {
  const query = new URLSearchParams({ limit: String(ids ? ids.length : CONVERSATION_PAGE + 1), offset: String(offset) })
  ids?.forEach(id => query.append('ids', String(id)))
  return request<ConversationSummary[]>('/ai/conversations?' + query, { signal })
}

export function getConversationMessages(cid: number, before?: number): Promise<ConversationMessage[]> {
  return http.get<ConversationMessage[]>(`/ai/conversations/${cid}`, { limit: HISTORY_PAGE, before })
}

export type ConversationContext = components['schemas']['ConversationContext']
export type ReadingDirection = 'before' | 'around' | 'after'

export function conversationContext(cid: number, mid: number, direction: ReadingDirection, signal: AbortSignal) {
  return request<ConversationContext>(`/ai/conversations/${cid}/context/${mid}`, { query: { direction }, signal })
}

export function renameConversation(cid: number, title: string) {
  return http.patch<components['schemas']['ConversationTitleOut']>(`/ai/conversations/${cid}/title`, { title })
}

export function exportConversation(cid: number, title: string) {
  const name = title.replace(/[\\/:*?"<>|]/g, '-').slice(0, 80)
  return downloadFile(`/ai/conversations/${cid}/markdown`, {}, `知时会话-${name}-${cid}.md`, '会话')
}

export function deleteConversation(cid: number): Promise<void> {
  return http.del(`/ai/conversations/${cid}`)
}

/** multipart 上传：不能用 http.ts 的 JSON 封装，直接 FormData（fetch 自动设 boundary）。 */
export async function uploadAttachment(file: File): Promise<UploadAttachmentResult> {
  const form = new FormData()
  form.append('file', file)
  let res: Response
  try {
    res = await fetch('/ai/attachments', { method: 'POST', body: form })
  } catch {
    throw new HttpError(0, '网络错误：无法连接本地服务（127.0.0.1:8421）')
  }
  if (!res.ok) throw await normalizeError(res)
  return (await res.json()) as UploadAttachmentResult
}

async function normalizeError(res: Response): Promise<HttpError> {
  // 与 http.ts 的 normalizeError 同规（避免导出该内部函数，这里复制最小实现）
  let message = `请求失败（HTTP ${res.status}）`
  try {
    const data: unknown = await res.json()
    if (data && typeof data === 'object') {
      const d = data as Record<string, unknown>
      if (typeof d.detail === 'string') message = d.detail
    }
  } catch {
    // 非 JSON 错误体
  }
  return new HttpError(res.status, message)
}
