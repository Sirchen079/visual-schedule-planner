<script setup lang="ts">
/**
 * 看板视图（/board，任务域）。
 * - 分组切换：按状态（待办/进行中/已完成三列）| 按截止日期（逾期/今天/明天/七天内/以后/无日期/已完成）
 * - 完成态切换：勾选框走 PATCH（乐观更新 + 失败回滚，回滚消息行内可见）
 * - 子任务清单：任务带 subtasks 时卡片内渲染，点击勾选切换 done（乐观 + 失败回滚）
 * - 新建任务：POST /api/tasks（标题必填，截止日/优先级可选）；软删除入回收站
 * - 数据：GET /api/tasks；run done 后由壳层自动刷新（App.vue 接线）
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useLocalClock } from '../stores/clock'
import { useRoute, useRouter } from 'vue-router'
import TaskCreator from '../components/TaskCreator.vue'
import TaskMatchText from '../components/TaskMatchText.vue'
import { searchTasks } from '../utils/taskSearch'
import { taskPeriodLabel } from '../utils/taskRepeat'
import TaskDetailCard from '../components/calendar/TaskDetailCard.vue'
import AppIcon from '../components/AppIcon.vue'
import DomainState from '../components/domain/DomainState.vue'
import {
  DATE_BUCKETS,
  STATUS_COLUMNS,
  bucketOf,
  datePart,
  groupByDate,
  groupByStatus,
  useTasksStore,
} from '../stores/tasks'
import type { Task, TaskPriority } from '../api/tasks'
import { useHelpStore } from '../stores/help'

const tasks = useTasksStore()
const help = useHelpStore()
const route = useRoute()
const router = useRouter()
const detailTaskId = ref<number | null>(null)
function closeTaskDetail() { detailTaskId.value = null; if (route.query.task) void router.replace({ path: '/board' }) }
const selectedTask = computed(() => {
  const value = route.query.task
  return typeof value === 'string' && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : null
})
watch(selectedTask, id => { detailTaskId.value = id }, { immediate:true })
const clock = useLocalClock()
const search = ref('')
const filters = [
  { key: 'total', label: '全部' }, { key: 'todo', label: '待办' },
  { key: 'doing', label: '进行中' }, { key: 'done', label: '已完成' },
  { key: 'overdue', label: '已逾期' }, { key: 'dueToday', label: '今日到期' },
] as const
type Filter = (typeof filters)[number]['key']
const filter = ref<Filter>('total')
const filtering = computed(() => filter.value !== 'total' || !!search.value.trim())
const columns = ref<HTMLElement>()
function resetFilters() {
  search.value = ''
  filter.value = 'total'
}
const results = computed(() => searchTasks(tasks.items ?? [], selectedTask.value ? '' : search.value))
const visibleItems = computed(() => {
  const rows = results.value.items
  if (selectedTask.value) return rows.filter(t => t.id === selectedTask.value)
  return rows.filter(t => {
    if (filter.value === 'dueToday' || filter.value === 'overdue') {
      const target = filter.value === 'dueToday' ? 'today' : 'overdue'
      if (bucketOf(t, clock.today, clock.time) !== target) return false
    } else if (filter.value !== 'total' && t.status !== filter.value) return false
    return true
  })
})
const removed = ref<Task | null>(null)
async function remove(task: Task) {
  if (await tasks.remove(task.id)) removed.value = task
}
async function undo() {
  if (removed.value && await tasks.restore(removed.value.id)) {
    removed.value = null
  }
}

type GroupMode = 'status' | 'date'
const groupMode = ref<GroupMode>('status')

const groups = computed(() => {
  if (groupMode.value === 'date') {
    const dated = groupByDate(visibleItems.value, clock.today, clock.time)
    return DATE_BUCKETS.map(group => ({ ...group, items: dated[group.key] })).filter(group => group.items.length)
  }
  const status = groupByStatus(visibleItems.value)
  return STATUS_COLUMNS.map(group => ({ ...group, items: status[group.key] }))
    .filter(group => group.items.length || (!filtering.value && !selectedTask.value))
})

watch([groupMode, filter, search], () => { if (columns.value) columns.value.scrollTop = 0 })

const PRIORITY_LABEL: Record<TaskPriority, string> = { high: '高', medium: '中', low: '低' }

function dueLabel(due: string | null, time: string | null): string {
  const d = datePart(due)
  if (!d) return ''
  const base = `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`
  return time ? `${base} ${time}` : base
}

/* ---- 新建任务 ---- */
const creating = ref(false)
async function created(task: Task) {
  resetFilters()
  if (selectedTask.value) void router.replace({ path: '/board' })
  help.taskCreated(task.id)
  creating.value = false
  await nextTick()
  const title = columns.value?.querySelector<HTMLButtonElement>(`[data-tour-task="${task.id}"] .card-title`)
  title?.scrollIntoView?.({ block: 'nearest' })
  title?.focus({ preventScroll: true })
}

onMounted(() => {
  if (tasks.items === null) void tasks.load()
})
</script>

<template>
  <section class="board-view">
    <div v-if="selectedTask" class="reminder-focus" role="status">
      <span>{{ tasks.items === null ? '正在查找提醒任务…' : visibleItems.length ? '正在查看通知对应的任务' : '此任务已删除或不再可用，原提醒保留在通知中。' }}</span>
      <RouterLink to="/board">查看全部任务 →</RouterLink>
    </div>
    <!-- 壳层内容头动作区：分组切换 -->
    <Teleport defer to="#head-actions">
      <div class="seg" role="group" aria-label="分组方式">
        <button :data-on="groupMode === 'status'" :aria-pressed="groupMode === 'status'" @click="groupMode = 'status'">按状态</button>
        <button :data-on="groupMode === 'date'" :aria-pressed="groupMode === 'date'" @click="groupMode = 'date'">按日期</button>
      </div>
      <button data-tour="new-task" class="new-btn" :aria-expanded="creating" @click="creating = !creating">
        <AppIcon name="plus" :size="14" />
        {{ creating ? '收起' : '新建任务' }}
      </button>
    </Teleport>

    <div v-if="tasks.stats && !selectedTask" class="stats" role="group" aria-label="筛选任务">
      <button v-for="item in filters" :key="item.key" class="st" :aria-pressed="filter === item.key"
        :aria-label="`${item.label}，${tasks.stats[item.key]} 项`"
        @click="filter = filter === item.key ? 'total' : item.key">
        <span class="n" :data-tone="item.key === 'overdue' && tasks.stats.overdue ? 'terra' : ''">{{ tasks.stats[item.key] }}</span>
        <span class="l">{{ item.label }}</span>
      </button>
      <input v-if="tasks.items?.length || search" v-model="search" type="search" class="task-search"
        aria-label="搜索任务" placeholder="搜索任务、子任务、标签或说明" />
    </div>

    <!-- 操作失败后的回滚提示 -->
    <div v-if="tasks.actionError" class="action-error" role="alert">
      <AppIcon name="alert" :size="14" />
      <span>{{ tasks.actionError }}</span>
    </div>

    <div v-if="removed" role="status" class="undo">
      <span>“{{ removed.title }}”已移入回收站</span>
      <button @click="undo">撤销</button>
      <button aria-label="关闭删除提示" @click="removed = null"><AppIcon name="x" :size="14" /></button>
    </div>
    <TaskCreator :open="creating" @created="created" @cancel="creating = false" />

    <DomainState
      :loading="tasks.loading && tasks.items === null"
      loading-text="正在拉取任务列表…"
      :error="tasks.error"
      :empty="!tasks.loading && tasks.items !== null && tasks.items.length === 0 && !filtering && !selectedTask"
      empty-title="任务栏空着"
      @retry="tasks.load()"
    >
      点击“新建任务”，写下第一件要做的事。
    </DomainState>

    <div v-if="filtering && !selectedTask" class="result-count" role="status">
      <span>{{ visibleItems.length ? '显示 ' + visibleItems.length + ' 项任务' : '没有匹配的任务' }}</span>
      <button @click="resetFilters()">{{ filter === 'total' ? '清除搜索' : '清除筛选' }}</button>
    </div>
    <div v-if="visibleItems.length" ref="columns" data-tour="task-list" class="columns" :data-mode="groupMode">
      <section v-for="group in groups" :key="group.key" class="column" :data-bucket="group.key">
        <header class="col-head">
          <span class="col-title" :data-tone="group.key === 'overdue' ? 'terra' : group.key === 'today' ? 'amber' : ''">{{ group.label }}</span>
          <span class="col-count">{{ group.items.length }}</span>
        </header>
        <p v-if="!group.items.length" class="col-empty">暂无{{ group.label }}任务</p>
        <article v-for="t in group.items" :key="t.id" class="card" :data-tour-task="t.id" :data-status="t.status">
          <button
            class="tick"
            :aria-label="t.status === 'done' ? '标记为待办' : '标记为完成'"
            :disabled="tasks.pendingIds.includes(t.id)"
            @click="tasks.toggleDone(t.id)"
          >
            <AppIcon v-if="t.status === 'done'" name="check" :size="15" />
          </button>
          <div class="card-main">
            <button class="card-title" :title="t.title" :data-done="t.status === 'done'" :aria-label="`查看任务详情：${t.title}`" @click="detailTaskId = t.id">
              <TaskMatchText :title="t.title" :hit="results.hits.get(t.id)" />
            </button>
            <div class="card-meta">
              <span
                v-if="dueLabel(t.due_date, t.due_time)"
                class="due"
                :data-overdue="bucketOf(t, clock.today, clock.time) === 'overdue'"
              >{{ dueLabel(t.due_date, t.due_time) }} 截止</span>
              <span class="prio" :data-prio="t.priority">{{ PRIORITY_LABEL[t.priority] }}优先</span>
              <span v-if="t.recur_rrule || t.recur_rule !== 'none'" class="period-tag" :title="taskPeriodLabel(t)">{{ taskPeriodLabel(t) }}</span>
              <span v-if="t.estimated_minutes" class="est">{{ t.estimated_minutes }} 分钟</span>
              <span v-if="t.remind_offsets?.length && t.due_date" class="reminder-tag" :title="`已设置 ${t.remind_offsets.length} 个截止提醒`"><AppIcon name="bell" :size="12" />{{ t.remind_offsets.length }}</span>
              <span v-for="tag in t.tags" :key="tag" class="tag" :title="tag">{{ tag }}</span>
            </div>
            <details v-if="t.subtasks?.length" class="card-subtasks"><summary>子任务 · {{ t.subtasks.filter(s => s.done).length }}/{{ t.subtasks.length }}</summary><ul class="subs" aria-label="子任务">
              <li v-for="s in t.subtasks" :key="s.id">
                <button
                  class="sub-tick"
                  :data-done="s.done"
                  :disabled="tasks.pendingSubIds.includes(s.id)"
                  :aria-label="s.done ? `标记子任务「${s.title}」为未完成` : `标记子任务「${s.title}」为完成`"
                  @click="tasks.toggleSubtask(t.id, s.id)"
                >
                  <AppIcon v-if="s.done" name="check" :size="10" />
                </button>
                <span class="sub-title" :title="s.title" :data-done="s.done">{{ s.title }}</span>
                <span v-if="s.estimated_minutes" class="sub-est">{{ s.estimated_minutes }} 分钟</span>
              </li>
            </ul></details>
          </div>
          <button class="del" :aria-label="`删除任务 ${t.title}`" title="删除（入回收站）" @click="remove(t)">
            <AppIcon name="x" :size="13" />
          </button>
        </article>
      </section>
    </div>
    <TaskDetailCard :task-id="detailTaskId" @close="closeTaskDetail" />
  </section>
</template>

<style scoped>
.card-title { text-align:left; width:100%; cursor:pointer; }
.card-title:hover { color:var(--amber-soft); }
.period-tag { max-width:100%; white-space:nowrap; text-overflow:ellipsis; overflow:hidden; color:var(--amber-soft); }
.card-subtasks summary { cursor:pointer; font-size:12px; color:var(--ink-3); padding:8px 0; }
.reminder-focus { display:flex; align-items:center; justify-content:space-between; gap:16px; padding:12px 16px; margin-bottom:16px; border:1px solid var(--amber); border-radius:10px; font-size:13px; }
.reminder-focus a { color:var(--amber); white-space:nowrap; }
.board-view {
  flex: 1;
  min-width: 0;
  overflow: auto;
  min-height: 0;
  padding: 18px 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* 壳头控件（与 CalendarView 的 .seg 同语言） */
.seg {
  display: flex;
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  overflow: hidden;
}
.seg button {
  font-size: 12.5px;
  color: var(--ink-3);
  padding: 4px 12px;
}
.seg button + button {
  border-left: 1px solid var(--line-2);
}
.seg button[data-on='true'] {
  background: var(--amber-wash);
  color: var(--amber-soft);
  font-weight: 600;
}
.new-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--btn-new-text);
  background: var(--btn-new-bg);
  border-radius: var(--radius-pill);
  padding: 5px 13px;
}
.new-btn:hover {
  background: var(--btn-new-bg-hover);
}

/* 统计行 */
.stats {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  border: 1px solid var(--line);
  background: var(--bg-sink);
  border-radius: var(--radius-m);
  padding: 8px 10px;
}
.st {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px 8px;
  border-radius: var(--radius-s);
  border: 1px solid transparent;
}
.st:hover { background:var(--bg-raise); }
.st[aria-pressed='true'] { background:var(--bg-raise); border-color:var(--amber-border); }
.st[aria-pressed='true'] .l { color:var(--amber-soft); }
.st:focus-visible { outline:2px solid var(--amber); outline-offset:1px; }
.st .n {
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.st .n[data-tone='amber'] {
  color: var(--amber-soft);
}
.st .n[data-tone='terra'] {
  color: var(--terra-soft);
}
.st .l {
  font-size: 11.5px;
  color: var(--ink-3);
  letter-spacing: 0.06em;
}
.task-search {
  margin-left: auto; flex: 0 1 196px; width: 100%; min-width: 140px; font-size: 12px;
  color: var(--ink); background: var(--bg-raise); padding: 7px 10px;
  border: 1px solid var(--line-2); border-radius: var(--radius-s);
}
.task-search:focus { outline: 2px solid var(--amber-border); }
.result-count, .undo { display: flex; align-items: center; gap: 10px; color: var(--ink-2); font-size: 13px; }
.result-count { flex:none; font-size:12px; }
.undo span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.result-count button, .undo button { flex: none; padding: 4px; color: var(--amber-dim); }
.undo button:first-of-type { margin-left: auto; }
@container workspace (max-width: 790px) {
  .board-view { padding: 14px; gap: 10px; }
  .stats { gap: 3px; padding: 6px; }
  .st { gap: 4px; padding:3px 5px; }
  .task-search { flex: 1 1 146px; max-width: 200px; }
}

.action-error {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--terra-soft);
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-s);
  padding: 8px 12px;
}

/* 看板列 */
.columns {
  flex: 1;
  min-height: min(180px,34dvh);
  display: flex;
  gap: 14px;
  overflow: auto;
  align-items: flex-start;
}
.columns[data-mode='date'] {
  flex-direction:column;
  align-items:stretch;
  gap:18px;
}
.columns[data-mode='date'] .column {
  display:grid;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,248px),1fr));
  flex:none;
  gap:10px;
  padding:0;
  border:0;
  background:transparent;
  align-items:start;
}
.columns[data-mode='date'] .card { background:var(--bg-raise); }
.columns[data-mode='date'] .col-head {
  background:var(--bg-app);
  justify-content:flex-start;
  grid-column:1 / -1;
  gap:10px;
  padding-bottom:6px;
}
@container workspace (max-width: 670px) {
  .columns[data-mode='status'] { flex-direction:column; align-items:stretch; }
  .columns[data-mode='status'] .column { flex:none; }
}
.reminder-tag { display:inline-flex; align-items:center; gap:3px; }
.column {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  background: var(--bg-raise);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.col-head {
  background:var(--bg-raise);
  position:sticky;
  top:0;
  z-index:1;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  padding-bottom: 8px;
}
.col-title {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}
.col-title[data-tone='amber'] {
  color: var(--amber-soft);
}
.col-title[data-tone='terra'] {
  color: var(--terra-soft);
}
.col-count {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--ink-3);
}
.col-empty {
  font-size: 12px;
  color: var(--ink-3);
  font-style: italic;
  padding: 4px 2px 8px;
}

/* 任务卡 */
.card {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  border: 1px solid var(--line-2);
  background: var(--bg-app);
  border-radius: var(--radius-s);
  padding: 9px 10px;
}
.card[data-status='done'] {
  border-color:var(--line);
}
.card:focus-within { border-color:var(--amber-border); }
.card[data-status='doing'] {
  border-color: var(--amber-border-weak);
}
.tick {
  flex: none;
  width: 20px;
  height: 20px;
  margin-top: 1px;
  border: 1.5px solid var(--line-hover);
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--btn-ok-text);
}
.tick:hover {
  border-color: var(--amber-dim);
}
.tick:disabled {
  opacity: 0.5;
  cursor: default;
}
.card[data-status='done'] .tick {
  background: var(--ok);
  border-color: var(--ok);
}
.card-main {
  flex: 1;
  min-width: 0;
}
.card-title {
  display:block;
  --paper-tint:var(--amber-wash);
  --paper-ink-2:var(--ink-2);
  --paper-accent-text:var(--amber-soft);
  overflow: hidden;
  scroll-margin-block: 46px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.45;
  word-break: break-word;
}
.card-title[data-done='true'] {
  text-decoration: line-through;
  text-decoration-color: var(--ink-3);
  color: var(--ink-2);
  font-weight: 500;
}
.card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px 10px;
  margin-top: 5px;
}
.card-meta > span {
  font-size: 11.5px;
  color: var(--ink-3);
}
.due {
  font-family: var(--mono);
}
.due[data-overdue='true'] {
  color: var(--terra-soft);
  font-weight: 600;
}
.prio[data-prio='high'] {
  color: var(--terra-soft);
  font-weight: 600;
}
.prio[data-prio='medium'] {
  color: var(--amber-dim);
}
.tag {
  max-width:100%;
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap;
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 0 7px;
}

/* 子任务清单（父任务带 subtasks 时才渲染；点击勾选切换完成态） */
.subs {
  list-style: none;
  margin: 7px 0 0;
  padding: 7px 0 0;
  border-top: 1px dashed var(--line);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.subs li {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.sub-tick {
  flex: none;
  width: 15px;
  height: 15px;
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
  font-size: 12px;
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
.sub-est {
  flex: none;
  font-size: 10.5px;
  color: var(--ink-3);
}
.del {
  flex: none;
  color: var(--ink-3);
  border-radius: var(--radius-s);
  padding: 3px;
}
.del:hover {
  color: var(--terra-soft);
}
</style>
