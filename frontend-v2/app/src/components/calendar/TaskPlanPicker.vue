<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getTaskEntries, type ScheduleEntry } from '../../api/schedule'
import type { Task } from '../../api/tasks'
import { compareDeadlines, useTasksStore } from '../../stores/tasks'
import { searchTasks } from '../../utils/taskSearch'
import TaskMatchText from '../TaskMatchText.vue'
import { planTime, type PlanTarget, type SavedPlan } from '../../utils/taskSchedule'
import DetailDialog from './DetailDialog.vue'
import TaskPlanEditor from './TaskPlanEditor.vue'

const props = defineProps<{ target: PlanTarget }>()
const emit = defineEmits<{ close: []; saved: [result: SavedPlan]; removed: [result: SavedPlan] }>()
const tasks = useTasksStore()
const query = ref('')
const creating = ref(false)
const selected = ref<Task>()
const plans = ref<ScheduleEntry[]>([])
const error = ref('')
const loadingTask = ref<number>()
const search = ref<HTMLInputElement>()
const openTasks = computed(() => (tasks.items ?? []).filter(task => task.status !== 'done').sort(compareDeadlines))
const results = computed(() => searchTasks(openTasks.value, query.value))
const matches = computed(() => results.value.items)
const isEmpty = computed(() => tasks.items !== null && !tasks.error && !openTasks.value.length)
const existing = computed(() => plans.value.find(e => e.date === props.target.date))
const label = computed(() => creating.value ? '新建任务并排期' :
  !selected.value ? '选择要安排的任务' : existing.value ? '调整已有排期' : '安排任务')

// 空列表时直接进入创建。后台刷新列表不应替换已打开的编辑器。
watch(isEmpty, empty => {
  if (empty && !selected.value && !loadingTask.value) creating.value = true
}, { immediate:true })

onMounted(async () => {
  if (tasks.items === null || tasks.error) await tasks.load()
  await nextTick()
  search.value?.focus()
})
onBeforeUnmount(() => { loadingTask.value = undefined })

async function choose(task: Task) {
  loadingTask.value = task.id
  error.value = ''
  try {
    const entries = await getTaskEntries(task.id)
    if (loadingTask.value !== task.id) return
    plans.value = entries
    selected.value = task
  } catch (e) {
    if (loadingTask.value === task.id) error.value = e instanceof Error ? e.message : '排期读取失败，请重试。'
  } finally {
    if (loadingTask.value === task.id) loadingTask.value = undefined
  }
}
function back() {
  if (isEmpty.value) return emit('close')
  creating.value = false
  selected.value = undefined
  plans.value = []
}
function saved(entry: ScheduleEntry, title: string) {
  emit('saved', { entry, title })
  emit('close')
}
function removed(entry: ScheduleEntry) {
  emit('removed', { entry, title: selected.value!.title })
  emit('close')
}
</script>

<template>
  <DetailDialog open :label="label" @close="emit('close')">
    <template v-if="creating">
      <TaskPlanEditor :initial-title="query.trim().slice(0, 200)" :entries="[]" :target="target" @saved="saved" @cancel="back" />
    </template>
    <template v-else-if="selected">
      <h2 class="plan-title" :title="selected.title">{{ selected.title }}</h2>
      <p v-if="existing" class="context">原排期 {{ existing.date }} · {{ planTime(existing) }}。保存后将调整这一次排期。</p>
      <p v-else-if="selected.due_date" class="context">截止 {{ selected.due_date.slice(0, 10) }} {{ selected.due_time }}</p>
      <TaskPlanEditor :task="selected" :entries="plans" :entry="existing" :target="target"
        @saved="saved" @removed="removed" @cancel="back" />
    </template>
    <template v-else>
      <div class="picker-heading">
        <h2>{{ target.date }}<span v-if="target.slot"> · {{ target.slot.start }}–{{ target.slot.end }}</span></h2>
        <button v-if="openTasks.length" class="new-task" type="button" :disabled="!!loadingTask" @click="creating = true">新建任务</button>
      </div>
      <p v-if="tasks.error" role="alert">{{ tasks.error }} <button class="text-link" @click="tasks.load()">重试</button></p>
      <p v-else-if="tasks.loading && !tasks.items" role="status">正在读取任务…</p>
      <template v-else>
        <input ref="search" v-model="query" class="search" data-initial-focus type="search" aria-label="搜索未完成任务"
          placeholder="搜索任务、子任务、标签或说明" @keydown.enter.prevent="!$event.isComposing && matches.length === 1 && !loadingTask && choose(matches[0])" />
        <p v-if="error" role="alert">{{ error }}</p>
        <ul v-if="matches.length" aria-label="未完成任务">
          <li v-for="task in matches" :key="task.id">
            <button class="choice" type="button" :disabled="loadingTask === task.id" @click="choose(task)">
              <span class="title" :title="task.title"><TaskMatchText :title="task.title" :hit="results.hits.get(task.id)" /></span>
              <span class="meta">
                <span v-if="loadingTask === task.id">读取中…</span>
                <template v-else>
                  <span v-if="task.estimated_minutes">{{ task.estimated_minutes }} 分钟</span>
                  <span v-if="task.due_date">{{ task.due_date.slice(5, 10) }} {{ task.due_time }} 截止</span>
                  <span v-else>无截止日期</span>
                </template>
              </span>
            </button>
          </li>
        </ul>
        <p v-else class="empty" role="status">未找到匹配的任务。可将搜索内容用作新任务标题。<button class="text-link" @click="query = ''; search?.focus()">清除搜索</button></p>
      </template>
    </template>
  </DetailDialog>
</template>

<style scoped>
h2 { font:600 21px/1.45 var(--serif); margin:0 0 14px; }
.plan-title { overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
.picker-heading { display:flex; flex-wrap:wrap; gap:8px; align-items:center; justify-content:space-between; margin-bottom:14px; }
.picker-heading h2 { margin:0; }
.new-task { font-size:13px; border:1px solid var(--paper-line); border-radius:7px; color:var(--paper-accent-text); padding:7px 13px; }
.new-task:hover { background:var(--paper-tint); }
.empty { margin-top:14px; }
.context,p { margin:0 0 14px; color:var(--paper-ink-3); font-size:13px; line-height:1.65; }
.search { width:100%; padding:10px 12px; border-radius:7px; border:1px solid var(--paper-line); background:var(--paper-hi); color:var(--paper-ink); font-size:14px; }
.search::placeholder { color:var(--paper-ink-3); }
ul { list-style:none; padding:0; margin:14px 0 0; max-height:clamp(140px,47dvh,390px); overflow:auto; }
li + li { border-top:1px solid var(--paper-line); }
.choice { display:flex; justify-content:space-between; width:100%; gap:4px 16px; align-items:baseline; padding:13px 8px; text-align:left; flex-wrap:wrap; color:var(--paper-ink); border-radius:7px; font-size:14px; }
.choice:is(:hover,:focus-visible) { background:var(--paper-tint); }
.title { flex:1 1 155px; min-width:0; overflow:hidden; }
.meta { display:flex; gap:10px; font:12px var(--mono); color:var(--paper-ink-3); flex-wrap:wrap; }
.text-link { padding:6px 4px; font-size:13px; color:var(--paper-accent-text); text-decoration:underline; }
.search:focus,.text-link:focus-visible,.choice:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:1px; }
.choice:focus-visible { outline-offset:-2px; }
</style>
