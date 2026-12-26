<script setup lang="ts">
import { useTimeoutFn } from '@vueuse/core'
import type { EventDetail } from '../../api/schedule'
import AppIcon from '../AppIcon.vue'

defineProps<{ event: EventDetail }>()
const emit = defineEmits<{ close: [] }>()
useTimeoutFn(() => emit('close'), 5000)
</script>

<template>
  <div class="created" role="status">
    <span>已创建 · {{ event.date }} {{ event.start_time ?? '全天' }} · {{ event.title }}</span>
    <button aria-label="关闭新建提示" @click="emit('close')"><AppIcon name="x" :size="14" /></button>
  </div>
</template>

<style scoped>
.created { display: flex; gap: 8px; align-items: center; justify-content: space-between; font-size: 13px; color: var(--ink-2); overflow-wrap: anywhere; }
.created button { flex: none; width: 24px; height: 24px; border-radius: var(--radius-s); }
.created button:hover { background: var(--bg-raise); }
</style>
