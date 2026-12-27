<script setup lang="ts">
import type { BackupInfo } from '../../stores/backup'

defineProps<{ info: BackupInfo; expanded?: boolean }>()
const labels: [keyof BackupInfo['counts'], string][] = [
  ['tasks', '任务'], ['events', '日程'], ['journal_entries', '日记'], ['journal_drafts', '日记草稿'],
  ['ledger_entries', '账目'], ['library_files', '资料'], ['files', '本地附件'],
  ['ai_conversations', '对话'], ['research_projects', '研究项目'], ['habits', '习惯'], ['goals', '目标'],
]
function formatSize(bytes: number) {
  if (bytes < 1024 ** 2) return (bytes / 1024).toFixed(1) + ' KB'
  if (bytes < 1024 ** 3) return (bytes / 1024 ** 2).toFixed(1) + ' MB'
  return (bytes / 1024 ** 3).toFixed(2) + ' GB'
}
</script>

<template>
  <details :open="expanded">
    <summary>备份内容<span>{{ formatSize(info.size) }} · v{{ info.version }}</span></summary>
    <dl>
      <div v-for="[key, label] in labels" :key="key">
        <dt>{{ label }}</dt>
        <dd>{{ info.counts[key].toLocaleString('zh-CN') }}</dd>
      </div>
    </dl>
    <p>计数包含回收站中的任务和资料。链接只计入资料，附件另列。</p>
  </details>
</template>

<style scoped>
details { margin-top: 4px; font-size: 12px; color: var(--ink-2); }
summary { width: fit-content; max-width: 100%; padding: 5px 0; color: var(--ink-2); cursor: pointer; }
summary span { margin-left: 12px; font: 11.5px var(--mono); color: var(--ink-3); overflow-wrap: anywhere; }
summary:hover { color: var(--amber-soft); }
summary:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(122px, 100%), 1fr)); gap: 0 24px; padding-block: 4px; }
dl div { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--line); padding: 6px 0; }
dd { color: var(--ink); font: 500 12.5px var(--mono); }
p { margin-top: 4px; color: var(--ink-3); }
</style>
