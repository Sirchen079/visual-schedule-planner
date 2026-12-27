import type { RouteRecordRaw } from 'vue-router'
import type { SearchGroup, SearchHit, SearchKind, SearchScope } from '../api/search'
import { settingsSections } from '../content/settingsSections'
import { SHORTCUTS } from '../keymap'
import type { IconName } from '../components/AppIcon.vue'

export const sources: Record<SearchScope, { label: string; placeholder: string; icon: IconName }> = {
  all: { label: '全部', placeholder: '搜索本机记录、页面或设置', icon: 'search' },
  task: { label: '任务', placeholder: '任务标题、子任务、标签、说明或排期备注', icon: 'board' },
  event: { label: '日程', placeholder: '日程标题、地点或备注', icon: 'calendar' },
  journal: { label: '日记', placeholder: '已保存日记的日期、内容或心情', icon: 'journal' },
  file: { label: '资料', placeholder: '资料名、备注或网址', icon: 'library' },
  project: { label: '研究', placeholder: '学习与研究项目的标题', icon: 'research' },
  chat: { label: '对话', placeholder: '会话标题、消息、问答或附件名', icon: 'chat' },
  habit: { label: '习惯', placeholder: '习惯名称或备注', icon: 'habits' },
  goal: { label: '目标', placeholder: '目标、备注、关键结果、关联习惯或任务标签', icon: 'goals' },
  ledger: { label: '账目', placeholder: '分类、商户、账户、备注、金额或 #编号', icon: 'ledger' },
  bill: { label: '账单', placeholder: '账单名称、收款方、分类、账户或备注', icon: 'ledger' },
  report: { label: '报告', placeholder: '已保存报告的标题或正文', icon: 'reports' },
  inbox: { label: '收件箱', placeholder: '候选内容、原文、来源文件或疑问', icon: 'inbox' },
}
export const scopes = Object.keys(sources) as SearchScope[]

interface PageLink {
  target: string
  title: string
  icon: IconName
  shortcut?: string
  detail?: string
  aliases?: string
}
const aliases: Record<string, string> = {
  today: '今天', calendar: '日程 排期 周历 月历', board: '任务 待办', research: '项目',
  inbox: '材料 待确认 候选 已忽略 已落实 原文',
  ledger: '记账 账单 收支', reports: '报告 报表 统计 本地复盘 专注用时 晨报', library: '文件 附件 文档',
  desktop: '桌面 提醒 开机启动', assistant: '主题 深色 浅色 夜间 颜色',
  configs: 'API 密钥 模型配置', mcp: 'MCP', diagnostics: '反馈 日志',
  backup: '迁移 换机 数据目录 导出数据 导入备份 副本 还原 backup zip',
}

export function pageLinks(routes: readonly RouteRecordRaw[]): PageLink[] {
  const pages = routes.filter(r => r.meta?.group).map(r => ({
    title: String(r.meta!.title), target: r.path, icon: r.name as IconName,
    shortcut: SHORTCUTS.find(def => def.route === r.path || (r.name === 'settings' && def.id === 'open-settings'))?.keys,
    aliases: aliases[String(r.name)],
  }))
  return [
    ...pages,
    ...settingsSections.map(([section, title]) => ({
      title, icon: 'settings' as const, target: '/settings?section=' + section,
      detail: '设置', aliases: aliases[section],
    })),
  ]
}

export function matchingLinks(links: PageLink[], query: string) {
  if (!query) return links.filter(item => !item.detail)
  const q = query.toLowerCase()
  const score = (item: PageLink) => item.title.toLowerCase() === q ? 0
    : item.title.toLowerCase().includes(q) ? 1 : 2
  return links.filter(item => score(item) < 2 || item.aliases?.toLowerCase().includes(q))
    .sort((a, b) => score(a) - score(b))
}

export function hitTarget(kind: SearchKind, hit: SearchHit) {
  switch (kind) {
    case 'task': return '/board?task=' + hit.id
    case 'event': return `/calendar?date=${hit.day}&event=${hit.id}`
    case 'journal': return '/journal?date=' + hit.day
    case 'file': return '/library?item=' + hit.id
    case 'project': return '/research?project=' + hit.id
    case 'chat': return '/chat?conversation=' + hit.id
    case 'goal': return '/goals?goal=' + hit.id
    case 'habit': return '/habits?habit=' + hit.id
    case 'ledger': return '/ledger?entry=' + hit.id
    case 'bill': return '/ledger?bill=' + hit.id
    case 'report': return '/reports?report=' + hit.id
    case 'inbox': return '/inbox?item=' + hit.id
  }
}

export type SearchOption =
  | { type: 'link'; link: PageLink; key: string }
  | { type: 'timer'; mode: 'add' | 'list'; title: string; key: string }
  | { type: 'record'; kind: SearchKind; hit: SearchHit; key: string }
  | { type: 'more'; kind: SearchKind; total: number; key: string }

const timerEntries = [
  { mode: 'list', title: '计时记录', aliases: ['专注记录', '休息记录', '专注历史', '修改计时'] },
  { mode: 'add', title: '补记时间', aliases: ['补记专注', '补记休息', '补录时间', '补记计时'] },
] as const

export function resultSections(links: PageLink[], groups: SearchGroup[], overview: boolean, query: string) {
  const sections: { label: string; total: number; start: number; items: SearchOption[] }[] = []
  const items: SearchOption[] = []
  function section(label: string, total: number, rows: SearchOption[]) {
    sections.push({ label, total, start: items.length, items: rows })
    items.push(...rows)
  }
  if (links.length) section('页面与设置', 0, links.map(link => ({ type: 'link', link, key: link.target })))
  if (overview && query.length >= 2) {
    const timers = timerEntries.filter(row => row.title.includes(query) || row.aliases.some(word => word.includes(query)))
    if (timers.length) section('计时', 0, timers.map(({ title, mode }) => ({ type: 'timer', title, mode, key: 'timer-' + mode })))
  }
  for (const { kind, total, items: hits } of groups) {
    if (!hits.length) continue
    const rows: SearchOption[] = hits.map(hit => ({
      type: 'record', kind, hit, key: kind + hit.id + (hit.message_id ? '-' + hit.message_id : ''),
    }))
    if (overview && total > hits.length) rows.push({ type: 'more', kind, total, key: 'more-' + kind })
    section(sources[kind].label, total, rows)
  }
  return { sections, items }
}
