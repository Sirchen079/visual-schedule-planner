<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { applyInbox, listInbox, readInbox, rejectInbox, reviseInbox, type InboxItem, type InboxStatus } from '../api/inbox'
import AppIcon from '../components/AppIcon.vue'
import InboxEditor from '../components/InboxEditor.vue'
import InboxRow from '../components/InboxRow.vue'
import { useRunStore } from '../stores/run'
import { useInboxStore } from '../stores/inbox'
import { describeProposal, labels, sourceLink, states, targetLink } from '../utils/inbox'

const route = useRoute()
const router = useRouter()
const run = useRunStore()
const inbox = useInboxStore()
const tabs = ['pending', 'applied', 'rejected', null] as const
const pageSize = 30
const page = computed(() => 1 + Math.floor(inbox.offset / pageSize))
const scroller = ref<HTMLElement>()
const search = ref<HTMLInputElement>()
const rows = shallowRef<InboxItem[]>([])
const total = ref(0)
const counts = ref<Record<string, number>>({})
const all = computed(() => Object.values(counts.value).reduce((sum, value) => sum + value, 0))
const focused = computed(() => Number(route.query.item) || 0)
const matched = computed(() => focused.value
  ? (inbox.incoming?.id === focused.value ? inbox.incoming.term : '') : inbox.query.trim())
const filtered = computed(() => !!(inbox.kind || inbox.uncertain || inbox.query.trim()))
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const feedback = shallowRef<{ text: string; row?: InboxItem }>()
const editor = shallowRef<{ item: InboxItem | null }>()
const editing = computed(() => !!editor.value)
const pulled = ref(false)
let generation = 0
let debounce: ReturnType<typeof setTimeout> | undefined
function message(e: unknown) { return e instanceof Error ? e.message : String(e) }

function findRow(id: number) {
  return scroller.value?.querySelector<HTMLElement>(`[data-inbox-id="${id}"]`)
}
function reveal(id: number) {
  const element = findRow(id)
  element?.scrollIntoView?.({ block: 'nearest' })
  element?.focus({ preventScroll: true })
}

async function load(): Promise<void> {
  clearTimeout(debounce)
  const current = ++generation
  loading.value = true
  error.value = ''
  try {
    if (focused.value) {
      const item = await readInbox(focused.value)
      if (current !== generation) return
      rows.value = [item]
    } else {
      const result = await listInbox({ status: inbox.status, query: inbox.query.trim(), kind: inbox.kind,
        uncertain_only: inbox.uncertain, limit: pageSize, offset: inbox.offset })
      if (current !== generation) return
      if (inbox.offset && !result.items.length) {
        inbox.offset = Math.max(0, Math.ceil(result.total / pageSize) - 1) * pageSize
        return load()
      }
      counts.value = result.counts
      total.value = result.total
      rows.value = result.items
    }
  } catch (e) {
    if (current === generation) error.value = message(e)
  } finally {
    if (current === generation) { loading.value = false; pulled.value = true }
  }
}

function refresh() {
  if (!editing.value && !busy.value && !loading.value) void load()
}
function change(offset = 0, later = false) {
  generation++
  clearTimeout(debounce)
  inbox.offset = offset
  inbox.position = 0
  if (scroller.value) scroller.value.scrollTop = 0
  feedback.value = undefined
  error.value = ''
  if (later) {
    loading.value = true
    debounce = setTimeout(load, 180)
  } else void load()
}
function choose(tab: InboxStatus | null) {
  inbox.status = tab
  change()
}
function reset() {
  inbox.kind = null
  inbox.query = ''
  inbox.uncertain = false
  change()
  search.value?.focus()
}
async function open(row: InboxItem, type: 'target' | 'source') {
  if (busy.value) return
  busy.value = true
  try {
    // Resolve just before navigation. A moved event can change day while its card is visible.
    const latest = await readInbox(row.id)
    const link = type === 'target' ? targetLink(latest) : sourceLink(latest)
    if (link) await router.push(link)
    else {
      await load()
      feedback.value = { text: type === 'target' ? '原记录已删除。' : '来源文件已删除，原文摘录仍可查看。' }
    }
  } catch (e) { feedback.value = { text: message(e) } }
  finally { busy.value = false }
}

function showEdit(row: InboxItem | null) {
  if (row?.status === 'applied') {
    editor.value = undefined
    feedback.value = { text: '这条候选已落实，请打开实际记录修改。', row }
    void load()
  } else {
    if (row && rows.value.some(item => item.id === row.id && item.version !== row.version)) void load()
    editor.value = { item: row }
    feedback.value = undefined
  }
}
async function edit(row: InboxItem) {
  if (busy.value) return
  busy.value = true
  try { showEdit(await readInbox(row.id)) }
  catch (e) { feedback.value = { text: message(e) } }
  finally { busy.value = false }
}
async function saved(row: InboxItem) {
  const newItem = !editor.value?.item
  editor.value = undefined
  if (newItem && focused.value) {
    await router.push({ path: '/inbox', query: { item: row.id } })
    feedback.value = { text: '已保存候选，核对后即可落实。', row }
    return
  }
  if (newItem && !focused.value) {
    inbox.status = 'pending'
    inbox.kind = null
    inbox.query = ''
    inbox.uncertain = false
    inbox.offset = 0
  }
  await load()
  feedback.value = { text: '已保存候选，确认落实后写入实际记录。', row }
  await nextTick()
  reveal(row.id)
}
async function act(row: InboxItem, action: 'apply' | 'reject' | 'restore') {
  if (busy.value) return
  const index = rows.value.findIndex(item => item.id === row.id)
  busy.value = true
  feedback.value = undefined
  try {
    const result = action === 'apply' ? await applyInbox(row) : action === 'reject' ? await rejectInbox(row)
      : await reviseInbox(row.id, { version: row.version, proposal: row.proposal, uncertainty: row.uncertainty })
    const title = describeProposal(result.proposal).title
    const destination = row.proposal.kind === 'ledger' ? '账本' : labels[row.proposal.kind]
    const text = action === 'reject' ? '已忽略' : action === 'restore' ? '已放回待确认'
      : result.target_state === 'active' ? '已加入' + destination : '这条材料已落实，原记录已删除'
    if (action === 'apply') window.dispatchEvent(new Event('zhishi:tasks-changed'))
    await load()
    feedback.value = { text: text + ' · ' + title, row: result }
    await nextTick()
    const next = rows.value.find(r => r.id === row.id) ?? rows.value[Math.min(index, rows.value.length - 1)]
    if (next) reveal(next.id)
  } catch (e) {
    feedback.value = { text: message(e) }
    await load()
  } finally { busy.value = false }
}
function remember() {
  if (!focused.value && scroller.value) inbox.position = scroller.value.scrollTop
}
async function arrive() {
  rows.value = []
  pulled.value = false
  feedback.value = undefined
  const y = focused.value ? 0 : inbox.position
  await load()
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = y
  if (focused.value) reveal(focused.value)
}
watch(focused, arrive)
watch(() => run.phase, phase => {
  if (phase === 'completed' || phase === 'cancelled' || phase === 'awaiting_approval') refresh()
})
onMounted(() => { void arrive(); window.addEventListener('focus', refresh) })
onBeforeUnmount(() => {
  remember()
  generation++
  clearTimeout(debounce)
  window.removeEventListener('focus', refresh)
})
</script>

<template>
  <section ref="scroller" class="inbox-view" aria-label="材料收件箱" @scroll.passive="remember">
    <header>
      <div>
        <h1>收件箱</h1>
        <p>把通知、收据交给对话整理，核对后再加入待办、日历或账本。</p>
      </div>
      <button class="create" aria-label="＋ 手动整理" @click="showEdit(null)" :disabled="busy">
        <AppIcon name="plus" :size="16" />手动整理
      </button>
    </header>

    <div v-if="focused" class="return">
      <RouterLink to="/inbox" replace>返回收件箱</RouterLink>
      <span v-if="matched">匹配“{{ matched }}”</span>
    </div>
    <template v-else>
      <nav class="tabs" aria-label="收件箱状态">
        <button v-for="tab in tabs" :key="tab ?? 'all'" :aria-pressed="inbox.status === tab" :disabled="busy" @click="choose(tab)">
          {{ tab ? states[tab] : '全部' }}<span v-if="pulled">{{ tab ? counts[tab] : all }}</span>
        </button>
      </nav>
      <div class="filters">
        <label class="query">
          <AppIcon name="search" :size="16" />
          <input ref="search" v-model="inbox.query" type="search" aria-label="搜索收件箱" placeholder="搜索候选、原文、文件名或疑问"
            @input="!$event.isComposing && change(0, true)" @keydown.enter="!$event.isComposing && change()" @keydown.esc="inbox.query = ''; change()" />
        </label>
        <select v-model="inbox.kind" aria-label="候选类型" @change="change()">
          <option :value="null">所有类型</option>
          <option v-for="(name, kind) in labels" :key="kind" :value="kind">{{ name }}</option>
        </select>
        <label class="check"><input type="checkbox" v-model="inbox.uncertain" @change="change()" />只看需要核对</label>
        <button v-if="filtered" class="subtle" @click="reset">清除筛选</button>
        <button v-else class="subtle" @click="load" :disabled="busy || loading">刷新</button>
      </div>
    </template>

    <div v-if="feedback" role="status" class="notice">
      <span :title="feedback.text">{{ feedback.text }}</span>
      <template v-if="feedback.row">
        <button v-if="feedback.row.status === 'rejected'" :disabled="busy" @click="act(feedback.row, 'restore')">撤销忽略</button>
        <button v-else-if="targetLink(feedback.row)" :disabled="busy" @click="open(feedback.row, 'target')">
          {{ feedback.row.target_state === 'deleted' ? '查看回收站' : '打开记录' }}
        </button>
        <RouterLink v-else-if="feedback.row.status === 'pending' && !rows.some(r => r.id === feedback?.row?.id)"
          :to="'/inbox?item=' + feedback.row.id">查看候选</RouterLink>
      </template>
      <button class="close" aria-label="关闭提示" @click="feedback = undefined"><AppIcon name="x" :size="15" /></button>
    </div>
    <div v-if="error" class="error" role="alert">{{ error }}<button @click="load">重试</button></div>
    <div v-else-if="loading && !rows.length" class="empty" role="status">正在读取材料…</div>
    <div v-else-if="!rows.length && pulled" class="empty">
      <AppIcon :name="filtered ? 'search' : 'inbox'" :size="30" />
      <h2 v-if="filtered">没有符合条件的{{ inbox.status ? states[inbox.status] : '' }}材料</h2>
      <h2 v-else-if="inbox.status === 'pending' && all">待确认的材料已处理完</h2>
      <h2 v-else>还没有{{ inbox.status ? states[inbox.status] + '的' : '' }}材料</h2>
      <p v-if="filtered && all && inbox.status">其他状态下有 {{ all }} 条匹配的记录。</p>
      <p v-else-if="!filtered && !all">在对话中上传文件或粘贴文字，说“帮我整理到收件箱”。也可以手动整理一条。</p>
      <button v-if="all && inbox.status" @click="choose(null)">{{ filtered ? '查看全部匹配项' : '查看全部记录' }}</button>
      <button v-else-if="filtered" @click="reset">清除筛选</button>
    </div>

    <div v-if="rows.length && !error" class="rows" :aria-busy="loading">
      <InboxRow v-for="row in rows" :key="row.id" :row="row" :term="matched" :busy="busy || loading" :focused="!!focused"
        @edit="edit(row)" @apply="act(row, 'apply')" @reject="act(row, 'reject')" @restore="act(row, 'restore')" @open="open(row, $event)" />
    </div>
    <nav v-if="!focused && total > pageSize && !error" class="pager" aria-label="收件箱分页">
      <button @click="change(inbox.offset - pageSize)" :disabled="busy || loading || !inbox.offset">上一页</button>
      <span>{{ page }} / {{ Math.ceil(total / pageSize) }}</span>
      <button @click="change(inbox.offset + pageSize)" :disabled="busy || loading || inbox.offset + pageSize >= total">下一页</button>
    </nav>
    <InboxEditor v-if="editor" :key="editor.item?.version" :item="editor.item"
      @cancel="editor = undefined" @saved="saved" @reload="showEdit" />
  </section>
</template>

<style scoped>
.inbox-view { flex:1; min-height:0; overflow:auto; container-type:inline-size; color:var(--ink); padding:22px 26px 36px; scroll-padding:68px 0 24px; }
.inbox-view > :not(.editor) { width:100%; max-width:928px; margin-inline:auto; }
header,.return,.filters,.query,.check,.tabs,.pager,.notice,.error,button { display:flex; align-items:center; gap:10px; }
header,.filters,.tabs,.return,.pager,.error { flex-wrap:wrap; }
header { justify-content:space-between; gap:16px; }
header div { flex:1 1 255px; }
h1 { font:600 28px/1.3 var(--serif); }
header p,.empty p,.return { color:var(--ink-2); font-size:13px; line-height:1.7; margin-top:6px; }
button,select,.query { padding:7px 12px; min-height:36px; font:500 13px/1.5 var(--sans); color:var(--ink-2); border-radius:7px; border:1px solid var(--line-2); background:var(--bg-raise); }
button { gap:6px; white-space:nowrap; justify-content:center; }
button:not(:disabled):hover { color:var(--ink); background:var(--ink-wash); border-color:var(--line-hover); }
button:disabled { cursor:default; opacity:.52; }
button:focus-visible,select:focus-visible,a:focus-visible,.query:focus-within,.check:has(:focus-visible) { outline:2px solid var(--amber); outline-offset:2px; }
.create { color:var(--btn-new-text); background:var(--btn-new-bg); border-color:transparent; }
.create:not(:disabled):hover { background:var(--btn-new-bg-hover); color:var(--btn-new-text); }
.tabs { margin-top:20px; gap:4px 18px; border-bottom:1px solid var(--line-2); }
.tabs button { padding:9px 2px 11px; margin-bottom:-1px; border:0; border-bottom:2px solid transparent; background:transparent; border-radius:0; }
.tabs button[aria-pressed=true] { color:var(--amber-soft); border-bottom-color:var(--amber); font-weight:600; }
.tabs span { font:500 12px var(--mono); }
.filters,.return { margin:16px auto; }
.return { overflow-wrap:anywhere; }
.return a { flex:none; }
.filters select { cursor:pointer; min-height:38px; }
.query { flex:1 1 210px; gap:8px; min-width:0; }
.query svg { flex:none; }
.query input { width:100%; min-width:0; border:0; outline:0; background:transparent; font:inherit; color:var(--ink); line-height:22px; }
.query input::placeholder { color:var(--ink-3); }
.check { cursor:pointer; font-size:13px; color:var(--ink-2); min-height:36px; gap:7px; padding:0 4px; }
.check input { accent-color:var(--amber); }
.subtle { background:transparent; border-color:transparent; }
.rows { display:grid; gap:12px; grid-template-columns:minmax(0,1fr); }
a { color:var(--amber-soft); text-underline-offset:3px; }
.notice,.error { background:var(--bg-bubble); padding:6px 10px 6px 14px; border:1px solid var(--line-2); border-radius:10px; color:var(--ink); font-size:13px; line-height:1.6; margin-bottom:12px; overflow-wrap:anywhere; }
.notice { position:sticky; top:0; z-index:1; box-shadow:0 4px 14px #0001; gap:6px; }
.notice span { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.notice button { color:var(--amber-soft); background:transparent; border-color:transparent; padding:5px 8px; min-height:32px; }
.notice .close { color:var(--ink-2); }
.empty { display:flex; flex-direction:column; gap:10px; align-items:center; padding:48px 12px; color:var(--ink-2); text-align:center; font-size:14px; }
.empty h2 { color:var(--ink); font-size:17px; font-weight:600; }
.empty p { max-width:32em; margin:0; }
.pager { justify-content:center; padding-top:20px; color:var(--ink-2); font:12px var(--mono); }
@container (max-width:610px) {
  .query { flex-basis:100%; }
  .filters { gap:6px; }
  .subtle { margin-left:auto; }
  header { flex-wrap:nowrap; }
}
@container (max-width:440px) {
  header { flex-wrap:wrap; gap:10px; }
  header p { font-size:12px; }
  h1 { font-size:24px; }
  .tabs { gap:6px 12px; margin-top:12px; }
  .tabs button { font-size:12px; gap:4px; }
  .filters { margin-block:12px; }
  .filters select,.filters button { padding-inline:6px; }
  .check { font-size:12px; }
}
@media(max-width:760px) { .inbox-view { padding:16px 14px 28px; } }
</style>
