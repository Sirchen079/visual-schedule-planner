<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import DomainState from '../components/domain/DomainState.vue'
import KeyResultForm from '../components/domain/KeyResultForm.vue'
import FormDialog from '../components/domain/FormDialog.vue'
import '../components/domain/RecordForm.css'
import { GOAL_STATUS_LABELS, goalPercent, krPercent, useGoalsStore } from '../stores/goals'
import { useLocatedRecord } from '../composables/useLocatedRecord'
import { restoreGoal, type Goal, type GoalStatus, type KeyResult } from '../api/goals'

const goals = useGoalsStore()
const route = useRoute()
const router = useRouter()
const archive = ref(false)
const creating = ref(false)
const editing = ref<Goal>()
const removed = ref<Goal>()
const submitting = ref(false)
const krGoal = ref<Goal>()
const krEntry = ref<KeyResult>()
const draft = reactive({ title: '', notes: '', start: '', end: '', status: 'active' as GoalStatus })
const isArchived = (goal: Goal) => goal.status === 'archived'
const archivedCount = computed(() => goals.items?.filter(isArchived).length ?? 0)
const currentCount = computed(() => (goals.items?.length ?? 0) - archivedCount.value)
const visible = computed(() => goals.items?.filter(g => archive.value === isArchived(g)) ?? [])
const { id: located, locate } = useLocatedRecord('goal', () => goals.items, goal => { archive.value = isArchived(goal) })

function switchList(archived: boolean) {
  archive.value = archived
  located.value = 0
  if (route.query.goal) void router.replace({ query: { ...route.query, goal: undefined } })
}
async function archiveGoal(goal: Goal) {
  if (await goals.archive(goal.id) && goal.id === located.value) switchList(false)
}
function edit(goal?: Goal) {
  goals.actionError = null
  editing.value = goal
  Object.assign(draft, {
    title: goal?.title ?? '', notes: goal?.notes ?? '', start: goal?.start_date ?? '',
    end: goal?.end_date ?? '', status: goal?.status ?? 'active',
  })
  creating.value = true
}
function close() {
  goals.actionError = null
  creating.value = false
  krGoal.value = undefined
  krEntry.value = undefined
}
async function save() {
  if (!draft.title.trim() || submitting.value) return
  submitting.value = true
  const fields = { title: draft.title.trim(), notes: draft.notes.trim(),
    start_date: draft.start || null, end_date: draft.end || null }
  const ok = editing.value
    ? await goals.update(editing.value.id, { ...fields, status: draft.status })
    : await goals.create(fields)
  submitting.value = false
  if (ok) {
    archive.value = draft.status === 'archived'
    close()
    await locate(typeof ok === 'object' ? ok.id : editing.value!.id)
  }
}
async function restoreArchived(goal: Goal) {
  if (await goals.update(goal.id, { status: 'active' })) await locate(goal.id)
}
function keyResult(goal: Goal, entry?: KeyResult) {
  goals.actionError = null
  krGoal.value = goal
  krEntry.value = entry
}
async function changeValue(kr: KeyResult, event: Event) {
  const input = event.target as HTMLInputElement
  const value = input.valueAsNumber
  if (Number.isFinite(value) && value !== kr.current_value) await goals.updateKrProgress(kr.id, value)
  input.value = String(kr.current_value)
}
async function remove(goal: Goal) {
  if (await goals.remove(goal.id)) removed.value = goal
}
async function undo() {
  if (!removed.value) return
  submitting.value = true
  try {
    const restored = await restoreGoal(removed.value.id)
    removed.value = undefined
    await goals.load()
    await locate(restored.id)
  } catch (e) { goals.actionError = e instanceof Error ? e.message : '目标恢复失败' }
  finally { submitting.value = false }
}
onMounted(() => { void goals.load() })
</script>

<template>
  <section class="goals-view">
    <Teleport defer to="#head-actions">
      <button class="new-btn" data-tour="goals-create" @click="edit()">
        <AppIcon name="plus" :size="14" />新建目标
      </button>
    </Teleport>
    <header class="gv-head" role="group" aria-label="目标列表">
      <button :aria-pressed="!archive" @click="switchList(false)">当前目标 <span>{{ currentCount }}</span></button>
      <button :aria-pressed="archive" @click="switchList(true)">已归档 <span>{{ archivedCount }}</span></button>
    </header>
    <div v-if="goals.actionError && !creating && !krGoal" class="action-error" role="alert">
      <AppIcon name="alert" :size="14" /><span>{{ goals.actionError }}</span>
    </div>
    <div v-if="removed" class="record-feedback" role="status">
      <span>已将「{{ removed.title }}」和关键结果移到回收站。</span>
      <button :disabled="submitting" @click="undo">撤销删除</button>
      <button aria-label="关闭提示" @click="removed = undefined"><AppIcon name="x" :size="14" /></button>
    </div>
    <DomainState
      :loading="goals.loading && goals.items === null" loading-text="正在读取目标…"
      :error="goals.error" :empty="!goals.loading && goals.items !== null && !visible.length"
      :empty-title="archive ? '没有已归档的目标' : '还没有当前目标'" @retry="goals.load()">
      <span v-if="archive">归档后的目标可以在这里查看和恢复。</span>
      <button v-else-if="archivedCount" class="mini" @click="switchList(true)">查看 {{ archivedCount }} 个已归档目标</button>
      <span v-else>点“新建目标”，再用关键结果跟踪进度。</span>
    </DomainState>

    <div v-if="visible.length" class="cards">
      <article v-for="g in visible" :key="g.id" class="goal-card" :class="{ located: located === g.id }"
        :data-goal-id="g.id" tabindex="-1">
        <header class="gc-head">
          <div class="gc-title-block">
            <span class="gc-title">{{ g.title }}</span>
            <span class="gc-status">{{ GOAL_STATUS_LABELS[g.status] ?? g.status }}</span>
            <span v-if="g.start_date || g.end_date" class="gc-range">{{ g.start_date ?? '…' }} 至 {{ g.end_date ?? '…' }}</span>
          </div>
          <div class="gc-actions">
            <button v-if="!archive" class="mini" @click="keyResult(g)"><AppIcon name="plus" :size="12" />关键结果</button>
            <button class="mini" @click="edit(g)">编辑</button>
            <button v-if="archive" class="mini" @click="restoreArchived(g)">恢复到当前目标</button>
            <button v-else class="mini" @click="archiveGoal(g)">归档</button>
            <button class="mini danger" :aria-label="'删除目标 ' + g.title" title="移入回收站" @click="remove(g)">
              <AppIcon name="trash" :size="14"/>
            </button>
          </div>
        </header>
        <p v-if="g.notes" class="gc-notes">{{ g.notes }}</p>
        <div class="gc-overall" v-if="g.key_results.length">
          <div class="bar big"><div class="fill" :style="{ width: (goalPercent(g) ?? 0) + '%' }" /></div>
          <span class="pct">{{ goalPercent(g) }}%</span>
        </div>
        <ul v-if="g.key_results.length" class="krs">
          <li v-for="kr in g.key_results" :key="kr.id" class="kr">
            <div class="kr-title">
              {{ kr.title }}
              <RouterLink v-if="kr.habit_deleted" :to="{ path: '/trash', query: { habit: kr.habit_id } }"
                class="kr-removed">习惯「{{ kr.link }}」已删除，去回收站恢复 ↗</RouterLink>
              <RouterLink v-else-if="kr.habit_id" :to="{ path: '/habits', query: { habit: kr.habit_id } }"
                :title="'查看习惯 ' + kr.link + ' #' + kr.habit_id">习惯 · {{ kr.link }} ↗</RouterLink>
              <span v-else-if="kr.kind !== 'manual'">{{ kr.kind === 'habit_checkins' ? '习惯' : '任务标签' }} · {{ kr.link }}</span>
            </div>
            <div class="kr-mid">
              <div class="bar"><div class="fill" :style="{ width: krPercent(kr) + '%' }" /></div>
              <span class="pct small">{{ krPercent(kr) }}%</span>
            </div>
            <label class="kr-input">
              <input v-if="kr.kind === 'manual' && !archive" type="number" step="any" :value="kr.current_value"
                :disabled="goals.pendingKrs.includes(kr.id)" :aria-label="'更新 ' + kr.title + ' 当前进度'"
                @change="changeValue(kr, $event)" @keydown.enter.prevent="($event.target as HTMLInputElement).blur()" />
              <output v-else>{{ kr.current_value }}</output>
              <span class="kr-unit">/ {{ kr.target_value }} {{ kr.unit }}</span>
            </label>
            <button v-if="!archive" class="mini" :aria-label="'编辑关键结果 ' + kr.title" @click="keyResult(g, kr)">编辑</button>
          </li>
        </ul>
        <p v-else class="gc-nokr">{{ archive ? '没有关键结果' : '添加关键结果后，可手动填写进度，或关联习惯和任务标签自动统计。' }}</p>
      </article>
    </div>
    <FormDialog v-if="creating" :title="editing ? '编辑目标' : '新建目标'" :error="goals.actionError ?? ''"
      :busy="submitting" @close="close">
      <form id="goal-form" class="creator" @submit.prevent="save">
        <label class="full">目标标题<input class="in" data-focus v-model="draft.title" maxlength="200" required placeholder="例如整理家庭照片"></label>
        <label>开始日期<input type="date" class="in" v-model="draft.start" :max="draft.end || undefined"></label>
        <label>结束日期<input type="date" class="in" v-model="draft.end" :min="draft.start || undefined"></label>
        <label v-if="editing" class="full">状态<select class="in" v-model="draft.status">
          <option v-for="(title, key) in GOAL_STATUS_LABELS" :key="key" :value="key">{{ title }}</option>
        </select></label>
        <label class="full">备注<textarea v-model="draft.notes" class="in" rows="3" placeholder="选填" /></label>
      </form>
      <template #actions>
        <button :disabled="submitting" @click="close">取消</button>
        <button class="submit" form="goal-form" type="submit" :disabled="!draft.title.trim() || submitting">
          {{ editing ? '保存修改' : '创建' }}
        </button>
      </template>
    </FormDialog>
    <KeyResultForm v-if="krGoal" :goal="krGoal" :entry="krEntry" @close="close" />
  </section>
</template>
<style scoped>
.goals-view {
  flex: 1;
  min-height: 0;
  padding: 18px 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
}

.new-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--btn-new-text);
  background: var(--btn-new-bg);
  border-radius: var(--radius-pill);
  padding: 5px 13px;
}
.new-btn:hover {
  background: var(--btn-new-bg-hover);
}

.gv-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
}
.gv-head button {
  display: inline-flex; gap: 8px; align-items: center; border-radius: 7px; padding: 8px 12px; font-size: 14px; color: var(--ink-2);
}
.gv-head button span { font: 12px var(--mono); }
.gv-head button[aria-pressed="true"] { background: var(--amber-wash); color: var(--amber-soft); font-weight: 600; }
.gv-head button:hover { background: var(--ink-wash); }

.action-error {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--terra-soft);
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-s);
  padding: 8px 12px;
}

.in { border: 1px solid var(--line); border-radius: 7px; color: var(--ink); }

.cards {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.goal-card {
  border: 1px solid var(--line-2);
  background: var(--bg-raise);
  border-radius: var(--radius-m);
  padding: 15px 17px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.gc-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.gc-title-block {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: 9px;
  flex-wrap: wrap;
}
.gc-title {
  font-family: var(--serif);
  font-size: 16.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--ink);
}
.gc-status {
  font-size: 11px;
  color: var(--amber-soft);
  border: 1px solid var(--amber-border-weak);
  border-radius: var(--radius-pill);
  padding: 0 8px;
}
.gc-range {
  font-family: var(--mono);
  font-size: 11px;
  color: var(--ink-3);
}
.gc-actions {
  display: flex;
  gap: 6px;
  flex: none;
}
.mini {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: var(--ink-2);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 3px 9px;
}
.mini:hover {
  border-color: var(--line-hover);
  color: var(--amber-soft);
}
.mini.danger:hover {
  color: var(--terra-soft);
  border-color: var(--terra-dashed);
}
.gc-notes {
  font-size: 12.5px;
  color: var(--ink-2);
  line-height: 1.6;
}

.gc-overall {
  display: flex;
  align-items: center;
  gap: 10px;
}
.bar {
  flex: 1;
  height: 6px;
  border-radius: var(--radius-pill);
  background: var(--bg-sink);
  border: 1px solid var(--line);
  overflow: hidden;
}
.bar.big {
  height: 9px;
}
.fill {
  height: 100%;
  background: var(--amber-dim);
  border-radius: var(--radius-pill);
  transition: width 0.25s ease;
}
.pct {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  color: var(--amber-soft);
  width: 62px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  flex: none;
}
.pct.small {
  font-size: 12px;
  color: var(--ink-2);
  width: 40px;
}

.krs {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--line);
  padding-top: 10px;
}
.kr {
  display: grid;
  grid-template-columns: minmax(124px, 1fr) minmax(104px, 1fr) minmax(156px, auto) auto;
  gap: 12px;
  align-items: center;
}
.kr-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.4;
  word-break: break-word;
}
.kr-mid {
  display: flex;
  align-items: center;
  gap: 8px;
}
.kr-input {
  display: flex;
  align-items: baseline;
  gap: 5px;
}
.kr-input input {
  width: 76px;
  font-family: var(--mono);
  font-size: 12.5px;
  color: var(--ink);
  background: var(--bg-sink);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 4px 8px;

}
.kr-input input:focus {
  outline: none;
  border-color: var(--amber-border);
}
.kr-input input:disabled {
  opacity: 0.5;
}
.kr-unit {
  font-family: var(--mono);
  font-size: 11px;
  color: var(--ink-3);
}
.gc-nokr {
  font-size: 12px;
  color: var(--ink-3);
  font-style: italic;
  border-top: 1px solid var(--line);
  padding-top: 10px;
}
.goals-view { container-type: inline-size; }
.gc-actions, .gc-head { flex-wrap: wrap; }
.gc-title, .gc-notes, .kr-unit { overflow-wrap: anywhere; }
.gc-note, .gc-notes { white-space: pre-wrap; }
.gc-title-block { min-width: min(190px, 100%); }
.gc-actions { max-width: 100%; }
.mini { min-height: 30px; font-size: 12px; }
.kr-title :is(span,a) { display: block; margin-top: 4px; color: var(--ink-3); font-size: 12px; font-weight: 400; }
.kr-title a { color: var(--amber-soft); width: fit-content; }
.kr-title a:hover { text-decoration: underline; }
.kr-title .kr-removed { color: var(--terra-soft); }
.kr-title { overflow-wrap: anywhere; }
.kr-input output { font: 500 14px var(--mono); }
.kr-unit { font-size: 12px; }
.kr-input { flex-wrap: wrap; min-width: 0; }
@container (max-width: 550px) {
  .kr { grid-template-columns: minmax(0, 1fr) auto; gap: 8px; }
  .kr-title { grid-column: 1; }
  .kr-mid { grid-column: 1/-1; grid-row: 2; }
  .kr-input { grid-column: 1; grid-row: 3; }
  .kr button { grid-column: 2; grid-row: 1; }
}
</style>
