<script setup lang="ts">
import { reactive, ref } from 'vue'
import { createBill, readBill, updateBill, type Bill, type BillInput } from '../../api/bills'
import { currencies, type LedgerCurrency } from '../../api/ledger'
import { toIsoDate } from '../../utils/date'
import FormDialog from '../domain/FormDialog.vue'

const props = defineProps<{ bill?: Bill; currency: LedgerCurrency; account: string }>()
const emit = defineEmits<{ close: []; saved: [bill: Bill] }>()
const original = ref(props.bill)
const busy = ref(false)
const error = ref('')
const draft = reactive<BillInput>({
  title: '', amount: null, currency: props.currency, category: '居住', account: props.account || '默认账户',
  payee: '', notes: '', enabled: true, remind_days: 3, first_due: toIsoDate(new Date()),
  cycle: 'monthly', request_key: crypto.randomUUID(),
})

function reset(bill: Bill) {
  original.value = bill
  Object.assign(draft, bill.details, { first_due: bill.first_due, cycle: bill.cycle })
}
if (props.bill) reset(props.bill)

async function save(reload = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (reload && original.value) {
      reset(await readBill(original.value.id))
      return
    }
    const { first_due, cycle, request_key, ...details } = { ...draft, amount: draft.amount === '' ? null : draft.amount }
    const bill = original.value
      ? await updateBill(original.value.id, { ...details, version: original.value.version })
      : await createBill({ ...details, first_due, cycle, request_key })
    emit('saved', bill)
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) }
  finally { busy.value = false }
}
</script>

<template>
  <FormDialog :title="original ? '修改账单' : '添加待办账单'" :busy="busy" :error="error"
    :error-field="error.includes('金额') ? '[data-bill-amount]' : undefined" @close="emit('close')">
    <form id="bill-form" class="ledger-fields" @submit.prevent="save()">
      <label class="full">账单名称<input v-model="draft.title" data-focus data-bill-title maxlength="200" required placeholder="房租、云盘年费"></label>
      <label>首次到期<input v-model="draft.first_due" data-bill-due type="date" min="1900-01-01" max="2099-12-31" required :disabled="!!original"></label>
      <label>重复周期<select v-model="draft.cycle" data-bill-cycle :disabled="!!original">
        <option value="once">一次性</option><option value="weekly">每周</option>
        <option value="monthly">每月</option><option value="yearly">每年</option>
      </select></label>
      <p v-if="original" class="ledger-note full">修改影响本期和以后各期。更换到期日或周期，请先暂停原账单，再新建。</p>
      <label>预估金额<input v-model="draft.amount" data-bill-amount inputmode="decimal" placeholder="不确定可留空"></label>
      <label>币种<select v-model="draft.currency" data-bill-currency><option v-for="c in currencies" :key="c">{{ c }}</option></select></label>
      <label>分类<input v-model="draft.category" maxlength="50" required></label>
      <label>账户<input v-model="draft.account" list="ledger-accounts" maxlength="80" required></label>
      <label>提前提醒（天）<input v-model.number="draft.remind_days" type="number" min="0" max="30" required :disabled="!draft.enabled"></label>
      <label class="check"><input v-model="draft.enabled" type="checkbox">启用到期提醒</label>
      <p class="ledger-note full">到期提醒在本机时间 09:00 触发。待付金额在确认已支付后计入账本。</p>
      <label class="full">收款方<input v-model="draft.payee" maxlength="200" placeholder="选填"></label>
      <label class="full">备注<textarea v-model="draft.notes" maxlength="2000" rows="2" placeholder="选填"></textarea></label>
    </form>
    <template #actions>
      <button v-if="original && error" :disabled="busy" @click="save(true)">重新读取账单</button>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button form="bill-form" type="submit" class="primary" data-bill-save :disabled="busy">{{ busy ? '保存中…' : '保存待办账单' }}</button>
    </template>
  </FormDialog>
</template>
