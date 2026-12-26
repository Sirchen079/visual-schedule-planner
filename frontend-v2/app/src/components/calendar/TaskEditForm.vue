<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import type { Task, TaskUpdateInput } from '../../api/tasks'
import { updateTask } from '../../api/tasks'
import { useTasksStore } from '../../stores/tasks'
import { useScheduleStore } from '../../stores/schedule'
import ReminderFields from './ReminderFields.vue'
import { periodFields, taskPeriod, taskPeriodLabel, taskPeriods, type TaskPeriod } from '../../utils/taskRepeat'

const { task } = defineProps<{ task: Task }>()
const emit = defineEmits<{ cancel: []; saved: [task: Task] }>()
const tasks = useTasksStore()
const schedule = useScheduleStore()
const error = ref('')
const saving = ref(false)
const tagName = ref('')
const tagInput = ref<HTMLInputElement>()
const reminderFields = ref<InstanceType<typeof ReminderFields>>()
const initialPeriod = taskPeriod(task)
const period = ref<TaskPeriod>(initialPeriod)
const form = reactive({
  title: task.title, notes: task.notes, status: task.status, priority: task.priority,
  start_date: task.start_date?.slice(0, 10) ?? '', due_date: task.due_date?.slice(0, 10) ?? '',
  due_time: task.due_time ?? '', estimated_minutes: task.estimated_minutes ?? '' as number | '',
  offsets: [...task.remind_offsets], tags: [...task.tags],
})
function addTag() {
  const name = tagName.value.trim()
  if (name && !form.tags.includes(name)) form.tags.push(name)
  tagName.value = ''
  tagInput.value?.focus()
}
const offsets = computed(() => form.due_date ? form.offsets : [])
const remindersChanged = computed(() => offsets.value.join(',') !== task.remind_offsets.join(','))
const needsTime = computed(() => offsets.value.length > 0 && (remindersChanged.value || !!task.due_time ||
  form.due_date !== task.due_date?.slice(0, 10)))

async function save() {
  if (saving.value || !form.title.trim() || reminderFields.value?.commitPending() === false) return
  const patch: TaskUpdateInput = {}
  if (form.title.trim() !== task.title) patch.title = form.title.trim()
  if (form.notes !== task.notes) patch.notes = form.notes
  if (tagName.value.trim()) addTag()
  if (form.tags.length !== task.tags.length || form.tags.some((tag, i) => tag !== task.tags[i])) {
    patch.tag_names = form.tags
  }
  if (form.priority !== task.priority) patch.priority = form.priority
  if (form.status !== task.status) patch.status = form.status
  const selection = form.due_date ? period.value : task.due_date ? 'none' : initialPeriod
  if (!task.next_task_id && selection !== initialPeriod) {
    Object.assign(patch, periodFields(selection))
    if (task.recur_rrule) patch.recur_rrule = null
  }
  const minutes = form.estimated_minutes === '' ? null : Number(form.estimated_minutes)
  if (minutes !== task.estimated_minutes) patch.estimated_minutes = minutes
  for (const key of ['start_date', 'due_date'] as const) {
    if (form[key] !== (task[key]?.slice(0, 10) ?? '')) patch[key] = form[key] ? form[key] + 'T00:00:00' : null
  }
  const time = (form.due_date && form.due_time) || null
  // 旧记录可能将时间写在原 due_date 内。改日期时一并提交界面上保留的时刻。
  if (time !== task.due_time || (patch.due_date && time)) patch.due_time = time
  if (remindersChanged.value) patch.remind_offsets = offsets.value
  if (!Object.keys(patch).length) return emit('cancel')
  saving.value = true
  error.value = ''
  try {
    const saved = await updateTask(task.id, patch)
    emit('saved', saved)
    void Promise.all([tasks.refreshAll(), schedule.refreshAll()])
  } catch (e) {
    error.value = e instanceof Error ? e.message : '修改未保存，请重试。'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <form class="task-form" @submit.prevent="save" @keydown.esc.stop.prevent="!saving && emit('cancel')">
    <fieldset :disabled="saving">
      <label>任务标题<input v-model="form.title" data-initial-focus required maxlength="200" /></label>
      <div class="fields">
        <label>状态<select v-model="form.status">
          <option value="todo">待办</option><option value="doing">进行中</option><option value="done">已完成</option>
        </select></label>
        <label>优先级<select v-model="form.priority">
          <option value="high">高</option><option value="medium">中</option><option value="low">低</option>
        </select></label>
        <label>开始日期<input v-model="form.start_date" type="date" /></label>
        <label>预计分钟<input v-model="form.estimated_minutes" type="number" min="0" step="1" /></label>
        <label>截止日期<input v-model="form.due_date" type="date" /></label>
        <label v-if="form.due_date">截止时间<input v-model="form.due_time" type="time" :required="needsTime" /></label>
      </div>
      <p v-if="!form.due_date && task.due_date && (task.due_time || task.remind_offsets.length)" class="hint">
        清除截止日期会同时清除截止时间和提醒，保留已安排的时段。
      </p>
      <p v-if="task.next_task_id" class="hint">下一期已生成。这里的修改只影响这一次，请在下一期任务中调整重复设置。</p>
      <template v-else-if="form.due_date">
        <label>重复<select v-model="period" aria-label="任务重复">
          <option v-if="initialPeriod === 'custom'" value="custom">保留原规则 · {{ taskPeriodLabel(task) }}</option>
          <option v-for="(label, key) in taskPeriods" :key="key" :value="key">{{ label }}</option>
        </select></label>
        <p v-if="period !== 'none'" class="hint">完成时按截止日期生成下一期，保留提醒和标签，子任务全部重置为未完成。{{ period === 'monthly' ? '当月没有对应日期时，改用月末。' : '' }}</p>
      </template>
      <p v-else-if="task.due_date && initialPeriod !== 'none'" class="hint">清除截止日期也会取消重复。</p>
      <details v-if="form.due_date" class="reminders" :open="!!task.remind_offsets.length">
        <summary>截止提醒 <span>{{ offsets.length ? '已选 ' + offsets.length + ' 项' : '未开启' }}</span></summary>
        <p v-if="!form.due_time" class="hint">设置新提醒时，请填写截止时间。</p>
        <ReminderFields v-if="form.due_time || offsets.length" ref="reminderFields" v-model:offsets="form.offsets" task />
      </details>
      <div class="tags">
        <div class="tag-row">
          <label>标签<input ref="tagInput" v-model="tagName" aria-label="添加标签" maxlength="50"
            placeholder="输入标签，按回车添加" @keydown.enter.prevent="!$event.isComposing && addTag()" /></label>
          <button type="button" aria-label="添加标签" :disabled="!tagName.trim()" @click="addTag">添加</button>
        </div>
        <div v-if="form.tags.length" class="chips">
          <button v-for="(tag, index) in form.tags" :key="tag" type="button" :aria-label="'移除标签 ' + tag"
            @click="form.tags.splice(index, 1)">{{ tag }} <span aria-hidden="true">×</span></button>
        </div>
      </div>
      <label>详细说明<textarea v-model="form.notes" rows="4" /></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('cancel')">取消</button>
        <button type="submit" class="primary" :disabled="!form.title.trim()">{{ saving ? '保存中…' : '保存修改' }}</button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
fieldset { border:0; padding:0; margin:0; min-width:0; display:grid; gap:14px; }
label { display:grid; gap:6px; font-size:12px; min-width:0; }
input,textarea,select { width:100%; min-width:0; border:1px solid var(--paper-line); border-radius:7px; padding:8px 10px; background:var(--paper-hi); color:var(--paper-ink); font:13px/1.5 var(--sans); }
input[type=date],input[type=time],input[type=number] { font-family:var(--mono); }
textarea { resize:vertical; }
.tag-row { display:flex; align-items:end; gap:8px; }
.tag-row label { flex:1; }
.tag-row button { min-height:38px; }
.chips { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
.chips button { max-width:100%; padding:4px 9px; background:var(--paper-tint); font-size:12px; overflow-wrap:anywhere; }
.chips span { color:var(--paper-accent-text); margin-left:3px; }
.fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
.reminders { border-block:1px solid var(--paper-line); padding:10px 0; }
summary { cursor:pointer; font-size:13px; font-weight:600; }
summary span { font-weight:400; color:var(--paper-ink-3); margin-left:10px; }
.actions { display:flex; gap:10px; justify-content:flex-end; position:sticky; bottom:0; background:var(--paper-bg); padding-block:10px; margin-block:-6px -10px; border-top:1px solid var(--paper-line); }
button { border-radius:7px; font-size:13px; padding:8px 15px; color:var(--paper-ink-2); border:1px solid var(--paper-line); }
button:hover { background:var(--paper-tint); }
.primary { color:var(--paper-hi); background:var(--paper-accent-text); border-color:transparent; }
.primary:hover { background:var(--paper-ink-2); }
button:disabled { opacity:.6; }
:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:2px; }
p { color:var(--paper-accent-text); font-size:12px; line-height:1.6; margin:8px 0 0; }
@media(max-width:440px) { .fields { grid-template-columns:1fr; } }
</style>
