<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { searchFiles, type FilePage, type LibraryFile } from '../api/files'
import { humanSize, mdStatusLabel, parseStatusLabel } from '../stores/library'
import FormDialog from './domain/FormDialog.vue'
import AppIcon from './AppIcon.vue'
import MatchText from './MatchText.vue'

const props = defineProps<{
  mode: 'chat' | 'project'
  existing: number[]
  available?: number
  busy?: boolean
  error?: string
}>()
defineEmits<{ close: []; picked: [files: LibraryFile[]] }>()

const chat = props.mode === 'chat'
const query = ref('')
const list = ref<HTMLElement>()
const result = ref<FilePage>()
const selected = ref<LibraryFile[]>([])
const existing = computed(() => new Set(props.existing))
const chosen = computed(() => new Set(selected.value.map(f => f.id)))
const full = computed(() => props.available != null && selected.value.length >= props.available)
const limit = 20
const loading = ref(false)
const error = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let revision = 0

async function load(offset = 0) {
  clearTimeout(timer)
  const request = ++revision
  loading.value = true
  error.value = ''
  try {
    const data = await searchFiles({query: query.value.trim(), kind: chat ? 'attachment' : 'document', limit, offset})
    if (request !== revision) return
    result.value = data
    if (list.value) list.value.scrollTop = 0
  } catch (e) {
    if (request === revision) error.value = e instanceof Error ? e.message : '读取资料库失败'
  } finally {
    if (request === revision) loading.value = false
  }
}

watch(query, () => {
  revision++
  loading.value = true
  error.value = ''
  clearTimeout(timer)
  timer = setTimeout(load, 160)
})
watch(existing, ids => { selected.value = selected.value.filter(f => !ids.has(f.id)) })
onBeforeUnmount(() => { clearTimeout(timer); revision++ })
void load()

function toggle(file: LibraryFile) {
  if (chosen.value.has(file.id)) selected.value = selected.value.filter(f => f.id !== file.id)
  else selected.value.push(file)
}
function detail(file: LibraryFile) {
  const url = file.source_url
  return url && url.toLowerCase().includes(query.value.trim().toLowerCase()) ? url : file.notes || url
}
function status(file: LibraryFile) {
  return file.remaining_scan_pages
    ? mdStatusLabel(file.md_status) + ' · 剩 ' + file.remaining_scan_pages + ' 页'
    : file.parse_status === 'parsed' ? '' : parseStatusLabel(file.parse_status)
}
</script>

<template>
  <Teleport to="body">
    <FormDialog wide :title="chat ? '从资料库添加附件' : '关联资料库文档'" :busy="busy" :error="props.error" @close="$emit('close')">
      <div class="picker">
        <form class="search" role="search" @submit.prevent="load()">
          <AppIcon name="search" :size="16"/>
          <input v-model="query" type="search" data-focus :disabled="busy" aria-label="搜索资料库"
            :placeholder="chat ? '搜索文件名、备注或网页地址' : '搜索文档名称或备注'" />
        </form>
        <div v-if="selected.length" class="selection" aria-label="已选资料">
          <button v-for="f in selected" :key="f.id" :title="f.original_name" :disabled="busy"
            :aria-label="'取消选择 ' + f.original_name" @click="toggle(f)">
            <span>{{ f.original_name }}</span><AppIcon name="x" :size="13"/>
          </button>
        </div>
        <div class="navigation">
          <span role="status">{{ loading ? '正在查找…' : error ? '读取失败' : full ? '已达草稿附件上限' : '共 ' + (result?.total ?? 0) + ' 份' }}</span>
          <template v-if="result && result.total > limit">
            <button :disabled="busy || loading || !result.offset" @click="load(result.offset-limit)">上一页</button>
            <span>{{ result.offset / limit + 1 }} / {{ Math.ceil(result.total / limit) }}</span>
            <button :disabled="busy || loading || result.offset + limit >= result.total" @click="load(result.offset+limit)">下一页</button>
          </template>
        </div>
        <div ref="list" class="options" :aria-busy="loading">
          <p v-if="error" role="alert">{{ error }} <button @click="load()">重试</button></p>
          <template v-else-if="result">
            <p v-if="!result.total && !loading">
              <template v-if="query.trim()">没有匹配的资料。<button @click="query = ''">清除搜索</button></template>
              <template v-else>{{ chat ? '暂无可用附件，可在输入框上传文件。' : '暂无文档，可在项目里上传学习材料。' }}</template>
            </p>
            <label v-for="f in result.items" :key="f.id" :class="{chosen:chosen.has(f.id)}">
              <input type="checkbox" :aria-label="f.original_name" :checked="existing.has(f.id) || chosen.has(f.id)"
                :disabled="busy || loading || existing.has(f.id) || (full && !chosen.has(f.id))" @change="toggle(f)"/>
              <span class="description">
                <span class="name" :title="f.original_name"><MatchText :text="f.original_name" :term="query" :context="18"/></span>
                <span v-if="detail(f)" class="note"><MatchText :text="detail(f)!" :term="query" :context="14"/></span>
                <span class="meta">
                  <time :datetime="f.uploaded_at">{{ f.uploaded_at.replace('T', ' ').slice(0,16) }}</time>
                  <span>{{ f.resource_type === 'file' ? humanSize(f.size) : '网页快照' }}</span>
                  <span v-if="status(f)">{{ status(f) }}</span>
                </span>
              </span>
              <span v-if="existing.has(f.id)" class="added">{{ chat ? '已添加' : '已关联' }}</span>
            </label>
          </template>
        </div>
      </div>
      <template #actions>
        <button class="cancel" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="confirm" :disabled="busy || !selected.length" @click="$emit('picked', selected)">
          {{ busy ? '关联中…' : chat ? '添加到草稿' : '关联到项目' }}{{ selected.length ? ' (' + selected.length + ')' : '' }}
        </button>
      </template>
    </FormDialog>
  </Teleport>
</template>

<style scoped>
.picker { font:14px/1.5 var(--sans); }
.search, .navigation, .selection, .selection button, .options label, .meta { display:flex; align-items:center; gap:8px; }
.search { background:var(--bg-sink); color:var(--ink-3); border:1px solid var(--line-2); border-radius:7px; padding:0 10px; }
.search:focus-within { border-color:var(--amber); }
.search input { flex:1; min-width:0; font:inherit; color:var(--ink); padding:8px 0; background:none; border:0; outline:none; }
button { min-height:30px; padding:4px 9px; border-radius:7px; font:13px/1.5 var(--sans); color:var(--ink-2); }
button:hover:not(:disabled), label:hover:not(:has(:disabled)) { color:var(--ink); background:var(--ink-wash); }
button:disabled { opacity:.5; cursor:default; }
button:focus-visible, label:has(:focus-visible) { outline:2px solid var(--amber); outline-offset:-2px; }
.navigation { padding-block:6px; min-height:42px; color:var(--ink-2); font-size:13px; gap:4px; }
.navigation span:first-child { margin-right:auto; }
.navigation span + button { flex:none; padding-inline:6px; }
.options { height:clamp(130px,46dvh,396px); overflow:auto; overscroll-behavior:contain; border-top:1px solid var(--line); }
.options label { border-bottom:1px solid var(--line); padding:9px 8px; gap:12px; cursor:pointer; }
.options label:has(:disabled) { cursor:default; color:var(--ink-3); }
.options input { flex:none; accent-color:var(--amber); height:16px; width:16px; }
.options .chosen, .selection button { background:var(--amber-wash); }
.description { min-width:0; flex:1; }
.name, .note, .selection button span { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.name { font-weight:550; }
.note { color:var(--ink-2); font-size:13px; }
.meta, .added { color:var(--ink-3); font-size:12px; }
.meta { flex-wrap:wrap; gap:0 12px; font-family:var(--mono); margin-top:2px; }
.options p { text-align:center; color:var(--ink-2); margin:20px auto; overflow-wrap:anywhere; }
.options p button { text-decoration:underline; }
.selection { gap:4px; max-height:72px; margin-top:8px; overflow:auto; flex-wrap:wrap; }
.selection button { max-width:min(260px,100%); border:1px solid var(--amber-border); }
.selection button svg { flex:none; }
.confirm, .cancel { padding:7px 14px; }
.confirm, .confirm:hover:not(:disabled) { font-weight:600; color:var(--btn-new-text); background:var(--btn-new-bg); }
.confirm:hover:not(:disabled) { filter:brightness(1.08); }
@media (max-height:640px) {
  .selection { max-height:64px; }
  .options { height:clamp(112px,calc(100dvh - 374px),300px); }
}
@media (max-width:420px) {
  .navigation { font-size:12px; }
  .options label { gap:8px; padding-inline:4px; }
  .options .name { white-space:normal; overflow-wrap:anywhere; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
}
</style>
