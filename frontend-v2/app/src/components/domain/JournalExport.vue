<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { exportJournal, journalRange, type JournalFilter, type JournalRange } from '../../api/journal'
import { addDays, addMonths, firstOfMonth } from '../../utils/date'
import FormDialog from './FormDialog.vue'
import './RecordForm.css'

const props = defineProps<{ day: string; query: string }>()
const emit = defineEmits<{ close: [] }>()
const start = ref('')
const end = ref('')
const term = ref(props.query)
const selected = ref<JournalRange>()
const error = ref('')
const busy = ref(false)
const revision = ref(0)
const invalid = computed(() => !!(start.value && end.value && start.value > end.value))
const filters = computed<JournalFilter>(() => ({
  start: start.value || undefined, end: end.value || undefined, query: term.value.trim(),
}))

function period(mode: 'day' | 'month' | 'all') {
  start.value = mode === 'day' ? props.day : mode === 'month' ? firstOfMonth(props.day) : ''
  end.value = mode === 'day' ? props.day : mode === 'month' ? addDays(addMonths(props.day, 1), -1) : ''
}
watch([filters, revision], ([values], before, cleanup) => {
  selected.value = undefined
  error.value = ''
  if (invalid.value) return
  const controller = new AbortController()
  const timer = setTimeout(async () => {
    try {
      const data = await journalRange(values, controller.signal)
      if (!controller.signal.aborted) selected.value = data
    } catch (e) {
      if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : '日记读取失败'
    }
  }, before?.length ? 160 : 0)
  cleanup(() => { clearTimeout(timer); controller.abort() })
}, { immediate: true })
async function download() {
  if (!selected.value?.count || busy.value || invalid.value) return
  const { first, last } = selected.value
  busy.value = true
  error.value = ''
  try {
    await exportJournal(filters.value, '知时日记-' + (first === last ? first : first + '至' + last) + '.md')
    emit('close')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '日记导出失败，请重试。'
  } finally { busy.value = false }
}
</script>

<template>
  <FormDialog title="导出日记" :busy="busy" :error="error" @close="emit('close')">
    <form id="journal-export" @submit.prevent="download">
      <div class="shortcuts full">
        <button type="button" @click="period('day')">当前页</button>
        <button type="button" @click="period('month')">{{ day.slice(0, 7) }}</button>
        <button type="button" @click="period('all')">全部日期</button>
      </div>
      <label>开始日期<input class="in" type="date" v-model="start" :max="end || undefined"></label>
      <label>结束日期<input class="in" type="date" v-model="end" :min="start || undefined"></label>
      <label class="full">搜索词<input class="in" data-focus type="search" v-model="term" placeholder="可选，按日期、正文或心情筛选"></label>
      <div class="full">
        <div class="count" role="status">
          <template v-if="invalid">结束日期不能早于开始日期。</template>
          <template v-else-if="selected?.count">
            <strong>{{ selected.count }} 篇</strong>
            <span>{{ selected.first }}<template v-if="selected.first !== selected.last"> 至 {{ selected.last }}</template></span>
          </template>
          <template v-else-if="selected">没有符合条件的正式日记。</template>
          <button type="button" v-else-if="error" @click="revision++">重新统计</button>
          <template v-else>正在统计…</template>
        </div>
        <p class="hint">仅导出已保存的版本，按日期从早到晚排列，保留心情和正文。草稿和回收站内容不包含在内。</p>
      </div>
    </form>
    <template #actions>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button type="submit" form="journal-export" class="submit" :disabled="!selected?.count || invalid || busy">
        {{ busy ? '正在导出…' : '导出 Markdown' }}
      </button>
    </template>
  </FormDialog>
</template>

<style scoped>
.shortcuts, .count { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.shortcuts button, .count button { font-size: 13px; color: var(--amber-soft); padding: 4px 2px; }
.shortcuts button:hover, .count button:hover { text-decoration: underline; }
.count { margin-bottom: 8px; font-size: 13px; color: var(--ink-2); }
.count strong { font: 600 18px var(--serif); color: var(--ink); }
.count span { font: 12px var(--mono); }
</style>
