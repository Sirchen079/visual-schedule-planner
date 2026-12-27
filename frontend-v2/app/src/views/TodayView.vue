<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useElementSize } from '@vueuse/core'
import { useLocalClock } from '../stores/clock'
import { useScheduleStore } from '../stores/schedule'
import type { ConflictItem, EventDetail, EventSlot, FreeSlot } from '../api/schedule'
import AppIcon from '../components/AppIcon.vue'
import TaskCreator from '../components/TaskCreator.vue'
import { useTasksStore } from '../stores/tasks'
import type { Task } from '../api/tasks'
import { remainingSlots, todayEntries } from '../utils/today'
import TaskDetailCard from '../components/calendar/TaskDetailCard.vue'
import TaskPlanner from '../components/calendar/TaskPlanner.vue'
import SlotTarget from '../components/calendar/SlotTarget.vue'
import ScheduleNotice from '../components/calendar/ScheduleNotice.vue'
import EventDetailCard from '../components/calendar/EventDetailCard.vue'
import AgendaExtras from '../components/calendar/AgendaExtras.vue'
import { fitsCalendarAxis, occurrenceRange, occurrenceLanes } from '../utils/eventPlacement'
import { addDays, hmToMinutes, hourLines, minutesToHm, nowPercent, toIsoDate } from '../utils/date'

const schedule = useScheduleStore()
const tasks = useTasksStore()
const creatingTask = ref(false)
const newSlot = ref<EventSlot | null>(null)
const created = ref<EventDetail | Task | null>(null)

function openCreator(slot?: FreeSlot) {
  const start = slot && hmToMinutes(slot.start)
  newSlot.value = { date: toIsoDate(new Date()), start_time: slot?.start,
    end_time: start == null ? undefined : minutesToHm(start + 30) }
  created.value = null
}
function showCreated(item: EventDetail | Task) {
  planner.value?.dismiss()
  newSlot.value = null
  if ('due_date' in item) creatingTask.value = false
  created.value = item
}
function viewCreated() {
  const item = created.value
  if (item) openItem('due_date' in item ? { task_id:item.id, date:item.due_date?.slice(0,10) } :
    { event_id:item.id, date:item.date })
}
const planner = ref<InstanceType<typeof TaskPlanner>>()
type Selection = { task_id?: number | null; event_id?: number | null; date?: string | null }
const selectedItem = ref<Selection | null>(null)
function openItem(item: Selection): void {
  created.value = null
  selectedItem.value = item
}

const clock = useLocalClock()
const now = computed(() => clock.now)

const nowPct = computed(() => nowPercent(now.value))
const clockText = computed(() => clock.time)
const longDate = computed(() => {
  const d = now.value
  const wd = '日一二三四五六'[d.getDay()]
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日 · 星期${wd}`
})

const nowMinutes = computed(() => clock.minutes)
const entries = computed(() => todayEntries(schedule.today ?? [], schedule.todayDate, nowMinutes.value))
const freeSlots = computed(() => remainingSlots(schedule.freeSlots ?? [], nowMinutes.value))
const axis = ref<HTMLElement | null>(null)
const { height: axisHeight } = useElementSize(axis)
const lanes = computed(() => occurrenceLanes(entries.value.map(e => e.source), axisHeight.value))
const timedEntries = computed(() => entries.value.filter(e => fitsCalendarAxis(e.source)))
const otherEntries = computed(() => entries.value.filter(e => !fitsCalendarAxis(e.source)))

const stats = computed(() => {
  const list = entries.value
  return {
    total: list.length,
    past: list.filter(e => e.state === 'past').length,
    nowCount: list.filter(e => e.state === 'now').length,
    overdue: list.filter(e => e.state === 'overdue').length,
    open: list.filter(e => e.state === 'open').length,
  }
})

const nextEntry = computed(() => {
  const found = entries.value.find(e => e.state === 'next')
  if (!found || found.startMin === null) return null
  const diff = found.startMin - nowMinutes.value
  const wait = [diff >= 60 ? `${Math.floor(diff / 60)} 小时` : '', diff % 60 ? `${diff % 60} 分钟` : ''].filter(Boolean).join(' ')
  return { ...found, wait: '还有 ' + wait }
})
const daySummary = computed(() => {
  if (schedule.error) return '未能更新今天的安排'
  if (schedule.today === null) return '正在读取今天的安排…'
  if (stats.value.nowCount) return `有 ${stats.value.nowCount} 项正在进行`
  if (stats.value.open) return `还有 ${stats.value.open} 项未定时间或结束时间`
  if (stats.value.overdue) return `有 ${stats.value.overdue} 项任务已过截止时间`
  return stats.value.total ? '今天的安排已结束' : '今天还没有安排'
})

const hourTicks = computed(() => hourLines(nowPct.value, axisHeight.value))

/** 当天冲突提示和空闲时段。 */

/** 警示带展开态（今日冲突项 + 近 7 日窗内未来冲突日） */
const conflictsOpen = ref(false)

/** 冲突项来源徽标：ConflictItemOut 是 event/entry/task 的字段并集，按存在字段判别。 */
function conflictKind(it: ConflictItem): string {
  if (it.event_id != null) return '日程'
  if (it.entry_id != null) return '排期'
  if (it.task_id != null) return '任务'
  return '条目'
}

/** ISO 日期 → 「9/6」式短标签（近 7 日冲突日行）。 */
function shortDate(iso: string): string {
  const [, m, d] = iso.split('-')
  return `${Number(m)}/${Number(d)}`
}

onMounted(() => {
  if (!schedule.loadingToday) void schedule.loadToday()
})
</script>

<template>
  <section class="today-view">
    <Teleport defer to="#head-actions">
      <button class="today-action" :aria-expanded="creatingTask" @click="creatingTask = !creatingTask">
        <AppIcon name="plus" :size="14" />{{ creatingTask ? '收起任务' : '新建任务' }}
      </button>
      <button class="today-action primary" @click="openCreator()"><AppIcon name="plus" :size="14" />新建日程</button>
    </Teleport>
    <aside class="tv-side">
      <div class="now-panel">
        <div class="np-kicker">现在时刻</div>
        <div class="np-clock">{{ clockText }}</div>
        <div class="np-date">{{ longDate }}</div>
        <button v-if="nextEntry" class="np-next" @click="openItem(nextEntry.source)">
          <span class="nx-label">{{ nextEntry.source.kind === 'task_due' ? '即将截止' : '下一项' }}</span>
          <span class="nx-title" :title="nextEntry.source.title">{{ nextEntry.source.title }}</span>
          <span class="nx-meta" :title="nextEntry.location">{{ nextEntry.start }}<template v-if="nextEntry.location"> · {{ nextEntry.location }}</template></span>
          <span class="nx-wait">{{ nextEntry.wait }}</span>
        </button>
        <div v-else-if="stats.total || schedule.error || schedule.loadingToday" class="np-next np-free">{{ daySummary }}</div>
        <div v-if="stats.overdue && (nextEntry || stats.open || stats.nowCount)" class="deadline-alert">
          {{ stats.overdue }} 项任务已过截止时间
        </div>
      </div>

      <!-- 冲突警示带（--terra 系 token）：首载检查中 / 检查失败 / 有冲突；无冲突不渲染 -->
      <div v-if="schedule.conflictsError" class="cf-band" data-state="error">
        <div class="cf-headline">冲突检查失败</div>
        <div class="cf-err">{{ schedule.conflictsError }}</div>
        <button class="retry" @click="schedule.loadConflicts()">重试</button>
      </div>
      <div v-else-if="schedule.loadingConflicts && schedule.conflicts === null" class="cf-band" data-state="loading">
        <div class="cf-headline">正在检查日程冲突…</div>
      </div>
      <div v-else-if="schedule.todayConflictPairs.length || schedule.upcomingConflictDays.length" class="cf-band" data-state="conflict">
        <button class="cf-head" :aria-expanded="conflictsOpen" @click="conflictsOpen = !conflictsOpen">
          <span v-if="schedule.todayConflictPairs.length" class="cf-headline">今天有 {{ schedule.todayConflictPairs.length }} 组时间冲突</span>
          <span v-else class="cf-headline">未来 6 天有 {{ schedule.upcomingConflictDays.length }} 组时间冲突</span>
          <span class="cf-toggle">{{ conflictsOpen ? '收起' : '展开' }}</span>
        </button>
        <template v-if="conflictsOpen">
          <div v-for="(pair, pairIndex) in [...schedule.todayConflictPairs, ...schedule.upcomingConflictDays]" :key="pairIndex" class="cf-list">
            <span v-if="pair.date !== clock.today" class="cf-up-label">{{ shortDate(pair.date) }}</span>
            <button v-for="(it, i) in pair.items" :key="`${it.event_id ?? it.entry_id ?? it.task_id ?? 'x'}-${i}`" class="cf-item"
              :title="`查看${conflictKind(it)} · ${it.title}`" @click="openItem({ ...it, date: pair.date })">
              <span class="cf-time">{{ it.start_time ?? '--:--' }}–{{ it.end_time ?? '--:--' }}</span>
              <span class="cf-kind">{{ conflictKind(it) }}</span>
              <span class="cf-title">{{ it.title }}</span>
            </button>
          </div>
        </template>
      </div>

      <div class="tv-stats">
        <div class="st-row">
          <span class="st-num">{{ stats.total }}</span>
          <span class="st-lbl">今日安排</span>
        </div>
        <div class="st-row">
          <span class="st-num" :data-tone="stats.nowCount > 0 ? 'amber' : ''">{{ stats.nowCount }}</span>
          <span class="st-lbl">进行中</span>
        </div>
        <div class="st-row">
          <span class="st-num">{{ stats.past }}</span>
          <span class="st-lbl">已结束</span>
        </div>
      </div>

      <!-- 今日空闲（free-slots ≥30 分钟整段空档）：计算中 / 失败 / 空 / 有时段，四态齐全 -->
      <div class="tv-free">
        <div class="tf-kicker">接下来空闲</div>
        <div v-if="schedule.loadingFreeSlots && schedule.freeSlots === null" class="tf-line">
          正在计算今日空闲…
        </div>
        <template v-else-if="schedule.freeSlotsError">
          <div class="tf-line" data-tone="error">{{ schedule.freeSlotsError }}</div>
          <button class="retry" @click="schedule.loadFreeSlots()">重试</button>
        </template>
        <div v-else-if="freeSlots.length" class="tf-slots">
          <div v-for="slot in freeSlots" :key="slot.start" class="tf-item">
            <button class="tf-slot" :aria-label="`${slot.start}–${slot.end} 新建日程`" title="从这里开始安排 30 分钟，可调整时间" @click="openCreator(slot)">
              <span class="tfs-time">{{ slot.start }}–{{ slot.end }}</span>
              <span class="tfs-min">{{ slot.minutes }} 分钟</span>
            </button>
            <button class="tf-task" :aria-label="`${slot.start}–${slot.end} 安排任务`" @click="planner?.open(clock.today,slot)">安排任务</button>
          </div>
          <span class="tf-tip">点时间可新建日程</span>
        </div>
        <div v-else class="tf-line">今天的工作时段内，已无连续 30 分钟的空闲。
          <button class="tf-task" @click="planner?.open(addDays(clock.today, 1))">安排明天的任务</button>
        </div>
      </div>

      <div v-if="schedule.loadingToday && schedule.today === null" class="tv-foot" role="status">正在加载…</div>

      <div v-if="schedule.error" class="tv-error">
        <span>{{ schedule.error }}</span>
        <button class="retry" @click="schedule.loadToday()">重试</button>
      </div>
    </aside>

    <!-- 右：当日时间轴 -->
    <div class="tv-main">
      <ScheduleNotice v-if="created" :key="created.id" :item="created" @open="viewCreated" @close="created = null" />
      <TaskPlanner ref="planner" @scheduled="created = null" @view="openItem" />
      <TaskCreator :open="creatingTask" today @created="showCreated" @cancel="creatingTask = false" />
      <div v-if="creatingTask && tasks.actionError" class="tv-error" role="alert">{{ tasks.actionError }}</div>
      <AgendaExtras :items="otherEntries.map(e => e.source)" expanded :paper="false" :show-date="false" @open="openItem" />
      <div class="tv-axis">
        <div class="gutter">
          <span v-for="t in hourTicks" :key="t.hm" :style="{ top: `${t.pct}%` }">{{ t.hm }}</span>
        </div>
        <div ref="axis" class="col" :data-empty="!timedEntries.length">
          <SlotTarget :key="clock.today" :date="clock.today" @create="newSlot = $event; created = null" />
          <!-- 日程块 -->
          <template v-for="e in timedEntries" :key="e.key">
            <div
              class="ev" role="button" tabindex="0" :title="`${e.title} · ${occurrenceRange(e.source)}`" :aria-label="`${e.title}，${occurrenceRange(e.source)}`"
              @click="openItem(e.source)" @keydown.enter.prevent="openItem(e.source)" @keydown.space.prevent="openItem(e.source)"
              :style="lanes[e.key]"
              :data-state="e.state" :data-open-end="!e.end"
            >
              <div class="ev-title"><time>{{ e.start }}</time>{{ e.title }}<small v-if="!e.end"> · 结束未定</small></div>
              <div v-if="e.location" class="ev-room">{{ e.location }}</div>
              <div class="ev-time">{{ occurrenceRange(e.source) }}</div>
              <span v-if="e.state === 'now'" class="ev-live">进行中</span>
            </div>
          </template>

          <!-- 轴外仅在时钟面板显示当前时间 -->
          <div
            v-if="nowPct !== null"
            class="nowline"
            :style="{ top: `${nowPct}%` }"
          >
            <span class="nl-dot" />
            <span class="nl-label">{{ clockText }}</span>
          </div>

          <!-- 空态 -->
          <div v-if="!schedule.loadingToday && !schedule.error && !entries.length && !creatingTask" class="tv-empty">
            <div class="te-mark">今天还没有安排</div>
            <p class="te-line">拖动空白时间格新建日程，或先记一件待办。</p>
            <button class="today-action" @click="creatingTask = true"><AppIcon name="plus" :size="14" />添加今日任务</button>
          </div>
        </div>
      </div>
    </div>
    <TaskDetailCard :task-id="selectedItem?.task_id ?? null" :occurrence-date="selectedItem?.date" @close="selectedItem = null" />
    <EventDetailCard :event-id="selectedItem?.event_id ?? null" :occurrence-date="selectedItem?.date" :new-slot="newSlot"
      @created="showCreated" @close="selectedItem = null; newSlot = null" />
  </section>
</template>

<style scoped>
.ev { cursor: pointer; container-type: size; }
.today-action {
  display: inline-flex; gap: 4px; align-items: center; padding: 6px 12px;
  background: var(--bg-raise); border: 1px solid var(--line-2); border-radius: var(--radius-pill);
  font-size: 12.5px; color: var(--ink-2); white-space: nowrap;
}
.today-action.primary { background: var(--btn-new-bg); border-color: transparent; color: var(--btn-new-text); font-weight: 600; }
.today-action.primary:hover { background: var(--btn-new-bg-hover); }
.today-action:hover { border-color: var(--amber-border); }
.tv-main :deep(.notice) { position:sticky; top:-18px; margin-bottom:8px; background:var(--bg-app); z-index:4; }
.creator { margin-bottom: 14px; }
.deadline-alert { color: var(--terra-soft); font-size: 12px; margin-top: 8px; }
.cf-list + .cf-list { border-top: 1px dashed var(--terra-dashed); padding-top: 8px; }
button.np-next { width: 100%; text-align: left; overflow-wrap: anywhere; }
button.np-next:hover .nx-title { color: var(--amber-soft); }

.today-view {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 0;
}

/* ---- 左栏 ---- */
.tv-side {
  width: clamp(250px, 33cqi, 300px);
  flex: none;
  padding: clamp(14px, 2cqi, 22px) clamp(12px, 1.8cqi, 18px);
  display: flex;
  flex-direction: column;
  gap: 16px;
  border-right: 1px solid var(--line);
  min-height: 0;
  overflow-y: auto;
}
.now-panel {
  background: var(--bg-raise);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-m);
  padding: 16px 16px 14px;
}
.np-kicker {
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
  margin-bottom: 10px;
}
.np-clock {
  font-family: var(--serif);
  font-size: 44px;
  font-weight: 600;
  line-height: 1;
  letter-spacing: 0.02em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.np-date {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--ink-2);
  letter-spacing: 0.04em;
}
.np-next {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.np-free {
  font-size: 12.5px;
  color: var(--ink-3);
  line-height: 1.6;
}
.nx-label {
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--amber-dim);
}
.nx-title {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.4;
}
.nx-meta {
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap;
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink-3);
}
.nx-wait {
  font-size: 12px;
  color: var(--amber-soft);
}

.tv-stats {
  flex: none;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  overflow: hidden;
}
.st-row {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 12px 4px 10px;
  background: var(--bg-sink);
}
.st-row + .st-row {
  border-left: 1px solid var(--line);
}
.st-num {
  font-family: var(--serif);
  font-size: 22px;
  font-weight: 600;
  line-height: 1;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.st-num[data-tone='amber'] {
  color: var(--amber-soft);
}
.st-lbl {
  font-size: 11.5px;
  color: var(--ink-3);
  letter-spacing: 0.08em;
}

.tv-foot {
  font-size: 11.5px;
  color: var(--ink-3);
  letter-spacing: 0.02em;
}
.tv-error {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
  color: var(--terra-soft);
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-s);
  padding: 10px 12px;
}
.retry {
  align-self: flex-start;
  font-size: 12px;
  color: var(--amber-soft);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 3px 10px;
}
.retry:hover {
  border-color: var(--line-hover);
}

/* ---- 冲突警示带（--terra 系 token；「现在」卡下方的软性提醒） ---- */
.cf-band {
  display: flex;
  flex-direction: column;
  gap: 5px;
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-m);
  padding: 10px 12px;
  color: var(--terra-soft);
  font-size: 12.5px;
}
.cf-band[data-state='loading'] {
  border-color: var(--line);
  color: var(--ink-3);
}
.cf-band[data-state='error'] .cf-headline,
.cf-band[data-state='conflict'] .cf-headline {
  color: var(--terra-soft);
}
.cf-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  text-align: left;
}
.cf-headline {
  font-weight: 600;
  letter-spacing: 0.02em;
}
.cf-toggle {
  margin-left: auto;
  font-size: 11px;
  color: var(--ink-3);
}
.cf-toggle:hover {
  color: var(--ink-2);
}
.cf-err {
  font-size: 12px;
  color: var(--ink-3);
}
.cf-list {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.cf-item {
  display: flex;
  align-items: center;
  text-align: left;
  gap: 6px;
  min-width: 0;
  padding: 6px 0;
  flex-wrap: wrap;
}
.cf-item:hover .cf-title { text-decoration:underline; }
.cf-time {
  flex: none;
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--terra-soft);
  font-variant-numeric: tabular-nums;
}
.cf-kind {
  flex: none;
  font-size: 10.5px;
  line-height: 1.6;
  color: var(--ink-3);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 0 7px;
}
.cf-title {
  color: var(--ink-2);
  font-size: 12.5px;
  overflow-wrap: anywhere;
  flex: 1 0 80px;
}
.cf-up-label {
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.14em;
  color: var(--ink-3);
}

/* ---- 今日空闲（free-slots 空档段） ---- */
.tv-free {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: var(--bg-sink);
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  padding: 12px 14px;
}
.tf-kicker {
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}
.tf-slots {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.tf-item { display:flex; align-items:center; gap:6px; }
.tf-item + .tf-item { border-top:1px solid var(--line); padding-top:5px; }
.tf-slot:hover,.tf-task:hover { background:var(--amber-wash); }
.tf-task { color:var(--amber-soft); font-size:12px; padding:7px 8px; border:1px solid var(--line-2); border-radius:var(--radius-s); flex:none; }
.tf-line .tf-task { margin-top:8px; display:block; }
.tf-tip { color: var(--ink-3); font-size: 11.5px; }
.tf-slot {
  display: flex;
  flex:1;
  flex-wrap:wrap;
  padding: 6px 4px;
  border-radius: var(--radius-s);
  color: var(--amber-dim);
  align-items: center;
  justify-content: space-between;
  gap: 2px 6px;
}
.tfs-time {
  font-family: var(--mono);
  font-size: 12.5px;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.tfs-min {
  font-size: 11.5px;
  color: var(--ink-3);
}
.tf-line {
  font-size: 12.5px;
  font-style: italic;
  color: var(--ink-3);
}
.tf-line[data-tone='error'] {
  font-style: normal;
  color: var(--terra-soft);
}

@media (max-height:680px) {
  .tv-side { gap:10px; padding-block:12px; }
  .now-panel, .tv-free { padding:12px 14px; }
  .np-clock { font-size:34px; }
  .np-kicker { display:none; }
  .np-next { margin-top:9px; padding-top:8px; }
  .st-row { padding:8px 4px; }
}

/* ---- 右栏：当日时间轴（与纸质周历同轴 08:00–21:00） ---- */
.tv-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
  padding: 18px 20px 18px;
  overflow: auto;
}
.tv-main > :not(.tv-axis) { flex: none; }
.tv-axis {
  flex: 1;
  min-height: 348px;
  display: grid;
  grid-template-columns: 42px 1fr;
}
.gutter {
  position: relative;
}
.gutter span {
  position: absolute;
  right: 8px;
  transform: translateY(-6px);
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink-3);
}
.col {
  position: relative;
  border-left: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  background-image: linear-gradient(to bottom, var(--line) 0 1px, transparent 1px);
  background-size: 100% calc(100% / 13);
  min-height: 0;
}

.col .slot-target {
  --slot-color:var(--amber-soft);
  --slot-wash:var(--amber-wash);
  --slot-bg:var(--bg-raise);
}
.ev {
  position: absolute;
  left: 12px;
  right: 16px;
  background: var(--bg-raise);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 3px 8px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.ev[data-state='past'] {
  opacity: 0.76;
}
.ev[data-state='now'] {
  z-index: 4;
  border-color: var(--amber-dim);
  box-shadow: var(--shadow-now);
}
.ev-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.3;
}
.ev-title time { display: none; margin-right: 6px; font: 11px var(--mono); color: var(--ink-2); }
.ev-title small { font-size: 11px; font-weight: 400; color: var(--ink-3); }
.ev-room {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--amber-dim);
  letter-spacing: 0.02em;
}
.ev-time {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink-3);
}
.ev-live {
  position: absolute;
  right: 9px;
  top: 50%;
  transform: translateY(-50%);
  line-height: 14px;
  font-size: 11px;
  font-weight: 600;
  color: var(--amber-soft);
  border: 1px solid var(--amber-border);
  border-radius: var(--radius-pill);
  padding: 1px 8px;
}

.ev[data-open-end="true"] { border-style: dashed; }
.ev-title, .ev-time, .ev-room { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: none; }
.ev-time { order: 1; }
@container (height < 53px) { .ev-room { display: none; } }
.ev-room { order: 2; }
.ev[data-state="now"] .ev-title { padding-right: 60px; }
@container (height < 34px) {
  .ev-time, .ev-room { display: none; }
  .ev-title { font-size: 12px; }
}
@container (height < 34px) and (width >= 114px) { .ev-title time { display: inline; } }
@container (width < 150px) {
  .ev-live { display: none; }
  .ev[data-state="now"] .ev-title { padding-right: 0; }
}
.nowline {
  pointer-events: none;
  position: absolute;
  left: 0;
  right: 0;
  height: 0;
  border-top: 1.5px solid var(--amber);
  z-index: 3;
}
.nl-dot {
  position: absolute;
  left: -4px;
  top: -4.5px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--amber);
  box-shadow: 0 0 0 3px var(--amber-ring);
}
.nl-label {
  position: absolute;
  left: -46px;
  top: -10px;
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 600;
  color: var(--btn-ok-text);
  background: var(--amber);
  border-radius: 3px;
  padding: 1px 6px;
  line-height: 1.4;
}
.tv-empty {
  pointer-events:none;
  position: absolute;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  padding: 0 14px;
  z-index: 4;
  inset: 50% auto auto 50%;
  width: min(340px, 100%);
  transform: translate(-50%, -50%);
  background: var(--bg-app);
  padding-block: 18px;
  border-radius: var(--radius-l);
}
.tv-empty button { pointer-events:auto; }
.col:has(.slot-marker.dragging) .tv-empty { visibility:hidden; }
.te-mark {
  font-family: var(--serif);
  font-size: 22px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--ink-2);
  margin-bottom: 8px;
}
.te-line {
  font-size: 13px;
  color: var(--ink-3);
  line-height: 1.8;
}

@container workspace (max-width: 559px) {
  .today-view { flex-direction: column; overflow-y: auto; }
  .tv-side, .tv-main { flex: none; width: 100%; overflow: visible; }
  .tv-side { border-right: 0; padding: 12px 14px 0; gap: 10px; }
  .now-panel {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    column-gap: 10px;
    padding: 12px;
  }
  .np-kicker { display: none; }
  .np-clock { font-size: 32px; }
  .np-date { text-align: right; margin-top: 0; }
  .np-next, .deadline-alert { grid-column: 1 / -1; margin-top: 8px; padding-top: 8px; }
  .st-row { flex-flow: row wrap; justify-content: center; gap: 4px; padding: 8px 2px; }
  .st-num { font-size: 18px; }
  .tv-free { padding: 10px 12px; }
  .tv-main { padding: 14px 14px 20px; }
  .tv-axis { flex: none; height: max(480px, 75dvh); }
}
</style>
