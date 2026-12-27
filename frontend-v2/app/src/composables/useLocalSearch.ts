import { computed, onScopeDispose, ref, shallowRef, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { searchLocal, type SearchGroup, type SearchScope } from '../api/search'

/** 全部来源各取少量预览，单一来源按页展开。输入和切换分类都会取消旧请求。 */
export function useLocalSearch(input: MaybeRefOrGetter<string>, scope: MaybeRefOrGetter<SearchScope>,
                               conversation?: MaybeRefOrGetter<number | undefined>) {
  const term = computed(() => toValue(input).trim())
  const kind = computed(() => toValue(scope))
  const conversationId = computed(() => toValue(conversation))
  const groups = shallowRef<SearchGroup[]>([])
  const pending = ref(false)
  const failed = ref(false)
  const more = computed(() => kind.value !== 'all' && groups.value.some(g => g.items.length < g.total))
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  let retryOffset = 0
  let retryLimit = 0

  function cancel() {
    clearTimeout(timer)
    controller?.abort()
    pending.value = false
  }
  async function fetchPage(offset: number, limit = kind.value === 'all' ? 4 : 30) {
    cancel()
    const query = term.value
    if (!query) return
    controller = new AbortController()
    const { signal } = controller
    pending.value = true
    failed.value = false
    retryOffset = offset
    retryLimit = limit
    try {
      const result = await searchLocal({ query, scope: kind.value, limit, offset, conversation_id: conversationId.value }, signal)
      if (signal.aborted) return
      if (offset) {
        const previous = groups.value[0].items
        const key = (hit: SearchGroup['items'][number]) => hit.id + '/' + (hit.message_id ?? '')
        const ids = new Set(previous.map(key))
        result[0].items = previous.concat(result[0].items.filter(row => !ids.has(key(row))))
      }
      groups.value = result
    } catch {
      if (!signal.aborted) failed.value = true
    } finally {
      if (!signal.aborted) pending.value = false
    }
  }
  watch([term, kind, conversationId], ([query]) => {
    cancel()
    groups.value = []
    failed.value = false
    if (!query) return
    pending.value = true
    timer = setTimeout(() => void fetchPage(0), 160)
  }, { immediate: true, flush: 'sync' })
  async function refresh() {
    // 重开搜索或保存日记后，刷新已经展开的页数，避免原来选中的项退回第一页。
    const count = kind.value === 'all' ? 4 : Math.max(30, groups.value[0]?.items.length ?? 0)
    await fetchPage(0, Math.min(100, count))
    while (!pending.value && !failed.value && more.value && groups.value[0].items.length < count) {
      const offset = groups.value[0].items.length
      await fetchPage(offset, Math.min(100, count - offset))
      if ((groups.value[0]?.items.length ?? 0) <= offset) break
    }
  }
  onScopeDispose(cancel)
  return {
    term, groups, more, failed, pending,
    refresh,
    retry: () => fetchPage(retryOffset, retryLimit),
    nextPage: () => fetchPage(groups.value[0].items.length),
  }
}
