<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../AppIcon.vue'
import MatchText from '../MatchText.vue'
import { useNotificationsStore, PAGE_SIZE } from '../../stores/notifications'
import type { Notification, NotificationKind } from '../../api/notifications'
import { notificationTarget } from '../../api/notificationTarget'

const store = useNotificationsStore()
const router = useRouter()
const kinds = {
  reminder: ['待办', '查看待办'], event_reminder: ['日程', '查看日程'], bill_reminder: ['账单', '查看账单'],
  ai_run: ['对话', '查看对话'], followup: ['跟进', '查看跟进'], research_watch: ['资料跟进', '查看资料跟进'],
} satisfies Record<NotificationKind, string[]>
function label(kind: string) { return kinds[kind as NotificationKind] ?? ['通知', '查看记录'] }
function link(item: Notification) { return notificationTarget(item.target_path, item.task_id) }
function timeLabel(value: string) {
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const year = d.getFullYear() === new Date().getFullYear() ? '' : d.getFullYear() + '-'
  return year + value.slice(5, 16).replace('T', ' ')
}
const panel = ref<HTMLDialogElement>()
const list = ref<HTMLUListElement>()
const input = ref<HTMLInputElement>()
const phrase = ref('')
const busy = computed(() => store.markingAll || store.markingRead.length > 0)
const filtered = computed(() => !!store.query || !!store.kind || store.unreadOnly)
const page = computed(() => Math.floor(store.offset / PAGE_SIZE) + 1)
let debounce: ReturnType<typeof setTimeout> | undefined
async function search(offset = 0) {
  clearTimeout(debounce)
  store.query = phrase.value.trim()
  store.actionError = null
  await store.search(offset)
  if (list.value) list.value.scrollTop = 0
}
function inputQuery() {
  clearTimeout(debounce)
  debounce = setTimeout(search, 180)
}
function reset() {
  phrase.value = ''
  store.kind = null
  store.unreadOnly = false
  void search()
  input.value?.focus()
}
async function mark(id?: number) {
  const current = list.value ? [...list.value.querySelectorAll('button.li-read')] : []
  const index = current.findIndex(button => button === document.activeElement)
  if (id === undefined) await store.markAllRead()
  else await store.markRead(id)
  await nextTick()
  if (!store.panelOpen || store.actionError || panel.value?.contains(document.activeElement)) return
  const remaining = list.value?.querySelectorAll<HTMLButtonElement>('button.li-read')
  const next = remaining?.[Math.min(index, remaining.length - 1)] ?? input.value
  next?.focus()
}
async function open(item: Notification) {
  if (busy.value || store.loading) return
  const origin = list.value
  const opened = await store.markRead(item.id, true)
  if (!opened || !store.panelOpen || (list.value && origin !== list.value)) return
  const target = link(opened)
  if (!target) {
    store.actionError = '原记录已删除，通知内容仍可查看。'
    return
  }
  store.closePanel()
  await router.push(target)
}
function refreshUnread() { void store.refreshUnread() }
watch(() => store.panelOpen, async visible => {
  clearTimeout(debounce)
  if (!visible) {
    panel.value?.close()
    return
  }
  phrase.value = ''
  await nextTick()
  if (store.panelOpen) panel.value?.showModal()
})
onMounted(() => window.addEventListener('zhishi:notifications-changed', refreshUnread))
onBeforeUnmount(() => {
  clearTimeout(debounce)
  window.removeEventListener('zhishi:notifications-changed', refreshUnread)
  panel.value?.close()
})
</script>

<template>
  <div class="bell-wrap">
    <button class="bell" :data-open="store.panelOpen" :aria-expanded="store.panelOpen" aria-haspopup="dialog"
      :aria-label="`通知（未读 ${store.unreadCount} 条）`" title="通知"
      @click="store.panelOpen ? store.closePanel() : store.openPanel()">
      <AppIcon name="bell" :size="17" />
      <span v-if="store.unreadCount > 0" class="badge">{{ store.unreadCount > 99 ? '99+' : store.unreadCount }}</span>
    </button>

    <dialog ref="panel" class="panel" aria-label="通知面板" @click.self="store.closePanel()"
      @cancel.prevent="store.closePanel()" @keydown.stop @keydown.esc.prevent="!$event.isComposing && store.closePanel()">
      <div v-if="store.panelOpen" class="inner">
        <header>
          <h2>通知</h2>
          <span class="unread" role="status">{{ store.unreadCount ? store.unreadCount + ' 条未读' : '全部已读' }}</span>
          <button v-if="store.unreadCount > 0 && !store.kind && !store.query && !phrase.trim()" class="read-all"
            :disabled="busy || store.loading" @click="mark()">{{ store.markingAll ? '标记中…' : '全部标为已读' }}</button>
          <button class="close" aria-label="关闭通知面板" @click="store.closePanel()"><AppIcon name="x" :size="17" /></button>
        </header>
        <div class="tools">
          <label class="query">
            <AppIcon name="search" :size="16" />
            <input ref="input" v-model="phrase" type="search" placeholder="搜索标题或内容" aria-label="搜索通知"
              autofocus @input="!$event.isComposing && inputQuery()" @keydown.enter="!$event.isComposing && search()" />
          </label>
          <div class="filters">
            <select v-model="store.kind" aria-label="通知类型" @change="search()">
              <option :value="null">全部类型</option>
              <option v-for="(names, kind) in kinds" :key="kind" :value="kind">{{ names[0] }}</option>
            </select>
            <label><input type="checkbox" v-model="store.unreadOnly" @change="search()" />只看未读</label>
            <button v-if="filtered" @click="reset">清除筛选</button>
          </div>
        </div>
        <p v-if="store.actionError" class="warn" role="alert">{{ store.actionError }}</p>
        <p v-if="store.error" role="alert" class="state">{{ store.error }} <button @click="search(store.offset)">重试</button></p>
        <ul v-else-if="store.notifications?.length" class="list" ref="list" :aria-busy="store.loading">
          <li v-for="n in store.notifications" :key="n.id" :data-unread="n.read_at == null">
            <div class="meta">
              <span v-if="n.read_at == null" class="dot" role="img" aria-label="未读"></span>
              <span>{{ label(n.kind)[0] }}</span>
              <time :datetime="n.remind_at">{{ timeLabel(n.remind_at) }}</time>
            </div>
            <h3><MatchText :text="n.title || '无标题通知'" :term="store.query" /></h3>
            <p v-if="n.body" class="body"><MatchText :text="n.body" :term="store.query" /></p>
            <div class="actions" v-if="link(n) || n.read_at == null || n.kind in kinds">
              <a v-if="link(n)" class="li-open" :href="router.resolve(link(n)!).href" @click.prevent="open(n)">
                {{ link(n)?.startsWith('/trash') ? '在回收站查看' : label(n.kind)[1] }}
              </a>
              <span v-else-if="n.kind in kinds" class="missing">原记录已删除</span>
              <button v-if="n.read_at == null" class="li-read" :disabled="busy || store.loading" @click="mark(n.id)">
                {{ store.markingRead.includes(n.id) ? '处理中…' : '标为已读' }}
              </button>
            </div>
          </li>
        </ul>
        <p v-else class="state" role="status">{{ store.loading ? '正在读取通知…' : store.unreadOnly && !store.unreadCount ? '没有未读通知' : filtered ? '没有符合条件的通知' : '暂无通知' }}</p>
        <footer v-if="!store.error && store.total > PAGE_SIZE && store.notifications?.length">
          <button :disabled="busy || store.loading || !store.offset" @click="search(store.offset - PAGE_SIZE)">上一页</button>
          <span role="status">{{ page }} / {{ Math.ceil(store.total / PAGE_SIZE) }} · 共 {{ store.total }} 条</span>
          <button :disabled="busy || store.loading || store.offset + PAGE_SIZE >= store.total" @click="search(store.offset + PAGE_SIZE)">下一页</button>
        </footer>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.bell-wrap,.bell,header,.filters,.filters label,.query,.meta,.actions,footer { display:flex; align-items:center; }
.bell-wrap,.bell { position:relative; }
.bell,.close { display:grid; place-items:center; width:32px; height:32px; color:var(--ink-2); border-radius:7px; }
.badge { position:absolute; right:-5px; top:-3px; min-width:16px; padding:3px 4px; font:600 10px/1 var(--mono); color:var(--btn-new-text); background:var(--btn-new-bg); border-radius:12px; }
.panel { width:min(416px,100vw - 24px); max-width:none; max-height:none; margin:54px 14px 0 auto; padding:0; color:var(--ink); background:var(--bg-raise); border:0; border-radius:12px; box-shadow:var(--shadow-panel); overflow:hidden; }
.panel::backdrop { background:rgba(24,18,14,.15); }
.inner { display:flex; flex-direction:column; max-height:min(720px,calc(100dvh - 70px)); }
header { gap:8px; padding:12px 14px 8px 18px; }
h2 { font:600 20px/1.4 var(--serif); }
.unread { margin-right:auto; font-size:12px; color:var(--ink-2); }
.tools { padding:0 16px 10px; border-bottom:1px solid var(--line-2); }
.query { min-height:36px; gap:8px; padding:5px 10px; border:1px solid var(--line-2); border-radius:7px; color:var(--ink-2); background:var(--bg-app); }
.query input { flex:1; min-width:0; color:var(--ink); background:transparent; font:13px var(--sans); border:0; outline:none; }
.query input::placeholder { color:var(--ink-3); }
.filters { gap:12px; margin-top:10px; flex-wrap:wrap; }
.filters label { cursor:pointer; gap:6px; font-size:13px; color:var(--ink-2); min-height:32px; }
input[type=checkbox] { accent-color:var(--amber); }
select { max-width:100%; font:13px var(--sans); color:var(--ink-2); padding:5px 9px; background:var(--bg-raise); border:1px solid var(--line-2); border-radius:7px; }
.panel button:not(.close),a { padding:5px 8px; min-height:30px; border-radius:7px; color:var(--ink-2); font:500 13px/1.55 var(--sans); }
a { color:var(--amber-soft); text-decoration:none; margin-left:-8px; }
.filters button,.li-read { margin-left:auto; }
button:not(:disabled):hover,a:hover { background:var(--ink-wash); color:var(--ink); }
button:disabled { opacity:.55; cursor:default; }
button:focus-visible,a:focus-visible,select:focus-visible,.query:focus-within,.filters label:has(:focus-visible) { outline:2px solid var(--amber); outline-offset:2px; }
.list { flex:1; min-height:0; overflow:auto; overscroll-behavior:contain; }
li { padding:14px 18px 10px; border-bottom:1px solid var(--line); overflow-wrap:anywhere; }
li:last-child { border:0; }
.meta { gap:7px; font-size:12px; color:var(--ink-3); }
time { margin-left:auto; font:11px var(--mono); }
.dot { width:7px; height:7px; background:var(--amber); border-radius:50%; }
h3 { margin:6px 0 4px; color:var(--ink-2); font:500 14px/1.55 var(--sans); }
[data-unread=true] h3 { color:var(--ink); font-weight:650; }
.body,.state,.warn { color:var(--ink-2); font-size:13px; line-height:1.7; white-space:pre-wrap; overflow-wrap:anywhere; }
.actions { margin-top:5px; }
.missing { font-size:12px; color:var(--ink-3); }
.state { padding:32px 16px 42px; text-align:center; }
.warn { color:var(--amber-soft); padding:8px 18px; }
footer { justify-content:space-between; padding:8px 12px; border-top:1px solid var(--line-2); color:var(--ink-2); font-size:12px; font-variant-numeric:tabular-nums; }
@media(max-width:380px) {
  .panel { margin-right:12px; }
  .filters { gap:5px; }
  .filters button { padding-inline:3px; }
  .tools { padding-inline:12px; }
}
@media(max-height:470px) {
  .panel { margin-top:8px; }
  .inner { max-height:calc(100dvh - 16px); }
  header { padding-block:4px; }
  .filters { margin-top:5px; }
}
</style>
