// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useUpdatesStore } from './updates'
import { useJournalStore } from './journal'
import { useConversationStore } from './conversation'
import * as journalApi from '../api/journal'

afterEach(() => {
  delete window.zhishiUpdates
  vi.restoreAllMocks()
})

it('更新前等日记草稿和会话都保存，失败时保留草稿并支持重试', async () => {
  setActivePinia(createPinia())
  let prepare!: () => Promise<void>
  const state = { status: 'downloaded' as const, currentVersion: '1', version: '2',
    percent: 100, error: '', checkedAt: null, releasesUrl: '' }
  const read = async () => state
  window.zhishiUpdates = {
    state: read, check: read, downloadAndInstall: read, install: read, openReleases: vi.fn(),
    onChanged: () => vi.fn(),
    onPrepare: callback => { prepare = callback; return vi.fn() },
  }

  const conv = useConversationStore()
  conv.initialized = true
  const saveChat = vi.spyOn(conv, 'flushWorkspace').mockImplementation(async () => { conv.workspaceDirty = false })
  const journal = useJournalStore()
  const write = vi.spyOn(journalApi, 'writeJournalDraft').mockRejectedValueOnce(new Error('写入失败')).mockResolvedValue()
  journal.activeDay = '2026-10-07'
  journal.edit('重启前的最后一句', 'happy')
  await useUpdatesStore().initialize()
  await expect(prepare()).rejects.toThrow('2026-10-07 的日记草稿')
  expect(journal.draft?.content).toBe('重启前的最后一句')
  expect(write).toHaveBeenCalledTimes(1)
  await journal.flushDraft(journal.activeDay)
  await expect(prepare()).resolves.toBeUndefined()
  expect(write).toHaveBeenCalledTimes(2)
  expect(saveChat).toHaveBeenCalledTimes(1)
})
