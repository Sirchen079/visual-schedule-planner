<script setup lang="ts">
import { computed } from 'vue'
import { useTimeoutFn } from '@vueuse/core'
import type { EventDetail } from '../../api/schedule'
import type { Task } from '../../api/tasks'
import { repeatRuleText } from '../../utils/recurrence'
import { planTime, type SavedPlan } from '../../utils/taskSchedule'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ item: EventDetail | Task | SavedPlan; removed?: boolean }>()
const emit = defineEmits<{ close: []; open: [] }>()
const { start, stop } = useTimeoutFn(() => emit('close'), 7000)
const summary = computed(() => {
  const { item } = props
  if ('entry' in item) return `${props.removed ? '已移除排期' : '已安排'} · ${item.entry.date} ${planTime(item.entry)}`
  if ('due_date' in item) {
    const when = [item.due_date?.slice(0, 10), item.due_time].filter(Boolean).join(' ')
    return when ? `已创建 · ${when} 截止` : '已创建'
  }
  const repeat = item.recur_rrule ? ' · ' + repeatRuleText(item.repeat_note, item.recur_rrule) : ''
  return `已创建 · ${item.date} ${item.start_time ?? '全天'}${repeat}`
})
</script>

<template>
  <div role="status" class="notice" :class="'entry' in item ? 'plan-notice' : 'created'"
    @focusin="stop" @focusout="start" @mouseenter="stop" @mouseleave="start">
    <span :title="item.title">{{ summary }} · {{ item.title }}</span>
    <button class="view" @click="emit('open')">{{ 'date' in item ? '查看日程' : '查看任务' }}</button>
    <button :aria-label="'entry' in item ? '关闭排期提示' : '关闭新建提示'" @click="emit('close')"><AppIcon name="x" :size="14" /></button>
  </div>
</template>

<style scoped>
.notice { display:flex; gap:8px; align-items:center; font-size:13px; color:var(--ink-2); }
span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
button { flex:none; padding:6px; font-size:12px; color:var(--amber-soft); border-radius:var(--radius-s); }
button:hover { background:var(--bg-sink); }
</style>
