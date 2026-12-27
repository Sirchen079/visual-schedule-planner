// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import * as ledger from '../api/ledger'
import * as bills from '../api/bills'
import { HttpError } from '../api/http'
import { toIsoDate } from '../utils/date'
import LedgerView from './LedgerView.vue'

const day = toIsoDate(new Date())
const row: ledger.LedgerEntry = {
  id: 14, day, direction: 'expense', currency: 'CNY', amount: '28.50', amount_minor: 2850,
  category: '学习', account: '现金', payee: '晨光', notes: '书费', version: 2, source_excerpt: '', source_file_id: null,
  created_at: day, updated_at: day, deleted_at: null,
}
const page: ledger.LedgerPage = { items: [row], offset: 0, limit: 50, total: 1 }
const sums: ledger.LedgerReport = { entries: page, accounts: ['现金'], currencies: [{
  currency: 'CNY', income: '0.00', expense: '28.50', net: '-28.50', count: 1,
  categories: [{ direction: 'expense', category: '学习', amount: '28.50', count: 1 }],
}] }
const period: bills.Occurrence = {
  id: 10, bill_id: 3, version: 4, sequence: 0, due: day, status: 'pending',
  details: { title: '月刊', amount: '28.50', currency: 'CNY', account: '现金', enabled: true },
  ledger_entry: null, resolution: null, resolved_at: null,
}
const bill: bills.Bill = {
  id: 3, version: 2, first_due: day, cycle: 'monthly', details: period.details, pending: period,
}
let app: App
const el = <T extends HTMLElement = HTMLButtonElement>(selector: string) => document.querySelector<T>(selector)!
async function click(selector: string) {
  el(selector).click()
  await nextTick()
}
async function type(selector: string, value: string) {
  const input = el<HTMLInputElement>(selector)
  input.value = value
  input.dispatchEvent(new Event('input'))
  await nextTick()
}
async function mount(path = '/ledger') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/ledger', component: LedgerView }] })
  await router.push(path)
  document.body.innerHTML = '<div id="root"></div>'
  app = createApp(LedgerView)
  app.use(createPinia()).use(router).mount('#root')
  await vi.waitFor(() => expect(el('.entry-info')).toBeTruthy())
  return router
}
beforeEach(() => {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
  vi.spyOn(ledger, 'ledgerReport').mockResolvedValue(sums)
  vi.spyOn(ledger, 'readEntry').mockResolvedValue(row)
  vi.spyOn(bills, 'listBills').mockResolvedValue({
    items: [bill], offset: 0, total: 1, limit: 20, overdue: 0, due_today: 1, active_pending: 1,
  })
  vi.spyOn(bills, 'readBill').mockResolvedValue(bill)
  vi.spyOn(bills, 'billHistory').mockResolvedValue({ items: [period], next_before: null })
  vi.spyOn(bills, 'readOccurrence').mockResolvedValue(period)
  vi.spyOn(bills, 'matchingEntries').mockResolvedValue(page)
})
afterEach(() => {
  app.unmount()
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

describe('手动账本', () => {
  it('回收站入口覆盖全部月份和币种；搜索跳转只读取选中的编号并聚焦明细', async () => {
    const router = await mount('/ledger?trash=1')
    const report = vi.mocked(ledger.ledgerReport)
    expect(report).toHaveBeenCalledTimes(1)
    expect(report.mock.calls[0][0]).toMatchObject({ currency: undefined, deleted: true })
    expect(report.mock.calls[0][0]).not.toHaveProperty('start')
    expect(el('.bin').getAttribute('aria-pressed')).toBe('true')
    await router.push('/ledger?entry=14')
    await vi.waitFor(() => expect(document.activeElement).toBe(el('[data-entry-id="14"]')))
    expect(report).toHaveBeenCalledTimes(2)
    expect(report.mock.calls[1][0]).toMatchObject({ currency: undefined, deleted: false, query: '#14' })
    expect(el('dialog[open]')).toBeNull()
    await click('.applied .text-action')
    await vi.waitFor(() => expect(router.currentRoute.value.query.entry).toBeUndefined())
  })

  it('编辑时选中实付金额，保存失败后不清除备注。成功前后只刷新一次列表', async () => {
    const save = vi.spyOn(ledger, 'replaceEntry').mockRejectedValueOnce(new HttpError(422, '请检查金额')).mockResolvedValue(row)
    await mount()
    await click('.entry-actions button')
    await vi.waitFor(() => expect(el('dialog[open]')).toBeTruthy())
    const amount = el<HTMLInputElement>('[aria-label="记账金额"]')
    expect(document.activeElement).toBe(amount)
    expect([amount.selectionStart, amount.selectionEnd]).toEqual([0, 5])
    await type('#entry-form textarea', '教材')
    await click('[form="entry-form"]')
    await vi.waitFor(() => expect(el('dialog [role=alert]').textContent).toContain('请检查金额'))
    expect(el<HTMLTextAreaElement>('#entry-form textarea').value).toBe('教材')
    expect(el('.entry-info').textContent).toContain('书费')
    await click('[form="entry-form"]')
    await vi.waitFor(() => expect(el('dialog[open]')).toBeFalsy())
    expect(save).toHaveBeenLastCalledWith(14, expect.objectContaining({ version: 2, notes: '教材', amount: '28.50' }))
    expect(ledger.ledgerReport).toHaveBeenCalledTimes(2)
  })

  it('新建默认聚焦金额，可直接切换收入，失败重试复用同一记账请求', async () => {
    const save = vi.spyOn(ledger, 'createEntry').mockRejectedValueOnce(new Error('离线')).mockResolvedValue(row)
    await mount()
    await click('[data-entry-add]')
    expect(document.activeElement).toBe(el('dialog [data-focus]'))
    await type('[data-focus]', '12.20')
    await click('.switcher button:last-child')
    await click('[form="entry-form"]')
    await vi.waitFor(() => expect(el('dialog [role=alert]').textContent).toContain('离线'))
    await click('[form="entry-form"]')
    await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(2))
    expect(save.mock.calls[1]).toEqual(save.mock.calls[0])
    expect(save.mock.calls[0][0]).toMatchObject({ amount: '12.20', direction: 'income', category: '工资' })
  })

  it('导出、明细和分类合计共用筛选，回收站无收支数字，删除提示可撤销', async () => {
    const exportFile = vi.spyOn(ledger, 'exportLedger').mockResolvedValue(undefined)
    const deleted = { ...row, deleted_at: day, version: 3 }
    vi.spyOn(ledger, 'deleteEntry').mockResolvedValue(deleted)
    vi.spyOn(ledger, 'restoreEntry').mockResolvedValue(row)
    await mount()
    await click('.entry-actions button:last-child')
    await vi.waitFor(() => expect(el('.ledger-status button').textContent).toContain('撤销删除'))
    await click('.ledger-status button')
    expect(ledger.restoreEntry).toHaveBeenCalledWith(deleted)
    await click('.months')
    await type('.search input', ' 书费 ')
    await vi.waitFor(() => expect(el('.entries mark')?.textContent).toBe('书费'))
    await click('.category')
    await vi.waitFor(() => expect(el('.list-head button').disabled).toBe(false))
    await click('.list-head button')
    const query = [...vi.mocked(ledger.ledgerReport).mock.calls].pop()![0]
    expect(query.start).toBeUndefined()
    expect(query).toMatchObject({ query: '书费', category: '学习', direction: 'expense', currency: 'CNY' })
    expect(exportFile).toHaveBeenCalledWith(query, '收支明细-全部月份-CNY.xlsx')
    await click('.bin')
    expect(el('.totals')).toBeNull()
  })

  it('筛选改变时取消旧查询，迟到的结果不能覆盖当前月份', async () => {
    await mount()
    let finish!: (value: ledger.LedgerReport) => void
    vi.mocked(ledger.ledgerReport).mockImplementationOnce(() => new Promise(r => { finish = r }))
    await click('[aria-label="上个月"]')
    await click('[aria-label="下个月"]')
    expect(vi.mocked(ledger.ledgerReport).mock.calls[1][2]?.aborted).toBe(true)
    finish({ ...sums, entries: { ...page, total: 0, items: [] } })
    await nextTick()
    await nextTick()
    expect(el('.entry-info')?.textContent).toContain('晨光')
  })

  it('提醒打开本期记录，同额支出需要明确选择且关联时不重记一笔', async () => {
    const pay = vi.spyOn(bills, 'payBill').mockResolvedValue({ ...period, ledger_entry: row, status: 'paid' })
    const router = await mount('/ledger?bill=3')
    await vi.waitFor(() => expect(el('[data-bill-history]')).toBeTruthy())
    await click('[data-bill-history] .pay')
    await vi.waitFor(() => expect(el('input[name="settlement"]')).toBeTruthy())
    expect(bills.matchingEntries).toHaveBeenCalledWith(10, { day, account: '现金', amount: '28.50' }, 0)
    expect(el('[data-payment-confirm]').disabled).toBe(true)
    await click('input[name=settlement][value="14"]')
    expect(el('[data-payment-confirm]').textContent).toContain('#14')
    await click('[data-payment-confirm]')
    expect(pay).toHaveBeenCalledOnce()
    expect(pay).toHaveBeenCalledWith(10, { version: 4, day, amount: '28.50', account: '现金', existing_entry_id: 14 })
    await vi.waitFor(() => expect(el('#bill-payment')).toBeNull())
    await click('dialog[open] header button')
    await vi.waitFor(() => expect(router.currentRoute.value.query.bill).toBeUndefined())
  })

  it('修改实付信息后重新匹配，旧结果和选中编号不会用于新金额', async () => {
    const pay = vi.spyOn(bills, 'payBill').mockResolvedValue({ ...period, status: 'paid', ledger_entry: row })
    await mount('/ledger?bill=3')
    await click('[data-bill-history] .pay')
    await vi.waitFor(() => expect(el('input[name="settlement"]')).toBeTruthy())
    await click('input[name=settlement][value="14"]')
    vi.mocked(bills.matchingEntries).mockResolvedValue({ ...page, items: [], total: 0 })
    await type('[data-payment-amount]', '19')
    expect(el('[data-payment-confirm]').disabled).toBe(true)
    await vi.waitFor(() => expect(el('[data-payment-confirm]').textContent).toContain('并记账'))
    await click('[data-payment-confirm]')
    expect(pay).toHaveBeenCalledWith(10, expect.objectContaining({ amount: '19', existing_entry_id: null }))
  })
})
