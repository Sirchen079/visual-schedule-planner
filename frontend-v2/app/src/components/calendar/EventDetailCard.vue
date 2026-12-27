<script setup lang="ts">
/**
 * 事件详情及编辑浮层。重复事件的修改作用于整个系列。
 * 日期、时间、提醒与 RRULE 通过日程接口保存。
 */
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { useScheduleStore } from '../../stores/schedule'
import ReminderFields from './ReminderFields.vue'
import DetailDialog from './DetailDialog.vue'
import MarkdownContent from '../LazyMarkdown'
import { createEvent, deleteEvent, getAgenda, getEvent, previewSeries, updateEvent, type EventDetail, type EventSlot, type SeriesPreview } from '../../api/schedule'
import { registerEscLayer } from '../../composables/hotkeyPorts'
import { categoryLabel, describeRrule, makeRepeat, readRepeat, repeatRuleText, type RepeatMode } from '../../utils/recurrence'
import { occurrenceRange } from '../../utils/eventPlacement'
import { parseIsoDate } from '../../utils/date'

const props = defineProps<{
  eventId: number | null
  newSlot?: EventSlot | null
  occurrenceDate?: string | null
  /** 点击处的 expand occurrence 携带的 repeat_note（详情端点不透出该字段时的消费通路） */
  repeatNoteHint?: string | null
}>()
const emit = defineEmits<{ close: []; saved: [event: EventDetail, date: string]; created: [event: EventDetail] }>()

const schedule = useScheduleStore()
const detail = ref<EventDetail | null>(null)
const creating = computed(() => !!props.newSlot && props.eventId === null)
const confirmingDelete = ref(false)
const deleteError = ref('')
const emptyForm = { title:'', date:'', start_time:'', end_time:'', location:'', category:'general', notes:'', reminder_time:'' }
const form = reactive({ ...emptyForm })
const repeatMode = ref<RepeatMode>('none')
const repeatCount = ref<number | ''>('')
const rule = computed(() => makeRepeat(repeatMode.value, repeatCount.value))
const canRepeat = computed(() => creating.value || !!readRepeat(detail.value?.recur_rrule,
  detail.value?.repeat_note ?? props.repeatNoteHint))
const shortMonth = computed(() => repeatMode.value === 'monthly' && Number(form.date.slice(-2)) > 28 ||
  repeatMode.value === 'yearly' && form.date.endsWith('-02-29'))
const currentDate = ref('')
const activeRule = computed(() => canRepeat.value ? rule.value : detail.value?.recur_rrule)
const preview = ref<SeriesPreview>()
const checking = ref(false)
const lookupError = ref(false)
const editing = ref(false)
function sectionChanged(event: Event) {
  const section = event.currentTarget as HTMLDetailsElement
  if (section.classList.contains('event-details')) editing.value = section.open
  if (section.open) section.querySelector('summary')?.scrollIntoView?.({ block: 'start' })
}
const checkDate = computed(() => {
  if (!(creating.value || (editing.value && detail.value)) || !form.date || !form.start_time || !form.end_time ||
    form.start_time >= form.end_time) return ''
  if (detail.value?.recur_rrule && form.date === detail.value.date &&
    activeRule.value === detail.value.recur_rrule) return currentDate.value || form.date
  return form.date
})
watch([checkDate, activeRule], async ([day, repeat], _, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  preview.value = undefined
  lookupError.value = false
  checking.value = !!day
  if (!day) return
  try {
    if (repeat) {
      const result = await previewSeries(form.date, repeat, day, props.eventId ?? undefined)
      if (active) preview.value = result
      return
    }
    const rows = await getAgenda(day, day)
    if (active) preview.value = { dates: [day], busy: rows.flatMap(item =>
      item.date === day && item.start_time && item.end_time && (props.eventId === null || item.event_id !== props.eventId)
        ? [{ date: day, title: item.title, start_time: item.start_time, end_time: item.end_time }] : []) }
  } catch {
    if (active) lookupError.value = true
  } finally {
    if (active) checking.value = false
  }
})
const conflicts = computed(() => preview.value?.busy.filter(item =>
  item.start_time < form.end_time && item.end_time > form.start_time) ?? [])
const checkedRange = computed(() => {
  const dates = preview.value?.dates
  if (!dates || !activeRule.value) return ''
  if (!dates.length) return '从 ' + checkDate.value + ' 起 13 周内没有本系列日程。'
  return `已检查 ${dates.length} 次（${dates[0]}${dates.length > 1 ? ' 至 ' + dates[dates.length - 1] : ''}）。`
})
const editError = ref(''), editNotice = ref('')
function fillForm(event: EventDetail): void {
  const repeat = readRepeat(event.recur_rrule, event.repeat_note ?? props.repeatNoteHint)
  repeatMode.value = repeat?.mode ?? 'none'
  repeatCount.value = repeat?.count ?? ''
  Object.assign(form, { title:event.title, date:event.date, start_time:event.start_time ?? '', end_time:event.end_time ?? '',
    location:event.location, category:event.category, notes:event.notes, reminder_time:event.reminder_time ?? '' })
}
async function saveEvent(): Promise<void> {
  if ((!detail.value && !creating.value) || saving.value) return
  editError.value = ''; editNotice.value = ''
  if (!form.title.trim()) { editError.value = '请填写行程名称。'; return }
  if (!form.date) { editError.value = '请选择日期。'; return }
  if (form.start_time && form.end_time && form.end_time <= form.start_time &&
      (form.start_time !== detail.value?.start_time || form.end_time !== detail.value?.end_time)) {
    editError.value = '结束时间应晚于开始时间。'; return
  }
  if (!form.start_time && form.end_time && (creating.value || detail.value?.start_time || form.end_time !== detail.value?.end_time)) {
    editError.value = '请填写开始时间，或清空结束时间设为全天。'; return
  }
  if (!form.start_time && detail.value?.remind_offsets?.length && !form.reminder_time) {
    editError.value = '此行程已开启提醒。改为全天时，请填写下方的提醒时间。'; return
  }
  const values = { ...form, title:form.title.trim(), start_time:form.start_time || null, end_time:form.end_time || null, reminder_time:form.reminder_time || null }
  const revision = seq
  if (creating.value) {
    if (!reminderFields.value?.commitPending()) return
    saving.value = true
    try {
      const created = await createEvent({ ...values, ...(rule.value ? { recur_rrule: rule.value } : {}), remind_offsets: reminderOffsets.value,
        reminder_time: !form.start_time && reminderOffsets.value.length ? reminderTime.value : null })
      void schedule.refreshAll()
      if (revision === seq) emit('created', created)
    } catch (e) {
      if (revision === seq) editError.value = e instanceof Error ? e.message : '日程未保存，请重试。'
    } finally { if (revision === seq) saving.value = false }
    return
  }
  const original = detail.value!
  const id = original.id
  const patch: Parameters<typeof updateEvent>[1] = {}
  for (const key of Object.keys(values) as Array<keyof typeof values>) {
    if (values[key] !== (original[key] ?? null)) (patch as Record<string, unknown>)[key] = values[key]
  }
  if (canRepeat.value && rule.value !== original.recur_rrule) patch.recur_rrule = rule.value
  if (!Object.keys(patch).length) { editNotice.value = '行程信息未发生变化。'; return }
  saving.value = true
  try {
    const updated = await updateEvent(id, patch)
    void schedule.refreshAll()
    if (revision !== seq || props.eventId !== id) return
    if (updated.date !== original.date || updated.recur_rrule !== original.recur_rrule) {
      currentDate.value = canRepeat.value ? updated.date : preview.value?.dates[0] ?? updated.date
    }
    detail.value = updated; fillForm(updated)
    reminderTime.value = updated.reminder_time ?? null
    editNotice.value = updated.recur_rrule ? '重复行程已保存，日历中的整个系列已更新。' : '行程已保存，日历已更新。'
    emit('saved', updated, currentDate.value)
  } catch (e) { if (revision === seq) editError.value = e instanceof Error ? e.message : '保存失败，修改内容仍保留。' }
  finally { if (revision === seq) saving.value = false }
}

async function removeEvent() {
  if (!detail.value || saving.value || !confirmingDelete.value) return
  const revision = seq
  saving.value = true
  deleteError.value = ''
  try {
    await deleteEvent(detail.value.id)
    void schedule.refreshAll()
    if (revision === seq) emit('close')
  } catch (e) {
    if (revision === seq) deleteError.value = e instanceof Error ? e.message : '日程删除失败'
  } finally { if (revision === seq) saving.value = false }
}

const loading = ref(false)
const error = ref<string | null>(null)
/** 请求序号：竞态时只采纳最后一次请求的结果 */
let seq = 0
const reminderOffsets = ref<number[]>([])
const reminderFields = ref<InstanceType<typeof ReminderFields>>()
const reminderTime = ref<string | null>(null)
const saving = ref(false)
const reminderError = ref('')
const reminderNotice = ref('')
function reminderChanged() {
  reminderNotice.value = ''
  reminderError.value = ''
}
async function saveReminders(): Promise<void> {
  if (!detail.value || saving.value || !reminderFields.value?.commitPending()) return
  const id = detail.value.id, revision = seq
  saving.value = true; reminderError.value = ''; reminderNotice.value = ''
  try {
    const updated = await updateEvent(id, {
      remind_offsets: [...reminderOffsets.value],
      reminder_time: !detail.value.start_time && reminderOffsets.value.length ? reminderTime.value : null,
    })
    void schedule.refreshAll()
    if (revision !== seq || props.eventId !== id) return
    detail.value = updated
    form.reminder_time = updated.reminder_time ?? ''
    emit('saved', updated, currentDate.value)
    reminderOffsets.value = [...(updated.remind_offsets ?? [])]; reminderTime.value = updated.reminder_time ?? null
    reminderNotice.value = reminderOffsets.value.length ? '日程提醒已保存。' : '后续日程提醒已关闭。'
  } catch (e) {
    if (revision === seq) reminderError.value = e instanceof Error ? e.message : '提醒保存失败，请重试。'
  } finally { if (revision === seq) saving.value = false }
}

async function load(): Promise<void> {
  if (props.eventId === null) return
  const my = ++seq
  loading.value = true
  error.value = null
  detail.value = null
  try {
    const d = await getEvent(props.eventId)
    if (my !== seq) return // 期间已换事件/关闭：丢弃过期结果
    currentDate.value = d.recur_rrule && props.occurrenceDate || d.date
    detail.value = d
    fillForm(d); editError.value = ''; editNotice.value = ''
    reminderOffsets.value = [...(d.remind_offsets ?? [])]; reminderTime.value = d.reminder_time ?? null
    reminderError.value = ''; reminderNotice.value = ''
  } catch (e) {
    if (my !== seq) return
    error.value = e instanceof Error ? e.message : '事件详情加载失败'
  } finally {
    if (my === seq) loading.value = false
  }
}


/**
 * Esc 关闭并入全局分层第 ③ 层：不再自挂 window keydown（统一的快捷键注册入口），
 * 详情打开期间向 hotkeyPorts 注册 tier 3 条目，由 useHotkeys 的统一 Esc 分发调用 close。
 * 行为与原局部监听一致：Esc 且详情打开 → emit('close')；多浮层并存时先关更内层（第②层）。
 */
let deregEsc: (() => void) | null = null

watch(
  [() => props.eventId, () => props.newSlot],
  ([id, slot]) => {
    seq++; saving.value = false; reminderError.value = ''; reminderNotice.value = ''
    editing.value = false
    confirmingDelete.value = false; deleteError.value = ''
    if (id === null) {
      detail.value = null
      error.value = null
      loading.value = false
      if (slot) {
        Object.assign(form, emptyForm, { date: slot.date, start_time: slot.start_time ?? '', end_time: slot.end_time ?? '' })
        repeatMode.value = 'none'
        repeatCount.value = ''
        editError.value = editNotice.value = ''
        reminderOffsets.value = []
        reminderTime.value = null
      }
      deregEsc?.()
      deregEsc = null
      return
    }
    void load()
    if (deregEsc === null) deregEsc = registerEscLayer({ tier: 3, close: () => emit('close') })
  },
  { immediate: true },
)

onUnmounted(() => {
  seq++; deregEsc?.()
  deregEsc = null
})

const dateLabel = computed(() => {
  const date = currentDate.value
  if (!date) return '—'
  const wd = `星期${'日一二三四五六'[parseIsoDate(date).getDay()]}`
  const [y, m, day] = date.split('-')
  return `${y} 年 ${Number(m)} 月 ${Number(day)} 日 · ${wd}`
})

const recurText = computed(() =>
  repeatRuleText(detail.value?.repeat_note ?? props.repeatNoteHint, detail.value?.recur_rrule),
)
const isRecurring = computed(
  () => Boolean((detail.value?.repeat_note ?? props.repeatNoteHint)?.trim()) ||
    Boolean(detail.value?.recur_rrule && detail.value.recur_rrule.trim()),
)
</script>

<template>
  <DetailDialog :open="eventId !== null || creating" :label="creating ? '新建日程' : '事件详情'" @close="emit('close')">
        <!-- 加载状态提示 -->
        <div v-if="loading" class="state loading">
          <span class="state-mark">…</span>
          <p>正在调取事件详情…</p>
        </div>

        <div v-else-if="error" class="state error">
          <p class="err-line">{{ error }}</p>
          <div class="state-btns">
            <button class="btn-retry" @click="load()">重试</button>
            <button class="btn-dismiss" @click="emit('close')">关闭</button>
          </div>
        </div>

        <template v-else-if="detail || creating">
          <template v-if="detail">
          <h3 class="title">{{ detail.title }}</h3>

          <dl class="event-overview">
            <dt>日期</dt><dd>{{ dateLabel }}</dd>
            <dt>时间</dt><dd>{{ detail.start_time || (detail.end_time ? '开始未定' : '全天') }}{{ detail.end_time ? `–${detail.end_time}` : detail.start_time ? ' · 结束未定' : '' }}</dd>
            <template v-if="detail.location"><dt>地点</dt><dd>{{ detail.location }}</dd></template>
            <template v-if="isRecurring"><dt>重复</dt><dd>{{ recurText }}</dd></template>
            <template v-if="detail.inbox_id"><dt>来源</dt><dd><RouterLink class="source-link" :to="'/inbox?item=' + detail.inbox_id">查看收件箱原文</RouterLink></dd></template>
          </dl>
          <section v-if="detail.notes" class="event-notes"><h4>详细说明</h4><MarkdownContent :content="detail.notes" /></section>
          </template>
          <details :key="eventId ?? 'new'" :class="creating ? 'new-event' : 'detail-section event-details'" :open="creating"
            @toggle="!creating && sectionChanged($event)">
          <summary v-if="!creating">编辑日程</summary>
          <summary v-else hidden>填写日程</summary>
          <form class="event-editor" @submit.prevent="saveEvent" @input="editNotice = ''; editError = ''">
            <fieldset :disabled="saving">
              <label class="event-name">行程名称<input id="event-edit-title" :data-initial-focus="creating ? '' : null" v-model="form.title" required maxlength="200" placeholder="例如，项目周会" /></label>
              <p v-if="isRecurring" class="edit-scope">这是重复行程，以下修改应用于整个系列。当前查看：{{ dateLabel }}。</p>
              <label>{{ isRecurring ? '系列开始日期' : '日期' }}<input id="event-edit-date" v-model="form.date" type="date" required /></label>
              <div class="edit-times">
                <label>开始时间<input id="event-edit-start" v-model="form.start_time" type="time" /></label>
                <label>结束时间<input id="event-edit-end" v-model="form.end_time" type="time" /></label>
              </div>
              <p class="edit-hint">时间都留空表示全天，也可只填写开始时间。</p>
              <details v-if="creating" class="reminder-editor detail-section" @toggle="sectionChanged">
                <summary>提醒设置 <span>{{ reminderOffsets.length ? '已选 ' + reminderOffsets.length + ' 项' : '可选' }}</span></summary>
                <ReminderFields ref="reminderFields" v-model:offsets="reminderOffsets" v-model:reminder-time="reminderTime" :start-time="form.start_time" :disabled="saving" />
              </details>
              <template v-if="canRepeat">
                <div class="repeat-row">
                  <label>重复
                    <select id="event-repeat" v-model="repeatMode">
                      <option value="none">不重复</option>
                      <option value="daily">每天</option>
                      <option value="weekly">每周</option>
                      <option value="biweekly">每两周</option>
                      <option value="monthly">每月同日</option>
                      <option value="yearly">每年同日</option>
                    </select>
                  </label>
                  <label v-if="repeatMode !== 'none'">总次数（含首次）
                    <input id="event-repeat-count" v-model.number="repeatCount" type="number" step="1" min="1" placeholder="不限次数" />
                  </label>
                </div>
                <p v-if="rule" class="edit-hint">{{ describeRrule(rule) }}{{ repeatCount === '' ? '，持续重复' : '' }}，从 {{ form.date }} 开始。<span v-if="shortMonth">没有该日期时跳过。</span></p>
                <p v-else-if="detail?.recur_rrule" class="edit-scope">取消重复后只保留 {{ form.date }} 这一次，其他日期的安排会从日历移除。</p>
              </template>
              <label v-if="!form.start_time && detail?.remind_offsets?.length">全天日程的提醒时间<input id="event-edit-reminder-time" v-model="form.reminder_time" type="time" /><span class="edit-hint">原有提醒将按这个时刻计算。</span></label>
              <label>地点<input id="event-edit-location" v-model="form.location" maxlength="500" placeholder="可选" /></label>
              <label>类别<select id="event-edit-category" v-model="form.category">
                <option v-if="!['general','course','meeting','exam','work','personal'].includes(form.category)" :value="form.category">{{ categoryLabel(form.category) }}</option>
                <option value="general">日常行程</option><option value="course">课程</option><option value="meeting">会议</option><option value="exam">考试</option><option value="work">工作</option><option value="personal">个人</option>
              </select></label>
              <label class="event-notes-field">备注<textarea id="event-edit-notes" v-model="form.notes" :rows="creating ? 2 : 3" /></label>
              <p v-if="!canRepeat" class="edit-hint">保留原重复规则 · {{ recurText }}</p>
            </fieldset>
            <div class="event-footer">
              <div class="event-status" aria-live="polite">
                <p v-if="editError" class="reminder-status" role="alert">{{ editError }}</p>
                <p v-if="editNotice" class="reminder-status" role="status">{{ editNotice }}</p>
                <p v-if="lookupError" class="reminder-status">暂时无法检查时间冲突。</p>
                <p v-if="checking" class="edit-hint">正在检查时间冲突…</p>
                <p v-if="checkedRange" class="edit-hint">{{ checkedRange }}{{ conflicts.length ? conflicts.length + ' 处重叠' : '' }}</p>
                <p v-for="(item, index) in conflicts" :key="index" class="reminder-status">
                  {{ item.date }} {{ occurrenceRange(item) }} 与「{{ item.title }}」重叠。
                </p>
              </div>
              <div class="event-edit-actions">
                <button v-if="detail" type="button" class="btn-dismiss" :disabled="saving" @click="fillForm(detail); editError = ''; editNotice = ''">撤销未保存修改</button>
                <button v-else type="button" class="btn-dismiss" :disabled="saving" @click="emit('close')">取消</button>
                <button id="event-edit-save" class="btn-retry" :disabled="saving || !form.title.trim()">{{ saving ? '保存中…' : creating ? '创建日程' : isRecurring ? '保存整个系列' : '保存修改' }}</button>
              </div>
            </div>
          </form>

          </details>
          <template v-if="detail">
          <details class="detail-section" @toggle="sectionChanged"><summary>提醒设置 <span>{{ detail.remind_offsets?.length ? '已开启' : '未开启' }}</span></summary>
          <form class="reminder-editor" @submit.prevent="saveReminders" @input="reminderChanged">
            <ReminderFields ref="reminderFields" v-model:offsets="reminderOffsets" v-model:reminder-time="reminderTime"
              :start-time="detail.start_time" :disabled="saving" @update:offsets="reminderChanged" />
            <p v-if="isRecurring" class="reminder-status">这里的提醒设置适用于整个重复日程系列。</p>
            <p v-if="reminderError" class="reminder-status" role="alert">{{ reminderError }}</p>
            <p v-if="reminderNotice" class="reminder-status" role="status">{{ reminderNotice }}</p>
            <button id="event-reminder-save" class="btn-retry" :disabled="saving">{{ saving ? '保存中…' : '保存提醒' }}</button>
          </form>
          </details>
          <div class="delete-row">
            <template v-if="confirmingDelete">
              <p>{{ isRecurring ? '将永久删除整个重复系列及它的提醒。' : '将永久删除这条日程及它的提醒。' }}无法从回收站恢复。</p>
              <button class="btn-dismiss" :disabled="saving" @click="confirmingDelete = false">取消</button>
              <button class="btn-dismiss danger" :disabled="saving" @click="removeEvent">{{ isRecurring ? '确认删除整个系列' : '确认删除' }}</button>
            </template>
            <button v-else class="btn-dismiss danger" :disabled="saving" @click="confirmingDelete = true">{{ isRecurring ? '删除整个系列' : '删除日程' }}</button>
            <p v-if="deleteError" role="alert">{{ deleteError }}</p>
          </div>
          </template>
        </template>
  </DetailDialog>
</template>

<style scoped>
.event-overview { display:grid; grid-template-columns:44px 1fr; gap:10px; font-size:13px; line-height:1.7; margin:20px 0; }
.event-overview dt { color:var(--paper-ink-3); }
.event-overview dd { margin:0; }
.source-link { color:var(--paper-accent-text); text-underline-offset:3px; }
.event-notes { border-top:1px solid var(--paper-line); padding-top:18px; margin:20px 0; font-size:14px; line-height:1.8; overflow-wrap:anywhere; }
.event-notes h4 { font-size:13px; margin:0 0 12px; }
.event-notes :deep(pre) { overflow:auto; }
.event-notes :deep(ul),.event-notes :deep(ol) { padding-left:24px; }
.detail-section { border-top:1px solid var(--paper-line); padding-top:16px; margin-top:20px; }
.detail-section summary { font-size:13px; font-weight:600; cursor:pointer; margin-bottom:14px; scroll-margin-top:68px; }
.detail-section summary span { color:var(--paper-ink-3); font-size:12px; font-weight:400; margin-left:8px; }

.event-editor > fieldset { border:0; padding:0; margin:0; min-width:0; display:grid; gap:11px; }
.event-editor label { display:grid; gap:5px; font-size:12px; color:var(--paper-ink-2); min-width:0; }
.event-editor input,.event-editor select,.event-editor textarea { box-sizing:border-box; width:100%; min-width:0; border:1px solid var(--paper-line); border-radius:7px; background:var(--paper-bg); color:var(--paper-ink); padding:8px 10px; font:inherit; font-size:13px; }
.event-editor input:focus,.event-editor select:focus,.event-editor textarea:focus { outline:2px solid var(--paper-accent); outline-offset:1px; }
.event-editor fieldset:disabled { opacity:.7; }
.edit-times,.repeat-row { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:10px; }
.repeat-row { grid-column:1 / -1; }
@media (min-width: 550px) {
  .new-event .event-editor > fieldset { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 10px 12px; }
  .new-event .event-name, .new-event .edit-hint, .new-event .event-notes-field { grid-column: 1 / -1; }
  .new-event .edit-times { grid-column: 2; grid-row: 2; }
  .new-event .edit-hint { margin-top: -4px; }
}
.new-event .reminder-editor { grid-column:1 / -1; margin:0; padding-block:9px; border-block:1px solid var(--paper-line); }
.new-event .reminder-editor summary { margin:0; }
.new-event textarea { resize: vertical; }
.event-footer { position:sticky; bottom:0; padding-block:8px; background:var(--paper-bg); border-top:1px solid var(--paper-line); margin:10px 0 -8px; }
.event-footer .event-edit-actions { justify-content:flex-end; margin-top:0; }
.event-status { max-height:min(16dvh,100px); overflow:auto; }
.edit-hint,.edit-scope { margin:0; font-size:12px; line-height:1.6; color:var(--paper-ink-3); }
.edit-scope { color:var(--paper-accent-text); padding:8px; background:var(--paper-note); border:1px solid var(--paper-line); border-radius:7px; }
.event-edit-actions, .delete-row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-top:12px; }
.delete-row { border-top:1px solid var(--paper-line); padding-top:16px; justify-content:flex-end; font-size:13px; }
.delete-row p { width:100%; }
.delete-row .danger { color:var(--paper-accent-text); }
.event-edit-actions button { min-height:36px; border-radius:7px; }
.event-edit-actions .btn-retry { background:var(--paper-accent-text); }
.event-edit-actions .btn-retry:not(:disabled):hover { background:var(--paper-ink-2); }
.event-editor :is(input,textarea,select) { scroll-margin-block:76px 140px; }
@media(max-height:660px) {
  .event-editor > fieldset { gap:8px 12px; }
  .event-editor :is(input,textarea,select) { padding:6px 8px; }
}
.btn-retry:disabled { opacity:.6; cursor:default; }

.reminder-editor {
  margin-top:10px; border-top:1px solid var(--paper-line);
  --ink-1:var(--paper-ink); --ink-2:var(--paper-ink-2); --ink-3:var(--paper-ink-3);
  --line-2:var(--paper-line); --bg-app:var(--paper-hi); --amber:var(--paper-accent);
}
.reminder-status { font-size:12px; line-height:1.6; color:var(--paper-accent-text); margin:8px 0; }
.state {
  padding: 18px 2px 14px;
  font-size: 13px;
  color: var(--paper-ink-3);
}
.state-mark {
  font-family: var(--mono);
  letter-spacing: 0.3em;
  color: var(--paper-accent-text);
}
.state p {
  margin-top: 6px;
}
.state.error .err-line {
  color: var(--paper-accent-text);
  border: 1px dashed var(--paper-accent);
  border-radius: 3px;
  padding: 8px 10px;
  background: var(--paper-ghost-tint);
}
.state-btns {
  margin-top: 10px;
  display: flex;
  gap: 8px;
}
.btn-retry {
  font-size: 12.5px;
  color: var(--paper-hi);
  background: var(--paper-accent);
  border-radius: 4px;
  padding: 5px 14px;
}
.btn-retry:hover {
  background: var(--paper-accent-deep);
}
.btn-dismiss {
  font-size: 12.5px;
  color: var(--paper-ink-2);
  border: 1px solid var(--paper-line);
  border-radius: 4px;
  padding: 5px 12px;
}
.btn-dismiss:hover {
  border-color: var(--paper-accent);
}

.title {
  font-family: var(--serif-paper);
  font-size: 19px;
  font-weight: 600;
  line-height: 1.3;
  margin: 0 0 10px;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--paper-line);
}

</style>
