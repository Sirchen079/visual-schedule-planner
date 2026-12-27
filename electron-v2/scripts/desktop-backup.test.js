const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { dataSets, createDesktopBackup } = require('../desktop-backup')

const ID = '恢复副本-20261227-143052-bc4a69'
const OTHER = '恢复副本-20261227-183052-10aa32'
const info = { version: '2.32.0', createdAt: '2026-12-27T14:30:52+08:00', counts: { tasks: 10 }, size: 5043 }
function restored(home, id = ID, later = false) {
  const dir = path.join(home, id)
  const copy = { ...info, id, restoredAt: later ? '2026-12-27T18:30:52+08:00' : info.createdAt }
  fs.mkdirSync(path.join(dir, 'v2'), { recursive: true })
  fs.writeFileSync(path.join(dir, 'v2', 'backend.db'), 'copy')
  fs.writeFileSync(path.join(dir, 'backup-info.json'), JSON.stringify(copy))
  return copy
}

function fixture(t, options = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'zhishi backup '))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  fs.mkdirSync(path.join(home, 'v2'))
  fs.writeFileSync(path.join(home, 'v2', 'backend.db'), 'original')
  const calls = [], handlers = new Map()
  const sets = dataSets(home)
  const user = {}
  const ipcMain = { handle: (name, listener) => handlers.set(name, listener), removeHandler: name => handlers.delete(name) }
  const dialog = {
    showOpenDialog: async (win, config) => {
      calls.push(config.properties)
      return options.cancel ? { canceled: true } : { canceled: false, filePaths: ['native selection'] }
    },
    showMessageBox: async (win, config) => {
      assert.equal(config.defaultId, config.cancelId)
      calls.push('native confirmation')
      return { response: options.cancel ? 1 : 0 }
    },
  }
  const service = createDesktopBackup({
    sets, ipcMain, dialog, getWindow: () => user, exe: 'backend.exe',
    guard: event => { if (event !== user) throw Error('未授权的窗口') },
    shell: { showItemInFolder: name => calls.push(name), openPath: async name => { calls.push(name); return '' } },
    updates: {
      snapshot: () => ({ status: options.update || 'idle' }),
      prepareWindows: async () => { calls.push('flush'); if (options.flushFail) throw new Error('草稿未保存') },
    },
    run: async (...args) => {
      calls.push(args)
      if (options.wait) await options.wait
      if (args[2] === '--restore-copy') return restored(home)
      const output = path.join(home, 'backup.zip')
      fs.writeFileSync(output, 'created')
      return { ...info, path: output }
    },
    request: async url => {
      calls.push(url)
      if (url === '/api/focus/current') return options.timer || null
      if (options.busy && url.endsWith('prepare')) throw new Error('AI 正在运行')
    },
    restart: async () => {
      calls.push('restart')
      assert.equal(dataSets(home).active, ID)
      if (options.fail) throw new Error('启动失败')
    },
  })
  const invoke = (key, value, sender = user) => handlers.get('backup:' + key)(sender, value)
  return { home, calls, handlers, service, invoke, sets }
}

test('backup uses the native directory and flushes drafts first; restore never activates a copy', async t => {
  const { invoke, calls, home, service, handlers } = fixture(t)
  assert.equal(invoke('state').active, 'original')
  const state = await invoke('create', 'renderer path')
  assert.deepEqual(calls.slice(0, 3), [
    ['openDirectory', 'createDirectory'], 'flush', ['backend.exe', home, '--backup-to', 'native selection']])
  assert.deepEqual(dataSets(home).snapshot().latest, state.latest)
  await invoke('reveal', 'renderer path')
  await invoke('folder', 'renderer path')
  assert.deepEqual(calls.slice(-2), [state.latest.path, path.join(home, 'v2')])
  const copy = await invoke('restore', 'renderer path')
  assert.equal(copy.restored, ID)
  assert.equal(copy.active, 'original')
  assert.equal(dataSets(home).active, 'original')
  assert.deepEqual(calls.at(-1), ['backend.exe', home, '--restore-copy', 'native selection'])
  assert.equal(copy.copies[0].id, ID)
  fs.unlinkSync(state.latest.path)
  assert.throws(() => invoke('reveal'), /找不到/)
  service.dispose()
  assert.equal(handlers.size, 0)
})

test('all channels require the main frame and switching accepts only local data set ids', async t => {
  const { handlers, invoke, calls } = fixture(t)
  for (const handler of handlers.values()) assert.throws(() => handler({}, 'test'), /未授权/)
  for (const id of ['..', 'E:/data', [], { id: ID }, ID, 'v2']) {
    await assert.rejects(invoke('switch', id), /找不到/)
  }
  assert.equal(handlers.size, 6)
  assert.equal(calls.length, 0)
})

test('canceling a picker or the native switch confirmation leaves both data sets unchanged', async t => {
  const { calls, home, invoke } = fixture(t, { cancel: true })
  restored(home)
  assert.equal(await invoke('create'), null)
  assert.equal(await invoke('restore'), null)
  assert.equal(await invoke('switch', ID), false)
  assert.equal(dataSets(home).active, 'original')
  assert.equal(calls.at(-1), 'native confirmation')
  assert(!calls.includes('flush'))
})

test('only the pointer changes on switch; metadata and the original survive switching back', async t => {
  const { calls, home, invoke } = fixture(t)
  await invoke('create')
  restored(home)
  restored(home, OTHER, true)
  assert.deepEqual(invoke('state').copies.map(x => x.id), [OTHER, ID])
  assert.equal(await invoke('switch', ID), true)
  assert.deepEqual(calls.slice(-5), ['/api/focus/current', 'native confirmation', '/ai/runtime/update-prepare', 'flush', 'restart'])
  const selected = dataSets(home)
  assert.equal(selected.root, path.join(home, ID))
  assert.equal(selected.snapshot().latest, null)
  selected.select('original')
  assert.equal(dataSets(home).root, home)
  assert.equal(dataSets(home).snapshot().latest.counts.tasks, 10)
  assert.equal(fs.readFileSync(path.join(home, 'v2', 'backend.db'), 'utf8'), 'original')
  assert.equal(fs.readFileSync(path.join(home, ID, 'v2', 'backend.db'), 'utf8'), 'copy')
})

for (const [option, pattern] of [['flushFail', /草稿未保存/], ['busy', /AI/], ['timer', /结束计时/], ['fail', /启动失败/]]) {
  test('switch leaves active database in place on ' + option, async t => {
    const { invoke, calls, home } = fixture(t, { [option]: true })
    restored(home)
    await assert.rejects(invoke('switch', ID), pattern)
    assert.equal(dataSets(home).active, 'original')
    if (['fail', 'flushFail'].includes(option)) assert.equal(calls.at(-1), '/ai/runtime/update-cancel')
    else assert(!calls.includes('flush'))
  })
}

test('a missing copy is flagged for recovery and never recreated as a blank database', t => {
  const { home, sets } = fixture(t)
  restored(home)
  sets.select(ID)
  fs.unlinkSync(path.join(home, ID, 'v2', 'backend.db'))
  const fresh = dataSets(home)
  assert(fresh.missing)
  assert.equal(fresh.active, 'original')
  assert.equal(fresh.snapshot().copies.length, 0)
  assert.throws(() => fresh.select(ID), /不完整/)
  assert(!fs.existsSync(path.join(home, ID, 'v2', 'backend.db')))
  fresh.select('original')
  assert(!dataSets(home).missing)
})

test('single operation at a time; cannot race backup against update installation', async t => {
  let release
  const options = { wait: new Promise(resolve => { release = resolve }) }
  const { invoke, service } = fixture(t, options)
  const pending = invoke('create')
  assert(service.busy())
  await assert.rejects(invoke('restore'), /本次操作完成/)
  release()
  await pending
  assert(!service.busy())
  options.update = 'installing'
  await assert.rejects(invoke('create'), /更新知时/)
})

test('no export after a failed draft flush', async t => {
  const { invoke, calls, service } = fixture(t, { flushFail: true })
  await assert.rejects(invoke('create'), /草稿/)
  assert(!service.busy())
  assert.equal(calls.at(-1), 'flush')
  assert.equal(invoke('state').latest, null)
})
