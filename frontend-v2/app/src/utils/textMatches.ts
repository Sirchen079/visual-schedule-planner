/** 在渲染后的正文中查找。范围跨越粗体、链接等行内节点，不改写正文或复制内容。 */
export function textMatches(root: HTMLElement, term: string | string[]): Range[] {
  const terms = (Array.isArray(term) ? term : [term]).filter(Boolean)
  if (!terms.length) return []
  const pattern = new RegExp(terms.sort((a,b) => b.length - a.length)
    .map(value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'giu')
  const result: Range[] = []
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const parts: { node: Text; start: number }[] = []
  let text = ''
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    if (!node.length || node.parentElement?.closest('.katex-mathml,svg')) continue
    if (node.parentElement?.hasAttribute('data-match-cell')) text += '\n'
    parts.push({ node, start: text.length })
    text += node.data
  }
  let index = 0
  for (const match of text.matchAll(pattern)) {
    const start = match.index!, end = start + match[0].length
    const range = document.createRange()
    while (index + 1 < parts.length && parts[index + 1].start <= start) index++
    range.setStart(parts[index].node, start - parts[index].start)
    while (index + 1 < parts.length && parts[index + 1].start < end) index++
    range.setEnd(parts[index].node, end - parts[index].start)
    result.push(range)
  }
  return result
}
