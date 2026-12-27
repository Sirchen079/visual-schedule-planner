<script setup lang="ts">
/**
 * 应用布局、导航与全局交互。负责快捷键注册、浮层管理和执行后的数据刷新。
 */
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AppIcon, { type IconName } from './components/AppIcon.vue'
import ProjectLink from './components/ProjectLink.vue'
import ChatPanel from './components/chat/ChatPanel.vue'
import NotificationBell from './components/shell/NotificationBell.vue'
import AppUpdate from './components/shell/AppUpdate.vue'
import FocusBar from './components/shell/FocusBar.vue'
import WelcomeRestNotice from './components/shell/WelcomeRestNotice.vue'
import ShortcutsOverlay from './components/shell/ShortcutsOverlay.vue'
import QuickSearch from './components/shell/QuickSearch.vue'
import { useHelpStore } from './stores/help'
import { useBackupStore } from './stores/backup'
import { FEATURE_LESSONS, FEATURE_START } from './content/features'
import { useHotkeys } from './composables/useHotkeys'
import { CHAT_FOCUS_KEY, registerEscLayer, type ChatFocusRegistry } from './composables/hotkeyPorts'
import { useConversationStore } from './stores/conversation'
import { useRunStore } from './stores/run'
import { useScheduleStore } from './stores/schedule'
import { useLocalClock } from './stores/clock'
import { useNotificationsStore } from './stores/notifications'
import { useFocusStore } from './stores/focus'
import { useTimerSync } from './composables/useTimerSync'
import { useTasksStore } from './stores/tasks'
import { useGoalsStore } from './stores/goals'
import { useHabitsStore } from './stores/habits'
import { useJournalStore } from './stores/journal'
import { useSettingsStore } from './stores/settings'
import { useLibraryStore } from './stores/library'
import { routes } from './router'
import type { NavMeta } from './router'

const ICON_BY_ROUTE: Record<string, IconName> = {
  today: 'today',
  inbox: 'inbox',
  research: 'research',
  calendar: 'calendar',
  board: 'board',
  timeline: 'timeline',
  habits: 'habits',
  journal: 'journal',
  ledger: 'ledger',
  goals: 'goals',
  library: 'library',
  reports: 'reports',
  trash: 'trash',
  settings: 'settings',
}

const navMeta = (r: (typeof routes)[number]): NavMeta => (r.meta as unknown as NavMeta | undefined) ?? { title: '', group: 'main' }
const navMain = computed(() => routes.filter((r) => r.meta?.group === 'main'))
const navAux = computed(() => routes.filter((r) => r.meta?.group === 'aux'))

const route = useRoute()
/** router 未 ready 时 route.name 为 undefined（find 结果可能为空），需容错。 */
const headTitle = computed(() => {
  const current = routes.find((r) => r.name === route.name)
  return current ? navMeta(current).title : '知时'
})

/** 内容头：今日页挂日期，其余挂一句话说明。 */
const localClock = useLocalClock()
let clockTimer: ReturnType<typeof setInterval> | null = null
function refreshLocalClock() { localClock.sync() }
const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六']
const headNote = computed(() => {
  const now = localClock.now
  return `${now.getMonth() + 1} 月 ${now.getDate()} 日 星期${WEEKDAYS[now.getDay()]}`
})

const conversationStore = useConversationStore()
const notificationsStore = useNotificationsStore()
const focusStore = useFocusStore()
const HelpCenter = defineAsyncComponent(() => import('./components/help/HelpCenter.vue'))
const help = useHelpStore()
const backup = useBackupStore()
onMounted(() => {
  void help.initialize()
  if (window.zhishiBackup) void backup.act('state')
  refreshLocalClock()
  clockTimer = setInterval(refreshLocalClock, 1000)
  window.addEventListener('focus', refreshLocalClock)
  document.addEventListener('visibilitychange', refreshLocalClock)
  window.addEventListener('zhishi:tasks-changed', refreshDesktopTasks)
  window.addEventListener('focus', refreshDesktopTasks)
  notificationsStore.startPolling() // 通知未读数 30s 轮询（页面隐藏时暂停）
  void focusStore.init() // 恢复进行中的番茄钟 + 今日累计
  narrowMQ.addEventListener('change', onNarrowMQChange) // 断点穿越复位抽屉态
})
onUnmounted(() => {
  if (clockTimer !== null) clearInterval(clockTimer)
  window.removeEventListener('focus', refreshLocalClock)
  document.removeEventListener('visibilitychange', refreshLocalClock)
  window.removeEventListener('zhishi:tasks-changed', refreshDesktopTasks)
  window.removeEventListener('focus', refreshDesktopTasks)
  // 绝不泄漏 interval：轮询与秒针都是壳层级定时器，随壳层卸载一并停掉
  notificationsStore.stopPolling()
  focusStore.dispose()
  narrowMQ.removeEventListener('change', onNarrowMQChange)
  deregChatDrawerEsc?.() // 卸载时 watcher 已停，Esc 分层条目须手动注销
  deregChatDrawerEsc = null
})

const runStore = useRunStore()
useTimerSync(() => void focusStore.syncFromTools())
const scheduleStore = useScheduleStore()
const tasksStore = useTasksStore()
// 手动任务操作和 AI 写入一样，需要刷新已打开的日历、今日及时间轴。
tasksStore.$onAction(({ name, after }) => {
  if (!['create', 'remove', 'restore', 'setStatus', 'toggleSubtask'].includes(name)) return
  after(result => { if (result) refreshDesktopTasks() })
})
const goalsStore = useGoalsStore()
const habitsStore = useHabitsStore()
const journalStore = useJournalStore()
const libraryStore = useLibraryStore()

watch(() => localClock.today, () => {
  void scheduleStore.loadToday()
  if (tasksStore.range || tasksStore.loadingRange) void tasksStore.loadRange()
  void habitsStore.refreshAll()
  void focusStore.refreshToday()
})

function refreshDesktopTasks() {
  void scheduleStore.refreshAll()
  void tasksStore.refreshAll()
  void focusStore.reconcile()
}

/* ---- 全局键盘快捷键：单一注册点在 useHotkeys 内，App 只负责接线与浮层开关 ---- */
const router = useRouter()
watch(() => route.query.guide, value => {
  if (!['usage', 'api', 'tour'].includes(String(value))) return
  if (value === 'tour') help.startTour()
  else help.openGuide(value === 'api' ? 'api' : 'usage')
  const query = { ...route.query }
  delete query.guide
  void router.replace({ path: route.path, query })
}, { immediate: true })
const shortcutsOpen = ref(false)
const searchOpen = ref(false)
function openSearch() {
  notificationsStore.closePanel()
  searchOpen.value = true
}

/**
 * c 键聚焦对话输入框：ChatInput 挂载时向本注册表登记 textarea 聚焦函数。
 * 选型 provide/inject 而非 window CustomEvent：类型安全、无全局事件副作用、
 * 单测可直调注册函数；而非 props 透传：ChatInput 深藏在 ChatPanel 内，穿层污染中间组件。
 */
const chatFocusFn = ref<(() => void) | null>(null)
provide(CHAT_FOCUS_KEY, {
  register(fn) {
    chatFocusFn.value = fn
    return () => {
      if (chatFocusFn.value === fn) chatFocusFn.value = null
    }
  },
} satisfies ChatFocusRegistry)

// 宽屏记住用户的选择。窄屏单独控制抽屉，切换栏目后还给当前页完整宽度。
const settings = useSettingsStore()
const narrowMQ = window.matchMedia('(max-width: 1119px)')
const isNarrow = ref(narrowMQ.matches)
const chatDrawerOpen = ref(false)
const chatToggle = ref<HTMLButtonElement>()
const chatPanel = ref<InstanceType<typeof ChatPanel>>()
const chatTour = computed(() => help.tourOpen && help.tourPhase === 'page' &&
  FEATURE_LESSONS[help.tourStep - FEATURE_START]?.id === 'chat')
const chatVisible = computed(() => chatTour.value || (isNarrow.value ? chatDrawerOpen.value : !settings.chatCollapsed))
const pendingCount = computed(() => runStore.pendingApprovalCount +
  runStore.questionRequests.filter(q => q.status === 'pending').length)
function setChat(open: boolean) {
  if (isNarrow.value) chatDrawerOpen.value = open
  else void settings.setChatCollapsed(!open)
}
function closeChat() {
  setChat(false)
  void nextTick(() => chatToggle.value?.focus())
}
watch(() => [route.path, route.query.conversation] as const, ([, id], old) => {
  if (/^[1-9]\d*$/.test(String(id))) setChat(true)
  else if (old && old[0] !== route.path) chatDrawerOpen.value = false
}, { immediate: true })
const onNarrowMQChange = (e: MediaQueryListEvent): void => {
  const readingChat = chatPanel.value?.listOpen || !!document.activeElement?.closest('#assistant-panel')
  isNarrow.value = e.matches
  chatDrawerOpen.value = e.matches && readingChat
  if (!e.matches && readingChat && settings.chatCollapsed) setChat(true)
}

/** 抽屉开着才注册 tier 2 的 Esc 分层条目（守卫 4 第②层），关了即注销（照 FocusBar 模式）。 */
let deregChatDrawerEsc: (() => void) | null = null
watch(
  () => isNarrow.value && chatDrawerOpen.value,
  (open) => {
    if (open) {
      deregChatDrawerEsc = registerEscLayer({ tier: 2, close: closeChat })
    } else {
      deregChatDrawerEsc?.()
      deregChatDrawerEsc = null
    }
  },
)

useHotkeys({
  chatVisible: () => !!chatPanel.value?.approvalVisible() && runStore.conversationId === conversationStore.activeId,
  router,
  routePath: () => route.path,
  openSearch,
  isShortcutsOpen: () => shortcutsOpen.value,
  setShortcutsOpen: (open) => {
    shortcutsOpen.value = open
  },
  focusChatInput: () => {
    if (!chatVisible.value) setChat(true)
    void nextTick(() => chatFocusFn.value?.())
  },
})

/**
 * run done（唯一权威流结束）后自动刷新全部已加载数据域（扩展）：
 * AI 写操作（create_event/create_task/check_in_habit/write_journal/update_kr_progress/
 * bulk_delete_files 等裸名工具）落库发生在 done 之前，因此 phase 收敛到 completed
 * （或 cancelled——保守覆盖）时逐域拉一次；各 store 只刷「已加载过的部分」，
 * 用户没进过的视图不白发请求。今日/日历/看板/时间轴/习惯/日记/目标/资料库即见新数据。
 * awaiting_approval 不刷新：审批未决尚无写操作（幽灵块由 run store 响应式投影）。
 */
watch(
  () => runStore.phase,
  (p, prev) => {
    if (!prev || (p !== 'completed' && p !== 'cancelled')) return
    void scheduleStore.refreshAll()
    void tasksStore.refreshAll()
    void goalsStore.refreshAll()
    void habitsStore.refreshAll()
    void journalStore.refreshAll()
    void libraryStore.refreshAll()
  },
)
</script>

<template>
  <AppUpdate />
  <div class="app-shell">
    <!-- ① 图标导航轨 -->
    <nav class="rail" aria-label="主导航">
      <div class="logo" title="知时">
        <img src="/favicon.svg" width="34" height="34" alt="知时">
      </div>
      <div class="brandname">知时</div>

      <button ref="chatToggle" class="nav-ic nav-chat-toggle"
        :class="{ 'drawer-active': chatVisible }" :title="chatVisible ? '收起对话' : '打开对话 (C)'"
        aria-label="对话" :aria-expanded="chatVisible" aria-controls="assistant-panel"
        @click="setChat(!chatVisible)">
        <AppIcon name="chat" />
        <span v-if="pendingCount && !chatVisible" class="nav-badge" role="status" :aria-label="`${pendingCount} 项等待处理`">{{ pendingCount }}</span>
      </button>

      <div class="nav-group">
        <RouterLink
          v-for="r in navMain"
          :key="r.name"
          :to="r.path"
          :data-tour="`nav-${String(r.name)}`"
          class="nav-ic"
          :title="navMeta(r).title"
          :aria-label="navMeta(r).title"
        >
          <AppIcon :name="ICON_BY_ROUTE[String(r.name)] ?? 'today'" />
        </RouterLink>
      </div>

      <div class="spacer" />
      <hr />
      <div class="nav-group">
        <RouterLink
          v-for="r in navAux"
          :key="r.name"
          :to="r.path"
          :data-tour="`nav-${String(r.name)}`"
          class="nav-ic"
          :title="navMeta(r).title"
          :aria-label="navMeta(r).title"
        >
          <AppIcon :name="ICON_BY_ROUTE[String(r.name)] ?? 'reports'" />
          <span v-if="r.name === 'settings'" class="nav-settings-label">设置</span>
        </RouterLink>
      </div>
    </nav>

    <div v-if="isNarrow && chatVisible" class="chat-drawer-backdrop" aria-hidden="true" @click="closeChat" />
    <ChatPanel ref="chatPanel" id="assistant-panel" :visible="chatVisible" :class="{ 'chat-as-drawer': isNarrow }" @close="closeChat" />
    <main class="content" :inert="isNarrow && chatVisible">
      <header class="content-head">
        <span class="ch-title">{{ headTitle }}</span>
        <span class="ch-note">{{ headNote }}</span>
        <div class="ch-right">
          <div id="head-actions" class="head-actions" />
          <button class="search-launcher" aria-label="搜索本机记录" aria-keyshortcuts="Control+k" title="搜索本机记录 (Ctrl+K)" @click="openSearch">
            <AppIcon name="search" :size="16" /><span>搜索</span><kbd>Ctrl K</kbd>
          </button>
          <button class="help-launcher" title="使用教程" aria-label="使用教程" @click="help.openGuide()"><AppIcon name="journal" :size="15" /><span>使用教程</span></button>
          <ProjectLink />
          <NotificationBell />
        </div>
      </header>
      <div class="content-body">
        <RouterView />
      </div>
      <footer class="workspace-foot">
        <span class="clock">{{ localClock.time }}</span>
        <WelcomeRestNotice />
        <RouterLink v-if="backup.current" class="copy-link" to="/settings?section=backup"
          :title="backup.current.id + ' · 查看和切换数据'">恢复副本</RouterLink>
        <span v-else class="storage" title="记录保存在本机。使用外部 AI 时，相关消息和附件会发送给所配置的模型服务。">本地保存 · AI 按需连接</span>
        <FocusBar />
      </footer>
    </main>

    <!-- 快捷键速查浮层：? / Ctrl+/ 开关，Esc 或点击背板关闭（均由 useHotkeys 分发） -->
    <ShortcutsOverlay :open="shortcutsOpen" @close="shortcutsOpen = false" />
    <QuickSearch :open="searchOpen" @close="searchOpen = false" @shortcuts="shortcutsOpen = true" @navigate="chatDrawerOpen = false" />
    <HelpCenter v-if="help.tourOpen || help.guideOpen || help.saveError" />
  </div>
</template>

<style scoped>
.search-launcher, .help-launcher { display:inline-flex; align-items:center; gap:6px; min-height:32px; padding:5px 10px; border:1px solid var(--line-2); border-radius:7px; color:var(--ink-2); font-size:12px; white-space:nowrap; }
.search-launcher:hover, .help-launcher:hover { background:var(--ink-wash); color:var(--amber-soft); }
.search-launcher:focus-visible, .help-launcher:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.search-launcher kbd { color:var(--ink-3); margin-left:6px; font:11px var(--mono); }
.nav-ic:has(.nav-settings-label) { flex-direction:column; gap:2px; height:48px; }
.nav-settings-label { font-size:10px; line-height:12px; }
.app-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

/* ① 导航轨 */
.rail {
  width: var(--rail-w);
  height: 100%;
  flex: none;
  background: var(--bg-rail);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 10px 0;
  overflow-y: auto;
  scrollbar-width: thin;
}
.logo {
  width: 34px;
  height: 34px;
  flex: none;
  overflow: hidden;
  border-radius: 8px;
}
.logo svg {
  width: 34px;
  height: 34px;
}
.brandname {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.18em;
  color: var(--ink-2);
  margin: 6px 0 10px;
  line-height: 1;
  text-indent: 0.18em;
}
.nav-group {
  display: flex;
  flex: none;
  flex-direction: column;
  gap: var(--nav-gap, 5px);
}
.rail hr {
  width: 26px;
  border: none;
  border-top: 1px solid var(--line-2);
  margin: 12px 0 10px;
}
.nav-ic {
  width: 40px;
  height: var(--nav-h, 40px);
  flex: none;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ink-3);
}
.nav-ic:hover {
  background: var(--nav-hover-bg);
  color: var(--ink-2);
}
.nav-ic.router-link-active {
  background: var(--nav-active-bg);
  color: var(--amber-soft);
}
/* 窄屏抽屉开关的选中态：沿用导航轨 active 体系（amber wash + 琥珀图标） */
.nav-chat-toggle.drawer-active {
  background: var(--nav-active-bg);
  color: var(--amber-soft);
}
.nav-chat-toggle { position: relative; margin-bottom: var(--nav-gap, 5px); }
.nav-badge {
  position: absolute; right: 0; top: 0; min-width: 16px; padding: 0 4px;
  background: var(--btn-new-bg); color: var(--btn-new-text); font: 600 10px/16px var(--mono);
  border-radius: var(--radius-pill);
}
@media (max-height: 779px) {
  .rail { --nav-h: 38px; --nav-gap: 3px; padding: 8px 0; }
  .brandname { display: none; }
  .logo { margin-bottom: 6px; }
  .rail hr { margin: 6px 0; }
}
@media (max-height: 699px) {
  .rail { --nav-h: 35px; --nav-gap: 2px; }
  .nav-ic:has(.nav-settings-label) { height: var(--nav-h); }
  .nav-settings-label { display: none; }
}
@media (max-height: 629px) {
  .rail { --nav-h: 32px; --nav-gap: 1px; }
  .logo, .logo img { width: 28px; height: 28px; }
}
.spacer {
  flex: 1;
}

/* ③ 内容区 */
.content {
  container: workspace / inline-size;
  flex: 1;
  min-width: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--app-glow), var(--bg-app);
}
/* 内容头：单行 46px（min-height 兜底 + 上下 5px 内边距，单行时与旧版 height:46 像素一致：
 * 内容盒 36px 居中，控件顶点不变）；日历等控件多的路由在窄幅下整体折行到第二行
 * （align-items:center + row-gap 保证第二行行高与间距对齐），绝不让文本竖排折行。 */
.content-head {
  min-height: 46px;
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 5px 20px;
  border-bottom: 1px solid var(--line);
  background: var(--head-bar-bg);
}
.ch-title {
  font-family: var(--serif);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.04em;
  white-space: nowrap;
}
.ch-note {
  font-size: 12.5px;
  color: var(--ink-3);
  margin-left: 4px;
  padding-left: 12px;
  border-left: 1px solid var(--line-2);
  white-space: nowrap;
}
.ch-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 4px 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: 4px 10px;
  flex-wrap: wrap;
  /* 不设 justify-content：保持 flex-start，避免改动绝对定位子元素的静态位置
   * （如资料库的 1×1 hidden-input）；折行续行自然左对齐。 */
}
.workspace-foot {
  display: flex; align-items: center; gap: 14px; min-height: 46px; flex: none;
  border-top: 1px solid var(--line); padding: 5px 16px;
  background: var(--head-bar-bg); color: var(--ink-3); font-size: 12px;
}
.clock { font: 500 13px var(--mono); color: var(--ink-2); }
.copy-link { color: var(--terra-soft); white-space: nowrap; text-underline-offset: 3px; }
.copy-link:hover { color: var(--ink); }
.copy-link:focus-visible { outline: 2px solid var(--amber); outline-offset: 3px; }
.workspace-foot:has(.rest-notice[data-kind="welcome"]) .storage { display: none; }
.workspace-foot:has(.focusbar[data-running="true"]) :is(.storage, .rest-notice[data-kind="welcome"]) { display:none; }
.content-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
}

/* ---- 窄屏对话抽屉 ----
 * 背衬从导航轨右缘铺起：轨道保持可点（再点「对话」即收起、可直接切视图）。
 * 层谱（全壳升序）：内容区(auto) < 番茄钟条(25) < 背衬(35) <
 * 抽屉(36) < 通知面板(40/41) < 事件详情卡(60) < 速查浮层(70)。
 */
.chat-drawer-backdrop {
  position: fixed;
  top: 0;
  bottom: 0;
  left: var(--rail-w);
  right: 0;
  background: var(--overlay-backdrop);
  z-index: 35;
}
@container workspace (max-width: 1159px) {
  .content-head:has(#calendar-export) .search-launcher kbd { display: none; }
  .content-head:has(#calendar-export) .ch-note { display: none; }
}
@container workspace (max-width: 989px) {
  .project-link { display: none; }
  .content-head:has(.head-actions:not(:empty)) .search-launcher kbd { display: none; }
}
@container workspace (max-width: 809px) {
  .search-launcher kbd, .content-head:has(.head-actions:not(:empty)) .search-launcher span { display: none; }
  .search-launcher { padding: 6px 8px; }
  .content-head { gap: 6px 10px; padding: 5px 14px; }
  .ch-right, .head-actions { gap: 4px 8px; }
  .content-head:has(.head-actions:not(:empty)) .help-launcher span { display: none; }
  .content-head:has(.head-actions:not(:empty)) .help-launcher { padding: 6px 8px; }
  .content-head:has(.head-actions:not(:empty)) .ch-note { display: none; }
}
@container workspace (max-width: 550px) {
  .search-launcher span { display: none; }
  .workspace-foot .storage, .workspace-foot .rest-notice[data-kind="welcome"],
  .ch-note, .clock, .help-launcher span { display: none; }
  .workspace-foot { padding-inline: 10px; gap: 6px; flex-wrap:wrap; }
}
</style>
