<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Review } from '../../api/reports'
import { useLocalClock } from '../../stores/clock'
import { useFocusStore } from '../../stores/focus'
import { parseIsoDate } from '../../utils/date'
import TaskDetailCard from '../calendar/TaskDetailCard.vue'
import FocusHistory from '../shell/FocusHistory.vue'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ review: Review; day: string }>()
const emit = defineEmits<{ day: [date: string]; refresh: [] }>()
const clock = useLocalClock()
const focus = useFocusStore()
const taskId = ref<number | null>(null)
const history = ref<'add' | 'list'>()
const weekly = computed(() => props.review.report_type === 'weekly')
const period = computed(() => weekly.value ? '这一周' : props.day === clock.today ? '今天' : '这一天')
const active = computed(() => focus.current && focus.current.started_at.slice(0, 10) <= props.review.period_end)
const activity = computed(() => !!(props.review.focus_minutes || props.review.completed_count || props.review.created_count))
const max = computed(() => Math.max(1, ...props.review.days.map(item => item.minutes ?? 0)))
const other = computed(() => props.review.focus_minutes - props.review.by_task.reduce((sum, item) => sum + item.minutes, 0))
const lists = computed(() => {
  const data = props.review
  return [
    { label: '已完成', total: data.completed_count, rows: data.completed },
    { label: '本期截止，仍未完成', total: data.due_count, rows: data.due_in_period },
    { label: '更早截止，仍未完成', total: data.overdue_count, rows: data.overdue },
  ].filter(group => group.total)
})
function weekday(date: string) {
  return '周' + '日一二三四五六'[parseIsoDate(date).getDay()]
}
function done() {
  taskId.value = null
  emit('refresh')
}
</script>

<template>
  <article class="sheet">
    <section v-if="!activity && !lists.length" class="empty">
      <h2>{{ period }}还没有可复盘的记录</h2>
      <p>{{ active ? '当前计时结束后会自动更新。' : '这里会汇总新增、完成和到期的任务，以及已结束的专注时间。' }}</p>
      <div>
        <RouterLink v-if="review.period_end >= clock.today" to="/">去今日添加任务</RouterLink>
        <button type="button" @click="history = 'add'"><AppIcon name="plus" :size="15" />补记时间</button>
        <button type="button" @click="history = 'list'">查看计时记录</button>
      </div>
    </section>
    <header v-else class="summary">
      <h2>{{ weekly ? '一周概览' : day === clock.today ? '今日概览' : weekday(day) + '概览' }}</h2>
      <p>完成 <b>{{ review.completed_count }}</b> 项，新增 <b>{{ review.created_count }}</b> 项，专注 <b>{{ review.focus_minutes }}</b> 分钟</p>
    </header>
    <section v-if="weekly && activity" class="week" aria-label="每日统计">
      <div class="line caption" aria-hidden="true"><span>日期</span><span>完成</span><span>新增</span><span>专注时间</span></div>
      <div v-for="row in review.days" :key="row.date" class="line" :class="{ today: row.date === clock.today }">
        <button type="button" :aria-label="'查看 ' + row.date + ' 复盘'" :disabled="row.date > clock.today"
          @click="emit('day', row.date)">{{ weekday(row.date) }} <span>{{ row.date.slice(5) }}</span></button>
        <span><span class="sr-only">完成</span>{{ row.completed || '–' }}</span>
        <span><span class="sr-only">新增</span>{{ row.created || '–' }}</span>
        <span class="time">
          <span aria-hidden="true" class="track"><span :style="{ width: (row.minutes ?? 0) * 100 / max + '%' }" /></span>
          <span>{{ row.minutes ? row.minutes + ' 分' : '–' }}</span>
        </span>
      </div>
    </section>
    <div v-if="activity || lists.length" class="details">
      <div class="work">
        <p v-if="!lists.length" class="muted">这{{ weekly ? '一周' : '一天' }}没有已完成或待处理的到期任务。</p>
        <section v-for="group in lists" :key="group.label">
          <h3>{{ group.label }} <span>{{ group.total }} 项</span></h3>
          <ul>
            <li v-for="task in group.rows" :key="task.id">
              <button type="button" @click="taskId = task.id">{{ task.title }}</button>
              <time :datetime="task.date">{{ task.date.slice(0, 4) === day.slice(0, 4) ? task.date.slice(5) : task.date }}</time>
            </li>
          </ul>
          <p v-if="group.total > group.rows.length" class="muted">列出前 {{ group.rows.length }} 项</p>
        </section>
      </div>
      <section class="minutes">
        <div class="minutes-header">
          <h3>专注用时</h3>
          <button type="button" class="show-logs" @click="history = 'list'"><AppIcon name="timer" :size="14" />计时记录</button>
        </div>
        <ul v-if="review.by_task.length">
          <li v-for="item in review.by_task" :key="item.task_id ?? item.task_title">
            <button v-if="item.task_id" type="button" @click="taskId = item.task_id">{{ item.task_title }} <small>#{{ item.task_id }}</small></button>
            <span v-else class="plain">{{ item.task_title }}</span>
            <span class="value">{{ item.minutes }} 分</span>
          </li>
          <li v-if="other"><span>其他</span><span class="value">{{ other }} 分</span></li>
        </ul>
        <p class="muted">{{ review.by_task.length ? '已扣除暂停和休息时间。' : '还没有满 1 分钟的已结束专注。' }}</p>
        <p v-if="active" class="muted">当前计时结束后会自动更新。</p>
      </section>
    </div>
    <TaskDetailCard v-if="taskId" :task-id="taskId" @close="done" />
    <FocusHistory v-if="history" :day="day" :weekly="weekly" from-review :add="history === 'add'" @close="history = undefined" />
  </article>
</template>

<style scoped>
.sheet { font:14px/1.65 var(--sans); color:var(--ink-2); padding-bottom:12px; }
.summary,.minutes-header { display:flex; align-items:baseline; flex-wrap:wrap; gap:4px 18px; }
.summary { padding:20px 0 16px; }
.empty { padding-block:clamp(28px,7cqw,68px); }
.empty p { margin-top:8px; }
.empty div { display:flex; flex-wrap:wrap; align-items:center; gap:8px 20px; margin-top:16px; }
.empty button,.empty a { display:inline-flex; align-items:center; gap:4px; min-height:36px; color:var(--amber-soft); }
.empty button:first-of-type { padding-inline:12px; border:1px solid var(--line-2); border-radius:7px; }
.empty button:first-of-type:hover { background:var(--ink-wash); text-decoration:none; }
h2,h3,p,ul { margin:0; }
h2,h3 { font:600 22px/1.5 var(--serif); color:var(--ink); }
h3 { font-size:17px; }
h3 span { margin-left:6px; font:12px var(--mono); color:var(--ink-3); }
b { color:var(--terra-soft); font:600 19px var(--mono); }
button { color:var(--ink); font:inherit; text-align:left; overflow-wrap:anywhere; border-radius:5px; }
button:hover:not(:disabled) { color:var(--terra-soft); text-decoration:underline; text-underline-offset:4px; }
button:focus-visible { outline:2px solid var(--amber); outline-offset:1px; }
button:disabled { color:var(--ink-3); cursor:default; }
.week { padding:6px 0 10px; border-block:1px solid var(--line-2); }
.line { display:grid; grid-template-columns:minmax(88px,1.4fr) repeat(2,minmax(48px,1fr)) minmax(92px,4fr); align-items:center; min-height:32px; text-align:right; font:13px/1.6 var(--mono); }
.line > :first-child { text-align:left; }
.line button { justify-self:start; padding:5px 4px; margin-left:-4px; }
.line > :last-child { margin-left:clamp(12px,3cqw,30px); }
.line:hover:not(.caption) { background:var(--ink-wash); }
.today button { color:var(--terra-soft); font-weight:600; }
.caption { font:12px/1 var(--sans); color:var(--ink-3); }
.time { display:grid; grid-template-columns:1fr 64px; align-items:center; }
.track { height:6px; background:var(--ink-wash); border-radius:3px; overflow:hidden; }
.track span { display:block; height:100%; background:var(--terra-soft); border-radius:3px; }
.details { display:grid; grid-template-columns:minmax(0,1.35fr) minmax(0,1fr); gap:32px; border-top:1px solid var(--line-2); padding-top:20px; }
.week + .details { border-top:none; }
.work section + section { margin-top:24px; }
.minutes-header { justify-content:space-between; align-items:center; margin-block:-4px; }
.show-logs { color:var(--amber-soft); display:flex; align-items:center; gap:6px; font-size:13px; padding:6px; margin-right:-6px; }
ul { list-style:none; padding:6px 0 0; }
li { border-bottom:1px solid var(--line); display:flex; justify-content:space-between; align-items:baseline; gap:12px; }
li button,.plain { flex:1; min-width:0; padding:8px 0; overflow-wrap:anywhere; }
time,.value,small { font:12px/1.5 var(--mono); color:var(--ink-3); white-space:nowrap; }
.value { color:var(--ink-2); font-size:13px; }
.muted { margin-top:10px; font-size:13px; color:var(--ink-3); }
.sr-only { position:absolute; overflow:hidden; clip-path:inset(50%); width:1px; height:1px; }
@container (max-width:650px) { .details { grid-template-columns:minmax(0,1fr); } .minutes { grid-row:1; } }
</style>
