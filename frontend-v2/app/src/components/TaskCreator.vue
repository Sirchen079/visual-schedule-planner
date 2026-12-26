<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { useTasksStore } from '../stores/tasks'
import { toIsoDate } from '../utils/date'
import { periodFields, taskPeriods, type TaskPeriod } from '../utils/taskRepeat'
import type { Task, TaskPriority } from '../api/tasks'
import ReminderFields from './calendar/ReminderFields.vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ open: boolean; today?: boolean }>()
const emit = defineEmits<{ created: [task: Task]; cancel: [] }>()
const tasks = useTasksStore()
const titleInput = ref<HTMLInputElement>()
const title = ref('')
const dueDate = ref('')
const dueTime = ref('')
const offsets = ref<number[]>([])
const reminders = ref(false)
const reminderFields = ref<InstanceType<typeof ReminderFields>>()
const priority = ref<TaskPriority>('medium')
const period = ref<TaskPeriod>('none')
const submitting = ref(false)
const composing = ref(false)
watch(() => props.open, async open => {
  if (!open) return
  await nextTick()
  titleInput.value?.focus()
}, { immediate: true })
function reset() {
  title.value = dueDate.value = dueTime.value = ''
  offsets.value = []
  reminders.value = false
  priority.value = 'medium'
  period.value = 'none'
  composing.value = false
}
function cancel() {
  if (submitting.value || composing.value) return
  reset()
  emit('cancel')
}

async function submit() {
  const name = title.value.trim()
  if (!name || submitting.value || composing.value) return
  if (reminderFields.value?.commitPending() === false) {
    reminders.value = true
    return
  }
  submitting.value = true
  const date = props.today ? toIsoDate(new Date()) : dueDate.value
  const task = await tasks.create({
    title: name, due_date: date || null, due_time: date && dueTime.value ? dueTime.value : null,
    priority: priority.value,
    ...(date && period.value !== 'none' ? periodFields(period.value) : {}),
    ...(date && dueTime.value && offsets.value.length ? { remind_offsets: offsets.value } : {}),
  })
  submitting.value = false
  if (task) {
    reset()
    emit('created', task)
  }
}
</script>

<template>
  <form v-if="open" class="creator" :class="{ today }" @submit.prevent="submit" @keydown.esc.stop="cancel">
    <input ref="titleInput" v-model="title" data-tour="task-title" class="in title-in" maxlength="200"
      :disabled="submitting" placeholder="任务标题（必填）" aria-label="任务标题"
      @compositionstart="composing = true" @compositionend="composing = false" />
    <span v-if="today" class="due-tag">今天截止</span>
    <input v-else v-model="dueDate" class="in date-in" type="date" aria-label="截止日期" :disabled="submitting" />
    <input v-if="today || dueDate" v-model="dueTime" class="in date-in" type="time" :required="!!offsets.length" title="截止时间（可选）"
      aria-label="截止时间" :disabled="submitting" />
    <select v-model="priority" class="in" aria-label="优先级" :disabled="submitting">
      <option value="high">高优先</option>
      <option value="medium">中优先</option>
      <option value="low">低优先</option>
    </select>
    <select v-if="today || dueDate" v-model="period" class="in" aria-label="任务重复"
      title="完成这次任务后，按截止日期生成下一期" :disabled="submitting">
      <option v-for="(label, key) in taskPeriods" :key="key" :value="key">{{ label }}</option>
    </select>
    <button v-if="today || dueDate" type="button" class="remind" :aria-expanded="reminders"
      :disabled="submitting" @click="reminders = !reminders">
      <AppIcon name="bell" :size="14" />{{ offsets.length ? offsets.length + ' 个提醒' : '提醒' }}
    </button>
    <button data-tour="create-task" class="submit" type="submit" :disabled="!title.trim() || submitting">
      {{ submitting ? '创建中…' : '创建' }}
    </button>
    <button type="button" class="cancel" :disabled="submitting" @click="cancel">取消</button>
    <p v-if="(today || dueDate) && period !== 'none'" class="repeat-info">完成这次任务后，按截止日期生成下一期。{{ period === 'monthly' ? '当月没有对应日期时，改用月末。' : '' }}</p>
    <div v-if="today || dueDate" v-show="reminders" class="remind-editor">
      <span v-if="!dueTime">{{ offsets.length ? '请补上截止时间，或关闭提醒。' : '先填写截止时间，再选择提醒。' }}</span>
      <ReminderFields v-if="dueTime || offsets.length" ref="reminderFields" v-model:offsets="offsets" task :disabled="submitting" />
    </div>
  </form>
</template>

<style scoped>
.creator {
  display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 10px;
  border: 1px solid var(--line-2); background: var(--bg-raise); border-radius: var(--radius-m);
}
.in {
  min-width: 0; height: 34px; font: 13px var(--sans); color: var(--ink);
  background: var(--bg-sink); border: 1px solid var(--line-2); border-radius: var(--radius-s);
  padding: 5px 8px; box-shadow: var(--shadow-input);
}
.in::placeholder { color: var(--ink-faint); }
.in:focus { outline: 2px solid var(--amber-border); outline-offset: 1px; }
.title-in { flex: 1 1 158px; }
.today .title-in { flex-basis: 100%; }
.date-in { font-family: var(--mono); font-size: 12px; }
.due-tag, .cancel { font-size: 12px; color: var(--ink-2); }
.remind { display:flex; align-items:center; gap:5px; padding:7px; color:var(--ink-2); border:1px solid var(--line-2); border-radius:var(--radius-s); font-size:12px; }
.remind:hover,.remind[aria-expanded=true] { color:var(--amber-soft); border-color:var(--amber-border); }
.remind-editor { flex:1 0 100%; min-width:0; border-top:1px solid var(--line); font-size:12px; line-height:1.6; color:var(--ink-2); }
.remind-editor > span { display:block; padding-top:10px; }
.repeat-info { margin:0; flex-basis:100%; font-size:12px; line-height:1.5; color:var(--ink-2); }
.submit {
  font-size: 13px; font-weight: 600; color: var(--btn-ok-text); background: var(--btn-ok-bg);
  border-radius: var(--radius-s); padding: 7px 14px; margin-left: auto;
}
.submit:disabled { background: var(--send-idle-bg); color: var(--send-idle-text); cursor: default; }
.cancel { padding: 6px; }
.cancel:hover { color: var(--ink); }
</style>
