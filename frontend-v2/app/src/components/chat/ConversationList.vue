<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  CONVERSATION_PAGE, exportConversation, listConversations, renameConversation, type ConversationSummary,
} from '../../api/ai'
import { useLocalSearch } from '../../composables/useLocalSearch'
import { useConversationStore } from '../../stores/conversation'
import { useRunStore } from '../../stores/run'
import AppIcon from '../AppIcon.vue'
import MatchText from '../MatchText.vue'

const ConversationReader = defineAsyncComponent(() => import('./ConversationReader.vue'))
const props = defineProps<{ currentOnly: boolean }>()
const emit = defineEmits<{ close: []; resume: [id: number | null] }>()
const conv = useConversationStore()
const run = useRunStore()
const dialog = ref<HTMLDialogElement>()
const input = ref<HTMLInputElement>()
const list = ref<HTMLElement>()
const renameField = ref<HTMLInputElement>()
const filter = ref<'recent' | 'current' | 'drafts'>(props.currentOnly ? 'current' : 'recent')
const query = ref('')
const term = computed(() => query.value.trim())
const active = ref(0)
const recent = ref<ConversationSummary[]>([])
const draftRows = ref<ConversationSummary[]>([])
const loading = ref(false)
const error = ref('')
const loadError = ref('')
const busy = ref(false)
const moreRecent = ref(false)
const canStart = computed(() => !run.hasLiveStream() && !conv.sending && !conv.initializing && !conv.loading)
const draftIds = Object.keys(conv.drafts).filter(key => key !== 'new').map(Number)
const draftCount = Object.keys(conv.drafts).length
const search = useLocalSearch(() => filter.value === 'drafts' ? '' : term.value, 'chat',
  () => filter.value === 'current' ? conv.activeId ?? undefined : undefined)
const searching = computed(() => !!search.term.value)
const pending = computed(() => searching.value ? search.pending.value : loading.value)
const more = computed(() => searching.value ? search.more.value : filter.value === 'recent' && moreRecent.value)
const failure = computed(() => searching.value ? (search.failed.value ? '搜索未完成' : '') : loadError.value)
const local = computed(() => filter.value === 'drafts' ? draftRows.value : recent.value)
type Row = { id: number; title: string; stamp: string; preview: string; field?: string; mid?: number | null }
const reader = ref<Row>()
const action = ref<Row>()
const editing = ref(false)
const title = ref('')
const rows = computed<Row[]>(() => {
  if (searching.value) {
    return (search.groups.value[0]?.items ?? []).map(hit => ({
      id: hit.id, title: hit.title, stamp: [hit.day, hit.clock].filter(Boolean).join(' '),
      preview: hit.excerpt ?? '', field: hit.field, mid: hit.message_id,
    }))
  }
  if (filter.value === 'current') return []
  const items: Row[] = []
  const needle = term.value.toLowerCase()
  for (const row of local.value) {
    const draft = conv.drafts[row.id || 'new']
    const fields = [row.title, draft?.text, ...(draft?.attachments.map(a => a.name) ?? [])]
    const match = fields.findIndex(v => v?.toLowerCase().includes(needle))
    if (filter.value === 'drafts' && match < 0) continue
    const preview = match > 0 ? fields[match] : draft?.text || draft?.attachments[0]?.name || row.preview
    items.push({ id: row.id, title: row.title, stamp: row.updated_at.slice(0,16).replace('T', ' '), preview: preview ?? '' })
  }
  return items
})
const selected = computed(() => rows.value[active.value])
const status = computed(() => {
  if (pending.value) return searching.value ? '正在搜索…' : '正在读取…'
  if (searching.value) return '找到 ' + (search.groups.value[0]?.total ?? 0) + ' 条结果'
  if (filter.value === 'drafts' && term.value) return '找到 ' + rows.value.length + ' 条草稿'
  return ''
})
const currentAction = computed<Row | undefined>(() => action.value ?? (conv.activeId
  ? { id: conv.activeId, title: conv.activeTitle, stamp: '', preview: '' } : undefined))
const placeholder = computed(() => filter.value === 'current' ? '查找本会话的消息、问答或附件名'
  : filter.value === 'drafts' ? '查找草稿文字、附件名或会话标题' : '搜索会话标题、消息、问答或附件名')

let request: AbortController | undefined
async function load(append = false) {
  request?.abort()
  if (searching.value || filter.value === 'current') { loading.value = false; return }
  request = new AbortController()
  const signal = request.signal
  loading.value = true
  loadError.value = ''
  try {
    if (filter.value === 'drafts') {
      const page = draftIds.length ? await listConversations(0, draftIds, signal) : []
      if (signal.aborted) return
      if (conv.drafts.new) page.unshift({ id: 0, title: '尚未发送的新对话', updated_at: '' })
      draftRows.value = page
    } else {
      const offset = append ? recent.value.length : 0
      const page = await listConversations(offset, undefined, signal)
      if (signal.aborted) return
      const next = page.slice(0, CONVERSATION_PAGE)
      const ids = new Set(recent.value.map(row => row.id))
      recent.value = append ? recent.value.concat(next.filter(row => !ids.has(row.id))) : next
      moreRecent.value = page.length > CONVERSATION_PAGE
    }
  } catch (e) {
    if (!signal.aborted) loadError.value = e instanceof Error ? e.message : '会话列表加载失败'
  } finally { if (!signal.aborted) loading.value = false }
}
function focusSearch() { input.value?.focus({ preventScroll: true }) }
watch([filter, term], ([mode], [oldMode]) => {
  active.value = 0
  action.value = undefined
  error.value = ''
  loadError.value = ''
  if (list.value) list.value.scrollTop = 0
  if (mode !== 'drafts' || oldMode !== mode) void load()
}, { flush: 'sync' })
function selectFilter(mode: typeof filter.value) {
  filter.value = mode
  focusSearch()
}
function reveal(index: number) {
  active.value = index
  void nextTick(() => list.value?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' }))
}
async function moreRows() {
  const previous = rows.value.length
  if (searching.value) await search.nextPage()
  else await load(true)
  if (rows.value.length > previous) {
    reveal(previous)
    focusSearch()
  }
}
function pick(row: Row) {
  if (row.mid) reader.value = row
  else if (row.id || canStart.value) emit('resume', row.id || null)
}
async function enter() {
  const q = term.value
  if (!selected.value && searching.value && pending.value) await search.refresh()
  if (q === term.value && selected.value) pick(selected.value)
}
function manage(row: Row) {
  action.value = row
  error.value = ''
  void nextTick(() => dialog.value?.querySelector<HTMLButtonElement>('.rename')?.focus())
}
async function edit() {
  const item = currentAction.value
  if (!item) return
  action.value = item
  title.value = item.title
  editing.value = true
  error.value = ''
  await nextTick()
  renameField.value?.focus()
  renameField.value?.select()
}
function cancelEdit() {
  editing.value = false
  error.value = ''
  action.value = undefined
  void nextTick(focusSearch)
}
async function save() {
  if (!action.value || !title.value.trim() || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const row = await renameConversation(action.value.id, title.value.trim())
    conv.rename(row.id, row.title)
    for (const list of [recent.value, draftRows.value]) {
      const item = list.find(c => c.id === row.id)
      if (item) item.title = row.title
    }
    cancelEdit()
    if (searching.value) await search.refresh()
    const index = rows.value.findIndex(c => c.id === row.id)
    reveal(Math.max(0, index))
  } catch (e) { error.value = e instanceof Error ? e.message : '标题保存失败' }
  finally { busy.value = false }
}
async function download(row: Row) {
  busy.value = true
  error.value = ''
  try { await exportConversation(row.id, row.title) }
  catch (e) { error.value = e instanceof Error ? e.message : '会话导出失败' }
  finally { busy.value = false }
}
function escape() {
  if (editing.value || action.value) cancelEdit()
  else emit('close')
}
function handleKey(event: KeyboardEvent) {
  if (event.isComposing || editing.value) return
  const count = rows.value.length
  if (event.key === 'F2' && selected.value?.id) {
    event.preventDefault()
    action.value = selected.value
    void edit()
  }
  if (event.target !== input.value) return
  if (event.key === 'Enter') {
    event.preventDefault()
    void enter()
  } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    event.preventDefault()
    if (!count) return
    if (event.key === 'ArrowDown' && active.value === count - 1 && more.value) {
      if (!pending.value) void moreRows()
      return
    }
    reveal((active.value + (event.key === 'ArrowDown' ? 1 : -1) + count) % count)
  }
}
onMounted(() => {
  dialog.value?.showModal()
  focusSearch()
  void load()
})
onBeforeUnmount(() => {
  request?.abort()
  dialog.value?.close()
})
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="conversation-list" aria-label="会话列表"
      @cancel.prevent="escape" @keydown.stop="handleKey" @click.self="escape">
      <div class="window">
        <header>
          <h2>会话</h2>
          <button class="new" :disabled="!canStart || editing" @click="emit('resume', null)">
            <AppIcon name="plus" :size="16" />新建会话
          </button>
          <button class="icon" aria-label="关闭会话列表" @click="emit('close')"><AppIcon name="x" :size="17" /></button>
        </header>
        <div class="entry" :inert="editing">
          <AppIcon name="search" :size="18" />
          <input ref="input" v-model="query" role="combobox" autocomplete="off" autofocus spellcheck="false"
            :placeholder="placeholder" aria-label="搜索会话" aria-expanded="true" aria-autocomplete="list"
            aria-controls="conversation-rows" :aria-activedescendant="selected ? 'conv-' + active : undefined" />
          <button v-if="query" class="icon" aria-label="清空搜索" @click="query = ''; focusSearch()">
            <AppIcon name="x" :size="15" />
          </button>
        </div>
        <nav aria-label="会话范围" :inert="editing">
          <button :aria-pressed="filter === 'recent'" @click="selectFilter('recent')">全部会话</button>
          <button v-if="conv.activeId" :aria-pressed="filter === 'current'" @click="selectFilter('current')">当前会话</button>
          <button :aria-pressed="filter === 'drafts'" @click="selectFilter('drafts')">草稿<span v-if="draftCount">{{ draftCount }}</span></button>
          <span class="status" role="status">{{ status }}</span>
        </nav>

        <p v-if="!canStart && !conv.loading" class="notice">任务运行期间，可查看历史消息，结束后可以新建会话。</p>
        <p v-if="conv.error && !conv.loading" class="notice warn">{{ conv.error }}</p>
        <div ref="list" class="results" :inert="editing">
          <div id="conversation-rows" role="listbox" aria-label="会话与消息" :aria-busy="pending">
            <div v-for="(row, i) in rows" :key="row.id + '/' + (row.mid ?? '')" class="row" role="presentation"
              :class="{ selected: i === active }" @mousemove="active = i">
              <div role="option" class="item" :id="'conv-' + i" :aria-selected="i === active" @click="pick(row)">
                <div class="name">
                  <strong :title="row.title"><MatchText :text="row.title" :term="term" :context="10" /></strong>
                  <span v-if="row.id === conv.activeId && filter !== 'current'" class="current">当前</span>
                  <span v-if="!row.mid && filter !== 'drafts' && conv.drafts[row.id]" class="draft">草稿</span>
                  <time v-if="row.stamp">{{ row.stamp }}</time>
                </div>
                <div v-if="row.preview" class="preview">
                  <span v-if="row.mid">{{ row.field }} · </span><MatchText :text="row.preview" :term="term" :context="14" />
                </div>
                <span v-else-if="!searching" class="preview">暂无消息正文</span>
              </div>
              <button v-if="row.id && !row.mid" class="icon manage" title="重命名或导出"
                :aria-label="'管理会话 ' + row.title" @click="manage(row)">
                <AppIcon name="more" :size="17" />
              </button>
            </div>
          </div>
          <div v-if="failure" class="center warn" role="alert">
            {{ failure }}
            <button @click="searching ? search.retry() : load(!!recent.length && filter === 'recent')">重试</button>
          </div>
          <div v-else-if="!rows.length && !pending" class="empty">
            <template v-if="filter === 'current' && !term">
              <h3>{{ conv.activeTitle }}</h3>
              <p>输入关键词，查找这段会话中的消息、问答和附件名。</p>
            </template>
            <template v-else-if="term">
              <h3>{{ filter === 'drafts' ? '没有找到这条草稿' : '没有匹配的会话或消息' }}</h3>
              <button v-if="filter !== 'recent'" @click="selectFilter('recent')">搜索全部会话</button>
              <button v-else @click="query = ''; focusSearch()">查看最近会话</button>
            </template>
            <template v-else-if="filter === 'drafts'">
              <h3>这个窗口暂无草稿</h3>
              <p>未发送的文字和附件会留在各自的会话里。</p>
            </template>
            <template v-else>
              <h3>还没有会话</h3>
              <p>发出第一条消息后，会话会保存在本机。</p>
            </template>
          </div>
          <button v-else-if="more" class="more" :disabled="pending" @click="moreRows">
            {{ pending ? '正在加载…' : searching ? '更多结果' : '更早的会话' }}<AppIcon name="chevron-down" :size="15" />
          </button>
        </div>

        <p v-if="error" role="alert" class="notice warn">{{ error }}</p>
        <footer>
          <form v-if="editing" @submit.prevent="save">
            <input ref="renameField" v-model="title" maxlength="200" aria-label="会话标题" placeholder="输入会话标题" />
            <button type="button" :disabled="busy" @click="cancelEdit">取消</button>
            <button type="submit" class="save" :disabled="busy || !title.trim()">{{ busy ? '保存中' : '保存' }}</button>
          </form>
          <div v-else-if="currentAction && (action || filter === 'current')" class="actions">
            <b :title="currentAction.title">{{ currentAction.title }}</b>
            <button class="rename" :disabled="busy" @click="edit"><AppIcon name="edit" :size="14" />重命名</button>
            <button class="export" :disabled="busy" title="导出整段会话的正文、问答、时间和附件名" @click="download(currentAction)">
              <AppIcon name="download" :size="14" />{{ busy ? '正在导出…' : '导出 Markdown' }}
            </button>
            <button v-if="action" class="icon" aria-label="取消管理" @click="cancelEdit"><AppIcon name="x" :size="15" /></button>
          </div>
          <div v-else class="help">
            <span>{{ filter === 'drafts' ? '仅本窗口草稿' : '只搜索本机' }}</span>
            <span v-if="rows.length"><kbd>↑↓</kbd> 选择 <kbd>Enter</kbd> 打开 <span class="rename-hint"><kbd>F2</kbd> 重命名</span></span>
          </div>
        </footer>
      </div>
    </dialog>
  </Teleport>
  <ConversationReader v-if="reader?.mid" :cid="reader.id" :mid="reader.mid" :term="term"
    @close="reader = undefined" @resume="emit('resume', reader.id); reader = undefined" />
</template>

<style scoped>
.conversation-list {
  width:min(640px, 100vw - 24px); max-width:none; max-height:none;
  margin:auto; padding:0; overflow:hidden;
  color:var(--ink); background:var(--bg-raise); border:1px solid var(--line-2);
  border-radius:var(--radius-l); box-shadow:var(--shadow-panel);
}
.conversation-list::backdrop { background:var(--overlay-backdrop); }
.window { display:flex; flex-direction:column; height:min(668px, 100dvh - 40px); }
header, .entry, nav, footer, form, .actions, .help, button, .row, .name { display:flex; align-items:center; }
header, nav, .actions, form { gap:8px; }
header, .entry, nav, footer { flex:none; }
header { padding:16px 16px 12px 24px; }
h2 { flex:1; font:600 22px/1.45 var(--serif); }
button, input { font:13px/1.5 var(--sans); color:var(--ink-2); }
button {
  justify-content:center; flex:none; color:var(--ink-2); gap:6px; min-height:32px;
  border-radius:var(--radius-s); padding:6px 10px; white-space:nowrap;
}
button:hover:not(:disabled) { background:var(--nav-hover-bg); color:var(--ink); }
button:disabled { cursor:default; opacity:.55; }
.icon { width:32px; height:32px; padding:0; }
.new, .save { color:var(--btn-new-text); background:var(--btn-new-bg); font-weight:600; padding-inline:14px; }
.new:hover:not(:disabled), .save:hover:not(:disabled) { color:var(--btn-new-text); background:var(--btn-new-bg-hover); }
.entry, form input {
  gap:10px; margin:0 20px; padding:4px 6px 4px 12px; border:1px solid var(--line-2);
  border-radius:var(--radius-m); background:var(--bg-sink); color:var(--ink-3);
}
.entry:focus-within, form input:focus { border-color:var(--amber-border); box-shadow:0 0 0 3px var(--glow-ring); }
input { outline:none; flex:1; min-width:0; color:var(--ink); font-size:14px; height:34px; border:none; background:transparent; }
input::placeholder { color:var(--ink-3); }
nav { padding:10px 20px; border-bottom:1px solid var(--line); gap:4px; }
nav button[aria-pressed=true] { color:var(--amber-soft); background:var(--glow-ring); font-weight:600; }
nav button span { font:12px/1.4 var(--mono); }
.status { margin-left:auto; font-size:12px; color:var(--ink-3); }
.results { flex:1; min-height:0; overflow:auto; overscroll-behavior:contain; padding:4px 12px; }
.row { padding-right:8px; border-bottom:1px solid var(--line); }
.row:last-child { border-bottom:none; }
.row.selected { background:var(--nav-hover-bg); border-radius:var(--radius-s); border-color:transparent; }
.row.selected strong { color:var(--amber-soft); }
.item { flex:1; min-width:0; cursor:pointer; padding:12px; }
.name { gap:8px; }
.name strong, .preview, .actions b { min-width:0; white-space:nowrap; text-overflow:ellipsis; overflow:hidden; }
.name strong { font:600 14px/1.5 var(--sans); }
.name span { flex:none; font:12px/1.5 var(--sans); }
.current { color:var(--amber-soft); }
.draft { color:var(--ok); }
time { flex:none; font:12px/1.4 var(--mono); color:var(--ink-3); margin-left:auto; }
.preview { display:block; color:var(--ink-2); font-size:13px; line-height:1.55; margin-top:4px; }
.manage { color:var(--ink-3); }
.preview span { color:var(--ink-3); }
.notice, .center, .empty { padding:12px 20px; font-size:13px; line-height:1.6; color:var(--ink-2); overflow-wrap:anywhere; }
.center, .empty { text-align:center; }
.empty { padding-block:48px; }
.empty h3 { margin-bottom:8px; font:600 18px/1.45 var(--serif); color:var(--ink); }
.warn { color:var(--terra-soft); }
.empty button, .center button, .more { color:var(--amber-soft); margin:8px auto; }
footer { min-height:52px; padding:8px 20px; border-top:1px solid var(--line); background:var(--bg-chat); }
.actions, form, .help { flex:1; min-width:0; }
.help { font-size:12px; color:var(--ink-3); justify-content:space-between; }
.actions b { flex:1; font:600 13px/1.5 var(--sans); }
.actions button { color:var(--amber-soft); }
form input { margin:0; background:var(--bg-raise); }
kbd { font:12px var(--mono); margin-left:8px; color:var(--ink-2); }
@media(max-width:510px), (max-height:530px) {
  .rename-hint { display:none; }
  .window { height:min(668px, 100dvh - 16px); }
  header { padding:8px 8px 8px 16px; }
  h2 { font-size:19px; }
  .entry { margin:0 12px; padding-block:0; }
  nav { padding:6px 8px; gap:0; flex-wrap:wrap; }
  .results { padding:0 4px; }
  .name { gap:6px; flex-wrap:wrap; }
  .name strong { flex:1; }
  time { width:100%; font-size:11.5px; }
  .item { padding:8px 12px; }
  .preview { margin-top:3px; }
  .actions { gap:4px; flex-wrap:wrap; }
  .actions b { flex:1 0 100%; }
  .actions button:last-child { margin-left:auto; }
  button { padding:6px; }
  footer { padding:6px 12px; min-height:40px; }
  .empty { padding:24px 12px; }
}
@media(max-width:425px) {
  .status:not(:empty) { width:100%; padding:4px 6px 0; }
}
</style>
