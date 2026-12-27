<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import BillManager from '../components/BillManager.vue'
import EntryDialog from '../components/ledger/EntryDialog.vue'
import MatchText from '../components/MatchText.vue'
import { useRunStore } from '../stores/run'
import { currentMonth, useLedgerReport } from '../composables/useLedgerReport'
import type { BillPage } from '../api/bills'
import { currencies, deleteEntry, exportLedger, readEntry, restoreEntry, type LedgerEntry } from '../api/ledger'

const bills = ref<InstanceType<typeof BillManager>>()
const billPage = shallowRef<BillPage>()
const active = ref<'ledger' | 'bills'>('ledger')
const run = useRunStore()
const route = useRoute()
const router = useRouter()
const destination = computed(() => {
  const id = Number(route.query.entry)
  if (Number.isSafeInteger(id) && id > 0) return { query: '#' + id, deleted: route.query.trash === '1' }
  if (route.query.trash === '1') return { query: '', deleted: true }
})
const { filters, phrase, report, rows, total, totals, accounts, filtered, loading, changing, error, criteria,
  apply, clear, refresh, changeMonth, goTo } = useLedgerReport(destination.value)
const list = ref<HTMLElement>()
const editing = ref<LedgerEntry>()
const form = ref(false)
const saving = ref(false)
const exporting = ref(false)
const actionError = ref('')
const notice = ref('')
const undoEntry = ref<LedgerEntry>()
const page = computed(() => report.value?.entries)
const period = computed(() => filters.allMonths ? '全部月份' : filters.month)
const waiting = computed(() => loading.value || (changing.value && !error.value))
watch(destination, link => {
  if (!link) return
  active.value = 'ledger'
  clear()
  Object.assign(filters, link, { allMonths: true, currency: '' })
  phrase.value = link.query
})
watch([phrase, () => filters.deleted, active], () => {
  const link = destination.value
  if (link && (phrase.value !== link.query || filters.deleted !== link.deleted || active.value !== 'ledger')) {
    void router.replace({ query: { ...route.query, entry: undefined, trash: undefined } })
  }
})
watch(() => {
  const id = Number(route.query.entry)
  return !changing.value && rows.value[0]?.id === id ? id : undefined
}, id => {
  if (!id) return
  const row = list.value?.parentElement?.querySelector<HTMLElement>(`[data-entry-id="${id}"]`)
  row?.scrollIntoView?.({ block: 'center' })
  row?.focus({ preventScroll: true })
}, { flush: 'post' })
const due = computed(() => {
  const data = billPage.value
  if (!data) return ''
  const counts = [data.overdue && '逾期 ' + data.overdue, data.due_today && '今天 ' + data.due_today].filter(Boolean)
  return counts.join(' · ') || (data.active_pending ? data.active_pending + ' 待付' : '')
})
const visibleTotals = computed(() => {
  if (totals.value.length || !filters.currency) return totals.value
  const zero = filters.currency === 'JPY' ? '0' : '0.00'
  return [{ currency: filters.currency, income: zero, expense: zero, net: zero, categories: [], count: 0 }]
})

function resetMessage() {
  notice.value = ''
  undoEntry.value = undefined
  actionError.value = ''
}
watch(filters, resetMessage, { flush: 'sync' })
function blank() {
  resetMessage()
  editing.value = undefined
  form.value = true
}
async function act(fn: () => Promise<void>) {
  if (saving.value) return
  saving.value = true
  actionError.value = ''
  try { await fn() }
  catch (e) { actionError.value = e instanceof Error ? e.message : String(e) }
  finally { saving.value = false }
}
function edit(row: LedgerEntry) {
  void act(async () => {
    const fresh = await readEntry(row.id)
    if (fresh.deleted_at) throw new Error('这笔账已在回收站，请恢复后编辑。')
    resetMessage()
    editing.value = fresh
    form.value = true
  })
}
function saved(row: LedgerEntry) {
  form.value = false
  active.value = 'ledger'
  const moved = editing.value && (row.day.slice(0, 7) !== editing.value.day.slice(0, 7) ||
    row.currency !== editing.value.currency)
  if (!editing.value || moved) {
    clear()
    filters.month = row.day.slice(0, 7)
    filters.currency = row.currency
    filters.allMonths = false
    filters.deleted = !!row.deleted_at
    goTo(0)
    list.value?.scrollIntoView?.({ block: 'nearest' })
  } else refresh()
  editing.value = undefined
  notice.value = row.deleted_at ? '本次请求已记过账，现已在回收站。' :
    `已保存 #${row.id} · ${row.day} · ${row.amount} ${row.currency}`
  bills.value?.refresh()
}
function remove(row: LedgerEntry) {
  void act(async () => {
    undoEntry.value = await deleteEntry(row)
    refresh()
    notice.value = `已将 #${row.id} 移入账本回收站。`
  })
}
function restore(row: LedgerEntry) {
  void act(async () => {
    await restoreEntry(row)
    undoEntry.value = undefined
    refresh()
    notice.value = `已恢复 #${row.id}，重新计入收支。`
  })
}
function go(offset: number) {
  goTo(offset)
  list.value?.scrollIntoView?.({ block: 'start' })
}
function thisMonth() {
  filters.month = currentMonth()
  filters.allMonths = false
}
function chooseMonth(event: Event) {
  const field = event.target as HTMLInputElement
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(field.value)) field.value = filters.month
  filters.month = field.value
}
function category(name: string, direction: 'income' | 'expense') {
  filters.category = name
  filters.direction = direction
}
async function download() {
  exporting.value = true
  resetMessage()
  const count = total.value
  try {
    await exportLedger(criteria.value, `${filters.deleted ? '账本回收站' : '收支明细'}-${period.value}-${filters.currency || '全部币种'}.xlsx`)
    notice.value = `已发起 Excel 下载，共 ${count} 笔。`
  } catch (e) { actionError.value = e instanceof Error ? e.message : String(e) }
  finally { exporting.value = false }
}
function reload() {
  refresh()
  bills.value?.refresh()
}
watch(() => run.phase, p => { if (p === 'completed' || p === 'cancelled') reload() })
onMounted(() => window.addEventListener('focus', reload))
onUnmounted(() => window.removeEventListener('focus', reload))
</script>

<template>
  <section class="ledger-view" aria-label="个人账本">
    <div class="intro">
      <div role="group" aria-label="账本视图" class="view-choices">
        <button :aria-pressed="active === 'ledger'" @click="active = 'ledger'">收支明细</button>
        <button :aria-pressed="active === 'bills'" @click="active = 'bills'">待办账单
          <span v-if="due" :class="{ overdue: billPage?.overdue }">{{ due }}</span>
        </button>
      </div>
      <div class="quick-actions">
        <button data-bill-add :class="{ primary: active === 'bills' }" @click="bills?.add()">添加账单</button>
        <button data-entry-add :class="{ primary: active === 'ledger' }" @click="blank" :disabled="saving">
          <AppIcon name="plus" :size="16"/>记一笔
        </button>
      </div>
    </div>
    <datalist id="ledger-accounts"><option v-for="a in accounts" :key="a" :value="a" /></datalist>
    <p v-if="bills?.readError" role="alert" class="ledger-error">{{ bills.readError }} <button @click="bills.refresh()">重试账单</button></p>
    <BillManager ref="bills" :active="active === 'bills'" :currency="filters.currency || 'CNY'" :account="filters.account"
      @updated="refresh" @show="active = 'bills'" @summary="billPage = $event" />
    <div v-show="active === 'ledger'">
      <div class="filters">
        <div class="month-nav">
          <button aria-label="上个月" title="上个月" :disabled="filters.allMonths || filters.month === '1000-01'" @click="changeMonth(-1)">
            <AppIcon name="chevron-down" class="back" :size="16"/>
          </button>
          <input v-if="!filters.allMonths" type="month" min="1000-01" max="9999-12" :value="filters.month"
            @change="chooseMonth" required aria-label="账本月份">
          <span v-else>全部月份</span>
          <button aria-label="下个月" title="下个月" :disabled="filters.allMonths || filters.month === '9999-12'" @click="changeMonth(1)">
            <AppIcon name="chevron-down" class="forward" :size="16"/>
          </button>
        </div>
        <button class="months" :aria-pressed="filters.allMonths" @click="filters.allMonths = !filters.allMonths">跨月</button>
        <button v-if="filters.allMonths || filters.month !== currentMonth()" @click="thisMonth">回本月</button>
        <select aria-label="汇总币种" v-model="filters.currency">
          <option value="">全部币种</option><option v-for="c in currencies" :key="c" :value="c">{{ c }}</option>
        </select>
        <select aria-label="筛选账户" v-model="filters.account" class="accounts">
          <option value="">全部账户</option>
          <option v-if="filters.account && !accounts.includes(filters.account)" :value="filters.account">{{ filters.account }}</option>
          <option v-for="a in accounts" :value="a" :key="a">{{ a }}</option>
        </select>
        <button @click="reload" :disabled="loading" title="刷新收支与账单">刷新</button>
      </div>
      <div class="search-row">
        <div class="search">
          <AppIcon name="search" :size="15" />
          <input v-model="phrase" type="search" aria-label="搜索账目" placeholder="分类、商户、备注、金额或 #编号" @keydown.enter="!$event.isComposing && apply()">
        </div>
        <select aria-label="筛选收支" v-model="filters.direction">
          <option value="">全部收支</option><option value="expense">支出</option><option value="income">收入</option>
        </select>
        <button :aria-pressed="filters.deleted" class="bin" @click="filters.deleted = !filters.deleted">
          <AppIcon name="trash" :size="15"/>回收站
        </button>
      </div>
      <div v-if="filters.category || filtered" class="applied">
        <button v-if="filters.category" @click="filters.category = ''">{{ filters.category }} <AppIcon name="x" :size="13"/></button>
        <button @click="clear" class="text-action">清除筛选</button>
      </div>
      <div v-if="error" class="ledger-error" role="alert">{{ error }} <button @click="reload">重新读取</button></div>
      <div v-else-if="!filters.deleted" :class="{ multi: !filters.currency && visibleTotals.length > 1 }">
        <div class="totals" :aria-busy="waiting" v-for="sum in visibleTotals" :key="sum.currency">
          <div class="totals-caption">
            <button v-if="!filters.currency && visibleTotals.length > 1" @click="filters.currency = sum.currency"
              :title="'只看 ' + sum.currency">{{ sum.currency }}</button>
            <span v-else>{{ period }} · {{ sum.currency }}{{ filtered ? ' · 筛选结果' : '' }}</span>
            <span>{{ waiting ? '…' : sum.count }} 笔</span>
          </div>
          <div class="figures">
            <div><span>收入</span><strong class="income">{{ waiting ? '—' : sum.income }}</strong></div>
            <div><span>支出</span><strong>{{ waiting ? '—' : sum.expense }}</strong></div>
            <div><span>净收支</span><strong>{{ waiting ? '—' : sum.net }}</strong></div>
          </div>
          <details v-if="sum.categories.length && !filters.category && !waiting">
            <summary>分类汇总</summary>
            <button v-for="c in sum.categories" :key="c.direction + c.category" class="category"
              @click="filters.currency = sum.currency; category(c.category, c.direction)">
              <span>{{ c.direction === 'income' ? '收入' : '支出' }} · {{ c.category }}（{{ c.count }} 笔）</span>
              <strong>{{ c.amount }} {{ sum.currency }}</strong>
            </button>
          </details>
        </div>
      </div>
      <div class="list-head" ref="list">
        <h2>{{ filters.deleted ? '账本回收站' : '明细' }} <small v-if="!waiting && !error">{{ total }} 笔</small></h2>
        <button class="text-action" @click="download" :disabled="exporting || waiting || !total || !!error"
          title="导出符合当前筛选条件的所有账目">{{ exporting ? '正在导出…' : '导出 Excel' }}</button>
      </div>
      <div v-if="actionError" class="ledger-error" role="alert">{{ actionError }} <button @click="resetMessage(); reload()">刷新</button></div>
      <div v-if="notice" class="ledger-status" role="status">
        {{ notice }}
        <button v-if="undoEntry" @click="restore(undoEntry)" :disabled="saving">撤销删除</button>
        <button @click="resetMessage" aria-label="关闭提示"><AppIcon name="x" :size="14"/></button>
      </div>
      <p v-if="filters.deleted" class="ledger-note">已删除的账目不计入收支。恢复后按原日期、账户和币种重新统计。</p>
      <p v-if="changing && !error" role="status" class="ledger-note">正在读取…</p>
      <div v-else-if="!error && !rows.length" class="empty">
        <p>{{ filters.deleted ? '当前范围内没有已删除的账目。' : filtered ? '当前筛选条件下没有账目。' : '当前范围内还没有收支记录。' }}</p>
        <button class="text-action" v-if="!filters.allMonths" @click="filters.allMonths = true">查看全部月份</button>
        <button class="text-action" v-if="filters.currency" @click="filters.currency = ''">查看全部币种</button>
        <p v-if="!filtered && !filters.deleted" class="ledger-note">点“记一笔”添加，或在对话里说“今天午饭花了 28 元”。</p>
      </div>
      <ul v-else-if="!error" class="entries" :aria-busy="loading">
        <li v-for="row in rows" :key="row.id" :data-entry-id="row.id" tabindex="-1">
          <div class="entry-info">
            <strong><MatchText :text="row.category" :term="filters.query" /><template v-if="row.payee"> · <MatchText :text="row.payee" :term="filters.query"/></template></strong>
            <p class="ledger-note"><time>{{ row.day }}</time> · <MatchText :text="row.account" :term="filters.query" /> · #{{ row.id }}</p>
            <p class="ledger-note description" v-if="row.notes"><MatchText :text="row.notes" :term="filters.query"/></p>
            <p v-if="row.source_file_id || row.source_excerpt || report?.inbox_ids?.[row.id]" class="ledger-note description">
              <RouterLink v-if="report?.inbox_ids?.[row.id]" class="source-link" :to="'/inbox?item=' + report.inbox_ids[row.id]">查看收件箱原文</RouterLink>
              <template v-else>{{ row.source_file_id ? '凭据 #' + row.source_file_id : '原文摘录' }}</template>
              <template v-if="row.source_excerpt"> · {{ row.source_excerpt }}</template>
            </p>
          </div>
          <div class="entry-actions">
            <strong class="money" :class="row.direction">{{ row.direction === 'income' ? '+' : '−' }}{{ row.amount }} <small>{{ row.currency }}</small></strong>
            <div v-if="!filters.deleted">
              <button @click="edit(row)" :aria-disabled="saving">编辑</button>
              <button @click="remove(row)" :disabled="saving">移入回收站</button>
            </div>
            <div v-else><button @click="restore(row)" :disabled="saving">恢复</button></div>
          </div>
        </li>
      </ul>
      <div v-if="!error && page && total > page.limit" class="ledger-pager">
        <button @click="go(page.offset - page.limit)" :disabled="page.offset === 0 || waiting">上一页</button>
        <span>{{ page.offset + 1 }}–{{ page.offset + rows.length }} / {{ total }}</span>
        <button @click="go(page.offset + page.limit)" :disabled="page.offset + page.limit >= total || waiting">下一页</button>
      </div>
    </div>
    <EntryDialog v-if="form" :entry="editing" :currency="filters.currency || 'CNY'" :account="filters.account"
      @close="form = false" @saved="saved"/>
  </section>
</template>

<style>
/* Shared by the ledger and the native dialogs inside it. */
.ledger-view {
  container-type: inline-size; width: 100%; max-width: 1080px; margin: 0 auto;
  color: var(--ink); padding: 16px clamp(16px, 2vw, 32px) 32px; flex: none;
}
.ledger-view :where(input, select, textarea, button) {
  font: 13px/1.4 var(--sans); color: var(--ink); background: var(--bg-raise);
  min-width: 0; border: 1px solid var(--line-2); border-radius: 7px; padding: 7px 10px;
}
.ledger-view :where(input, select, textarea) { width: 100%; }
.ledger-view :where(input, select, textarea):disabled { opacity: .68; }
.ledger-view input[type="checkbox"], .ledger-view input[type="radio"] { width: auto; accent-color: var(--amber); }
.ledger-view :is(input, textarea)::placeholder { color: var(--ink-faint); }
.ledger-view textarea { resize: vertical; min-height: 56px; }
.ledger-view :where(button) {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 32px;
}
.ledger-view button:disabled { opacity: .5; cursor: default; }
.ledger-view button:not(:disabled):hover { border-color: var(--line-hover); background: var(--ink-wash); color: var(--ink); }
.ledger-view .primary { border-color: transparent; background: var(--btn-new-bg); color: var(--btn-new-text); padding-inline: 16px; font-weight: 600; }
.ledger-view .primary:not(:disabled):hover { background: var(--btn-new-bg-hover); color: var(--btn-new-text); }
.ledger-view :is(input, select, textarea, button, summary):focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }
.ledger-view .text-action { padding-inline: 4px; background: transparent; color: var(--amber-soft); border-color: transparent; }
.ledger-view label { display: flex; flex-direction: column; gap: 6px; min-width: 0; font-size: 13px; color: var(--ink-2); }
.ledger-view .ledger-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.ledger-view .ledger-fields .full { grid-column: 1 / -1; }
.ledger-view .ledger-fields .check { flex-direction: row; align-items: center; align-self: end; min-height: 36px; }
.ledger-view .ledger-note { color: var(--ink-3); font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
.ledger-view .ledger-pager { display: flex; align-items: center; justify-content: center; gap: 16px; padding-block: 16px; font: 12px var(--mono); }
.ledger-view :is(.ledger-status, .ledger-error) {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 12px; background: var(--amber-wash);
  border-radius: 7px; color: var(--ink-2); font-size: 13px; line-height: 1.6; margin: 8px 0; overflow-wrap: anywhere;
}
.ledger-view .ledger-error { color: var(--terra-soft); }
.ledger-view .ledger-status button:last-child { margin-left: auto; }
.ledger-view .ledger-status {
  position: sticky; top: 4px; z-index: 1; background: var(--bg-raise); box-shadow: var(--shadow-input);
  border: 1px solid var(--amber-border);
}
.ledger-view .empty { color: var(--ink-2); font-size: 13px; line-height: 2; padding: 28px 0; text-align: center; }
@media (max-width: 450px) {
  .ledger-view .ledger-fields { grid-template-columns: minmax(0, 1fr); }
}
</style>

<style scoped>
.intro, .quick-actions, .filters, .month-nav, .list-head, .totals-caption, .applied, .search-row, .view-choices, .search {
  display: flex; align-items: center; gap: 8px;
}
.intro, .list-head, .totals-caption { justify-content: space-between; }
.intro { border-bottom: 1px solid var(--line); padding-bottom: 12px; flex-wrap: wrap; }
.view-choices { gap: 4px; flex-wrap: wrap; }
.view-choices button { border-color: transparent; background: none; color: var(--ink-2); font-size: 14px; }
.view-choices span { font-size: 12px; color: var(--ink-3); }
.view-choices .overdue { color: var(--terra-soft); font-weight: 600; }
button[aria-pressed="true"] { color: var(--amber-soft); background: var(--amber-wash); font-weight: 600; }
.filters { flex-wrap: wrap; padding-block: 16px 8px; }
.filters select, .search-row select { width: auto; }
.filters .accounts { flex: 1 1 108px; max-width: 224px; }
.filters > button:last-child { margin-left: auto; }
.filters :is(button, input, select), .search-row :is(button, input, select) { height: 36px; }
.month-nav { gap: 0; }
.month-nav > input, .month-nav > span { width: 150px; text-align: center; padding-inline: 6px; font: 500 13px var(--mono); border-radius: 0; }
.month-nav > span { border-block: 1px solid var(--line-2); line-height: 34px; }
.month-nav button { width: 32px; padding: 0; }
.month-nav button:first-child { border-radius: 7px 0 0 7px; border-right: 0; }
.month-nav button:last-child { border-radius: 0 7px 7px 0; border-left: 0; }
.back { transform: rotate(90deg); }
.forward { transform: rotate(-90deg); }
.search-row { flex-wrap: wrap; }
.search { flex: 1 1 196px; min-width: 0; position: relative; }
.search svg { position: absolute; left: 10px; pointer-events: none; color: var(--ink-3); }
.search input { padding-left: 32px; }
.applied { padding-top: 8px; }
.applied button { overflow-wrap: anywhere; }
.totals { margin-top: 16px; border: 1px solid var(--line); border-radius: 10px; background: var(--bg-raise); padding: 12px 16px; }
.totals-caption { color: var(--ink-3); font: 12px var(--mono); }
.multi { margin-top: 16px; border-block: 1px solid var(--line); }
.multi .totals {
  display: grid; grid-template-columns: 116px minmax(0, 1fr) 72px; align-items: center; gap: 16px;
  margin: 0; border-radius: 0; border: none; border-bottom: 1px solid var(--line); background: none; padding: 10px 0;
}
.multi .totals:last-child { border: 0; }
.multi .figures { padding: 0; }
.multi .figures strong { font-size: 14px; }
.multi details { margin: 0; padding: 0; border: none; }
.multi details[open] { grid-column: 1 / -1; }
.figures { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); padding-top: 12px; }
.figures > div { display: grid; gap: 4px; font-size: 12px; color: var(--ink-2); }
.figures > div + div { border-left: 1px solid var(--line-2); padding-left: 16px; }
.figures strong { color: var(--ink); font: 500 clamp(14px, 3cqw, 22px)/1.45 var(--mono); overflow-wrap: anywhere; }
strong.income { color: var(--ok); }
details { padding-top: 8px; margin-top: 8px; border-top: 1px solid var(--line); }
summary { width: fit-content; cursor: pointer; color: var(--ink-2); font-size: 12px; padding: 4px; border-radius: 4px; }
.category { width: 100%; justify-content: space-between; background: none; border: 1px solid transparent; text-align: left; overflow-wrap: anywhere; }
.category strong { flex-shrink: 0; font: 500 13px var(--mono); }
.list-head { margin: 12px 0 4px; padding-bottom: 8px; border-bottom: 1px solid var(--line); scroll-margin-top: 8px; }
h2 { font: 600 18px var(--serif); }
small { color: var(--ink-3); font: 12px var(--mono); }
.entries li { display: flex; justify-content: space-between; gap: 16px; padding: 14px 0; border-bottom: 1px solid var(--line); }
.entries li:focus { outline: 2px solid var(--amber); outline-offset: 3px; border-radius: 7px; }
.entry-info { min-width: 0; overflow-wrap: anywhere; }
.entry-info > strong { font-size: 14px; line-height: 1.5; }
.entry-info p { margin-top: 4px; }
.source-link { color:var(--amber-soft); text-underline-offset:3px; }
time { font-family: var(--mono); }
.entry-info .description { color: var(--ink-2); white-space: pre-wrap; max-height: 120px; overflow: auto; }
.entry-actions { text-align: right; flex-shrink: 0; }
.entry-actions button { padding: 4px 8px; margin: 6px 0 0 4px; font-size: 12px; }
.money { font: 500 16px var(--mono); }
@container (max-width: 555px) {
  .multi .totals { grid-template-columns: minmax(0, 1fr) auto; gap: 8px; }
  .multi .totals-caption { justify-content: start; }
  .multi .figures { grid-row: 2; grid-column: 1/-1; }
  .multi details[open] { grid-row: 3; }
  .intro { gap: 8px; }
  .quick-actions { margin-inline-start: auto; }
  .filters .accounts { max-width: none; }
  .search { flex-basis: 100%; }
  .figures { gap: 8px; grid-template-columns: 1fr; }
  .figures > div { display: flex; justify-content: space-between; align-items: center; }
  .figures > div + div { border: none; padding-left: 0; }
  .entries li { flex-direction: column; gap: 4px; }
  .entry-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; }
}
</style>
