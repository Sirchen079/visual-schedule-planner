<script setup lang="ts">
/** 未来 14 天的任务截止日期与排期负载。
 * /range 提供任务排期，独立日程显示在日历页。子任务支持乐观更新及失败回滚。 */
import { computed, nextTick, onMounted, ref } from 'vue'
import TaskDetailCard from '../components/calendar/TaskDetailCard.vue'
import TaskPlanner from '../components/calendar/TaskPlanner.vue'
import AppIcon from '../components/AppIcon.vue'
import DomainState from '../components/domain/DomainState.vue'
import { useTasksStore } from '../stores/tasks'
import { useLocalClock } from '../stores/clock'
import { useSettingsStore } from '../stores/settings'
import { parseIsoDate } from '../utils/date'

const tasks = useTasksStore()
const clock = useLocalClock()
const settings = useSettingsStore()
const capacity = computed(() => Number(settings.dailyCapacity))
const selection = ref<{ id: number; date: string } | null>(null)
const planner = ref<InstanceType<typeof TaskPlanner>>()
const rows = ref<HTMLElement>()
const selectedDate = ref('')
const currentDay = computed(() => tasks.timelineDates.includes(selectedDate.value) ? selectedDate.value : clock.today)
const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六']

function dayLabel(iso: string) {
  const day = parseIsoDate(iso)
  return `${day.getMonth() + 1}/${day.getDate()}`
}

function jumpTo(day: string) {
  const row = rows.value?.querySelector<HTMLElement>(`[data-day="${day}"]`)
  if (!row) return
  selectedDate.value = day
  row.focus({ preventScroll: true })
  row.scrollIntoView({ block: 'start' })
}

async function scheduled({ date }: { date: string }) {
  await nextTick()
  jumpTo(date)
}

function updateCurrentDay() {
  const list = rows.value
  if (!list) return
  // 列表末尾可同时容纳数日，跳到最后几天时，选中日不一定能滚到顶端。
  const selected = list.querySelector<HTMLElement>(`[data-day="${currentDay.value}"]`)
  if (list.scrollTop + list.clientHeight >= list.scrollHeight - 1 &&
    selected && selected.offsetTop >= list.scrollTop - 1) return
  const first = [...list.children].find(el => (el as HTMLElement).offsetTop + el.clientHeight > list.scrollTop + 1)
  selectedDate.value = first?.getAttribute('data-day') ?? ''
}

function loadWidth(minutes: number) {
  return capacity.value > 0 ? Math.min(100, minutes / capacity.value * 100) + '%' : '0%'
}

function loadAll(): void {
  void tasks.load()
  void tasks.loadRange()
}

onMounted(() => {
  if (tasks.items === null) void tasks.load()
  if (tasks.range === null) void tasks.loadRange()
})
</script>

<template>
  <section class="tl-view">
    <Teleport defer to="#head-actions">
      <button class="plan-main" :title="`在 ${currentDay} 安排任务`" @click="planner?.open(currentDay)"><AppIcon name="plus" :size="14" />安排任务</button>
    </Teleport>
    <header class="tl-head">
      <span class="tl-caption">未来 {{ tasks.rangeDays }} 天 · 排期与截止</span>
      <span v-if="tasks.loadingRange" class="tl-note" role="status">正在更新排期…</span>
      <span v-else-if="tasks.range" class="tl-note">按任务时长合计，时间未定时用预估<span v-if="capacity"> · 每日 {{ capacity }} 分钟</span></span>
    </header>

    <div v-if="tasks.timeline" class="day-jump" role="group" aria-label="跳至日期">
      <button v-for="day in tasks.timeline" :key="day.date" type="button"
        :aria-label="`跳至 ${day.date}，${day.scheduled.length} 项排期，${day.dueTasks.length} 项截止`"
        :title="`${day.date} · ${day.estimatedMinutes} 分钟 · ${day.dueTasks.length} 项截止`"
        :aria-current="day.date === currentDay ? 'true' : undefined" @click="jumpTo(day.date)">
        <span>{{ day.date === clock.today ? '今天' : dayLabel(day.date) }}</span>
        <span v-if="capacity > 0" class="load-bar"><span class="load-fill"
          :data-heavy="day.estimatedMinutes > capacity ? '' : null" :style="{ width:loadWidth(day.estimatedMinutes) }" /></span>
      </button>
    </div>
    <TaskPlanner ref="planner" @scheduled="scheduled" @view="entry => selection = { id: entry.task_id, date: entry.date }" />
    <div v-if="tasks.actionError" role="alert" class="tl-error">{{ tasks.actionError }}</div>
    <div v-if="tasks.rangeError" class="tl-error" role="alert">
      <span>{{ tasks.rangeError }}</span>
      <button class="retry" @click="tasks.loadRange()">重试</button>
    </div>

    <DomainState
      :loading="tasks.loading && tasks.items === null"
      loading-text="正在拉取任务…"
      :error="tasks.error"
      :empty="tasks.timeline !== null && tasks.timeline.every((day) => day.dueTasks.length === 0 && day.scheduled.length === 0)"
      empty-title="这段时间暂无排期或截止任务"
      @retry="loadAll()"
    >
      点日期旁的加号，选择已有任务或直接新建。
    </DomainState>

    <div v-if="tasks.timeline" ref="rows" class="tl-rows" @scroll="updateCurrentDay">
      <section
        v-for="day in tasks.timeline"
        :key="day.date"
        class="tl-row"
        :data-day="day.date"
        tabindex="-1"
        :aria-label="`${day.date} · ${day.estimatedMinutes} 分钟`"
        :data-today="day.date === clock.today"
      >
        <div class="tl-date">
          <time class="d-num" :datetime="day.date">{{ dayLabel(day.date) }}</time>
          <span class="d-wd">星期{{ WEEKDAYS[parseIsoDate(day.date).getDay()] }}</span>
          <span v-if="day.date === clock.today" class="d-rel">今天</span>
        </div>

        <div class="tl-body" :data-empty="day.dueTasks.length === 0 && day.scheduled.length === 0">
          <!-- 排程负载（range：任务排期明细） -->
          <div v-for="item in day.scheduled" :key="`s-${item.task_id}`" class="slot" :data-done="item.done">
            <span class="s-time">{{ item.start_time ?? (item.end_time ? '截至' : '时间未定') }}<template v-if="item.end_time">{{ item.start_time ? '–' : '' }}{{ item.end_time }}</template></span>
            <button class="s-title detail-link" :title="item.title" @click="selection = { id: item.task_id, date: day.date }">{{ item.title }}</button>
            <span v-if="item.minutes" class="s-est">{{ item.estimated ? '预计 ' : '' }}{{ item.minutes }} 分钟</span>
          </div>
          <!-- 该日截止任务 -->
          <div v-for="t in day.dueTasks" :key="`t-${t.id}`" class="due" :data-done="t.status === 'done'">
            <span class="due-tag">截止</span>
            <span class="s-time">{{ t.due_time || '当天' }}</span>
            <button class="s-title detail-link" :title="t.title" @click="selection = { id: t.id, date: day.date }">{{ t.title }}</button>
            <ul v-if="t.subtasks && t.subtasks.length > 0" class="due-subs" aria-label="子任务">
              <li v-for="s in t.subtasks" :key="s.id">
                <button
                  class="sub-tick"
                  :data-done="s.done"
                  :disabled="tasks.pendingSubIds.includes(s.id)"
                  :aria-label="s.done ? `标记子任务「${s.title}」为未完成` : `标记子任务「${s.title}」为完成`"
                  @click="tasks.toggleSubtask(t.id, s.id)"
                >
                  <AppIcon v-if="s.done" name="check" :size="9" />
                </button>
                <span class="sub-title" :title="s.title" :data-done="s.done">{{ s.title }}</span>
              </li>
            </ul>
          </div>
          <p v-if="day.dueTasks.length === 0 && day.scheduled.length === 0" class="tl-free">暂无任务</p>
        </div>

        <div class="tl-load" :title="`任务合计 ${day.estimatedMinutes} 分钟`">
          <div v-if="capacity > 0" class="load-bar">
            <div class="load-fill" :data-heavy="day.estimatedMinutes > capacity ? '' : null" :style="{ width:loadWidth(day.estimatedMinutes) }" />
          </div>
          <span class="load-num">{{ day.estimatedMinutes > 0 ? `${day.estimatedMinutes} 分` : '—' }}</span>
        </div>
        <button class="plan-add" :aria-label="`在 ${day.date} 安排任务`" :title="`在 ${dayLabel(day.date)} 安排任务`"
          @click="planner?.open(day.date)"><AppIcon name="plus" :size="15" /></button>
      </section>
    </div>
    <TaskDetailCard :task-id="selection?.id ?? null" :occurrence-date="selection?.date" @close="selection = null" @scheduled="scheduled" />
  </section>
</template>

<style scoped>
.detail-link { text-align:left; cursor:pointer; }
.plan-main,.plan-add { display:inline-flex; align-items:center; justify-content:center; font-size:13px; }
.plan-main { gap:5px; padding:6px 13px; background:var(--btn-new-bg); color:var(--btn-new-text); border-radius:var(--radius-pill); }
.plan-main:hover { background:var(--btn-new-bg-hover); }
.plan-add { height:32px; width:32px; color:var(--ink-2); border:1px solid var(--line); border-radius:var(--radius-s); }
.plan-add:hover { color:var(--amber-soft); border-color:var(--amber-border); background:var(--bg-sink); }
.detail-link:hover { color:var(--amber-soft); text-decoration:underline; }
.tl-view {
  flex: 1;
  min-width: 0;
  min-height: 0;
  padding: 18px 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: auto;
}
.tl-head {
  display: flex;
  align-items: baseline;
  gap: 4px 14px;
  flex-wrap: wrap;
}
.day-jump {
  display:grid;
  grid-template-columns:repeat(14, minmax(0,1fr));
  gap:3px;
}
.day-jump button {
  display:grid;
  gap:6px;
  padding:7px 4px;
  font:12px/1.35 var(--mono);
  border:1px solid transparent;
  border-radius:var(--radius-s);
  color:var(--ink-2);
}
.day-jump button[aria-current] {
  color:var(--amber-soft);
  border-color:var(--amber-border);
  background:var(--bg-raise);
}
.day-jump button:not([aria-current]):hover { background:var(--amber-wash); }
.day-jump button:focus-visible, .tl-row:focus-visible { outline:2px solid var(--amber); outline-offset:-2px; }
.day-jump .load-bar { height:3px; border:0; background:var(--line-2); }
.tl-caption {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}
.tl-note {
  font-size: 11.5px;
  color: var(--ink-3);
}
.tl-error {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  color: var(--terra-soft);
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-s);
  padding: 8px 12px;
}
.retry {
  font-size: 12px;
  color: var(--amber-soft);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 2px 10px;
}
.retry:hover {
  border-color: var(--line-hover);
}

.tl-rows {
  position:relative;
  overflow-y:auto;
  min-height:min(140px,28dvh);
  scroll-padding-bottom:10px;
  padding-right:6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tl-row {
  flex:none;
  display: grid;
  grid-template-columns: 78px minmax(0,1fr) 130px 32px;
  gap: 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  background: var(--bg-raise);
  padding: 10px 14px;
  align-items: start;
}
.tl-row > :is(.tl-date, .tl-load, .plan-add) { position: sticky; top: 10px; }
.tl-row > .tl-load { padding-block: 7px; }
.tl-row[data-today='true'] {
  border-color: var(--amber-border-weak);
  background: var(--bg-runbar);
}
.tl-row:focus { border-color:var(--amber-border); }

/* 日期刊头 */
.tl-date {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.d-num {
  font-family: var(--serif);
  font-size: 19px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.tl-row[data-today='true'] .d-num {
  color: var(--amber-soft);
}
.d-wd {
  font-size: 11.5px;
  color: var(--ink-3);
}
.d-rel {
  font-size: 11px;
  font-weight: 600;
  color: var(--amber-soft);
  border: 1px solid var(--amber-border);
  border-radius: var(--radius-pill);
  padding: 0 7px;
  align-self: flex-start;
}

/* 当日条目 */
.tl-body {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.tl-body[data-empty='true'] {
  display: block;
}
.slot,
.due {
  display: flex;
  align-items: baseline;
  gap: 9px;
  min-width: 0;
}
.s-time {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--amber-dim);
  flex: none;
}
.s-title {
  min-width:0;
  max-width:100%;
  font-size: 13px;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.s-est {
  font-size: 11.5px;
  color: var(--ink-3);
  flex: none;
}
.due {
  border-left: 2px solid var(--amber-dim);
  padding-left: 9px;
  display:grid;
  grid-template-columns:auto auto minmax(0,1fr);
  row-gap:4px;
}
.slot[data-done='true'] .s-title,
.due[data-done='true'] .s-title {
  text-decoration: line-through;
  color: var(--ink-3);
}
.due[data-done='true'] {
  border-left-color: var(--ok);
}
.due-tag {
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.1em;
  color: var(--amber-soft);
  flex: none;
}

/* 子任务清单（父任务带 subtasks 时才渲染；点击勾选切换完成态） */
.due-subs {
  grid-column:1 / -1;
  min-width:0;
  list-style: none;
  margin: 3px 0 0;
  padding: 5px 0 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.due-subs li {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.sub-tick {
  flex: none;
  width: 14px;
  height: 14px;
  border: 1.2px solid var(--line-hover);
  border-radius: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--btn-ok-text);
}
.sub-tick:hover {
  border-color: var(--amber-dim);
}
.sub-tick:disabled {
  opacity: 0.5;
  cursor: default;
}
.sub-tick[data-done='true'] {
  background: var(--ok);
  border-color: var(--ok);
}
.sub-title {
  min-width:0;
  font-size: 11.5px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sub-title[data-done='true'] {
  text-decoration: line-through;
  text-decoration-color: var(--ink-3);
  color: var(--ink-3);
}
.tl-free {
  font-size: 12px;
  color: var(--ink-3);
  font-style: italic;
}

/* 负载条按设置中的每日可用分钟数显示 */
.tl-load {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
}
.load-bar {
  flex: 1;
  height: 5px;
  border-radius: var(--radius-pill);
  background: var(--bg-sink);
  border: 1px solid var(--line);
  overflow: hidden;
}
.load-fill {
  display:block;
  height: 100%;
  background: var(--amber-dim);
  border-radius: var(--radius-pill);
}
.load-fill[data-heavy] {
  background: var(--terra);
}
.load-num {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink-3);
  min-width: 38px;
  text-align: right;
}
@container workspace (max-width:730px) {
  .tl-row { grid-template-columns:60px minmax(0,1fr) 62px 32px; gap:8px; padding:10px; }
  .tl-load .load-bar { display:none; }
  .tl-view { padding:14px; }
  .slot { flex-wrap:wrap; gap:4px 8px; }
  .s-title { max-width:100%; }
}
@container workspace (max-width:765px) {
  .day-jump { grid-template-columns:repeat(7, minmax(0,1fr)); }
  .day-jump button { padding-block:4px; gap:3px; }
}
@container workspace (max-width:500px) {
  .tl-row { grid-template-columns:1fr auto 32px; }
  .tl-row > :is(.tl-date, .tl-load, .plan-add) { position:static; }
  .tl-date { flex-direction:row; align-items:center; gap:6px; }
  .tl-body { grid-column:1 / -1; grid-row:2; }
  .tl-body[data-empty='true'] { display:none; }
  .d-rel { align-self:center; }
}
</style>
