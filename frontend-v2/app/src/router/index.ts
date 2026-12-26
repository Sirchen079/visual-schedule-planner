import { createRouter, createWebHashHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import TodayView from '../views/TodayView.vue'

/** 导航扩展元信息：title 页面名；group 区分主/次导航。 */
export interface NavMeta {
  title: string
  group: 'main' | 'aux'
}

/**
 * 页面路由和导航元数据。使用 hash 模式，避免桌面入口依赖服务端路由回退。
 */
export const routes: RouteRecordRaw[] = [
  { path: '/research', name: 'research', component: () => import('../views/ResearchView.vue'), meta: { title: '学习与研究', group: 'main' } },
  { path: '/', name: 'today', component: TodayView, meta: { title: '今日', group: 'main' } },
  { path: '/inbox', name: 'inbox', component: () => import('../views/InboxView.vue'), meta: { title: '收件箱', group: 'main' } },
  { path: '/calendar', name: 'calendar', component: () => import('../views/CalendarView.vue'), meta: { title: '日历', group: 'main' } },
  { path: '/board', name: 'board', component: () => import('../views/BoardView.vue'), meta: { title: '看板', group: 'main' } },
  { path: '/timeline', name: 'timeline', component: () => import('../views/TimelineView.vue'), meta: { title: '时间轴', group: 'main' } },
  { path: '/habits', name: 'habits', component: () => import('../views/HabitsView.vue'), meta: { title: '习惯', group: 'main' } },
  { path: '/journal', name: 'journal', component: () => import('../views/JournalView.vue'), meta: { title: '日记', group: 'main' } },
  { path: '/ledger', name: 'ledger', component: () => import('../views/LedgerView.vue'), meta: { title: '账本', group: 'main' } },
  { path: '/goals', name: 'goals', component: () => import('../views/GoalsView.vue'), meta: { title: '目标', group: 'main' } },
  { path: '/library', name: 'library', component: () => import('../views/LibraryView.vue'), meta: { title: '资料库', group: 'main' } },
  { path: '/reports', name: 'reports', component: () => import('../views/ReportsView.vue'), meta: { title: '日报周报', group: 'aux' } },
  { path: '/trash', name: 'trash', component: () => import('../views/TrashView.vue'), meta: { title: '回收站', group: 'aux' } },
  { path: '/settings', name: 'settings', component: () => import('../views/SettingsView.vue'), meta: { title: '设置', group: 'aux' } },
  // AI 会话深链（系统通知 target_path）：对话列常驻壳层而非独立页面，
  // /chat 落到今日页并保留 conversation 查询，由 ChatPanel 消费后清除。
  { path: '/chat', redirect: (to) => ({ path: '/', query: to.query }) },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.afterEach((to) => {
  const meta = to.meta as unknown as NavMeta
  document.title = meta.title ? `${meta.title} · 知时` : '知时'
})

export default router
