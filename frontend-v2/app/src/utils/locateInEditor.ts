/** setSelectionRange 在长文本中不会滚动到选区。用同宽副本按实际字体和换行测量行高。 */
export function locateInEditor(area: HTMLTextAreaElement, index: number, length: number) {
  area.focus({ preventScroll: true })
  area.setSelectionRange(index, index + length)
  if (area.scrollHeight <= area.clientHeight) return
  const measure = area.cloneNode(false) as HTMLTextAreaElement
  const style = getComputedStyle(area)
  Object.assign(measure.style, {
    position: 'fixed', visibility: 'hidden', left: '0', top: '0', height: '0', minHeight: '0',
    overflow: 'hidden', paddingBlock: '0', boxSizing: 'content-box',
    width: (area.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)) + 'px',
  })
  measure.value = area.value.slice(0, index + 1)
  area.after(measure)
  const y = measure.scrollHeight - parseFloat(style.lineHeight) / 2 + parseFloat(style.paddingTop)
  measure.remove()
  area.scrollTop = y - area.clientHeight / 2
}
