<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onUnmounted, ref, watch } from 'vue'
import { registerEscLayer, registerFocusFormControl } from '../../composables/hotkeyPorts'
import { useFocusStore } from '../../stores/focus'
import AppIcon from '../AppIcon.vue'
import FocusEditor from './FocusEditor.vue'
import FocusHistory from './FocusHistory.vue'

const TaskDetailCard = defineAsyncComponent(() => import('../calendar/TaskDetailCard.vue'))
const taskId = ref<number>()
const focus = useFocusStore()
const wrap = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const expanding = ref(false)
const logsOpen = ref<'add' | 'list'>()
const kind = computed(() => focus.isBreak ? '休息' : '专注')
const title = computed(() => focus.current?.task_title?.trim() || '')
function close() {
  if (!expanding.value) return
  expanding.value = false
  nextTick(() => trigger.value?.focus())
}
function outside(event: Event) {
  if (!wrap.value?.contains(event.target as Node)) expanding.value = false
}
function showHistory(mode: 'add' | 'list') {
  expanding.value = false
  logsOpen.value = mode
}
const deregister = registerFocusFormControl({
  expand: () => { if (!logsOpen.value && !focus.isRunning) expanding.value = true },
  collapse: close,
  history: showHistory,
})
watch(expanding, (open, _, cleanup) => {
  if (!open) return
  const release = registerEscLayer({ tier: 2, close })
  document.addEventListener('pointerdown', outside)
  document.addEventListener('focusin', outside)
  cleanup(() => {
    release()
    document.removeEventListener('pointerdown', outside)
    document.removeEventListener('focusin', outside)
  })
})
watch(() => focus.current?.id, id => { if (id) expanding.value = false })
onUnmounted(deregister)
</script>

<template>
  <div ref="wrap" class="focusbar" :data-running="focus.isRunning">
    <div v-if="expanding" id="focus-start" role="region" aria-label="开始计时">
      <FocusEditor @cancel="close" @saved="close" />
    </div>
    <div v-else-if="focus.error && !logsOpen" class="failure" role="alert">
      <span>{{ focus.error }}</span>
      <button type="button" aria-label="关闭计时提示" @click="focus.error = null"><AppIcon name="x" :size="13" /></button>
    </div>
    <template v-if="focus.current">
      <span class="kind" :class="{ rest: focus.isBreak }">{{ focus.isPaused ? '已暂停' : kind }}</span>
      <button v-if="focus.current.task_id" type="button" class="subject" :title="title" aria-haspopup="dialog"
        :aria-label="'查看计时任务 ' + title" @click="taskId = focus.current.task_id">{{ title }}</button>
      <span v-else-if="title" class="subject" :title="title">{{ title }}</span>
      <time class="elapsed" :class="{ paused: focus.isPaused }" role="timer" :aria-label="kind + '用时'">{{ focus.elapsedLabel }}</time>
      <button class="action" type="button" :disabled="focus.busy" @click="focus.setPaused(!focus.isPaused)">
        {{ focus.isPaused ? '继续' : '暂停' }}
      </button>
      <button class="action stop" type="button" :disabled="focus.busy" title="结束计时 (F)" @click="focus.stop()">
        {{ focus.stopping ? '结束中…' : '结束' }}
      </button>
    </template>
    <button v-else ref="trigger" class="idle" type="button" :aria-expanded="expanding" title="开始专注或休息 (F)"
      :aria-controls="expanding ? 'focus-start' : undefined" @click="expanding = !expanding">
      <AppIcon name="timer" :size="15" /><b>专注</b><span class="today">今日已专注 {{ focus.todayMinutes }} 分钟</span>
    </button>
    <button class="rec-btn" type="button" aria-haspopup="dialog" title="查看、补记或修改计时记录" @click="showHistory('list')">记录</button>
    <FocusHistory v-if="logsOpen" :add="logsOpen === 'add'" @close="logsOpen = undefined" />
    <TaskDetailCard v-if="taskId" :task-id="taskId" @close="taskId = undefined" @open-source="taskId = undefined" />
  </div>
</template>

<style scoped>
.focusbar,.idle,.failure { display:flex; align-items:center; gap:7px; }
.focusbar { position:relative; margin-left:auto; max-width:min(520px,100%); min-width:0; z-index:25; font:13px/1.5 var(--sans); }
button { flex:none; color:var(--ink-2); font:500 13px/1.4 var(--sans); white-space:nowrap; border-radius:7px; min-height:32px; padding:5px 10px; }
button:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
button:disabled { opacity:var(--ctl-disabled-opacity); cursor:default; }
button:hover:not(:disabled) { background:var(--ink-wash); color:var(--ink); }
.idle,.rec-btn { background:var(--bg-raise); border:1px solid var(--line-2); border-radius:var(--radius-pill); font-size:12.5px; padding-inline:12px; }
.idle[aria-expanded=true] { border-color:var(--amber); }
.today { color:var(--ink-3); padding-left:8px; border-left:1px solid var(--line-2); }
.rec-btn,.kind { color:var(--amber-soft); font-weight:600; white-space:nowrap; }
.subject { flex:0 1 auto; min-width:0; color:var(--ink); text-overflow:ellipsis; white-space:nowrap; overflow:hidden; }
button.subject { padding-inline:4px; text-decoration:underline; text-underline-offset:4px; text-decoration-color:var(--line-2); }
button.subject:hover { text-decoration-color:currentColor; }
.elapsed { flex:none; font:600 15px var(--mono); color:var(--ink); }
.paused,.kind.rest { color:var(--ink-2); }
.action { border:1px solid var(--line-2); }
.stop { color:var(--terra-soft); }
#focus-start,.failure { position:absolute; bottom:calc(100% + 10px); right:0; width:min(364px,calc(100vw - 32px)); max-height:calc(100dvh - 100px); overflow:auto; overscroll-behavior:contain; padding:16px; border:1px solid var(--line-2); border-radius:12px; background:var(--bg-raise); box-shadow:var(--shadow-panel); }
.failure { justify-content:space-between; overflow-wrap:anywhere; color:var(--terra-soft); padding:8px 12px; }
@media(max-width:1080px) { .focusbar { gap:4px; } .action { padding-inline:7px; } }
@container workspace (max-width: 550px) {
  .focusbar { flex-wrap:wrap; justify-content:flex-end; }
  .idle,.rec-btn { padding-inline:9px; }
  .focusbar[data-running=true] { width:100%; }
  .focusbar[data-running=true] .subject { flex:1; }
  #focus-start,.failure { width:min(364px,100cqi - 20px); }
}
@container workspace (max-width: 300px) {
  .idle .today { display:none; }
}
</style>
