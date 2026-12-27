<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { conversationContext, exportConversation, type ConversationContext, type ReadingDirection } from '../../api/ai'
import { useTextLocator } from '../../composables/useTextLocator'
import { textMatches } from '../../utils/textMatches'
import AppIcon from '../AppIcon.vue'
import MessageCopy from './MessageCopy.vue'
import MarkdownContent from './MarkdownContent.vue'

const props = defineProps<{ cid: number; mid: number; term: string }>()
const emit = defineEmits<{ close: []; resume: [] }>()
const dialog = ref<HTMLDialogElement>()
const paper = ref<HTMLElement>()
const target = shallowRef<HTMLElement>()
const page = shallowRef<ConversationContext>()
const pending = ref<ReadingDirection>()
const error = ref('')
const raw = ref(false)
const exporting = ref(false)
const controller = new AbortController()
const { hits, hit, locate } = useTextLocator('conversation', paper, target, () => props.term, () => raw.value)

async function read(direction: ReadingDirection) {
  if (pending.value) return
  pending.value = direction
  error.value = ''
  try {
    const previous = page.value
    const ids = previous?.messages.map(row => row.id) ?? []
    const mid = direction === 'before' ? Math.min(...ids) : direction === 'after' ? Math.max(...ids) : props.mid
    const part = await conversationContext(props.cid, mid, direction, controller.signal)
    if (controller.signal.aborted) return
    const anchor = paper.value?.querySelector('article')
    const top = anchor?.getBoundingClientRect().top
    if (!previous) page.value = part
    else if (direction === 'before') {
      page.value = { ...previous, messages: [...part.messages, ...previous.messages], has_older: part.has_older }
    } else {
      page.value = { ...previous, messages: [...previous.messages, ...part.messages], has_newer: part.has_newer }
    }
    pending.value = undefined
    await nextTick()
    if (direction === 'around') {
      const found = paper.value?.querySelector<HTMLElement>('article[data-target=true]')
      if (found && paper.value) {
        paper.value.scrollTop += found.getBoundingClientRect().top - paper.value.getBoundingClientRect().top - 28
        target.value = found.querySelector<HTMLElement>('.message-text') ?? undefined
        // 命中链接地址或 Markdown 标记时，直接显示原文并定位。切换排版仍由读者控制。
        if (target.value && !textMatches(target.value, props.term).length) raw.value = true
      }
    } else if (direction === 'before' && paper.value && anchor && top != null) {
      paper.value.scrollTop += anchor.getBoundingClientRect().top - top
    }
  } catch (e) {
    if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : '消息加载失败'
  } finally { pending.value = undefined }
}

async function download() {
  if (!page.value) return
  exporting.value = true
  error.value = ''
  try { await exportConversation(props.cid, page.value.title) }
  catch (e) { error.value = e instanceof Error ? e.message : '会话导出失败' }
  finally { exporting.value = false }
}

function returnToMessage() {
  if (hits.value.length) locate(0)
  else target.value?.scrollIntoView({ block: 'center' })
}

onMounted(() => {
  dialog.value?.showModal()
  void read('around')
})
onBeforeUnmount(() => {
  controller.abort()
  dialog.value?.close()
})
</script>

<template>
  <Teleport to="body">
    <dialog class="conversation-reader" aria-label="消息前后文" ref="dialog" @cancel.prevent="emit('close')"
      @keydown.stop @click.self="emit('close')">
      <div class="sheet">
        <header>
          <button class="back" autofocus @click="emit('close')"><AppIcon name="chevron-down" :size="15" />返回</button>
          <h2 :title="page?.title">{{ page?.title ?? '消息前后文' }}</h2>
          <button v-if="page" :aria-pressed="raw" @click="raw = !raw">{{ raw ? '看排版' : '看原文' }}</button>
        </header>

        <div v-if="page" class="finder">
          <button class="keyword" title="回到匹配的消息" @click="returnToMessage">
            <AppIcon name="search" :size="14" /><span>{{ term }}</span>
          </button>
          <span class="meta" role="status">{{ hits.length ? (hit + 1) + ' / ' + hits.length : raw ? '原文' : '可在原文中查找' }}</span>
          <template v-if="hits.length > 1">
            <button aria-label="本条上一处" title="本条上一处" class="up" @click="locate(-1)"><AppIcon name="chevron-down" :size="15" /></button>
            <button aria-label="本条下一处" title="本条下一处" @click="locate(1)"><AppIcon name="chevron-down" :size="15" /></button>
          </template>
        </div>

        <section v-if="page" ref="paper" class="paper" tabindex="0" aria-label="历史消息">
          <button v-if="page.has_older" class="page" :disabled="!!pending" @click="read('before')">
            {{ pending === 'before' ? '正在加载…' : '查看更早的消息' }}
          </button>
          <article v-for="row in page.messages" :key="row.id" :data-target="row.id === mid">
            <div class="byline">
              <strong>{{ row.role === 'user' ? '我' : '知时' }}</strong>
              <time :datetime="row.created_at">{{ row.created_at.slice(0,16).replace('T',' ') }}</time>
              <MessageCopy :text="[row.text, row.question_text].filter(Boolean).join('\n\n')" />
            </div>
            <div class="message-text">
              <p v-for="(name, i) in row.attachments" :key="i" class="file"><AppIcon name="paperclip" :size="14" />{{ name }}</p>
              <div v-if="raw && row.text" class="source">{{ row.text }}</div>
              <MarkdownContent v-else-if="row.text" class="body" :content="row.text" />
              <p v-if="row.question_text" class="answers">{{ row.question_text }}</p>
              <p v-if="!row.text && !row.question_text && !row.attachments.length" class="meta">这条消息没有正文</p>
            </div>
          </article>
          <button v-if="page.has_newer" class="page" :disabled="!!pending" @click="read('after')">
            {{ pending === 'after' ? '正在加载…' : '查看后续消息' }}
          </button>
        </section>
        <p v-else-if="pending" class="notice" role="status">正在读取前后文…</p>
        <p v-if="error" role="alert" class="notice warn">
          {{ error }} <button v-if="!page" @click="read('around')">重试</button>
        </p>
        <footer v-if="page">
          <button :disabled="exporting" title="导出整段会话的正文、问答、时间和附件名" @click="download">
            <AppIcon name="download" :size="15" />{{ exporting ? '正在导出…' : '导出 Markdown' }}
          </button>
          <button class="primary" @click="emit('resume')">继续此会话</button>
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.conversation-reader {
  padding:0; margin:auto; width:min(728px, 100vw - 24px); max-width:none; max-height:none;
  color:var(--ink); background:var(--bg-raise); border:1px solid var(--line-2);
  box-shadow:var(--shadow-panel); border-radius:var(--radius-l); overflow:hidden;
}
.conversation-reader::backdrop { background:var(--overlay-backdrop); }
.sheet { display:flex; flex-direction:column; max-height:min(840px, 100dvh - 32px); }
header, footer, .finder, .byline, button, .file { display:flex; align-items:center; gap:8px; }
header, footer, .finder { flex:none; padding:12px 20px; }
header, .finder { border-bottom:1px solid var(--line); }
button {
  padding:6px 10px; min-height:32px; border-radius:var(--radius-s); color:var(--ink-2);
  font:13px/1.45 var(--sans); white-space:nowrap; justify-content:center;
}
button:hover:not(:disabled), button[aria-pressed=true] { color:var(--ink); background:var(--nav-hover-bg); }
button:disabled { opacity:.6; cursor:wait; }
.back svg { transform:rotate(90deg); }
h2, .keyword span { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
h2 { flex:1; min-width:0; font:600 18px/1.45 var(--serif); }
.finder { padding-block:6px; gap:4px; }
.finder .keyword { min-width:0; margin-right:auto; color:var(--amber-soft); }
.keyword svg { flex:none; }
.finder .up svg { transform:rotate(180deg); }
.meta, time { color:var(--ink-3); font:12px/1.6 var(--mono); }
.finder .meta { white-space:nowrap; }
.paper { min-height:0; padding:8px 24px; overflow:auto; overscroll-behavior:contain; overflow-anchor:none; }
article { padding:16px 20px 20px; overflow-wrap:anywhere; border-left:3px solid transparent; }
article + article { border-top:1px solid var(--line); }
article[data-target=true] { border-left-color:var(--amber); background:var(--glow-ring); }
.byline { margin-bottom:8px; }
.byline strong { font:600 14px/1.5 var(--sans); color:var(--ink-2); }
.byline .message-copy { margin-left:auto; }
.source { font:14px/1.8 var(--mono); white-space:pre-wrap; overflow-wrap:anywhere; }
.answers { font:14px/1.8 var(--sans); white-space:pre-wrap; }
.answers:not(:first-child) { margin-top:8px; }
.message-text :deep(::highlight(conversation-found)) { background:var(--amber-ring); color:var(--ink); }
.message-text :deep(::highlight(conversation-current)) { background:var(--btn-new-bg); color:var(--btn-new-text); }
.file { margin-bottom:6px; font:13px/1.6 var(--sans); color:var(--amber-dim); }
.file svg { flex:none; }
.page { margin:12px auto; color:var(--amber-soft); }
.notice { padding:20px 24px; font-size:14px; color:var(--ink-2); }
.warn { color:var(--terra-soft); }
footer { border-top:1px solid var(--line); justify-content:space-between; }
footer .primary { padding:8px 16px; font-weight:600; color:var(--btn-new-text); background:var(--btn-new-bg); }
footer .primary:hover:not(:disabled) { color:var(--btn-new-text); background:var(--btn-new-bg-hover); }
@media(max-width:540px), (max-height:520px) {
  header, footer { padding:8px; gap:4px; }
  h2 { font-size:16px; }
  button { padding:6px; }
  .finder { padding:4px 8px; }
  .paper { padding:4px 8px; }
  article { padding:12px 10px; }
  .byline { gap:6px; }
  .file, .source { font-size:13px; }
}
</style>
