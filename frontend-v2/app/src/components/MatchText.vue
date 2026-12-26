<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ text: string; term: string; context?: number }>()
// 按字面拆分，保留大小写和特殊符号，长标题与草稿从命中位置附近开始。
const parts = computed(() => {
  const { text, context } = props
  const query = props.term.trim().toLowerCase()
  const start = query ? text.toLowerCase().indexOf(query) : -1
  if (start < 0) return { before: text }
  const left = context == null ? 0 : Math.max(0, start - context)
  const end = start + query.length
  return {
    before: (left > 0 ? '…' : '') + text.slice(left, start),
    match: text.slice(start, end),
    after: text.slice(end),
  }
})
</script>

<template>
  {{ parts.before }}<mark v-if="parts.match">{{ parts.match }}</mark>{{ parts.after }}
</template>

<style scoped>
mark { color: var(--ink); background: var(--amber-ring); border-radius: 3px; font-weight: 600; }
</style>
