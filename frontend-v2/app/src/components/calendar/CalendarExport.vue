<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { toIsoDate } from '../../utils/date'
import DetailDialog from './DetailDialog.vue'

const emit = defineEmits<{ close: []; exported: [count: number] }>()
const choices = [
  { key: 'events', title: '独立日程', detail: '包含标题、时间、地点、备注和重复规则。' },
  { key: 'schedules', title: '任务排期', detail: '包含任务标题和每次安排的日期、时间。' },
  { key: 'deadlines', title: '任务截止', detail: '用截止时间标记到期任务。只有日期时显示为全天。' },
] as const
const selected = reactive({ events: true, schedules: false, deadlines: false })
const busy = ref(false)
const error = ref('')
const any = computed(() => Object.values(selected).some(Boolean))

async function download() {
  if (busy.value || !any.value) return
  busy.value = true
  error.value = ''
  try {
    const query = new URLSearchParams()
    for (const { key } of choices) query.set(key, String(selected[key]))
    const response = await fetch('/api/ical/export?' + query, { cache: 'no-store' })
    if (!response.ok) throw new Error(`导出失败（HTTP ${response.status}），请重试。`)
    const content = await response.text()
    if (!content.startsWith('BEGIN:VCALENDAR')) throw new Error('导出内容异常，请重试。')
    const count = content.match(/^BEGIN:VEVENT\r?$/gm)?.length ?? 0
    if (!count) {
      error.value = '所选类别中没有可导出的内容。请尝试选择其他类别。'
      return
    }
    const url = URL.createObjectURL(new Blob([content], { type: 'text/calendar;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `知时日程-${toIsoDate(new Date())}.ics`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 60000)
    emit('exported', count)
    emit('close')
  } catch (e) {
    error.value = e instanceof TypeError ? '无法连接知时的本地服务，请稍后重试。' : e instanceof Error ? e.message : '导出失败，请重试。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DetailDialog open label="导出日历" @close="!busy && emit('close')">
    <form @submit.prevent="download">
      <fieldset :disabled="busy">
        <legend>选择要写入 .ics 文件的内容</legend>
        <p>导出所有日期。任务只包含未完成项，不包含任务说明、排期备注或提醒。</p>
        <label v-for="item in choices" :key="item.key">
          <input v-model="selected[item.key]" type="checkbox" :data-initial-focus="item.key === 'events' || undefined"
            :aria-label="item.title" @change="error = ''" />
          <span>{{ item.title }}<small>{{ item.detail }}</small></span>
        </label>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="actions">
          <button type="button" @click="emit('close')">取消</button>
          <button class="primary" :disabled="!any">{{ busy ? '导出中…' : '下载日历文件' }}</button>
        </div>
      </fieldset>
    </form>
  </DetailDialog>
</template>

<style scoped>
fieldset { padding:0; margin:0; min-width:0; border:0; }
legend { font:600 21px/1.45 var(--serif); }
label { display:flex; align-items:flex-start; gap:12px; padding:13px 6px; border-top:1px solid var(--paper-line); font-size:14px; font-weight:600; cursor:pointer; }
input { width:16px; height:16px; margin-top:2px; accent-color:var(--paper-accent-text); }
small,p { display:block; font:400 13px/1.6 var(--sans); color:var(--paper-ink-3); }
small { margin-top:4px; }
p { margin:8px 0 18px; }
[role=alert] { color:var(--paper-accent-text); }
.actions { display:flex; gap:10px; justify-content:flex-end; margin-top:16px; }
button { border-radius:7px; padding:8px 14px; font-size:13px; color:var(--paper-ink-2); border:1px solid var(--paper-line); }
button:hover { background:var(--paper-tint); }
.primary { color:var(--paper-hi); background:var(--paper-accent-text); border-color:transparent; }
.primary:hover { background:var(--paper-ink-2); }
button:disabled { opacity:.55; cursor:default; }
:focus-visible { outline:2px solid var(--paper-accent-text); outline-offset:2px; }
</style>
