<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { readMaterial, saveReadingPosition, searchMaterials, type MaterialRead, type ReaderStart } from '../api/materials'
import { useTextLocator } from '../composables/useTextLocator'
import { useLibraryStore } from '../stores/library'
import AppIcon from './AppIcon.vue'
import MessageCopy from './chat/MessageCopy.vue'
import MaterialGrid from './MaterialGrid.vue'

const props = defineProps<ReaderStart>()
const emit = defineEmits<{ close: []; indexed: [] }>()
const library = useLibraryStore()
const dialog = ref<HTMLDialogElement>()
const paper = ref<HTMLElement>()
const selected = ref<HTMLElement>()
const input = ref<HTMLInputElement>()
const data = shallowRef<MaterialRead>()
const query = ref(props.terms?.join(' ') ?? '')
const terms = shallowRef(props.quote ? [props.quote] : props.terms ?? [])
const matches = shallowRef(props.quote ? [props.part ?? 1] : props.parts ?? [])
const jump = ref(props.part ?? 1)
const busy = ref(false)
const error = ref('')
const note = ref('')
const positionError = ref('')
const controller = new AbortController()
const first = computed(() => data.value?.parts[0].part ?? 1)
const last = computed(() => data.value?.parts[data.value.parts.length - 1].part ?? first.value)
const index = computed(() => matches.value.indexOf(first.value))
const table = computed(() => data.value?.parts.some(p => p.first_row))
const showSource = ref(!!props.quote)
const { hits, hit, locate } = useTextLocator('material', paper, selected, () => terms.value, () => [data.value, showSource.value])
const cell = computed(() => hits.value[hit.value]?.startContainer.parentElement?.closest('td')?.title)

function clearSearch() {
  query.value = ''
  terms.value = []
  matches.value = []
  note.value = ''
}
function pick(el: unknown) { selected.value = el as HTMLElement | undefined }

let saving = Promise.resolve()
let lastPart: number | undefined
function remember(part: number) {
  const doc = data.value?.document
  if (!doc || doc.total_parts === 1 || part === lastPart) return
  lastPart = part
  saving = saving.then(async () => {
    try {
      const saved = await saveReadingPosition(doc.file_id, { part, revision: doc.revision })
      library.positions[doc.file_id] = saved
      positionError.value = ''
    } catch (e) {
      positionError.value = e instanceof Error ? e.message : '阅读位置未保存'
    }
  })
}
function rememberVisible() {
  if (!paper.value || busy.value || !data.value) return
  const top = paper.value.getBoundingClientRect().top + 48
  const articles = Array.from(paper.value.querySelectorAll('article'))
  const i = articles.findIndex(el => el.getBoundingClientRect().bottom > top)
  if (i >= 0) remember(data.value.parts[i].part)
}

async function turn(part: number, revision = data.value?.document.revision, backwards = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await readMaterial(props.fileId, part, revision, controller.signal)
    if (controller.signal.aborted) return
    if (result.document.revision !== data.value?.document.revision) lastPart = result.reading_part ?? 1
    data.value = result
    jump.value = part
    if (paper.value) paper.value.scrollTop = 0
    remember(part)
    await nextTick()
    if (backwards && hits.value.length) locate(-1)
  } catch (e) {
    if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : '原文读取失败'
  } finally { busy.value = false }
}

async function search() {
  const value = query.value.trim()
  if (!value || busy.value) return
  busy.value = true
  note.value = ''
  try {
    const result = await searchMaterials({ query: value, file_id: props.fileId }, controller.signal)
    if (controller.signal.aborted || value !== query.value.trim()) return
    const match = result.hits[0]
    matches.value = match?.parts ?? []
    terms.value = result.terms
    if (!match) {
      note.value = result.errors[0]?.error ?? '已保存的正文中没有匹配片段'
      return
    }
    busy.value = false
    await turn(match.parts[0], match.revision)
  } catch (e) {
    if (!controller.signal.aborted) note.value = e instanceof Error ? e.message : '查找未完成'
  } finally { busy.value = false }
}

function step(direction: -1 | 1) {
  const parts = matches.value
  if (busy.value || !parts.length) return
  const next = hit.value + direction
  if (index.value >= 0 && (parts.length === 1 || (next >= 0 && next < hits.value.length))) {
    locate(direction)
    return
  }
  const part = direction > 0 ? parts.find(n => n > first.value) ?? parts[0]
    : [...parts].reverse().find(n => n < first.value) ?? parts[parts.length - 1]
  void turn(part, undefined, direction < 0)
}

function keydown(e: KeyboardEvent) {
  if (e.isComposing) return
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
    e.preventDefault()
    input.value?.focus()
    input.value?.select()
  } else if ((e.key === 'F3' || (e.key === 'Enter' && e.target === input.value)) && matches.value.length) {
    e.preventDefault()
    step(e.shiftKey ? -1 : 1)
  }
}

function startOver() {
  clearSearch()
  data.value = undefined
  void turn(1)
}
onMounted(() => {
  dialog.value?.showModal()
  void turn(jump.value, props.revision).then(() => {
    if (!controller.signal.aborted) emit('indexed')
  })
})
onBeforeUnmount(() => {
  controller.abort()
  dialog.value?.close()
})
</script>

<template>
  <Teleport to="body">
    <dialog class="material-reader" ref="dialog" aria-label="材料原文" @keydown.stop="keydown"
      @cancel.prevent="emit('close')" @click.self="emit('close')">
      <div class="reader-sheet">
        <header>
          <button autofocus @click="emit('close')" class="back"><AppIcon name="chevron-down" :size="15" />返回</button>
          <h2 :title="data?.document.name">{{ data?.document.name || '阅读原文' }}</h2>
          <button v-if="table" class="format" @click="showSource = !showSource">{{ showSource ? '查看表格' : '查看原文' }}</button>
          <span v-if="data" class="meta chars">{{ data.document.indexed_chars.toLocaleString() }} 字符</span>
        </header>
        <template v-if="data">
          <form class="finder" @submit.prevent="search">
            <AppIcon name="search" :size="15" />
            <input ref="input" v-model="query" maxlength="200" type="search" aria-label="在本材料中查找"
              placeholder="在本材料中查找 · Ctrl+F" @input="terms = []; matches = []; note = ''" />
            <template v-if="matches.length">
              <span v-if="index >= 0" role="status" class="meta">
                {{ props.quote && !query ? '引文' : `匹配段 ${index + 1}/${matches.length}` }}
                <span v-if="hits.length > 1" class="place">第 {{ hit + 1 }}/{{ hits.length }} 处</span>
                <span v-if="cell" class="place">{{ cell }}</span>
              </span>
              <span v-else class="meta">共 {{ matches.length }} 段</span>
              <button type="button" class="up" :disabled="busy" aria-label="上一处" title="上一处 · Shift+Enter" @click="step(-1)"><AppIcon name="chevron-down" :size="16"/></button>
              <button type="button" :disabled="busy" aria-label="下一处" title="下一处 · Enter" @click="step(1)"><AppIcon name="chevron-down" :size="16"/></button>
            </template>
            <button v-else :disabled="busy || !query.trim()">查找</button>
          </form>
          <p v-if="note" role="status" class="notice">{{ note }}</p>
        </template>
        <div v-if="error" class="notice warn" role="alert">{{ error }}
          <button :disabled="busy" @click="startOver">从最新版本重新读取</button>
        </div>
        <p v-if="positionError" role="alert" class="notice warn">{{ positionError }}</p>
        <div v-if="data" ref="paper" class="paper" tabindex="0" aria-label="原文片段" :aria-busy="busy" @scrollend="rememberVisible">
          <details v-if="data.document.partial || data.document.warnings.length" class="warn">
            <summary>仅显示已保存的内容 · 查看解析提示</summary>
            <p v-for="(warning,i) in data.document.warnings" :key="i">{{ warning }}</p>
          </details>
          <article v-for="(part, i) in data.parts" :key="part.part">
            <div class="part-meta">
              <span>片段 {{ part.part }}</span>
              <MessageCopy :text="part.text" :label="'复制片段 ' + part.part" caption="原文" />
              <MessageCopy :text="part.text + '\n\n—— ' + part.citation" :label="'复制片段 ' + part.part + ' 和出处'" caption="带出处" />
            </div>
            <div class="text" :ref="i === 0 ? pick : undefined">
              <h3>{{ part.location }}</h3>
              <MaterialGrid v-if="part.first_row && !showSource" :text="part.text" :start="part.first_row" :label="part.location"/>
              <pre v-else>{{ part.text }}</pre>
            </div>
          </article>
        </div>
        <p v-else-if="busy" role="status" class="notice">正在读取原文…</p>
        <footer v-if="data">
          <button :disabled="busy || first === 1" @click="turn(Math.max(1, first-3))">上一组</button>
          <form class="jump" @submit.prevent="turn(jump)">
            <label>片段 <input v-model.number="jump" aria-label="跳至片段" type="number" min="1" required :max="data.document.total_parts" /> / {{ data.document.total_parts }}</label>
            <button :disabled="busy">跳转</button>
          </form>
          <button :disabled="busy || !data.next_call" @click="turn(last + 1)">下一组</button>
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.material-reader {
  width:min(760px, 100vw - 24px); max-width:none; max-height:none; overflow:hidden;
  margin:auto; padding:0; color:var(--ink); background:var(--bg-raise); border:1px solid var(--line-2);
  border-radius:var(--radius-l); box-shadow:var(--shadow-panel);
}
.material-reader::backdrop { background:var(--overlay-backdrop); }
.reader-sheet { height:min(860px, 100dvh - 32px); display:flex; flex-direction:column; }
header,.finder,.part-meta,footer,.jump,button { display:flex; align-items:center; gap:8px; }
header,.finder,footer { flex:none; padding:10px 18px; }
header,.finder { border-bottom:1px solid var(--line); }
h2 { min-width:0; flex:1; font:600 18px/1.5 var(--serif); overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.meta,.part-meta { color:var(--ink-3); font:12px/1.6 var(--mono); }
button { color:var(--ink-2); font:13px/1.4 var(--sans); min-height:32px; padding:5px 9px; border-radius:var(--radius-s); white-space:nowrap; }
button:hover:not(:disabled) { background:var(--ink-wash); color:var(--ink); }
button:disabled { opacity:.46; cursor:default; }
.back svg { transform:rotate(90deg); }
.up svg { transform:rotate(180deg); }
.finder { background:var(--bg-app); color:var(--amber-soft); padding-block:6px; gap:4px; }
.finder>svg { flex:none; margin-inline:6px; }
.finder .meta { display:flex; flex-wrap:wrap; justify-content:center; column-gap:10px; }
.place { white-space:nowrap; }
.format { flex:none; font-size:13px; color:var(--amber-soft); }
input { color:var(--ink); border-radius:var(--radius-s); font:13px/1.6 var(--sans); }
.finder input { flex:1; min-width:72px; padding:5px; background:none; border:0; }
.finder button { padding-inline:7px; }
.notice, details { font:13px/1.65 var(--sans); color:var(--ink-2); overflow-wrap:anywhere; }
.notice { padding:10px 22px; }
.warn { color:var(--terra-soft); }
details { padding:12px 0; }
summary { cursor:pointer; }
.paper { overflow:auto; overscroll-behavior:contain; overflow-anchor:none; min-height:0; flex:1; padding:0 clamp(16px,5vw,44px); }
article { padding:22px 0 28px; overflow-wrap:anywhere; }
article + article { border-top:1px solid var(--line-2); }
.part-meta span { margin-right:auto; }
h3 { margin-bottom:10px; color:var(--amber-soft); font:600 15px/1.6 var(--serif); }
pre { white-space:pre-wrap; overflow-wrap:anywhere; font:15px/1.9 var(--sans); }
.text :deep(::highlight(material-found)) { color:var(--ink); background:var(--amber-ring); }
.text :deep(::highlight(material-current)) { color:var(--btn-new-text); background:var(--btn-new-bg); }
footer { border-top:1px solid var(--line); justify-content:space-between; }
.jump { font:12px/1.5 var(--mono); color:var(--ink-2); }
.jump input { font:inherit; width:66px; background:var(--bg-sink); padding:5px 4px 5px 8px; border:1px solid var(--line-2); }
.jump button { color:var(--amber-soft); }
button:focus-visible,input:focus-visible,summary:focus-visible { outline:2px solid var(--amber); outline-offset:1px; }
@media (max-width:520px) {
  .reader-sheet { height:calc(100dvh - 20px); }
  header,footer,.finder { padding:6px 10px; gap:4px; }
  .chars,.finder>svg { display:none; }
  .jump { gap:4px; }
  .jump input { width:48px; padding-left:4px; }
  .meta,.jump { font-size:11.5px; }
  .finder .meta { flex-shrink:1; text-align:center; max-width:46%; }
  button,.finder button { padding-inline:5px; }
  pre { font-size:14px; }
}
</style>
