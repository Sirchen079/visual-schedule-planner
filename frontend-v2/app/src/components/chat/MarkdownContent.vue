<script setup lang="ts">
import { computed } from 'vue'
import { renderMarkdown } from '../../utils/md'

const props = defineProps<{ content: string }>()
// A streamed delta changes only its own message; saved formulas keep their render.
const html = computed(() => renderMarkdown(props.content))
</script>

<template><div class="markdown-content" v-html="html" /></template>

<style scoped>
.body {
  min-width: 0;
  max-width: 100%;
  white-space: normal;
  font-size: 14.5px;
  line-height: 1.72;
  color: var(--ink);
  word-break: break-word;
}
.body :deep(p) {
  margin: 0 0 0.45em;
}
.body :deep(p:last-child) {
  margin-bottom: 0;
}
.body :deep(h1), .body :deep(h2), .body :deep(h3),
.body :deep(h4), .body :deep(h5), .body :deep(h6) {
  font-family: var(--serif); line-height: 1.4; margin: 0.9em 0 0.35em; font-weight: 600;
}
.body :deep(h1) { font-size: 1.45em; }
.body :deep(h2) { font-size: 1.3em; }
.body :deep(h3) { font-size: 1.15em; }
.body :deep(h4), .body :deep(h5), .body :deep(h6) { font-size: 1em; }
.body :deep(:first-child) { margin-top: 0; }
.body :deep(a) { color: var(--amber-soft); text-decoration: underline; text-underline-offset: 3px; overflow-wrap: anywhere; }
.body :deep(blockquote) { margin: 0.5em 0; padding: 0.3em 0.8em; border-inline-start: 1px solid var(--line-2); color: var(--ink-2); }
.body :deep(hr) { border: 0; border-top: 1px solid var(--line-2); margin: 0.8em 0; }
.body :deep(pre) { max-width: 100%; overflow-x: auto; padding: 12px; margin: 0.6em 0; background: var(--bg-sink); border: 1px solid var(--line); border-radius: 7px; tab-size: 2; }
.body :deep(pre code) { display: block; border: 0; padding: 0; white-space: pre; overflow-wrap: normal; word-break: normal; background: transparent; }
.body :deep(.task-list-item) { list-style: none; }
.body :deep(ul),
.body :deep(ol) {
  padding-left: 1.5em;
  margin: 0.2em 0 0.45em;
}
.body :deep(ul) {
  list-style: disc;
}
.body :deep(ol) {
  list-style: decimal;
}
.body :deep(li) {
  margin: 0.15em 0;
}
.body :deep(strong) {
  color: var(--amber-soft);
  font-weight: 600;
}
.body :deep(code) {
  font-family: var(--mono);
  font-size: 0.88em;
  background: var(--bg-sink);
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 0.1em 0.35em;
}
.body :deep(table) {
  display: block;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 0.3em 0 0.6em;
  font-size: 13px;
  max-width: 100%;
}
.body :deep(th),
.body :deep(td) {
  border: 1px solid var(--line-2);
  padding: 0.3em 0.7em;
  text-align: left;
  vertical-align: top;
}
.body :deep(th) {
  color: var(--amber-soft);
  background: var(--bg-sink);
  font-weight: 600;
  white-space: nowrap;
}
</style>
