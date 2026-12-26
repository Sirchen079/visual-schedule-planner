<script setup lang="ts">
import { ref } from 'vue'
import type { FreeSlot, ScheduleEntry } from '../../api/schedule'
import type { PlanTarget, SavedPlan } from '../../utils/taskSchedule'
import TaskPlanPicker from './TaskPlanPicker.vue'
import ScheduleNotice from './ScheduleNotice.vue'

const emit = defineEmits<{ view: [entry: ScheduleEntry]; scheduled: [entry: ScheduleEntry] }>()
const target = ref<PlanTarget>()
const saved = ref<SavedPlan>()
const removed = ref(false)

function dismiss() {
  saved.value = undefined
  removed.value = false
}
function open(date: string, slot?: FreeSlot) {
  dismiss()
  target.value = { date, slot }
}
function complete(result: SavedPlan) {
  saved.value = result
  emit('scheduled', result.entry)
}
defineExpose({ open, dismiss })
</script>

<template>
  <TaskPlanPicker v-if="target" :target="target" @close="target = undefined" @saved="complete" @removed="removed = true; saved = $event" />
  <ScheduleNotice v-if="saved" :item="saved" :removed="removed" @open="emit('view', saved.entry); dismiss()" @close="dismiss" />
</template>
