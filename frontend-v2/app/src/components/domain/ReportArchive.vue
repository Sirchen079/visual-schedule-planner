<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { saveBlob } from '../../api/download'
import type { Report, ReportEntry } from '../../api/reports'
import { useReportsStore, type ReportFilter } from '../../stores/reports'
import { renderMarkdown } from '../../utils/md'
import { useTextLocator } from '../../composables/useTextLocator'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ targetId?: number }>()
const emit = defineEmits<{ leaveTarget: []; review: [report: Report] }>()
const store = useReportsStore()
const keyword = ref(store.keyword)
const detail = ref(false)
const paper = ref<HTMLElement>()
const list = ref<HTMLElement>()
const confirmId = ref<number>()
const feedback = ref('')
const selected = computed(() => store.selected)
const rendered = computed(() => renderMarkdown(selected.value?.content ?? ''))
const content = ref<HTMLElement>()
const term = computed(() => props.targetId && store.incoming?.id === props.targetId ? store.incoming.term : store.keyword)
const sourceView = ref(false)
const dismissed = ref(false)
const titleMatch = computed(() => selected.value?.title.toLowerCase().includes(term.value.toLowerCase()))
const { hits, hit, locate } = useTextLocator('report', paper, content,
  () => dismissed.value ? '' : term.value,
  () => [rendered.value, sourceView.value, detail.value],
)
watch([term, () => selected.value?.id], () => {
  sourceView.value = false
  dismissed.value = false
})
const filters: { key: ReportFilter; label: string }[] = [
  { key: 'all', label: '全部' }, { key: 'daily', label: '日报' },
  { key: 'weekly', label: '周报' }, { key: 'briefing', label: '晨报' },
]
const source = (row: ReportEntry) => row.model_name === 'rule' ? '规则生成' : row.model_name === 'local' ? '本地' : row.model_name
const shortTitle = (row: ReportEntry) => row.report_type === 'weekly' && row.title === '周报 ' + row.period_start + ' ~ ' + row.period_end
  ? '周报 ' + row.period_start + ' 至 ' + (row.period_start.slice(0, 4) === row.period_end.slice(0, 4) ? row.period_end.slice(5) : row.period_end)
  : row.title
const created = (row: ReportEntry) => row.created_at.slice(0, 16).replace('T', ' ')
function markdown(row: Report) {
  return '# ' + row.title + '\n\n' + row.content.trim() + '\n'
}
async function copy(row: Report) {
  const id = row.id
  let result: string
  try {
    await navigator.clipboard.writeText(markdown(row))
    result = '已复制 Markdown。'
  } catch {
    result = '无法写入剪贴板，可以导出 Markdown 文件。'
  }
  if (selected.value?.id === id) feedback.value = result
}
function download(row: Report) {
  const label = filters.find(item => item.key === row.report_type)?.label ?? '报告'
  saveBlob(new Blob([markdown(row)], { type: 'text/markdown;charset=utf-8' }),
    '知时-' + label + '-' + row.period_start + '-' + row.id + '.md')
  feedback.value = '已请求保存 Markdown 文件。'
}
function back() {
  detail.value = false
  nextTick(() => list.value?.querySelector<HTMLElement>('[aria-current="true"]')?.focus())
}
function showSelected() {
  detail.value = true
  nextTick(() => {
    if (!paper.value) return
    if (!hits.value.length) paper.value.scrollTop = 0
    else locate(0)
    paper.value.focus({ preventScroll: true })
  })
}
async function select(id: number) {
  if (props.targetId && props.targetId !== id) emit('leaveTarget')
  detail.value = true
  await store.select(id)
  if (store.selectedId === id) showSelected()
}
async function openTarget() {
  clearTimeout(searchTimer)
  if (props.targetId) {
    store.clearFilters()
    keyword.value = ''
  }
  store.actionError = null
  await store.load(props.targetId)
  if (props.targetId && store.selectedId === props.targetId) showSelected()
}
let searchTimer: ReturnType<typeof setTimeout>
function filter(type: ReportFilter, date: string) {
  clearTimeout(searchTimer)
  if (props.targetId) emit('leaveTarget')
  detail.value = false
  store.keyword = keyword.value.trim()
  store.containsDay = date
  store.filter = type
  store.actionError = null
  feedback.value = ''
  void store.load()
}
function reset() {
  keyword.value = ''
  filter('all', '')
}
function scheduleSearch() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => filter(store.filter, store.containsDay), 220)
}
async function remove(id: number) {
  confirmId.value = undefined
  if (!await store.remove(id)) return
  if (props.targetId) emit('leaveTarget')
  detail.value = false
  if (!store.reports?.length && store.more) await store.load()
  feedback.value = '报告已删除。'
}
watch(() => selected.value?.id, () => {
  feedback.value = ''
  confirmId.value = undefined
  if (paper.value) paper.value.scrollTop = 0
})
watch(() => props.targetId, id => { if (id) void openTarget() })
watch(() => store.refreshKey, () => { void openTarget() })
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  store.incoming = null
})
void openTarget()
</script>

<template>
  <div class="archive" :class="{ detail }">
    <div class="filters">
      <div role="group" aria-label="报告类型" class="types">
        <button v-for="item in filters" :key="item.key" type="button" :aria-pressed="item.key === store.filter"
          @click="filter(item.key, store.containsDay)">{{ item.label }}</button>
      </div>
      <form role="search" @submit.prevent="filter(store.filter, store.containsDay)">
        <AppIcon name="search" :size="15" />
        <input v-model="keyword" type="search" placeholder="搜索标题或正文" aria-label="搜索报告标题或正文"
          @input="!($event as InputEvent).isComposing && scheduleSearch()" @compositionend="scheduleSearch" />
      </form>
      <input type="date" :value="store.containsDay" aria-label="报告涵盖的日期" title="报告涵盖的日期"
        @change="filter(store.filter, ($event.target as HTMLInputElement).value)" />
      <button v-if="store.filtered || keyword" type="button" class="subtle" @click="reset">清空筛选</button>
    </div>
    <p v-if="store.actionError" role="alert">{{ store.actionError }}</p>
    <p v-if="feedback" role="status" class="feedback">{{ feedback }}</p>
    <p v-if="store.error" role="alert">{{ store.error }} <button type="button" @click="openTarget">重试</button>
      <button v-if="targetId" type="button" @click="reset">查看全部</button></p>
    <p v-else-if="store.loading" class="hint" role="status">正在读取报告…</p>
    <div v-else-if="!store.reports?.length && !store.selectedId" class="hint">
      <p>{{ store.filtered ? '没有匹配的报告。' : '还没有报告。可在本地复盘中保存日报或周报，晨报也会出现在这里。' }}</p>
      <button v-if="store.filtered" type="button" @click="reset">查看全部报告</button>
    </div>
    <div v-else class="panes">
      <div ref="list" class="list" aria-label="已保存的报告" role="group">
        <template v-if="store.located">
          <span class="small">当前打开</span>
          <button class="entry" aria-current="true" type="button" @click="showSelected">
            <strong>{{ shortTitle(store.located) }}</strong>
            <span>{{ source(store.located) }} · {{ created(store.located) }}</span>
          </button>
          <span class="small">最近保存</span>
        </template>
        <button v-for="row in store.reports" :key="row.id" type="button" class="entry"
          :aria-current="row.id === store.selectedId" @click="select(row.id)">
          <strong>{{ shortTitle(row) }}</strong>
          <span>{{ source(row) }} · {{ created(row) }}</span>
        </button>
        <p v-if="store.moreError" role="alert">{{ store.moreError }}</p>
        <button v-if="store.more" type="button" class="more" :disabled="store.loadingMore" @click="store.load(undefined,true)">
          {{ store.loadingMore ? '正在读取…' : store.moreError ? '重试' : '加载更早的报告' }}
        </button>
      </div>
      <div v-if="store.reading || store.readError" class="paper">
        <button type="button" class="back" @click="back">返回报告列表</button>
        <p v-if="store.reading" role="status" class="hint">正在读取正文…</p>
        <p v-else role="alert">{{ store.readError }}
          <button v-if="store.selectedId" type="button" @click="select(store.selectedId)">重试</button>
          <button v-if="targetId" type="button" @click="reset">查看全部</button>
        </p>
      </div>
      <article v-else-if="selected" ref="paper" tabindex="-1" class="paper" :aria-label="selected.title">
        <button type="button" class="back" @click="back">返回报告列表</button>
        <h2>{{ selected.title }}</h2>
        <p class="meta">{{ created(selected) }} · {{ source(selected) }}</p>
        <div class="tools">
          <button type="button" @click="copy(selected)">复制 Markdown</button>
          <button type="button" @click="download(selected)">导出文件</button>
          <button type="button" @click="emit('review', selected)">查看本期复盘</button>
        </div>
        <div v-if="term && !dismissed && (hits.length || !titleMatch || sourceView)" class="matches">
          <span v-if="hits.length" role="status">正文 {{ hit + 1 }} / {{ hits.length }}</span>
          <span v-else>{{ sourceView ? '未找到可定位的文字' : '命中 Markdown 原文' }}</span>
          <template v-if="hits.length > 1">
            <button type="button" @click="locate(-1)">上一处</button>
            <button type="button" @click="locate(1)">下一处</button>
          </template>
          <button v-if="sourceView || !hits.length" type="button" @click="sourceView = !sourceView">{{ sourceView ? '返回排版' : '查看原文' }}</button>
          <button type="button" aria-label="关闭报告定位" @click="sourceView = false; dismissed = true"><AppIcon name="x" :size="14" /></button>
        </div>
        <div v-if="sourceView" ref="content" class="body source">{{ selected.content }}</div>
        <div v-else ref="content" class="body" v-html="rendered" />
        <footer>
          <template v-if="confirmId === selected.id">
            <span>删除这份报告？无法撤销。</span>
            <button type="button" @click="confirmId = undefined">取消</button>
            <button class="remove" type="button" @click="remove(selected.id)">确认删除</button>
          </template>
          <button v-else type="button" :disabled="store.deleting.includes(selected.id)" @click="confirmId = selected.id">删除报告</button>
        </footer>
      </article>
    </div>
  </div>
</template>

<style scoped>
.archive { display:flex; flex-direction:column; gap:12px; height:100%; min-height:0; color:var(--ink-2); }
.filters,.types,form,.tools,footer { display:flex; align-items:center; gap:8px; }
.filters,.tools,footer { flex-wrap:wrap; }
.types { gap:2px; }
input,button { font:13px/1.5 var(--sans); color:var(--ink-2); }
button { padding:6px 9px; min-height:32px; border-radius:7px; }
button:hover:not(:disabled) { background:var(--ink-wash); color:var(--ink); }
button:disabled { opacity:var(--ctl-disabled-opacity); cursor:default; }
button:focus-visible,form:focus-within,input[type=date]:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.types [aria-pressed=true],button[aria-current=true] { background:var(--amber-wash); color:var(--amber-soft); font-weight:600; }
form,input[type=date] { min-height:36px; border-radius:7px; padding:6px 10px; background:var(--bg-raise); border:1px solid var(--line-2); }
form { flex:1; min-width:162px; color:var(--ink-3); }
input[type=search] { flex:1; min-width:0; border:0; outline:none; background:transparent; color:var(--ink); }
input[type=date] { font-family:var(--mono); }
input::placeholder { color:var(--ink-3); }
h2,p { margin:0; }
.hint { color:var(--ink-3); font-size:14px; padding:24px 0; }
[role=alert],.feedback,.subtle,.remove,.more,.back { font-size:13px; color:var(--terra-soft); overflow-wrap:anywhere; }
.panes { flex:1; display:grid; min-height:0; grid-template-columns:minmax(226px,30%) minmax(0,1fr); border-top:1px solid var(--line-2); }
.list,.paper { min-height:0; overflow:auto; overscroll-behavior:contain; scrollbar-gutter:stable; padding-block:12px; }
.list { padding-right:8px; border-right:1px solid var(--line); }
.entry { display:block; text-align:left; width:100%; margin-bottom:4px; padding:10px; overflow-wrap:anywhere; }
.entry strong { display:block; font-weight:500; }
.entry span,.small,.meta { display:block; margin-top:5px; color:var(--ink-3); font:12px/1.55 var(--mono); }
.small { padding:4px 10px; }
.entry[aria-current=true] strong { font-weight:600; }
.paper { padding:0 clamp(16px,3cqw,40px) 24px; outline:none; overflow-wrap:anywhere; }
.paper h2 { font:600 21px/1.5 var(--serif); color:var(--ink); margin-top:20px; }
.meta { overflow-wrap:anywhere; }
.tools { margin:12px -6px 14px; gap:4px; }
.tools button { color:var(--amber-soft); padding-inline:6px; }
.body { line-height:1.85; font-size:14px; color:var(--ink-2); }
.matches { display:flex; position:sticky; top:0; z-index:1; flex-wrap:wrap; align-items:center; gap:4px; font:12px var(--mono); border-block:1px solid var(--line-2); background:var(--bg-app); padding:4px 0; }
.matches button { padding-inline:6px; }
.matches button:last-child { margin-left:auto; }
.body :deep(::highlight(report-found)),.body::highlight(report-found) { background:var(--amber-ring); color:var(--ink); }
.body :deep(::highlight(report-current)),.body::highlight(report-current) { background:var(--btn-new-bg); color:var(--btn-new-text); }
.source { white-space:pre-wrap; font:13px/1.75 var(--mono); }
.body :deep(p) { margin-block:6px; }
.body :deep(ul),.body :deep(ol) { padding-left:22px; margin:6px 0 12px; }
.body :deep(h1),.body :deep(h2),.body :deep(h3) { font:600 17px/1.5 var(--serif); color:var(--ink); margin:20px 0 8px; }
.body :deep(strong) { color:var(--ink); }
.body :deep(a) { color:var(--amber-soft); text-underline-offset:3px; }
.body :deep(table) { display:block; width:fit-content; max-width:100%; overflow:auto; border-collapse:collapse; margin:12px 0; font:13px var(--mono); }
.body :deep(th),.body :deep(td) { border-bottom:1px solid var(--line-2); padding:7px 12px; }
.body :deep(pre) { overflow:auto; }
.body :deep(img) { max-width:100%; }
footer { margin-top:20px; border-top:1px solid var(--line); padding-top:12px; justify-content:flex-end; }
footer span { margin-right:auto; color:var(--terra-soft); font-size:13px; }
.back { display:none; }
@container (max-width:670px) {
  .panes { grid-template-columns:minmax(0,1fr); }
  .list { border:0; padding:4px 0; }
  .paper { padding:6px 4px 20px; }
  .archive:not(.detail) .paper,.detail .list,.detail .filters { display:none; }
  .back { display:flex; margin-bottom:10px; }
}
</style>
