<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { previewJournal, type JournalTrashPage, type JournalEntry } from '../../api/journal'
import { moodLabel, useJournalStore } from '../../stores/journal'
import { useLocalClock } from '../../stores/clock'
import FormDialog from './FormDialog.vue'
import './RecordForm.css'

const props = defineProps<{ id: number }>()
const emit = defineEmits<{ close: []; restored: [entry: JournalEntry] }>()
const journal = useJournalStore()
const clock = useLocalClock()
const page = ref<JournalTrashPage>()
const selected = ref('')
const error = ref('')
const busy = ref(false)
async function load() {
  error.value = ''
  try {
    page.value = await previewJournal(props.id)
    selected.value = page.value.occupied ? '' : page.value.date
  } catch (e) { error.value = e instanceof Error ? e.message : '日记读取失败' }
}
async function restore() {
  if (!selected.value || busy.value) return
  error.value = ''
  busy.value = true
  try {
    const result = await journal.restore(props.id, selected.value)
    emit('restored', result)
  } catch (e) { error.value = e instanceof Error ? e.message : '日记恢复失败' }
  finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <FormDialog :title="page ? page.date + ' · 已删除的日记' : '恢复日记'" :error="error" :busy="busy"
    error-field="#restore-day" @close="emit('close')">
    <form v-if="page" id="recover-journal" @submit.prevent="restore">
      <div class="full">
        <p class="hint">{{ page.deleted_at.slice(0,16).replace('T', ' ') }} 删除 · {{ page.length }} 字
          <template v-if="page.mood"> · {{ moodLabel(page.mood) }}</template>
        </p>
        <p class="preview" tabindex="0">{{ page.content || '（空白）' }}</p>
      </div>
      <label class="full">恢复到
        <input type="date" id="restore-day" class="in" v-model="selected" required :disabled="busy" :max="clock.today" @input="error = ''">
      </label>
      <div class="full">
        <p class="hint">{{ page.occupied ? '原日期已有日记，请选择另一个空白日期。' : '可以恢复到原日期，也可以选择其他空白日期。' }}已有草稿会保留。</p>
        <button v-if="page.suggestion" type="button" class="suggest" :disabled="busy"
          @click="selected = page.suggestion; error = ''">使用最近空白日 · {{ page.suggestion }}</button>
      </div>
    </form>
    <p v-else-if="!error" class="hint" role="status">正在读取日记…</p>
    <template #actions>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button v-if="page" type="submit" class="submit" form="recover-journal" :disabled="busy || !selected">
        {{ busy ? '恢复中…' : '恢复日记' }}
      </button>
      <button type="button" v-else-if="error" @click="load">重试</button>
    </template>
  </FormDialog>
</template>

<style scoped>
.suggest { font-size: 13px; color: var(--amber-soft); margin-top: 6px; padding: 4px 0; }
.suggest:hover { text-decoration: underline; }
.preview {
  white-space: pre-wrap; overflow-wrap: anywhere; overflow: auto; max-height: min(30dvh, 260px);
  margin: 8px 0 0; border-radius: 7px; padding: 12px; color: var(--ink);
  font: 14px/1.8 var(--sans); background: var(--bg-app);
}
</style>
