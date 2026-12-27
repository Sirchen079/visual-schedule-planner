<script setup lang="ts">
/**
 * 对话侧栏：组合会话列表、消息时间线、执行状态和输入框。
 */
import { computed, defineAsyncComponent, nextTick, ref, watch, onMounted, onUnmounted } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { useRoute, useRouter } from 'vue-router'
import { useConversationStore } from '../../stores/conversation'
import { useRunStore } from '../../stores/run'
import { useSettingsStore } from '../../stores/settings'
import AppIcon from '../AppIcon.vue'
import BlackboardPanel from './BlackboardPanel.vue'
import ChatInput from './ChatInput.vue'
import ChatThread from './ChatThread.vue'
import QueueBar from './QueueBar.vue'
import RunStatusBar from './RunStatusBar.vue'
import WorkPlanSummary from './WorkPlanSummary.vue'

const props = withDefaults(defineProps<{ visible?: boolean }>(), { visible: true })
const ConversationList = defineAsyncComponent(() => import('./ConversationList.vue'))
const listOpen = ref(false)
const currentOnly = ref(false)
const composer = ref<InstanceType<typeof ChatInput>>()
function openList(current = false) {
  currentOnly.value = current
  listOpen.value = true
}
async function resume(id: number | null) {
  if (id !== conv.activeId) {
    if (id === null) conv.startNew()
    else await conv.select(id)
  }
  if (conv.activeId !== id) return
  listOpen.value = false
  await nextTick()
  latest()
  composer.value?.focusTa()
}
const emit = defineEmits<{ close: [] }>()
const run = useRunStore()
const conv = useConversationStore()
const settings = useSettingsStore()
const activeModel = computed(() => settings.configs?.find(c => c.enabled && c.has_api_key !== false))
const needsModel = computed(() => !!settings.configs && !activeModel.value)
function modelSettings() {
  const path = '/settings?section=configs'
  if (route.fullPath === path) document.getElementById('settings-configs')?.scrollIntoView({ block: 'start' })
  else void router.push(path)
  if (conv.surface === 'main' && window.matchMedia('(max-width: 1119px)').matches) emit('close')
}
const route = useRoute()
const router = useRouter()

// 深链 /chat?conversation=N（系统通知点击 → 壳层写 location.hash，经路由
// 重定向落到今日页）：等会话初始化完成后打开指定会话，随后清掉查询参数，
// 之后的会话切换回归工作区持久化（active_id）。
const routedConversation = computed(() => {
  const value = route.query.conversation
  return typeof value === 'string' && /^[1-9]\d*$/.test(value) ? Number(value) : null
})
watch([routedConversation, () => conv.initialized], ([id, ready]) => {
  if (id === null || !ready) return
  void resume(id)
  void router.replace({ path: route.path, query: {} })
}, { immediate: true })

const ownsRun = computed(() => run.conversationId === conv.activeId)
let syncTimer: ReturnType<typeof setInterval> | undefined
const synchronize = () => { if (document.visibilityState !== 'hidden') { void conv.syncState(); if (conv.workspaceDirty) void conv.flushWorkspace() } }
onMounted(() => {
  if (!settings.configs && !settings.loadingConfigs) void settings.loadConfigs()
  void conv.initialize()
  syncTimer = setInterval(synchronize, 2500)
  window.addEventListener('focus', synchronize)
  window.addEventListener('pagehide', conv.flushWorkspace)
  window.addEventListener('blur', conv.flushWorkspace)
})
onUnmounted(() => {
  clearInterval(syncTimer)
  window.removeEventListener('focus', synchronize)
  window.removeEventListener('pagehide', conv.flushWorkspace)
  window.removeEventListener('blur', conv.flushWorkspace)
  void conv.flushWorkspace()
})

const scroller = ref<HTMLElement | null>(null)

// 在内容更新前判断用户是否在底部，避免长回复或审批卡刚插入就把视口留在上方。
const readingEarlier = ref(false)
let followedEnd = 0
const firstPending = computed(() => ownsRun.value ? run.approvalLedger.find(a => !a.outcome)?.actionId : null)
function destination(el: HTMLElement) {
  const pending = el.querySelector<HTMLElement>('.approve:not([data-resolved]), .question-card[data-pending]')
  const end = el.scrollHeight - el.clientHeight
  if (!pending) return end
  const top = el.scrollTop + pending.getBoundingClientRect().top - el.getBoundingClientRect().top
  return Math.max(0, Math.min(end, top - 10))
}
function trackScroll() {
  const el = scroller.value
  if (!el || !props.visible) return
  // Markdown 载入会先改变滚动范围，再触发尺寸观察。只在原来的范围里判断是否主动翻阅。
  if (!readingEarlier.value && el.scrollHeight - el.clientHeight !== followedEnd) return
  readingEarlier.value = destination(el) - el.scrollTop > 72
}
function latest() {
  const el = scroller.value
  if (el) {
    el.scrollTop = destination(el)
    followedEnd = el.scrollHeight - el.clientHeight
  }
  readingEarlier.value = false
}
async function earlier() {
  const el = scroller.value
  const anchor = el?.querySelector<HTMLElement>('[data-message]')
  if (!anchor || !el) return
  readingEarlier.value = true
  if (!await conv.earlier()) return
  await nextTick()
  if (anchor.isConnected) {
    const top = anchor.getBoundingClientRect().top - el.getBoundingClientRect().top
    el.scrollTop += top - el.clientHeight + Math.min(112, anchor.clientHeight)
  }
}
// 快捷键只操作当前能看到的按钮。滚到历史消息、打开会话列表或其他浮层时不响应。
function approvalVisible() {
  if (!props.visible || !firstPending.value || listOpen.value) return false
  const button = scroller.value?.querySelector<HTMLButtonElement>('.approve:not([data-resolved]) .btn-no')
  if (!button || button.disabled) return false
  const rect = button.getBoundingClientRect()
  return button.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
}
defineExpose({ approvalVisible, listOpen })
// 首次载入公式、长消息或附件会在渲染后再次改变高度。
const threadItems = ref<HTMLElement | null>(null)
useResizeObserver([scroller, threadItems], () => {
  if (props.visible && !readingEarlier.value) latest()
})
watch(() => conv.activeId, () => {
  listOpen.value = false
  followedEnd = 0
  readingEarlier.value = false
})
watch(() => props.visible, visible => {
  if (!visible) listOpen.value = false
  else if (!readingEarlier.value) void nextTick(latest)
})
watch(
  () => [
    conv.activeId,
    conv.loading,
    conv.messages.length,
    run.segments.map((s) => s.content.length).join(','),
    run.toolCalls.length,
    run.sentMessage,
    run.approvalLedger.length,
    run.approvalLedger.map((x) => x.outcome ?? '').join(','),
    run.planCard?.planId,
    run.questionRequests.map(q => q.status).join(','),
  ],
  () => {
    if (props.visible && !readingEarlier.value) void nextTick(latest)
  },
)

const headStatus = computed<'' | 'running' | 'approval' | 'input'>(() =>
  !ownsRun.value ? '' : run.phase === 'streaming' ? 'running' : run.phase === 'awaiting_approval' ? 'approval' : run.phase === 'awaiting_input' ? 'input' : '',
)

</script>

<template>
  <aside v-show="visible" class="chat" aria-label="知时对话">
    <header class="chat-head">
      <div class="head-text">
        <div class="t" :title="conv.activeTitle">{{ conv.activeTitle }}</div>
        <div class="sub">你的私人秘书</div>
      </div>
      <div class="right">
        <span v-if="headStatus" class="chip-ghost">
          <span class="dot" />{{ headStatus === 'running' ? '运行中' : headStatus === 'input' ? '等待回答' : '等待审批' }}
        </span>
        <button class="ibtn" title="会话列表" aria-haspopup="dialog" :disabled="conv.initializing" @click="openList()">
          <AppIcon name="list" :size="16" />
        </button>
        <button class="ibtn" title="新建会话" :disabled="run.hasLiveStream() || conv.sending || conv.initializing" @click="resume(null)">
          <AppIcon name="plus" :size="16" />
        </button>
        <button v-if="conv.surface === 'main'" class="ibtn" title="收起对话" aria-label="收起对话" @click="emit('close')">
          <AppIcon name="x" :size="16" />
        </button>
      </div>
    </header>

    <div v-if="conv.sessionState" class="context-bar">
      <details class="context-state">
        <summary>会话记录 · {{ conv.sessionState.message_count }} 条消息<span v-if="conv.sessionState.archive_count"> · 已压缩 {{ conv.sessionState.archive_count }} 次</span></summary>
        <p>当前工作上下文 {{ conv.sessionState.working_rounds }} 轮，压缩前记录保留在本机。</p>
        <p v-if="conv.sessionState.model">当前模型 {{ conv.sessionState.model }}<span v-if="conv.sessionState.context_window"> · 容量 {{ conv.sessionState.context_window.toLocaleString() }} token</span></p>
        <pre v-if="conv.sessionState.summary">{{ conv.sessionState.summary }}</pre>
        <p v-else>尚未生成会话摘要。</p>
      </details>
      <button class="find" title="搜索当前会话" @click="openList(true)"><AppIcon name="search" :size="14" />查找</button>
    </div>
    <p v-if="conv.loading || conv.initializing" class="context-state">正在加载会话…</p>
    <div class="reading">
      <div class="thread" :class="{ following: !readingEarlier }" ref="scroller" @scroll.passive="trackScroll">
        <div ref="threadItems">
          <button v-if="conv.hasEarlier" class="earlier" :disabled="conv.loadingEarlier" @click="earlier">
            {{ conv.loadingEarlier ? '正在加载…' : '查看更早的消息' }}
          </button>
          <ChatThread :needs-model="needsModel" @configure="modelSettings" />
          <WorkPlanSummary v-if="ownsRun" :steps="run.workPlanSteps" />
        </div>
      </div>
      <div v-if="readingEarlier" class="jump">
        <button @click="latest">
          <AppIcon name="chevron-down" :size="14" />{{ headStatus === 'approval' ? '查看待审批操作' : headStatus === 'input' ? '查看待回答问题' : '回到最新' }}
        </button>
      </div>
      <BlackboardPanel v-if="ownsRun" :key="conv.activeId ?? 'new'" />
    </div>
    <RunStatusBar v-if="ownsRun" />
    <QueueBar />
    <ChatInput ref="composer" :model-name="activeModel?.model" :needs-model="needsModel" @configure="modelSettings" />

    <ConversationList v-if="listOpen" :current-only="currentOnly" @close="listOpen = false" @resume="resume" />
  </aside>
</template>

<style scoped>
.context-state { flex:none; font-size:12px; color:var(--ink-3); padding:8px 22px; border-bottom:1px solid var(--line); max-height:180px; overflow:auto; }
.context-state summary { cursor:pointer; }
.context-state p { margin:6px 0; }
.context-state pre { white-space:pre-wrap; overflow-wrap:anywhere; font-family:var(--sans); color:var(--ink-2); }
.context-bar { display:flex; align-items:start; border-bottom:1px solid var(--line); padding-right:12px; }
.context-bar details { flex:1; min-width:0; border-bottom:none; padding-right:4px; }
.find, .earlier {
  display:flex; align-items:center; gap:6px; flex:none; font-size:12px; color:var(--amber-soft);
  border-radius:var(--radius-s); padding:6px 8px; min-height:30px;
}
.find { margin-block:2px; }
.earlier { margin:0 auto 12px; border:1px solid var(--line-2); padding-inline:16px; }
.find:hover, .earlier:hover { background:var(--nav-hover-bg); }
.chat {
  width: var(--chat-w);
  height: 100%;
  flex: none;
  background: var(--bg-chat);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  position: relative;
  min-width: 0;
  container: chat / inline-size;
}
.chat.chat-as-drawer {
  position: fixed;
  left: var(--rail-w);
  top: 0;
  bottom: 0;
  width: min(520px, calc(100vw - var(--rail-w) - 24px));
  z-index: 36;
  box-shadow: var(--shadow-panel);
  animation: chat-drawer-in 0.18s ease-out; /* prefers-reduced-motion 下被全局规则禁用 */
}
@media (max-width: 480px) {
  .chat.chat-as-drawer { left:0; width:100%; border-right:0; }
}
@keyframes chat-drawer-in {
  from {
    opacity: 0;
    transform: translateX(-14px);
  }
  to {
    opacity: 1;
    transform: translateX(0);
  }
}
.chat-head {
  height: 56px;
  flex: none;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 22px;
  border-bottom: 1px solid var(--line);
}
.head-text {
  min-width: 0;
}
.chat-head .t {
  font-family: var(--serif);
  font-size: 16.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.2;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat-head .sub {
  font-size: 12px;
  color: var(--ink-3);
  margin-top: 2px;
}
.right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}
.chip-ghost {
  font-size: 12px;
  color: var(--ink-2);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 4px 11px;
  display: flex;
  align-items: center;
  gap: 7px;
  background: var(--bg-raise);
  white-space: nowrap;
}
.chip-ghost .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--amber);
  animation: pulse 2s infinite;
}
.ibtn {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ink-3);
}
.ibtn:hover:not(:disabled) {
  background: var(--ink-wash);
  color: var(--ink-2);
}
.ibtn:disabled {
  /* 浅色 --ctl-disabled-opacity=0.75（图标须 ≥3:1）；暗色 fallback 0.4 不变 */
  opacity: var(--ctl-disabled-opacity, 0.4);
  cursor: not-allowed;
}
.reading { display:flex; flex:1; flex-direction:column; min-height:0; container:history / size; }
.thread {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 24px 8px;
}
.thread.following { overflow-anchor: none; }
.jump { position: relative; height: 0; display: flex; justify-content: center; }
.jump button {
  position: absolute; bottom: 8px; display: inline-flex; align-items: center; gap: 5px;
  color: var(--ink-2); background: var(--bg-raise); border: 1px solid var(--line-2);
  font-size: 12px; padding: 6px 12px; border-radius: var(--radius-pill); box-shadow: var(--shadow-panel);
}
.jump button:hover { color: var(--ink); border-color: var(--amber-border); }
@container chat (max-width: 440px) {
  .thread, .context-state, .chat-head { padding-inline: 14px; }
  .chat-head, .right { gap: 5px; }
  .chat-head .sub { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
}
@keyframes pulse {
  0% {
    box-shadow: 0 0 0 0 var(--amber-pulse);
  }
  70% {
    box-shadow: 0 0 0 7px var(--amber-pulse-end);
  }
  100% {
    box-shadow: 0 0 0 0 var(--amber-pulse-end);
  }
}
</style>
