<script setup lang="ts">
import { computed, ref } from 'vue'
import ReminderFields from './calendar/ReminderFields.vue'
import type { InboxProposal } from '../api/inbox'
import { currencies } from '../api/ledger'
import { dueClock, taskRule } from '../utils/inbox'
import { periodFields, taskPeriod, taskPeriodLabel, taskPeriods, type TaskPeriod } from '../utils/taskRepeat'
import { makeRepeat, readRepeat, repeatRuleText, type RepeatMode } from '../utils/recurrence'

const proposal = defineModel<InboxProposal>({ required: true })
const reminderFields = ref<InstanceType<typeof ReminderFields>>()
const task = computed(() => proposal.value.kind === 'task' ? proposal.value.data : null)
const event = computed(() => proposal.value.kind === 'event' ? proposal.value.data : null)
const clock = computed(() => task.value ? dueClock(task.value) : '')
function setDate(field: 'start_date' | 'due_date', value: string) {
  if (!task.value) return
  if (field === 'due_date') task.value.due_time = clock.value || null
  task.value[field] = value ? value + 'T00:00:00' : null
}
function setClock(value: string) {
  if (!task.value) return
  if (task.value.due_date) task.value.due_date = task.value.due_date.slice(0, 10) + 'T00:00:00'
  task.value.due_time = value || null
}

const originalTask = task.value && taskRule(task.value)
const period = ref<TaskPeriod>(originalTask ? taskPeriod(originalTask) : 'none')
function setTaskPeriod(value: TaskPeriod) {
  if (!task.value) return
  period.value = value
  Object.assign(task.value, value === 'custom' ? originalTask : { ...periodFields(value), recur_rrule: null })
}
const originalEvent = { recur_rrule: event.value?.recur_rrule, repeat_note: event.value?.repeat_note }
const simple = readRepeat(originalEvent.recur_rrule, originalEvent.repeat_note)
const repeat = ref<RepeatMode | 'custom'>(simple?.mode ?? 'custom')
const count = ref<number | ''>(simple?.count ?? '')
function setRepeat() {
  if (!event.value) return
  Object.assign(event.value, repeat.value === 'custom' ? originalEvent
    : { recur_rrule: makeRepeat(repeat.value, count.value), repeat_note: null })
}

const tags = ref(task.value?.tag_names?.join('，') ?? '')
let initialTags = tags.value
function commitPending() {
  if (reminderFields.value?.commitPending() === false) return false
  if (task.value && tags.value !== initialTags) {
    task.value.tag_names = [...new Set(tags.value.split(/[,，]/).map(s => s.trim()).filter(Boolean))]
    initialTags = tags.value
  }
  return true
}
defineExpose({ commitPending })
</script>
<template>
  <div class="draft-fields">
    <template v-if="task">
      <label class="wide">待办名称<input v-model="task.title" required maxlength="200"></label>
      <label>截止日期<input type="date" :value="task.due_date?.slice(0, 10)" :required="!!clock"
        @input="setDate('due_date', ($event.target as HTMLInputElement).value)"></label>
      <label>截止时间<input type="time" :value="clock" @input="setClock(($event.target as HTMLInputElement).value)"></label>
      <label>优先级<select v-model="task.priority"><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></label>
      <label>预计用时（分钟）<input type="number" min="1" :value="task.estimated_minutes" @input="task.estimated_minutes = Number(($event.target as HTMLInputElement).value) || null"></label>
      <label>开始日期<input type="date" :value="task.start_date?.slice(0, 10)" @input="setDate('start_date', ($event.target as HTMLInputElement).value)"></label>
      <label>重复<select :value="period" @change="setTaskPeriod(($event.target as HTMLSelectElement).value as TaskPeriod)">
        <option v-if="originalTask && taskPeriod(originalTask) === 'custom'" value="custom">{{ taskPeriodLabel(originalTask) }}</option>
        <option v-for="(name, key) in taskPeriods" :key="key" :value="key">{{ name }}</option>
      </select></label>
      <p v-if="!task.due_date && (period !== 'none' || task.remind_offsets?.length)" class="wide hint">待办提醒和重复安排需要截止日期。可以先保存候选，补齐后再落实。</p>
      <details class="wide" :open="!!task.remind_offsets?.length">
        <summary>截止提醒 · {{ task.remind_offsets?.length ? '已选 ' + task.remind_offsets.length + ' 项' : '未开启' }}</summary>
        <p v-if="!clock" class="hint">{{ task.remind_offsets?.length ? '当前按截止日 00:00 提醒。' : '请先填写截止时间。' }}</p>
        <ReminderFields v-if="clock || task.remind_offsets?.length" ref="reminderFields" v-model:offsets="task.remind_offsets" task />
      </details>
      <label class="wide">标签<input v-model="tags" placeholder="用逗号分隔多个标签"></label>
    </template>
    <template v-else-if="event">
      <label class="wide">日程名称<input v-model="event.title" required maxlength="200"></label>
      <label>日期<input type="date" v-model="event.date" required></label>
      <label>地点<input v-model="event.location" placeholder="可留空"></label>
      <label>开始时间<input type="time" :required="!!event.end_time" :value="event.start_time ?? ''"
        @input="event.start_time = ($event.target as HTMLInputElement).value || null"></label>
      <label>结束时间<input type="time" :required="!!event.start_time" :value="event.end_time ?? ''"
        @input="event.end_time = ($event.target as HTMLInputElement).value || null"></label>
      <p class="wide hint">起止时间都留空表示全天。跨天事项请分日整理。</p>
      <label>重复<select v-model="repeat" @change="setRepeat">
        <option v-if="!simple" value="custom">{{ repeatRuleText(originalEvent.repeat_note, originalEvent.recur_rrule) }}</option>
        <option value="none">不重复</option><option value="daily">每天</option><option value="weekly">每周</option>
        <option value="biweekly">每两周</option><option value="monthly">每月同日</option><option value="yearly">每年同日</option>
      </select></label>
      <label v-if="repeat !== 'none' && repeat !== 'custom'">总次数（含首次）<input v-model.number="count" type="number" min="1" step="1" placeholder="不限次数" @input="setRepeat"></label>
      <label>类别<select v-model="event.category">
        <option value="general">通用</option><option value="meeting">会议</option><option value="work">工作</option>
        <option value="course">课程</option><option value="exam">考试</option><option value="personal">个人</option>
        <option v-if="event.category && !['general','meeting','work','course','exam','personal'].includes(event.category)" :value="event.category">{{ event.category }}</option>
      </select></label>
      <ReminderFields ref="reminderFields" class="wide" v-model:offsets="event.remind_offsets" v-model:reminder-time="event.reminder_time" :start-time="event.start_time" />
    </template>
    <template v-else-if="proposal.kind === 'ledger'">
      <label>收支<select v-model="proposal.data.direction"><option value="expense">支出</option><option value="income">收入</option></select></label>
      <label>记账日期<input type="date" v-model="proposal.data.day" required></label>
      <label>金额<input v-model="proposal.data.amount" inputmode="decimal" required placeholder="实际金额"></label>
      <label>币种<select v-model="proposal.data.currency"><option v-for="c in currencies" :key="c">{{ c }}</option></select></label>
      <label>分类<input v-model="proposal.data.category" maxlength="50" required></label>
      <label>账户<input v-model="proposal.data.account" maxlength="80" required></label>
      <label class="wide">商户 / 对方<input v-model="proposal.data.payee" maxlength="200"></label>
    </template>
    <label class="wide">备注<textarea v-model="proposal.data.notes" rows="2" maxlength="10000"></textarea></label>
  </div>
</template>
<style scoped>
.draft-fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
.wide { grid-column:1 / -1; }
label { display:flex; flex-direction:column; gap:6px; min-width:0; font-size:13px; color:var(--ink-2); }
input,select,textarea { width:100%; min-width:0; padding:9px; font:inherit; color:var(--ink); background:var(--bg-app); border:1px solid var(--line-2); border-radius:7px; }
input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.hint { margin:0; font-size:12px; color:var(--ink-2); line-height:1.65; }
summary { padding:5px 0; color:var(--ink-2); font-size:13px; cursor:pointer; }
@media(max-width:440px) { .draft-fields { grid-template-columns:1fr; } }
</style>
