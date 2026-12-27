<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import AppIcon from '../AppIcon.vue'

const props = withDefaults(defineProps<{ text: string; label?: string; caption?: string }>(), { label: '复制消息原文' })
const status = ref('')
let timeout: ReturnType<typeof setTimeout>
async function copy() {
  clearTimeout(timeout)
  try {
    await navigator.clipboard.writeText(props.text)
    status.value = '已复制'
  } catch {
    status.value = '请选中文字复制'
  }
  timeout = setTimeout(() => { status.value = '' }, 2300)
}
onBeforeUnmount(() => clearTimeout(timeout))
</script>

<template>
  <button v-if="text" type="button" class="message-copy" :aria-label="label" :title="label" @click="copy">
    <span role="status">{{ status || caption }}</span>
    <AppIcon :name="status === '已复制' ? 'check' : 'copy'" :size="14" />
  </button>
</template>

<style scoped>
.message-copy {
  display:inline-flex; align-items:center; justify-content:center; gap:4px;
  min-width:28px; min-height:28px; padding:2px 4px;
  color:var(--ink-3); font:12px var(--sans); white-space:nowrap; border-radius:var(--radius-s);
}
.message-copy:hover, .message-copy:focus-visible { background:var(--bg-sink); color:var(--ink); }
.message-copy span:empty { display:none; }
.message-copy span { color:var(--ink-2); }
</style>
