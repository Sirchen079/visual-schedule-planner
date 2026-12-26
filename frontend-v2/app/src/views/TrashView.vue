<script setup lang="ts">
/**
 * 回收站视图（/trash，次导航）：任务回收站 + 资料回收站。
 * - 数据：GET /api/tasks/trash + GET /api/files/trash（本页局部状态，进页拉取）
 * - 恢复（restore）与彻底删除（purge，不可恢复）逐条进行 —— 后端无批量 purge 的 REST 端点
 *   （AI 工具 empty_trash 走审批门，不在本页），契约现状已记录
 * - 自动刷新：与壳层同款接线 —— watch run.phase 到 completed/cancelled 即重拉
 *   （AI delete_task/bulk_delete_* 落回收站后，本页无需手动刷新）
 */
import { onMounted, ref, watch } from 'vue'
import DomainState from '../components/domain/DomainState.vue'
import DetailDialog from '../components/calendar/DetailDialog.vue'
import { listTrashTasks, purgeTask, type Task } from '../api/tasks'
import type { LibraryFile } from '../api/files'
import { humanSize, useLibraryStore } from '../stores/library'
import { datePart, useTasksStore } from '../stores/tasks'
import { useRunStore } from '../stores/run'

const library = useLibraryStore()
const tasks = useTasksStore()
const run = useRunStore()

const trashTasks = ref<Task[] | null>(null)
const loadingTasks = ref(false)
const tasksError = ref<string | null>(null)
type TrashItem = Task | LibraryFile
const restoring = ref<TrashItem>()
const deleting = ref<TrashItem>()
const purging = ref(false)
const purgeError = ref('')
const feedback = ref('')
const restoreError = ref('')
function name(item: TrashItem) {
  return 'title' in item ? item.title : item.original_name
}

async function loadTaskTrash(): Promise<void> {
  loadingTasks.value = true
  tasksError.value = null
  try {
    trashTasks.value = await listTrashTasks()
  } catch (e) {
    tasksError.value = e instanceof Error ? e.message : '任务回收站加载失败'
  } finally {
    loadingTasks.value = false
  }
}

async function restore(item: TrashItem) {
  restoring.value = item
  feedback.value = restoreError.value = ''
  if ('title' in item) {
    if (await tasks.restore(item.id)) {
      trashTasks.value = trashTasks.value?.filter(t => t.id !== item.id) ?? []
      feedback.value = '已恢复到看板 · ' + item.title
    } else restoreError.value = tasks.actionError || '任务恢复失败'
  } else if (await library.restore(item.id)) {
    feedback.value = '已恢复到资料库 · ' + item.original_name
  } else restoreError.value = library.actionError || '资料恢复失败'
  restoring.value = undefined
}

function confirmPurge(item: TrashItem) {
  feedback.value = restoreError.value = purgeError.value = ''
  deleting.value = item
}

async function purge() {
  const item = deleting.value
  if (!item || purging.value) return
  purging.value = true
  purgeError.value = ''
  try {
    if ('title' in item) {
      await purgeTask(item.id)
      trashTasks.value = trashTasks.value?.filter(t => t.id !== item.id) ?? []
    } else if (!await library.purge(item.id)) {
      purgeError.value = library.actionError || '资料删除失败'
      return
    }
    feedback.value = '已彻底删除 · ' + name(item)
    deleting.value = undefined
  } catch (e) {
    purgeError.value = e instanceof Error ? e.message : '彻底删除失败'
  } finally {
    purging.value = false
  }
}

const PRIORITY_LABEL: Record<string, string> = { high: '高', medium: '中', low: '低' }
function dueLabel(due: string | null): string {
  const d = datePart(due)
  return d ? `${Number(d.slice(0, 4))}/${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : '无日期'
}

function loadAll(): void {
  void loadTaskTrash()
  void library.loadTrash()
}

onMounted(loadAll)

/* run done 后自动刷新本页（与 App.vue 的壳层接线同款语义） */
watch(
  () => run.phase,
  (p, prev) => {
    if (prev && (p === 'completed' || p === 'cancelled')) void loadAll()
  },
)
</script>

<template>
  <section class="trash-view">
    <Teleport defer to="#head-actions">
      <button class="reload" :disabled="!!restoring || loadingTasks || library.loadingTrash" @click="loadAll">刷新</button>
    </Teleport>

    <header class="tvv-head">
      <span v-if="restoreError" class="p-error" role="alert">{{ restoreError }}</span>
      <span v-else-if="feedback" class="feedback" role="status" :title="feedback">{{ feedback }}</span>
      <span v-else class="tvv-note">恢复后可在看板或资料库找到原记录。</span>
    </header>

    <div class="panels">
      <!-- 任务回收站 -->
      <section class="panel">
        <header class="p-head">
          <span class="p-title">任务</span>
          <span v-if="trashTasks" class="p-count">{{ trashTasks.length }} 条</span>
        </header>
        <DomainState
          :loading="loadingTasks"
          loading-text="正在拉取任务回收站…"
          :error="tasksError"
          :empty="!loadingTasks && trashTasks !== null && trashTasks.length === 0"
          empty-title="没有已删除的任务"
          @retry="loadTaskTrash()"
        />
        <ul v-if="trashTasks && trashTasks.length > 0" class="items">
          <li v-for="t in trashTasks" :key="t.id" class="item">
            <div class="it-main">
              <span class="it-name" :title="t.title">{{ t.title }}</span>
              <span class="it-meta">{{ t.due_date ? dueLabel(t.due_date) + (t.due_time ? ' ' + t.due_time : '') + ' 截止' : '无截止日期' }} · {{ PRIORITY_LABEL[t.priority] ?? t.priority }}优先</span>
            </div>
            <button class="act" :disabled="!!restoring" @click="restore(t)">{{ restoring === t ? '恢复中…' : '恢复' }}</button>
            <button class="act danger" :disabled="!!restoring" @click="confirmPurge(t)">彻底删除</button>
          </li>
        </ul>
      </section>

      <!-- 资料回收站 -->
      <section class="panel">
        <header class="p-head">
          <span class="p-title">资料</span>
          <span v-if="library.trash" class="p-count">{{ library.trash.length }} 件</span>
        </header>
        <DomainState
          :loading="library.loadingTrash"
          loading-text="正在拉取资料回收站…"
          :error="library.trashError"
          :empty="!library.loadingTrash && library.trash !== null && library.trash.length === 0"
          empty-title="没有已删除的资料"
          @retry="library.loadTrash()"
        />
        <ul v-if="library.trash && library.trash.length > 0" class="items">
          <li v-for="f in library.trash" :key="f.id" class="item">
            <div class="it-main">
              <span class="it-name" :title="f.original_name">{{ f.original_name }}</span>
              <span class="it-meta">{{ f.resource_type === 'link' ? '链接' : humanSize(f.size) }} · {{ f.uploaded_at.slice(0, 10) }}</span>
            </div>
            <button class="act" :disabled="!!restoring" @click="restore(f)">{{ restoring === f ? '恢复中…' : '恢复' }}</button>
            <button class="act danger" :disabled="!!restoring" @click="confirmPurge(f)">彻底删除</button>
          </li>
        </ul>
      </section>
    </div>
    <DetailDialog v-if="deleting" open label="彻底删除" @close="!purging && (deleting = undefined)">
      <h2>彻底删除「{{ name(deleting) }}」？</h2>
      <p v-if="'title' in deleting">这条任务、子任务和所有排期都将永久删除，无法恢复。</p>
      <p v-else-if="deleting.resource_type === 'link'">将永久删除这条链接记录，无法恢复。</p>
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

.tvv-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
}
.feedback { color:var(--amber-soft); font-size:13px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tvv-note {
  font-size: 11.5px;
  color: var(--ink-3);
}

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
.it-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
h2 { font:600 20px/1.55 var(--serif); margin:0 0 14px; }
p { margin:8px 0; font-size:13px; color:var(--paper-ink-2); }
.confirm-actions { margin-top:24px; display:flex; justify-content:flex-end; gap:10px; }
.confirm-actions .act { padding:8px 14px; font-size:13px; }
.act:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
</style>
