<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import DomainState from '../components/domain/DomainState.vue'
import type { JournalDraft, JournalEntry } from '../api/journal'
import { MOOD_PRESETS, moodLabel, useJournalStore } from '../stores/journal'
import { toIsoDate } from '../utils/date'

const journal = useJournalStore()
const todayIso = ref(toIsoDate(new Date()))
const query = ref('')
const historyOpen = ref(false)
const confirm = ref<'discard' | 'delete' | 'replace' | null>(null)
const text = computed({
  get: () => journal.draft?.content ?? journal.activeEntry?.content ?? '',
  set: content => journal.edit(content, mood.value),
})
const mood = computed<string | null>(() => journal.draft ? journal.draft.mood : journal.activeEntry?.mood ?? null)
const status = computed(() => journal.draftStatus[journal.activeDay])
const history = computed(() => {
  const pages = new Map<string, JournalDraft | JournalEntry>()
  for (const row of journal.entries ?? []) pages.set(row.date, row)
  for (const draft of Object.values(journal.drafts)) pages.set(draft.date, draft)
  return [...pages.values()].sort((a, b) => b.date.localeCompare(a.date))
})
const matches = computed(() => {
  const q = query.value.trim().toLowerCase()
  return q ? history.value.filter(row =>
    [row.date, row.content, moodLabel(row.mood)].some(part => part.toLowerCase().includes(q))) : history.value
})
const saveStatus = computed(() => {
  if (status.value === 'failed') return '草稿未能写入本机'
  if (status.value === 'pending') return '正在存草稿…'
  if (journal.draft) return '草稿已存本机'
  if (journal.activeEntry) return '已保存 · ' + journal.activeEntry.updated_at.slice(11, 16)
  return ''
})
function refreshToday() { todayIso.value = toIsoDate(new Date()) }
function flush() { void journal.flushDraft() }
function openDay(day: string) {
  historyOpen.value = false
  confirm.value = null
  void journal.openDay(day || todayIso.value)
}
function save() {
  if (journal.saving || !journal.draft || journal.readError || journal.loadingDay) return
  if (journal.changedElsewhere && confirm.value !== 'replace') {
    confirm.value = 'replace'
    return
  }
  confirm.value = null
  void journal.save(journal.activeDay, text.value, mood.value)
}
function applyChoice() {
  if (confirm.value === 'replace') return save()
  if (confirm.value === 'delete') void journal.remove(journal.activeDay)
  if (confirm.value === 'discard') void journal.discard()
  confirm.value = null
}
function shortcut(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (!event.isComposing && !confirm.value) save()
  }
}
watch(() => [journal.activeDay, journal.activeEntry?.updated_at, journal.draft], () => { confirm.value = null })
if (!journal.entries) void journal.load()
void journal.openDay()
onMounted(() => {
  window.addEventListener('blur', flush)
  window.addEventListener('pagehide', flush)
  window.addEventListener('focus', refreshToday)
})
onBeforeUnmount(() => {
  flush()
  window.removeEventListener('blur', flush)
  window.removeEventListener('pagehide', flush)
  window.removeEventListener('focus', refreshToday)
})
</script>

<template>
  <section class="journal-view" @keydown="shortcut" @keydown.esc="confirm = null; historyOpen = false">
    <Teleport defer to="#head-actions">
      <div class="pick">
        <button v-if="journal.activeDay !== todayIso" class="to-today" @click="openDay(todayIso)">回到今天</button>
        <input
          class="pick-in" type="date" :value="journal.activeDay" :max="todayIso" aria-label="选择日记日期"
          @focus="refreshToday" @change="openDay(($event.target as HTMLInputElement).value)"
        />
      </div>
    </Teleport>
    <aside id="journal-history" class="jv-side" :class="{ open: historyOpen }">
      <div class="jv-side-head">
        <span class="jv-caption">日记本</span>
        <span v-if="journal.entries" class="jv-count">{{ history.length }} 天{{ journal.hasMore ? '+' : '' }}</span>
        <button class="history-btn" @click="historyOpen = false">返回编辑</button>
      </div>
      <input v-if="history.length" v-model="query" class="search" type="search" placeholder="搜索日期、内容或心情" aria-label="搜索已加载的日记" />
      <DomainState
        :loading="journal.loading && !journal.entries" loading-text="正在打开日记本…"
        :error="journal.error" :empty="!!journal.entries && !matches.length"
        :empty-title="query ? '没有找到匹配的日记' : '还没有日记'" @retry="journal.load()"
      >{{ query ? '可以换个关键词，或选择日期。' : '写下第一行后，草稿会出现在这里。' }}</DomainState>
      <ul v-if="matches.length" class="jv-list">
        <li v-for="row in matches" :key="row.date">
          <button class="jv-item" :aria-current="row.date === journal.activeDay ? 'date' : undefined" @click="openDay(row.date)">
            <span class="ji-line">
              <span class="ji-date">{{ row.date }}</span>
              <span v-if="journal.drafts[row.date]" class="ji-draft">草稿</span>
              <span v-else-if="row.mood" class="ji-mood">{{ moodLabel(row.mood) }}</span>
            </span>
            <span class="ji-preview">{{ row.content.trim() || moodLabel(row.mood) || '（空白）' }}</span>
          </button>
        </li>
      </ul>
      <button v-if="journal.hasMore" class="more" :disabled="journal.loading" @click="journal.load(true)">
        {{ journal.loading ? '正在加载…' : '加载更早的日记' }}
      </button>
    </aside>
    <div class="jv-editor" :class="{ hidden: historyOpen }">
      <button class="history-btn" aria-controls="journal-history" @click="historyOpen = true">查看日记本</button>
      <DomainState :loading="journal.loadingDay" loading-text="正在读取日记…" :error="journal.readError" @retry="journal.openDay()" />
      <template v-if="!journal.loadingDay && !journal.readError && journal.activeDay">
        <header class="ed-head">
          <h2 class="ed-date">{{ journal.activeDay }}</h2>
          <span v-if="journal.activeDay === todayIso" class="ed-today">今天</span>
          <span class="ed-status" role="status" :class="{ failed: status === 'failed' }">{{ saveStatus }}</span>
          <button v-if="status === 'failed'" class="retry" @click="journal.flushDraft(journal.activeDay)">重试</button>
        </header>
        <div class="mood-row" role="group" aria-label="选择心情">
          <span class="mood-label">心情</span>
          <button v-for="m in MOOD_PRESETS" :key="m.key" class="mood-chip" :aria-pressed="mood === m.key"
            @click="journal.edit(text, mood === m.key ? null : m.key)">{{ m.label }}</button>
        </div>
        <details v-if="journal.changedElsewhere" class="conflict" :open="confirm === 'replace'">
          <summary>{{ journal.activeEntry ? '日记有新版本，展开查看已保存内容' : '原日记已删除，草稿仍在' }}</summary>
          <p v-if="journal.activeEntry" tabindex="0">{{ moodLabel(journal.activeEntry.mood) }}{{ journal.activeEntry.mood ? '\n' : '' }}{{ journal.activeEntry.content || '（空白）' }}</p>
        </details>
        <textarea v-model="text" class="ed-text" placeholder="今天想记下什么？" aria-label="日记内容" @blur="flush" />
        <p v-if="journal.actionError" class="ed-error" role="alert">{{ journal.actionError }}</p>
        <footer v-if="confirm" class="ed-foot choice">
          <span v-if="confirm === 'discard'">丢弃 {{ journal.activeDay }} 的草稿？</span>
          <span v-else-if="confirm === 'delete'">永久删除 {{ journal.activeDay }} 的日记？</span>
          <span v-else>{{ journal.activeEntry ? '用草稿替换已保存的日记？' : '从草稿重新创建日记？' }}</span>
          <button class="cancel" @click="confirm = null">取消</button>
          <button class="drop" :disabled="journal.saving" @click="applyChoice">
            {{ confirm === 'delete' ? '确认删除' : confirm === 'discard' ? '确认丢弃' : journal.activeEntry ? '确认替换' : '重新创建' }}
          </button>
        </footer>
        <footer v-else class="ed-foot">
          <button class="save" title="保存这一页 (Ctrl+S)" :disabled="journal.saving || !journal.draft" @click="save">
            {{ journal.changedElsewhere ? '核对并保存' : '保存这一页' }}
          </button>
          <button v-if="journal.draft" class="cancel" :disabled="journal.saving" @click="confirm = 'discard'">丢弃草稿</button>
          <button v-else-if="journal.activeEntry" class="drop" :disabled="journal.saving" @click="confirm = 'delete'">删除此页</button>
          <span class="ed-note">{{ text.trim().length }} 字</span>
        </footer>
      </template>
    </div>
  </section>
</template>

<style scoped>
.journal-view {
  flex: 1; min-height: 0; display: flex;
  container: journal / inline-size;
}
.pick, .ji-line, .jv-side-head, .ed-head, .mood-row, .ed-foot {
  display: flex; align-items: center; gap: 8px;
}
.pick, .search, .pick-in, .mood-row, .ed-foot, .ed-status, .more, .ed-error, .history-btn, .retry {
  font-size: 12px; color: var(--ink-2);
}
.pick-in, .search {
  background: var(--bg-sink); border: 1px solid var(--line-2);
  border-radius: var(--radius-s); padding: 6px 8px;
}
.pick-in { font-family: var(--mono); min-width: 0; }
.to-today, .history-btn, .more, .retry { color: var(--amber-dim); white-space: nowrap; }
.history-btn { display: none; align-self: flex-start; }
.search { width: 100%; flex: none; height: 32px; }
.search:focus, .pick-in:focus, .ed-text:focus { outline: none; border-color: var(--amber-border); }
.jv-side {
  width: clamp(190px, 28%, 288px); flex: none; min-width: 0;
  border-right: 1px solid var(--line); padding: 18px 12px;
  display: flex; flex-direction: column; gap: 12px; overflow-y: auto;
}
.jv-side-head { justify-content: space-between; padding: 0 4px; }
.jv-caption, .ed-date { font: 600 16px var(--serif); color: var(--ink); }
.jv-count, .ed-note, .ed-status, .mood-label { color: var(--ink-3); }
.jv-count, .ed-note, .ji-date { font: 11.5px var(--mono); }
.jv-list { display: flex; flex-direction: column; gap: 4px; }
.jv-item {
  width: 100%; text-align: left; display: flex; flex-direction: column; gap: 5px;
  border: 1px solid transparent; border-radius: var(--radius-s); padding: 9px;
}
.jv-item:hover, .jv-item[aria-current] { background: var(--amber-wash); }
.jv-item[aria-current] { border-color: var(--amber-border-weak); }
.ji-date, .ji-draft { color: var(--amber-dim); }
.ji-line { width: 100%; justify-content: space-between; }
.ji-mood, .ji-draft { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 11px; }
.ji-mood { color: var(--ink-3); }
.ji-preview {
  font-size: 12.5px; line-height: 1.6; color: var(--ink-2); overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.more { padding: 8px; }
.jv-editor {
  flex: 1; min-width: 0; padding: clamp(16px, 3cqi, 32px);
  display: flex; flex-direction: column; gap: 14px; overflow-y: auto;
  max-width: 960px; margin: 0 auto;
}
.ed-head, .ed-foot, .mood-row { flex-wrap: wrap; }
.ed-date { font-size: 21px; margin: 0; letter-spacing: .02em; }
.ed-today { font-size: 11px; color: var(--amber-dim); }
.ed-status, .ed-note { margin-left: auto; }
.ed-status.failed, .ed-error, .drop { color: var(--terra-soft); }
.mood-chip {
  border: 1px solid var(--line-2); border-radius: var(--radius-pill); padding: 4px 11px;
}
.mood-chip:hover { border-color: var(--line-hover); }
.mood-chip[aria-pressed="true"] {
  color: var(--amber-dim); border-color: var(--amber-border); background: var(--amber-wash); font-weight: 600;
}
.ed-text {
  flex: 1; min-height: 124px; resize: none; font: 15px/1.9 var(--sans); color: var(--ink);
  background: var(--bg-raise); border: 1px solid var(--line-2); border-radius: var(--radius-m); padding: 16px 18px;
}
.ed-text::placeholder { color: var(--ink-faint); }
.ed-foot { gap: 10px; }
.ed-foot button { white-space: nowrap; min-height: 34px; border-radius: var(--radius-s); padding: 6px 12px; }
.save { font-size: 13px; font-weight: 600; color: var(--btn-ok-text); background: var(--btn-ok-bg); }
.save:disabled { background: var(--send-idle-bg); color: var(--send-idle-text); cursor: default; }
.drop { border: 1px solid var(--terra-dashed); }
.drop:hover { border-color: var(--terra-soft); }
.cancel:hover { background: var(--bg-sink); }
.choice .cancel { margin-left: auto; }
.conflict { font-size: 12.5px; color: var(--ink-2); padding: 10px; background: var(--amber-wash); border-radius: var(--radius-s); }
.conflict summary { cursor: pointer; }
.conflict p { max-height: 104px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0 0; }
@container journal (max-width: 600px) {
  .history-btn { display: block; }
  .jv-side:not(.open), .jv-editor.hidden { display: none; }
  .jv-side { width: 100%; border: 0; }
  .jv-editor { gap: 10px; padding: 12px 16px; }
  .mood-chip { padding: 4px 8px; }
}
</style>
