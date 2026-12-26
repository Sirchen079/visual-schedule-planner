// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useRunStore } from '../../stores/run'
import { http, HttpError } from '../../api/http'
import ApprovalCard from './ApprovalCard.vue'

let app: App
let run: ReturnType<typeof useRunStore>

function card(tool: string, args: Record<string, unknown>, before?: Record<string, unknown>) {
  run.consume({ v: 1, type: 'tool_approval_requested', action_id: 12, tool, args, before,
    preview: '2026-09-11', grant_available: false })
  app = createApp(ApprovalCard, { approval: run.approvalLedger[0] })
  app.mount('#root')
}
beforeEach(() => {
  setActivePinia(createPinia())
  run = useRunStore()
  document.body.innerHTML = '<div id="root"></div>'
})
afterEach(() => {
  app.unmount()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('按日期核对修改', () => {
  it('预览日记新旧正文，保留原心情，以纯文本显示', () => {
    card('write_journal', { content: '新正文' }, { content: '手写的\n<i>原文</i>', mood: 'calm' })
    const rows = [...document.querySelectorAll('.version')].map(node => node.textContent)
    expect(rows).toHaveLength(2)
    expect(rows[0]).toContain('手写的\n<i>原文</i>')
    expect(rows[1]).toContain('新正文')
    expect(rows[1]).toContain('平静')
    expect(document.querySelector('.version i, .btn-always')).toBeNull()
  })
  it('只修改备注时，时段沿用原值', () => {
    card('assign_task_to_day', { note: '新地址' }, { note: '旧地址', start_time: '09:00', end_time: '10:00' })
    const rows = document.querySelectorAll('.version')
    expect(rows[1]?.textContent).toContain('09:00 – 10:00')
    expect(rows[1]?.textContent).toContain('新地址')
  })
  it('过时的卡只允许拒绝，不能重复批准', async () => {
    card('write_journal', { content: '内容' }, { content: '原文' })
    const post = vi.spyOn(http, 'post').mockRejectedValue(new HttpError(409, '记录已变更。请拒绝旧操作，重新核对当前内容。'))
    await run.approve(12)
    await nextTick()
    expect(document.querySelector('.btn-ok')).toBeNull()
    expect(document.querySelector('.btn-no')?.textContent).toContain('拒绝旧操作')
    await run.approve(12)
    expect(post).toHaveBeenCalledTimes(1)
  })
})
