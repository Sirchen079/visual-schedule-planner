/** 资料库 REST 接口。上传使用 multipart 表单；类型来自生成的 rest.d.ts。 */
import type { components } from './contracts/rest'
import { downloadFile } from './download'
import { http, HttpError } from './http'

type schemas = components['schemas']

/** 文件解析状态标签；未知状态保留原值。 */
export type ParseStatus = 'parsed' | 'pending' | 'unsupported' | 'failed' | (string & {})

export type MdStatus = 'none' | 'done' | 'waiting' | 'pending' | 'failed' | (string & {})
export type LibraryFile = schemas['FileOut'] & { md_status: MdStatus }
export type FileQuery = schemas['FileQuery']
export type FilePage = Omit<schemas['FilePage'], 'items'> & { items: LibraryFile[] }
export type FilePatchInput = schemas['NotesEdit']

export function searchFiles(filters: FileQuery): Promise<FilePage> {
  return http.post('/api/files/search', filters)
}

export function saveLink(link: schemas['LinkCreate']): Promise<LibraryFile> {
  return http.post('/api/files/links', link)
}

export function downloadOriginal(file: LibraryFile): Promise<void> {
  return downloadFile(`/api/files/${file.id}/download`, {}, file.original_name, '原文件')
}

export function listFiles(q?: string): Promise<LibraryFile[]> {
  return http.get<LibraryFile[]>('/api/files', q ? { q } : undefined)
}

/** 单个文件详情（md_status 轮询与 reparse 后的同步来源）。 */
export function getFile(fileId: number): Promise<LibraryFile> {
  return http.get<LibraryFile>(`/api/files/${fileId}`)
}

/** 重新解析：清除解析缓存重建（Markdown 管道升级 / OCR 失败重试）。
 * 400=链接资源不可重建；404=文件不存在；422=解析失败（detail 有原因）。 */
export function reparseFile(fileId: number): Promise<LibraryFile> {
  return http.post<LibraryFile>(`/api/files/${fileId}/reparse`)
}

export function listTrashFiles(): Promise<LibraryFile[]> {
  return http.get<LibraryFile[]>('/api/files/trash')
}

export function patchFile(fileId: number, patch: FilePatchInput): Promise<LibraryFile> {
  return http.patch<LibraryFile>(`/api/files/${fileId}`, patch)
}

export function deleteFile(fileId: number): Promise<void> {
  return http.del(`/api/files/${fileId}`)
}

export function restoreFile(fileId: number): Promise<LibraryFile> {
  return http.post<LibraryFile>(`/api/files/${fileId}/restore`)
}

export function purgeFile(fileId: number): Promise<void> {
  return http.del(`/api/files/${fileId}/purge`)
}

export function listTaskFiles(taskId: number): Promise<LibraryFile[]> {
  return http.get<LibraryFile[]>(`/api/files/tasks/${taskId}`)
}

/** 从 FastAPI 错误体提取可读消息（与 http.normalizeError 同语义，multipart 场景复用）。 */
async function normalizeError(res: Response): Promise<HttpError> {
  let message = `请求失败（HTTP ${res.status}）`
  try {
    const data: unknown = await res.json()
    if (data && typeof data === 'object') {
      const d = data as Record<string, unknown>
      if (typeof d.detail === 'string') message = d.detail
    }
  } catch {
    // 错误体不是 JSON，保留默认消息
  }
  return new HttpError(res.status, message)
}

/** 上传文件和可选 notes 表单字段，返回新文件记录。 */
export async function uploadFile(file: File, notes?: string): Promise<LibraryFile> {
  const form = new FormData()
  form.append('file', file)
  if (notes) form.append('notes', notes)
  let res: Response
  try {
    res = await fetch('/api/files', {
      method: 'POST',
      body: form,
    })
  } catch {
    throw new HttpError(0, '无法连接知时的本地服务，请稍后重试。')
  }
  if (!res.ok) throw await normalizeError(res)
  const text = await res.text()
  return JSON.parse(text) as LibraryFile
}
