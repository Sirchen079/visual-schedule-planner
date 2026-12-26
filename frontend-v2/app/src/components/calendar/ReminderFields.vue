<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ startTime?: string | null; disabled?: boolean; task?: boolean }>()
const limit = computed(() => props.task ? 20 : 8)
const maxMinutes = computed(() => props.task ? 525600 : 10080)
const offsets = defineModel<number[] | undefined>('offsets', { default: () => [] })
const reminderTime = defineModel<string | null | undefined>('reminderTime', { default: null })
const custom = ref<string | number>('')
const pending = computed(() => String(custom.value).trim() !== '')
const error = ref('')
const selected = computed(() => offsets.value ?? [])
const options = computed(() => [...new Set([0, 5, 15, 30, 60, 1440, ...selected.value])].sort((a, b) => a - b))
function label(value: number): string {
  if (value === 0) return props.task ? '截止时' : '准时'
  if (value % 1440 === 0) return `提前 ${value / 1440} 天`
  if (value % 60 === 0) return `提前 ${value / 60} 小时`
  return `提前 ${value} 分钟`
}
function toggle(value: number): void {
  error.value = ''
  if (selected.value.includes(value)) offsets.value = selected.value.filter(n => n !== value)
  else if (selected.value.length < limit.value) offsets.value = [...selected.value, value].sort((a, b) => a - b)
  else error.value = `最多设置 ${limit.value} 个提醒时间。`
}
function addCustom(): void {
  error.value = ''
  const value = Number(custom.value)
  if (!String(custom.value).trim() || !Number.isInteger(value) || value < 0 || value > maxMinutes.value) {
    error.value = `请输入 0 至 ${maxMinutes.value.toLocaleString('zh-CN')} 的整数分钟，最多提前 ${maxMinutes.value / 1440} 天。`; return
  }
  if (!selected.value.includes(value)) toggle(value)
  if (!error.value) custom.value = ''
}
function commitPending(): boolean {
  if (!pending.value) return true
  addCustom()
  return !error.value
}
defineExpose({ commitPending })
</script>

<template>
  <fieldset class="reminder-fields" :disabled="props.disabled">
    <legend v-if="!task">日程提醒</legend>
    <div class="reminder-options">
      <label v-for="value in options" :key="value" :class="{ selected: selected.includes(value) }">
        <input type="checkbox" :aria-label="label(value)" :checked="selected.includes(value)" :value="value"
          :disabled="!selected.includes(value) && selected.length >= limit" @change="toggle(value)" />{{ label(value) }}
      </label>
    </div>
    <div class="custom-reminder">
      <label>自定义提前分钟<input v-model="custom" type="number" min="0" :max="maxMinutes" step="1" placeholder="例如 90"
        @input="error = ''" @keydown.enter.prevent="addCustom" /></label>
      <button type="button" :disabled="!pending" @click="addCustom">添加</button>
      <button v-if="selected.length || pending" type="button" @click="offsets = []; error = ''; custom = ''">关闭提醒</button>
    </div>
    <label v-if="!task && !startTime && (selected.length || pending)" class="day-clock">全天日程的提醒时间
      <input type="time" :value="reminderTime ?? ''" required aria-label="全天日程提醒时间" @input="reminderTime = ($event.target as HTMLInputElement).value || null" />
    </label>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="pending" class="hint">保存时会包含这次输入。要设置多个时间，可先点“添加”。</p>
    <p v-else-if="task" class="hint">应用运行时按截止时间提醒。调整排期不会改变提醒时间。</p>
    <p v-else class="hint">{{ selected.length ? '提前时间以日程开始时刻为准，全天日程以所填时间为准。' : '未设置提醒。选择时间后保存即可开启。' }}应用运行时提醒，重新打开会补发最近漏过的提醒。</p>
  </fieldset>
</template>

<style scoped>
.reminder-fields { border:0; padding:0; margin:14px 0 8px; min-width:0; color:var(--ink-2); }
legend { font-size:13px; font-weight:600; margin-bottom:10px; }
.reminder-options { display:flex; flex-wrap:wrap; gap:7px; }
.reminder-options label { display:flex; align-items:center; gap:5px; border:1px solid var(--line-2); border-radius:6px; padding:6px 8px; font-size:12px; }
.reminder-options .selected { border-color:var(--amber); }
input[type=checkbox] { width:auto; accent-color:var(--amber); }
.custom-reminder { display:flex; align-items:flex-end; flex-wrap:wrap; gap:7px; margin:10px 0; }
.custom-reminder label,.day-clock { display:flex; flex-direction:column; gap:5px; font-size:12px; }
.custom-reminder input { width:130px; }
input[type=number],input[type=time] { padding:6px 8px; color:var(--ink); background:var(--bg-app); border:1px solid var(--line-2); border-radius:6px; font:inherit; }
button { padding:6px 9px; border:1px solid var(--line-2); border-radius:6px; font-size:12px; }
button:not(:disabled):hover { border-color:var(--amber); }
button:disabled { opacity:.55; cursor:default; }
.hint,.error { margin:8px 0 0; color:var(--ink-3); font-size:11px; line-height:1.7; }
.error { color:var(--amber); }
input:focus-visible,button:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
</style>
