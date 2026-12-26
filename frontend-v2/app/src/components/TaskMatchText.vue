<script setup lang="ts">
import type { TaskMatch } from '../utils/taskSearch'

defineProps<{ title: string; hit?: TaskMatch }>()
</script>

<template>
  <span v-if="!hit || hit.field !== '标题'" class="name">{{ title }}</span>
  <span v-if="hit" :class="hit.field === '标题' ? 'name' : 'context'"><template v-if="hit.field !== '标题'">{{ hit.field }} · </template>{{ hit.before }}<mark>{{ hit.match }}</mark>{{ hit.after }}</span>
</template>

<style scoped>
.name,.context { overflow-wrap:anywhere; overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
.context { font:400 12px/1.55 var(--sans); color:var(--paper-ink-2); margin-top:4px; }
mark { background:var(--paper-tint); color:var(--paper-accent-text); font-weight:600; border-radius:3px; }
</style>
