import { defineStore } from 'pinia'

export type BackupInfo = {
  version: string
  createdAt: string
  size: number
  counts: Record<'tasks' | 'events' | 'journal_entries' | 'journal_drafts' | 'ledger_entries' |
    'ai_conversations' | 'habits' | 'goals' | 'research_projects' | 'library_files' | 'files', number>
}
export type DataCopy = BackupInfo & { id: string; restoredAt: string }
export interface BackupState {
  active: string
  latest: (BackupInfo & { path: string }) | null
  copies: DataCopy[]
  restored?: string
}
export interface BackupBridge {
  state(): Promise<BackupState>
  create(): Promise<BackupState | null>
  restore(): Promise<BackupState | null>
  switchData(id: string): Promise<boolean>
  reveal(): Promise<void>
  folder(): Promise<void>
}

export const busyLabels = {
  state: '正在读取备份记录…',
  create: '正在保存草稿、核对资料并创建备份…',
  restore: '正在核对记录和附件，恢复到独立副本…',
  switchData: '正在准备切换数据…',
  reveal: '正在定位备份…',
  folder: '正在打开数据目录…',
}

type Action = keyof BackupBridge

function message(error: unknown) {
  if (error instanceof Error) {
    const detail = error.message.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '')
    if (/[\u4e00-\u9fff]/.test(detail)) return detail
  }
  return '操作未完成，请检查本机的文件权限和可用空间后重试。'
}

// Stay attached to the running operation when the user navigates away from settings.
export const useBackupStore = defineStore('backup', {
  state: () => ({
    data: null as BackupState | null,
    pending: '' as Action | '',
    error: '',
    success: '',
    restored: '',
  }),
  getters: {
    current: s => s.data?.copies.find(item => item.id === s.data?.active),
  },
  actions: {
    async act(action: Action, id = '') {
      const bridge = window.zhishiBackup
      if (!bridge || this.pending) return
      this.pending = action
      this.success = ''
      this.error = ''
      try {
        switch (action) {
          case 'switchData':
            if (await bridge.switchData(id)) this.success = '保存完成，正在重启知时…'
            break
          case 'folder':
          case 'reveal':
            await bridge[action]()
            break
          default: {
            const result = await bridge[action]()
            if (!result) break
            this.data = { ...result }
            this.restored = result.restored || ''
            if (action === 'create') this.success = '已创建备份。'
            if (action === 'restore') this.success = '已核对记录和附件。确认下方内容后，可切换到新副本。'
          }
        }
      } catch (error) {
        this.error = message(error)
      } finally {
        this.pending = ''
      }
    },
  },
})
