<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { createSubtask, deleteSubtask, updateSubtask, type Subtask, type Task } from '../../api/tasks'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ task: Task; disabled: boolean }>()
const emit = defineEmits<{ changed: []; editing: [active: boolean] }>()
const steps = computed(() => props.task.subtasks ?? [])
const completed = computed(() => steps.value.filter(s => s.done).length)
const editing = ref<Subtask | 'new'>()
const deleting = ref(false)
const saving = ref(false)
const title = ref('')
const minutes = ref<number | ''>('')
const error = ref('')
const titleInput = ref<HTMLInputElement>()
const addButton = ref<HTMLButtonElement>()
const keepButton = ref<HTMLButtonElement>()
let opener: HTMLElement | null = null
let restoreFocus: HTMLElement | null = null

watch(() => props.disabled, async disabled => {
  if (disabled || !restoreFocus) return
  await nextTick()
  if (document.activeElement === document.body) restoreFocus?.focus()
  restoreFocus = null
})

async function edit(step: Subtask | 'new', event: MouseEvent) {
  opener = event.currentTarget as HTMLElement
  editing.value = step
  deleting.value = false
  title.value = step === 'new' ? '' : step.title
  minutes.value = step === 'new' ? '' : step.estimated_minutes ?? ''
  error.value = ''
  emit('editing', true)
  await nextTick()
  titleInput.value?.focus()
}
async function close(removed = false) {
  editing.value = undefined
  deleting.value = false
  error.value = ''
  emit('editing', false)
  await nextTick()
  const target = removed ? addButton.value : opener
  target?.focus()
}
async function confirmDelete() {
  deleting.value = true
  await nextTick()
  keepButton.value?.focus()
}
async function change(action: () => Promise<unknown>, removed = false) {
  if (saving.value || props.disabled) return
  const origin = editing.value ? opener : document.activeElement as HTMLElement
  saving.value = true
  error.value = ''
  try {
    await action()
    restoreFocus = removed ? addButton.value ?? null : origin
    if (editing.value) void close(removed)
    emit('changed')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '子任务未保存，请重试。'
  } finally {
    saving.value = false
    await nextTick()
    if (!props.disabled && document.activeElement === document.body) origin?.focus()
  }
}
function save() {
  const step = editing.value
  const name = title.value.trim()
  if (!step || !name || deleting.value) return
  const estimate = minutes.value === '' ? null : Number(minutes.value)
  if (step === 'new') return change(() => createSubtask(props.task.id, name, estimate))
  const patch: { title?: string; estimated_minutes?: number | null } = {}
  if (name !== step.title) patch.title = name
  if (estimate !== step.estimated_minutes) patch.estimated_minutes = estimate
  if (!Object.keys(patch).length) return close()
  return change(() => updateSubtask(props.task.id, step.id, patch))
}
function remove(step: Subtask) {
  void change(() => deleteSubtask(props.task.id, step.id), true)
}
function cancel() {
  if (saving.value) return
  if (deleting.value) {
    deleting.value = false
    void nextTick(() => titleInput.value?.focus())
  }
  else void close()
}
defineExpose({ cancel })
</script>

<template>
  <section class="steps" aria-label="子任务">
    <div class="step-head">
      <h3>子任务 <span v-if="steps.length">{{ completed }} / {{ steps.length }}</span></h3>
      <button ref="addButton" type="button" :disabled="disabled || saving || !!editing" @click="edit('new', $event)">
        <AppIcon name="plus" :size="14" />添加子任务
      </button>
    </div>
    <ul v-if="steps.length">
      <li v-for="step in steps" :key="step.id" :class="{ selected: editing !== 'new' && editing?.id === step.id }">
        <label>
          <input type="checkbox" :checked="step.done" :disabled="disabled || saving || !!editing"
            @click.prevent="change(() => updateSubtask(task.id, step.id, { done: !step.done }))" />
          <span :class="{ done:step.done }">{{ step.title }}</span>
        </label>
        <small v-if="step.estimated_minutes">{{ step.estimated_minutes }} 分钟</small>
        <button :disabled="disabled || saving || !!editing" :aria-label="'编辑子任务 ' + step.title" @click="edit(step,$event)">编辑</button>
      </li>
    </ul>
    <form v-if="editing" @submit.prevent="save" @keydown.esc.stop.prevent="cancel">
      <fieldset :disabled="disabled || saving">
        <template v-if="deleting && editing !== 'new'">
          <p>删除子任务「{{ editing.title }}」？</p>
          <div class="buttons">
            <button ref="keepButton" type="button" @click="cancel">保留</button>
            <button type="button" class="primary" @click="remove(editing)">确认删除</button>
          </div>
        </template>
        <template v-else>
          <div class="fields">
            <label>子任务标题<input ref="titleInput" v-model="title" maxlength="200" required /></label>
            <label>预计分钟<input v-model="minutes" type="number" min="0" step="1" placeholder="选填" /></label>
          </div>
          <div class="buttons">
            <button v-if="editing !== 'new'" type="button" class="danger" @click="confirmDelete">删除子任务</button>
            <button type="button" @click="cancel">取消</button>
            <button class="primary" :disabled="!title.trim()">{{ saving ? '保存中…' : editing === 'new' ? '添加' : '保存子任务' }}</button>
          </div>
        </template>
      </fieldset>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.steps { padding-top:12px; margin-top:14px; border-top:1px solid var(--paper-line); font-size:13px; }
.step-head,li,li label,.buttons,button { display:flex; align-items:center; gap:8px; }
.step-head { justify-content:space-between; }
h3 { margin:0; font-weight:600; font-size:14px; }
h3 span,small { color:var(--paper-ink-3); font:12px var(--mono); white-space:nowrap; }
h3 span { margin-left:8px; }
ul { margin:4px 0; padding:0; }
li { line-height:1.6; padding:3px 0; }
li label { flex:1; min-width:0; cursor:pointer; padding:5px 0; }
li.selected { background:var(--paper-tint); }
input[type=checkbox] { flex:none; width:16px; height:16px; accent-color:var(--paper-accent-text); }
.done { text-decoration:line-through; color:var(--paper-ink-3); }
button { color:var(--paper-accent-text); font-size:12px; padding:7px 9px; gap:4px; border-radius:7px; }
button:hover:not(:disabled) { background:var(--paper-tint); }
button:disabled { opacity:.55; }
button:focus-visible,input:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:2px; }
fieldset { border:1px solid var(--paper-line); border-radius:10px; padding:12px; margin:8px 0 0; min-width:0; background:var(--paper-hi); }
.fields { display:flex; flex-wrap:wrap; gap:10px; }
.fields label { display:grid; gap:6px; flex:1 1 170px; font-size:12px; }
.fields label:last-child { flex:0 1 104px; }
.fields input { width:100%; min-width:0; font-size:13px; color:var(--paper-ink); padding:8px; border-radius:7px; border:1px solid var(--paper-line); background:var(--paper-hi); }
.buttons { justify-content:flex-end; margin-top:12px; flex-wrap:wrap; }
.danger { margin-right:auto; }
button.primary { background:var(--paper-accent-text); color:var(--paper-hi); padding-inline:14px; }
button.primary:hover:not(:disabled) { background:var(--paper-ink-2); }
p { margin:0; line-height:1.6; }
[role=alert] { color:var(--paper-accent-text); margin-top:8px; }
</style>
