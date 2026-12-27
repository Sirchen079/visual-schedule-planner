<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import DomainState from '../components/domain/DomainState.vue'
import JournalExport from '../components/domain/JournalExport.vue'
import type { JournalTrashItem } from '../api/journal'
import { useRoute, useRouter } from 'vue-router'
import { useJournalHistory } from '../composables/useJournalHistory'
import MatchText from '../components/MatchText.vue'
import { locateInEditor } from '../utils/locateInEditor'
import { parseIsoDate, toIsoDate } from '../utils/date'
import { MOOD_PRESETS, moodLabel, useJournalStore } from '../stores/journal'
import { useLocalClock } from '../stores/clock'

const journal = useJournalStore()
const clock = useLocalClock()
const exporting = ref(false)
const moved = ref<JournalTrashItem>()
const restoring = ref(false)
const confirm = ref<'discard' | 'delete' | 'replace' | null>(null)
const text = computed({
  get: () => journal.draft?.content ?? journal.activeEntry?.content ?? '',
  set: content => journal.edit(content, mood.value),
})
const mood = computed<string | null>(() => journal.draft ? journal.draft.mood : journal.activeEntry?.mood ?? null)
const status = computed(() => journal.draftStatus[journal.activeDay])
const route = useRoute()
const router = useRouter()
const { term, pages, scroller, rememberScroll, revealDay, hasMore, busy, error, retry, loadMore, savedOnly } = useJournalHistory()
const historyOpen = ref(false)
const editor = ref<HTMLTextAreaElement>()
const savedText = ref<HTMLElement>()
const filter = ref<HTMLInputElement>()
const savedMatch = computed(() => savedOnly.value || !!(term.value && journal.activeEntry && journal.draft &&
  journal.activeEntry.content.toLowerCase().includes(term.value.toLowerCase()) &&
  !text.value.toLowerCase().includes(term.value.toLowerCase())))
const positions = computed(() => {
  const query = term.value.toLowerCase()
  if (!query) return []
  const value = text.value.toLowerCase()
  const hits = []
  for (let at = value.indexOf(query); at !== -1; at = value.indexOf(query, at + query.length)) hits.push(at)
  return hits
})
const current = ref(-1)
watch([positions, () => journal.activeDay], () => { current.value = -1 })
function locate() {
  if (!editor.value || !positions.value.length) return
  current.value = (current.value + 1) % positions.value.length
  locateInEditor(editor.value, positions.value[current.value], term.value.length)
}
async function showHistory() {
  historyOpen.value = true
  await nextTick()
  revealDay()
  filter.value?.focus()
}
function clearQuery() {
  journal.historyQuery = ''
  filter.value?.focus()
}
async function openFirst(event: KeyboardEvent) {
  if (event.isComposing || !term.value) return
  const query = term.value
  if (busy.value) await journal.historySearch.refresh()
  if (query === term.value && pages.value.length && document.activeElement === filter.value) openDay(pages.value[0].date)
}
function escapeEditor(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.target === filter.value && journal.historyQuery) {
    event.preventDefault()
    event.stopPropagation()
    clearQuery()
  } else if (confirm.value || historyOpen.value) {
    event.stopPropagation()
    confirm.value = null
    historyOpen.value = false
  }
}
const saveStatus = computed(() => {
  if (status.value === 'failed') return '草稿未能写入本机'
  if (status.value === 'pending') return '正在存草稿…'
  if (journal.draft) return '草稿已存本机'
  if (journal.activeEntry) return '已保存 · ' + journal.activeEntry.updated_at.slice(11, 16)
  return ''
})
function flush() { void journal.flushDraft() }
function openDay(day: string) {
  historyOpen.value = false
  confirm.value = null
  const target = day || clock.today
  if (route.query.date && target !== route.query.date) {
    void router.replace({ path: '/journal', query: { date: target } })
  } else void journal.openDay(target)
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
  if (confirm.value === 'delete') void remove()
  if (confirm.value === 'discard') void journal.discard()
  confirm.value = null
}
async function remove() {
  moved.value = await journal.remove(journal.activeDay)
}
async function undo() {
  if (!moved.value) return
  restoring.value = true
  try {
    await journal.restore(moved.value.id)
    moved.value = undefined
  } catch (e) {
    journal.actionError = e instanceof Error ? e.message : '日记恢复失败'
  } finally { restoring.value = false }
}
function shortcut(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (!event.isComposing && !confirm.value) save()
  }
}
watch(() => [journal.activeDay, journal.activeEntry?.updated_at, journal.draft], () => { confirm.value = null })
if (!journal.entries) void journal.load()
watch(() => route.query.date, value => {
  if (route.path !== '/journal') return
  const date = typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value) &&
    toIsoDate(parseIsoDate(value)) === value ? value : undefined
  historyOpen.value = false
  void journal.openDay(date)
}, { immediate: true })
watch([savedMatch, savedText, term], async () => {
  if (!savedMatch.value) return
  await nextTick()
  savedText.value?.querySelector('mark')?.scrollIntoView?.({ block: 'nearest' })
}, { flush: 'post' })
onMounted(() => {
  window.addEventListener('blur', flush)
  window.addEventListener('pagehide', flush)
})
onBeforeUnmount(() => {
  flush()
  window.removeEventListener('blur', flush)
  window.removeEventListener('pagehide', flush)
})
</script>

<template>
  <section class="journal-view" @keydown="shortcut" @keydown.esc="escapeEditor">
    <Teleport defer to="#head-actions">
      <div class="pick">
        <button class="export-btn" @click="exporting = true" :disabled="!journal.activeDay">导出日记</button>
        <button v-if="journal.activeDay !== clock.today" class="to-today" @click="openDay(clock.today)">回到今天</button>
        <input
          class="pick-in" type="date" :value="journal.activeDay" :max="clock.today" aria-label="选择日记日期"
          @focus="clock.sync()" @change="openDay(($event.target as HTMLInputElement).value)"
        />
      </div>
    </Teleport>
    <aside id="journal-history" class="jv-side" :class="{ open: historyOpen }">
      <div class="jv-side-head">
        <span class="jv-caption">日记本</span>
        <span v-if="pages.length" class="jv-count" aria-live="polite">{{ term ? '找到 ' : '' }}{{ pages.length }}{{ hasMore ? '+' : '' }} 天</span>
        <button class="history-btn" @click="historyOpen = false">返回编辑</button>
      </div>
      <input ref="filter" v-model="journal.historyQuery" class="search" type="search"
        placeholder="搜索日期、内容或心情" aria-label="搜索全部日记和草稿"
        @keydown.enter="openFirst" />
      <div ref="scroller" class="jv-scroll" @scroll="rememberScroll">
        <ul v-if="pages.length" class="jv-list">
          <li v-for="row in pages" :key="row.date">
            <button class="jv-item" :aria-current="row.date === journal.activeDay ? 'date' : undefined" @click="openDay(row.date)">
              <span class="ji-line">
                <span class="ji-date"><MatchText :text="row.date" :term="term" /></span>
                <span v-if="row.source !== 'entry'" class="ji-draft">{{ row.source === 'draft' ? '草稿' : '已保存版' }}</span>
                <span v-else-if="row.mood" class="ji-mood"><MatchText :text="row.mood" :term="term" /></span>
              </span>
              <span class="ji-preview">
                <span v-if="row.source !== 'entry' && term && row.mood.includes(term)"><MatchText :text="row.mood" :term="term" /> · </span>
                <MatchText :text="row.content.trim() || row.mood || '（空白）'" :term="term" :context="5" />
              </span>
            </button>
          </li>
        </ul>
        <p v-if="busy" class="jv-state" role="status">{{ term ? '正在搜索…' : '正在加载…' }}</p>
        <div v-else-if="error" class="jv-state" role="alert">
          {{ error }}<button class="retry" @click="retry">重试</button>
        </div>
        <div v-else-if="!pages.length" class="jv-state" role="status">
          <template v-if="term">没有匹配的日记<button class="retry" @click="clearQuery">清空搜索</button></template>
          <template v-else>写下第一行后，草稿会出现在这里。</template>
        </div>
        <button v-else-if="hasMore" class="more" @click="loadMore">
          {{ term ? '查看更多结果' : '加载更早的日记' }}
        </button>
      </div>
    </aside>
    <div class="jv-editor" :class="{ hidden: historyOpen }">
      <button class="history-btn" aria-controls="journal-history" @click="showHistory">查看日记本</button>
      <DomainState :loading="journal.loadingDay" loading-text="正在读取日记…" :error="journal.readError" @retry="journal.openDay()" />
      <template v-if="!journal.loadingDay && !journal.readError && journal.activeDay">
        <header class="ed-head">
          <h2 class="ed-date">{{ journal.activeDay }}</h2>
          <span v-if="journal.activeDay === clock.today" class="ed-today">今天</span>
          <span class="ed-status" role="status" :class="{ failed: status === 'failed' }">{{ saveStatus }}</span>
          <button v-if="status === 'failed'" class="retry" @click="journal.flushDraft(journal.activeDay)">重试</button>
        </header>
        <div v-if="moved?.date === journal.activeDay" class="moved" role="status">
          <span>{{ journal.activeEntry ? '旧版日记仍在回收站，新版已保存。' : '这页日记已移入回收站。' }}</span>
          <button v-if="!journal.activeEntry" @click="undo" :disabled="restoring || journal.saving">撤销删除</button>
          <RouterLink :to="{path: '/trash', query: {journal: moved.id}}">查看回收站</RouterLink>
        </div>
        <div class="mood-row" role="group" aria-label="选择心情">
          <span class="mood-label">心情</span>
          <button v-for="m in MOOD_PRESETS" :key="m.key" class="mood-chip" :aria-pressed="mood === m.key"
            @click="journal.edit(text, mood === m.key ? null : m.key)">{{ m.label }}</button>
        </div>
        <details v-if="journal.changedElsewhere || savedMatch" class="conflict" :open="confirm === 'replace' || savedMatch">
          <summary>{{ !journal.activeEntry ? '原日记已删除，草稿仍在' : journal.changedElsewhere ? '日记有新版本，展开查看已保存内容' : '已保存版匹配搜索，下方继续编辑草稿' }}</summary>
          <p v-if="journal.activeEntry" ref="savedText" tabindex="0"><MatchText :text="moodLabel(journal.activeEntry.mood)" :term="term" />{{ journal.activeEntry.mood ? '\n' : '' }}<MatchText :text="journal.activeEntry.content || '（空白）'" :term="term" /></p>
        </details>
        <textarea ref="editor" :key="journal.activeDay" v-model="text" class="ed-text" placeholder="今天想记下什么？" aria-label="日记内容" @blur="flush" />
        <p v-if="journal.actionError" class="ed-error" role="alert">{{ journal.actionError }}</p>
        <footer v-if="confirm" class="ed-foot choice">
          <span v-if="confirm === 'discard'">丢弃 {{ journal.activeDay }} 的草稿？</span>
          <span v-else-if="confirm === 'delete'">将 {{ journal.activeDay }} 的日记移入回收站？</span>
          <span v-else>{{ journal.activeEntry ? '用草稿替换已保存的日记？' : '从草稿重新创建日记？' }}</span>
          <button class="cancel" @click="confirm = null">取消</button>
          <button class="drop" :disabled="journal.saving" @click="applyChoice">
            {{ confirm === 'delete' ? '移入回收站' : confirm === 'discard' ? '确认丢弃' : journal.activeEntry ? '确认替换' : '重新创建' }}
          </button>
        </footer>
        <footer v-else class="ed-foot">
          <button class="save" title="保存这一页 (Ctrl+S)" :disabled="journal.saving || !journal.draft" @click="save">
            {{ journal.changedElsewhere ? '核对并保存' : '保存这一页' }}
          </button>
          <button v-if="journal.draft" class="cancel" :disabled="journal.saving" @click="confirm = 'discard'">丢弃草稿</button>
          <button v-else-if="journal.activeEntry" class="drop" :disabled="journal.saving" @click="confirm = 'delete'">删除此页</button>
          <button v-if="positions.length" class="locate" @click="locate">
            {{ current < 0 || positions.length === 1 ? '定位原文' : '下一处' }}
            <span v-if="positions.length > 1" aria-live="polite">{{ current < 0 ? ' · ' + positions.length + ' 处' : (current + 1) + '/' + positions.length }}</span>
          </button>
          <span class="ed-note">{{ text.trim().length }} 字</span>
        </footer>
      </template>
    </div>
    <JournalExport v-if="exporting" :day="journal.activeDay" :query="term" @close="exporting = false" />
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
.export-btn { padding: 6px 10px; border: 1px solid var(--line-2); border-radius: 7px; white-space: nowrap; }
.export-btn:hover { color: var(--amber-soft); border-color: var(--line-hover); }
.moved {
  display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
  font-size: 13px; color: var(--ink-2); padding: 10px; background: var(--amber-wash); border-radius: 7px;
}
.moved :is(button, a) { color: var(--amber-soft); }
.moved :is(button, a):hover { text-decoration: underline; }
.moved button:disabled { opacity: .6; }
.to-today, .history-btn, .more, .retry { color: var(--amber-soft); white-space: nowrap; }
.history-btn { display: none; align-self: flex-start; }
.search { width: 100%; flex: none; height: 32px; }
.search:focus, .pick-in:focus, .ed-text:focus { outline: none; border-color: var(--amber-border); }
.jv-side {
  width: clamp(190px, 28%, 288px); flex: none; min-width: 0;
  border-right: 1px solid var(--line); padding: 18px 12px;
  display: flex; flex-direction: column; gap: 12px; overflow: hidden;
}
.jv-side-head { justify-content: space-between; padding: 0 4px; }
.jv-caption, .ed-date { font: 600 16px var(--serif); color: var(--ink); }
.jv-count, .ed-note, .ed-status, .mood-label { color: var(--ink-3); }
.jv-count, .ed-note, .ji-date { font: 11.5px var(--mono); }
.jv-scroll { flex: 1; min-height: 0; margin: 0 -10px; padding: 0 10px; overflow-y: auto; }
.jv-state { margin: 0; padding: 12px 4px; font-size: 12.5px; color: var(--ink-2); line-height: 1.7; overflow-wrap: anywhere; }
.jv-state button { display: block; padding: 6px 0; }
.jv-list { display: flex; flex-direction: column; gap: 4px; }
.jv-item {
  width: 100%; text-align: left; display: flex; flex-direction: column; gap: 5px;
  border: 1px solid transparent; border-radius: var(--radius-s); padding: 9px;
}
.jv-item:hover, .jv-item[aria-current] { background: var(--amber-wash); }
.jv-item[aria-current] { border-color: var(--amber-border-weak); }
.ji-date, .ji-draft { color: var(--amber-soft); }
.ji-line { width: 100%; justify-content: space-between; }
.ji-mood, .ji-draft { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 11px; }
.ji-mood { color: var(--ink-3); }
.ji-preview {
  font-size: 12.5px; line-height: 1.6; color: var(--ink-2); overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.more { width: 100%; padding: 8px; }
.locate { color: var(--amber-soft); font-size: 12px; }
.locate:hover, .retry:hover, .more:hover { text-decoration: underline; }
.jv-editor {
  flex: 1; min-width: 0; padding: clamp(16px, 3cqi, 32px);
  display: flex; flex-direction: column; gap: 14px; overflow-y: auto;
  max-width: 960px; margin: 0 auto;
}
.ed-head, .ed-foot, .mood-row { flex-wrap: wrap; }
.ed-date { font-size: 21px; margin: 0; letter-spacing: .02em; }
.ed-today { font-size: 11px; color: var(--amber-soft); }
.ed-status, .ed-note { margin-left: auto; }
.ed-status.failed, .ed-error, .drop { color: var(--terra-soft); }
.mood-chip {
  border: 1px solid var(--line-2); border-radius: var(--radius-pill); padding: 4px 11px;
}
.mood-chip:hover { border-color: var(--line-hover); }
.mood-chip[aria-pressed="true"] {
  color: var(--amber-soft); border-color: var(--amber-border); background: var(--amber-wash); font-weight: 600;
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
