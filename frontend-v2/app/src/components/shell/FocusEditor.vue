<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { FocusKind, FocusLog } from '../../api/focus'
import type { Task } from '../../api/tasks'
import { useLocalClock } from '../../stores/clock'
import { elapsedSecondsOf, formatElapsed, useFocusStore } from '../../stores/focus'
import { compareDeadlines, useTasksStore } from '../../stores/tasks'
import { addDays, minutesToHm } from '../../utils/date'
import { searchTasks } from '../../utils/taskSearch'
import AppIcon from '../AppIcon.vue'
import TaskMatchText from '../TaskMatchText.vue'

const props = defineProps<{ day?: string; log?: FocusLog }>()
const emit = defineEmits<{ cancel: []; saved: [log: FocusLog] }>()
const focus = useFocusStore()
const tasks = useTasksStore()
const clock = useLocalClock()
const kind = ref<FocusKind>(props.log?.kind === 'break' ? 'break' : 'focus')
const title = ref(props.log?.task_title ?? '')
const linked = ref(props.log?.task_id ?? undefined)
const input = ref<HTMLInputElement>()
const selecting = ref(false)
const active = ref(-1)
const pending = ref(false)
const savingHistory = !!props.day
const day = props.day || clock.today
const endMinutes = day === clock.today ? clock.minutes : 17 * 60
const startDay = endMinutes < 25 ? addDays(day, -1) : day
const from = ref(props.log?.started_at.slice(0, 16) || startDay + 'T' + minutesToHm((endMinutes + 1440 - 25) % 1440))
const to = ref(props.log?.ended_at?.slice(0, 16) || day + 'T' + minutesToHm(endMinutes))
const startTime = computed(() => props.log?.started_at.slice(0, 16) === from.value ? props.log.started_at : from.value)
const endTime = computed(() => props.log?.ended_at?.slice(0, 16) === to.value ? props.log.ended_at : to.value)
const error = computed(() => savingHistory ? focus.logActionError : focus.error)
const duration = computed(() => {
  if (!from.value || !to.value || Date.parse(startTime.value) >= Date.parse(endTime.value)) return ''
  const value = { id: 0, task_title: '', minutes: 0, kind: kind.value, ...props.log,
    started_at: startTime.value, ended_at: endTime.value }
  return formatElapsed(elapsedSecondsOf(value, 0))
})
const busy = computed(() => pending.value || (!savingHistory && focus.busy))
const buttonText = computed(() => props.log ? '保存修改' : savingHistory ? '保存记录' : '开始')
const options = computed(() => {
  const rows = (tasks.items ?? []).filter(t => savingHistory || t.status !== 'done')
  return rows.sort((a, b) => Number(a.status === 'done') - Number(b.status === 'done') || compareDeadlines(a, b))
})
const matches = computed(() => searchTasks(options.value, title.value))
const choices = computed(() => matches.value.items.slice(0, 5))
const showing = computed(() => kind.value === 'focus' && !linked.value && selecting.value)

async function selectTask() {
  selecting.value = true
  await nextTick()
  input.value?.focus()
  if (!tasks.items && !tasks.loading) void tasks.load()
}
function choose(task: Task) {
  linked.value = task.id
  title.value = task.title
  selecting.value = false
  nextTick(() => input.value?.focus())
}
function unlink() {
  linked.value = undefined
  nextTick(() => { input.value?.focus(); input.value?.select() })
}
function highlight(delta: number) {
  if (!showing.value) { void selectTask(); return }
  const n = choices.value.length
  if (!n) return
  active.value = (active.value === -1 && delta < 0) ? n - 1 : (active.value + delta + n) % n
  nextTick(() => document.getElementById('focus-choice-' + active.value)?.scrollIntoView({ block: 'nearest' }))
}
function enter(event: KeyboardEvent) {
  if (event.isComposing) return
  const option = showing.value && choices.value[Math.max(0, active.value)]
  if (option) choose(option)
  else void submit()
}
function esc(event: KeyboardEvent) {
  if (!showing.value || event.isComposing) return
  event.preventDefault()
  event.stopPropagation()
  selecting.value = false
}
watch([kind, title, selecting], () => { active.value = -1 })
watch([from, to, title, kind], () => {
  if (savingHistory) focus.logActionError = null
  else focus.error = null
})
watch(kind, () => {
  selecting.value = false
  if (kind.value === 'break' && linked.value) {
    title.value = ''
    linked.value = undefined
  }
})
onMounted(() => {
  focus.logActionError = null
  if (!savingHistory) focus.error = null
  nextTick(() => input.value?.focus())
})

async function submit() {
  if (busy.value || (savingHistory && !duration.value)) return
  const taskId = kind.value === 'focus' ? linked.value : undefined
  pending.value = true
  try {
    if (savingHistory) {
      const saved = await focus.saveLog({ kind: kind.value, task_title: title.value.trim(), task_id: taskId,
        started_at: startTime.value, ended_at: endTime.value }, props.log?.id)
      if (saved) emit('saved', saved)
    } else {
      await focus.start(kind.value, title.value.trim(), taskId)
      if (focus.current) emit('saved', focus.current)
    }
  } finally { pending.value = false }
}
</script>

<template>
  <form class="timer-form" :class="{ history: savingHistory }" @submit.prevent="submit" @keydown.esc="esc">
    <div class="type-row">
      <div class="choices" role="group" aria-label="计时类型">
        <button type="button" :aria-pressed="kind === 'focus'" @click="kind = 'focus'">专注</button>
        <button type="button" :aria-pressed="kind === 'break'" @click="kind = 'break'">休息</button>
      </div>
      <button v-if="!savingHistory" class="icon" type="button" aria-label="收起开始表单" @click="emit('cancel')">
        <AppIcon name="x" :size="16" />
      </button>
    </div>
    <div class="subject">
      <label class="field" :class="{ linked: linked && kind === 'focus' }">
        <AppIcon v-if="linked && kind === 'focus'" name="list" :size="15" />
        <input ref="input" v-model="title" data-initial-focus maxlength="200"
          :aria-label="linked && kind === 'focus' ? '已关联的任务' : '计时名称'"
          :placeholder="showing ? '搜索任务、子任务、标签或说明' : kind === 'break' ? '休息内容（选填）' : '在做什么？（可留空）'"
          :readonly="!!linked && kind === 'focus'" @keydown.enter.prevent="enter"
          @keydown.down.prevent="kind === 'focus' && !linked && highlight(1)"
          @keydown.up.prevent="kind === 'focus' && !linked && highlight(-1)"
          :aria-activedescendant="showing && active >= 0 ? 'focus-choice-' + active : undefined"
          :role="showing ? 'combobox' : undefined" :aria-expanded="showing || undefined"
          :aria-controls="showing ? 'focus-choices' : undefined" />
      </label>
      <button v-if="kind === 'focus' && linked" class="bare" type="button" @click="unlink">取消关联</button>
      <button v-else-if="kind === 'focus'" class="bare" type="button" :aria-expanded="showing"
        @click="showing ? selecting = false : selectTask()">{{ showing ? '收起任务' : '关联任务' }}</button>
    </div>
    <div v-if="showing" class="pick">
      <p v-if="tasks.error" role="alert">{{ tasks.error }} <button type="button" @click="tasks.load()">重试</button></p>
      <p v-else-if="tasks.loading && !tasks.items" role="status">正在读取任务…</p>
      <p v-else-if="!choices.length" role="status">没有匹配的任务。可以保留当前名称。</p>
      <div v-else id="focus-choices" role="listbox" aria-label="关联任务">
        <button v-for="(task, i) in choices" :id="'focus-choice-' + i" :key="task.id"
          role="option" type="button" :aria-selected="active === i" @click="choose(task)">
          <span class="subject-title" :title="task.title"><TaskMatchText :title="task.title" :hit="matches.hits.get(task.id)" /></span>
          <span class="subject-meta">{{ task.status === 'done' ? '已完成' : task.due_date?.slice(5, 10) || '待办' }} · #{{ task.id }}</span>
        </button>
      </div>
    </div>
    <template v-if="savingHistory">
      <div class="times">
        <label>开始时间<input v-model="from" type="datetime-local" required /></label>
        <label>结束时间<input v-model="to" type="datetime-local" required /></label>
      </div>
      <p class="estimate" role="status">
        <template v-if="duration">有效时长 <b>{{ duration }}</b>{{ log?.pauses?.length ? '，已扣除区间内的暂停时间' : '' }}</template>
        <template v-else>结束时间须晚于开始时间。</template>
      </p>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="actions">
      <button v-if="savingHistory" type="button" class="bare" :disabled="busy" @click="emit('cancel')">取消</button>
      <span v-else class="note">{{ kind === 'break' ? '单独记录休息时间' : linked ? '计入这项任务的用时' : '可随时暂停' }}</span>
      <button class="primary" type="submit" :disabled="busy || (savingHistory && !duration)">
        {{ busy ? '处理中…' : buttonText }}
      </button>
    </div>
  </form>
</template>

<style scoped>
.timer-form { display:grid; gap:12px; min-width:0; color:var(--ink); }
.type-row,.subject,.field,.actions,.choices { display:flex; align-items:center; gap:8px; min-width:0; }
.type-row { justify-content:space-between; }
.choices { gap:2px; border-radius:9px; padding:3px; background:var(--ink-wash); }
button,input { font:inherit; color:inherit; }
button { font-size:13px; border-radius:7px; padding:5px 10px; min-height:32px; white-space:nowrap; color:var(--ink-2); }
button:hover:not(:disabled) { color:var(--ink); background:var(--ink-wash); }
button:disabled { opacity:var(--ctl-disabled-opacity,.65); cursor:default; }
button[aria-pressed="true"] { color:var(--terra-soft); background:var(--bg-raise); box-shadow:0 1px 2px #0002; font-weight:600; }
button:focus-visible,input[type="datetime-local"]:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.icon { padding:7px; }
.bare { padding-inline:6px; color:var(--amber-soft); }
.field { flex:1; border:1px solid var(--line-2); border-radius:7px; background:var(--bg-app); padding:0 10px; color:var(--ink-2); }
.field:focus-within { outline:2px solid var(--amber); outline-offset:1px; }
.field input { width:100%; min-width:0; height:38px; font-size:14px; background:transparent; color:var(--ink); border:0; outline:0; }
.field input::placeholder { color:var(--ink-3); }
.field.linked input { color:var(--amber-soft); font-weight:600; text-overflow:ellipsis; }
.pick { max-height:min(190px, 34vh); overflow:auto; overscroll-behavior:contain; border-block:1px solid var(--line); padding:4px 0; }
.pick button { width:100%; display:flex; gap:10px; align-items:center; padding:7px 8px; }
.pick [aria-selected=true] { background:var(--amber-wash); }
.subject-title { flex:1; min-width:0; overflow:hidden; white-space:normal; text-align:left; --paper-tint:var(--amber-wash); --paper-accent-text:var(--amber-soft); --paper-ink-2:var(--ink-2); }
.subject-meta { flex:none; color:var(--ink-3); font:11px var(--mono); }
.times { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(208px,100%),1fr)); gap:12px; }
.times label,.estimate,.note,.pick p { color:var(--ink-3); font:13px/1.6 var(--sans); }
.times input { display:block; width:100%; margin-top:6px; min-width:0; border:1px solid var(--line-2); border-radius:7px; padding:8px; background:var(--bg-app); font:14px var(--mono); color:var(--ink); }
.estimate b { color:var(--ink); font-family:var(--mono); font-variant-numeric:tabular-nums; }
.actions { justify-content:flex-end; gap:14px; }
.note { margin-right:auto; font-size:12px; }
.primary { color:var(--btn-new-text); background:var(--btn-new-bg); font-weight:600; padding:7px 18px; min-height:36px; }
.primary:hover:not(:disabled) { background:var(--btn-new-bg-hover); color:var(--btn-new-text); }
.primary:disabled { opacity:var(--ctl-disabled-opacity-solid,.75); }
[role=alert] { color:var(--terra-soft); font-size:13px; }
</style>
