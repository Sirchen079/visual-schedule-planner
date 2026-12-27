<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { downloadOriginal, saveLink, type LibraryFile } from '../api/files'
import type { ReaderStart } from '../api/materials'
import { publicSourceUrl } from '../api/research'
import { getOcrConfig, type OcrConfig } from '../api/settings'
import AppIcon from '../components/AppIcon.vue'
import MaterialReader from '../components/MaterialReader.vue'
import MaterialSearch from '../components/MaterialSearch.vue'
import MatchText from '../components/MatchText.vue'
import DomainState from '../components/domain/DomainState.vue'
import FormDialog from '../components/domain/FormDialog.vue'
import { humanSize, mdStatusLabel, PAGE_SIZE, parseStatusLabel, useLibraryStore } from '../stores/library'

const library = useLibraryStore()
const router = useRouter()
const route = useRoute()
const bodyMode = ref(false)
const search = ref<InstanceType<typeof MaterialSearch>>()
const fileInput = ref<HTMLInputElement>()
const filter = ref<HTMLInputElement>()
const rows = ref<HTMLElement>()
const body = ref<HTMLElement>()
const searchBody = ref<HTMLElement>()
let catalogTop = 0
let resultTop = 0
watch(bodyMode, async searching => {
  if (searching) catalogTop = body.value?.scrollTop ?? 0
  else resultTop = searchBody.value?.scrollTop ?? 0
  await nextTick()
  if (searching && searchBody.value) searchBody.value.scrollTop = resultTop
  if (!searching && body.value) body.value.scrollTop = catalogTop
})
const reader = ref<ReaderStart>()
const fromRoute = ref(false)
const feedback = ref('')
const lastRemoved = ref<LibraryFile>()
const message = (e: unknown) => e instanceof Error ? e.message : '操作未完成，请重试。'
const ocr = ref<OcrConfig>()
const ocrReady = computed(() => !!(ocr.value?.has_api_key && ocr.value.base_url && ocr.value.model))
const editing = ref<number>()
const saving = ref<number>()
const downloading = ref<number>()
const reparsing = ref<number>()
const removing = ref<number>()
const link = ref<{ title: string; url: string; notes: string }>()
const savingLink = ref(false)
const linkError = ref('')
const dragging = ref(false)
const located = computed(() => Number(route.query.item) || undefined)
const term = computed(() => library.query.trim())
const filtered = computed(() => !!term.value || library.kind !== 'all')
const first = computed(() => library.offset + 1)
const last = computed(() => library.offset + (library.items?.length ?? 0))
const progress = computed(() => library.uploadProgress)
const scanStates = computed(() => new Map((library.items ?? []).map(f => [f.id, f.md_status])))
watch(scanStates, (current, before) => {
  library.syncMdPolling()
  if (!before) return
  for (const [id, state] of current) {
    if (before.get(id) !== 'pending' || state === 'pending') continue
    search.value?.markUpdated()
    const name = library.items?.find(f => f.id === id)?.original_name
    feedback.value = name + (state === 'done' ? ' · 扫描页识别完成' : state === 'failed' ? ' · 部分页未识别，可重试' : ' · 可继续识别剩余页')
  }
}, { immediate: true })
let timer: ReturnType<typeof setTimeout>
function clearTarget() {
  clearTimeout(timer)
  if (located.value) void router.replace('/library')
}
function changeFilter(delay = 0) {
  clearTarget()
  editing.value = undefined
  feedback.value = ''
  if (body.value) body.value.scrollTop = 0
  const run = () => void library.load(library.query)
  if (delay) {
    library.listRequest++
    library.loading = true
    timer = setTimeout(run, delay)
  } else run()
}
function clearFilter() {
  library.kind = 'all'
  library.query = ''
  changeFilter()
  filter.value?.focus()
}
async function changePage(offset: number) {
  clearTarget()
  editing.value = undefined
  await library.load(undefined, { offset })
  rows.value?.querySelector<HTMLElement>('.row')?.focus({ preventScroll: true })
  if (body.value) body.value.scrollTop = 0
}
async function selectFromRoute(id?: number) {
  if (!id) return
  clearTimeout(timer)
  feedback.value = ''
  lastRemoved.value = undefined
  library.actionError = null
  bodyMode.value = false
  editing.value = undefined
  await library.locate(id)
  if (located.value !== id) return
  await nextTick()
  const row = rows.value?.querySelector<HTMLElement>('.row[aria-current]')
  if (!row && !library.error) feedback.value = '资料已移到回收站或已删除。'
  row?.focus({ preventScroll: true })
  row?.scrollIntoView({ block: 'center' })
}
function selectRow(id: number) {
  if (located.value === id) void selectFromRoute(id)
  else void router.push('/library?item=' + id)
}
function open(file: LibraryFile) {
  const pos = library.positions[file.id]
  reader.value = { fileId: file.id, ...pos }
}
function closeReader() {
  reader.value = undefined
  if (fromRoute.value) {
    fromRoute.value = false
    void router.replace('/library')
  }
}

watch(located, selectFromRoute)
watch(() => [route.query.file, route.query.part, route.query.revision], ([file, part, revision]) => {
  if (Number(file) > 0) {
    fromRoute.value = true
    reader.value = { fileId: Number(file), part: Math.max(1, Number(part) || 1),
      revision: typeof revision === 'string' ? revision : undefined }
  } else if (fromRoute.value) {
    reader.value = undefined
    fromRoute.value = false
  }
}, { immediate: true })

async function showSearch(value?: string) {
  if (located.value) void router.replace('/library')
  const focus = bodyMode.value || !resultTop
  bodyMode.value = true
  await nextTick()
  if (value) {
    resultTop = 0
    if (searchBody.value) searchBody.value.scrollTop = 0
    search.value?.begin(value)
  } else if (focus) search.value?.focus()
}
function showCatalog() {
  if (!bodyMode.value) filter.value?.focus()
  bodyMode.value = false
}
function receive() {
  if (!library.incoming) return
  const { term } = library.incoming
  library.incoming = null
  void showSearch(term)
}
watch(() => library.incoming, receive)

async function reparse(file: LibraryFile) {
  if (reparsing.value) return
  reparsing.value = file.id
  const row = await library.reparse(file.id)
  reparsing.value = undefined
  if (row) {
    delete library.positions[file.id]
    if (row.md_status !== 'pending') search.value?.reset()
    if (library.kind === 'attention' && row.md_status === 'done') await library.load()
    feedback.value = row.md_status === 'pending' ? '' : row.md_status === 'waiting'
      ? '检测到扫描页，可配置 OCR 后继续。' : row.parse_status === 'failed' ? '解析失败，请检查文件格式。' : '已重新解析'
  }
}

function draft(file: LibraryFile) {
  const row = library.drafts[file.id]
  return row?.uploaded === file.uploaded_at && row.name === file.original_name ? row : undefined
}
function focusNote(id: number) {
  void nextTick(() => {
    const el = rows.value?.querySelector<HTMLElement>('[data-file="' + id + '"] :is(.notes-in, .notes)')
    if (el) el.focus()
    else filter.value?.focus()
  })
}
function cancelNotes(id: number) {
  editing.value = undefined
  delete library.drafts[id]
  library.actionError = null
  focusNote(id)
}
async function edit(file: LibraryFile) {
  if (saving.value) return
  if (!draft(file)) library.drafts[file.id] = {
    previous: file.notes, notes: file.notes, name: file.original_name, uploaded: file.uploaded_at,
  }
  library.actionError = null
  editing.value = file.id
  await nextTick()
  rows.value?.querySelector<HTMLTextAreaElement>('.notes-in')?.focus()
}
async function saveNotes(file: LibraryFile) {
  if (saving.value || file.notes !== draft(file)?.previous) return
  saving.value = file.id
  if (await library.saveNotes(file.id)) {
    editing.value = undefined
    lastRemoved.value = undefined
    feedback.value = '备注已保存'
  }
  saving.value = undefined
  if (!editing.value || editing.value === file.id) focusNote(file.id)
}
function enterNotes(e: KeyboardEvent, file: LibraryFile) {
  if (e.isComposing || e.shiftKey) return
  e.preventDefault()
  void saveNotes(file)
}
function keepEdited(file: LibraryFile) {
  library.drafts[file.id].previous = file.notes
  library.actionError = null
  focusNote(file.id)
}
function changed() {
  search.value?.reset()
  lastRemoved.value = undefined
  library.actionError = null
  feedback.value = ''
}
async function upload(files: File[]) {
  if (!files.length || library.uploading) return
  clearTarget()
  changed()
  bodyMode.value = false
  catalogTop = 0
  library.query = ''
  library.kind = 'all'
  library.order = 'recent'
  library.offset = 0
  if (body.value) body.value.scrollTop = 0
  await library.upload(files)
}
function picked() {
  const el = fileInput.value
  if (el?.files) {
    void upload(Array.from(el.files))
    el.value = ''
  }
}
function leave(e: DragEvent) {
  if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node | null)) dragging.value = false
}
function drop(e: DragEvent) {
  dragging.value = false
  if (e.dataTransfer?.files.length) void upload(Array.from(e.dataTransfer.files))
}
async function addLink() {
  if (!link.value || savingLink.value) return
  savingLink.value = true
  linkError.value = ''
  try {
    const saved = await saveLink(link.value)
    changed()
    link.value = undefined
    selectRow(saved.id)
  } catch (e) { linkError.value = message(e) }
  finally { savingLink.value = false }
}
async function download(file: LibraryFile) {
  if (downloading.value) return
  downloading.value = file.id
  library.actionError = null
  try { await downloadOriginal(file) }
  catch (e) { library.actionError = message(e) }
  finally { downloading.value = undefined }
}
async function remove(file: LibraryFile) {
  if (removing.value) return
  removing.value = file.id
  if (await library.remove(file.id)) {
    if (located.value === file.id) clearTarget()
    changed()
    lastRemoved.value = file
    if (file.id === editing.value) editing.value = undefined
  }
  removing.value = undefined
}
async function undo(file: LibraryFile) {
  if (removing.value) return
  removing.value = file.id
  if (await library.restore(file.id)) {
    lastRemoved.value = undefined
    changed()
    feedback.value = '已恢复 ' + file.original_name
    if (!library.items?.some(f => f.id === file.id)) selectRow(file.id)
  }
  removing.value = undefined
}
function fileIcon(file: LibraryFile) {
  return file.resource_type !== 'file' ? 'URL' : file.original_name.split('.').pop()?.slice(0, 4).toUpperCase() || '文'
}
function readable(file: LibraryFile) {
  return file.parse_status === 'parsed' || (file.resource_type === 'file' && file.parse_status === 'pending')
}

onMounted(() => {
  if (located.value) void selectFromRoute(located.value)
  else void library.load()
  receive()
  void getOcrConfig().then(c => { ocr.value = c }).catch(() => { ocr.value = undefined })
})
onUnmounted(() => {
  clearTimeout(timer)
  library.stopAllMdPolling()
})
</script>

<template>
  <section class="lib-view" :class="{ dragging }"
    @dragover.prevent="dragging = !library.uploading && !!$event.dataTransfer?.types.includes('Files')"
    @dragleave="leave"
    @drop.prevent.stop="drop">
    <Teleport defer to="#head-actions">
      <button class="lib-link" @click="linkError = ''; link = { title: '', url: '', notes: '' }">保存链接</button>
      <button class="lib-add" data-tour="library-upload" :disabled="library.uploading" @click="fileInput?.click()">
        <AppIcon name="plus" :size="15" />{{ library.uploading ? '上传中…' : '上传资料' }}
      </button>
      <input ref="fileInput" hidden type="file" multiple aria-label="选择要上传的文件" @change="picked" />
    </Teleport>
    <div v-if="dragging" class="drop">松开鼠标，把文件保存到资料库</div>
    <nav aria-label="资料查找方式" class="tabs">
      <button :aria-pressed="!bodyMode" @click="showCatalog">资料目录</button>
      <button :aria-pressed="bodyMode" @click="showSearch()">搜正文</button>
      <span v-if="!bodyMode && library.items" class="count" role="status">{{ library.loading ? '正在更新…' : '共 ' + library.total + ' 份' }}</span>
    </nav>
    <div class="lib-body catalog" ref="body" v-show="!bodyMode">
        <form class="filters" role="search" @submit.prevent="changeFilter()">
          <label class="find">
            <AppIcon name="search" :size="15" />
            <input v-model="library.query" aria-label="搜索资料" placeholder="名称、备注或网址" ref="filter"
              @input="changeFilter(160)" @keydown.esc.stop="library.query = ''; changeFilter()" />
            <button v-if="library.query" type="button" aria-label="清空搜索" @click="library.query = ''; changeFilter(); filter?.focus()">
              <AppIcon name="x" :size="14" />
            </button>
          </label>
          <select v-model="library.kind" aria-label="筛选资料" @change="changeFilter()">
            <option value="all">全部资料</option>
            <option value="document">文档</option>
            <option value="media">图片与影音</option>
            <option value="link">链接</option>
            <option value="attention">待处理</option>
          </select>
          <select v-model="library.order" aria-label="排序" @change="changeFilter()">
            <option value="recent">最近上传</option>
            <option value="name">按名称</option>
            <option value="size">从大到小</option>
          </select>
        </form>
        <div v-if="progress" class="notice progress">
          <div role="status" class="line">
            <span v-if="library.uploading">上传中 {{ progress.done }}/{{ progress.count }} · {{ progress.current }}</span>
            <span v-else>已保存 {{ progress.done - progress.failures.length }} 份<template v-if="progress.failures.length"> · {{ progress.failures.length }} 份失败</template></span>
            <button v-if="!library.uploading && progress.failures.length" @click="upload(progress.failures.map(f => f.file))">重试失败项</button>
            <button v-if="!library.uploading" class="close" aria-label="关闭上传结果" @click="library.uploadProgress = null"><AppIcon name="x" :size="14" /></button>
          </div>
          <details v-if="progress.failures.length">
            <summary>查看失败原因</summary>
            <p v-for="(item,i) in progress.failures" :key="i">{{ item.file.name }} · {{ item.reason }}</p>
          </details>
        </div>
        <DomainState :loading="library.loading && !library.items" loading-text="正在读取目录…" :error="library.error"
          :empty="!library.loading && library.items?.length === 0" :empty-title="filtered ? '没有匹配的资料' : '资料库还空着'" @retry="library.load()">
          <template v-if="filtered">
            <button v-if="term" @click="showSearch(term)">在正文中查找</button>
            <button @click="clearFilter">清空筛选</button>
          </template>
          <template v-else>把文件拖到这里，或点“上传资料”一次选择多个文件。对话附件也会保存在这里。</template>
        </DomainState>
        <ul ref="rows" class="rows" :aria-busy="library.loading" aria-label="资料列表">
          <li v-for="file in library.items" :key="file.id" class="row" tabindex="-1"
              :aria-current="file.id === located ? 'true' : undefined" :data-file="file.id">
            <span class="type" :title="file.mime_type">{{ fileIcon(file) }}</span>
            <div class="main">
              <div class="name">
                <button v-if="readable(file)"
                  class="title" :title="file.original_name" @click="open(file)">
                  <MatchText :text="file.original_name" :term="term" :context="20" />
                </button>
                <a v-else-if="file.source_url && publicSourceUrl(file.source_url)" class="title" :title="file.original_name"
                   :href="publicSourceUrl(file.source_url)" target="_blank" rel="noopener noreferrer">
                  <MatchText :text="file.original_name" :term="term" :context="20" /> ↗
                </a>
                <span v-else class="title"><MatchText :text="file.original_name" :term="term" :context="20" /></span>
              </div>
              <div class="meta">
                <time :datetime="file.uploaded_at">{{ file.uploaded_at.slice(0,10) }}</time>
                <span v-if="file.resource_type === 'file'">{{ humanSize(file.size) }}</span>
                <span v-if="mdStatusLabel(file.md_status)" class="row-parse" role="status" :data-s="'md-' + file.md_status">
                  {{ mdStatusLabel(file.md_status) }}<template v-if="file.remaining_scan_pages"> · 还剩 {{ file.remaining_scan_pages }} 页</template>
                </span>
                <span v-else-if="file.resource_type === 'file' || file.parse_status === 'parsed'" class="row-parse" :data-s="file.parse_status">
                  {{ parseStatusLabel(file.parse_status) }}
                </span>
              </div>
              <a v-if="file.source_url && publicSourceUrl(file.source_url)" class="url" :href="publicSourceUrl(file.source_url)" target="_blank" rel="noopener noreferrer">
                <MatchText :text="file.source_url" :term="term" :context="18" /> ↗
              </a>
              <div v-if="file.resource_type === 'file' && (file.parse_status === 'failed' || ['waiting', 'failed'].includes(file.md_status))" class="md-actions">
                <RouterLink v-if="file.md_status !== 'none' && !ocrReady" class="md-setup" to="/settings?section=ocr">OCR 未配置，前往设置</RouterLink>
                <span v-else-if="file.md_status !== 'none'">未识别页将发送到 {{ ocr?.model }} 识别。</span>
                <button v-if="file.md_status === 'none' || ocrReady" class="mini" :disabled="!!reparsing" @click="reparse(file)">
                  {{ reparsing === file.id ? '处理中…' : file.md_status === 'none' ? '重新解析' : file.md_status === 'waiting' ? '识别扫描页' : '重试未识别页' }}
                </button>
              </div>
              <button v-if="editing !== file.id && (draft(file) || file.notes)" class="notes" title="编辑备注" @click="edit(file)">
                <span v-if="draft(file)" class="unsaved">草稿 · </span><MatchText :text="draft(file)?.notes ?? file.notes" :term="term" :context="22" />
              </button>
              <div v-else-if="editing === file.id && draft(file)" class="notes-edit">
                <textarea v-model="library.drafts[file.id].notes" aria-label="编辑备注" class="notes-in" rows="3" :disabled="saving === file.id"
                  placeholder="回车保存，Shift+回车换行" @keydown.enter="enterNotes($event, file)" @keydown.esc.stop="cancelNotes(file.id)" />
                <div v-if="file.notes !== draft(file)?.previous" class="conflict">
                  <p>最新备注 · {{ file.notes || '空白' }}</p>
                  <button @click="keepEdited(file)">保留我的编辑</button>
                  <button @click="cancelNotes(file.id)">采用最新备注</button>
                </div>
                <div v-else class="actions">
                  <button class="mini" :disabled="!!saving" @click="saveNotes(file)">保存</button>
                  <button :disabled="!!saving" @click="cancelNotes(file.id)">取消</button>
                </div>
              </div>
            </div>
            <div class="row-actions">
              <button v-if="readable(file)" class="read" @click="open(file)">
                {{ library.positions[file.id]?.part > 1 ? '续读 ' + library.positions[file.id].part : '阅读' }}
              </button>
              <button v-if="!file.notes && !draft(file)" class="notes" :aria-label="'添加备注 ' + file.original_name" title="添加备注" @click="edit(file)">
                <AppIcon name="edit" :size="15" />
              </button>
              <button v-if="file.resource_type === 'file'" class="download" :aria-label="'下载原件 ' + file.original_name" title="下载原件"
                :disabled="!!downloading" @click="download(file)"><AppIcon name="download" :size="16" /></button>
              <button class="del" :aria-label="'删除 ' + file.original_name" title="移到回收站" :disabled="!!removing" @click="remove(file)">
                <AppIcon name="trash" :size="15" />
              </button>
            </div>
          </li>
        </ul>
        <div v-if="term && library.items?.length" class="more">
          <button @click="showSearch(term)">在全部资料正文中查找“{{ term }}”</button>
        </div>
    </div>
    <div class="lib-body full-text" ref="searchBody" v-show="bodyMode">
      <MaterialSearch ref="search" @locate="selectRow" @indexed="library.load()" />
    </div>
    <template v-if="!bodyMode">
      <div v-if="library.actionError" role="alert" class="notice warn line">
        <span>{{ library.actionError }}</span>
        <button class="close" aria-label="关闭提示" @click="library.actionError = null"><AppIcon name="x" :size="14" /></button>
      </div>
      <div v-else-if="lastRemoved || feedback" class="notice line" role="status">
        <template v-if="lastRemoved"><span>已移到回收站 · {{ lastRemoved.original_name }}</span>
          <button :disabled="!!removing" @click="undo(lastRemoved)">撤销</button>
        </template>
        <span v-else>{{ feedback }}</span>
        <button class="close" aria-label="关闭提示" @click="feedback = ''; lastRemoved = undefined"><AppIcon name="x" :size="14" /></button>
      </div>
      <nav v-if="library.total > PAGE_SIZE" class="pages" aria-label="资料分页">
        <button :disabled="library.loading || !library.offset" @click="changePage(library.offset - PAGE_SIZE)">上一页</button>
        <span>{{ first }}–{{ last }} / {{ library.total }}</span>
        <button :disabled="library.loading || last >= library.total" @click="changePage(library.offset + PAGE_SIZE)">下一页</button>
      </nav>
    </template>
    <MaterialReader v-if="reader" :key="[reader.fileId,reader.part,reader.revision].join('/')" v-bind="reader" @close="closeReader" @indexed="library.refreshFile(reader.fileId)" />
    <FormDialog v-if="link" title="保存链接" :busy="savingLink" :error="linkError" @close="link = undefined">
      <form id="new-link" class="link" @submit.prevent="addLink">
        <label>网址<input data-focus v-model.trim="link.url" type="url" placeholder="https://" required /></label>
        <label>名称<input v-model.trim="link.title" required maxlength="255" /></label>
        <label>备注（可选）<textarea v-model="link.notes" rows="3" /></label>
        <p>保存网址和备注。如需获取网页正文，可在“学习与研究”中添加此链接。</p>
      </form>
      <template #actions>
        <button class="lib-link" :disabled="savingLink" @click="link = undefined">取消</button>
        <button class="lib-add" :disabled="savingLink" form="new-link">保存</button>
      </template>
    </FormDialog>
  </section>
</template>

<style scoped>
.lib-view { flex:1; display:flex; flex-direction:column; min-width:0; min-height:0; position:relative; container:library / inline-size; color:var(--ink); }
.lib-body { flex:1; min-height:0; overflow:auto; padding:16px 24px 24px; overscroll-behavior:contain; }
.drop { position:absolute; inset:8px; z-index:4; display:grid; place-items:center; border:1px dashed var(--amber);
  border-radius:var(--radius-l); background:var(--bg-raise); color:var(--amber-soft); font:600 17px/1.6 var(--serif); pointer-events:none; }
.tabs, .filters, .line, .find, .row-actions, .meta, .pages, .md-actions, .actions { display:flex; align-items:center; }
button, .lib-link, .lib-add { display:inline-flex; align-items:center; justify-content:center; gap:5px; background:none; border:0;
  padding:6px 10px; font:13px/1.5 var(--sans); color:var(--ink-2); border-radius:var(--radius-s); cursor:pointer; }
button:hover:not(:disabled) { color:var(--ink); background:var(--ink-wash); }
button:disabled { opacity:.46; cursor:default; }
.lib-add, .lib-add:hover:not(:disabled) { color:var(--btn-new-text); background:var(--btn-new-bg); font-weight:600; padding:6px 12px; }
.lib-add:hover:not(:disabled) { filter:brightness(1.08); }
.tabs { flex:none; padding:0 24px; border-bottom:1px solid var(--line); gap:22px; }
.tabs button { position:relative; padding:12px 0; color:var(--ink-3); font-size:14px; border-radius:0; }
.tabs button:hover { background:none; }
.tabs button[aria-pressed=true] { color:var(--ink); font-weight:600; }
.tabs button[aria-pressed=true]::after { content:""; position:absolute; inset:auto 0 -1px; height:2px; background:var(--amber); }
.count { margin-left:auto; color:var(--ink-3); font:12px var(--mono); }
.filters { gap:8px; margin-bottom:14px; }
.find { gap:8px; flex:1; min-width:0; color:var(--ink-3); padding-inline:12px 6px; }
.find,select,.link input,textarea { border:1px solid var(--line-2); border-radius:var(--radius-s); }
.find, .link input,textarea { background:var(--bg-sink); }
.find>svg { flex:none; }
.find input { min-width:0; flex:1; border:0; outline:none; padding:8px 0; background:none; color:var(--ink); font:14px/1.5 var(--sans); }
.find:focus-within { border-color:var(--amber); }
.find button,.line button.close { padding:6px; color:var(--ink-3); }
select { height:39px; min-width:0; padding:6px 9px; color:var(--ink-2); background:var(--bg-raise); font:13px var(--sans); }
.rows { list-style:none; margin:0; padding:0; }
.row { display:grid; grid-template-columns:40px minmax(0,1fr) auto; align-items:start; gap:12px; padding:11px 8px; border-top:1px solid var(--line); }
.row:last-child { border-bottom:1px solid var(--line); }
.row[aria-current] { background:var(--glow-ring); box-shadow:inset 2px 0 var(--amber); }
.type { font:500 11px/1 var(--mono); min-height:36px; margin-top:2px; display:grid; place-items:center; border-radius:var(--radius-s); background:var(--ink-wash); color:var(--amber-dim); }
.main { min-width:0; }
.title { min-width:0; color:var(--ink); font:600 14px/1.55 var(--sans); }
.title, .main .notes, .url { display:block; padding:0; overflow-wrap:anywhere; text-align:left; text-decoration:none;
  width:100%; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.row[aria-current] :is(.title,.notes,.url),.main :is(.title,.notes,.url):focus-visible { white-space:pre-wrap; }
button.title:hover:not(:disabled),.main button.notes:hover:not(:disabled),a:hover,.url:hover { background:none; color:var(--amber-soft); text-decoration:underline; text-underline-offset:3px; }
.meta { gap:3px 12px; color:var(--ink-3); font:12px/1.6 var(--mono); flex-wrap:wrap; margin-top:3px; }
.row-parse { font:12px/1.6 var(--sans); }
.row-parse[data-s="failed"],.row-parse[data-s="md-failed"],.md-setup,.conflict,.warn span { color:var(--terra-soft); }
.row-parse[data-s="md-waiting"],.row-parse[data-s="md-pending"],.unsaved { color:var(--amber-soft); }
.url,.main .notes { color:var(--ink-2); font:13px/1.7 var(--sans); margin-top:3px; }
.url { color:var(--amber-dim); }
.notes-edit { margin-top:10px; }
textarea,.link input { width:100%; padding:8px 10px; color:var(--ink); font:14px/1.6 var(--sans); resize:vertical; }
.conflict { font:13px/1.6 var(--sans); overflow-wrap:anywhere; }
.conflict p { white-space:pre-wrap; }
.row-actions { gap:2px; align-self:center; }
.row-actions button { min-width:32px; min-height:32px; padding:6px; }
.row-actions .read,.more button,.actions .mini,.md-actions button,.line button,.ds-line button { color:var(--amber-soft); }
.row-actions .del:hover:not(:disabled) { color:var(--terra-soft); }
.md-actions { gap:2px 8px; flex-wrap:wrap; color:var(--ink-3); font:12px/1.6 var(--sans); }
.md-actions button { padding:3px 0; }
.more { margin-top:16px; text-align:center; }
.more button { overflow-wrap:anywhere; }
.notice,.pages { padding:8px 20px; gap:8px; border-top:1px solid var(--line); background:var(--bg-raise); color:var(--ink-2); font:13px/1.5 var(--sans); }
.notice { flex:none; max-height:24vh; overflow:auto; overflow-wrap:anywhere; }
.progress { margin:0 0 12px; border:1px solid var(--line); border-radius:var(--radius-s); padding:6px 12px; }
.progress details { margin-top:6px; }
summary { cursor:pointer; }
.line { justify-content:space-between; gap:8px; }
.line span { flex:1; }
.line button { flex:none; }
.pages { flex:none; justify-content:space-between; padding-block:5px; }
.pages span { font:12px var(--mono); }
.link { display:grid; gap:12px; }
.link label { display:grid; gap:6px; font:13px/1.5 var(--sans); color:var(--ink-2); }
.link p { color:var(--ink-3); font:12px/1.65 var(--sans); }
button:focus-visible,.row:focus-visible,a:focus-visible,select:focus-visible,textarea:focus-visible,.link input:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
@container library (max-width:570px) {
  .filters { flex-wrap:wrap; }
  .find { flex-basis:100%; }
  .filters select { flex:1; height:34px; }
  .tabs { padding-inline:14px; }
  .lib-body { padding:12px 14px 20px; }
  .row { gap:6px 9px; padding:9px 2px; grid-template-columns:34px minmax(0,1fr); }
  .row-actions { grid-column:2; gap:8px; margin:-3px 0 0 -6px; }
  .row-actions .del { margin-left:auto; }
  .notice,.pages { padding-inline:12px; }
}
@container library (max-width:400px) {
  .meta { column-gap:7px; }
  .row-parse[data-s="md-done"] { display:none; }
}
@container workspace (max-width:315px) {
  .lib-add, .lib-link { padding-inline:6px; }
  .lib-add svg { display:none; }
}
</style>
