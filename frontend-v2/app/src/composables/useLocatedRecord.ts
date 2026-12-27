import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

/** 从本机搜索进入列表时只定位一次，刷新进度时不抢回输入焦点。 */
export function useLocatedRecord<T extends { id: number }>(
  key: 'habit' | 'goal' | 'journal' | 'task' | 'file', rows: () => T[] | null, reveal?: (item: T) => void,
) {
  const route = useRoute()
  const requested = computed(() => Number(route.query[key]) || 0)
  const found = computed(() => rows()?.find(item => item.id === requested.value))
  const id = ref(0)
  async function locate(recordId: number) {
    id.value = recordId
    const row = rows()?.find(item => item.id === recordId)
    if (!row) return
    reveal?.(row)
    await nextTick()
    const element = document.querySelector<HTMLElement>(`[data-${key}-id="${recordId}"]`)
    element?.scrollIntoView?.({ block: 'center' })
    element?.focus({ preventScroll: true })
  }
  watch([requested, () => !!found.value], () => {
    void locate(requested.value)
  }, { immediate: true })
  return { id, locate }
}
