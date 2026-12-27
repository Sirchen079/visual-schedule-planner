import { parseCalendarTarget } from './calendarTarget'
import { followupTarget } from './followups'

/** Only routes implemented by the app may be opened from stored notification data. */
export function notificationTarget(value?: string | null, taskId?: number | null): string | undefined {
  const task = value?.match(/^\/(?:board|trash)\?task=([1-9]\d*)$/)
  if (task && task[0] === value && Number.isSafeInteger(Number(task[1]))) return value!
  if (parseCalendarTarget(value)) return value!
  const bill = value?.match(/^\/ledger\?bill=([1-9]\d*)$/)
  if (bill && bill[0] === value && Number.isSafeInteger(Number(bill[1]))) return value!
  const project = value?.match(/^\/research\?project=([1-9]\d*)$/)
  if (project && project[0] === value && Number.isSafeInteger(Number(project[1]))) return value!
  const research = followupTarget(value)
  if (research) return research
  const chat = value?.match(/^\/chat\?conversation=([1-9]\d*)$/)
  if (chat && chat[0] === value && Number.isSafeInteger(Number(chat[1]))) return value!
  if (!value && Number.isSafeInteger(taskId) && taskId! > 0) return `/board?task=${taskId}`
  return undefined
}
