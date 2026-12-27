<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import DomainState from '../components/domain/DomainState.vue'
import DetailDialog from '../components/calendar/DetailDialog.vue'
import { listTrashTasks, purgeTask, type Task } from '../api/tasks'
import type { LibraryFile } from '../api/files'
import { listDeletedHabits, restoreHabit } from '../api/habits'
import { listDeletedGoals, restoreGoal } from '../api/goals'
import { listDeletedJournals, purgeJournal, type JournalEntry } from '../api/journal'
import JournalRecovery from '../components/domain/JournalRecovery.vue'
import { humanSize, useLibraryStore } from '../stores/library'
import { useHabitsStore } from '../stores/habits'
import { GOAL_STATUS_LABELS, useGoalsStore } from '../stores/goals'
import { datePart, useTasksStore } from '../stores/tasks'
import { useRunStore } from '../stores/run'
import { useLocatedRecord } from '../composables/useLocatedRecord'

const library = useLibraryStore()
const tasks = useTasksStore()
const habits = useHabitsStore()
const goals = useGoalsStore()
const run = useRunStore()

const labels = { task: '任务', file: '资料', habit: '习惯', goal: '目标', journal: '日记' }
type Kind = keyof typeof labels
type Row = { id: number; name: string; meta: string; target: string; file?: LibraryFile }
type Panel = { kind: Kind; rows: Row[]; loading: boolean; error: string }
const priority = { high: '高', medium: '中', low: '低' }
function taskRow(t: Task): Row {
  const date = datePart(t.due_date)
  const due = date ? date + (t.due_time ? ' ' + t.due_time : '') + ' 截止' : '无截止日期'
  return { id: t.id, name: t.title, target: '/board?task=' + t.id, meta: due + ' · ' + priority[t.priority] + '优先' }
}
const readers: Record<Kind, () => Promise<Row[]>> = {
  task: async () => (await listTrashTasks()).map(taskRow),
  file: async () => {
    await library.loadTrash()
    if (library.trashError) throw new Error(library.trashError)
    return (library.trash ?? []).map(file => ({
      id: file.id, name: file.original_name, file, target: '/library?item=' + file.id,
      meta: (file.resource_type === 'link' ? '链接' : humanSize(file.size)) + ' · ' + file.uploaded_at.slice(0, 10),
    }))
  },
  habit: async () => (await listDeletedHabits()).map(h => ({
    id: h.id, name: h.name, target: '/habits?habit=' + h.id,
    meta: (h.period === 'weekly' ? '每周 ' : '每日 ') + h.target_count + ' 次 · 含打卡记录',
  })),
  goal: async () => (await listDeletedGoals()).map(g => ({
    id: g.id, name: g.title, target: '/goals?goal=' + g.id,
    meta: GOAL_STATUS_LABELS[g.status] + ' · ' + g.key_results.length + ' 项关键结果',
  })),
  journal: async () => (await listDeletedJournals()).map(j => ({
    id: j.id, name: j.date, target: '/journal?date=' + j.date,
    meta: j.deleted_at.slice(0,16).replace('T', ' ') + ' 删除 · ' + j.length + ' 字' + (j.occupied ? ' · 原日期已有日记' : ''),
  })),
}
const panels = reactive<Panel[]>((Object.keys(labels) as Kind[]).map(kind => ({
  kind, rows: [], loading: true, error: '',
})))
const selected = ref<Kind | 'all'>('all')
const { id: taskId } = useLocatedRecord('task', () => panels.find(p => p.kind === 'task')!.rows,
  () => { selected.value = 'task' })
const { id: fileId } = useLocatedRecord('file', () => panels.find(p => p.kind === 'file')!.rows,
  () => { selected.value = 'file' })
const { id: located } = useLocatedRecord('habit', () => panels.find(p => p.kind === 'habit')!.rows,
  () => { selected.value = 'habit' })
const journalPanel = panels.find(p => p.kind === 'journal')!
const { id: journalId } = useLocatedRecord('journal', () => journalPanel.rows, () => { selected.value = 'journal' })
const preview = ref<Row>()
const shown = computed(() => panels.filter(p => selected.value === 'all'
  ? p.rows.length || p.loading || p.error : selected.value === p.kind))
const total = computed(() => panels.reduce((n, p) => n + p.rows.length, 0))
const loading = computed(() => panels.some(p => p.loading))
const restoring = ref<Row>()
const deleting = ref<{ panel: Panel; row: Row }>()
const purging = ref(false)
const purgeError = ref('')
const feedback = ref('')
const restored = ref('')
const restoreError = ref('')

async function load(panel: Panel) {
  panel.loading = true
  panel.error = ''
  try { panel.rows = await readers[panel.kind]() }
  catch (e) { panel.error = e instanceof Error ? e.message : '回收站读取失败' }
  finally { panel.loading = false }
}
function loadAll() {
  panels.forEach(panel => { void load(panel) })
}
function clear() {
  feedback.value = restored.value = restoreError.value = purgeError.value = ''
}
function remove(panel: Panel, row: Row) {
  panel.rows = panel.rows.filter(item => item.id !== row.id)
}
function journalRestored(entry: JournalEntry) {
  remove(journalPanel, preview.value!)
  preview.value = undefined
  feedback.value = '已恢复日记 · ' + entry.date
  restored.value = '/journal?date=' + entry.date
  void load(journalPanel)
}
async function restore(panel: Panel, row: Row) {
  clear()
  if (panel.kind === 'journal') {
    preview.value = row
    return
  }
  restoring.value = row
  try {
    switch (panel.kind) {
      case 'task':
        if (!await tasks.restore(row.id)) throw new Error(tasks.actionError || '任务恢复失败')
        break
      case 'file':
        if (!await library.restore(row.id)) throw new Error(library.actionError || '资料恢复失败')
        break
      case 'habit':
        await restoreHabit(row.id)
        await Promise.all([habits.refreshAll(), goals.refreshAll()])
        break
      case 'goal':
        await restoreGoal(row.id)
        await goals.refreshAll()
        break
    }
    remove(panel, row)
    feedback.value = '已恢复' + labels[panel.kind] + ' · ' + row.name
    restored.value = row.target
  } catch (e) { restoreError.value = e instanceof Error ? e.message : '恢复失败' }
  finally { restoring.value = undefined }
}
function confirmPurge(panel: Panel, row: Row) {
  clear()
  deleting.value = { panel, row }
}
async function purge() {
  if (!deleting.value || purging.value) return
  const { panel, row } = deleting.value
  purging.value = true
  purgeError.value = ''
  try {
    if (panel.kind === 'task') await purgeTask(row.id)
    else if (panel.kind === 'journal') await purgeJournal(row.id)
    else if (panel.kind === 'file' && !await library.purge(row.id)) {
      purgeError.value = library.actionError || '资料删除失败'
      return
    }
    remove(panel, row)
    feedback.value = '已彻底删除 · ' + row.name
    deleting.value = undefined
  } catch (e) { purgeError.value = e instanceof Error ? e.message : '彻底删除失败' }
  finally { purging.value = false }
}

onMounted(loadAll)
watch(() => run.phase, (phase, prev) => {
  if (prev && (phase === 'completed' || phase === 'cancelled')) loadAll()
})
</script>

<template>
  <section class="trash-view">
    <Teleport defer to="#head-actions">
      <button class="reload" :disabled="!!restoring || loading" @click="loadAll">刷新</button>
    </Teleport>
    <header class="tvv-head">
      <div class="kinds" role="group" aria-label="回收站分类">
        <button :aria-pressed="selected === 'all'" @click="selected = 'all'">全部 <span>{{ total }}</span></button>
        <button v-for="p in panels" :key="p.kind" :aria-pressed="selected === p.kind" @click="selected = p.kind">
          {{ labels[p.kind] }} <span>{{ p.loading ? '…' : p.error ? '!' : p.rows.length }}</span>
        </button>
      </div>
      <RouterLink class="ledger-link" to="/ledger?trash=1">账本回收站 ↗</RouterLink>
    </header>
    <div v-if="restoreError" class="p-error" role="alert">{{ restoreError }}</div>
    <div v-else-if="feedback" class="feedback" role="status">
      <span :title="feedback">{{ feedback }}</span>
      <RouterLink v-if="restored" :to="restored">查看原记录</RouterLink>
    </div>
    <DomainState v-if="!shown.length" empty empty-title="回收站是空的">已删除的任务、资料、习惯、目标和日记会显示在这里。</DomainState>
    <div v-else class="panels">
      <section v-for="panel in shown" :key="panel.kind" class="panel" :data-kind="panel.kind">
        <header class="p-head">
          <span class="p-title">{{ labels[panel.kind] }}</span>
          <span class="p-count" v-if="!panel.loading && !panel.error">{{ panel.rows.length }} 条</span>
        </header>
        <DomainState :loading="panel.loading" loading-text="正在读取…"
          :error="panel.error" :empty="!panel.rows.length" :empty-title="'没有已删除的' + labels[panel.kind]"
          @retry="load(panel)" />
        <ul v-if="!panel.loading && !panel.error && panel.rows.length" class="items">
          <li v-for="row in panel.rows" :key="row.id" class="item" tabindex="-1"
            :data-habit-id="panel.kind === 'habit' ? row.id : undefined"
            :data-journal-id="panel.kind === 'journal' ? row.id : undefined"
            :data-task-id="panel.kind === 'task' ? row.id : undefined"
            :data-file-id="panel.kind === 'file' ? row.id : undefined"
            :class="{ located: (panel.kind === 'habit' && located === row.id) || (panel.kind === 'journal' && journalId === row.id)
              || (panel.kind === 'task' && taskId === row.id) || (panel.kind === 'file' && fileId === row.id) }">
            <div class="it-main">
              <span class="it-name" :title="row.name">{{ row.name }}</span>
              <span class="it-meta">{{ row.meta }}</span>
            </div>
            <button class="act" :disabled="!!restoring" @click="restore(panel, row)">{{ panel.kind === 'journal' ? '预览并恢复' : restoring === row ? '恢复中…' : '恢复' }}</button>
            <button v-if="['task', 'file', 'journal'].includes(panel.kind)" class="act danger" :disabled="!!restoring"
              @click="confirmPurge(panel, row)">彻底删除</button>
          </li>
        </ul>
      </section>
    </div>
    <JournalRecovery v-if="preview" :id="preview.id" @restored="journalRestored" @close="preview = undefined" />
    <DetailDialog v-if="deleting" open label="彻底删除" @close="!purging && (deleting = undefined)">
      <h2>彻底删除「{{ deleting.row.name }}」？</h2>
      <p v-if="deleting.panel.kind === 'task'">这条任务、子任务和所有排期都将永久删除，无法恢复。</p>
      <p v-else-if="deleting.panel.kind === 'journal'">{{ deleting.row.meta }}。将永久删除这一版日记，保留其他版本和草稿。删除后无法恢复。</p>
      <p v-else-if="deleting.row.file?.resource_type === 'link'">将永久删除这条链接记录，无法恢复。</p>
      <p v-else>将永久删除资料库中的文件及其解析副本，无法恢复。</p>
      <p v-if="purgeError" class="p-error" role="alert">{{ purgeError }}</p>
      <div class="confirm-actions">
        <button class="act" data-initial-focus :disabled="purging" @click="deleting = undefined">取消</button>
        <button class="act danger" :disabled="purging" @click="purge">{{ purging ? '删除中…' : '确认删除' }}</button>
      </div>
    </DetailDialog>
  </section>
</template>

<style scoped>
.trash-view {
  flex: 1;
  min-height: 0;
  padding: 18px 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
}

.reload {
  font-size: 12.5px;
  color: var(--ink-2);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 4px 13px;
}
.reload:hover {
  border-color: var(--line-hover);
  color: var(--amber-soft);
}

.tvv-head, .kinds, .feedback {
  display: flex;
  align-items: center;
  gap: 8px;
}
.tvv-head { justify-content: space-between; flex-wrap: wrap; }
.kinds { flex-wrap: wrap; gap: 4px; }
.kinds button { padding: 8px 10px; border-radius: 7px; color: var(--ink-2); font-size: 13px; }
.kinds span { margin-left: 3px; font: 12px var(--mono); }
.kinds button:hover { background: var(--ink-wash); }
.kinds button[aria-pressed=true] { background: var(--amber-wash); color: var(--amber-soft); font-weight: 600; }
.tvv-head a, .feedback a { flex: none; color: var(--amber-soft); padding: 6px; font-size: 13px; }
.trash-view a:hover { text-decoration: underline; }
.feedback { color: var(--ink-2); font-size: 13px; }
.feedback span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.panels {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr));
  gap: 14px;
  align-items: start;
}
.panel {
  min-width:0;
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  background: var(--bg-raise);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 120px;
}
.p-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  padding-bottom: 8px;
}
.p-title {
  font-family: var(--serif);
  font-size: 14.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}
.p-count {
  font-size: 11.5px;
  color: var(--ink-3);
}

.items {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.item {
  display: flex;
  align-items: center;
  gap: 10px;
  border: 1px solid var(--line);
  background: var(--bg-app);
  border-radius: var(--radius-s);
  padding: 8px 11px;
}
.it-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.item.located { border-color: var(--amber); outline: none; background: var(--amber-wash); }
.it-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  line-clamp: 2;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
}
.it-meta {
  font-family: var(--mono);
  font-size: 11px;
  color: var(--ink-3);
}
.act {
  flex: none;
  font-size: 12px;
  color: var(--amber-soft);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 6px 10px;
}
.act:hover {
  border-color: var(--line-hover);
}
.act.danger {
  color: var(--terra-soft);
}
.act.danger:hover {
  border-color: var(--terra-dashed);
}
.act:disabled {
  /* 浅色 --ctl-disabled-opacity=0.75（禁用文字须 ≥3:1）；暗色 fallback 0.5 不变 */
  opacity: var(--ctl-disabled-opacity, 0.5);
  cursor: default;
}
.p-error {
  font-size: 12px;
  color: var(--terra-soft);
}
h2 { overflow-wrap: anywhere; font:600 20px/1.55 var(--serif); margin:0 0 14px; }
p { margin:8px 0; font-size:13px; color:var(--paper-ink-2); }
.confirm-actions { margin-top:24px; display:flex; justify-content:flex-end; gap:10px; }
.confirm-actions .act { padding:8px 14px; font-size:13px; }
.trash-view :is(button, a):focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
</style>
