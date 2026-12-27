<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ text: string; start: number; label: string }>()

// File rows are encoded by _format_table. Generated dividers are not source rows.
const rows = computed(() => props.text.split('\n')
  .filter((_, i) => props.start !== 1 || i !== 1)
  .map((line, i) => ({
    number: props.start + i,
    cells: line.slice(2, -2).split(' | ').map(s => s.replace(/\\\|/g, '|')),
  }))
  .filter(row => row.cells.some(Boolean)))
function letter(n: number) {
  let result = ''
  for (; n > 0; n = Math.floor((n-1) / 26)) result = String.fromCharCode(65 + (n-1) % 26) + result
  return result
}
const columns = computed(() => rows.value[0]?.cells.map((_, i) => ({i, title: letter(i + 1)}))
  .filter(col => rows.value.some(row => row.cells[col.i])))
</script>

<template>
  <div v-if="rows.length" class="grid" data-grid tabindex="0" role="region" :aria-label="label">
    <table>
      <thead>
        <tr>
          <th scope="col" aria-label="行号" />
          <th v-for="col in columns" :key="col.i" scope="col" :aria-label="col.title" :data-label="col.title" />
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.number">
          <th scope="row" :aria-label="'第 ' + row.number + ' 行'" :data-label="row.number" />
          <td v-for="col in columns" :key="col.i" :title="col.title + row.number" data-match-cell>{{ row.cells[col.i] }}</td>
        </tr>
      </tbody>
    </table>
  </div>
  <p v-else class="empty">这段范围内没有可显示的单元格。</p>
</template>

<style scoped>
.grid { overflow-x:auto; max-width:100%; border:1px solid var(--line-2); border-radius:7px; }
.grid:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
table { width:max-content; min-width:100%; border-spacing:0; border-collapse:separate; }
th, td { padding:6px 12px; border-right:1px solid var(--line); border-bottom:1px solid var(--line); }
th { color:var(--ink-2); background:var(--bg-sink); font:12px/1.5 var(--mono); }
th::before { content:attr(data-label); }
th:first-child { position:sticky; left:0; width:1%; min-width:44px; white-space:nowrap; text-align:right; }
td { max-width:min(300px,60vw); min-width:68px; white-space:pre-wrap; overflow-wrap:anywhere; font:14px/1.65 var(--sans); font-variant-numeric:tabular-nums; }
tr:hover td { background:var(--ink-wash); }
tr > :last-child { border-right:0; }
tbody tr:last-child > * { border-bottom:0; }
.empty { font-size:13px; color:var(--ink-3); }
</style>
