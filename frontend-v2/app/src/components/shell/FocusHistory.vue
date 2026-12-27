<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { FocusLog } from '../../api/focus'
import { useLocalClock } from '../../stores/clock'
import { useFocusStore } from '../../stores/focus'
import { addDays, mondayOf } from '../../utils/date'
import AppIcon from '../AppIcon.vue'
import DetailDialog from '../calendar/DetailDialog.vue'
import PeriodPicker from '../domain/PeriodPicker.vue'
import FocusEditor from './FocusEditor.vue'

const props = defineProps<{ day?: string; weekly?: boolean; fromReview?: boolean; add?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const router = useRouter()
const focus = useFocusStore()
const clock = useLocalClock()
const day = ref(props.day ?? clock.today)
const weekly = ref(!!props.weekly)
const endDay = computed(() => weekly.value ? addDays(mondayOf(day.value), 6) : day.value)
const initial = ref<HTMLButtonElement>()
const editing = ref<FocusLog | 'new' | null>(props.add ? 'new' : null)
const confirmId = ref<number>()
const deleting = ref(false)
const feedback = ref('')
const heading = computed(() => editing.value === 'new' ? '补记时间' : editing.value ? '修改记录' : '计时记录')
const totals = computed(() => {
  let minutes = 0, rest = 0, count = 0
  for (const log of focus.logs ?? []) {
    if (!log.ended_at) continue
    count++
    if (log.kind === 'break') rest += log.period_minutes ?? log.minutes
    else minutes += log.period_minutes ?? log.minutes
  }
  return { minutes, rest, count }
})

function timeRange(log: FocusLog) {
  const start = log.started_at, end = log.ended_at
  const different = start.slice(0, 10) !== (end?.slice(0, 10) ?? clock.today)
  const startLabel = weekly.value || different ? start.slice(5, 16).replace('T', ' ') : start.slice(11, 16)
  const endLabel = end ? different ? end.slice(5, 16).replace('T', ' ') : end.slice(11, 16) : '现在'
  return startLabel + ' – ' + endLabel
}
function title(log: FocusLog) {
  return log.task_title.trim() || (log.kind === 'break' ? '休息' : '自由专注')
}
function duration(minutes: number) {
  return minutes === 0 ? '不足 1 分钟' : minutes + ' 分钟'
}
function load() {
  return focus.loadLogs(weekly.value ? 7 : 1, endDay.value)
}
function changePeriod(date: string, week: boolean) {
  day.value = date
  weekly.value = week
  feedback.value = ''
  confirmId.value = undefined
  void load()
}
function edit(log: FocusLog | 'new') {
  confirmId.value = undefined
  feedback.value = ''
  editing.value = log
}
function cancel() {
  editing.value = null
  focus.logActionError = null
}
async function saved(log: FocusLog) {
  editing.value = null
  const start = weekly.value ? mondayOf(day.value) : day.value
  const first = log.started_at.slice(0, 10)
  if (first > endDay.value || (first < start && Date.parse(log.ended_at!) <= Date.parse(start + 'T00:00:00'))) {
    day.value = first
  }
  feedback.value = '已保存，统计已更新。'
  await load()
}
async function remove(id: number) {
  deleting.value = true
  if (await focus.removeLog(id)) feedback.value = '记录已删除。'
  deleting.value = false
  confirmId.value = undefined
  await nextTick()
  initial.value?.focus()
}
async function repeat(log: FocusLog) {
  await focus.start(log.kind === 'break' ? 'break' : 'focus', log.task_title, log.task_id ?? undefined)
  if (focus.current) emit('close')
}
function viewReview() {
  emit('close')
  void router.push({ path: '/reports', query: { day: day.value, period: weekly.value ? 'weekly' : 'daily' } })
}

watch(() => clock.today, (today, old) => {
  if (!editing.value && old === day.value) changePeriod(today, weekly.value)
})
void load()
onBeforeUnmount(() => focus.closeLogs())
</script>

<template>
  <DetailDialog open :label="heading" @close="editing ? cancel() : emit('close')">
    <FocusEditor v-if="editing" :day="day" :log="editing === 'new' ? undefined : editing" @cancel="cancel" @saved="saved" />
    <div v-else class="history">
      <PeriodPicker :day="day" :weekly="weekly" @change="changePeriod" />
      <div class="summary">
        <p v-if="focus.logs && !focus.logsError">
          专注 <strong>{{ totals.minutes }}</strong> 分钟
          <span>休息 {{ totals.rest }} 分钟 · 已结束 {{ totals.count }} 段</span>
        </p>
        <button ref="initial" class="add" data-initial-focus type="button" @click="edit('new')">
          <AppIcon name="plus" :size="14" />补记
        </button>
      </div>
      <p v-if="feedback" role="status">{{ feedback }}</p>
      <p v-if="focus.logActionError || focus.error" role="alert">{{ focus.logActionError || focus.error }}</p>
      <p v-if="focus.logsError" role="alert">{{ focus.logsError }} <button type="button" @click="load">重试</button></p>
      <p v-else-if="focus.logsLoading" class="hint" role="status">正在读取计时记录…</p>
      <p v-else-if="!focus.logs?.length" class="hint">这{{ weekly ? '一周' : '一天' }}还没有记录。可以补记已结束的专注或休息。</p>
      <ol v-else aria-label="计时明细">
        <li v-for="log in focus.logs" :key="log.id">
          <div class="lead">
            <span v-if="log.task_title.trim()" class="label" :class="{ rest: log.kind === 'break' }">{{ log.kind === 'break' ? '休息' : '专注' }}</span>
            <h3>{{ title(log) }} <small v-if="log.task_id">#{{ log.task_id }}</small></h3>
            <span v-if="!log.ended_at" class="amount">{{ focus.current?.id === log.id && focus.isPaused ? '已暂停' : '计时中' }}</span>
            <span v-else-if="log.period_minutes != null" class="amount">{{ weekly ? '本周' : '当天' }} {{ log.period_minutes }} 分钟</span>
            <span v-else class="amount">{{ duration(log.minutes) }}</span>
          </div>
          <div class="meta">
            <span>{{ timeRange(log) }}<template v-if="log.period_minutes != null"> · 共 {{ duration(log.minutes) }}</template></span>
            <span v-if="log.pauses?.length">暂停 {{ log.pauses.length }} 次</span>
          </div>
          <p v-if="!log.ended_at" class="note">结束后计入统计，即可修改。</p>
          <div v-else-if="confirmId === log.id" class="row-actions">
            <span>删除{{ log.period_minutes != null ? '整段跨日' : '这段' }}记录？无法撤销。</span>
            <button type="button" :disabled="deleting" @click="confirmId = undefined">取消</button>
            <button type="button" class="remove" :disabled="deleting" @click="remove(log.id)">确认删除</button>
          </div>
          <div v-else class="row-actions">
            <button v-if="!focus.current" type="button" :disabled="focus.busy" :aria-label="'再次计时 ' + title(log)" @click="repeat(log)">再次计时</button>
            <button type="button" :aria-label="'修改 ' + title(log)" @click="edit(log)">修改</button>
            <button type="button" :aria-label="'删除 ' + title(log)" @click="confirmId = log.id">删除</button>
          </div>
        </li>
      </ol>
      <button v-if="!fromReview" type="button" class="review" @click="viewReview">查看{{ weekly ? '该周' : '当天' }}复盘</button>
    </div>
  </DetailDialog>
</template>

<style scoped>
.history { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; color:var(--paper-ink-2); font:14px/1.6 var(--sans); }
h3,p,ol { margin:0; }
.summary,.lead,.row-actions,.meta { display:flex; flex-wrap:wrap; gap:4px 10px; align-items:center; }
.summary { margin-block:8px 2px; }
.summary strong { color:var(--paper-ink); font:600 24px var(--mono); }
.summary p span { display:inline-block; color:var(--paper-ink-3); font-size:13px; margin-left:10px; }
button { color:var(--paper-ink-2); font:500 13px/1.5 var(--sans); min-height:32px; border-radius:7px; padding:5px 9px; }
button:focus-visible { outline:2px solid var(--paper-accent); outline-offset:2px; }
button:hover { background:var(--paper-tint); color:var(--paper-accent-text); }
button:disabled { cursor:default; opacity:var(--ctl-disabled-opacity); }
.add { display:flex; align-items:center; gap:5px; margin-left:auto; background:var(--btn-new-bg); color:var(--btn-new-text); padding:6px 12px; }
.add:hover { background:var(--btn-new-bg-hover); color:var(--btn-new-text); }
.hint { padding-block:20px; border-block:1px solid var(--paper-line); color:var(--paper-ink-3); }
ol { padding:0; list-style:none; }
li { padding:14px 0 10px; border-block-start:1px solid var(--paper-line); }
li:last-child { border-block-end:1px solid var(--paper-line); }
.lead { align-items:baseline; }
.label { color:var(--paper-accent-text); font-weight:600; }
.label.rest { color:var(--paper-ink-3); }
h3 { flex:1; min-width:min(10ch,100%); font:600 15px/1.5 var(--sans); color:var(--paper-ink); overflow-wrap:anywhere; }
.amount { font:500 14px var(--mono); margin-left:auto; }
.meta,small,.note { color:var(--paper-ink-3); font:12px/1.6 var(--mono); margin-top:4px; }
.note { font-family:var(--sans); }
.row-actions { justify-content:flex-end; gap:4px; margin-top:5px; font-size:13px; }
.row-actions span { margin-right:auto; }
.review { justify-self:start; }
.remove,[role=alert],.review { color:var(--paper-accent-text); }
</style>
