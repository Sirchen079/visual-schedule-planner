import { nextTick, onBeforeUnmount, ref, shallowRef, watch, type Ref } from 'vue'
import { textMatches } from '../utils/textMatches'

/** 在渲染后的正文定位，不改变排版、复制内容或滚动容器之外的位置。 */
export function useTextLocator(
  name: 'report' | 'guide' | 'conversation' | 'material',
  paper: Ref<HTMLElement | undefined>,
  content: Ref<HTMLElement | undefined>,
  query: () => string | string[],
  revision: () => unknown,
) {
  const hits = shallowRef<Range[]>([])
  const hit = ref(0)
  let followMatch = false
  function clearMarks() {
    window.CSS?.highlights?.delete(name + '-found')
    window.CSS?.highlights?.delete(name + '-current')
  }
  function locate(step: number) {
    const count = hits.value.length
    const el = paper.value
    if (!count || !el) return
    followMatch = true
    hit.value = (hit.value + step + count) % count
    const range = hits.value[hit.value]
    CSS.highlights.set(name + '-current', new Highlight(range))
    const bounds = range.getBoundingClientRect()
    const grid = range.startContainer.parentElement?.closest<HTMLElement>('[data-grid]')
    if (grid) {
      const left = bounds.left - grid.getBoundingClientRect().left
      const gutter = grid.querySelector('th')?.clientWidth ?? 0
      if (left < gutter || left + bounds.width > grid.clientWidth) grid.scrollLeft += left - gutter - 16
    }
    const top = bounds.top - el.getBoundingClientRect().top
    if (top < 60 || top > el.clientHeight - 48) el.scrollTop += top - el.clientHeight * .42
  }
  // 缩放窗口时跟随可见的命中项。读者已经滚到别处时保留其阅读位置。
  watch(paper, (el, _, cleanup) => {
    if (!el || !window.ResizeObserver) return
    let width = el.clientWidth, height = el.clientHeight
    const onScroll = () => {
      const range = hits.value[hit.value]
      if (!range || width !== el.clientWidth || height !== el.clientHeight) return
      const top = range.getBoundingClientRect().top - el.getBoundingClientRect().top
      followMatch = top >= 40 && top < height
    }
    const observer = new ResizeObserver(() => {
      width = el.clientWidth
      height = el.clientHeight
      if (followMatch && width && height) locate(0)
    })
    observer.observe(el)
    el.addEventListener('scroll', onScroll)
    cleanup(() => {
      el.removeEventListener('scroll', onScroll)
      observer.disconnect()
    })
  }, { flush: 'post' })
  watch([query, content, revision], async () => {
    clearMarks()
    hit.value = 0
    hits.value = []
    const term = query()
    if (!term || !content.value || !window.CSS?.highlights) return
    hits.value = textMatches(content.value, term)
    if (!hits.value.length) return
    const all = new Highlight()
    for (const range of hits.value) all.add(range)
    CSS.highlights.set(name + '-found', all)
    await nextTick()
    locate(0)
  }, { flush: 'post' })
  onBeforeUnmount(clearMarks)
  return { hits, hit, locate }
}
