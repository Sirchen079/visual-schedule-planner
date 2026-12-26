<script setup lang="ts">
/**
 * 对话侧栏：组合会话列表、消息时间线、执行状态和输入框。
 */
import { computed, nextTick, ref, watch, onMounted, onUnmounted } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { useRoute, useRouter } from 'vue-router'
import { useConversationStore } from '../../stores/conversation'
import { useRunStore } from '../../stores/run'
import { useSettingsStore } from '../../stores/settings'
import AppIcon from '../AppIcon.vue'
import BlackboardPanel from './BlackboardPanel.vue'
import ChatInput from './ChatInput.vue'
import ChatThread from './ChatThread.vue'
import ConversationList from './ConversationList.vue'
import QueueBar from './QueueBar.vue'
import RunStatusBar from './RunStatusBar.vue'
import WorkPlanSummary from './WorkPlanSummary.vue'

const props = withDefaults(defineProps<{ visible?: boolean }>(), { visible: true })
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
  if (id !== conv.activeId) void conv.select(id)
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

const listOpen = ref(false)
const scroller = ref<HTMLElement | null>(null)

// 在内容更新前判断用户是否在底部，避免长回复或审批卡刚插入就把视口留在上方。
const readingEarlier = ref(false)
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
  if (el && props.visible) readingEarlier.value = destination(el) - el.scrollTop > 72
}
function latest() {
  const el = scroller.value
  if (el) el.scrollTop = destination(el)
  readingEarlier.value = false
}
// 快捷键只操作当前能看到的按钮。滚到历史消息、打开会话列表或其他浮层时不响应。
function approvalVisible() {
  if (!props.visible || !firstPending.value || listOpen.value) return false
  const button = scroller.value?.querySelector<HTMLButtonElement>('.approve:not([data-resolved]) .btn-no')
  if (!button || button.disabled) return false
  const rect = button.getBoundingClientRect()
  return button.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
}
defineExpose({ approvalVisible })
// 首次载入公式、长消息或附件会在渲染后再次改变高度。
const threadItems = ref<HTMLElement | null>(null)
useResizeObserver(threadItems, () => {
  if (props.visible && !readingEarlier.value) latest()
})
watch(() => conv.activeId, () => {
  listOpen.value = false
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

// run 收敛后刷新会话列表：新会话的标题在首条消息落库后才存在
watch(
  () => run.phase,
  (p, prev) => {
    if (prev && (p === 'completed' || p === 'error' || p === 'cancelled')) void conv.refresh()
  },
)
</script>

<template>
  <aside v-show="visible" class="chat" aria-label="知时对话">
    <header class="chat-head">
      <div class="head-text">
        <div class="t">{{ conv.activeTitle }}</div>
        <div class="sub">你的私人秘书</div>
      </div>
      <div class="right">
        <span v-if="headStatus" class="chip-ghost">
          <span class="dot" />{{ headStatus === 'running' ? '运行中' : headStatus === 'input' ? '等待回答' : '等待审批' }}
        </span>
        <button class="ibtn" title="会话列表" @click="listOpen = !listOpen">
          <AppIcon name="list" :size="16" />
        </button>
        <button class="ibtn" title="新建会话" :disabled="run.hasLiveStream() || conv.sending || conv.initializing" @click="conv.startNew()">
          <AppIcon name="plus" :size="16" />
        </button>
        <button v-if="conv.surface === 'main'" class="ibtn" title="收起对话" aria-label="收起对话" @click="emit('close')">
          <AppIcon name="x" :size="16" />
        </button>
      </div>
    </header>

    <details v-if="conv.sessionState" class="context-state">
      <summary>会话记录 · {{ conv.sessionState.message_count }} 条消息<span v-if="conv.sessionState.archive_count"> · 已压缩 {{ conv.sessionState.archive_count }} 次</span></summary>
      <p>当前工作上下文 {{ conv.sessionState.working_rounds }} 轮；压缩前记录保留在本机。</p>
      <p v-if="conv.sessionState.model">当前模型：{{ conv.sessionState.model }}<span v-if="conv.sessionState.context_window"> · 容量 {{ conv.sessionState.context_window.toLocaleString() }} token</span></p>
      <pre v-if="conv.sessionState.summary">{{ conv.sessionState.summary }}</pre>
      <p v-else>尚未生成会话摘要。</p>
    </details>
    <p v-if="conv.loading || conv.initializing" class="context-state">正在加载会话…</p>
    <div class="thread" ref="scroller" @scroll.passive="trackScroll">
      <div ref="threadItems">
        <ChatThread :needs-model="needsModel" @configure="modelSettings" />
        <WorkPlanSummary v-if="ownsRun" :steps="run.workPlanSteps" />
      </div>
    </div>
    <div v-if="readingEarlier" class="jump">
      <button @click="latest">
        <AppIcon name="chevron-down" :size="14" />{{ headStatus === 'approval' ? '查看待审批操作' : headStatus === 'input' ? '查看待回答问题' : '回到最新' }}
      </button>
    </div>

    <BlackboardPanel v-if="ownsRun" />
    <RunStatusBar v-if="ownsRun" />
    <QueueBar />
    <ChatInput :model-name="activeModel?.model" :needs-model="needsModel" @configure="modelSettings" />

    <ConversationList v-if="listOpen" @close="listOpen = false" />
  </aside>
</template>

<style scoped>
.context-state { flex:none; font-size:12px; color:var(--ink-3); padding:8px 22px; border-bottom:1px solid var(--line); max-height:180px; overflow:auto; }
.context-state summary { cursor:pointer; }
.context-state p { margin:6px 0; }
.context-state pre { white-space:pre-wrap; overflow-wrap:anywhere; font-family:var(--sans); color:var(--ink-2); }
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
.thread {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 24px 8px;
}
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
