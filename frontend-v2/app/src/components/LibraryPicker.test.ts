// @vitest-environment jsdom
import { createApp, nextTick, type App } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as files from '../api/files'
import * as research from '../api/research'
import { useConversationStore } from '../stores/conversation'
import { useRunStore } from '../stores/run'
import ChatInput from './chat/ChatInput.vue'
import ResearchView from '../views/ResearchView.vue'

vi.mock('./ResearchWatch.vue', () => ({default: {render: () => null}}))
vi.mock('./ResearchFollowups.vue', () => ({default: {render: () => null}}))
vi.mock('./ResearchFeedback.vue', () => ({default: {render: () => null}}))
vi.mock('./ResearchPlanHistory.vue', () => ({default: {render: () => null}}))

const file = (id: number, name = '资料' + id): files.LibraryFile => ({
  id, original_name: name, size: 1388, mime_type: 'text/plain', notes: '备注' + id, storage_path: 'attachments/name.txt',
  resource_type: 'file', parse_status: 'parsed', md_status:'done', uploaded_at:'2026-01-01T12:34:56',
})
function page(items: files.LibraryFile[], total = items.length, offset = 0): files.FilePage {
  return {items, total, offset, positions: {}}
}
const open = 'button[aria-label="从资料库添加附件"]'
const input = (s: string) => document.querySelector<HTMLInputElement>(s)!
const search = () => input('input[aria-label="搜索资料库"]')
const choose = (id: number) => input('.options input[aria-label="资料' + id + '"]')
const button = (name: string) => Array.from(document.querySelectorAll('button')).find(b =>
  b.textContent?.trim() === name || b.getAttribute('aria-label') === name)!
const flush = async () => { await vi.advanceTimersByTimeAsync(0); await nextTick() }
async function find(q: string) {
  search().value = q
  search().dispatchEvent(new Event('input', {bubbles: true}))
  await nextTick()
  await vi.advanceTimersByTimeAsync(160)
}

let app: App
function mount() {
  app = createApp(ChatInput)
  app.use(createPinia()).mount('#app')
  return useConversationStore()
}
beforeEach(() => {
  document.body.innerHTML = '<div id="app"></div>'
  vi.useFakeTimers()
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
})
afterEach(() => {
  app.unmount()
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('从资料库复用文件', () => {
  it('跨页和筛选保留选择，只把新附件写进当前草稿，保持输入光标', async () => {
    const call = vi.spyOn(files, 'searchFiles').mockResolvedValueOnce(page([file(1), file(2)], 21))
      .mockResolvedValueOnce(page([file(21)], 21, 20)).mockResolvedValueOnce(page([file(10)]))
    const conv = mount()
    const send = vi.spyOn(useRunStore(), 'sendMessage')
    conv.draftText = '草稿文本'
    conv.addAttachments([{id:1, name:'资料1'}])
    input(open).click()
    await flush()
    expect(document.activeElement).toBe(search())
    expect(choose(1).checked && choose(1).disabled).toBe(true)
    choose(2).click()
    await nextTick()
    button('下一页').click()
    await flush()
    expect(call).toHaveBeenLastCalledWith({query:'', kind:'attachment', offset:20, limit:20})
    choose(21).click()
    await find('备注10')
    expect(document.querySelector('.note mark')?.textContent).toBe('备注10')
    button('取消选择 资料2').click()
    choose(10).click()
    await nextTick()
    button('添加到草稿 (2)').click()
    await flush()
    expect(conv.attachmentIds).toEqual([1,21,10])
    expect(conv.drafts.new).toEqual({text:'草稿文本', attachments:conv.draftAttachments})
    expect(document.activeElement).toBe(input('.ta'))
    expect(input('.ta').selectionStart).toBe(4)
    expect(send).not.toHaveBeenCalled()
    button('移除附件 资料21').click()
    expect(conv.attachmentIds).toEqual([1,10])
  })

  it('新查询优先，失效的响应不覆盖选择，按 Esc 不修改草稿', async () => {
    let complete!: (result:files.FilePage) => void
    vi.spyOn(files, 'searchFiles').mockResolvedValueOnce(page([file(1)]))
      .mockImplementationOnce(() => new Promise(r => { complete = r }))
      .mockResolvedValueOnce(page([file(3)]))
    const conv = mount()
    input(open).click()
    await flush()
    choose(1).click()
    await find('2')
    await find('3')
    complete(page([file(2)]))
    await flush()
    expect(choose(3)).not.toBeNull()
    expect(choose(2)).toBeNull()
    expect(button('取消选择 资料1')).toBeTruthy()
    input('dialog').dispatchEvent(new Event('cancel', {cancelable:true}))
    await nextTick()
    expect(input('dialog')).toBeNull()
    expect(conv.draftAttachments).toEqual([])
  })

  it('读取失败可重试，草稿上限与服务端同步，切换会话关闭旧窗口', async () => {
    vi.spyOn(files, 'searchFiles').mockRejectedValueOnce(new Error('暂时不可用'))
      .mockResolvedValue(page([file(50),file(51)]))
    const conv = mount()
    conv.addAttachments(Array.from({length:49}, (_,i) => ({id:i+1,name:'附件'})))
    input(open).click()
    await flush()
    expect(input('[role="alert"]').textContent).toContain('暂时不可用')
    button('重试').click()
    await flush()
    choose(50).click()
    await nextTick()
    expect(choose(51).disabled).toBe(true)
    expect(choose(50).disabled).toBe(false)
    conv.viewVersion++
    await nextTick()
    expect(input('dialog')).toBeNull()
    expect(conv.draftAttachments).toHaveLength(49)
  })

  it('项目只列文档，混合结果只保留失败项，重试不会重复关联', async () => {
    const project = {id:7, status:'active', spec:{title:'研究主题'}, total_tasks:0, completed_tasks:0} as research.Project
    vi.spyOn(research, 'listProjects').mockResolvedValue([project])
    vi.spyOn(research, 'readProject').mockResolvedValue({project, sources:[], tasks:[], revision_targets:[]} as unknown as research.ProjectDetail)
    const call = vi.spyOn(files, 'searchFiles').mockResolvedValue(page([file(6),file(7)]))
    const source = (library_file_id:number) => ({library_file_id,status:'verified'} as research.ResearchSource)
    const link = vi.spyOn(research, 'attachMaterial').mockResolvedValueOnce(source(6))
      .mockRejectedValueOnce(new Error('无法读取 DOCX')).mockResolvedValueOnce(source(7))
    const router = createRouter({ history:createMemoryHistory(), routes:[
      {path:'/research', name:'research', component:ResearchView},
    ]})
    await router.push('/research?project=7')
    app = createApp(ResearchView)
    app.use(createPinia()).use(router).mount('#app')
    await flush()
    button('从资料库选择').click()
    await flush()
    expect(call.mock.calls[0][0].kind).toBe('document')
    choose(6).click()
    choose(7).click()
    await nextTick()
    button('关联到项目 (2)').click()
    await flush()
    expect(document.querySelector('.form-error')?.textContent).toContain('资料7')
    expect(choose(6).disabled).toBe(true)
    expect(choose(7).checked).toBe(true)
    button('关联到项目 (1)').click()
    await flush()
    expect(link.mock.calls).toEqual([[7,6],[7,7],[7,7]])
    expect(input('dialog')).toBeNull()
  })
})
