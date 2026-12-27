import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { HttpError } from '../api/http'
import { useLocalSearch } from '../composables/useLocalSearch'
import type { JournalDraft, JournalEntry, JournalPreview, JournalTrashItem } from '../api/journal'
import {
  moveJournalDay, restoreJournal, getJournalDay, listJournal, listJournalDrafts, upsertJournalDay, writeJournalDraft,
} from '../api/journal'
import { toIsoDate } from '../utils/date'

export const MOOD_PRESETS: Array<{ key: string; label: string }> = [
  { key: 'calm', label: '平静' },
  { key: 'focused', label: '专注' },
  { key: 'happy', label: '愉快' },
  { key: 'tired', label: '疲惫' },
  { key: 'anxious', label: '焦虑' },
]

export function moodLabel(mood: string | null | undefined): string {
  if (!mood) return ''
  return MOOD_PRESETS.find((m) => m.key === mood)?.label ?? mood
}

export const useJournalStore = defineStore('journal', () => {
  const entries = ref<JournalPreview[] | null>(null)
  // 只在这次打开应用期间保留筛选，不写入地址、偏好或日记内容。
  const historyQuery = ref('')
  const historyScroll = ref(0)
  const historySearch = useLocalSearch(historyQuery, 'journal')
  watch(historySearch.term, () => { historyScroll.value = 0 })
  watch(entries, (_, before) => {
    if (before && historySearch.term.value) void historySearch.refresh()
  })
  const activeDay = ref('')
  const activeEntry = ref<JournalEntry | null>(null)
  const drafts = ref<Record<string, JournalDraft>>({})
  const draft = computed(() => drafts.value[activeDay.value])
  const changedElsewhere = computed(() => !!draft.value &&
    draft.value.base_updated_at !== (activeEntry.value?.updated_at ?? null))
  const loading = ref(false)
  const loadingDay = ref(false)
  const savingDay = ref('')
  const saving = computed(() => !!savingDay.value)
  const error = ref<string | null>(null)
  const readError = ref<string | null>(null)
  const actionError = ref<string | null>(null)
  const draftStatus = ref<Record<string, 'pending' | 'failed'>>({})
  const hasMore = ref(false)
  let listLimit = 30
  let before: string | undefined
  let retryMore = false
  let listRequest = 0
  let dayRequest = 0
  let draftsLoaded: Promise<void> | undefined

  async function load(more = retryMore) {
    const limit = more ? 30 : listLimit
    const request = ++listRequest
    loading.value = true
    error.value = null
    try {
      const rows = await listJournal(limit + 1, more ? before : undefined)
      if (request !== listRequest) return
      const page = rows.slice(0, limit)
      hasMore.value = rows.length > limit
      // 游标只跟随服务器返回的页。补写或恢复一篇旧日记时，中间的记录仍可正常加载。
      before = page[page.length - 1]?.date
      const combined = new Map((more ? entries.value : null)?.map(entry => [entry.date, entry]))
      for (const entry of page) combined.set(entry.date, entry)
      entries.value = [...combined.values()].sort((a, b) => b.date.localeCompare(a.date))
      if (more) listLimit += 30
      retryMore = false
    } catch (e) {
      if (request === listRequest) {
        retryMore = more
        error.value = e instanceof Error ? e.message : '日记本加载失败'
      }
    } finally {
      if (request === listRequest) loading.value = false
    }
  }

  function restoreDrafts() {
    return draftsLoaded ??= listJournalDrafts().then(rows => {
      drafts.value = Object.fromEntries(rows.map(row => [row.date, row]))
    }).catch(e => {
      draftsLoaded = undefined
      throw e
    })
  }

  async function openDay(day = activeDay.value || toIsoDate(new Date()), background = false) {
    if (day !== activeDay.value) {
      void flushDraft()
      activeEntry.value = null
      activeDay.value = day
    }
    const request = ++dayRequest
    if (!background) loadingDay.value = true
    readError.value = actionError.value = null
    try {
      const [entry] = await Promise.all([getJournalDay(day), restoreDrafts()])
      if (request === dayRequest) activeEntry.value = entry
    } catch (e) {
      if (request !== dayRequest) return
      const message = e instanceof Error ? e.message : '日记读取失败'
      if (background) actionError.value = message
      else readError.value = message
    } finally {
      if (request === dayRequest) loadingDay.value = false
    }
  }

  // 同一编辑器里的草稿写入、保存和丢弃按输入顺序落盘。
  let writes = Promise.resolve()
  let timer: ReturnType<typeof setTimeout> | undefined
  let scheduled = ''
  function flushDraft(day = scheduled): Promise<void> {
    if (!day) return writes
    if (scheduled === day) {
      clearTimeout(timer)
      scheduled = ''
    }
    draftStatus.value[day] = 'pending'
    writes = writes.then(async () => {
      const value = drafts.value[day]
      try {
        await writeJournalDraft(day, value)
        if (drafts.value[day] === value) delete draftStatus.value[day]
      } catch {
        draftStatus.value[day] = 'failed'
      }
    })
    return writes
  }

  function edit(content: string, mood: string | null) {
    const day = activeDay.value
    const saved = activeEntry.value
    if (!day || readError.value) return
    if (content === (saved?.content ?? '') && mood === (saved?.mood ?? null) && savingDay.value !== day) {
      delete drafts.value[day]
    } else {
      drafts.value[day] = {
        date: day, content, mood,
        base_updated_at: draft.value ? draft.value.base_updated_at : saved?.updated_at ?? null,
      }
    }
    clearTimeout(timer)
    draftStatus.value[day] = 'pending'
    scheduled = day
    timer = setTimeout(() => void flushDraft(), 300)
  }

  async function discard() {
    const day = activeDay.value
    if (!draft.value || saving.value) return
    const previous = draft.value
    savingDay.value = day
    actionError.value = null
    await flushDraft()
    try {
      await writeJournalDraft(day, undefined)
      if (drafts.value[day] === previous) delete drafts.value[day]
      delete draftStatus.value[day]
    } catch (e) {
      if (activeDay.value === day) actionError.value = e instanceof Error ? e.message : '未能丢弃草稿'
    } finally {
      savingDay.value = ''
    }
  }

  async function save(day: string, content: string, mood: string | null): Promise<boolean> {
    if (saving.value) return false
    const expected = activeDay.value === day ? activeEntry.value?.updated_at ?? null : undefined
    const snapshot = drafts.value[day]
    savingDay.value = day
    actionError.value = null
    void flushDraft()
    let success = false
    writes = writes.then(async () => {
      try {
        const entry = await upsertJournalDay(day, { content, mood, expected_updated_at: expected })
        if (!activeDay.value || activeDay.value === day) {
          ++dayRequest
          loadingDay.value = false
          activeDay.value = day
          activeEntry.value = entry
        }
        if (snapshot === drafts.value[day]) {
          delete drafts.value[day]
          delete draftStatus.value[day]
        } else if (drafts.value[day]) {
          drafts.value[day].base_updated_at = entry.updated_at
        }
        ++listRequest
        loading.value = false
        entries.value = [entry, ...(entries.value ?? []).filter(e => e.date !== day)]
          .sort((a, b) => b.date.localeCompare(a.date))
        success = true
      } catch (e) {
        if (activeDay.value && activeDay.value !== day) return
        if (e instanceof HttpError && e.status === 409) await openDay(day)
        actionError.value = e instanceof Error ? e.message : '日记保存失败'
      } finally {
        savingDay.value = ''
      }
    })
    await writes
    return success
  }

  async function remove(day: string): Promise<JournalTrashItem | undefined> {
    const expected = activeDay.value === day && activeEntry.value?.updated_at
    if (saving.value || !expected) return
    savingDay.value = day
    actionError.value = null
    try {
      const moved = await moveJournalDay(day, expected)
      ++listRequest
      loading.value = false
      entries.value = (entries.value ?? []).filter(e => e.date !== day)
      if (activeDay.value === day) {
        ++dayRequest
        loadingDay.value = false
        activeEntry.value = null
      }
      return moved
    } catch (e) {
      if (activeDay.value === day) {
        if (e instanceof HttpError && e.status === 409) await openDay(day)
        actionError.value = e instanceof Error ? e.message : '日记删除失败'
      }
    } finally {
      savingDay.value = ''
    }
  }

  async function restore(id: number, target?: string) {
    const entry = await restoreJournal(id, target)
    ++listRequest
    loading.value = false
    if (entries.value) {
      entries.value = [entry, ...entries.value.filter(e => e.date !== entry.date)]
        .sort((a, b) => b.date.localeCompare(a.date))
    }
    if (activeDay.value === entry.date) {
      ++dayRequest
      loadingDay.value = false
      activeEntry.value = entry
      actionError.value = readError.value = null
    }
    return entry
  }

  async function refreshAll() {
    await Promise.all([entries.value && load(false), activeDay.value && openDay(activeDay.value, !readError.value && !loadingDay.value)])
  }

  return {
    entries, historyQuery, historyScroll, historySearch, activeDay, activeEntry, drafts, draft, draftStatus, changedElsewhere, hasMore,
    loading, loadingDay, saving, error, readError, actionError,
    load, openDay, edit, flushDraft, save, discard, remove, restore, refreshAll,
  }
})
