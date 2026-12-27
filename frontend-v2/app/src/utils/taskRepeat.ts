import type { Task } from '../api/tasks'
import { describeRrule } from './recurrence'

export const taskPeriods = {
  none:'不重复', daily:'每天', weekdays:'周一至周五', weekly:'每周', biweekly:'每两周', monthly:'每月',
}
export type TaskPeriod = keyof typeof taskPeriods | 'custom'

type Recurrence = Pick<Task, 'recur_rule' | 'recur_interval' | 'recur_rrule'>

export function taskPeriod(task: Recurrence): TaskPeriod {
  if (task.recur_rrule) return 'custom'
  const { recur_rule: rule, recur_interval: interval } = task
  if (rule === 'none') return 'none'
  if (rule === 'weekly' && interval === 2) return 'biweekly'
  return interval === 1 && Object.hasOwnProperty.call(taskPeriods, rule) ? rule as TaskPeriod : 'custom'
}

export function taskPeriodLabel(task: Recurrence) {
  const selected = taskPeriod(task)
  if (selected === 'none') return ''
  if (selected !== 'custom') return taskPeriods[selected]
  if (task.recur_rrule) return describeRrule(task.recur_rrule)
  const unit = ({ daily:'天', weekly:'周', monthly:'个月' } as Record<string, string>)[task.recur_rule]
  return unit ? `每 ${task.recur_interval} ${unit}` : `${task.recur_rule} · 间隔 ${task.recur_interval}`
}

export function periodFields(period: TaskPeriod) {
  if (period === 'custom') return {}
  return period === 'biweekly' ? { recur_rule:'weekly', recur_interval:2 } : { recur_rule:period, recur_interval:1 }
}
