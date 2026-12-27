<script setup lang="ts">
import { nextTick, reactive, ref, toRaw } from 'vue'
import { HttpError } from '../api/http'
import { captureInbox, readInbox, reviseInbox, type InboxItem, type InboxKind, type InboxProposal } from '../api/inbox'
import { emptyProposal, labels } from '../utils/inbox'
import { useLocalClock } from '../stores/clock'
import DetailDialog from './calendar/DetailDialog.vue'
import InboxDraftFields from './InboxDraftFields.vue'

const props = defineProps<{ item: InboxItem | null }>()
const emit = defineEmits<{ saved: [item: InboxItem]; cancel: []; reload: [item: InboxItem] }>()
const token = crypto.randomUUID()
const today = useLocalClock().today
const source = ref(props.item?.source_excerpt ?? '')
const uncertainty = ref(props.item?.uncertainty ?? '')
const proposal = ref<InboxProposal>(props.item ? structuredClone(toRaw(props.item.proposal)) : emptyProposal('task', today))
const drafts = reactive<Partial<Record<InboxKind, InboxProposal>>>({})
const fields = ref<InstanceType<typeof InboxDraftFields>>()
const question = ref<HTMLTextAreaElement>()
const busy = ref(false)
const error = ref('')
const stale = ref(false)
const open = ref(true)

function changeKind(kind: InboxKind) {
  drafts[proposal.value.kind] = proposal.value
  const previous = proposal.value
  const next = drafts[kind] ?? emptyProposal(kind, today)
  if (!drafts[kind]) {
    next.data.notes = previous.data.notes
    if (next.kind !== 'ledger' && previous.kind !== 'ledger') {
      next.data.title = previous.data.title
      if (next.kind === 'event' && previous.kind === 'task' && previous.data.due_date) next.data.date = previous.data.due_date.slice(0, 10)
      if (next.kind === 'task' && previous.kind === 'event') next.data.due_date = previous.data.date ? previous.data.date + 'T00:00:00' : null
    }
  }
  proposal.value = next
  error.value = ''
}
function cancel() {
  if (!busy.value) emit('cancel')
}
async function reload() {
  if (!props.item || busy.value) return
  busy.value = true
  try { emit('reload', await readInbox(props.item.id)) }
  catch (e) { error.value = e instanceof Error ? e.message : String(e) }
  finally { busy.value = false }
}
async function save() {
  if (busy.value || fields.value?.commitPending() === false) return
  if (!source.value.trim()) { error.value = '请填写原文依据。'; return }
  if (proposal.value.kind !== 'ledger' && !proposal.value.data.title.trim()) { error.value = '请填写名称。'; return }
  busy.value = true
  error.value = ''
  try {
    const values = { proposal: proposal.value, uncertainty: uncertainty.value.trim() }
    const saved = props.item ? await reviseInbox(props.item.id, { ...values, version: props.item.version })
      : (await captureInbox({ capture_key: token, items: [{ ...values, item_key: 'manual', source_excerpt: source.value.trim() }] }))[0]
    open.value = false
    await nextTick()
    emit('saved', saved)
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    stale.value = !!props.item && e instanceof HttpError && e.status === 409
  } finally { busy.value = false }
}
</script>

<template>
  <DetailDialog :open="open" :label="item ? '核对与修正' : '整理一条材料'" @close="cancel">
    <form class="editor" @submit.prevent="save">
      <label class="kind">整理为
        <select :value="proposal.kind" :disabled="busy" @change="changeKind(($event.target as HTMLSelectElement).value as InboxKind)">
          <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <label class="field">原文依据
        <span v-if="item" class="source">{{ item.source_name }} · 保留原文</span>
        <textarea v-model="source" rows="3" required maxlength="8000" :readonly="!!item" data-initial-focus
          placeholder="粘贴通知、收据或原始想法"></textarea>
      </label>
      <KeepAlive>
        <InboxDraftFields :key="proposal.kind" ref="fields" v-model="proposal" />
      </KeepAlive>
      <div>
        <div class="row">
          <label for="inbox-question">待澄清的问题</label>
          <button v-if="uncertainty" type="button" class="link" @click="uncertainty = ''; question?.focus()">已核对，清空疑问</button>
        </div>
        <textarea id="inbox-question" v-model="uncertainty" ref="question" rows="2" maxlength="2000" placeholder="不确定的日期、金额等可以先留在这里"></textarea>
        <p class="hint">{{ uncertainty.trim() ? '请核对并清空疑问后再落实。' : '先保存到待确认，确认落实后才会写入' + (proposal.kind === 'task' ? '看板' : proposal.kind === 'event' ? '日历' : '账本') + '。' }}</p>
      </div>
      <footer>
        <p v-if="error" role="alert">{{ error }}
          <button v-if="stale && item" type="button" class="link" :disabled="busy" @click="reload">放弃本次修改，读取最新版本</button>
        </p>
        <div class="buttons">
          <button type="button" @click="cancel" :disabled="busy">取消</button>
          <button class="primary" :disabled="busy || stale">{{ busy ? '保存中…' : item?.status === 'rejected' ? '保存并放回待确认' : '保存候选' }}</button>
        </div>
      </footer>
    </form>
  </DetailDialog>
</template>

<style scoped>
.editor { display:grid; grid-template-columns:minmax(0,1fr); gap:16px; color:var(--ink-2); font-size:13px; }
.kind,.buttons,.row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.field { display:grid; gap:6px; min-width:0; }
.source { font-size:12px; }
textarea,select { padding:9px; border:1px solid var(--line-2); border-radius:7px; font:inherit; color:var(--ink); background:var(--bg-app); }
select { padding:6px 20px 6px 10px; }
textarea { width:100%; resize:vertical; line-height:1.6; }
textarea:read-only { background:transparent; color:var(--ink-2); }
.hint, [role=alert] { font-size:12px; line-height:1.65; }
.row { justify-content:space-between; min-height:30px; margin-bottom:4px; }
footer { position:sticky; bottom:0; margin-bottom:-24px; padding:12px 0; border-top:1px solid var(--line-2); background:var(--paper-bg); }
.buttons { justify-content:flex-end; }
.buttons button { font-size:13px; min-height:36px; padding:7px 14px; border:1px solid var(--line-2); border-radius:7px; color:var(--ink); }
.buttons .primary { color:var(--btn-new-text); background:var(--btn-new-bg); border-color:transparent; font-weight:600; }
button:not(:disabled):hover { border-color:var(--line-hover); color:var(--amber-soft); }
.buttons .primary:not(:disabled):hover { background:var(--btn-new-bg-hover); color:var(--btn-new-text); }
button:disabled { cursor:default; opacity:.6; }
[role=alert] { color:var(--amber-soft); margin-bottom:10px; }
.link { color:var(--amber-soft); min-height:30px; text-decoration:underline; text-underline-offset:3px; }
:where(button,select,textarea):focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
@media(max-width:600px) { footer { margin-bottom:-18px; padding:10px 0; } }
</style>
