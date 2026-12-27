<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { getTask, updateTask, type Task } from '../../api/tasks'
import { getTaskEntries, type ScheduleEntry } from '../../api/schedule'
import { useLocalClock } from '../../stores/clock'
import { useFocusStore } from '../../stores/focus'
import { useScheduleStore } from '../../stores/schedule'
import { useTasksStore } from '../../stores/tasks'
import { planTime } from '../../utils/taskSchedule'
import { taskPeriodLabel } from '../../utils/taskRepeat'
import MarkdownContent from '../LazyMarkdown'
import AppIcon from '../AppIcon.vue'
import DetailDialog from './DetailDialog.vue'
import TaskPlanEditor from './TaskPlanEditor.vue'
import TaskEditForm from './TaskEditForm.vue'
import TaskSteps from './TaskSteps.vue'

const props = defineProps<{ taskId: number | null; occurrenceDate?: string | null }>()
const emit = defineEmits<{ close: []; scheduled: [entry: ScheduleEntry]; openSource: [] }>()
const schedule = useScheduleStore()
const tasks = useTasksStore()
const clock = useLocalClock()
const focus = useFocusStore()
const focusMinutes = ref(0)
const inboxId = ref<number | null>()
const task = ref<Task | null>(null)
const entries = ref<ScheduleEntry[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const actionError = ref('')
const entriesError = ref('')
const notice = ref('')
const mode = ref<'detail' | 'plan' | 'edit'>('detail')
const editingStep = ref(false)
const editEntry = ref<ScheduleEntry>()
const highlighted = ref('')
const steps = ref<InstanceType<typeof TaskSteps>>()
let revision = 0
const label = computed(() => mode.value === 'edit' ? '编辑任务' :
  mode.value === 'plan' ? (editEntry.value ? '调整排期' : '安排任务') : '任务详情')
const statusLabel = computed(() => ({ todo:'待办', doing:'进行中', done:'已完成' }[task.value?.status ?? 'todo']))
const recurrence = computed(() => task.value && taskPeriodLabel(task.value))
const later = ref<number[]>([])
const currentId = computed(() => later.value[later.value.length - 1] ?? props.taskId)
const successor = computed(() => task.value?.next_task_id ? tasks.items?.find(t => t.id === task.value?.next_task_id) : undefined)
watch(() => task.value?.next_task_id, id => {
  if (id && !successor.value && !tasks.loading) void tasks.load()
})
const busy = computed(() => saving.value || editingStep.value || focus.starting)
const occurrence = computed(() => later.value.length ? null : props.occurrenceDate)
const selectedDay = computed(() => occurrence.value || clock.today)
const availableDay = computed(() => {
  const start = task.value?.start_date?.slice(0, 10)
  return occurrence.value || (start && start > clock.today ? start : clock.today)
})
const primaryEntries = computed(() => entries.value.filter(e => e.date === highlighted.value || e.date >= clock.today))
const pastCount = computed(() => entries.value.length - primaryEntries.value.length)
const showHistory = ref(false)
const visibleEntries = computed(() => showHistory.value ? entries.value : primaryEntries.value)

function clearFeedback() {
  actionError.value = ''
  notice.value = ''
}
function detail(message = '') {
  mode.value = 'detail'
  notice.value = message
  editEntry.value = undefined
}
function editPlan(entry?: ScheduleEntry) {
  clearFeedback()
  editEntry.value = entry
  mode.value = 'plan'
}
function savedPlan(entry: ScheduleEntry) {
  entries.value = [...entries.value.filter(e => e.id !== entry.id), entry].sort((a,b) => a.date.localeCompare(b.date))
  highlighted.value = entry.date
  detail(`已安排到 ${entry.date} · ${planTime(entry)}`)
  emit('scheduled', entry)
}
function removedPlan(entry: ScheduleEntry) {
  entries.value = entries.value.filter(e => e.id !== entry.id)
  highlighted.value = selectedDay.value
  detail('已移除这次排期，任务仍然保留。')
}
async function load() {
  const id = currentId.value, token = ++revision
  task.value = null
  entries.value = []
  error.value = entriesError.value = ''
  saving.value = editingStep.value = showHistory.value = false
  highlighted.value = occurrence.value ?? ''
  clearFeedback()
  detail()
  if (id == null) return
  loading.value = true
  const [result, plans] = await Promise.allSettled([getTask(id), getTaskEntries(id)])
  if (token !== revision) return
  if (result.status === 'fulfilled') {
    task.value = result.value
    focusMinutes.value = result.value.focus_minutes
    inboxId.value = result.value.inbox_id
  }
  else error.value = result.reason instanceof Error ? result.reason.message : '任务详情加载失败'
  if (plans.status === 'fulfilled') entries.value = plans.value
  else entriesError.value = '没有读到排期，请重试。'
  loading.value = false
}

watch(() => props.taskId, () => { later.value = [] })
watch(currentId, load, { immediate: true })
onBeforeUnmount(() => { revision++ })

function taskSaved(updated: Task) {
  task.value = updated
  detail('任务已保存。')
}
async function beginFocus() {
  const current = task.value
  if (!current || busy.value || focus.isRunning) return
  clearFeedback()
  await focus.start('focus', current.title, current.id)
  if (currentId.value !== current.id) return
  if (focus.current?.task_id === current.id) emit('close')
  else actionError.value = focus.error || '计时没有开始，请重试。'
}
async function refreshTask(changeStatus: boolean) {
  if (!task.value || saving.value) return
  const id = task.value.id, token = revision
  const status = task.value.status === 'done' ? 'todo' : 'done'
  saving.value = true
  clearFeedback()
  try {
    const updated = changeStatus ? await updateTask(id, { status }) : await getTask(id)
    if (token === revision) {
      task.value = updated
      notice.value = changeStatus ? '任务状态已更新。' : ''
    }
  } catch (e) {
    if (token === revision) actionError.value = !changeStatus ? '子任务已保存，详情刷新失败。' :
      e instanceof Error ? e.message : '状态更新失败'
  } finally {
    if (token === revision) saving.value = false
    void Promise.all([schedule.refreshAll(), tasks.refreshAll()])
  }
}
function close() {
  if (mode.value !== 'detail') return detail()
  if (editingStep.value) return steps.value?.cancel()
  emit('close')
}
</script>

<template>
  <DetailDialog :open="taskId !== null" :label="label" @close="close">
    <button v-if="later.length && mode === 'detail'" class="action back" :disabled="busy" @click="later.pop()">返回上一期</button>
    <p v-if="loading" class="muted" role="status">正在加载任务…</p>
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button class="action" @click="load">重新加载</button></div>
    <template v-else-if="task">
      <TaskEditForm v-if="mode === 'edit'" :task="task" @cancel="detail()" @saved="taskSaved" />
      <template v-else-if="mode === 'plan'">
        <h2 class="plan-title" :title="task.title">{{ task.title }}</h2>
        <p v-if="task.due_date" class="deadline">截止 {{ task.due_date.slice(0,10) }} {{ task.due_time }}</p>
        <TaskPlanEditor :task="task" :entries="entries" :entry="editEntry" :target="{ date: availableDay }"
          @cancel="detail()" @saved="savedPlan" @removed="removedPlan" />
      </template>
      <template v-else>
        <h2>{{ task.title }}</h2>
        <div class="task-meta">
          <span class="status">{{ statusLabel }}</span>
          <span>{{ { high:'高',medium:'中',low:'低' }[task.priority] }}优先级</span>
          <span v-if="task.estimated_minutes">预计 {{ task.estimated_minutes }} 分钟</span>
          <span v-if="focusMinutes">已专注 {{ focusMinutes }} 分钟</span>
          <span v-for="tag in task.tags" :key="tag">{{ tag }}</span>
        </div>
        <dl v-if="task.start_date || task.due_date || recurrence || task.remind_offsets.length || inboxId" class="dates">
          <template v-if="task.start_date"><dt>开始</dt><dd>{{ task.start_date.slice(0,10) }}</dd></template>
          <template v-if="task.due_date"><dt>截止</dt><dd>{{ task.due_date.slice(0,10) }} {{ task.due_time }}</dd></template>
          <template v-if="recurrence"><dt>重复</dt><dd>{{ recurrence }}</dd></template>
          <template v-if="successor"><dt>下一期</dt><dd>{{ successor.due_date?.slice(0,10) }} {{ successor.due_time }}
            <button class="action" :disabled="busy" @click="later.push(successor.id)">查看下一期</button>
          </dd></template>
          <template v-else-if="task.next_task_id && !tasks.loading"><dt>下一期</dt><dd>{{ tasks.error || '已移至回收站' }}</dd></template>
          <template v-if="task.remind_offsets.length"><dt>提醒</dt><dd>{{ task.remind_offsets.map(n => n === 0 ? '截止时' : `提前 ${n} 分钟`).join('、') }}</dd></template>
          <template v-if="inboxId">
            <dt>来源</dt>
            <dd><RouterLink class="source-link" :to="'/inbox?item=' + inboxId" @click="emit('openSource')">查看收件箱原文</RouterLink></dd>
          </template>
        </dl>
        <div class="task-actions">
          <button class="action" data-initial-focus :disabled="busy" @click="clearFeedback(); mode = 'edit'">编辑任务</button>
          <button class="action" :disabled="busy" @click="refreshTask(true)">{{ task.status === 'done' ? '标记为待办' : '标记为完成' }}</button>
          <button v-if="!focus.isRunning && task.status !== 'done'" class="action" :disabled="busy" @click="beginFocus">
            <AppIcon name="timer" :size="14" />{{ focus.starting ? '正在开始…' : '开始专注' }}
          </button>
          <span v-else-if="focus.current?.task_id === task.id" class="focus-time">
            {{ focus.isPaused ? '计时已暂停' : '正在计时' }} · {{ focus.elapsedLabel }}
          </span>
        </div>
        <div v-if="actionError" role="alert" class="feedback">{{ actionError }} <button @click="load">重新加载</button></div>
        <p v-if="notice" role="status" class="feedback">{{ notice }}</p>
        <section class="task-section">
          <div class="section-head">
            <h3>全部排期 <span v-if="entries.length">{{ entries.length }} 次</span></h3>
            <button v-if="!entriesError" class="action primary" :disabled="busy" @click="editPlan()">
              <AppIcon name="plus" :size="14" />{{ entries.length ? '新增排期' : '安排时间' }}
            </button>
          </div>
          <p v-if="entriesError" role="alert">{{ entriesError }} <button @click="load">重新加载</button></p>
          <p v-else-if="!entries.length" class="muted">还没有排期。可以先选日期，稍后再定时间。</p>
          <ol v-else class="plans">
            <li v-for="item in visibleEntries" :key="item.id" :data-selected="item.date === (highlighted || selectedDay)">
              <div>
                <time>{{ item.date }}</time>
                <span>{{ planTime(item) }}</span>
                <p v-if="item.note">{{ item.note }}</p>
              </div>
              <button class="action" :aria-label="`调整 ${item.date} 排期`" :disabled="busy" @click="editPlan(item)">调整</button>
            </li>
          </ol>
          <button v-if="pastCount" class="show-history" :aria-expanded="showHistory" @click="showHistory = !showHistory">
            {{ showHistory ? '收起以往排期' : '查看以往 ' + pastCount + ' 次排期' }}
          </button>
        </section>
        <TaskSteps ref="steps" :task="task" :disabled="saving" @editing="active => { editingStep = active; clearFeedback() }" @changed="refreshTask(false)" />
        <section v-if="task.notes" class="task-section">
          <h3>详细说明</h3><MarkdownContent class="full-notes" :content="task.notes" />
        </section>
      </template>
    </template>
  </DetailDialog>
</template>

<style scoped>
h2 { font:600 24px/1.4 var(--serif); margin:0 0 12px; }
.plan-title { overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
.task-meta,.task-actions,.section-head { display:flex; gap:8px 12px; align-items:center; flex-wrap:wrap; }
.task-meta { font-size:12px; color:var(--paper-ink-3); }
.status { padding:3px 8px; background:var(--paper-tint); border:1px solid var(--paper-line); border-radius:7px; color:var(--paper-accent-text); }
.focus-time { font: 12px var(--mono); color:var(--paper-accent-text); }
.source-link { color:var(--paper-accent-text); text-underline-offset:3px; }
.dates { display:grid; grid-template-columns:44px 1fr; gap:6px; font-size:13px; margin:16px 0; }
dt,.muted,.deadline { color:var(--paper-ink-3); }
dd { margin:0; font-family:var(--mono); }
.task-actions { margin-top:14px; }
.back { margin-bottom:12px; }
.task-section { border-top:1px solid var(--paper-line); padding-top:12px; margin-top:16px; }
.section-head { justify-content:space-between; }
h3 { font-size:14px; font-weight:600; margin:0; }
h3 span { margin-left:8px; font:12px var(--mono); color:var(--paper-ink-3); }
.full-notes { font-size:14px; line-height:1.8; overflow-wrap:anywhere; }
.full-notes :deep(p) { margin:8px 0; }
.full-notes :deep(pre) { overflow:auto; }
.full-notes :deep(ul),.full-notes :deep(ol) { padding-left:24px; }
.plans { list-style:none; padding:0; margin:10px 0 0; }
.plans li { display:flex; gap:8px; justify-content:space-between; align-items:center; border-left:2px solid var(--paper-line); padding:7px 10px; margin:6px 0; font-size:13px; }
.plans li[data-selected='true'] { border-color:var(--paper-accent); background:var(--paper-tint); }
.plans li div { display:flex; flex:1; min-width:0; flex-wrap:wrap; gap:4px 12px; font-family:var(--mono); }
.plans p { flex-basis:100%; margin:0; font:13px/1.6 var(--sans); white-space:pre-wrap; }
.action { display:inline-flex; align-items:center; gap:5px; padding:7px 12px; border:1px solid var(--paper-line); border-radius:7px; color:var(--paper-ink-2); font-size:13px; background:var(--paper-hi); }
.action:hover { border-color:var(--paper-accent); color:var(--paper-accent-text); }
.primary { color:var(--paper-hi); background:var(--paper-accent-text); border-color:transparent; }
.primary:hover { background:var(--paper-ink-2); color:var(--paper-hi); }
button:disabled { opacity:.5; cursor:default; }
button:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:2px; }
.feedback,.deadline,.muted,[role=alert] { font-size:13px; line-height:1.6; margin:10px 0; }
.deadline { margin-bottom:18px; }
.feedback,.show-history,[role=alert] { color:var(--paper-accent-text); }
.show-history { font-size:12px; padding:8px 0; }
</style>
