<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { SearchHit, SearchScope } from '../../api/search'
import { useLocalSearch } from '../../composables/useLocalSearch'
import { getFocusFormControl } from '../../composables/hotkeyPorts'
import { useJournalStore } from '../../stores/journal'
import { useHelpStore } from '../../stores/help'
import { useReportsStore } from '../../stores/reports'
import { useInboxStore } from '../../stores/inbox'
import { useLibraryStore } from '../../stores/library'
import { hitTarget, matchingLinks, pageLinks, resultSections, scopes, sources, type SearchOption } from '../../utils/searchTargets'
import AppIcon from '../AppIcon.vue'
import MatchText from '../MatchText.vue'

const props = defineProps<{ open: boolean }>()
const ConversationReader = defineAsyncComponent(() => import('../chat/ConversationReader.vue'))
const message = ref<SearchHit>()
const emit = defineEmits<{ close: []; shortcuts: []; navigate: [] }>()
const router = useRouter()
const journal = useJournalStore()
const dialog = ref<HTMLDialogElement>()
const input = ref<HTMLInputElement>()
const list = ref<HTMLElement>()
const query = ref('')
const scope = ref<SearchScope>('all')
const search = useLocalSearch(query, scope)
const { term, groups, pending, failed, more } = search
const links = pageLinks(router.options.routes)
const results = computed(() => resultSections(
  scope.value === 'all' ? matchingLinks(links, term.value) : [],
  groups.value, scope.value === 'all', term.value,
))
const total = computed(() => groups.value.reduce((n, group) => n + group.total, 0))
const active = ref(0)
const activeRow = computed(() => results.value.items[active.value])
const optionId = (index: number) => 'local-record-' + index
const live = computed(() => {
  if (pending.value) return '正在搜索…'
  if (failed.value) return '搜索未完成'
  if (!term.value || !results.value.items.length) {
    return scope.value === 'journal' ? '草稿可在日记本里搜索' : '只搜索本机'
  }
  return total.value ? '找到 ' + total.value + ' 条记录' : '找到 ' + results.value.items.length + ' 个入口'
})
function reveal() {
  list.value?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' })
}
function focusInput(select = false) {
  input.value?.focus({ preventScroll: true })
  if (select) input.value?.select()
}
watch(() => props.open, async open => {
  if (!open) {
    message.value = undefined
    dialog.value?.close()
    return
  }
  await nextTick()
  dialog.value?.showModal()
  focusInput(true)
  const lastKey = activeRow.value?.key
  const previous = term.value
  const kind = scope.value
  if (previous) await search.refresh()
  if (!props.open || previous !== term.value || kind !== scope.value) return
  active.value = Math.max(0, results.value.items.findIndex(row => row.key === lastKey))
  await nextTick()
  reveal()
}, { immediate: true })
onBeforeUnmount(() => dialog.value?.close())
watch([term, scope], () => {
  active.value = 0
  if (list.value) list.value.scrollTop = 0
})
function narrow(kind: SearchScope) {
  scope.value = kind
  focusInput()
}
function clear() {
  query.value = ''
  focusInput()
}
function readHelp() {
  emit('close')
  useHelpStore().openGuide('usage', 0, term.value)
}
async function fullText() {
  useLibraryStore().incoming = { term: term.value }
  emit('navigate')
  emit('close')
  await router.push('/library')
}
async function loadNext() {
  const count = results.value.items.length
  await search.nextPage()
  if (results.value.items.length > count) {
    active.value = count
    focusInput()
    await nextTick()
    reveal()
  }
}
async function choose(row: SearchOption) {
  if (row.type === 'more') return narrow(row.kind)
  if (row.type === 'record' && row.kind === 'chat' && row.hit.message_id) {
    message.value = row.hit
    return
  }
  if (row.type === 'timer') {
    emit('close')
    await nextTick()
    getFocusFormControl()?.history(row.mode)
    return
  }
  if (row.type === 'record' && row.kind === 'journal') journal.historyQuery = term.value
  if (row.type === 'record' && row.kind === 'inbox') {
    useInboxStore().incoming = { id: Number(row.hit.id), term: term.value }
  }
  if (row.type === 'record' && row.kind === 'report') {
    useReportsStore().incoming = { id: Number(row.hit.id), term: term.value }
  }
  const target = row.type === 'link' ? row.link.target : hitTarget(row.kind, row.hit)
  emit('navigate')
  emit('close')
  await router.push(target)
}
async function resumeChat() {
  if (!message.value) return
  const target = hitTarget('chat', message.value)
  emit('navigate')
  emit('close')
  await router.push(target)
}
async function openSelected() {
  const q = term.value
  if (!activeRow.value && pending.value) await search.refresh()
  if (props.open && q === term.value && activeRow.value) await choose(activeRow.value)
}
function handleKey(event: KeyboardEvent) {
  if (event.isComposing) return
  const { key } = event
  if (key === 'Escape') {
    event.preventDefault()
    emit('close')
  } else if (event.ctrlKey && key.toLowerCase() === 'k') {
    event.preventDefault()
    focusInput(true)
  } else if (event.target === input.value) {
    if (key === 'Enter' && term.value && scope.value === 'file' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault()
      void fullText()
    } else if (key === 'Enter') {
      event.preventDefault()
      if (!activeRow.value && failed.value) void search.retry()
      else void openSelected()
    } else if (key === 'ArrowDown' || key === 'ArrowUp') {
      event.preventDefault()
      const n = results.value.items.length
      if (!n) return
      if (key === 'ArrowDown' && active.value === n - 1 && more.value) {
        if (!pending.value) void loadNext()
        return
      }
      active.value = (active.value + (key === 'ArrowDown' ? 1 : -1) + n) % n
      void nextTick(reveal)
    }
  }
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="quick-search" aria-label="搜索本机记录" @keydown.stop="handleKey"
      @cancel.prevent="emit('close')" @click.self="emit('close')">
      <div v-if="open" class="window">
        <div class="search-entry">
          <AppIcon name="search" :size="20" />
          <input ref="input" v-model="query" role="combobox" aria-label="搜索本机记录" autocomplete="off" spellcheck="false"
            aria-autocomplete="list" aria-expanded="true" aria-controls="local-results"
            :aria-activedescendant="activeRow ? optionId(active) : undefined"
            :placeholder="sources[scope].placeholder" />
          <button v-if="query" class="clear" aria-label="清空搜索" @click="clear"><AppIcon name="x" :size="15" /></button>
          <button class="exit" aria-label="关闭搜索" title="关闭搜索" @click="emit('close')">Esc</button>
        </div>
        <div class="scopes" role="group" aria-label="搜索范围">
          <button v-for="kind in scopes" :key="kind" :aria-pressed="scope === kind" @click="narrow(kind)">
            {{ sources[kind].label }}
          </button>
        </div>
        <div ref="list" class="scroll">
          <div id="local-results" role="listbox" aria-label="搜索结果" :aria-busy="pending">
            <section v-for="block in results.sections" :key="block.label" role="group" :aria-label="block.label">
              <h3>{{ !term ? '快速打开' : block.label }}<span v-if="block.total">{{ block.total }}</span></h3>
              <div v-for="(row, i) in block.items" :id="optionId(block.start + i)" :key="row.key"
                class="option" role="option" :aria-selected="active === block.start + i"
                @mousemove="active = block.start + i" @click="active = block.start + i; choose(row)">
                <template v-if="row.type === 'link'">
                  <AppIcon :name="row.link.icon" :size="16" />
                  <span class="copy"><MatchText :text="row.link.title" :term="term" /></span>
                  <kbd v-if="row.link.shortcut">{{ row.link.shortcut }}</kbd>
                  <span v-else-if="row.link.detail" class="meta">{{ row.link.detail }}</span>
                </template>
                <template v-else-if="row.type === 'timer'">
                  <AppIcon name="timer" :size="16" />
                  <span class="copy"><MatchText :text="row.title" :term="term" /></span>
                  <span class="meta">打开窗口</span>
                </template>
                <span v-else-if="row.type === 'more'" class="expand">查看全部 {{ row.total }} 条{{ sources[row.kind].label }}</span>
                <template v-else>
                  <AppIcon :name="sources[row.kind].icon" :size="16" />
                  <span class="copy">
                    <span class="name"><MatchText :text="row.hit.title" :term="term" :context="14" /></span>
                    <span v-if="row.hit.excerpt" class="excerpt">
                      <template v-if="row.kind !== 'journal'">{{ row.hit.field }} · </template><MatchText :text="row.hit.excerpt" :term="term" />
                    </span>
                  </span>
                  <span class="meta">
                    <span v-if="row.hit.detail"><MatchText :text="row.hit.detail" :term="term" /></span>
                    <time v-if="row.kind !== 'journal' && row.hit.day">{{ [row.hit.day, row.hit.clock].filter(Boolean).join(' ') }}</time>
                  </span>
                </template>
              </div>
            </section>
          </div>
          <div v-if="failed" class="message" role="alert">没能读取本机记录<button @click="search.retry()">重试</button></div>
          <div v-else-if="pending && !results.items.length" class="pending" aria-hidden="true" />
          <button v-else-if="more" class="more" :disabled="pending" @click="loadNext">查看更多结果</button>
          <div v-else-if="!results.items.length" class="message">
            <template v-if="!term">输入关键词查找{{ sources[scope].label }}</template>
            <template v-else>
              <p>没有匹配的{{ scope === 'all' ? '记录' : sources[scope].label }}</p>
              <button v-if="scope !== 'all'" @click="narrow('all')">搜索全部</button>
              <button v-else @click="readHelp">在使用教程中查找</button>
            </template>
          </div>
        </div>
        <footer>
          <span role="status">{{ live }}</span>
          <button v-if="scope === 'file' && term" class="full-text" @click="fullText">搜正文 <kbd>Ctrl+Enter</kbd></button>
          <template v-else>
            <span v-if="results.items.length" class="keys"><kbd>↑↓</kbd>选择<kbd>Enter</kbd>打开</span>
            <button @click="emit('close'); emit('shortcuts')">键盘快捷键</button>
          </template>
        </footer>
      </div>
    </dialog>
  </Teleport>
  <ConversationReader v-if="open && message?.message_id" :cid="message.id" :mid="message.message_id" :term="term"
    @close="message = undefined" @resume="resumeChat" />
</template>

<style scoped>
.quick-search {
  width: min(688px, 100vw - 32px);
  max-width: none;
  max-height: none;
  margin: min(11vh, 96px) auto auto;
  padding: 0;
  border: 0;
  border-radius: var(--radius-l);
  background: var(--bg-raise);
  color: var(--ink);
  box-shadow: var(--shadow-panel);
  overflow: hidden;
}
.quick-search::backdrop { background: var(--overlay-backdrop); }
.window { display: flex; flex-direction: column; max-height: min(680px, 82dvh); }
.search-entry, .scopes, footer, .keys, .option, .meta { display: flex; align-items: center; }
.search-entry { gap: 12px; padding: 14px 20px 8px; color: var(--ink-2); }
.search-entry input {
  flex: 1; min-width: 0; height: 36px; outline: none; border: none; color: var(--ink);
  background: transparent; font: 16px/1.5 var(--sans); caret-color: var(--amber-soft);
}
.search-entry input::placeholder { color: var(--ink-3); }
.search-entry:focus-within > svg { color: var(--amber-soft); }
button { border-radius: var(--radius-s); }
button:focus-visible { outline: 2px solid var(--amber); outline-offset: 1px; }
.clear { display: grid; place-items: center; width: 28px; height: 28px; color: var(--ink-2); }
.exit, kbd, time { font: 11.5px/1.5 var(--mono); }
.exit, kbd { color: var(--ink-3); }
.exit { padding: 3px 8px; border: 1px solid var(--line-2); }
.scopes { flex: none; flex-wrap: wrap; gap: 4px; padding: 0 14px 12px; border-bottom: 1px solid var(--line); }
.scopes button { flex: 1 0 44px; min-height: 32px; padding: 4px 6px; font-size: 13px; color: var(--ink-2); white-space:nowrap; }
.scopes button:hover, .clear:hover, .exit:hover, .more:hover { background: var(--ink-wash); }
.scopes button[aria-pressed="true"] { color: var(--amber-soft); font-weight: 600; background: var(--amber-wash-strong); }
.scroll { min-height: 0; padding: 0 10px 10px; overflow: auto; overscroll-behavior: contain; scroll-padding-block: 8px; }
section + section { margin-top: 4px; padding-top: 4px; border-top: 1px solid var(--line); }
h3 { margin: 0; padding: 14px 12px 6px; font: 600 12px/1.5 var(--sans); color: var(--ink-3); }
h3 span { margin-left: 8px; font: 12px var(--mono); }
.option { gap: 12px; padding: 9px 12px; font-size: 14px; line-height: 1.5; cursor: pointer; border-radius: var(--radius-s); }
.option > svg { flex: none; color: var(--ink-3); }
.option[aria-selected="true"] { background: var(--amber-wash-strong); }
.option[aria-selected="true"] > svg, .expand { color: var(--amber-soft); }
.copy { flex: 1; min-width: 0; }
.copy, .name, .excerpt { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.excerpt { font: 12.5px/1.6 var(--sans); color: var(--ink-2); padding-top: 2px; }
.meta { flex: none; flex-direction: column; align-items: flex-end; gap: 2px; color: var(--ink-3); font-size: 12px; }
.expand { margin-left: 28px; font-size: 12.5px; }
.pending { height: 96px; }
.message { padding: 32px 0 24px; color: var(--ink-2); text-align: center; font-size: 13px; }
.message button, .more { display: block; color: var(--amber-soft); margin: 6px auto 0; padding: 8px 12px; font-size: 13px; }
footer { flex: none; gap: 16px; padding: 8px 20px; background: var(--bg-app); font-size: 12px; color: var(--ink-3); border-top: 1px solid var(--line); }
footer [role="status"] { flex: 1; }
footer .full-text { color:var(--amber-soft); }
footer .full-text kbd { margin-left:6px; font:11px var(--mono); }
footer button { color: var(--ink-2); font-size: inherit; padding-block: 6px; }
footer button:hover, .message button:hover { color: var(--amber-soft); text-decoration: underline; }
.keys { gap: 6px; }
.keys kbd { font-size: 11.5px; color: var(--ink-2); }
.keys kbd + kbd { margin-left: 6px; }
@media (max-width: 700px) {
  .scopes { display:grid; grid-template-columns:repeat(7,minmax(0,1fr)); }
}
@media (max-width: 550px) {
  .keys { display: none; }
  .scopes { grid-template-columns:repeat(5,minmax(0,1fr)); }
  .scopes button { padding-inline: 2px; }
  .option { gap: 8px; }
  .meta { max-width: 100px; overflow-wrap: anywhere; text-align: right; }
}
</style>
