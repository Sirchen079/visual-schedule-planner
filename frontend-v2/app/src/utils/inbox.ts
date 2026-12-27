import { categoryLabel, repeatRuleText } from './recurrence'
import { taskPeriodLabel } from './taskRepeat'
import type { InboxItem, InboxKind, InboxProposal } from '../api/inbox'

export const labels = { task: '待办', event: '日程', ledger: '收支' }
export const states = { pending: '待确认', applied: '已落实', rejected: '已忽略' }

export function emptyProposal(kind: InboxKind, today: string): InboxProposal {
  if (kind === 'task') return { kind, data: { title: '', priority: 'medium' } }
  if (kind === 'event') return { kind, data: { title: '', date: today, location: '', category: 'general' } }
  return { kind, data: { day: today, direction: 'expense', amount: '', currency: 'CNY', category: '未分类', account: '默认账户' } }
}

export function taskRule(data: Extract<InboxProposal, {kind:'task'}>['data']) {
  return {
    recur_rule: data.recur_rule ?? 'none', recur_interval: data.recur_interval ?? 1,
    recur_rrule: data.recur_rrule ?? null,
  }
}

export function dueClock(data: Extract<InboxProposal, {kind:'task'}>['data']) {
  const embedded = data.due_date?.slice(11, 16)
  return data.due_time || (embedded && embedded !== '00:00' ? embedded : '')
}

function reminder(offsets?: number[], zero = '准时') {
  if (!offsets?.length) return ''
  const text = offsets.map(n => n === 0 ? zero : n % 1440 === 0 ? `提前 ${n / 1440} 天`
    : n % 60 === 0 ? `提前 ${n / 60} 小时` : `提前 ${n} 分钟`)
  return text.join('、') + '提醒'
}

const priorities = { high: '高', medium: '中', low: '低' }
export function describeProposal(proposal: InboxProposal) {
  if (proposal.kind === 'ledger') {
    const d = proposal.data
    return {
      title: `${d.direction === 'income' ? '收入' : '支出'} ${d.amount} ${d.currency ?? 'CNY'}`,
      detail: [d.day, d.category ?? '未分类', d.payee, d.account ?? '默认账户'].filter(Boolean).join(' · '),
    }
  }
  if (proposal.kind === 'event') {
    const d = proposal.data
    return {
      title: d.title,
      detail: [d.date, d.start_time ? `${d.start_time}–${d.end_time}` : '全天', d.location,
        d.category && d.category !== 'general' && categoryLabel(d.category),
        d.recur_rrule && repeatRuleText(d.repeat_note, d.recur_rrule),
        !d.start_time && d.remind_offsets?.length && d.reminder_time ? `按 ${d.reminder_time}` : '',
        reminder(d.remind_offsets),
      ].filter(Boolean).join(' · '),
    }
  }
  const d = proposal.data
  return {
    title: d.title,
    detail: [d.start_date && `${d.start_date.slice(0, 10)} 开始`,
      d.due_date ? [d.due_date.slice(0, 10), dueClock(d) || (d.remind_offsets?.length ? '00:00' : ''), '截止'].filter(Boolean).join(' ') : '未设截止日期',
      priorities[d.priority ?? 'medium'] + '优先级', d.estimated_minutes && `预计 ${d.estimated_minutes} 分钟`,
      taskPeriodLabel(taskRule(d)), reminder(d.remind_offsets, '截止时'), d.tag_names?.map(name => '#' + name).join(' '),
    ].filter(Boolean).join(' · '),
  }
}

export function openQuestion(row: InboxItem) {
  const p = row.proposal
  if (p.kind === 'task' && !p.data.due_date &&
    (p.data.remind_offsets?.length || p.data.recur_rrule || (p.data.recur_rule && p.data.recur_rule !== 'none'))) {
    return '待办提醒和重复安排需要截止日期，请补上日期或关闭这些设置。'
  }
  return ''
}

export function targetLink(row: InboxItem) {
  const { target_id: id, target_state: state, proposal } = row
  if (!id || !state || state === 'missing') return
  if (state === 'deleted') {
    if (proposal.kind === 'task') return '/trash?task=' + id
    if (proposal.kind === 'ledger') return '/ledger?trash=1&entry=' + id
    return
  }
  if (proposal.kind === 'task') return '/board?task=' + id
  if (proposal.kind === 'ledger') return '/ledger?entry=' + id
  return `/calendar?date=${row.target_day}&event=${id}`
}

export function sourceLink(row: InboxItem) {
  if (!row.source_file_id) return
  if (row.source_state === 'active') return '/library?item=' + row.source_file_id
  if (row.source_state === 'deleted') return '/trash?file=' + row.source_file_id
}

export function changedTarget(row: InboxItem) {
  if (row.target_state !== 'active') return ''
  const p = row.proposal
  const day = p.kind === 'event' ? p.data.date : p.kind === 'task' ? p.data.due_date?.slice(0, 10) : p.data.day
  const title = p.kind === 'ledger' ? p.data.payee || p.data.category : p.data.title
  if (row.target_title === title && (row.target_day ?? '') === (day ?? '')) return ''
  return [row.target_title, row.target_day || (day ? '已取消截止日期' : '')].filter(Boolean).join(' · ')
}
