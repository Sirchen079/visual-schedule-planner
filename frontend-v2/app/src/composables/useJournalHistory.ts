import { computed, ref, toRefs, watch } from 'vue'
import type { JournalDraft, JournalEntry } from '../api/journal'
import { moodLabel, useJournalStore } from '../stores/journal'

interface HistoryRow {
  date: string
  content: string
  mood: string
  source: 'draft' | 'entry' | 'savedOnly'
}

export function useJournalHistory() {
  const journal = useJournalStore()
  const search = journal.historySearch
  const { term, groups, pending, failed } = toRefs(search)
  const scroller = ref<HTMLElement>()
  const inText = (value: string) => value.toLowerCase().includes(term.value.toLowerCase())
  const matches = (row: JournalDraft | JournalEntry) =>
    inText(row.date) || inText(moodLabel(row.mood)) || inText(row.content)
  const savedOnly = computed(() => !!(term.value && journal.draft && journal.activeEntry &&
    matches(journal.activeEntry) && !matches(journal.draft)))
  const pages = computed(() => {
    const byDate = new Map<string, HistoryRow>()
    if (term.value) {
      for (const row of groups.value[0]?.items ?? []) {
        const date = row.day!
        byDate.set(date, {
          date, content: row.excerpt ?? '', mood: row.detail ?? '',
          source: journal.drafts[date] ? 'savedOnly' : 'entry',
        })
      }
    } else {
      for (const row of journal.entries ?? []) {
        byDate.set(row.date, { date: row.date, content: row.content, mood: moodLabel(row.mood), source: 'entry' })
      }
    }
    for (const draft of Object.values(journal.drafts)) {
      if (!term.value || matches(draft)) {
        byDate.set(draft.date, {
          date: draft.date, content: draft.content, mood: moodLabel(draft.mood), source: 'draft',
        })
      }
    }
    return [...byDate.values()].sort((a, b) => b.date.localeCompare(a.date))
  })
  const hasMore = computed(() => term.value ? search.more : journal.hasMore)
  const busy = computed(() => term.value ? pending.value : journal.loading)
  const error = computed(() => term.value ? (failed.value ? '没能搜索已保存的日记' : '') : journal.error)
  function loadMore() { return term.value ? search.nextPage() : journal.load(true) }
  function retry() { return term.value ? search.retry() : journal.load() }

  watch(term, () => {
    if (scroller.value) scroller.value.scrollTop = 0
  })
  watch([scroller, groups], () => {
    if (scroller.value && (!term.value || groups.value.length)) scroller.value.scrollTop = journal.historyScroll
  }, { flush: 'post' })
  function rememberScroll() {
    if (scroller.value && (!term.value || groups.value.length)) journal.historyScroll = scroller.value.scrollTop
  }
  return { term, pages, scroller, rememberScroll, hasMore, busy, error, retry, loadMore, savedOnly }
}
