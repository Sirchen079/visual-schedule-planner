import type { Task } from '../api/tasks'

export type TaskMatch = {
  field: '标题' | '子任务' | '标签' | '说明'
  before: string
  match: string
  after: string
}

/** 搜索结果保留命中处的上下文。用文本片段渲染，备注和查询中的符号按原文匹配。 */
function findMatch(task: Task, query: string): TaskMatch | undefined {
  function hit(field: TaskMatch['field'], text: string): TaskMatch | undefined {
    const index = text.toLowerCase().indexOf(query)
    if (index < 0) return
    const end = index + query.length
    const radius = field === '标题' ? 22 : 12
    return {
      field,
      before: index > radius ? '…' + text.slice(index - radius, index) : text.slice(0, index),
      match: text.slice(index, end),
      after: text.slice(end, end + radius) + (text.length > end + radius ? '…' : ''),
    }
  }
  const title = hit('标题', task.title)
  if (title) return title
  for (const step of task.subtasks ?? []) {
    const result = hit('子任务', step.title)
    if (result) return result
  }
  for (const tag of task.tags) {
    const result = hit('标签', tag)
    if (result) return result
  }
  return hit('说明', task.notes)
}

export function searchTasks(items: Task[], search: string) {
  const query = search.trim().toLowerCase()
  const hits = new Map<number, TaskMatch>()
  if (!query) return { items, hits }
  const filtered = items.filter(task => {
    const result = findMatch(task, query)
    if (!result) return false
    hits.set(task.id, result)
    return true
  })
  return { items: filtered, hits }
}
