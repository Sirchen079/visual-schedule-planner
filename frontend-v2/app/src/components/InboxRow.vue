<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { InboxItem } from '../api/inbox'
import { changedTarget, describeProposal, labels, openQuestion, sourceLink, states, targetLink } from '../utils/inbox'
import AppIcon from './AppIcon.vue'
import MatchText from './MatchText.vue'

const props = defineProps<{ row: InboxItem; term: string; busy: boolean; focused: boolean }>()
const emit = defineEmits<{
  edit: []; apply: []; reject: []; restore: []; open: [type:'source' | 'target']
}>()
const described = computed(() => describeProposal(props.row.proposal))
const kind = computed(() => props.row.proposal.kind)
const issue = computed(() => openQuestion(props.row))
const needsEdit = computed(() => !!props.row.uncertainty.trim() || !!issue.value)
const changed = computed(() => changedTarget(props.row))
const hasSource = computed(() => sourceLink(props.row))
const hasTarget = computed(() => targetLink(props.row))
const original = ref<HTMLElement>()
const notes = ref<HTMLElement>()
const expanded = ref(false)
const sourceMatch = computed(() => !!props.term && props.row.source_excerpt.toLowerCase().includes(props.term.toLowerCase()))
const long = computed(() => props.row.source_excerpt.length > 126 || props.row.source_excerpt.split('\n').length > 3)
const preview = computed(() => {
  const value = props.row.source_excerpt
  if (!long.value || expanded.value) return value
  const start = sourceMatch.value ? Math.max(0, value.toLowerCase().indexOf(props.term.toLowerCase()) - 28) : 0
  const end = start + Math.max(126, props.term.length + 56)
  return (start ? '…' : '') + value.slice(start, end).replace(/\s+/g, ' ') + (end < value.length ? '…' : '')
})
watch([() => props.row.id, () => props.term, () => props.focused], () => {
  expanded.value = props.focused && sourceMatch.value
}, { immediate: true })
watch([original, notes, expanded, () => props.term, () => props.row.version], async () => {
  await nextTick()
  for (const block of [notes.value, original.value]) {
    if (!block) continue
    const mark = block.querySelector('mark')
    block.scrollTop = mark ? block.scrollTop + mark.getBoundingClientRect().top
      - block.getBoundingClientRect().top - block.clientHeight / 2 : 0
  }
}, { flush: 'post' })
</script>

<template>
  <article class="inbox-row" :data-inbox-id="row.id" tabindex="-1" :aria-label="described.title">
    <div class="meta">
      <span class="kind"><AppIcon :name="kind === 'event' ? 'calendar' : kind === 'ledger' ? 'ledger' : 'board'" :size="15" />{{ labels[kind] }}</span>
      <span :class="{ completed: row.status === 'applied' }">{{ states[row.status] }}</span>
      <time :datetime="row.updated_at">{{ row.updated_at.slice(0, 16).replace('T', ' ') }}</time>
    </div>
    <h2><MatchText :text="described.title" :term="term" /></h2>
    <p class="summary"><MatchText :text="described.detail" :term="term" /></p>
    <p v-if="row.proposal.data.notes" ref="notes" class="notes" tabindex="0" aria-label="备注"><MatchText :text="row.proposal.data.notes" :term="term" /></p>
    <div v-if="needsEdit && row.status !== 'applied'" class="question">
      <strong>需要核对</strong>
      <p v-if="row.uncertainty"><MatchText :text="row.uncertainty" :term="term" /></p>
      <p v-if="issue">{{ issue }}</p>
    </div>
    <div class="evidence">
      <div class="byline">
        <button v-if="hasSource" class="link" type="button" @click="emit('open', 'source')" :disabled="busy">
          <AppIcon name="paperclip" :size="14" />
          <span><MatchText :text="row.source_name" :term="term" />{{ row.source_state === 'deleted' ? ' · 在回收站' : '' }}</span>
        </button>
        <span v-else><MatchText :text="row.source_name" :term="term" />{{ row.source_state === 'missing' ? ' · 原件已删除' : '' }}</span>
        <button v-if="long" class="toggle" :aria-expanded="expanded" :aria-controls="'quote-' + row.id" @click="expanded = !expanded">
          {{ expanded ? '收起原文' : '展开原文' }}
          <AppIcon name="chevron-down" :size="14" />
        </button>
      </div>
      <blockquote :id="'quote-' + row.id" ref="original" :tabindex="expanded ? 0 : undefined" :class="{ expanded }">
        <MatchText :text="preview" :term="term" />
      </blockquote>
    </div>
    <div v-if="row.status === 'pending'" class="actions">
      <button class="plain" :disabled="busy" @click="emit('reject')">忽略</button>
      <button :class="{ primary: needsEdit }" :disabled="busy" @click="emit('edit')">{{ needsEdit ? '核对并补充' : '核对 / 编辑' }}</button>
      <button v-if="!needsEdit" class="primary" :disabled="busy" @click="emit('apply')">确认落实</button>
    </div>
    <div v-else-if="row.status === 'rejected'" class="actions">
      <button :disabled="busy" @click="emit('edit')">编辑后放回</button>
      <button :disabled="busy" class="primary" @click="emit('restore')">放回待确认</button>
    </div>
    <div v-else class="actions applied">
      <span v-if="row.target_state === 'deleted'">原记录在回收站</span>
      <span v-else-if="!hasTarget">原记录已删除 · 保留落实时的内容</span>
      <span v-else-if="changed">当前记录 · {{ changed }}</span>
      <button v-if="hasTarget" class="link" :disabled="busy" @click="emit('open', 'target')">
        {{ row.target_state === 'deleted' ? '在回收站查看' : '打开' + (kind === 'ledger' ? '账目' : labels[kind]) }}
      </button>
    </div>
  </article>
</template>

<style scoped>
.inbox-row { padding:20px; background:var(--bg-raise); border:1px solid var(--line); border-radius:12px; color:var(--ink); overflow-wrap:anywhere; }
.inbox-row:focus,.inbox-row:focus-within { outline:none; border-color:var(--amber); }
.meta,.kind,.byline,.actions,button { display:flex; flex-wrap:wrap; align-items:center; gap:10px; }
.meta,.byline,.applied { color:var(--ink-3); font-size:12px; line-height:1.55; }
.kind { font-weight:600; color:var(--ink-2); gap:6px; }
.completed { color:var(--ok); }
time { margin-left:auto; font:11px var(--mono); }
h2 { margin:12px 0 6px; font:600 17px/1.48 var(--sans); }
.summary,.notes,.question { color:var(--ink-2); font-size:13px; line-height:1.75; }
.summary { font-variant-numeric:tabular-nums; }
.notes,.question p,blockquote { white-space:pre-wrap; }
.notes { margin-top:6px; max-height:10em; overflow:auto; }
.question { margin-top:12px; color:var(--ink); padding:8px 12px; border-radius:7px; background:var(--amber-wash); }
.question strong { font-size:12px; color:var(--amber-soft); }
.evidence { margin-top:12px; padding-top:10px; border-top:1px solid var(--line); }
.byline { justify-content:space-between; margin-bottom:4px; gap:4px 12px; }
.byline .link { text-align:left; }
blockquote { color:var(--ink-2); font-size:13px; line-height:1.75; }
blockquote.expanded { max-height:min(280px,38dvh); overflow:auto; padding-right:8px; }
.actions { justify-content:flex-end; margin-top:14px; gap:8px; }
.actions span,.actions .plain { margin-right:auto; }
.actions span { flex:1 1 190px; }
button { font:500 13px/1.5 var(--sans); padding:7px 12px; border-radius:7px; gap:4px; flex-wrap:nowrap; min-height:34px; border:1px solid var(--line-2); }
button :deep(svg) { flex:none; }
button:not(:disabled):hover { color:var(--ink); border-color:var(--line-hover); background:var(--ink-wash); }
button:disabled { opacity:.56; cursor:default; }
button:focus-visible,blockquote:focus-visible,.notes:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.primary { color:var(--btn-new-text); background:var(--btn-new-bg); border-color:transparent; }
.primary:not(:disabled):hover { color:var(--btn-new-text); background:var(--btn-new-bg-hover); border-color:transparent; }
.plain,.toggle,.link { border-color:transparent; color:var(--ink-2); }
.link { color:var(--amber-soft); }
.byline button { min-height:28px; font-size:12px; padding:2px; }
.byline .toggle { white-space:nowrap; }
.toggle[aria-expanded=true] :deep(svg) { transform:rotate(180deg); }
@container (max-width:460px) {
  .inbox-row { padding:14px; }
  .actions { gap:6px; }
  .actions button { font-size:12px; padding:7px 9px; }
  .meta { gap:6px; }
  time { font-size:10px; }
}
</style>
