<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { useTasksStore } from '../stores/tasks'
import { toIsoDate } from '../utils/date'
import type { Task, TaskPriority } from '../api/tasks'

const props = defineProps<{ open: boolean; today?: boolean }>()
const emit = defineEmits<{ created: [task: Task]; cancel: [] }>()
const tasks = useTasksStore()
const titleInput = ref<HTMLInputElement>()
const title = ref('')
const dueDate = ref('')
const dueTime = ref('')
const priority = ref<TaskPriority>('medium')
const submitting = ref(false)
const composing = ref(false)
watch(() => props.open, async open => {
  if (!open) return
  await nextTick()
  titleInput.value?.focus()
}, { immediate: true })
function reset() {
  title.value = dueDate.value = dueTime.value = ''
  priority.value = 'medium'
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
  submitting.value = true
  const date = props.today ? toIsoDate(new Date()) : dueDate.value
  const task = await tasks.create({
    title: name, due_date: date || null, due_time: date && dueTime.value ? dueTime.value : null,
    priority: priority.value,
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
    <input v-if="today || dueDate" v-model="dueTime" class="in date-in" type="time" title="截止时间（可选）"
      aria-label="截止时间" :disabled="submitting" />
    <select v-model="priority" class="in" aria-label="优先级" :disabled="submitting">
      <option value="high">高优先</option>
      <option value="medium">中优先</option>
      <option value="low">低优先</option>
    </select>
    <button data-tour="create-task" class="submit" type="submit" :disabled="!title.trim() || submitting">
      {{ submitting ? '创建中…' : '创建' }}
    </button>
    <button type="button" class="cancel" :disabled="submitting" @click="cancel">取消</button>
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
.submit {
  font-size: 13px; font-weight: 600; color: var(--btn-ok-text); background: var(--btn-ok-bg);
  border-radius: var(--radius-s); padding: 7px 14px; margin-left: auto;
}
.submit:disabled { background: var(--send-idle-bg); color: var(--send-idle-text); cursor: default; }
.cancel { padding: 6px; }
.cancel:hover { color: var(--ink); }
</style>
