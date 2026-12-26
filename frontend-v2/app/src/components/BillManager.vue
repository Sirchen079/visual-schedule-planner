<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toIsoDate } from '../utils/date'
import { billHistory, listBills, readBill, readOccurrence, skipBill, updateBill,
  type Bill, type BillPage, type Occurrence } from '../api/bills'
import type { LedgerCurrency } from '../api/ledger'
import LedgerDialog from './ledger/LedgerDialog.vue'
import BillDialog from './ledger/BillDialog.vue'
import PaymentDialog from './ledger/PaymentDialog.vue'

defineProps<{ active: boolean; currency: LedgerCurrency; account: string }>()
const emit = defineEmits<{ updated: []; show: []; summary: [page: BillPage] }>()
const route = useRoute()
const router = useRouter()
const today = () => toIsoDate(new Date())
const head = ref<HTMLElement>()
const page = shallowRef<BillPage>()
const selected = ref<Bill>()
const history = ref<Occurrence[]>([])
const before = ref<number | null>(null)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const readError = ref('')
const notice = ref('')
const editing = ref<Bill>()
const showForm = ref(false)
const paying = ref<Occurrence>()
const skipping = ref<Occurrence>()
const reason = ref('')
const cycles: Record<string, string> = { once: '一次性', weekly: '每周', monthly: '每月', yearly: '每年' }
const rows = computed(() => page.value?.items ?? [])
let alive = true
let generation = 0
let selection = 0

async function load(offset = page.value?.offset ?? 0) {
  const epoch = ++generation
  loading.value = true
  readError.value = ''
  try {
    const result = await listBills(offset)
    if (!alive || epoch !== generation) return
    page.value = result
    emit('summary', result)
  } catch (e) {
    if (alive && epoch === generation) readError.value = e instanceof Error ? e.message : String(e)
  } finally {
    if (alive && epoch === generation) loading.value = false
  }
}

async function goTo(offset: number) {
  await load(offset)
  head.value?.scrollIntoView?.({ block: 'start' })
}

async function open(id: number) {
  const epoch = ++selection
  error.value = ''
  try {
    const [bill, periods] = await Promise.all([readBill(id), billHistory(id)])
    if (!alive || epoch !== selection) return
    selected.value = bill
    history.value = periods.items
    before.value = periods.next_before
  } catch (e) {
    if (alive && epoch === selection) error.value = e instanceof Error ? e.message : String(e)
  }
}

function closeHistory() {
  selection++
  selected.value = undefined
  error.value = ''
  if (route.query.bill) void router.replace({ query: { ...route.query, bill: undefined } })
}
async function act(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await fn() }
  catch (e) { if (alive) error.value = e instanceof Error ? e.message : String(e) }
  finally { busy.value = false }
}
function add() {
  error.value = ''
  editing.value = undefined
  showForm.value = true
}
function edit(id: number) {
  void act(async () => {
    editing.value = await readBill(id)
    showForm.value = true
  })
}
async function saved(bill: Bill) {
  showForm.value = false
  emit('show')
  notice.value = '已保存账单。确认支付后才计入收支。'
  void load(0)
  await open(bill.id)
}
function toggle(row: Bill) {
  void act(async () => {
    const result = await updateBill(row.id, { ...row.details, enabled: !row.details.enabled, version: row.version })
    notice.value = result.details.enabled ? '已恢复到期提醒。' : '已暂停提醒，待支付账单与历史记录保留。'
    await load()
  })
}
function beginPay(row: Occurrence) {
  void act(async () => {
    const fresh = await readOccurrence(row.id)
    if (fresh.status === 'paid') throw new Error('这期账单已支付，请重新读取记录。')
    paying.value = fresh
  })
}
async function paid(row: Occurrence) {
  paying.value = undefined
  notice.value = `已确认支付，关联账目 #${row.ledger_entry?.id}。`
  emit('updated')
  void load()
  await open(row.bill_id)
}
function confirmSkip() {
  const row = skipping.value
  if (!row) return
  void act(async () => {
    await skipBill(row.id, row.version, reason.value)
    skipping.value = undefined
    notice.value = '已跳过本期，没有新增支出。'
    void load()
    await open(row.bill_id)
  })
}
function more() {
  const id = selected.value?.id, cursor = before.value, epoch = selection
  if (!id || !cursor) return
  void act(async () => {
    const result = await billHistory(id, cursor)
    if (!alive || epoch !== selection) return
    history.value.push(...result.items)
    before.value = result.next_before
  })
}
function refresh() {
  void load()
  if (selected.value && !paying.value && !skipping.value && !busy.value) void open(selected.value.id)
}
function fromRoute() {
  const value = route.query.bill
  if (typeof value === 'string' && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))) {
    emit('show')
    void open(Number(value))
  } else if (selected.value) closeHistory()
}
function clearSkip() {
  skipping.value = undefined
  error.value = ''
}
function skip(row: Occurrence) {
  error.value = ''
  reason.value = ''
  skipping.value = row
}
function retry() {
  error.value = ''
  void load()
  fromRoute()
}
watch(() => route.query.bill, fromRoute)
onMounted(() => { void load(); fromRoute() })
onUnmounted(() => { alive = false; generation++; selection++ })
defineExpose({ add, refresh, readError })
</script>

<template>
  <section v-if="active" class="bills" aria-label="待办账单" ref="head">
    <p class="ledger-note">按到期日排列，暂停的账单和已结清的账单排在最后。确认支付后才记账。</p>
    <p v-if="error && !selected" class="ledger-error" role="alert">{{ error }} <button @click="retry">重新读取</button></p>
    <p v-if="notice && !selected" class="ledger-status" role="status">{{ notice }}</p>
    <div :aria-busy="loading">
      <p v-if="!loading && !readError && !rows.length" class="empty">
        还没有待办账单。可为房租、订阅等设置到期日和提醒。
      </p>
      <article v-for="row in rows" :key="row.id" :data-bill-id="row.id" class="bill-row">
        <div>
          <h3>{{ row.details.title }}</h3>
          <p class="ledger-note">{{ cycles[row.cycle] }} · {{ row.details.account }}
            <template v-if="row.pending"> · {{ !row.details.enabled ? '已暂停提醒' : row.details.remind_days ? '提前 ' + row.details.remind_days + ' 天提醒' : '到期提醒' }}</template>
          </p>
        </div>
        <div v-if="row.pending" class="due">
          <strong>{{ row.pending.details.amount ? row.pending.details.amount + ' ' + row.pending.details.currency : '金额待确认' }}</strong>
          <p class="ledger-note" :class="{ overdue: row.pending.due < today() && row.details.enabled }">
            {{ row.pending.due }} · {{ row.pending.due < today() ? '已逾期' : row.pending.due === today() ? '今天到期' : '待支付' }}
          </p>
        </div>
        <span v-else class="ledger-note">已结清</span>
        <div class="bill-actions">
          <button v-if="row.pending" data-bill-pay class="pay" @click="beginPay(row.pending)" :aria-disabled="busy">确认已支付</button>
          <button @click="open(row.id)" :disabled="busy">查看记录</button>
          <template v-if="row.pending">
            <button @click="edit(row.id)" :aria-disabled="busy">修改</button>
            <button data-bill-toggle @click="toggle(row)" :disabled="busy">{{ row.details.enabled ? '暂停' : '恢复提醒' }}</button>
          </template>
        </div>
      </article>
    </div>
    <div v-if="page && page.total > page.limit" class="ledger-pager">
      <button @click="goTo(page.offset - page.limit)" :disabled="!page.offset || loading">上一页</button>
      <span>{{ page.offset + 1 }}–{{ page.offset + rows.length }} / {{ page.total }}</span>
      <button @click="goTo(page.offset + page.limit)" :disabled="page.offset + page.limit >= page.total || loading">下一页</button>
    </div>
    <p class="ledger-note">按本机时间 09:00 提醒，关闭应用期间错过的提醒会在下次打开后补发。</p>
  </section>
  <BillDialog v-if="showForm" :bill="editing" :currency="currency" :account="account"
    @close="showForm = false" @saved="saved" />
  <LedgerDialog v-if="selected" :key="selected.id" :title="selected.details.title + ' · 每期记录'"
    wide :busy="busy" :error="skipping ? '' : error" @close="closeHistory">
    <section data-bill-history>
      <p v-if="notice" class="ledger-status" role="status">{{ notice }}</p>
      <p class="ledger-note">支付或跳过当前一期后，才会出现下一期。跳过的账单可以补记支付。</p>
      <article v-for="row in history" :key="row.id" class="period">
        <div>
          <h3>{{ row.due }} · {{ row.status === 'paid' ? '已确认支付' : row.status === 'skipped' ? '已跳过' : '待支付' }}</h3>
          <p class="ledger-note">{{ row.details.title }} · 预估 {{ row.details.amount ?? '金额待确认' }} {{ row.details.currency }}</p>
          <p v-if="row.resolution?.reason" class="ledger-note">跳过原因 {{ row.resolution.reason }}</p>
          <p v-if="row.ledger_entry" class="ledger-note">
            账目 #{{ row.ledger_entry.id }} · {{ row.ledger_entry.day }} · {{ row.ledger_entry.amount }} {{ row.ledger_entry.currency }}
            · {{ row.ledger_entry.account }}<strong v-if="row.ledger_entry.deleted_at"> · 已在账本回收站</strong>
          </p>
        </div>
        <div class="bill-actions" v-if="row.status !== 'paid'">
          <button class="pay" @click="beginPay(row)" :aria-disabled="busy">{{ row.status === 'skipped' ? '补记支付' : '确认已支付' }}</button>
          <button v-if="row.status === 'pending'" data-bill-skip @click="skip(row)" :disabled="busy">本期无需支付</button>
        </div>
      </article>
      <button v-if="before" @click="more" :disabled="busy">更早记录</button>
    </section>
    <template #actions>
      <button v-if="error" @click="refresh" :disabled="busy">重新读取</button>
      <button @click="closeHistory" :disabled="busy">关闭记录</button>
    </template>
  </LedgerDialog>
  <PaymentDialog v-if="paying" :period="paying" @close="paying = undefined" @paid="paid"/>
  <LedgerDialog v-if="skipping" :title="'跳过 ' + skipping.due + ' · ' + skipping.details.title"
    :busy="busy" :error="error" @close="clearSkip">
    <form id="bill-skip" @submit.prevent="confirmSkip">
      <label>本期无需支付的原因<input v-model="reason" data-focus data-skip-reason required maxlength="500" placeholder="例如本月免租"></label>
    </form>
    <template #actions>
      <button :disabled="busy" @click="clearSkip">取消</button>
      <button form="bill-skip" class="primary" type="submit" data-skip-confirm :disabled="busy">保存原因并跳过</button>
    </template>
  </LedgerDialog>
</template>

<style scoped>
.bills { padding-top: 16px; container-type: inline-size; }
.bill-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 16px; align-items: center; }
.bill-row, .period { padding: 16px 0; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
.period { display: flex; align-items: flex-start; flex-wrap: wrap; justify-content: space-between; gap: 12px; }
.period > div:first-child { min-width: 0; flex: 1 1 240px; }
.period:last-child { border: 0; }
.bills > .ledger-note:last-child { margin-top: 16px; }
.due { text-align: right; }
.due strong { font: 500 14px var(--mono); }
h3 { font: 600 14px var(--sans); margin-bottom: 4px; }
.bill-actions { display: flex; flex-wrap: wrap; gap: 4px; }
.bill-actions .pay { background: var(--amber-wash); color: var(--amber-soft); }
.bill-row .overdue { color: var(--terra-soft); font-weight: 600; }
@container (max-width: 712px) {
  .bill-row { grid-template-columns: minmax(0, 1fr) auto; gap: 12px; }
  .bill-row .bill-actions { grid-column: 1 / -1; }
}
</style>
