/** 按当前筛选请求文件，文件名由调用页面提供，筛选词不进入 URL。 */
export async function downloadFile(path: string, filters: object, filename: string, label: string) {
  const response = await fetch(path, {
    method: 'POST', body: JSON.stringify(filters), headers: { 'Content-Type': 'application/json' },
  })
  if (!response.ok) {
    const reason = await response.json().catch(() => null)
    throw new Error(typeof reason?.detail === 'string' ? reason.detail : `${label}导出失败（${response.status}），请重试。`)
  }
  saveBlob(await response.blob(), filename)
}

export function saveBlob(blob: Blob, filename: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
