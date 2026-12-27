<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { Report } from '../api/reports'
import PeriodPicker from '../components/domain/PeriodPicker.vue'
import ReportArchive from '../components/domain/ReportArchive.vue'
import ReviewSheet from '../components/domain/ReviewSheet.vue'
import { useLocalClock } from '../stores/clock'
import { useFocusStore } from '../stores/focus'
import { useReportsStore } from '../stores/reports'
import { useRunStore } from '../stores/run'
import { useSettingsStore } from '../stores/settings'
import { mondayOf, parseIsoDate, toIsoDate } from '../utils/date'

const route = useRoute()
const router = useRouter()
const clock = useLocalClock()
const focus = useFocusStore()
const run = useRunStore()
const settings = useSettingsStore()
const store = useReportsStore()
const targetId = computed(() => Number(route.query.report) || undefined)
const archive = computed(() => !!targetId.value || route.query.tab === 'saved')
const day = computed(() => {
  const value = route.query.day
  return typeof value === 'string' && value <= clock.today && toIsoDate(parseIsoDate(value)) === value ? value : clock.today
})
const weekly = computed(() => route.query.period !== 'daily')
const type = computed(() => weekly.value ? 'weekly' : 'daily')
const label = computed(() => weekly.value ? '周报' : '日报')
const config = computed(() => settings.configs?.find(row => row.enabled))
const current = computed(() => store.review?.report_type === type.value &&
  store.review.period_start === (weekly.value ? mondayOf(day.value) : day.value) ? store.review : null)
const scroll = ref<HTMLElement>()
const generatingLocal = ref(false)
const notice = ref('')
const lastReport = ref<Report>()
let mounted = true

function view(date: string, week: boolean) {
  store.actionError = null
  notice.value = ''
  void router.replace({ query: { day: date === clock.today ? undefined : date, period: week ? 'weekly' : 'daily' } })
}
function openReview(row: Report) {
  const anchor = day.value >= row.period_start && day.value <= row.period_end ? day.value : row.period_start
  view(anchor, row.report_type === 'weekly')
}
function saved(id?: number) {
  store.actionError = null
  notice.value = ''
  void router.replace({ query: { period: route.query.period, day: route.query.day, tab: 'saved', report: id } })
}
function refresh() {
  if (!archive.value) void store.loadReview(type.value, day.value)
}
function reload() {
  if (archive.value) store.refreshKey++
  else refresh()
}
async function generate(local: boolean) {
  const chosenDate = day.value, kind = type.value
  generatingLocal.value = local
  notice.value = ''
  const row = await store.generate(kind, chosenDate, local)
  if (!row || !mounted) return
  if (!archive.value && chosenDate === day.value && kind === type.value) {
    await store.select(row.id, row)
    saved(row.id)
  } else {
    lastReport.value = row
    notice.value = row.title + ' 已保存。'
  }
}
watch([day, weekly, archive], async () => {
  store.actionError = null
  refresh()
  await nextTick()
  if (scroll.value) scroll.value.scrollTop = 0
}, { immediate: true })
watch([() => store.refreshKey, () => focus.revision], refresh)
watch(() => run.phase, (p, prev) => {
  if (prev && (p === 'completed' || p === 'cancelled')) reload()
})
onMounted(() => {
  if (settings.configs === null && !settings.loadingConfigs) void settings.loadConfigs()
  window.addEventListener('zhishi:tasks-changed', refresh)
  window.addEventListener('focus', refresh)
})
onBeforeUnmount(() => {
  mounted = false
  window.removeEventListener('zhishi:tasks-changed', refresh)
  window.removeEventListener('focus', refresh)
})
</script>

<template>
  <section class="reports-view">
    <div class="report-container">
      <nav aria-label="复盘与报告">
        <button type="button" :aria-pressed="!archive" @click="view(day, weekly)">本地复盘</button>
        <button type="button" :aria-pressed="archive" @click="saved()">已保存的报告</button>
        <button type="button" class="refresh" :disabled="archive ? store.loading : store.reviewLoading" @click="reload">刷新</button>
      </nav>
      <p v-if="notice" role="status">{{ notice }} <button type="button" @click="saved(lastReport?.id)">打开报告</button></p>
      <ReportArchive v-if="archive" :target-id="targetId" @leave-target="saved()" @review="openReview" />
      <div v-else ref="scroll" class="preview">
        <PeriodPicker :day="day" :weekly="weekly" @change="view" />
        <p v-if="store.reviewError" role="alert">{{ store.reviewError }} <button type="button" @click="refresh">重试</button></p>
        <p v-else-if="!current" class="hint" role="status">正在读取本地记录…</p>
        <template v-else>
          <div class="save">
            <button type="button" class="primary" :disabled="!!store.generating.length || store.reviewLoading" @click="generate(true)">
              {{ store.generating.length && generatingLocal ? '正在保存…' : '保存本地' + label }}
            </button>
            <button v-if="config" type="button" class="ai" :disabled="!!store.generating.length || store.reviewLoading" @click="generate(false)">
              {{ store.generating.length && !generatingLocal ? 'AI 生成中…' : 'AI 生成' + label }}
            </button>
            <p v-if="config" class="hint">AI 生成会把任务、标签和专注摘要发给 {{ config.name }}。</p>
            <p v-else-if="settings.configsError" class="hint">模型配置读取失败。<button type="button" @click="settings.loadConfigs()">重试</button></p>
            <p v-else-if="!settings.loadingConfigs" class="hint">本地保存不需要 AI。<RouterLink to="/settings?section=configs">配置模型</RouterLink></p>
          </div>
          <p v-if="store.actionError" role="alert">
            {{ store.actionError }}
            <template v-if="!generatingLocal">可直接保存本地{{ label }}，或<RouterLink to="/settings?section=configs">检查模型设置</RouterLink>。</template>
          </p>
          <ReviewSheet :review="current" :day="day" @day="view($event, false)" @refresh="refresh" />
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.reports-view { container-type:inline-size; display:flex; flex:1; min-height:0; min-width:0; }
.report-container { flex:1; display:flex; flex-direction:column; gap:14px; max-width:1140px; min-width:0; min-height:0; padding:4px clamp(14px,3cqw,36px) 16px; margin-inline:auto; }
nav,.save { display:flex; align-items:center; flex-wrap:wrap; gap:10px; }
nav { border-bottom:1px solid var(--line-2); gap:16px; }
button { font:500 13px/1.5 var(--sans); border-radius:7px; color:var(--ink-2); padding:6px 10px; min-height:32px; }
button:disabled { cursor:default; opacity:var(--ctl-disabled-opacity); }
button:focus-visible,a:focus-visible { outline:2px solid var(--amber); outline-offset:2px; }
button:hover:not(:disabled) { color:var(--ink); background:var(--ink-wash); }
nav button[aria-pressed] { padding:13px 0 11px; border-bottom:2px solid transparent; border-radius:0; font-size:15px; color:var(--ink-3); background:none; }
nav button[aria-pressed=true] { color:var(--ink); border-color:var(--terra-soft); font-weight:600; }
.refresh { margin-left:auto; }
.preview { overflow:auto; min-height:0; overscroll-behavior:contain; padding:4px 6px 12px; margin:-4px -6px; }
.save { margin-top:14px; padding-bottom:14px; border-bottom:1px solid var(--line-2); }
.save > button { min-height:36px; padding:7px 14px; }
.primary { font-weight:600; color:var(--btn-new-text); background:var(--btn-new-bg); }
.primary:hover:not(:disabled) { color:var(--btn-new-text); background:var(--btn-new-bg-hover); }
.ai { border:1px solid var(--line-2); color:var(--amber-soft); }
.hint { flex:1; margin:0; min-width:min(222px,100%); font:13px/1.6 var(--sans); color:var(--ink-3); overflow-wrap:anywhere; }
a { color:var(--terra-soft); text-underline-offset:4px; }
[role=status],[role=alert] { padding-block:10px; font-size:13px; color:var(--ink-2); margin:0; overflow-wrap:anywhere; }
[role=alert] { color:var(--terra-soft); }
</style>
