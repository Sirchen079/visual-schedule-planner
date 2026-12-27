import { computed, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { ledgerReport, monthRange, type LedgerCurrency, type LedgerFilter, type LedgerReport } from '../api/ledger'
import { addMonths, toIsoDate } from '../utils/date'

export const currentMonth = () => toIsoDate(new Date()).slice(0, 7)
const defaults = () => ({
  month: currentMonth(), allMonths: false, currency: 'CNY' as LedgerCurrency | '',
  account: '', category: '', direction: '' as '' | 'expense' | 'income', query: '', deleted: false,
})

export function useLedgerReport(initial?: { deleted: boolean; query: string }) {
  const filters = reactive(defaults())
  if (initial) Object.assign(filters, initial, { allMonths: true, currency: '' })
  const phrase = ref(filters.query)
  const report = shallowRef<LedgerReport>()
  const loading = ref(false)
  const error = ref('')
  const offset = ref(0)
  const shown = shallowRef<LedgerFilter>()
  const refreshId = ref(0)
  const rows = computed(() => report.value?.entries.items ?? [])
  const total = computed(() => report.value?.entries.total ?? 0)
  const accounts = computed(() => report.value?.accounts ?? [])
  const totals = computed(() => report.value?.currencies ?? [])
  const criteria = computed<LedgerFilter>(() => ({
    ...(filters.allMonths ? {} : monthRange(filters.month)),
    account: filters.account || undefined, currency: filters.currency || undefined,
    query: filters.query, direction: filters.direction || undefined,
    category: filters.category || undefined, deleted: filters.deleted,
  }))
  const filtered = computed(() => !!(phrase.value || filters.account || filters.category || filters.direction))
  const changing = computed(() => shown.value !== criteria.value || phrase.value.trim() !== filters.query)
  function apply() {
    filters.query = phrase.value.trim()
  }
  watch(phrase, (value, _, clean) => {
    if (!value.trim()) return apply()
    const timer = setTimeout(apply, 180)
    clean(() => clearTimeout(timer))
  })
  function changeMonth(n: number) {
    filters.month = addMonths(filters.month + '-01', n).slice(0, 7)
    filters.allMonths = false
  }
  function clear() {
    phrase.value = ''
    Object.assign(filters, { account: '', category: '', direction: '', query: '' })
  }
  function refresh() { refreshId.value++ }

  // 筛选回到第一页，同条件刷新保留原列表和滚动位置。
  watch(filters, () => { offset.value = 0 }, { flush: 'sync' })
  let request: AbortController | undefined
  watch([filters, offset, refreshId], async () => {
    request?.abort()
    const controller = new AbortController()
    request = controller
    loading.value = true
    error.value = ''
    try {
      const query = criteria.value
      const data = await ledgerReport(query, offset.value, controller.signal)
      if (!controller.signal.aborted) {
        report.value = data
        shown.value = query
      }
    } catch (e) {
      if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : String(e)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }, { immediate: true })
  function goTo(requested: number) {
    offset.value = requested
    refresh()
  }
  onUnmounted(() => request?.abort())

  return { filters, phrase, report, rows, total, totals, accounts, filtered, loading, changing, error, criteria,
    apply, clear, refresh, changeMonth, goTo }
}
