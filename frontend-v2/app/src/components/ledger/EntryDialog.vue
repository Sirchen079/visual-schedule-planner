<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { createEntry, currencies, readEntry, replaceEntry, type LedgerCurrency, type LedgerEntry, type LedgerInput } from '../../api/ledger'
import { toIsoDate } from '../../utils/date'
import FormDialog from '../domain/FormDialog.vue'

const props = defineProps<{ entry?: LedgerEntry; currency: LedgerCurrency; account: string }>()
const emit = defineEmits<{ close: []; saved: [row: LedgerEntry] }>()
const busy = ref(false)
const error = ref('')
const original = ref(props.entry)
const key = crypto.randomUUID()
const draft = reactive<LedgerInput>({
  day: toIsoDate(new Date()), direction: 'expense', amount: '', currency: props.currency,
  category: '餐饮', account: props.account || '默认账户', payee: '', notes: '',
  source_file_id: null, source_excerpt: '',
})
const categories = ['餐饮', '交通', '购物', '居住', '学习', '健康', '娱乐', '工资', '其他', '未分类']

function reset(row: LedgerEntry) {
  const { day, direction, amount, currency, category, account, payee, notes, source_file_id, source_excerpt } = row
  Object.assign(draft, { day, direction, amount, currency, category, account, payee, notes, source_file_id, source_excerpt })
  original.value = row
}
if (props.entry) reset(props.entry)

watch(() => draft.direction, direction => {
  if (original.value) return
  if (direction === 'income' && draft.category === '餐饮') draft.category = '工资'
  if (direction === 'expense' && draft.category === '工资') draft.category = '餐饮'
})

async function act(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await fn() }
  catch (e) { error.value = e instanceof Error ? e.message : String(e) }
  finally { busy.value = false }
}
function reload() {
  if (original.value) void act(async () => {
    const fresh = await readEntry(original.value!.id)
    if (fresh.deleted_at) throw new Error('这笔账已在回收站，请恢复后编辑。')
    reset(fresh)
  })
}
function save() {
  void act(async () => {
    const saved = original.value
      ? await replaceEntry(original.value.id, { ...draft, version: original.value.version })
      : await createEntry({ ...draft, idempotency_key: key })
    emit('saved', saved)
  })
}
</script>

<template>
  <FormDialog :title="original ? '编辑账目 #' + original.id : '记一笔'" :busy="busy" :error="error" @close="emit('close')">
    <form id="entry-form" class="entry-form ledger-fields" @submit.prevent="save">
      <div class="switcher full" role="group" aria-label="收支方向">
        <button type="button" :aria-pressed="draft.direction === 'expense'" @click="draft.direction = 'expense'">支出</button>
        <button type="button" :aria-pressed="draft.direction === 'income'" @click="draft.direction = 'income'">收入</button>
      </div>
      <div class="full amount-line">
        <label>金额<input v-model="draft.amount" data-focus inputmode="decimal" :placeholder="draft.currency === 'JPY' ? '0' : '0.00'"
          required aria-label="记账金额" autocomplete="off"></label>
        <label>币种<select v-model="draft.currency"><option v-for="c in currencies" :key="c">{{ c }}</option></select></label>
      </div>
      <label>日期<input type="date" v-model="draft.day" required></label>
      <label>分类<input v-model="draft.category" list="ledger-categories" maxlength="50" required></label>
      <datalist id="ledger-categories"><option v-for="c in categories" :key="c">{{ c }}</option></datalist>
      <label>账户<input v-model="draft.account" list="ledger-accounts" maxlength="80" required></label>
      <label>商户或对方<input v-model="draft.payee" maxlength="200" placeholder="选填"></label>
      <label class="full">备注<textarea v-model="draft.notes" rows="2" maxlength="10000" placeholder="选填"></textarea></label>
      <p v-if="draft.source_file_id || draft.source_excerpt" class="full ledger-note">
        {{ draft.source_file_id ? '凭据 #' + draft.source_file_id : '原文摘录' }}<template v-if="draft.source_excerpt"> · {{ draft.source_excerpt }}</template>
      </p>
    </form>
    <template #actions>
      <button v-if="original && error" :disabled="busy" @click="reload">重新读取原账目</button>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button form="entry-form" class="primary" type="submit" :disabled="busy">{{ busy ? '保存中…' : '保存账目' }}</button>
    </template>
  </FormDialog>
</template>

<style scoped>
.switcher { display: flex; gap: 4px; background: var(--bg-sink); padding: 4px; border-radius: 10px; }
.switcher button { flex: 1; background: transparent; border-color: transparent; }
.switcher button[aria-pressed="true"] {
  background: var(--bg-raise); color: var(--amber-soft); box-shadow: var(--shadow-input); font-weight: 600;
}
.amount-line { display: grid; grid-template-columns: minmax(0, 1fr) 100px; gap: 12px; }
.amount-line input { font: 500 22px var(--mono); }
.amount-line select, .amount-line input { height: 48px; }
</style>
