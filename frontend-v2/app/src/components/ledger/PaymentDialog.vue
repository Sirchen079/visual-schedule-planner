<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { toIsoDate } from '../../utils/date'
import { matchingEntries, payBill, type Occurrence } from '../../api/bills'
import type { LedgerEntry } from '../../api/ledger'
import LedgerDialog from './LedgerDialog.vue'

const props = defineProps<{ period: Occurrence }>()
const emit = defineEmits<{ close: []; paid: [row: Occurrence] }>()
const today = toIsoDate(new Date())
const payment = reactive({ day: today, amount: props.period.details.amount ?? '', account: props.period.details.account ?? '' })
const busy = ref(false)
const error = ref('')
const finding = ref(false)
const lookupError = ref('')
const matches = ref<LedgerEntry[]>([])
const total = ref(0)
const offset = ref(0)
const selection = ref<number | 'new'>()
const manual = ref('')
const manualMode = ref(false)
const selectedId = computed(() => manualMode.value ? Number(manual.value) : selection.value === 'new' ? null : selection.value)
let revision = 0

async function find(page: number) {
  const token = ++revision
  offset.value = page
  finding.value = true
  lookupError.value = ''
  selection.value = undefined
  matches.value = []
  total.value = 0
  try {
    const result = await matchingEntries(props.period.id, { ...payment }, page)
    if (token !== revision) return
    matches.value = result.items
    total.value = result.total
    if (!result.total) selection.value = 'new'
  } catch (e) {
    if (token === revision) lookupError.value = e instanceof Error ? e.message : String(e)
  } finally {
    if (token === revision) finding.value = false
  }
}

watch([payment, manualMode], (_, __, cleanup) => {
  ++revision
  selection.value = undefined
  matches.value = []
  manual.value = ''
  total.value = 0
  lookupError.value = ''
  error.value = ''
  finding.value = false
  if (manualMode.value || !payment.day || !String(payment.amount).trim() || !payment.account.trim()) return
  finding.value = true
  const timer = setTimeout(() => void find(0), 180)
  cleanup(() => clearTimeout(timer))
}, { immediate: true })

async function confirm() {
  if (busy.value || finding.value || selectedId.value === undefined) return
  const id = selectedId.value
  if (id !== null && (!Number.isSafeInteger(id) || id <= 0)) {
    error.value = '请填写有效的支出编号。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const paid = await payBill(props.period.id, { ...payment, version: props.period.version, existing_entry_id: id })
    emit('paid', paid)
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) }
  finally { busy.value = false }
}
</script>

<template>
  <LedgerDialog :title="'确认已支付 · ' + period.details.title" :busy="busy" :error="error" @close="emit('close')">
    <form id="bill-payment" class="ledger-fields" @submit.prevent="confirm">
      <p class="full ledger-note">本期到期日 {{ period.due }}。这里只登记支付结果，不会发起扣款。</p>
      <label>实际金额 · {{ period.details.currency }}
        <input v-model="payment.amount" data-focus data-payment-amount inputmode="decimal" required placeholder="填写实付金额">
      </label>
      <label>实际支付日期<input v-model="payment.day" data-payment-day type="date" :max="today" required></label>
      <label class="full">支付账户<input v-model="payment.account" list="ledger-accounts" required maxlength="80"></label>
      <div class="full choices">
        <template v-if="manualMode">
          <label>关联已有支出编号<input v-model="manual" inputmode="numeric" required placeholder="输入明细里的编号，不含 #"></label>
        </template>
        <p v-else-if="finding" role="status" class="ledger-note">正在查找已记支出…</p>
        <p v-else-if="lookupError" class="ledger-error" role="alert">{{ lookupError }} <button type="button" @click="find(0)">重试</button></p>
        <template v-else-if="total">
          <p role="status">有 {{ total }} 笔支出的日期、金额、币种和账户相同</p>
          <label v-for="row in matches" :key="row.id" class="choice">
            <input type="radio" v-model="selection" :value="row.id" name="settlement">
            <span>关联 #{{ row.id }} · {{ row.category }} {{ row.payee }}
              <span v-if="row.notes" class="ledger-note">{{ row.notes }}</span>
            </span>
          </label>
          <div class="ledger-pager" v-if="total > 10">
            <button type="button" :disabled="offset === 0" @click="find(offset - 10)">上一页</button>
            {{ offset + 1 }}–{{ offset + matches.length }} / {{ total }}
            <button type="button" :disabled="offset + 10 >= total" @click="find(offset + 10)">下一页</button>
          </div>
          <label class="choice"><input type="radio" v-model="selection" value="new" name="settlement">另记一笔新支出</label>
        </template>
        <p v-else-if="selection === 'new'" role="status" class="ledger-note">没有匹配的未关联支出，确认后将新增一笔。</p>
        <p v-else class="ledger-note">填写实际支付信息后，可查找已记支出。</p>
        <button type="button" class="text-action" @click="manualMode = !manualMode">
          {{ manualMode ? '按支付信息查找' : '手动输入账目编号' }}
        </button>
      </div>
    </form>
    <template #actions>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button class="primary" form="bill-payment" type="submit" data-payment-confirm
        :disabled="busy || finding || selectedId === undefined || (manualMode && !manual.trim())">
        {{ busy ? '保存中…' : selectedId ? '确认支付并关联 #' + selectedId : selection === 'new' ? '确认支付并记账' : '确认已支付' }}
      </button>
    </template>
  </LedgerDialog>
</template>

<style scoped>
.choices { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; font-size: 13px; }
.choices .choice { display: flex; align-items: flex-start; flex-direction: row; gap: 8px; padding: 8px; border-radius: 7px; color: var(--ink); }
.choice:has(:checked) { background: var(--amber-wash); }
.choice > span { min-width: 0; overflow-wrap: anywhere; }
.choice span span { display: block; max-height: 5em; overflow: auto; }
.choices .text-action { justify-self: start; }
</style>
