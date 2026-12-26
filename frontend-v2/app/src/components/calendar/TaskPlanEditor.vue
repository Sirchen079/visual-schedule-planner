<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import {
  createScheduledTask, createTaskEntry, deleteTaskEntry, getAgenda, getFreeSlots, updateTaskEntry,
  type EventOccurrence, type FreeSlot, type ScheduleEntry, type ScheduleEntryUpdate,
} from '../../api/schedule'
import type { Task } from '../../api/tasks'
import { useLocalClock } from '../../stores/clock'
import { useScheduleStore } from '../../stores/schedule'
import { useTasksStore } from '../../stores/tasks'
import { addDays } from '../../utils/date'
import { occurrenceKey } from '../../utils/eventPlacement'
import { remainingSlots } from '../../utils/today'
import {
  fitSlot, nextPlanDate, overlapping, planDuration, planTime, planTimingNote, slotOptions,
  type PlanDraft, type PlanTarget,
} from '../../utils/taskSchedule'

const props = defineProps<{
  task?: Task
  initialTitle?: string
  entries: ScheduleEntry[]
  target: PlanTarget
  entry?: ScheduleEntry
}>()
const emit = defineEmits<{ cancel: []; saved: [entry: ScheduleEntry, title: string]; removed: [entry: ScheduleEntry] }>()
const clock = useLocalClock()
const schedule = useScheduleStore()
const tasks = useTasksStore()
const { entry, target } = props
const title = ref(props.initialTitle ?? '')
const saving = ref(false)
const removing = ref(false)
const removeButton = ref<HTMLButtonElement>()
const error = ref('')
const estimate = props.task?.estimated_minutes
const originalDuration = planDuration(entry?.start_time, entry?.end_time)
const span = originalDuration ?? (estimate && estimate > 0 ? estimate : 30)
const initialDay = entry?.date ?? nextPlanDate(target.date, props.entries)
const initialSlot = target.slot && initialDay === target.date ? fitSlot(target.slot, span) : null
const draft = reactive<PlanDraft>({
  date: initialDay,
  start_time: initialSlot?.start_time ?? entry?.start_time ?? '',
  end_time: initialSlot?.end_time ?? entry?.end_time ?? '',
  note: entry?.note ?? '',
})
const tomorrow = computed(() => addDays(clock.today, 1))
const length = computed(() => planDuration(draft.start_time, draft.end_time))
const duplicate = computed(() => props.entries.find(other => other.id !== entry?.id && other.date === draft.date))
const invalid = computed(() => {
  if (!draft.date) return '请先选择日期。'
  if (duplicate.value) return '当天已有排期（' + planTime(duplicate.value) + '）。请选择其他日期。'
  if (draft.start_time && draft.end_time && !length.value) return '结束时间须晚于开始时间。'
  return ''
})
const timingNote = computed(() => props.task && draft.date && !invalid.value ? planTimingNote(props.task, draft) : '')
const slots = ref<FreeSlot[]>([])
const agenda = ref<EventOccurrence[]>([])
const loading = ref(false)
const lookupFailed = ref(false)
const retry = ref(0)
const free = computed(() => draft.date < clock.today ? [] :
  remainingSlots(slots.value, draft.date === clock.today ? clock.minutes : 0, 1))
const options = computed(() => slotOptions(free.value, span,
  props.task?.due_date?.slice(0, 10) === draft.date ? props.task.due_time : null))
const overlaps = computed(() => overlapping(agenda.value, draft, entry?.id))
const changes = computed(() => {
  const result: ScheduleEntryUpdate = {}
  if (draft.date !== entry?.date) result.date = draft.date
  if (draft.start_time !== (entry?.start_time ?? '')) result.start_time = draft.start_time || null
  if (draft.end_time !== (entry?.end_time ?? '')) result.end_time = draft.end_time || null
  if (draft.note !== entry?.note) result.note = draft.note
  return result
})

watch([() => draft.date, retry], async ([date], _, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  slots.value = []
  agenda.value = []
  error.value = ''
  lookupFailed.value = false
  loading.value = !!date
  if (!date) return
  try {
    const [available, items] = await Promise.all([getFreeSlots(date, 1, entry?.id), getAgenda(date, date)])
    if (!active) return
    slots.value = available
    agenda.value = items
  } catch {
    if (active) lookupFailed.value = true
  } finally {
    if (active) loading.value = false
  }
}, { immediate: true })

async function cancel() {
  if (saving.value) return
  if (removing.value) {
    removing.value = false
    await nextTick()
    removeButton.value?.focus()
  } else emit('cancel')
}

const canSave = computed(() => (props.task || title.value.trim()) && !invalid.value &&
  !(loading.value && length.value) && Object.keys(changes.value).length > 0)

async function submit() {
  if (saving.value || removing.value || !canSave.value) return
  saving.value = true
  error.value = ''
  try {
    const plan = { date: draft.date, note: draft.note, start_time: draft.start_time || null, end_time: draft.end_time || null }
    const name = props.task?.title ?? title.value.trim()
    let saved: ScheduleEntry
    if (entry) saved = await updateTaskEntry(entry.id, changes.value)
    else if (props.task) saved = await createTaskEntry({ ...plan, task_id:props.task.id })
    else saved = await createScheduledTask({ ...plan, title:name })
    emit('saved', saved, name)
    void refreshViews()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '排期保存失败，请重试。'
  } finally {
    saving.value = false
  }
}
async function remove() {
  if (saving.value || !entry) return
  saving.value = true
  error.value = ''
  try {
    await deleteTaskEntry(entry.id)
    emit('removed', entry)
    void refreshViews()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '移除失败，请重试。'
  } finally {
    saving.value = false
  }
}
async function confirmRemove() {
  removing.value = true
  error.value = ''
  await nextTick()
  keepButton.value?.focus()
}
const keepButton = ref<HTMLButtonElement>()
async function refreshViews() {
  const requests = [schedule.refreshAll()]
  if (!props.task) requests.push(tasks.refreshAll())
  else if (tasks.range || tasks.loadingRange) requests.push(tasks.loadRange())
  await Promise.all(requests)
}
</script>

<template>
  <form class="plan-editor" @submit.prevent="submit" @keydown.esc.stop.prevent="cancel">
    <fieldset v-show="!removing" :disabled="saving">
      <label v-if="!task">任务标题
        <input v-model="title" class="title-input" data-initial-focus type="text" maxlength="200" required placeholder="写下要做的事" />
      </label>
      <div class="plan-date">
        <label>排期日期<input v-model="draft.date" :data-initial-focus="task ? '' : null" type="date" required max="9999-12-31" /></label>
        <button type="button" :aria-pressed="draft.date === clock.today" @click="draft.date = clock.today">今天</button>
        <button type="button" :aria-pressed="draft.date === tomorrow" @click="draft.date = tomorrow">明天</button>
      </div>
      <div class="plan-time">
        <label>开始时间<input v-model="draft.start_time" type="time" /></label>
        <label>结束时间<input v-model="draft.end_time" type="time" /></label>
        <button type="button" :disabled="!draft.start_time && !draft.end_time" @click="draft.start_time = draft.end_time = ''">只定日期</button>
      </div>
      <div v-if="draft.date && !duplicate && draft.date >= clock.today" class="recommend">
        <p v-if="loading" role="status">正在查找空档…</p>
        <p v-else-if="lookupFailed" role="status">未能读取空档和冲突，可手动填写。<button type="button" @click="retry++">重试</button></p>
        <template v-else-if="options.choices.length">
          <p v-if="options.late" class="warning">截止前没有空档，以下时段均晚于 {{ task?.due_time }}。</p>
          <div class="recommend-label">
            <span v-if="options.single">空闲 {{ options.single.start }}–{{ options.single.end }}</span>
            <span v-else>{{ options.short ? '较短空档' : '可用空档' }}</span>
            <span>{{ options.short ? '不足 ' + span + ' 分钟，点选填满空档' : '点选填入 ' + span + ' 分钟' }}</span>
          </div>
          <div class="slot-options">
            <button v-for="{ start_time, end_time, slot } in options.choices" :key="start_time" type="button"
              :aria-pressed="draft.start_time === start_time && draft.end_time === end_time"
              :title="`空闲 ${slot.start}–${slot.end}，共 ${slot.minutes} 分钟`"
              @click="draft.start_time = start_time; draft.end_time = end_time">{{ start_time }}–{{ end_time }}</button>
          </div>
        </template>
        <p v-else>工作时段内没有可用空档。可以只定日期，或手动填写时间。</p>
      </div>
      <label>排期备注<textarea v-model="draft.note" rows="2" placeholder="选填，仅用于这次排期" /></label>
      <div class="plan-actions">
        <div class="messages" aria-live="polite">
          <p v-if="error" role="alert" class="warning">{{ error }}</p>
          <p v-if="invalid" class="warning">{{ invalid }}</p>
          <p v-if="timingNote" class="warning">{{ timingNote }}</p>
          <p v-for="item in overlaps" :key="occurrenceKey(item)" class="warning">{{ planTime(item) }} 与「{{ item.title }}」重叠。</p>
          <p v-if="!invalid && !timingNote && !overlaps.length && !error">
            <template v-if="length">本次 {{ length }} 分钟<span v-if="estimate && estimate !== length"> · 任务预计 {{ estimate }} 分钟</span></template>
            <template v-else-if="!draft.start_time && !draft.end_time">仅安排日期，不占用具体时段。</template>
            <template v-else>补齐起止时间后，可检查时间冲突。</template>
          </p>
        </div>
        <div class="buttons">
          <button v-if="entry" ref="removeButton" type="button" class="remove" @click="confirmRemove">移除排期</button>
          <button type="button" @click="cancel">取消</button>
          <button type="submit" class="primary" :disabled="!canSave">
            {{ saving ? '保存中…' : overlaps.length ? '仍然保存' : task ? '保存排期' : '创建并安排' }}
          </button>
        </div>
      </div>
    </fieldset>
    <div v-if="removing && entry" role="alert">
      <p>移除 {{ entry.date }} {{ planTime(entry) }} 的排期？</p>
      <p>保留任务、截止日期和其他排期。</p>
      <div class="buttons">
        <button ref="keepButton" type="button" :disabled="saving" @click="cancel">保留排期</button>
        <button type="button" class="primary" :disabled="saving" @click="remove">{{ saving ? '移除中…' : '确认移除' }}</button>
      </div>
    </div>
    <p v-if="removing && error" role="alert" class="warning">{{ error }}</p>
  </form>
</template>

<style scoped>
.plan-editor { color:var(--paper-ink-2); font-size:13px; line-height:1.6; }
fieldset { display:grid; gap:14px; border:0; margin:0; padding:0; min-width:0; }
label { min-width:0; display:flex; flex-direction:column; gap:5px; }
input,button,textarea { min-width:0; height:36px; border:1px solid var(--paper-line); border-radius:7px; background:var(--paper-hi); color:var(--paper-ink); }
input { width:100%; padding:6px 9px; font:13px var(--mono); }
.title-input { font:14px var(--sans); }
textarea { font:inherit; padding:6px 9px; height:auto; resize:vertical; }
textarea::placeholder { color:var(--paper-ink-3); }
button { padding:0 12px; font-size:12px; white-space:nowrap; }
button[aria-pressed=true],button:hover:not(:disabled) { border-color:var(--paper-accent); color:var(--paper-accent-text); background:var(--paper-tint); }
button:focus-visible,input:focus-visible,textarea:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:2px; }
button:disabled { opacity:.55; cursor:default; }
.plan-date,.plan-time { display:flex; align-items:flex-end; gap:8px; }
.plan-date label,.plan-time label { flex:1 1 0; }
.recommend { background:var(--paper-tint); border-radius:10px; padding:12px; }
.recommend-label { display:flex; flex-wrap:wrap; align-items:baseline; gap:2px 12px; margin-bottom:8px; }
.recommend-label span:first-child { font-weight:600; }
.recommend-label span:last-child,.messages,.recommend p { color:var(--paper-ink-3); font-size:12px; }
.slot-options { display:flex; flex-wrap:wrap; gap:6px; max-height:122px; overflow:auto; padding:3px; margin:-3px; }
.slot-options button { font:12px var(--mono); height:32px; padding:0 9px; }
.slot-options button[aria-pressed=true] { background:var(--paper-hi); box-shadow:inset 0 0 0 1px var(--paper-accent); }
p { margin:0; overflow-wrap:anywhere; }
.warning { color:var(--paper-accent-text); font-weight:500; }
.messages { max-height:min(15dvh,94px); overflow:auto; margin-bottom:7px; }
.buttons { display:flex; justify-content:flex-end; align-items:center; gap:8px; flex-wrap:wrap; }
.plan-actions { position:sticky; bottom:0; background:var(--paper-bg); padding-block:9px; margin-block:-4px -10px; border-top:1px solid var(--paper-line); }
@media (max-height:640px) {
  fieldset { gap:10px; }
  .recommend { padding:9px 11px; }
  .slot-options { max-height:76px; }
  .plan-date label, .plan-time label { gap:3px; }
  input,button { height:33px; }
}
[role=alert] .buttons { margin-top:20px; }
[role=alert].warning { margin-top:10px; }
button.remove { margin-right:auto; color:var(--paper-accent-text); border-color:transparent; background:transparent; }
button.primary { padding:0 18px; background:var(--paper-accent-text); color:var(--paper-hi); border-color:transparent; font-size:13px; }
button.primary:hover:not(:disabled) { background:var(--paper-ink-2); color:var(--paper-hi); border-color:transparent; }
@media (max-width:480px) {
  .plan-date,.plan-time { flex-wrap:wrap; }
  .plan-date label { flex-basis:100%; }
  .plan-time label { flex-basis:40%; }
  button { padding-inline:9px; }
  button.remove { padding:0; }
}
</style>
