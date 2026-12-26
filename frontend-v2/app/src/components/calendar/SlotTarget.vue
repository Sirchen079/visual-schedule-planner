<script setup lang="ts">
import { computed, ref } from 'vue'
import type { EventSlot } from '../../api/schedule'
import { AXIS_END_MIN, AXIS_MINUTES, AXIS_START_MIN, minutesToHm } from '../../utils/date'

const props = defineProps<{ date: string }>()
const emit = defineEmits<{ create: [slot: EventSlot] }>()
const step = 15
const minute = ref(9 * 60)
const origin = ref<number | null>(null)
const active = ref(false)
const lastStart = AXIS_END_MIN - step
const start = computed(() => Math.min(origin.value ?? minute.value, minute.value, lastStart))
const end = computed(() => origin.value === null || origin.value === minute.value
  ? Math.min(start.value + 30, AXIS_END_MIN)
  : Math.max(origin.value, minute.value))
const label = computed(() => minutesToHm(start.value) + '–' + minutesToHm(end.value))
const marker = computed(() => ({
  top: (start.value - AXIS_START_MIN) * 100 / AXIS_MINUTES + '%',
  height: (end.value - start.value) * 100 / AXIS_MINUTES + '%',
}))

function select() {
  emit('create', { date:props.date, start_time:minutesToHm(start.value), end_time:minutesToHm(end.value) })
  cancel()
}
function cancel() {
  origin.value = null
  active.value = false
}
function snap(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const position = (event.clientY - rect.top) / rect.height
  const value = AXIS_START_MIN + Math.round(position * AXIS_MINUTES / step) * step
  return Math.max(AXIS_START_MIN, Math.min(AXIS_END_MIN, value))
}
function begin(event: PointerEvent) {
  if (event.button !== 0) return
  const target = event.currentTarget as HTMLElement
  target.setPointerCapture(event.pointerId)
  minute.value = origin.value = snap(event)
  active.value = true
}
function move(event: PointerEvent) {
  minute.value = snap(event)
  active.value = true
}
function finish(event: PointerEvent) {
  if (origin.value === null) return
  minute.value = snap(event)
  select()
}
function keyboard(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (origin.value !== null) event.stopPropagation()
    cancel()
    return
  }
  if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
  event.preventDefault()
  event.stopPropagation()
  const delta = event.key === 'ArrowUp' ? -step : step
  minute.value = Math.max(AXIS_START_MIN, Math.min(lastStart, start.value + delta))
  active.value = true
}
</script>

<template>
  <button type="button" class="slot-target" :aria-label="`在 ${date} ${label} 新建日程，上下键调整时间`"
    @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="cancel"
    @pointerleave="origin === null && cancel()" @blur="cancel" @keydown="keyboard"
    @focus="active = true" @click="$event.detail === 0 && select()">
    <span v-if="active" class="slot-marker" :style="marker" :class="{ dragging:origin !== null }" aria-hidden="true">
      <span :class="{ below:start < AXIS_START_MIN + 60 }">{{ label }}</span>
    </span>
  </button>
</template>

<style scoped>
.slot-target {
  position:absolute; inset:0; width:100%; height:100%; padding:0; border:0; background:transparent;
  cursor:crosshair; touch-action:pan-y; user-select:none;
  --slot-color:var(--paper-accent-text); --slot-bg:var(--paper-hi); --slot-wash:var(--paper-tint);
}
.slot-target:focus-visible { outline:1px dashed var(--slot-color); outline-offset:-2px; }
.slot-marker {
  pointer-events:none; position:absolute; inset-inline:2px; border-block:1px dashed var(--slot-color);
  background:var(--slot-wash); min-height:2px;
}
.slot-marker.dragging { border-block-style:solid; z-index:5; }
.slot-marker span {
  position:absolute; bottom:100%; left:50%; transform:translateX(-50%); padding:2px 5px;
  white-space:nowrap; font:500 11px/1.45 var(--mono); color:var(--slot-color);
  background:var(--slot-bg); border:1px solid var(--slot-color); border-radius:4px;
}
.slot-marker span.below { top:100%; bottom:auto; }
</style>
