<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { searchMaterials, type DocumentHit, type DocumentResults, type ReaderStart } from '../api/materials'
import AppIcon from './AppIcon.vue'
import MaterialReader from './MaterialReader.vue'
import MatchText from './MatchText.vue'

const props = defineProps<{ projectId?: number }>()
const emit = defineEmits<{ indexed: []; locate: [number] }>()
const reader = shallowRef<ReaderStart>()
const input = ref<HTMLInputElement>()
const results = ref<HTMLElement>()
const query = ref('')
const searched = ref('')
const checking = ref(false)
const paused = ref(false)
const updated = ref(false)
const problem = ref('')
const count = ref(0)
const remaining = ref(0)
const before = ref<number>()
const visible = ref(20)
const terms = shallowRef<string[]>([])
const hits = ref<DocumentHit[]>([])
const errors = ref<DocumentResults['errors']>([])
const partial = ref<DocumentResults['partial']>([])
const total = computed(() => hits.value.reduce((n, hit) => n + hit.parts.length, 0))
let current: AbortController | undefined

function reset() {
  current?.abort()
  updated.value = false
  checking.value = paused.value = false
  searched.value = problem.value = ''
  hits.value = []
  errors.value = []
  partial.value = []
  visible.value = 20
  before.value = undefined
  count.value = remaining.value = 0
}

async function run(more = false) {
  if (!query.value.trim() || checking.value) return
  if (!more) reset()
  searched.value = query.value.trim()
  const controller = current = new AbortController()
  checking.value = true
  paused.value = false
  problem.value = ''
  try {
    do {
      const batch = await searchMaterials({
        query: searched.value, project_id: props.projectId, before_file_id: before.value,
      }, controller.signal)
      if (controller.signal.aborted) return
      hits.value.push(...batch.hits)
      errors.value.push(...batch.errors)
      partial.value.push(...batch.partial)
      terms.value = batch.terms
      count.value += batch.checked
      remaining.value = batch.remaining
      before.value = batch.next_before ?? undefined
    } while (before.value && !paused.value)
  } catch (e) {
    if (!controller.signal.aborted) problem.value = e instanceof Error ? e.message : '检索未完成'
  } finally {
    if (!controller.signal.aborted) {
      checking.value = false
      emit('indexed')
    }
  }
}
function open(hit: DocumentHit) {
  reader.value = { fileId: hit.file_id, part: hit.parts[0], revision: hit.revision, parts: hit.parts, terms: terms.value }
}
function mark(text: string) {
  const lower = text.toLowerCase()
  return terms.value.find(t => lower.includes(t)) ?? ''
}
function begin(text: string) {
  reset()
  query.value = text
  void run()
  void nextTick(() => input.value?.focus())
}
async function expand() {
  const first = visible.value
  visible.value += 20
  await nextTick()
  results.value?.querySelectorAll<HTMLButtonElement>('.hit')[first]?.focus()
}
function clear() {
  reset()
  query.value = ''
  input.value?.focus()
}
function markUpdated() {
  if (searched.value) updated.value = true
}
defineExpose({ begin, reset, markUpdated, focus: () => input.value?.focus(), query })
watch(() => props.projectId, () => { reset(); query.value = ''; reader.value = undefined })
onBeforeUnmount(() => current?.abort())
</script>

<template>
  <section class="material-search" :class="{ project: projectId }" aria-label="检索资料正文">
    <form @submit.prevent="run()">
      <label>
        <AppIcon name="search" :size="16"/>
        <input v-model="query" :aria-label="projectId ? '检索项目材料' : '搜索资料正文'"
          :placeholder="projectId ? '在项目材料中查找' : '按正文或章节标题查找'" maxlength="200"
          ref="input" @input="reset" @keydown.esc.stop="clear" />
        <button v-if="query" type="button" class="clear" aria-label="清空关键词" @click="clear"><AppIcon name="x" :size="14" /></button>
      </label>
      <button class="submit" :disabled="!query.trim() || checking">{{ checking ? '检索中…' : '检索正文' }}</button>
    </form>
    <p v-if="!searched" class="hint">最多输入 8 个关键词，空格分开，匹配任一项。首次检索会在本机解析文件。</p>
    <template v-else>
      <div class="summary">
        <span role="status">
          <template v-if="hits.length">{{ hits.length }} 份资料 · {{ total }} 个片段</template>
          <template v-else-if="checking">正在检索</template>
          <template v-else-if="problem || remaining">检索未完成</template>
          <template v-else>已读内容中没有匹配片段</template>
          <span class="checked">已检查 {{ count }}<template v-if="remaining">/{{ count + remaining }}</template> 份</span>
        </span>
        <button v-if="checking" :disabled="paused" @click="paused = true">{{ paused ? '本批完成后暂停' : '暂停' }}</button>
        <button v-else-if="problem || remaining" @click="run(true)">{{ problem ? '重试' : '继续检索' }}</button>
      </div>
      <p v-if="problem" role="alert" class="warn">{{ problem }}</p>
      <p v-if="updated" class="update" role="status">扫描页已更新。<button :disabled="checking" @click="run()">重新检索</button></p>
      <details v-if="errors.length || partial.length">
        <summary>{{ errors.length ? errors.length + ' 份未读取' : '' }}{{ errors.length && partial.length ? ' · ' : '' }}{{ partial.length ? partial.length + ' 份有解析提示' : '' }}</summary>
        <div class="issues">
          <div v-for="row in [...errors, ...partial]" :key="row.file_id">
            <button v-if="!projectId" @click="emit('locate', row.file_id)">{{ row.name }}</button>
            <span v-else>{{ row.name }}</span>
            <span> · {{ 'error' in row ? row.error : '打开材料查看解析范围' }}</span>
          </div>
        </div>
      </details>
      <div ref="results" class="results">
        <button v-for="row in hits.slice(0, visible)" :key="row.file_id" class="hit" @click="open(row)">
          <span class="line"><strong>{{ row.name }}</strong><span class="number">{{ row.parts.length }} 个片段</span></span>
          <span class="location"><MatchText :text="row.location" :term="mark(row.location)" :context="18" /></span>
          <span class="excerpt"><MatchText :text="row.excerpt" :term="mark(row.excerpt)" :context="26" /></span>
        </button>
      </div>
      <button v-if="hits.length > visible" class="more" @click="expand">再看 {{ Math.min(20, hits.length - visible) }} 份 · 剩余 {{ hits.length - visible }} 份</button>
    </template>
    <MaterialReader v-if="reader" v-bind="reader" @close="reader = undefined" />
  </section>
</template>

<style scoped>
.material-search { min-width:0; font:13px/1.6 var(--sans); color:var(--ink-2); }
.project { padding:12px 0; }
.project .results { max-height:min(52vh,500px); overflow:auto; }
form,.line,label,.summary,.summary>span { display:flex; align-items:center; gap:10px; }
label { flex:1; min-width:0; padding:0 10px; gap:8px; color:var(--ink-3); border-radius:var(--radius-s); border:1px solid var(--line-2); background:var(--bg-sink); }
label svg { flex:none; }
label:focus-within { border-color:var(--amber); }
input { flex:1; width:100%; min-width:0; padding:8px 0; color:var(--ink); font:14px/1.5 var(--sans); background:none; border:0; outline:0; }
button { color:var(--amber-soft); font:inherit; padding:5px 8px; border-radius:var(--radius-s); }
.clear { display:flex; padding:6px; color:var(--ink-3); }
.submit { flex:none; padding:8px 14px; border:1px solid var(--line-2); color:var(--ink); background:var(--bg-raise); }
button:not(:disabled):hover { background:var(--ink-wash); }
button:disabled { opacity:.55; cursor:default; }
button:focus-visible,summary:focus-visible { outline:2px solid var(--amber); outline-offset:-2px; }
.hint,.checked,.number,.location { color:var(--ink-3); font-size:12px; }
.hint { margin:10px 0; }
.summary { padding:12px 0; justify-content:space-between; gap:4px; }
.update { color:var(--ink-2); margin:0 0 6px; }
.update button { text-decoration:underline; }
.summary>span { flex-wrap:wrap; gap:4px 12px; color:var(--ink); }
.summary button { flex:none; }
.warn,summary { color:var(--terra-soft); overflow-wrap:anywhere; }
details { margin-bottom:10px; font-size:12px; }
summary { cursor:pointer; width:fit-content; padding-bottom:4px; }
.issues { max-height:160px; overflow:auto; }
.issues>div { padding:3px 0; overflow-wrap:anywhere; }
.issues button { padding:2px 0; text-align:left; text-decoration:underline; overflow-wrap:anywhere; }
.hit { display:block; width:100%; text-align:left; padding:14px 8px; border-radius:0; border-top:1px solid var(--line); color:var(--ink-2); overflow-wrap:anywhere; }
strong { font:600 14px/1.55 var(--sans); color:var(--ink); }
.number { margin-left:auto; flex:none; color:var(--amber-soft); }
.location { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin:3px 0 5px; }
.excerpt { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden; line-height:1.75; }
.more { display:block; margin:12px auto; }
</style>
