// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useBackupStore, type BackupBridge, type BackupState } from '../../stores/backup'
import BackupSettings from './BackupSettings.vue'

const info = {
  version: '2.32.0', createdAt: '2026-12-25T10:00:00+08:00', size: 2500000,
  counts: { tasks: 128, events: 21, journal_entries: 569, journal_drafts: 2, ledger_entries: 125,
    ai_conversations: 8, habits: 3, goals: 1, research_projects: 6, library_files: 6, files: 3 },
}
const latest = { ...info, path: 'C:\\个人文档\\知时备份-20261225.zip' }
const copy = { ...info, id: '恢复副本-20261226-091100-aabbcc', restoredAt: '2026-12-26T09:11:00+08:00' }
const start = (): BackupState => ({ active: 'original', latest: null, copies: [] })
const buttons = () => [...document.querySelectorAll('button')]
const button = (label: string) => buttons().find(b => b.textContent?.trim() === label)!
const content = () => document.body.textContent!
let app: App
let bridge: BackupBridge

beforeEach(() => {
  setActivePinia(createPinia())
  bridge = {
    state: vi.fn().mockResolvedValue(start()),
    create: vi.fn().mockResolvedValue({ ...start(), latest }),
    restore: vi.fn().mockResolvedValue({ ...start(), copies: [copy], restored: copy.id }),
    reveal: vi.fn(), folder: vi.fn(), switchData: vi.fn().mockResolvedValue(false),
  }
  window.zhishiBackup = bridge
})

async function mount() {
  document.body.innerHTML = '<div id="host"></div>'
  app = createApp(BackupSettings)
  app.mount('#host')
  await nextTick()
  await nextTick()
}

afterEach(() => {
  app.unmount()
  delete window.zhishiBackup
  vi.restoreAllMocks()
})

describe('本机备份', () => {
  it('浏览器里只显示桌面版入口和手动复制说明', async () => {
    delete window.zhishiBackup
    await mount()
    expect(content()).toContain('桌面版')
    expect(content()).toContain('停止服务')
    expect(buttons()).toHaveLength(0)
  })

  it('打开当前数据库目录，导出后定位 ZIP，展示实际数量', async () => {
    await mount()
    expect(content()).toContain('原始数据')
    expect(content()).toContain('未加密')
    button('打开数据目录').click()
    await nextTick()
    await vi.waitFor(() => expect(button('创建备份').disabled).toBe(false))
    expect(bridge.folder).toHaveBeenCalledWith()
    button('创建备份').click()
    await vi.waitFor(() => expect(content()).toContain('已创建备份'))
    expect(content()).toContain('知时备份-20261225.zip')
    expect(content()).not.toContain('个人文档')
    expect(content()).toContain('2.4 MB')
    expect(content()).toContain('日记569')
    expect(content()).toContain('本地附件3')
    button('在文件夹中显示').click()
    expect(bridge.reveal).toHaveBeenCalledWith()
  })

  it('导入自动聚焦并展开核对结果，切换需用户另行操作，取消保留当前数据', async () => {
    await mount()
    button('从备份恢复').click()
    await vi.waitFor(() => expect(content()).toContain('已核对记录和附件'))
    expect(document.activeElement?.getAttribute('aria-labelledby')).toBe('copies-heading')
    expect(document.querySelector('li details')?.hasAttribute('open')).toBe(true)
    expect(bridge.switchData).not.toHaveBeenCalled()
    button('切换到副本').click()
    await nextTick()
    expect(bridge.switchData).toHaveBeenCalledWith(copy.id)
    expect(content()).toContain('正在使用原始数据')
    expect(content()).not.toContain('已核对记录')
  })

  it('副本中显示切回入口和当前状态，不能重复切到本副本', async () => {
    vi.mocked(bridge.state).mockResolvedValue({ ...start(), active: copy.id, copies: [copy] })
    await mount()
    expect(content()).toContain('正在使用恢复副本')
    expect(content()).toContain('当前使用')
    expect(button('切换到副本')).toBeUndefined()
    button('切回原始数据').click()
    expect(bridge.switchData).toHaveBeenCalledWith('original')
  })

  it('操作期间禁用重复提交，离开设置返回时仍能看到结果', async () => {
    let finish!: (value: BackupState) => void
    vi.mocked(bridge.create).mockReturnValue(new Promise(resolve => { finish = resolve }))
    await mount()
    button('创建备份').click()
    await nextTick()
    expect(buttons().every(b => b.disabled)).toBe(true)
    button('从备份恢复').click()
    expect(bridge.restore).not.toHaveBeenCalled()
    app.unmount()
    await mount()
    expect(content()).toContain('正在保存草稿')
    finish({ ...start(), latest })
    await vi.waitFor(() => expect(content()).toContain('已创建备份'))
    expect(bridge.state).toHaveBeenCalledTimes(1)
    expect(button('创建备份').disabled).toBe(false)
  })

  it('取消和失败不清除上次成功记录，错误去掉 Electron 调用前缀', async () => {
    vi.mocked(bridge.state).mockResolvedValue({ ...start(), latest })
    vi.mocked(bridge.restore).mockResolvedValueOnce(null).mockRejectedValueOnce(
      new Error("Error invoking remote method 'backup:restore': Error: 资料 #22 的大小或内容不符。"))
    await mount()
    button('从备份恢复').click()
    await nextTick()
    await nextTick()
    expect(document.querySelector('[role="status"]')).toBeNull()
    button('从备份恢复').click()
    await vi.waitFor(() => expect(document.querySelector('[role="alert"]')?.textContent).toContain('资料 #22'))
    expect(content()).not.toContain('remote method')
    expect(content()).toContain('知时备份-20261225.zip')
    expect(button('从备份恢复').disabled).toBe(false)
    expect(useBackupStore().current).toBeUndefined()
  })

  it('初次读取出错可以重试', async () => {
    vi.mocked(bridge.state).mockRejectedValueOnce(new Error('读取失败'))
    await mount()
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('读取失败')
    button('重新读取').click()
    await vi.waitFor(() => expect(content()).toContain('正在使用原始数据'))
    expect(document.querySelector('[role="alert"]')).toBeNull()
  })
})
