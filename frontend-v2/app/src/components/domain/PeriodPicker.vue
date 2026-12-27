<script setup lang="ts">
import { computed } from 'vue'
import { useLocalClock } from '../../stores/clock'
import { addDays, mondayOf } from '../../utils/date'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ day: string; weekly: boolean }>()
const emit = defineEmits<{ change: [day: string, weekly: boolean] }>()
const clock = useLocalClock()
const start = computed(() => props.weekly ? mondayOf(props.day) : props.day)
const current = computed(() => props.weekly ? start.value === mondayOf(clock.today) : props.day === clock.today)
const dateRange = computed(() => {
  const first = start.value
  const end = addDays(first, 6)
  return first + ' 至 ' + (first.slice(0, 4) === end.slice(0, 4) ? end.slice(5) : end)
})

function changeDate(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.value && input.validity.valid) emit('change', input.value, props.weekly)
  else input.value = props.day
}
function move(step: number) {
  const next = addDays(props.day, step * (props.weekly ? 7 : 1))
  emit('change', next <= clock.today ? next : clock.today, props.weekly)
}
</script>

<template>
  <div class="period-picker">
    <div class="switch" role="group" aria-label="统计周期">
      <button type="button" :aria-pressed="!weekly" @click="emit('change', day, false)">按天</button>
      <button type="button" :aria-pressed="weekly" @click="emit('change', day, true)">按周</button>
    </div>
    <div class="navigator">
      <button type="button" class="prev" :aria-label="weekly ? '上一周' : '前一天'" @click="move(-1)">
        <AppIcon name="chevron-down" :size="15" />
      </button>
      <input type="date" :value="day" :max="clock.today" :aria-label="weekly ? '选择周内任一天' : '选择日期'" @change="changeDate" />
      <button type="button" class="next" :aria-label="weekly ? '下一周' : '后一天'" :disabled="current" @click="move(1)">
        <AppIcon name="chevron-down" :size="15" />
      </button>
      <button type="button" class="today" :disabled="current" @click="emit('change', clock.today, weekly)">{{ weekly ? '本周' : '今天' }}</button>
    </div>
    <span v-if="weekly" class="range">{{ dateRange }}</span>
  </div>
</template>

<style scoped>
.period-picker,.switch,.navigator,button { display:flex; align-items:center; }
.period-picker { flex-wrap:wrap; gap:8px 14px; }
.switch { gap:2px; padding:3px; background:var(--ink-wash); border-radius:10px; }
button,input { min-height:32px; background:transparent; color:var(--ink-2); border-radius:7px; font:13px/1.4 var(--sans); }
button { justify-content:center; min-width:32px; padding-inline:10px; }
button[aria-pressed="true"] { color:var(--terra-soft); background:var(--bg-raise); font-weight:600; box-shadow:0 1px 2px #0002; }
button:disabled { color:var(--ink-3); cursor:default; }
button:not([aria-pressed="true"],:disabled):hover { color:var(--ink); background:var(--ink-wash); }
button:focus-visible,input:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
.navigator { gap:2px; }
.prev,.next { padding:0; }
.prev :deep(svg) { transform:rotate(90deg); }
.next :deep(svg) { transform:rotate(-90deg); }
input { width:142px; font:13px var(--mono); padding:4px 7px; background:var(--bg-app); border:1px solid var(--line-2); color:var(--ink); }
.today { padding-inline:7px; color:var(--amber-soft); }
.range { font:12px var(--mono); color:var(--ink-2); }
@media(max-width:420px) { .navigator { width:100%; justify-content:space-between; } }
</style>
